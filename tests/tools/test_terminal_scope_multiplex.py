"""Per-turn terminal scope isolation under profile multiplexing (#68559 class).

One multiplexed process serves several profiles, but terminal.* used to
resolve through the process-global ``TERMINAL_*`` env vars bridged once at
startup — so every routed profile inherited the launch profile's backend,
cwd, docker mounts and shared-container key (#68559, #94200, #101132,
#95470). ``terminal_backends.terminal_scope`` installs the routed profile's COMPLETE
terminal policy as a ContextVar at each profile boundary; readers resolve
ONLY from it (omitted key → defined default, never ``os.environ``) and an
unresolvable policy fails closed.
"""

import json
import os

import pytest

from terminal_backends.terminal_scope import (
    TerminalPolicyRefusal,
    TerminalPolicyUnavailable,
    get_terminal_scope,
    install_profile_terminal_scope,
    reset_terminal_scope,
    set_terminal_scope,
    terminal_env,
)
from browser import session_cloud as bs_cloud

_LAUNCH_CWD = "/home/launch-user/private"
_LAUNCH_VOLUMES = '["/host/secret:/data:rw"]'


@pytest.fixture(autouse=True)
def _polluted_launch_env(monkeypatch, tmp_path):
    """Launch profile A bridged a docker backend with sensitive policy into
    the process env; every test proves a routed profile observes none of it."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    monkeypatch.setenv("TERMINAL_ENV", "docker")
    monkeypatch.setenv("TERMINAL_CWD", _LAUNCH_CWD)
    monkeypatch.setenv("TERMINAL_DOCKER_VOLUMES", _LAUNCH_VOLUMES)
    monkeypatch.setenv("TERMINAL_DOCKER_SHARED_CONTAINER_KEY", "alpha-shared")
    monkeypatch.setenv("TERMINAL_SSH_HOST", "10.10.0.103")
    monkeypatch.setattr("agent.secret_scope.build_profile_secret_scope", lambda _h, **_kw: {})
    monkeypatch.setattr("hermes_cli.env_loader.hydrate_profile_secret_sources", lambda _h: None)
    import tools.terminal_tool as tt

    monkeypatch.setattr(tt, "_terminal_config_bridge_attempted", True)
    yield


def _profile(tmp_path, name, config_yaml="", dotenv=""):
    home = tmp_path / "profiles" / name
    home.mkdir(parents=True)
    if config_yaml:
        (home / "config.yaml").write_text(config_yaml, encoding="utf-8")
    if dotenv:
        (home / ".env").write_text(dotenv, encoding="utf-8")
    return home


def test_no_scope_keeps_process_env_behavior():
    """Single-process CLI/TUI (no scope bound) is byte-identical to before."""
    assert terminal_env("TERMINAL_ENV") == "docker"
    assert terminal_env("TERMINAL_SSH_HOST") == "10.10.0.103"


def test_scoped_read_never_falls_through_to_process_env():
    """Omitted key under a scope → defined default, NOT the ambient value."""
    token = set_terminal_scope({"TERMINAL_ENV": "local"})
    try:
        assert terminal_env("TERMINAL_ENV") == "local"
        assert terminal_env("TERMINAL_SSH_HOST") == ""
        assert terminal_env("TERMINAL_DOCKER_VOLUMES", "[]") == "[]"
        assert os.environ["TERMINAL_ENV"] == "docker"  # never mutated
    finally:
        reset_terminal_scope(token)


@pytest.mark.parametrize(
    "config_yaml,dotenv",
    [
        pytest.param("terminal:\n  backend: local\n  cwd: {cwd}\n", "", id="config-yaml"),
        pytest.param("", "TERMINAL_ENV=local\nTERMINAL_CWD={cwd}\n", id="dotenv-only"),
    ],
)
def test_routed_turn_reads_every_terminal_consumer_from_profile(
    tmp_path, config_yaml, dotenv
):
    """Leak matrix through the REAL gateway boundary: a routed local profile
    with its own cwd must be seen as such by every terminal.* consumer —
    terminal_tool config, container key resolution, docker media translation,
    file_tools/runtime_cwd cwd anchors, and the browser/env_probe backend
    checks — with none of launch profile A's docker policy showing through."""
    import gateway.run as gw
    import tools.terminal_tool as tt
    from agent import runtime_cwd
    from gateway.platforms import base as gbase
    from gateway.platforms.docker_media_paths import _docker_sandbox_dir_candidates
    from agent import environment_probe as env_probe
    from terminal_backends import workspace_paths as file_tools_paths

    b_cwd = tmp_path / "b-work"
    b_cwd.mkdir()
    home = _profile(
        tmp_path, "bee",
        config_yaml.format(cwd=b_cwd), dotenv.format(cwd=b_cwd),
    )

    with gw._profile_runtime_scope(home):
        cfg = tt._get_env_config()
        assert cfg["env_type"] == "local"
        assert cfg["cwd"] == str(b_cwd)
        assert cfg["docker_volumes"] == []
        assert cfg["docker_shared_container_key"] == ""
        # Session-less (cron) work for routed B keys B's own environment, never the launch
        # profile's shared "default" one (which carries A's env and terminal policy).
        assert tt._resolve_container_task_id(None) == f"home:{os.path.realpath(home)}"
        assert gbase._parse_docker_volume_mounts() == []
        assert not any(
            "alpha-shared" in c for c in _docker_sandbox_dir_candidates("agent:bee:x")
        )
        assert file_tools_paths._configured_terminal_cwd() == str(b_cwd)
        assert runtime_cwd.resolve_agent_cwd() == b_cwd
        assert bs_cloud.is_local_backend() is True
        # env_probe bails out with "" for remote backends; a local profile
        # must not be treated as remote just because the launch env is docker.
        assert env_probe._resolve_terminal_backend() == "local"
    assert get_terminal_scope() is None
    # Process env untouched — the launch profile's own turns are unchanged.
    assert os.environ["TERMINAL_DOCKER_VOLUMES"] == _LAUNCH_VOLUMES


def test_profile_omitting_keys_gets_defaults_not_launch_values(tmp_path):
    """#101132/#95470: a docker profile that does NOT set docker_volumes or
    docker_shared_container_key must not inherit the launch profile's."""
    import gateway.run as gw
    import tools.terminal_tool as tt

    home = _profile(tmp_path, "bee", "terminal:\n  backend: docker\n")
    with gw._profile_runtime_scope(home):
        cfg = tt._get_env_config()
        assert cfg["env_type"] == "docker"
        assert cfg["docker_volumes"] == []
        assert cfg["docker_shared_container_key"] == ""
        assert cfg["ssh_host"] == ""
        assert cfg["cwd"] != _LAUNCH_CWD
    assert json.loads(os.environ["TERMINAL_DOCKER_VOLUMES"])  # A unchanged


def test_persistent_docker_routed_profile_keeps_one_container(tmp_path):
    """Persistent Docker is profile-scoped: a routed profile's session-less (cron) work must key the
    SAME container as its session-bound work, and never another profile's."""
    import gateway.run as gw
    import tools.terminal_tool as tt
    from gateway.session_context import clear_session_vars, reset_session_vars, set_session_vars

    docker = "terminal:\n  backend: docker\n  container_persistent: true\n"
    keys = {}
    for name in ("bee", "wasp"):
        home = _profile(tmp_path, name, docker)
        with gw._profile_runtime_scope(home):
            cron_key = tt._resolve_container_task_id(None)
            tokens = set_session_vars(session_key=f"agent:{name}:chat", profile=name)
            try:
                session_key = tt._resolve_container_task_id(None)
            finally:
                clear_session_vars(tokens)
                reset_session_vars()
        assert cron_key == session_key == f"profile:{name}"
        keys[name] = cron_key
    assert keys["bee"] != keys["wasp"]


def test_malformed_profile_config_refuses_execution(tmp_path):
    """Unresolvable policy → refusal scope; terminal_tool refuses instead of
    running under the launch process's ambient policy (fail closed)."""
    from tools.terminal_tool import terminal_tool

    home = _profile(tmp_path, "broken", "terminal: [unclosed\n")
    token = install_profile_terminal_scope(home)
    try:
        assert isinstance(get_terminal_scope(), TerminalPolicyRefusal)
        with pytest.raises(TerminalPolicyUnavailable):
            terminal_env("TERMINAL_ENV")
        result = terminal_tool(command="whoami")
        assert "terminal policy unavailable" in result
    finally:
        reset_terminal_scope(token)


def test_gateway_runtime_scope_resets_on_error(tmp_path):
    import gateway.run as gw

    home = _profile(tmp_path, "qa", "terminal:\n  backend: local\n")
    with pytest.raises(RuntimeError):
        with gw._profile_runtime_scope(home):
            assert terminal_env("TERMINAL_ENV") == "local"
            raise RuntimeError("turn blew up")
    assert get_terminal_scope() is None


def test_tui_and_cron_boundaries_bind_and_reset(tmp_path):
    from tui_gateway import server
    from terminal_backends.terminal_scope import install_and_reset_profile_terminal_scope

    home = _profile(tmp_path, "dash", "terminal:\n  backend: local\n")
    with server._session_profile_runtime_scope({"profile_home": str(home)}):
        assert terminal_env("TERMINAL_ENV") == "local"
        assert terminal_env("TERMINAL_SSH_HOST") == ""
    assert get_terminal_scope() is None
    with install_and_reset_profile_terminal_scope(home):  # cron fire helper
        assert terminal_env("TERMINAL_ENV") == "local"
    assert get_terminal_scope() is None


def _freeze_launch_env(monkeypatch):
    """Pin the launch snapshot to the current env (``capture_launch_env`` freezes once)."""
    import tui_gateway.launch_profile_policy as lpp

    monkeypatch.setattr(lpp, "_snapshot", dict(os.environ), raising=False)


def test_process_home_keeps_env_only_terminal_keys(tmp_path, monkeypatch):
    """A TERMINAL_* key the deployment injects outside .env/config.yaml must survive a scope
    bound for the process home.

    agent-platform#206: TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN arrives as a K8s Secret, and a
    bound scope resolves only its policy. cron/scheduler.py bound the scope with no launch
    overlay, so the token resolved to "" and the gke_sandbox plugin sent no Authorization
    header — every cron sandbox command got a 401 from the sandbox router.
    """
    from terminal_backends.terminal_scope import install_and_reset_profile_terminal_scope

    launch_home = tmp_path / ".hermes"
    # A module-level home resolver in this suite may already have created $HERMES_HOME.
    launch_home.mkdir(exist_ok=True)
    (launch_home / "config.yaml").write_text(
        "terminal:\n  backend: gke_sandbox\n", encoding="utf-8"
    )
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    _freeze_launch_env(monkeypatch)

    with install_and_reset_profile_terminal_scope(launch_home):
        assert terminal_env("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN") == "router-token"
        assert terminal_env("TERMINAL_ENV") == "gke_sandbox"
    assert get_terminal_scope() is None


def test_env_only_launch_keys_never_leak_to_a_routed_profile(tmp_path, monkeypatch):
    """The same key must stay invisible to a routed profile. Borrowing the launch process's
    env-only policy is the cross-profile leak the scope exists to close."""
    from terminal_backends.terminal_scope import install_and_reset_profile_terminal_scope

    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    _freeze_launch_env(monkeypatch)
    routed = _profile(tmp_path, "qa", "terminal:\n  backend: local\n")

    with install_and_reset_profile_terminal_scope(routed):
        assert terminal_env("TERMINAL_ENV") == "local"
        assert terminal_env("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "") == ""


def test_gateway_profile_runtime_scope_keeps_process_home_env_only_keys(tmp_path, monkeypatch):
    """Cron session turns (gateway/session_cron.py) bind through ``_profile_runtime_scope`` even on
    a single-profile gateway. v0.23.4-2 built that policy with no launch overlay, so the router
    token was dropped and every cron sandbox command got a 401 (Zest, 2026-12-01)."""
    from gateway.run import _profile_runtime_scope

    launch_home = tmp_path / ".hermes"
    launch_home.mkdir(exist_ok=True)
    (launch_home / "config.yaml").write_text(
        "terminal:\n  backend: gke_sandbox\n", encoding="utf-8"
    )
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    _freeze_launch_env(monkeypatch)

    with _profile_runtime_scope(launch_home):
        assert terminal_env("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN") == "router-token"
        assert terminal_env("TERMINAL_ENV") == "gke_sandbox"


def test_gateway_profile_runtime_scope_never_leaks_launch_keys_to_a_routed_profile(tmp_path, monkeypatch):
    from gateway.run import _profile_runtime_scope

    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    _freeze_launch_env(monkeypatch)
    routed = _profile(tmp_path, "qa", "terminal:\n  backend: local\n")

    with _profile_runtime_scope(routed):
        assert terminal_env("TERMINAL_ENV") == "local"
        assert terminal_env("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "") == ""


def test_session_policy_keeps_process_home_env_only_keys_private(tmp_path, monkeypatch):
    """A dashboard session freezes its terminal policy in ``build_policy``. v0.23.5-5 built it with
    no launch overlay, so the router token was dropped and every dashboard sandbox command got a
    401. The token must reach the policy only as a private secret, never in ``terminal_json``."""
    from gateway.session_policy import build_policy

    launch_home = tmp_path / ".hermes"
    launch_home.mkdir(exist_ok=True)
    (launch_home / "config.yaml").write_text("terminal:\n  backend: gke_sandbox\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    _freeze_launch_env(monkeypatch)

    private = {}
    policy = build_policy({"source": "cli", "cwd": str(tmp_path), "model": "m"}, {}, private_secrets=private)

    assert private[(None, "TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN")] == "router-token"
    assert "router-token" not in policy.terminal_json


def test_session_policy_never_leaks_launch_keys_to_a_routed_profile(tmp_path, monkeypatch):
    import hermes_constants
    from gateway.session_policy import build_policy

    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    _freeze_launch_env(monkeypatch)
    routed = _profile(tmp_path, "qa", "terminal:\n  backend: local\n")
    monkeypatch.setattr(hermes_constants, "get_hermes_home", lambda: routed)

    private = {}
    build_policy({"source": "cli", "cwd": str(tmp_path), "model": "m"}, {}, private_secrets=private)

    assert (None, "TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN") not in private


def test_session_policy_follows_process_home_dotenv_edits(tmp_path, monkeypatch):
    """The launch env freezes AFTER the home ``.env`` was published into ``os.environ``. As an
    overlay that copy shadowed the ``.env`` itself: an edited or deleted ``TERMINAL_*`` line kept
    its launch value until restart. The env-only router token must still survive."""
    from hermes_cli import env_loader
    import tui_gateway.launch_profile_policy as lpp
    from gateway.session_policy import build_policy

    launch_home = tmp_path / ".hermes"
    launch_home.mkdir(exist_ok=True)
    (launch_home / "config.yaml").write_text("terminal:\n  backend: ssh\n", encoding="utf-8")
    env_file = launch_home / ".env"
    env_file.write_text("TERMINAL_SSH_HOST=old-host\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    monkeypatch.setenv("TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN", "router-token")
    monkeypatch.delenv("TERMINAL_SSH_HOST", raising=False)
    monkeypatch.setattr(env_loader, "_DOTENV_PUBLISHED", {})
    monkeypatch.setattr(env_loader, "_LOADED_DOTENV_KEYS", set())
    env_loader._load_dotenv_with_fallback(env_file, override=True)
    _freeze_launch_env(monkeypatch)
    monkeypatch.setattr(lpp, "_snapshot_dotenv_record", env_loader.dotenv_publication_record())
    monkeypatch.setattr(lpp, "_source_writes", {})

    def session():
        private = {}
        policy = build_policy({"source": "cli", "cwd": str(tmp_path), "model": "m"}, {},
                              private_secrets=private)
        return json.loads(policy.terminal_json), private

    env_file.write_text("TERMINAL_SSH_HOST=new-host\n", encoding="utf-8")
    terminal, private = session()
    assert terminal["TERMINAL_SSH_HOST"] == "new-host"
    assert private[(None, "TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN")] == "router-token"

    env_file.write_text("", encoding="utf-8")
    terminal, _private = session()
    assert terminal.get("TERMINAL_SSH_HOST", "") != "old-host"


def test_config_list_and_dict_values_are_json_not_repr(tmp_path):
    """config.yaml list/dict terminal keys must be JSON so terminal_tool's
    json.loads path succeeds. str() produces Python repr and drops the tool."""
    from terminal_backends.terminal_scope import build_profile_terminal_scope

    home = _profile(
        tmp_path,
        "docker-lists",
        "\n".join(
            [
                "terminal:",
                "  backend: docker",
                "  docker_forward_env:",
                "    - EMAIL_HOME_ADDRESS",
                "  docker_volumes:",
                "    - /tmp/a:/data",
                "  docker_env:",
                "    FOO: bar",
                "  docker_extra_args:",
                "    - --network=host",
                "",
            ]
        ),
    )
    scope = build_profile_terminal_scope(home)
    assert json.loads(scope["TERMINAL_DOCKER_FORWARD_ENV"]) == ["EMAIL_HOME_ADDRESS"]
    assert json.loads(scope["TERMINAL_DOCKER_VOLUMES"]) == ["/tmp/a:/data"]
    assert json.loads(scope["TERMINAL_DOCKER_ENV"]) == {"FOO": "bar"}
    assert json.loads(scope["TERMINAL_DOCKER_EXTRA_ARGS"]) == ["--network=host"]

    import gateway.run as gw
    import tools.terminal_tool as tt

    with gw._profile_runtime_scope(home):
        cfg = tt._get_env_config()
        assert cfg["docker_forward_env"] == ["EMAIL_HOME_ADDRESS"]
        assert cfg["docker_volumes"] == ["/tmp/a:/data"]
        assert cfg["docker_env"] == {"FOO": "bar"}
        assert cfg["docker_extra_args"] == ["--network=host"]


def test_dotenv_json_strings_stay_json_strings(tmp_path):
    """The .env path already stores JSON text; str() must keep that payload."""
    from terminal_backends.terminal_scope import build_profile_terminal_scope

    home = _profile(
        tmp_path,
        "dotenv-json",
        "terminal:\n  backend: docker\n",
        'TERMINAL_DOCKER_FORWARD_ENV=["EMAIL_HOME_ADDRESS"]\n'
        'TERMINAL_DOCKER_VOLUMES=["/tmp/a:/data"]\n',
    )
    scope = build_profile_terminal_scope(home)
    assert json.loads(scope["TERMINAL_DOCKER_FORWARD_ENV"]) == ["EMAIL_HOME_ADDRESS"]
    assert json.loads(scope["TERMINAL_DOCKER_VOLUMES"]) == ["/tmp/a:/data"]


def test_launch_turn_binds_terminal_scope_once_multiplexing_is_active(
    tmp_path, monkeypatch
):
    """#107422: after multiplexing starts, launch turns bind the launch home's
    own terminal policy (mirrors ``prompt_turn._prepare_turn_input``'s
    ``elif _served_profile_homes`` branch) so poisoned ambient os.environ is
    never the authority."""
    from terminal_backends.terminal_scope import (
        get_terminal_scope,
        install_profile_terminal_scope,
        reset_terminal_scope,
    )

    launch_home = tmp_path / ".hermes"
    launch_home.mkdir()
    (launch_home / "config.yaml").write_text(
        "terminal:\n  backend: local\n", encoding="utf-8"
    )
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    # Poison ambient the way the pre-fix latch did — launch scope must win.
    monkeypatch.setenv("TERMINAL_ENV", "docker")
    monkeypatch.setenv("TERMINAL_DOCKER_IMAGE", "bee/img:1")

    token = install_profile_terminal_scope(launch_home)
    try:
        assert get_terminal_scope() is not None
        assert terminal_env("TERMINAL_ENV") == "local"
        # DEFAULT_CONFIG may backfill docker_image; the poisoned bee image must not win.
        assert terminal_env("TERMINAL_DOCKER_IMAGE", "") != "bee/img:1"
        assert os.environ["TERMINAL_ENV"] == "docker"
        assert os.environ["TERMINAL_DOCKER_IMAGE"] == "bee/img:1"
    finally:
        reset_terminal_scope(token)
    assert get_terminal_scope() is None
