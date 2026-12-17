"""Wall-clock marks between a gateway turn's admission and its first API call.

Each mark names the phase that just ended. The list rides a ContextVar so the agent's executor
thread (which inherits the handler's context) appends to the same list; observability plugins
read it with ``take_turn_phase_marks`` when they open the turn's root span.

Admission commits before the turn's handler exists, and execution re-reads the committed row, so
the commit time waits in a process-local map keyed by session until ``begin_turn_phases`` claims
it as the first mark. Gauges are numbers sampled at handler entry (default-executor load), read
with ``take_turn_gauges``.
"""
import asyncio
import threading
import time
from collections import OrderedDict
from contextvars import ContextVar

_MARKS: ContextVar[list[tuple[str, float]] | None] = ContextVar("turn_phase_marks", default=None)
_GAUGES: ContextVar[dict[str, int] | None] = ContextVar("turn_gauges", default=None)

_COMMITTED_AT: "OrderedDict[str, float]" = OrderedDict()
_COMMITTED_LOCK = threading.Lock()
_COMMITTED_MAX = 1024


def note_admission_committed(session_key: str) -> None:
    if not session_key:
        return
    with _COMMITTED_LOCK:
        _COMMITTED_AT[session_key] = time.time()
        _COMMITTED_AT.move_to_end(session_key)
        while len(_COMMITTED_AT) > _COMMITTED_MAX:
            _COMMITTED_AT.popitem(last=False)


def begin_turn_phases(name: str, session_key: str = "") -> None:
    marks: list[tuple[str, float]] = []
    if session_key:
        with _COMMITTED_LOCK:
            committed_at = _COMMITTED_AT.pop(session_key, None)
        if committed_at is not None:
            marks.append(("admission_committed", committed_at))
    marks.append((name, time.time()))
    _MARKS.set(marks)
    _GAUGES.set(_default_executor_gauges())


def mark_turn_phase(name: str) -> None:
    marks = _MARKS.get()
    if marks is not None:
        marks.append((name, time.time()))


def take_turn_phase_marks() -> list[tuple[str, float]]:
    """Return and clear this turn's marks, so a later root in the same context starts empty."""
    marks = _MARKS.get()
    if not marks:
        return []
    taken = list(marks)
    marks.clear()
    return taken


def take_turn_gauges() -> dict[str, int]:
    gauges = _GAUGES.get()
    if not gauges:
        return {}
    taken = dict(gauges)
    gauges.clear()
    return taken


def _default_executor_gauges() -> dict[str, int]:
    """Load of the loop's default executor (``asyncio.to_thread``: admission writes, hygiene,
    adapter session lookups). Reads ThreadPoolExecutor internals; any other executor yields {}."""
    try:
        executor = asyncio.get_running_loop()._default_executor
        threads = len(executor._threads)
        idle = executor._idle_semaphore._value
        return {"default_executor_threads": threads,
                "default_executor_busy": max(threads - idle, 0),
                "default_executor_queued": executor._work_queue.qsize(),
                "default_executor_max": executor._max_workers}
    except (RuntimeError, AttributeError, TypeError):  # no running loop, no executor yet, or other internals
        return {}
