"""Remote terminal backend graceful degradation (terminal.degraded_mode).

Connection-class infrastructure failures (SSH unreachable, Docker daemon
down) must come back to the model as a structured ``status: "degraded"``
tool result with a reason and a retry hint — not as a raised traceback
blob.  Command failures (nonzero exit codes) are NOT infrastructure
failures and must stay untouched.  ``terminal.degraded_mode: fail``
preserves the historical raise/traceback behavior for anyone relying
on it.

Inspired by: Claude Cowork degraded-backend behavior (idea-level,
docs-only evidence).
"""

import json
import subprocess

import pytest

from terminal_backends.environment import EnvironmentConnectionError

@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Isolated HERMES_HOME + a clean environment cache for terminal_tool."""
    import tools.terminal_tool as tt

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    # The one-shot config bridge would overwrite our TERMINAL_* test vars
    # from the developer's real config.yaml; mark it as already attempted.
    monkeypatch.setattr(tt, "_terminal_config_bridge_attempted", True)

    def _clear():
        with tt._env_lock:
            tt._active_environments.clear()
            tt._last_activity.clear()

    _clear()
    yield tt
    _clear()

def _mock_ssh_unreachable(monkeypatch, stderr="ssh: connect to host unreachable.invalid port 22: Connection refused"):
    """Make every ssh subprocess in the ssh backend fail like a dead host."""
    monkeypatch.setattr("terminal_backends.ssh.shutil.which", lambda _x: "/usr/bin/ssh")
    monkeypatch.setattr(
        "terminal_backends.ssh.subprocess.run",
        lambda *a, **k: subprocess.CompletedProcess([], 255, stdout="", stderr=stderr),
    )

def _ssh_backend_env(monkeypatch):
    monkeypatch.setenv("TERMINAL_ENV", "ssh")
    monkeypatch.setenv("TERMINAL_SSH_HOST", "unreachable.invalid")
    monkeypatch.setenv("TERMINAL_SSH_USER", "nobody")
    monkeypatch.delenv("TERMINAL_SSH_PORT", raising=False)
    monkeypatch.delenv("TERMINAL_SSH_KEY", raising=False)

class TestExceptionClassification:
    """Backends raise EnvironmentConnectionError for connection-class failures."""

    def test_ssh_connect_refused_raises_connection_error(self, monkeypatch):
        from terminal_backends.ssh import SSHEnvironment

        _mock_ssh_unreachable(monkeypatch)
        with pytest.raises(EnvironmentConnectionError):
            SSHEnvironment(host="unreachable.invalid", user="nobody")

    def test_ssh_connect_timeout_raises_connection_error(self, monkeypatch):
        from terminal_backends.ssh import SSHEnvironment

        monkeypatch.setattr("terminal_backends.ssh.shutil.which", lambda _x: "/usr/bin/ssh")

        def _timeout(*a, **k):
            raise subprocess.TimeoutExpired(cmd="ssh", timeout=15)

        monkeypatch.setattr("terminal_backends.ssh.subprocess.run", _timeout)
        with pytest.raises(EnvironmentConnectionError):
            SSHEnvironment(host="unreachable.invalid", user="nobody")

    def test_docker_daemon_timeout_raises_connection_error(self, monkeypatch):
        from terminal_backends import docker as docker_env

        monkeypatch.setattr(docker_env, "find_docker", lambda: "/usr/bin/docker")

        def _timeout(*a, **k):
            raise subprocess.TimeoutExpired(cmd="docker version", timeout=5)

        monkeypatch.setattr(docker_env.subprocess, "run", _timeout)
        with pytest.raises(EnvironmentConnectionError):
            docker_env._ensure_docker_available()

class TestDegradedToolResult:
    """terminal_tool returns structured degraded results in warn mode."""

    def test_ssh_unreachable_returns_degraded_result(self, isolated_env, monkeypatch):
        _ssh_backend_env(monkeypatch)
        _mock_ssh_unreachable(monkeypatch)
        monkeypatch.delenv("TERMINAL_DEGRADED_MODE", raising=False)

        r = json.loads(isolated_env.terminal_tool("echo hi", task_id="t-degraded-ssh"))
        assert r["status"] == "degraded"
        assert r["exit_code"] == -1
        assert r.get("reason")
        assert r.get("retry_hint")
        assert "traceback" not in r

    def test_docker_daemon_down_returns_degraded_result(self, isolated_env, monkeypatch):
        monkeypatch.setenv("TERMINAL_ENV", "docker")
        monkeypatch.delenv("TERMINAL_DEGRADED_MODE", raising=False)
        monkeypatch.setattr(isolated_env, "_maybe_reap_docker_orphans", lambda _cc: None)
        monkeypatch.setattr("terminal_backends.docker.find_docker", lambda: None)

        r = json.loads(isolated_env.terminal_tool("echo hi", task_id="t-degraded-docker"))
        assert r["status"] == "degraded"
        assert r.get("reason")
        assert r.get("retry_hint")
        assert "traceback" not in r

    def test_degraded_env_is_not_cached(self, isolated_env, monkeypatch):
        """A degraded backend must not be cached — a later call must retry."""
        _ssh_backend_env(monkeypatch)
        _mock_ssh_unreachable(monkeypatch)

        r = json.loads(isolated_env.terminal_tool("echo hi", task_id="t-degraded-cache"))
        assert r["status"] == "degraded"
        with isolated_env._env_lock:
            assert not isolated_env._active_environments

    def test_recovery_after_degraded(self, isolated_env, monkeypatch):
        """When the backend comes back, the next call just works."""
        import shutil as real_shutil

        real_run = subprocess.run
        real_which = real_shutil.which
        _ssh_backend_env(monkeypatch)
        _mock_ssh_unreachable(monkeypatch)
        r1 = json.loads(isolated_env.terminal_tool("echo hi", task_id="t-degraded-recover"))
        assert r1["status"] == "degraded"

        # Backend "recovers" — restore the real subprocess machinery (the
        # ssh-module patch hits the shared subprocess/shutil modules) and
        # switch to a reachable backend; the tool path must not be poisoned.
        monkeypatch.setattr(subprocess, "run", real_run)
        monkeypatch.setattr(real_shutil, "which", real_which)
        monkeypatch.setenv("TERMINAL_ENV", "local")
        r2 = json.loads(isolated_env.terminal_tool("echo back", task_id="t-degraded-recover"))
        assert r2["exit_code"] == 0
        assert "back" in r2["output"]

def _latch_unreachable(tt, monkeypatch, task_id):
    """Build a real local env for *task_id*, then make its execute() fail the way a
    remote backend does once it has latched "unreachable". Returns the call counter."""
    monkeypatch.setenv("TERMINAL_ENV", "local")
    monkeypatch.delenv("TERMINAL_DEGRADED_MODE", raising=False)
    assert json.loads(tt.terminal_tool("echo warm", task_id=task_id))["exit_code"] == 0
    with tt._env_lock:
        (env,) = tt._active_environments.values()
    calls = {"n": 0}

    def _dead(*a, **k):
        calls["n"] += 1
        raise EnvironmentConnectionError("sandbox was already found unreachable via the router")

    monkeypatch.setattr(env, "execute", _dead)
    return calls


class TestConnectionErrorDuringExecute:
    """An env that breaks after it was cached must be evicted, not retried in place."""

    def test_terminal_evicts_without_retrying(self, isolated_env, monkeypatch):
        calls = _latch_unreachable(isolated_env, monkeypatch, "t-latched")
        r = json.loads(isolated_env.terminal_tool("pwd", task_id="t-latched"))
        assert r["status"] == "degraded"
        assert r.get("retry_hint")
        assert calls["n"] == 1
        with isolated_env._env_lock:
            assert not isolated_env._active_environments

        r2 = json.loads(isolated_env.terminal_tool("echo back", task_id="t-latched"))
        assert r2["exit_code"] == 0
        assert "back" in r2["output"]

    def test_read_file_evicts_dead_env(self, isolated_env, monkeypatch, tmp_path):
        from tools.builtin.files import tool as file_tools

        target = tmp_path / "f.txt"
        target.write_text("hello\n")
        file_tools.clear_file_ops_cache()
        # Go through env.execute like a remote backend, not the local native read.
        monkeypatch.setattr(file_tools.ShellFileOperations, "_native_read_enabled", lambda self: False)
        _latch_unreachable(isolated_env, monkeypatch, "default")

        r = json.loads(file_tools.read_file_tool(str(target), task_id="default"))
        assert r["status"] == "degraded"
        assert "unreachable" in r["error"]
        with isolated_env._env_lock:
            assert not isolated_env._active_environments

        r2 = json.loads(file_tools.read_file_tool(str(target), task_id="default"))
        assert "hello" in r2.get("content", "")

    def test_fail_mode_still_evicts(self, isolated_env, monkeypatch):
        calls = _latch_unreachable(isolated_env, monkeypatch, "t-latched-fail")
        monkeypatch.setenv("TERMINAL_DEGRADED_MODE", "fail")

        r = json.loads(isolated_env.terminal_tool("pwd", task_id="t-latched-fail"))
        assert r["status"] == "error"
        assert calls["n"] == 1
        with isolated_env._env_lock:
            assert not isolated_env._active_environments

        r2 = json.loads(isolated_env.terminal_tool("echo back", task_id="t-latched-fail"))
        assert r2["exit_code"] == 0

    def test_file_tool_after_terminal_rebuild_uses_new_env(self, isolated_env, monkeypatch, tmp_path):
        from tools.builtin.files import tool as file_tools

        target = tmp_path / "f.txt"
        target.write_text("hello\n")
        file_tools.clear_file_ops_cache()
        monkeypatch.setattr(file_tools.ShellFileOperations, "_native_read_enabled", lambda self: False)
        _latch_unreachable(isolated_env, monkeypatch, "default")
        # file_ops is now cached against the env that is about to die.
        with isolated_env._env_lock:
            (dead,) = isolated_env._active_environments.values()
        with file_tools._file_ops_lock:
            file_tools._file_ops_cache["default"] = file_tools.ShellFileOperations(dead)

        assert json.loads(isolated_env.terminal_tool("pwd", task_id="default"))["status"] == "degraded"
        assert json.loads(isolated_env.terminal_tool("echo back", task_id="default"))["exit_code"] == 0

        r = json.loads(file_tools.read_file_tool(str(target), task_id="default"))
        assert "hello" in r.get("content", "")
        with isolated_env._env_lock:
            (live,) = isolated_env._active_environments.values()
        assert live is not dead

    def test_late_failure_spares_rebuilt_env(self, isolated_env, monkeypatch, tmp_path):
        """A call that fails on the old env after a concurrent call rebuilt the key
        must not tear down the new env."""
        from tools.builtin.files import tool as file_tools
        from terminal_backends.lifecycle import _evict_environment_for_task

        a, b, c = (tmp_path / f"{n}.txt" for n in "abc")
        for f in (a, b, c):
            f.write_text("hello\n")
        file_tools.clear_file_ops_cache()
        monkeypatch.setattr(file_tools.ShellFileOperations, "_native_read_enabled", lambda self: False)
        monkeypatch.setenv("TERMINAL_ENV", "local")
        monkeypatch.delenv("TERMINAL_DEGRADED_MODE", raising=False)
        assert "hello" in json.loads(file_tools.read_file_tool(str(a), task_id="default"))["content"]
        with isolated_env._env_lock:
            (old,) = isolated_env._active_environments.values()

        def _dead_after_recovery(*a, **k):
            # A concurrent call already gave up on the old env and built a new one.
            _evict_environment_for_task("default")
            assert json.loads(isolated_env.terminal_tool("echo rebuilt", task_id="default"))["exit_code"] == 0
            raise EnvironmentConnectionError("sandbox was already found unreachable via the router")

        monkeypatch.setattr(old, "execute", _dead_after_recovery)
        assert json.loads(file_tools.read_file_tool(str(b), task_id="default"))["status"] == "degraded"

        with isolated_env._env_lock:
            (new,) = isolated_env._active_environments.values()
        assert new is not old
        new_cleanup = []
        monkeypatch.setattr(new, "cleanup", lambda *a, **k: new_cleanup.append(1))
        assert "hello" in json.loads(file_tools.read_file_tool(str(c), task_id="default"))["content"]
        with isolated_env._env_lock:
            assert isolated_env._active_environments.get("default") is new
        assert not new_cleanup


class TestNonInfrastructureFailuresUntouched:
    def test_nonzero_exit_is_not_degraded(self, isolated_env, monkeypatch):
        monkeypatch.setenv("TERMINAL_ENV", "local")
        r = json.loads(isolated_env.terminal_tool("exit 3", task_id="t-degraded-exit3"))
        assert r["exit_code"] == 3
        assert r.get("status") != "degraded"

    def test_command_not_found_is_not_degraded(self, isolated_env, monkeypatch):
        monkeypatch.setenv("TERMINAL_ENV", "local")
        r = json.loads(isolated_env.terminal_tool(
            "definitely_not_a_real_command_zzz_42", task_id="t-degraded-notfound"))
        assert r["exit_code"] != 0
        assert r.get("status") != "degraded"

class TestFailModePreservesRaiseBehavior:
    def test_fail_mode_returns_error_with_traceback(self, isolated_env, monkeypatch):
        _ssh_backend_env(monkeypatch)
        _mock_ssh_unreachable(monkeypatch)
        monkeypatch.setenv("TERMINAL_DEGRADED_MODE", "fail")

        r = json.loads(isolated_env.terminal_tool("echo hi", task_id="t-degraded-fail"))
        assert r["status"] == "error"
        assert "traceback" in r
        assert "SSH connection failed" in r["error"]

    def test_invalid_mode_falls_back_to_warn(self, isolated_env, monkeypatch):
        _ssh_backend_env(monkeypatch)
        _mock_ssh_unreachable(monkeypatch)
        monkeypatch.setenv("TERMINAL_DEGRADED_MODE", "bogus-value")

        r = json.loads(isolated_env.terminal_tool("echo hi", task_id="t-degraded-bogus"))
        assert r["status"] == "degraded"
