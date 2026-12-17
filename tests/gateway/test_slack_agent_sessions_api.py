"""Slack adapter routing onto the slack-sdk Agent Sessions API (agents.sessions.*)."""

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import PlatformConfig
from tests.gateway.test_slack import SlackAdapter, _slack_mod


@pytest.fixture(autouse=True)
def _pin_legacy_assistant_threads_api():
    """Pin the SDK capability probe to the legacy assistant.threads API and
    restore it afterwards, so tests that flip the cached flag on don't leak."""
    prev = _slack_mod._AGENT_SESSIONS_SUPPORTED
    _slack_mod._AGENT_SESSIONS_SUPPORTED = False
    yield
    _slack_mod._AGENT_SESSIONS_SUPPORTED = prev


class TestAgentSessionsApiRouting:
    """slack-sdk 3.44.0 Agent Sessions API (assistant_view deprecation Feb 2027).

    When the installed slack-sdk ships agents.sessions.* typed methods, status
    and title calls route through them; older SDKs keep using the legacy
    assistant.threads.* methods (compat bridge on Slack's side).
    """

    def _adapter(self):
        config = PlatformConfig(enabled=True, token="xoxb-fake-token")
        a = SlackAdapter(config)
        a._app = MagicMock()
        a._app.client = AsyncMock()
        return a

    @pytest.mark.asyncio
    async def test_typing_uses_agent_sessions_when_supported(self):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        a._app.client.agents_sessions_setStatus = AsyncMock()
        a._app.client.assistant_threads_setStatus = AsyncMock()
        await a.send_typing("C123", metadata={"thread_id": "parent_ts"})
        # agents.sessions.setStatus takes a lifecycle enum, not the legacy free text.
        a._app.client.agents_sessions_setStatus.assert_called_once_with(
            channel_id="C123",
            thread_ts="parent_ts",
            status="processing",
        )
        a._app.client.assistant_threads_setStatus.assert_not_called()


    @pytest.mark.asyncio
    async def test_stop_typing_clears_via_agent_sessions(self):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        a._app.client.agents_sessions_setStatus = AsyncMock()
        a._app.client.assistant_threads_setStatus = AsyncMock()
        await a.send_typing("C123", metadata={"thread_id": "parent_ts"})
        a._app.client.agents_sessions_setStatus.reset_mock()
        await a.stop_typing("C123", metadata={"thread_id": "parent_ts"})
        # The legacy empty-string clear is invalid_arguments here, and processing does not
        # clear on reply; only "active" ends the spinner.
        a._app.client.agents_sessions_setStatus.assert_called_once_with(
            channel_id="C123",
            thread_ts="parent_ts",
            status="active",
        )
        a._app.client.assistant_threads_setStatus.assert_not_called()

    @pytest.mark.asyncio
    async def test_processing_refresh_is_deduplicated_until_the_session_timeout_nears(self, monkeypatch):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        a._app.client.agents_sessions_setStatus = AsyncMock()
        now = [1000.0]
        monkeypatch.setattr(_slack_mod.time, "monotonic", lambda: now[0])
        metadata = {"thread_id": "parent_ts"}

        await a.send_typing("C123", metadata=metadata)
        now[0] += 2  # _keep_typing refresh tick
        await a.send_typing("C123", metadata=metadata)
        assert a._app.client.agents_sessions_setStatus.await_count == 1

        now[0] += _slack_mod.SlackAdapter._SESSION_PROCESSING_REFRESH_SECONDS
        await a.send_typing("C123", metadata=metadata)
        assert a._app.client.agents_sessions_setStatus.await_count == 2

    @pytest.mark.asyncio
    async def test_failed_processing_is_retried_on_the_next_refresh(self):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        a._app.client.agents_sessions_setStatus = AsyncMock(side_effect=[RuntimeError("ratelimited"), None])
        metadata = {"thread_id": "parent_ts"}

        await a.send_typing("C123", metadata=metadata)
        await a.send_typing("C123", metadata=metadata)

        assert a._app.client.agents_sessions_setStatus.await_count == 2

    @pytest.mark.asyncio
    async def test_status_failure_warns_once_per_error(self, caplog):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        a._app.client.agents_sessions_setStatus = AsyncMock(side_effect=RuntimeError("invalid_arguments"))

        with caplog.at_level(logging.DEBUG, logger=_slack_mod.logger.name):
            await a.send_typing("C123", metadata={"thread_id": "t1"})
            await a.send_typing("C123", metadata={"thread_id": "t2"})

        warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "setStatus" in r.getMessage()]
        assert len(warnings) == 1
        assert "invalid_arguments" in warnings[0].getMessage()

    @pytest.mark.asyncio
    async def test_disconnect_ends_sessions_still_processing(self):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        client = a._app.client
        client.agents_sessions_setStatus = AsyncMock()
        await a.send_typing("C123", metadata={"thread_id": "parent_ts"})
        client.agents_sessions_setStatus.reset_mock()

        await a.disconnect()

        client.agents_sessions_setStatus.assert_awaited_once_with(
            channel_id="C123", thread_ts="parent_ts", status="active")
        assert a._active_status_threads == {}

    @pytest.mark.asyncio
    async def test_thread_title_uses_agents_sessions_rename(self):
        _slack_mod._AGENT_SESSIONS_SUPPORTED = True
        a = self._adapter()
        a.config.extra["assistant_thread_titles"] = True
        a._app.client.agents_sessions_rename = AsyncMock()
        a._app.client.assistant_threads_setTitle = AsyncMock()
        await a._set_assistant_thread_title("D123", "171234.0001", "Summarize the incident")
        a._app.client.agents_sessions_rename.assert_called_once_with(
            channel_id="D123",
            thread_ts="171234.0001",
            title="Summarize the incident",
        )
        a._app.client.assistant_threads_setTitle.assert_not_called()
