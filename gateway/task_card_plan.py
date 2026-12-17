"""The turn's todo list as the Slack task card's plan (AfterShip fork, FORK.md intent #30).

Once the agent writes a todo list in a turn, the task card shows its items instead of tool calls,
titled "Plan (done/total)"; a turn without a todo write keeps the upstream tool rows. Kept out of
``gateway/run_turn_progress.py`` so a replay only meets the few hooks that file calls.

Slack updates task-card rows by id and never deletes one, so every row already on the card keeps
being sent until Slack shows its end state: plan rows (an item cancelled, or dropped before it was
done, ends as a cancelled row) and the tool rows still unsettled when the plan took over. Whether a
row went out is only what ``mark_published`` recorded after a successful publish, never inferred
from the event that changed it: a cancelled turn drains several events into one publish.
"""
from __future__ import annotations

import dataclasses
from typing import Any, Optional

from agent.i18n import t
from gateway.run_turn_progress import GatewayTurnProgressMixin

# todo status -> Slack task_update status. A cancelled item is not counted; once on the card it
# stays there as a finished row marked cancelled.
_PLAN_STATUS = {"completed": "complete", "in_progress": "in_progress", "pending": "pending"}
# Plan rows one publish sends: every publish resends all of them, and a todo list holds up to 256
# items. Past the cap, a new item takes the slot of a row whose end state an earlier publish sent;
# Slack keeps showing that row. A running item goes on even with no slot (see _admit). The title
# counts the whole list.
_PLAN_MAX_ROWS = 12
# Characters the text fallback gives rows that already left the card. Slack's edit truncates past
# 39000 and still succeeds, so unbounded history would cut off the current rows, which come last.
_TEXT_HISTORY_CHARS = 20000


def todo_plan_event(tool_name: str, args: Any, result: Any, *, is_error: bool) -> Optional[dict]:
    """The task-card ``todo.updated`` event a successful todo-tool WRITE carries, else None.

    A call without ``todos`` only reads the list, which the session's store keeps across turns:
    switching the card on a read would show an earlier turn's plan."""
    if is_error or not isinstance(args, dict) or args.get("todos") is None:
        return None
    from gateway.local_viewer_events import todo_state
    state = todo_state(tool_name, result)
    return {"type": "todo.updated", "todos": state["todos"]} if state is not None else None


def card_hides_tool(tool_name: str) -> bool:
    """Bookkeeping calls the task card leaves out: finding a deferred tool (todo_list is deferred by
    default, so every plan started with these rows) and the todo tool itself, whose list the plan
    rows already show."""
    from tools.todo_tool import is_todo_tool_name
    from tools.tool_search_catalog import TOOL_DESCRIBE_NAME, TOOL_SEARCH_NAME
    return tool_name in (TOOL_SEARCH_NAME, TOOL_DESCRIBE_NAME) or is_todo_tool_name(tool_name)


@dataclasses.dataclass
class PlanCardState(GatewayTurnProgressMixin._TaskCardState):
    """Upstream's task-card state plus the turn's plan; tool rows stay the parent's."""
    plan_on: bool = False
    plan_rows: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)
    plan_done: int = 0
    plan_total: int = 0
    carried_tool_ids: list[str] = dataclasses.field(default_factory=list)
    # Each row as the last successful publish sent it; only mark_published() writes these.
    plan_sent: dict[str, tuple] = dataclasses.field(default_factory=dict)
    tool_sent: dict[str, str] = dataclasses.field(default_factory=dict)
    # The native card keeps every row it was sent; the text fallback replaces its whole message, so
    # it renders from these instead: the order rows first went out, and the end state of each row
    # that left the frame (an evicted or cleared plan row, a finished carried tool row).
    shown_order: list[str] = dataclasses.field(default_factory=list)
    retired: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)

    def _row_view(self, row: dict[str, Any]) -> dict[str, str]:
        if not row["cancelled"]:
            return {"id": row["id"], "title": row["title"], "status": row["status"]}
        # Shorten the item, not the marked title: cutting the marked one would drop the cancelled
        # marker and leave what reads as a finished row.
        marker = len(t("gateway.progress.plan_item_cancelled", title=""))
        return {"id": row["id"], "status": "complete", "title": t(
            "gateway.progress.plan_item_cancelled", title=self._compact(row["title"], 256 - marker))}

    def _plan_view(self) -> list[dict[str, str]]:
        return [self._row_view(row) for row in self.plan_rows.values()]

    def _retire(self, row_id: str) -> None:
        """Keep a plan row that leaves the frame for the text fallback, then drop it."""
        row = self.plan_rows.pop(row_id)
        self.retired[row_id] = {"row": dict(row), "view": self._row_view(row)}

    def visible_tasks(self) -> list[dict[str, str]]:
        if self.plan_on:
            return [self.tasks[task_id] for task_id in self.carried_tool_ids] + self._plan_view()
        # A cleared plan's rows go out once more, in their end state; a carried tool row still
        # running keeps being sent even once newer tool rows push it out of the recent window.
        recent = super().visible_tasks()
        shown = {task["id"] for task in recent}
        older = [self.tasks[task_id] for task_id in self.carried_tool_ids if task_id not in shown]
        return self._plan_view() + older + recent

    def title(self) -> str:
        if not self.plan_on:
            return t("gateway.progress.task_card_title")
        return t("gateway.progress.plan_card_title", done=self.plan_done, total=self.plan_total)

    def fallback_text(self) -> str:
        """What the native card would show: rows that left the frame stay, in their end state."""
        labels = {"pending": t("gateway.progress.task_status_pending"),
                  "in_progress": t("gateway.progress.task_status_running"),
                  "complete": t("gateway.progress.task_status_complete"),
                  "error": t("gateway.progress.task_status_error")}
        current = {task["id"]: task for task in self.visible_tasks()}
        ids = [row_id for row_id in self.shown_order if row_id in current or row_id in self.retired]
        ids += [row_id for row_id in current if row_id not in self.shown_order]
        lines = {}
        for row_id in ids:
            task = current.get(row_id) or self.retired[row_id]["view"]
            row = self.plan_rows.get(row_id) if row_id in current else self.retired[row_id].get("row")
            if row is not None and row["cancelled"]:  # the card's "complete" is only Slack's end state
                title, status = row["title"], t("gateway.progress.task_status_cancelled")
            else:
                title, status = task["title"], labels.get(task["status"], task["status"])
            lines[row_id] = t("gateway.progress.task_line", title=title, status=status)
        # Current rows always go in; history fills the budget newest first, the oldest left out
        # behind one "…" line where they stood.
        budget, dropped = _TEXT_HISTORY_CHARS, set()
        for row_id in reversed([row_id for row_id in ids if row_id not in current]):
            budget -= len(lines[row_id]) + 1
            if budget < 0:
                dropped.add(row_id)
        out, marked = [], False
        for row_id in ids:
            if row_id not in dropped:
                out.append(lines[row_id])
            elif not marked:
                out.append("…")
                marked = True
        return self.title() + "\n" + "\n".join(out)

    def mark_published(self) -> None:
        """The card just went out: record what each row showed, and stop sending the rows that went
        out in their end state (a finished carried tool row, a cleared plan's rows). Slack keeps
        showing those as they were."""
        sent = self.visible_tasks()
        self.shown_order += [task["id"] for task in sent if task["id"] not in self.shown_order]
        self.tool_sent.update((task["id"], task["status"]) for task in sent if task["id"] in self.tasks)
        self.plan_sent = {row_id: (row["title"], row["status"], row["cancelled"])
                          for row_id, row in self.plan_rows.items()}
        for task_id in self.carried_tool_ids:
            if self.tasks[task_id]["status"] != "in_progress":
                self.retired[task_id] = {"view": dict(self.tasks[task_id])}
        self.carried_tool_ids = [task_id for task_id in self.carried_tool_ids
                                 if self.tasks[task_id]["status"] == "in_progress"]
        if not self.plan_on:
            for row_id in list(self.plan_rows):
                self._retire(row_id)
            self.plan_sent.clear()

    def apply_event(self, raw: Any) -> bool:
        """Apply one progress event; True when the card needs publishing. Under a plan most tool
        events change nothing visible while each publish resends every row, so a todo write, and
        any event under a plan, publishes only a changed card."""
        event_type = raw.get("type") if isinstance(raw, dict) else None
        tracked = self.plan_on or event_type == "todo.updated"
        before = self._frame() if tracked else None
        if event_type == "todo.updated":
            self._apply_plan(raw.get("todos") or [])
            handled = True
        elif event_type in {"tool.started", "tool.completed"} and card_hides_tool(str(raw.get("tool_name") or "tool")):
            handled = False
        else:
            handled = super().apply_event(raw)
        if not handled or not tracked:
            return handled
        return self._frame() != before

    def _frame(self) -> tuple:
        return self.title(), tuple((task["id"], task["title"], task["status"]) for task in self.visible_tasks())

    def _sent_finished(self, row_id: str) -> bool:
        """Whether Slack already shows this row in the end state it still has."""
        row = self.plan_rows[row_id]
        return ((row["cancelled"] or row["status"] == "complete")
                and self.plan_sent.get(row_id) == (row["title"], row["status"], row["cancelled"]))

    def _apply_plan(self, todos: list) -> None:
        cancelled = {f"todo_{item.get('id')}" for item in todos
                     if isinstance(item, dict) and item.get("status") == "cancelled"}
        live = {f"todo_{item.get('id')}": item for item in todos
                if isinstance(item, dict) and item.get("status") in _PLAN_STATUS}
        for row_id, row in self.plan_rows.items():
            item = live.get(row_id)
            if item is None:
                # Cancelled, or dropped by a replacing write before it was done; a finished item a
                # later write leaves out stays finished.
                if row_id in cancelled or row["status"] != "complete":
                    row["cancelled"] = True
            else:
                row.update(title=self._compact(item.get("content"), 256),
                           status=_PLAN_STATUS[item["status"]], cancelled=False)
        self._admit([row_id for row_id in live if row_id not in self.plan_rows], live)
        self.plan_done = sum(1 for item in live.values() if item["status"] == "completed")
        self.plan_total = len(live)
        if live and not self.plan_on:
            # Still running, or shown and changed since (a completion drained in the same batch as
            # this write): either way Slack's row is not in its end state yet.
            unsettled = [task["id"] for task in super().visible_tasks()
                         if task["status"] == "in_progress" or self.tool_sent.get(task["id"], task["status"]) != task["status"]]
            self.carried_tool_ids = list(dict.fromkeys(self.carried_tool_ids + unsettled))
        self.plan_on = bool(live)

    def _admit(self, new_ids: list[str], live: dict) -> None:
        """Add rows for items not on the card yet, in list order. Free slots go to running items
        first, then pending, then finished ones. Past the cap a running or pending item may take the
        slot of a row Slack already shows in its end state; a finished item never does (it would
        push out another finished row, and back again on the next write). A running item with no
        slot left still goes on, over the cap: giving it an unfinished row's slot would leave that
        row's Slack state stale for good."""
        spare = [row_id for row_id in self.plan_rows if self._sent_finished(row_id)]
        while len(self.plan_rows) > _PLAN_MAX_ROWS and spare:  # back under the cap after an overflow
            self._retire(spare.pop(0))
        free = _PLAN_MAX_ROWS - len(self.plan_rows)
        rank = {"in_progress": 0, "pending": 1, "completed": 2}
        chosen = set()
        for row_id in sorted(new_ids, key=lambda row_id: rank[live[row_id]["status"]]):
            if free > 0:
                free -= 1
            elif spare and live[row_id]["status"] != "completed":
                self._retire(spare.pop(0))
            elif live[row_id]["status"] != "in_progress":
                continue
            chosen.add(row_id)
        for row_id in new_ids:
            if row_id in chosen:
                item = live[row_id]
                self.retired.pop(row_id, None)  # back on the card
                self.plan_rows[row_id] = {"id": row_id, "title": self._compact(item.get("content"), 256),
                                          "status": _PLAN_STATUS[item["status"]], "cancelled": False}
