"""Readable Slack task-card step titles."""

import pytest

from gateway.run_turn_progress import _task_card_title


@pytest.mark.parametrize(
    "tool_name,args,expected",
    [
        ("mcp__infra__GatewayLogsAggregation", {"aggregations": [{"function": "COUNT"}]}, "infra · GatewayLogsAggregation"),
        ("mcp__grafana__query_prometheus", {"expr": "up"}, "grafana · query_prometheus"),
        ("terminal", {"command": "python3 - <<'PY'\nimport json\nprint(1)\nPY"}, "Running python3 - <<'PY' …"),
        ("terminal", {"command": "git log --oneline -5"}, "Running git log --oneline -5"),
        ("execute_code", {"code": "\n\nfrom hermes_tools import terminal\nprint(terminal('ls'))"}, "Running code from hermes_tools import terminal …"),
        ("session_search", {"query": "6d0eZbR4k"}, "Searching past sessions"),
        ("web_search", {"query": "alpha"}, "Searching the web for alpha"),
        ("custom_tool", {"query": "x"}, "custom_tool - x"),
        ("custom_tool", {}, "custom_tool"),
    ],
)
def test_task_card_title(tool_name, args, expected):
    assert _task_card_title(tool_name, args) == expected


def test_task_card_title_caps_long_previews():
    title = _task_card_title("terminal", {"command": "echo " + "x" * 200})

    assert title.startswith("Running echo ")
    assert title.endswith("…")
    assert len(title) <= len("Running ") + 64
