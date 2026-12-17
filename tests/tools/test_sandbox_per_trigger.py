"""terminal.sandbox_per_trigger (AfterShip fork, FORK.md intent #18).

With thread_sessions_per_user: false everyone in a thread shares one session key and so one
sandbox. A deployment that resolves per-user credentials from the sandbox turns the switch on
so each triggering user gets their own: ``session:<key>:<user>``. The conversation is not
affected, only the container key.
"""

import pytest

from gateway.session_context import clear_session_vars, set_session_vars
from hermes_cli.config import TERMINAL_CONFIG_ENV_MAP
from hermes_cli.config_defaults import DEFAULT_CONFIG
from tools import terminal_tool

THREAD = "agent:main:slack:group:T1:C1:1700000000.000100"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    before = dict(terminal_tool._task_env_overrides)
    terminal_tool._task_env_overrides.clear()
    for name in ("HERMES_SESSION_KEY", "HERMES_SESSION_USER_ID", "HERMES_CRON_SESSION",
                 "TERMINAL_SANDBOX_PER_TRIGGER", "TERMINAL_ENV", "TERMINAL_CONTAINER_PERSISTENT"):
        monkeypatch.delenv(name, raising=False)
    yield
    terminal_tool._task_env_overrides.clear()
    terminal_tool._task_env_overrides.update(before)


def key_for(**session):
    tokens = set_session_vars(**session)
    try:
        return terminal_tool._resolve_container_task_id(None)
    finally:
        clear_session_vars(tokens)


def switch_on(monkeypatch):
    monkeypatch.setenv("TERMINAL_SANDBOX_PER_TRIGGER", "true")


def test_default_off_two_users_share_the_session_sandbox():
    assert DEFAULT_CONFIG["terminal"]["sandbox_per_trigger"] is False
    alice = key_for(session_key=THREAD, platform="slack", user_id="U01ALICE")
    bob = key_for(session_key=THREAD, platform="slack", user_id="U02BOB")
    assert alice == bob == f"session:{THREAD}"


def test_on_each_user_gets_their_own_sandbox(monkeypatch):
    switch_on(monkeypatch)
    alice = key_for(session_key=THREAD, platform="slack", user_id="U01ALICE")
    bob = key_for(session_key=THREAD, platform="slack", user_id="U02BOB")
    assert alice == f"session:{THREAD}:U01ALICE"
    assert bob == f"session:{THREAD}:U02BOB"


def test_on_same_user_keeps_one_sandbox_across_turns(monkeypatch):
    switch_on(monkeypatch)
    first = key_for(session_key=THREAD, platform="slack", user_id="U01ALICE")
    second = key_for(session_key=THREAD, platform="slack", user_id="U01ALICE")
    assert first == second


def test_on_turn_without_user_keeps_session_key(monkeypatch):
    switch_on(monkeypatch)
    assert key_for(session_key=THREAD, platform="slack") == f"session:{THREAD}"


def test_on_cron_turn_keeps_session_key(monkeypatch):
    switch_on(monkeypatch)
    key = key_for(session_key=THREAD, platform="slack", user_id="U01ALICE", cron_session="1")
    assert key == f"session:{THREAD}"


def test_on_session_already_per_user_is_not_doubled(monkeypatch):
    # thread_sessions_per_user: true already ends the session key with the user.
    switch_on(monkeypatch)
    per_user = f"{THREAD}:U01ALICE"
    assert key_for(session_key=per_user, platform="slack", user_id="U01ALICE") == f"session:{per_user}"


def test_on_user_only_in_process_env_is_ignored(monkeypatch):
    # A previous turn's user pinned into os.environ must not name this turn's trigger.
    switch_on(monkeypatch)
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "U99STALE")
    assert key_for(session_key=THREAD, platform="slack") == f"session:{THREAD}"


@pytest.mark.parametrize("value", ["false", "0", "no", ""])
def test_switch_values_that_mean_off(monkeypatch, value):
    monkeypatch.setenv("TERMINAL_SANDBOX_PER_TRIGGER", value)
    assert key_for(session_key=THREAD, platform="slack", user_id="U01ALICE") == f"session:{THREAD}"


def test_persistent_docker_profile_scope_is_unchanged(monkeypatch):
    # Profile-scoped persistent Docker never keys per session, so the switch does not apply.
    switch_on(monkeypatch)
    monkeypatch.setenv("TERMINAL_ENV", "docker")
    monkeypatch.setenv("TERMINAL_CONTAINER_PERSISTENT", "true")
    assert key_for(session_key=THREAD, platform="slack", user_id="U01ALICE", profile="") == "default"


def test_config_key_bridges_to_env_var():
    assert TERMINAL_CONFIG_ENV_MAP["sandbox_per_trigger"] == "TERMINAL_SANDBOX_PER_TRIGGER"
