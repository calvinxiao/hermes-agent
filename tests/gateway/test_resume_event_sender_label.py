"""AfterShip fork #34: the boot auto-resume turn keeps its empty text in shared sessions.

``_schedule_resume_pending_sessions`` synthesizes ``MessageEvent(text="", internal=True)`` and
relies on the empty text to pick the "continue the interrupted task" guidance. In a shared Slack
thread the sender label used to turn it into ``"[Name | Slack user <@U…>] "``, which picked the
"the user's NEW message comes first" branch and the agent asked about a blank message instead.
"""

from types import SimpleNamespace

from gateway.config import Platform
from gateway.platforms.event import MessageEvent
from gateway.run import _prepare_resume_pending_message
from gateway.run_inbound import GatewayInboundMixin
from gateway.session import SessionSource


def _shared_thread_prefix(text: str, *, internal: bool) -> str:
    runner = SimpleNamespace(
        config=SimpleNamespace(group_sessions_per_user=True, thread_sessions_per_user=False)
    )
    source = SessionSource(
        platform=Platform.SLACK,
        chat_id="C1",
        chat_type="group",
        thread_id="1796.0001",
        user_id="U123",
        user_name="Ann",
    )
    event = MessageEvent(text=text, source=source, internal=internal)
    return GatewayInboundMixin._prefix_inbound_sender_context(
        runner,  # type: ignore[arg-type]
        event,
        source,
        text,
    )


def test_auto_resume_event_gets_no_sender_label():
    assert _shared_thread_prefix("", internal=True) == ""


def test_auto_resume_note_asks_to_continue():
    message, _ = _prepare_resume_pending_message(
        "shutdown_timeout", _shared_thread_prefix("", internal=True)
    )
    assert "CONTINUE the interrupted task" in message
    assert "NEW message" not in message


def test_user_message_with_empty_text_is_still_labeled():
    # An attachment-only message from a person has empty text but must still name its sender.
    assert _shared_thread_prefix("", internal=False) == "[Ann | Slack user <@U123>] "


def test_internal_event_with_text_is_still_labeled():
    assert _shared_thread_prefix("ping", internal=True) == "[Ann | Slack user <@U123>] ping"
