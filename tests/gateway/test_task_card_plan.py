"""Slack task cards show the turn's todo list as a plan."""

import json
import queue
from types import SimpleNamespace

from agent.i18n import t
from gateway.run_turn_progress import GatewayTurnProgressMixin
from gateway.task_card_plan import _PLAN_MAX_ROWS, PlanCardState
from gateway.task_card_plan import todo_plan_event as _todo_plan_event
from plugins.platforms.slack.adapter import SlackAdapter

State = PlanCardState

TODOS = [
    {"id": "1", "content": "确认 CLI", "status": "completed"},
    {"id": "2", "content": "定位环境", "status": "in_progress"},
    {"id": "3", "content": "添加成员", "status": "pending"},
    {"id": "4", "content": "旧方案", "status": "cancelled"},
]
WRITE = {"todos": TODOS}


def _todo_result(todos):
    return json.dumps({"todos": todos, "revision": 1, "summary": {}}, ensure_ascii=False)


def _plan(st, todos):
    return st.apply_event({"type": "todo.updated", "todos": todos})


def _started(st, call_id, title="Running ls"):
    return st.apply_event({"type": "tool.started", "tool_call_id": call_id, "tool_name": "terminal", "title": title})


def _completed(st, call_id):
    return st.apply_event({"type": "tool.completed", "tool_call_id": call_id, "tool_name": "terminal"})


def _cancelled(title):
    return t("gateway.progress.plan_item_cancelled", title=title)


def test_todo_write_becomes_plan_event():
    event = _todo_plan_event("todo_list", WRITE, _todo_result(TODOS), is_error=False)

    assert event == {"type": "todo.updated", "todos": TODOS}


def test_no_plan_event_for_reads_other_tools_failures_or_garbage():
    # A read returns the stored list too, which may be an earlier turn's.
    assert _todo_plan_event("todo_list", {}, _todo_result(TODOS), is_error=False) is None
    assert _todo_plan_event("todo_list", None, _todo_result(TODOS), is_error=False) is None
    assert _todo_plan_event("terminal", WRITE, _todo_result(TODOS), is_error=False) is None
    assert _todo_plan_event("todo_list", WRITE, _todo_result(TODOS), is_error=True) is None
    assert _todo_plan_event("todo_list", WRITE, "not json", is_error=False) is None


class _Runner(GatewayTurnProgressMixin):
    def __init__(self):
        self._ctx = SimpleNamespace(progress_queue=queue.Queue())

    def _native_card_gate(self):
        return True


def test_complete_callback_queues_a_plan_only_for_a_write():
    runner = _Runner()
    runner.native_tool_complete_callback("c1", "todo_list", {}, _todo_result(TODOS))
    runner.native_tool_complete_callback("c2", "todo_list", WRITE, _todo_result(TODOS))

    events = [runner._ctx.progress_queue.get_nowait() for _ in range(runner._ctx.progress_queue.qsize())]
    assert [(event["type"], event.get("tool_call_id")) for event in events] == [
        ("tool.completed", "c1"), ("tool.completed", "c2"), ("todo.updated", None)]


def test_plan_replaces_tool_rows_and_counts_progress():
    st = State(adapter=None)
    _started(st, "c1")
    _completed(st, "c1")

    assert _plan(st, TODOS) is True
    assert st.visible_tasks() == [
        {"id": "todo_1", "title": "确认 CLI", "status": "complete"},
        {"id": "todo_2", "title": "定位环境", "status": "in_progress"},
        {"id": "todo_3", "title": "添加成员", "status": "pending"},
    ]
    assert st.title() == t("gateway.progress.plan_card_title", done=1, total=3)


def test_tool_row_running_when_the_plan_takes_over_still_gets_its_completion():
    st = State(adapter=None)
    _started(st, "c1")
    _plan(st, TODOS)

    assert [task["id"] for task in st.visible_tasks()] == ["c1", "todo_1", "todo_2", "todo_3"]
    assert _completed(st, "c1") is True
    assert st.visible_tasks()[0] == {"id": "c1", "title": "Running ls", "status": "complete"}


def test_tool_calls_after_the_plan_do_not_republish_it():
    st = State(adapter=None)
    _plan(st, TODOS)

    assert _started(st, "c2") is False
    assert _completed(st, "c2") is False
    assert [task["id"] for task in st.visible_tasks()] == ["todo_1", "todo_2", "todo_3"]


def test_unchanged_plan_write_does_not_republish():
    st = State(adapter=None)
    _plan(st, TODOS)

    assert _plan(st, TODOS) is False


def test_item_cancelled_after_it_was_shown_ends_as_cancelled_row():
    st = State(adapter=None)
    _plan(st, TODOS)
    _plan(st, [TODOS[0], TODOS[1], {**TODOS[2], "status": "cancelled"}, {"id": "5", "content": "新方案", "status": "pending"}])

    assert st.visible_tasks() == [
        {"id": "todo_1", "title": "确认 CLI", "status": "complete"},
        {"id": "todo_2", "title": "定位环境", "status": "in_progress"},
        {"id": "todo_3", "title": _cancelled("添加成员"), "status": "complete"},
        {"id": "todo_5", "title": "新方案", "status": "pending"},
    ]
    assert st.title() == t("gateway.progress.plan_card_title", done=1, total=3)


def test_replacing_write_ends_unfinished_dropped_items_but_keeps_finished_ones():
    st = State(adapter=None)
    _plan(st, TODOS)
    _plan(st, [{"id": "9", "content": "重新开始", "status": "in_progress"}])

    assert st.visible_tasks() == [
        {"id": "todo_1", "title": "确认 CLI", "status": "complete"},
        {"id": "todo_2", "title": _cancelled("定位环境"), "status": "complete"},
        {"id": "todo_3", "title": _cancelled("添加成员"), "status": "complete"},
        {"id": "todo_9", "title": "重新开始", "status": "in_progress"},
    ]
    assert st.title() == t("gateway.progress.plan_card_title", done=0, total=1)


def test_item_cancelled_before_it_was_shown_never_appears():
    st = State(adapter=None)
    _plan(st, TODOS)

    assert "todo_4" not in [task["id"] for task in st.visible_tasks()]


def test_cancelled_item_brought_back_is_live_again():
    st = State(adapter=None)
    _plan(st, TODOS)
    _plan(st, [TODOS[0], TODOS[1], {**TODOS[2], "status": "cancelled"}])
    _plan(st, TODOS)

    assert st.visible_tasks()[2] == {"id": "todo_3", "title": "添加成员", "status": "pending"}


def test_long_plan_is_capped_and_shown_rows_stay():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(20)]
    st = State(adapter=None)
    _plan(st, todos)

    assert len(st.visible_tasks()) == _PLAN_MAX_ROWS
    assert st.title() == t("gateway.progress.plan_card_title", done=0, total=20)
    # The active item moving to the front of the list does not push a shown row off the card.
    _plan(st, [{**todos[15], "status": "in_progress"}, *todos[:15], *todos[16:]])
    # The running item goes on over the cap; no shown row is pushed off.
    assert [task["id"] for task in st.visible_tasks()] == [f"todo_{i}" for i in range(_PLAN_MAX_ROWS)] + ["todo_15"]


def _sent(st, todos):
    """A todo write the consumer publishes when it changed the card."""
    changed = _plan(st, todos)
    if changed:
        st.mark_published()
    return changed


def _steps(n, k):
    return [{"id": str(i), "content": f"step {i}", "status": "completed" if i < k else "in_progress" if i == k else "pending"}
            for i in range(n)]


def test_long_plan_worked_in_order_always_shows_the_active_item_and_settles():
    for n in (20, 30, 60):
        st = State(adapter=None)
        _sent(st, _steps(n, -1))
        for k in range(n):
            _sent(st, _steps(n, k))

            rows = st.visible_tasks()
            assert {"id": f"todo_{k}", "title": f"step {k}", "status": "in_progress"} in rows, (n, k)
            assert len(rows) <= _PLAN_MAX_ROWS
            # The same list again settles: a row that just went out finished may hand its slot to
            # the next pending item once, and a finished item never takes a slot back.
            _sent(st, _steps(n, k))
            assert _sent(st, _steps(n, k)) is False, (n, k)


def test_new_item_takes_the_slot_of_a_row_already_sent_finished():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS)]
    new = {"id": "new", "content": "替代方案", "status": "in_progress"}
    st = State(adapter=None)
    _sent(st, todos)
    todos[0] = {**todos[0], "status": "cancelled"}
    _sent(st, todos)  # row 0 goes out as cancelled
    todos[1] = {**todos[1], "status": "completed"}
    _sent(st, [*todos, new])

    ids = [task["id"] for task in st.visible_tasks()]
    assert "todo_new" in ids and "todo_0" not in ids and "todo_1" in ids


def test_row_finished_but_not_yet_sent_keeps_its_slot():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS)]
    new = {"id": "new", "content": "替代方案", "status": "pending"}
    st = State(adapter=None)
    _sent(st, todos)
    todos[0] = {**todos[0], "status": "completed"}
    _sent(st, [*todos, new])
    ids = [task["id"] for task in st.visible_tasks()]
    assert "todo_new" not in ids and {"id": "todo_0", "title": "step 0", "status": "complete"} in st.visible_tasks()

    _sent(st, [*todos, new])
    ids = [task["id"] for task in st.visible_tasks()]
    assert "todo_new" in ids and "todo_0" not in ids


def test_a_failed_publish_does_not_free_a_slot():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS)]
    new = {"id": "new", "content": "替代方案", "status": "pending"}
    st = State(adapter=None)
    _sent(st, todos)
    todos[0] = {**todos[0], "status": "completed"}
    _plan(st, todos)  # changed, but never went out
    _plan(st, [*todos, new])

    assert "todo_new" not in [task["id"] for task in st.visible_tasks()]


def test_finished_item_never_takes_a_slot_past_the_cap():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS)]
    st = State(adapter=None)
    _sent(st, todos)
    todos = [{**item, "status": "completed"} for item in todos]
    _sent(st, todos)
    late_done = {"id": "late", "content": "补记的已完成项", "status": "completed"}

    _sent(st, [*todos, late_done])  # the title now counts it
    assert "todo_late" not in [task["id"] for task in st.visible_tasks()]
    assert _sent(st, [*todos, late_done]) is False


def test_running_item_takes_a_free_slot_before_pending_and_rows_keep_list_order():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS + 3)]
    todos[-1] = {**todos[-1], "status": "in_progress"}
    st = State(adapter=None)
    _sent(st, todos)

    ids = [task["id"] for task in st.visible_tasks()]
    assert f"todo_{_PLAN_MAX_ROWS + 2}" in ids
    assert ids == sorted(ids, key=lambda row_id: int(row_id.split("_")[1]))


def test_finished_row_reopened_by_this_write_is_not_given_away():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS)]
    new = {"id": "new", "content": "替代方案", "status": "pending"}
    st = State(adapter=None)
    _sent(st, todos)
    todos[0] = {**todos[0], "status": "completed"}
    _sent(st, todos)  # row 0 goes out as complete
    todos[0] = {**todos[0], "status": "in_progress"}
    _sent(st, [*todos, new])

    assert {"id": "todo_0", "title": "step 0", "status": "in_progress"} in st.visible_tasks()


def test_cancel_and_replace_churn_keeps_every_live_item_on_the_card():
    items = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(6)]
    st = State(adapter=None)
    _sent(st, items)
    for k in range(10):
        items = [{**item, "status": "cancelled"} if item["id"] == str(k) else item for item in items]
        items.append({"id": f"r{k}", "content": f"replacement {k}", "status": "pending"})
        _sent(st, items)

    shown = {task["id"] for task in st.visible_tasks()}
    assert all(f"todo_{item['id']}" in shown for item in items if item["status"] != "cancelled")


def test_carried_tool_row_is_dropped_only_after_its_completion_went_out():
    st = State(adapter=None)
    _started(st, "c1")
    _sent(st, TODOS)
    assert _completed(st, "c1") is True
    # A batch drained on cancel applies more events before it publishes: nothing is dropped yet.
    st.apply_event(_event("started", "t9", "todo_list"))
    assert st.visible_tasks()[0] == {"id": "c1", "title": "Running ls", "status": "complete"}

    st.mark_published()
    assert "c1" not in [task["id"] for task in st.visible_tasks()]


def test_completion_drained_with_the_plan_write_still_goes_out():
    st = State(adapter=None)
    _started(st, "c1")
    st.mark_published()
    _completed(st, "c1")  # drained in the same batch as the write below, never published alone
    _plan(st, TODOS)

    assert st.visible_tasks()[0] == {"id": "c1", "title": "Running ls", "status": "complete"}


def test_cleared_plan_rows_go_out_once_more_then_drop():
    st = State(adapter=None)
    _sent(st, TODOS)
    _plan(st, [])
    _started(st, "c1")  # same drained batch: the cleared rows are still in the frame
    assert [task["id"] for task in st.visible_tasks()] == ["todo_1", "todo_2", "todo_3", "c1"]

    st.mark_published()
    assert [task["id"] for task in st.visible_tasks()] == ["c1"]


def test_cleared_plan_keeps_sending_a_carried_tool_row_still_running():
    st = State(adapter=None)
    _started(st, "c1", "slow")
    _sent(st, TODOS)
    for i in range(2, 11):
        _started(st, f"c{i}")
        _completed(st, f"c{i}")
    _sent(st, [])

    assert {"id": "c1", "title": "slow", "status": "in_progress"} in st.visible_tasks()
    _completed(st, "c1")
    assert {"id": "c1", "title": "slow", "status": "complete"} in st.visible_tasks()


def test_long_cancelled_title_keeps_its_marker():
    st = State(adapter=None)
    other = {"id": "2", "content": "next", "status": "pending"}
    _sent(st, [{"id": "1", "content": "x" * 300, "status": "pending"}, other])
    _sent(st, [{"id": "1", "content": "x" * 300, "status": "cancelled"}, other])

    title = st.visible_tasks()[0]["title"]
    assert len(title) <= 256 and title.endswith(_cancelled(""))


def test_text_fallback_names_cancelled_rows_cancelled():
    st = State(adapter=None)
    _plan(st, TODOS)
    _plan(st, [TODOS[0], TODOS[1], {**TODOS[2], "status": "cancelled"}])

    assert st.fallback_text().splitlines()[-1] == t(
        "gateway.progress.task_line", title="添加成员", status=t("gateway.progress.task_status_cancelled"))


def test_todo_write_that_changes_nothing_visible_does_not_publish_tool_rows_again():
    st = State(adapter=None)
    _started(st, "c1")

    assert _plan(st, [{"id": "1", "content": "旧方案", "status": "cancelled"}]) is False


def test_without_todos_the_card_shows_tool_rows():
    st = State(adapter=None)
    _started(st, "c1")

    assert st.visible_tasks() == [{"id": "c1", "title": "Running ls", "status": "in_progress"}]
    assert st.title() == t("gateway.progress.task_card_title")


def test_cleared_todo_list_returns_to_tool_rows_and_ends_the_plan_rows():
    st = State(adapter=None)
    _started(st, "c1")
    _plan(st, TODOS)
    _plan(st, [])

    assert st.title() == t("gateway.progress.task_card_title")
    assert st.visible_tasks() == [
        {"id": "todo_1", "title": "确认 CLI", "status": "complete"},
        {"id": "todo_2", "title": _cancelled("定位环境"), "status": "complete"},
        {"id": "todo_3", "title": _cancelled("添加成员"), "status": "complete"},
        {"id": "c1", "title": "Running ls", "status": "in_progress"},
    ]


def test_long_todo_content_fits_slack_title_limit():
    st = State(adapter=None)
    _plan(st, [{"id": "1", "content": "x" * 300, "status": "pending"}])
    assert len(st.visible_tasks()[0]["title"]) <= 256

    _plan(st, [])
    assert len(st.visible_tasks()[0]["title"]) <= 256


def test_slack_keeps_pending_status():
    chunk = SlackAdapter._task_update_chunk({"id": "todo_3", "title": "添加成员", "status": "pending"})

    assert chunk["status"] == "pending"


def _event(kind, call_id, tool_name, title=None):
    return {"type": f"tool.{kind}", "tool_call_id": call_id, "tool_name": tool_name, "title": title or tool_name}


def test_tool_search_and_todo_calls_never_become_rows():
    st = State(adapter=None)
    for call_id, tool_name in (("s1", "tool_search"), ("d1", "tool_describe"), ("t1", "todo_list")):
        assert st.apply_event(_event("started", call_id, tool_name)) is False
        assert st.apply_event(_event("completed", call_id, tool_name)) is False
    _started(st, "c1")

    assert st.visible_tasks() == [{"id": "c1", "title": "Running ls", "status": "in_progress"}]
    assert st.task_order == ["c1"]  # hidden calls take no slot of the tool-row window


def _slack_turn(events):
    """Run the real task-card consumer against a SlackAdapter with a fake client; Slack's calls."""
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from gateway.config import PlatformConfig
    from gateway.run_turn_runner import TurnRunner

    adapter = SlackAdapter(PlatformConfig(extra={"reply_in_thread": False}))
    client = SimpleNamespace(api_call=AsyncMock(side_effect=lambda *a, **kw: {"ts": "900.1"}),
                             chat_postMessage=AsyncMock(), chat_update=AsyncMock())
    adapter._get_client = Mock(return_value=client)
    adapter._app = object()
    progress = queue.Queue()
    for event in events:
        progress.put(event)
    ctx = SimpleNamespace(
        source=SimpleNamespace(chat_id="C1"), _progress_reply_to="100.2", _progress_metadata={"thread_id": "100.1"},
        _cleanup_progress=False, progress_queue=progress, tool_progress_enabled=False, agent_holder=[None],
        _run_still_current=lambda: not progress.empty())
    asyncio.run(TurnRunner(None, ctx)._send_native_task_card_progress(adapter))
    return [(call.args[0], call.kwargs.get("json", {}).get("chunks")) for call in client.api_call.await_args_list]


def test_plan_turn_that_had_to_find_the_todo_tool_shows_only_the_plan():
    todos = [{"id": "1", "content": "查 Python 版本", "status": "in_progress"},
             {"id": "2", "content": "写文件", "status": "pending"}]
    calls = _slack_turn([
        _event("started", "s1", "tool_search"), _event("completed", "s1", "tool_search"),
        _event("started", "d1", "tool_describe"), _event("completed", "d1", "tool_describe"),
        _event("started", "t1", "todo_list"), _event("completed", "t1", "todo_list"),
        {"type": "todo.updated", "todos": todos},
    ])

    assert [name for name, _ in calls] == ["chat.startStream", "chat.appendStream", "chat.stopStream"]
    chunks = calls[1][1]
    assert chunks[0]["title"] == t("gateway.progress.plan_card_title", done=0, total=2)
    assert [chunk["id"] for chunk in chunks[1:]] == ["todo_1", "todo_2"]


def test_turn_with_only_hidden_calls_sends_no_card():
    calls = _slack_turn([_event("started", "s1", "tool_search"), _event("completed", "s1", "tool_search")])

    assert calls == []


def test_carried_row_leaves_the_frame_after_a_real_publish():
    calls = _slack_turn([
        _event("started", "c1", "terminal", "slow job"),
        _event("started", "t1", "todo_list"), _event("completed", "t1", "todo_list"),
        {"type": "todo.updated", "todos": TODOS},
        _event("completed", "c1", "terminal", "slow job"),
        {"type": "todo.updated", "todos": [TODOS[0], {**TODOS[1], "status": "completed"}, TODOS[2]]},
    ])

    frames = [[chunk["id"] for chunk in chunks[1:]] for name, chunks in calls if name == "chat.appendStream"]
    assert frames[-2][0] == "c1"  # its completion went out
    assert "c1" not in frames[-1]


def test_running_item_goes_on_even_when_every_slot_is_unfinished():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS + 2)]
    st = State(adapter=None)
    _sent(st, todos)
    todos[12] = {**todos[12], "status": "in_progress"}
    todos[13] = {**todos[13], "status": "in_progress"}

    assert _sent(st, todos) is True
    ids = [task["id"] for task in st.visible_tasks()]
    assert ids[-2:] == ["todo_12", "todo_13"] and ids[:_PLAN_MAX_ROWS] == [f"todo_{i}" for i in range(_PLAN_MAX_ROWS)]

    # Once the extra rows went out finished, the next write brings the card back under the cap.
    todos[12] = {**todos[12], "status": "completed"}
    todos[13] = {**todos[13], "status": "completed"}
    _sent(st, todos)
    _sent(st, [*todos, {"id": "next", "content": "next", "status": "pending"}])
    assert len(st.visible_tasks()) <= _PLAN_MAX_ROWS


class _TextOnlyAdapter:
    """Native cards always fail; the editable text fallback works."""

    def __init__(self, message_id="m1"):
        self.texts, self.message_id = [], message_id

    async def send_native_task_card_progress(self, **_kw):
        from gateway.platforms.base import SendResult
        return SendResult(success=False, error="card lane down")

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        from gateway.platforms.base import SendResult
        self.texts.append(content)
        return SendResult(success=True, message_id=self.message_id)

    async def edit_message(self, chat_id, message_id, content, metadata=None):
        from gateway.platforms.base import SendResult
        self.texts.append(content)
        return SendResult(success=True, message_id=message_id)


def _text_turn(events, message_id="m1"):
    import asyncio

    from gateway.run_turn_runner import TurnRunner

    adapter, progress = _TextOnlyAdapter(message_id), queue.Queue()
    for event in events:
        progress.put(event)
    ctx = SimpleNamespace(
        source=SimpleNamespace(chat_id="C1"), _progress_reply_to="100.2", _progress_metadata={"thread_id": "100.1"},
        _cleanup_progress=False, progress_queue=progress, tool_progress_enabled=True, agent_holder=[None],
        _run_still_current=lambda: not progress.empty())
    asyncio.run(TurnRunner(None, ctx)._send_native_task_card_progress(adapter))
    return adapter.texts


def test_text_fallback_moves_a_long_plan_along():
    events = [_event("started", "c0", "terminal")]
    for k in range(16):
        events.append({"type": "todo.updated", "todos": _steps(16, k)})
    texts = _text_turn(events)

    assert "step 15" in texts[-1]


def test_text_fallback_keeps_a_cleared_plan_as_the_card_would():
    # With no message id to edit, every update is a fresh send; both paths count as sent.
    for message_id in ("m1", None):
        texts = _text_turn([
            _event("started", "c0", "terminal"),
            {"type": "todo.updated", "todos": TODOS},
            {"type": "todo.updated", "todos": []},
            _event("started", "c1", "terminal", "next tool"),
        ], message_id)

        last = texts[-1]
        assert t("gateway.progress.task_card_title") in last and "next tool" in last, message_id
        assert t("gateway.progress.task_line", title="定位环境", status=t("gateway.progress.task_status_cancelled")) in last


def test_text_fallback_keeps_rows_that_left_a_long_plan():
    todos = [{"id": str(i), "content": f"step {i}", "status": "pending"} for i in range(_PLAN_MAX_ROWS + 4)]
    events = [_event("started", "c0", "terminal"), {"type": "todo.updated", "todos": list(todos)}]
    todos[1] = {**todos[1], "status": "cancelled"}
    events.append({"type": "todo.updated", "todos": list(todos)})
    for k in (0, 2, 3, 4):
        todos[k] = {**todos[k], "status": "completed"}
        events.append({"type": "todo.updated", "todos": list(todos)})
    todos[_PLAN_MAX_ROWS + 3] = {**todos[_PLAN_MAX_ROWS + 3], "status": "in_progress"}
    events.append({"type": "todo.updated", "todos": list(todos)})
    events.append({"type": "todo.updated", "todos": list(todos)})
    texts = _text_turn(events)

    last = texts[-1]
    done, cancelled = t("gateway.progress.task_status_complete"), t("gateway.progress.task_status_cancelled")
    assert t("gateway.progress.task_line", title="step 0", status=done) in last
    assert t("gateway.progress.task_line", title="step 1", status=cancelled) in last
    assert t("gateway.progress.task_line", title=f"step {_PLAN_MAX_ROWS + 3}",
             status=t("gateway.progress.task_status_running")) in last
    lines = last.splitlines()
    assert lines.index(t("gateway.progress.task_line", title="step 0", status=done)) < lines.index(
        t("gateway.progress.task_line", title="step 5", status=t("gateway.progress.task_status_pending")))

def test_text_fallback_keeps_a_carried_tool_row_after_it_left_the_frame():
    st = State(adapter=None)
    _started(st, "c1", "slow job")
    _sent(st, TODOS)
    _completed(st, "c1")
    st.mark_published()

    assert "c1" not in [task["id"] for task in st.visible_tasks()]
    assert st.fallback_text().splitlines()[1] == t(
        "gateway.progress.task_line", title="slow job", status=t("gateway.progress.task_status_complete"))


def test_text_fallback_history_stays_within_budget_and_keeps_the_current_plan():
    from gateway.task_card_plan import _TEXT_HISTORY_CHARS

    events = [_event("started", "c0", "terminal")]
    for batch in range(40):  # each replacing write drops the last plan, all its titles near Slack's 256
        todos = [{"id": f"{batch}-{i}", "content": f"batch {batch} step {i} " + "x" * 230,
                  "status": "in_progress" if i == 0 else "pending"} for i in range(5)]
        events.append({"type": "todo.updated", "todos": todos})
    texts = _text_turn(events)

    last = texts[-1]
    assert len(last) < 39000
    assert len(last) <= _TEXT_HISTORY_CHARS + 20 * 300
    assert last.splitlines()[0] == t("gateway.progress.plan_card_title", done=0, total=5)
    assert all(f"batch 39 step {i} " in last for i in range(5))
    assert "…" in last.splitlines()
    assert "batch 0 step 0 " not in last and "batch 38 step 0 " in last  # the oldest go first
