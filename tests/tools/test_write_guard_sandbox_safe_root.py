"""AfterShip fork (FORK.md intent #5): the write/patch precheck added in 0.23.4 applies
HERMES_WRITE_SAFE_ROOT only to writes that land on this host. The image sets it to /opt/data,
and a sandbox path names the sandbox's filesystem, so checking it there refuses every
sandbox write outside /opt/data."""
import pytest

from tools.builtin.files import guards


@pytest.mark.parametrize("backend, refused", [("local", True), ("gke_sandbox", False), ("docker", False)])
def test_write_precheck_applies_the_safe_root_only_to_host_writes(tmp_path, monkeypatch, backend, refused):
    from tools.builtin.files.tool import _write_precheck_error

    safe_root = tmp_path / "opt-data"
    safe_root.mkdir()
    monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))
    monkeypatch.setattr(guards, "_terminal_env_type_for_task", lambda task_id: backend)
    target = str(tmp_path / "workspace" / "app.py")

    err = _write_precheck_error([target], [target], "default", False)

    assert (err is not None) is refused, err


@pytest.mark.parametrize("remote, refused", [(False, True), (True, False)])
def test_delete_and_move_apply_the_safe_root_only_to_host_entries(tmp_path, monkeypatch, remote, refused):
    from tools.builtin.files.operations import ShellFileOperations

    safe_root = tmp_path / "opt-data"
    safe_root.mkdir()
    monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))
    ops = ShellFileOperations(None)
    monkeypatch.setattr(ops, "_uses_host_fs", lambda: not remote)
    target = str(tmp_path / "workspace" / "app.py")

    for verb in ("Delete", "Move"):
        assert (ops.entry_write_denied(target, verb=verb) is not None) is refused


class TestUsesHostFsFallback:
    """The remote-backend skip of HERMES_WRITE_SAFE_ROOT must never fail open."""

    def test_missing_env_fails_closed(self):
        from tools.builtin.files.operations import ShellFileOperations

        ops = ShellFileOperations(None)
        assert ops._uses_host_fs() is True

    def test_non_local_env_still_skips_safe_root(self):
        from tools.builtin.files.operations import ShellFileOperations

        class _FakeRemoteEnv:
            cwd = "/data"

        ops = ShellFileOperations(_FakeRemoteEnv())
        assert ops._uses_host_fs() is False
