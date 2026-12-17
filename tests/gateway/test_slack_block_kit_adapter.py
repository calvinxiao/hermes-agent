"""Integration tests: SlackAdapter wiring of Block Kit into send paths.

Verifies the opt-in behaviour contract:
  * rich_blocks off (default)  => no ``blocks`` kwarg, plain ``text`` only
  * rich_blocks on             => ``blocks`` present AND ``text`` fallback set
  * edit_message: blocks only on finalize (streaming edits stay plain)
  * multi-chunk (>39k) messages fall back to plain text
"""

from unittest.mock import AsyncMock, MagicMock, call

import pytest

from gateway.config import PlatformConfig
from plugins.platforms.slack.adapter import SlackAdapter


def _make_adapter(extra=None):
    config = PlatformConfig(enabled=True, token="xoxb-fake", extra=extra or {})
    a = SlackAdapter(config)
    a._app = MagicMock()
    client = AsyncMock()
    client.chat_postMessage = AsyncMock(return_value={"ts": "111.222"})
    client.chat_update = AsyncMock(return_value={"ts": "111.222"})
    a._get_client = MagicMock(return_value=client)
    a.stop_typing = AsyncMock()
    a._running = True
    return a, client


RICH_MD = "# Title\n\n- a\n  - nested\n\n---\n\nbody text"
RICH_TABLE_MD = (
    "| Item | Status | Note |\n"
    "|---|---:|---|\n"
    "| Hermes | ok | table |"
)


class SlackRejectedBlocks(Exception):
    def __init__(self, error="invalid_blocks"):
        super().__init__(f"Slack API rejected blocks: {error}")
        self.response = {"error": error}


def _slack_connection_key():
    from aiohttp.client_reqrep import ConnectionKey

    return ConnectionKey(
        host="slack.com",
        port=443,
        is_ssl=True,
        ssl=True,
        proxy=None,
        proxy_auth=None,
        proxy_headers_hash=None,
    )


class TestSendMessageBlocks:
    @pytest.mark.asyncio
    async def test_disabled_by_default_no_blocks(self):
        adapter, client = _make_adapter()
        await adapter.send("C1", RICH_MD)
        kwargs = client.chat_postMessage.await_args.kwargs
        assert "blocks" not in kwargs
        assert kwargs["text"]  # plain text still sent

    @pytest.mark.asyncio
    async def test_unfurl_config_suppresses_previews_without_changing_link_text(self):
        adapter, client = _make_adapter(
            {"unfurl_links": False, "unfurl_media": False}
        )
        content = "[Hermes](https://example.com/hermes)"

        await adapter.send("C1", content)

        kwargs = client.chat_postMessage.await_args.kwargs
        assert kwargs["text"] == "<https://example.com/hermes|Hermes>"
        assert kwargs["unfurl_links"] is False
        assert kwargs["unfurl_media"] is False


    @pytest.mark.asyncio
    async def test_enabled_but_unrenderable_falls_back_to_text(self):
        # 60 dividers -> renderer returns None -> no blocks kwarg, text stands
        adapter, client = _make_adapter({"rich_blocks": True})
        await adapter.send("C1", "\n\n".join(["---"] * 60))
        kwargs = client.chat_postMessage.await_args.kwargs
        assert "blocks" not in kwargs
        assert kwargs["text"]


    @pytest.mark.asyncio
    async def test_feedback_buttons_opt_in_appended_to_blocks(self):
        adapter, client = _make_adapter({"rich_blocks": True, "feedback_buttons": True})

        await adapter.send("C1", "final answer")

        blocks = client.chat_postMessage.await_args.kwargs["blocks"]
        feedback = blocks[-1]
        assert feedback["type"] == "context_actions"
        assert feedback["elements"][0]["type"] == "feedback_buttons"
        assert feedback["elements"][0]["action_id"] == "hermes_feedback"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "error", ["msg_blocks_too_long", "invalid_blocks", "msg_too_long", "too_many_blocks"])
    async def test_block_rejection_retries_send_without_blocks(self, error):
        # Slack rejects an oversized/invalid Block Kit payload while the plain
        # ``text`` (<= MAX_MESSAGE_LENGTH) is still deliverable: the send must
        # retry once without ``blocks`` instead of dropping the whole reply.
        adapter, client = _make_adapter({"rich_blocks": True})
        client.chat_postMessage = AsyncMock(
            side_effect=[SlackRejectedBlocks(error), {"ts": "111.222"}]
        )

        result = await adapter.send("C1", RICH_MD)

        assert result.success is True
        assert client.chat_postMessage.await_count == 2
        first = client.chat_postMessage.await_args_list[0].kwargs
        second = client.chat_postMessage.await_args_list[1].kwargs
        assert first.get("blocks")
        assert "blocks" not in second
        assert second["text"] == first["text"]

    @pytest.mark.asyncio
    async def test_unrelated_slack_error_is_not_retried_without_blocks(self):
        adapter, client = _make_adapter({"rich_blocks": True})
        client.chat_postMessage = AsyncMock(
            side_effect=SlackRejectedBlocks("channel_not_found")
        )

        result = await adapter.send("C1", RICH_MD)

        assert result.success is False
        assert client.chat_postMessage.await_count == 1


class TestEditMessageBlocks:
    @pytest.mark.asyncio
    async def test_intermediate_edit_no_blocks(self):
        adapter, client = _make_adapter({"rich_blocks": True})
        await adapter.edit_message("C1", "111.222", RICH_MD, finalize=False)
        kwargs = client.chat_update.await_args.kwargs
        assert "blocks" not in kwargs
        assert kwargs["text"]

    @pytest.mark.asyncio
    async def test_finalize_edit_gets_blocks(self):
        adapter, client = _make_adapter({"rich_blocks": True})
        await adapter.edit_message("C1", "111.222", RICH_MD, finalize=True)
        kwargs = client.chat_update.await_args.kwargs
        assert kwargs.get("blocks")
        assert kwargs["text"]


    @pytest.mark.asyncio
    async def test_block_rejection_retries_edit_without_blocks_using_workspace_client(self):
        adapter, client = _make_adapter({"rich_blocks": True})
        client.chat_update = AsyncMock(
            side_effect=[SlackRejectedBlocks("invalid_blocks"), {"ts": "111.222"}]
        )

        result = await adapter.edit_message(
            "C1",
            "111.222",
            RICH_TABLE_MD,
            finalize=True,
            metadata={"team_id": "T_SECONDARY"},
        )

        assert result.success is True
        assert adapter._get_client.call_args_list == [
            call("C1", team_id="T_SECONDARY"),
            call("C1", team_id="T_SECONDARY"),
        ]
        assert client.chat_update.await_count == 2
        first = client.chat_update.await_args_list[0].kwargs
        second = client.chat_update.await_args_list[1].kwargs
        assert first.get("blocks")
        assert second["blocks"] == []
        assert second["text"]

    @pytest.mark.asyncio
    async def test_timeout_error_on_edit_is_retryable_transient(self):
        adapter, client = _make_adapter()
        client.chat_update = AsyncMock(side_effect=TimeoutError("timed out"))

        result = await adapter.edit_message("C1", "111.222", RICH_MD, finalize=True)

        assert result.success is False
        assert result.retryable is True
        assert result.error_kind == "transient"


# ---------------------------------------------------------------------------
# markdown_blocks mode — Slack's native ``markdown`` Block Kit block (#8552)
# ---------------------------------------------------------------------------


class TestMarkdownBlockMode:
    """Opt-in ``markdown_blocks`` renders raw standard markdown via Slack's
    native ``markdown`` block, keeping the mrkdwn ``text`` fallback."""


    @pytest.mark.asyncio
    async def test_enabled_sends_markdown_block_with_raw_content(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        await adapter.send("C1", RICH_TABLE_MD)
        kwargs = client.chat_postMessage.await_args.kwargs
        blocks = kwargs["blocks"]
        assert blocks[0]["type"] == "markdown"
        # RAW standard markdown, not mrkdwn-converted — Slack translates it
        assert blocks[0]["text"] == RICH_TABLE_MD
        # mrkdwn fallback text is still present for notifications/search
        assert kwargs["text"]


    @pytest.mark.asyncio
    async def test_edit_finalize_uses_markdown_block(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        await adapter.edit_message("C1", "111.222", RICH_TABLE_MD, finalize=True)
        kwargs = client.chat_update.await_args.kwargs
        assert kwargs["blocks"][0]["type"] == "markdown"
        assert kwargs["blocks"][0]["text"] == RICH_TABLE_MD




# ---------------------------------------------------------------------------
# markdown_blocks + content over the 12k markdown-block cap (#92 follow-up)
# ---------------------------------------------------------------------------


def _long_markdown_report():
    """~30k chars: headed sections of paragraphs, a fenced code block and a table."""
    para = "Plain paragraph text that explains the finding in a sentence or two. " * 20
    table = "\n".join(
        ["| Store | Orders | Status |", "|---|---:|---|"]
        + [f"| store-{i:03d} | {i * 7} | ok |" for i in range(120)])
    code = "```python\n" + "\n".join(f"print('line {i}')" for i in range(150)) + "\n```"
    sections = []
    for n in range(6):
        sections.append(f"## Section {n}\n\n{para}\n\n{para}\n\n{para}")
        if n == 2:
            sections.append(table)
        if n == 4:
            sections.append(code)
    return "# Daily report\n\n" + "\n\n".join(sections), table, code


class TestMarkdownBlockSplitting:
    """Over ``_MARKDOWN_BLOCK_MAX`` the native markdown layout is kept by posting several
    messages, each with its own ``markdown`` block, instead of degrading to mrkdwn text."""

    @pytest.mark.asyncio
    async def test_long_markdown_is_split_into_several_markdown_block_messages(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        content, _, _ = _long_markdown_report()
        assert len(content) > SlackAdapter._MARKDOWN_BLOCK_MAX * 2

        result = await adapter.send(
            "C1", content, metadata={"thread_id": "999.000"})

        assert result.success
        posts = [c.kwargs for c in client.chat_postMessage.await_args_list]
        assert len(posts) >= 3
        for kwargs in posts:
            md = [b for b in kwargs["blocks"] if b["type"] == "markdown"]
            assert len(md) == 1
            assert len(md[0]["text"]) <= SlackAdapter._MARKDOWN_BLOCK_MAX
            assert kwargs["text"]
            assert kwargs.get("thread_ts") == "999.000"
        # Nothing lost or duplicated: the parts are the original, cut only at blank lines.
        texts = [k["blocks"][0]["text"] for k in posts]
        assert "".join(t.replace("\n", "") for t in texts) == content.replace("\n", "")

    @pytest.mark.asyncio
    async def test_table_and_code_fence_are_not_cut(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        content, table, code = _long_markdown_report()

        await adapter.send("C1", content)

        texts = [c.kwargs["blocks"][0]["text"] for c in client.chat_postMessage.await_args_list]
        assert sum(table in t for t in texts) == 1
        assert sum(code in t for t in texts) == 1
        for t in texts:
            assert t.count("```") % 2 == 0  # every part opens and closes its fences

    @pytest.mark.asyncio
    async def test_parts_start_at_headings_not_orphaning_them(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        content, _, _ = _long_markdown_report()

        await adapter.send("C1", content)

        texts = [c.kwargs["blocks"][0]["text"] for c in client.chat_postMessage.await_args_list]
        for t in texts:
            assert not t.rstrip().splitlines()[-1].startswith("#")

    @pytest.mark.asyncio
    async def test_feedback_buttons_only_on_last_part(self):
        adapter, client = _make_adapter({"markdown_blocks": True, "feedback_buttons": True})
        content, _, _ = _long_markdown_report()

        await adapter.send("C1", content)

        posts = [c.kwargs for c in client.chat_postMessage.await_args_list]
        has_feedback = [any(b["type"] == "context_actions" for b in k["blocks"]) for k in posts]
        assert has_feedback == [False] * (len(posts) - 1) + [True]

    @pytest.mark.asyncio
    async def test_reply_broadcast_only_on_first_part(self):
        adapter, client = _make_adapter({"markdown_blocks": True, "reply_broadcast": True})
        content, _, _ = _long_markdown_report()

        await adapter.send("C1", content, metadata={"thread_id": "999.000"})

        posts = [c.kwargs for c in client.chat_postMessage.await_args_list]
        assert [k.get("reply_broadcast", False) for k in posts] == [True] + [False] * (len(posts) - 1)

    @pytest.mark.asyncio
    async def test_short_markdown_still_one_message(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        await adapter.send("C1", RICH_TABLE_MD)
        assert client.chat_postMessage.await_count == 1

    @pytest.mark.asyncio
    async def test_long_content_without_markdown_blocks_is_unchanged(self):
        adapter, client = _make_adapter({"rich_blocks": True})
        content, _, _ = _long_markdown_report()
        await adapter.send("C1", content)
        assert client.chat_postMessage.await_count == 1


class TestSplitMarkdownForBlocks:
    def test_oversized_table_repeats_header_in_each_part(self):
        from plugins.platforms.slack.adapter import split_markdown_for_blocks

        header = "| a | b |\n|---|---|"
        table = header + "\n" + "\n".join(f"| {i} | {'x' * 40} |" for i in range(400))
        parts = split_markdown_for_blocks(table, 5000)
        assert len(parts) > 1
        for p in parts:
            assert len(p) <= 5000
            assert p.startswith(header + "\n")
        rows = [r for p in parts for r in p.splitlines()[2:]]
        assert rows == table.splitlines()[2:]

    def test_oversized_code_fence_is_refenced_in_each_part(self):
        from plugins.platforms.slack.adapter import split_markdown_for_blocks

        code = "```sql\n" + "\n".join(f"SELECT {i} FROM t;" for i in range(800)) + "\n```"
        parts = split_markdown_for_blocks("intro\n\n" + code, 5000)
        assert len(parts) > 1
        for p in parts:
            assert len(p) <= 5000
        for p in parts[1:]:
            assert p.startswith("```sql\n") and p.endswith("\n```")

    def test_fits_returns_content_unchanged(self):
        from plugins.platforms.slack.adapter import split_markdown_for_blocks

        assert split_markdown_for_blocks("# t\n\nbody", 100) == ["# t\n\nbody"]


# Each ``&`` becomes ``&amp;`` in the mrkdwn fallback: an 11.5k part formats to ~40k+.
_AMP_HEAVY = "\n\n".join("\n".join("&" * 100 for _ in range(40)) for _ in range(8))


class TestMarkdownBlockSplittingReviewFixes:
    def test_oversized_table_without_leading_pipes_repeats_header(self):
        from plugins.platforms.slack.adapter import split_markdown_for_blocks

        header = "Name | Value\n--- | ---"
        rows = [f"row-{i} | {'v' * 40}" for i in range(400)]
        content = "Intro paragraph.\n\n" + header + "\n" + "\n".join(rows) + "\n\nOutro."
        parts = split_markdown_for_blocks(content, 5000)
        table_parts = [p for p in parts if "row-" in p]
        assert len(table_parts) > 1
        for p in table_parts:
            assert len(p) <= 5000
            assert header + "\n" in p
        got = [r for p in table_parts for r in p.splitlines() if r.startswith("row-")]
        assert got == rows

    @pytest.mark.asyncio
    async def test_escape_inflated_fallback_text_is_never_truncated(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        content = _AMP_HEAVY
        from plugins.platforms.slack.adapter import split_markdown_for_blocks

        naive = split_markdown_for_blocks(content, adapter._MARKDOWN_BLOCK_MAX)
        assert any(len(adapter.format_message(p)) > adapter.MAX_MESSAGE_LENGTH for p in naive)

        await adapter.send("C1", content)

        posts = [c.kwargs for c in client.chat_postMessage.await_args_list]
        for kwargs in posts:
            assert len(kwargs["text"]) <= adapter.MAX_MESSAGE_LENGTH
            assert kwargs["blocks"][0]["type"] == "markdown"
        sent = "".join(k["text"] for k in posts)
        assert sent.count("&amp;") == content.count("&")

    @pytest.mark.asyncio
    async def test_rejected_blocks_still_deliver_complete_text(self):
        adapter, client = _make_adapter({"markdown_blocks": True})
        content = _AMP_HEAVY

        async def post(**kwargs):
            if "blocks" in kwargs:
                raise SlackRejectedBlocks()
            return {"ts": "111.222"}

        client.chat_postMessage = AsyncMock(side_effect=post)
        result = await adapter.send("C1", content)

        assert result.success
        delivered = [
            c.kwargs["text"] for c in client.chat_postMessage.await_args_list
            if "blocks" not in c.kwargs]
        assert "".join(delivered).count("&amp;") == content.count("&")
