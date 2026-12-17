"""Slack Workflow Builder posts (subtype=bot_message, user=None) and the bot chain rules.

After v0.23.0-1 every Workflow alert ("@Abas 请详细排查下这个问题") was dropped as ``reply_to_reply``:
its empty sender matched a fresh chain's empty ``replied_to``. The chain is per channel, so the same
text in the next alert thread would also be a ``duplicate`` and, later, a ``max_hops`` hop.
"""

from types import SimpleNamespace

import pytest

from gateway.bot_loop_guard import BotLoopGuard, BotLoopGuardSettings
from gateway.session import Platform, SessionSource

CHANNEL = "C_ALERTS"
WORKFLOW_TEXT = "@Abas 请详细排查下这个问题"


@pytest.fixture
def runner():
    from gateway.run import GatewayRunner

    clock = SimpleNamespace(t=1_000.0)
    runner = object.__new__(GatewayRunner)
    runner._scale_to_zero_note_real_inbound = lambda: None

    async def _passthrough(event, source):
        return event
    runner._hm_pre_gateway_dispatch_hook = _passthrough
    runner._is_user_authorized_for_source = lambda source, **kw: True
    runner._bot_loop_guard = BotLoopGuard(settings=lambda: BotLoopGuardSettings(), clock=lambda: clock.t)
    runner._adapter_profile_for_source = lambda source: ""
    return runner


def _event(thread, text, user=None, is_bot=True):
    from gateway.platforms.base import MessageEvent

    source = SessionSource(platform=Platform.SLACK, chat_id=CHANNEL, chat_type="group",
                           user_id=user, thread_id=thread, is_bot=is_bot)
    return MessageEvent(text=text, message_id=f"{thread}:{text}", source=source)


@pytest.mark.asyncio
async def test_every_alert_threads_workflow_post_is_admitted(runner):
    for n in range(8):
        event = _event(f"1731000000.{n:06d}", WORKFLOW_TEXT)
        assert await runner._hm_admit_event(event) is not None, f"alert thread {n} dropped"
        runner._note_bot_reply(event.source)


@pytest.mark.asyncio
async def test_two_bots_mentioning_each_other_in_one_thread_still_stop(runner):
    thread = "1731000000.000001"
    assert await runner._hm_admit_event(_event(thread, WORKFLOW_TEXT)) is not None
    first = _event(thread, "@Abas what about the db?", user="U_PEER")
    assert await runner._hm_admit_event(first) is not None
    runner._note_bot_reply(first.source)
    assert await runner._hm_admit_event(_event(thread, "@Abas thanks!", user="U_PEER")) is None
    # The peer's exchange does not hold back the next alert.
    assert await runner._hm_admit_event(_event("1731000000.000002", WORKFLOW_TEXT)) is not None


@pytest.mark.asyncio
async def test_max_hops_still_caps_bots_with_an_id(runner):
    thread = "1731000000.000001"
    verdicts = [await runner._hm_admit_event(_event(thread, f"ping {n}", user=f"U_BOT{n % 2}")) is not None
                for n in range(6)]
    assert verdicts == [True] * 4 + [False] * 2
    assert await runner._hm_admit_event(_event("1731000000.000002", WORKFLOW_TEXT)) is not None


@pytest.mark.asyncio
async def test_replying_to_a_workflow_post_keeps_a_peers_reply_to_reply(runner):
    first = _event("1731000000.000001", "@Abas what about the db?", user="U_PEER")
    assert await runner._hm_admit_event(first) is not None
    runner._note_bot_reply(first.source)
    alert = _event("1731000000.000002", WORKFLOW_TEXT)
    assert await runner._hm_admit_event(alert) is not None
    runner._note_bot_reply(alert.source)
    assert await runner._hm_admit_event(_event("1731000000.000001", "@Abas thanks!", user="U_PEER")) is None


def test_a_billing_hold_does_not_stop_bot_posts():
    guard = BotLoopGuard(settings=lambda: BotLoopGuardSettings(), clock=lambda: 0.0)
    guard.hold("C1")
    assert guard.chain_admit("C1", "", "alert", is_bot=True) == (True, "anonymous")
    assert guard.chain_admit("C1", "U_PEER", "hi", is_bot=True) == (True, "ok")
