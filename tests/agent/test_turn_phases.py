import asyncio
import contextvars
import threading

from agent.turn_phases import (
    begin_turn_phases,
    mark_turn_phase,
    note_admission_committed,
    take_turn_gauges,
    take_turn_phase_marks,
)


def _in_fresh_context(fn):
    return contextvars.Context().run(fn)


def test_mark_without_begin_records_nothing():
    def run():
        mark_turn_phase("agent_ready")
        return take_turn_phase_marks()

    assert _in_fresh_context(run) == []


def test_marks_from_executor_thread_reach_the_handler_list():
    async def handler():
        begin_turn_phases("handler_start")
        await asyncio.to_thread(mark_turn_phase, "agent_ready")
        return take_turn_phase_marks()

    marks = _in_fresh_context(lambda: asyncio.run(handler()))
    assert [name for name, _ in marks] == ["handler_start", "agent_ready"]
    assert marks[0][1] <= marks[1][1]


def test_take_clears_marks_for_the_next_root():
    def run():
        begin_turn_phases("handler_start")
        first = take_turn_phase_marks()
        mark_turn_phase("history_loaded")
        return first, take_turn_phase_marks()

    first, second = _in_fresh_context(run)
    assert [name for name, _ in first] == ["handler_start"]
    assert [name for name, _ in second] == ["history_loaded"]


def test_copied_context_in_plain_thread_shares_the_list():
    def run():
        begin_turn_phases("handler_start")
        ctx = contextvars.copy_context()
        worker = threading.Thread(target=ctx.run, args=(mark_turn_phase, "executor_start"))
        worker.start()
        worker.join()
        return take_turn_phase_marks()

    assert [name for name, _ in _in_fresh_context(run)] == ["handler_start", "executor_start"]


def test_admission_commit_becomes_the_first_mark_once():
    def run():
        note_admission_committed("agent:main:slack:c1")
        begin_turn_phases("handler_start", "agent:main:slack:c1")
        first = [name for name, _ in take_turn_phase_marks()]
        begin_turn_phases("handler_start", "agent:main:slack:c1")
        return first, [name for name, _ in take_turn_phase_marks()]

    first, second = _in_fresh_context(run)
    assert first == ["admission_committed", "handler_start"]
    assert second == ["handler_start"]


def test_commit_of_another_session_is_not_claimed():
    def run():
        note_admission_committed("agent:main:slack:other")
        begin_turn_phases("handler_start", "agent:main:slack:c2")
        return [name for name, _ in take_turn_phase_marks()]

    assert _in_fresh_context(run) == ["handler_start"]


def test_default_executor_gauges_at_handler_entry():
    async def handler():
        gate = threading.Event()
        started = threading.Event()

        def work():
            started.set()
            gate.wait(5)

        loop = asyncio.get_running_loop()
        busy = loop.run_in_executor(None, work)
        while not started.is_set():
            await asyncio.sleep(0)
        begin_turn_phases("handler_start")
        gauges = take_turn_gauges()
        gate.set()
        await busy
        return gauges, take_turn_gauges()

    gauges, after_take = _in_fresh_context(lambda: asyncio.run(handler()))
    assert gauges["default_executor_busy"] == 1
    assert gauges["default_executor_threads"] >= 1
    assert gauges["default_executor_queued"] == 0
    assert gauges["default_executor_max"] > 0
    assert after_take == {}


def test_no_running_loop_records_no_gauges():
    def run():
        begin_turn_phases("handler_start")
        return take_turn_gauges()

    assert _in_fresh_context(run) == {}
