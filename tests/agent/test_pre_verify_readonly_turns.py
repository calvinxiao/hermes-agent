"""``pre_verify`` on read-only turns (``agent.pre_verify_on_readonly_turns``), and the answer a
``pre_verify`` hook sends back is never delivered as an interim message (hooks.md § pre_verify).

Regression for AfterShip/hermes-agent fork intent #38: investigation turns edit no file, so the
hook never fired, and a hook that did fire still let the unfinished answer reach Slack.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from gateway.platforms.api_server import APIServerAdapter
from hermes_constants import get_hermes_home
from run_agent import AIAgent


def _response(content):
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        model="test/model",
        usage=None,
    )


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    monkeypatch.setenv("HERMES_VERIFY_ON_STOP", "0")
    with (
        patch("tools.schemas.get_tool_definitions", return_value=[]),
        patch("tools.schemas.check_toolset_requirements", return_value={}),
        patch("agent.process_bootstrap.OpenAI"),
    ):
        instance = AIAgent(
            session_id="pre-verify-readonly-test",
            api_key="test-key",
            base_url="https://example.invalid/v1",
            provider="openai-compat",
            model="test/model",
            max_iterations=3,
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=True,
        )
    instance._cached_system_prompt = "stable test prompt"
    instance._session_db = None
    instance.save_trajectories = False
    instance.compression_enabled = False
    instance._cleanup_task_resources = lambda *_a, **_kw: None
    instance._save_trajectory = lambda *_a, **_kw: None
    instance._handle_max_iterations = MagicMock(return_value="replacement summary")
    return instance


def _write_config(text):
    home = get_hermes_home()
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(text, encoding="utf-8")


USER_MESSAGE = "investigate POM-18669"


def _run(agent, answers, *, edits=None, nudges=1):
    """Run one turn; the hook sends the first ``nudges`` answers back. Returns (result, hook
    calls, interim texts)."""
    replies = iter(answers)

    def model_call(_api_kwargs):
        if edits:
            agent._turn_file_mutation_paths = set(edits)
        return _response(next(replies))

    agent._interruptible_api_call = model_call
    interim = []
    agent.interim_assistant_callback = lambda text, **_kw: interim.append(text)
    calls = []

    def invoke_hook(name, **kwargs):
        if name != "pre_verify":
            return []
        calls.append(kwargs)
        if kwargs["attempt"] < nudges:
            return [{"action": "continue", "message": "read the POM-18669 release record first"}]
        return []

    with (
        patch("hermes_cli.plugins.has_hook", side_effect=lambda name: name == "pre_verify"),
        patch("hermes_cli.plugins.invoke_hook", side_effect=invoke_hook),
    ):
        result = agent.run_conversation(USER_MESSAGE)
    return result, calls, interim


def test_readonly_turn_fires_pre_verify_when_enabled(agent):
    _write_config("agent:\n  pre_verify_on_readonly_turns: true\n")

    result, calls, interim = _run(agent, ["gap: release record not verified", "read it: v2.3.1"])

    assert [c["changed_paths"] for c in calls] == [[], []]
    assert calls[0]["final_response"] == "gap: release record not verified"
    assert result["final_response"] == "read it: v2.3.1"
    assert interim == []


def test_readonly_turn_skips_pre_verify_by_default(agent):
    result, calls, _interim = _run(agent, ["gap: release record not verified", "unused"])

    assert calls == []
    assert result["final_response"] == "gap: release record not verified"


def test_pre_verify_continue_never_surfaces_the_sent_back_answer(agent):
    result, calls, interim = _run(agent, ["done, untested", "done, tests pass"], edits={"a.py"})

    assert [c["changed_paths"] for c in calls] == [["a.py"], ["a.py"]]
    assert interim == []
    assert result["final_response"] == "done, tests pass"


def _run_transcript(result):
    """What an API-server client gets on ``run.completed``."""
    turn = APIServerAdapter._turn_transcript_messages([], USER_MESSAGE, result)
    return [message.get("content") for message in turn if message.get("role") == "assistant"]


def test_sent_back_answer_is_hidden_from_the_run_transcript(agent):
    result, _calls, _interim = _run(agent, ["done, untested", "done, tests pass"], edits={"a.py"})

    assert _run_transcript(result) == ["done, tests pass"]
    # The model still saw its first answer: the row stays in history.
    assert [m.get("content") for m in result["messages"] if m.get("role") == "assistant"] == [
        "done, untested", "done, tests pass",
    ]


def test_budget_fallback_publishes_the_sent_back_answer_visibly(agent):
    agent.max_iterations = 1
    agent.iteration_budget.max_total = 1

    result, _calls, interim = _run(agent, ["done, untested"], edits={"a.py"}, nudges=99)

    assert result["final_response"] == "done, untested"
    assert result["turn_exit_reason"] == "max_iterations_reached(1/1)"
    assert interim == []
    assert _run_transcript(result) == ["done, untested"]
