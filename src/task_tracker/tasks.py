"""Task grouping and the dated-log helpers."""

from __future__ import annotations

import re
from datetime import date, timedelta

from .vault import Item

DONE_WINDOW_DAYS = 30

URGENT = "Urgent"
OVERDUE = "Overdue"
TODAY = "Today"
THIS_WEEK = "This week"
LATER = "Later"
NO_DEADLINE = "No deadline"
WAITING = "Waiting"
DONE = "Done"

GROUP_ORDER = (URGENT, OVERDUE, TODAY, THIS_WEEK, LATER, NO_DEADLINE, WAITING, DONE)


def end_of_week(today: date) -> date:
    """Sunday of the current Monday–Sunday week."""
    return today + timedelta(days=6 - today.weekday())


ARCHIVED = "Archived"


def is_overdue(task: Item, today: date) -> bool:
    return (
        task.status != "done"
        and not task.archived
        and task.deadline is not None
        and task.deadline < today
    )


def is_open(task: Item) -> bool:
    return task.status != "done" and not task.archived


def is_urgent(task: Item) -> bool:
    """Flagged urgent and still actionable (not done, waiting or archived)."""
    return task.urgent and is_open(task) and task.status != "waiting"


def overdue_count(tasks: list[Item], today: date) -> int:
    return sum(1 for t in tasks if is_overdue(t, today))


def group_tasks(
    tasks: list[Item],
    today: date,
    show_all_done: bool = False,
) -> list[tuple[str, list[Item]]]:
    """Return (group, tasks) pairs in display order; empty groups are omitted."""
    groups: dict[str, list[Item]] = {g: [] for g in GROUP_ORDER}
    week_end = end_of_week(today)
    cutoff = today - timedelta(days=DONE_WINDOW_DAYS)

    for t in tasks:
        if t.archived:
            continue  # shown separately (see TaskList)
        if t.status == "done":
            if show_all_done or (t.completed or today) >= cutoff:
                groups[DONE].append(t)
        elif is_urgent(t):
            groups[URGENT].append(t)
        elif t.status == "waiting":
            groups[WAITING].append(t)
        elif t.deadline is None:
            groups[NO_DEADLINE].append(t)
        elif t.deadline < today:
            groups[OVERDUE].append(t)
        elif t.deadline == today:
            groups[TODAY].append(t)
        elif t.deadline <= week_end:
            groups[THIS_WEEK].append(t)
        else:
            groups[LATER].append(t)

    def by_deadline(t: Item):
        return (not t.urgent, t.deadline or date.max, t.title.lower())  # urgent waiting first

    for name in (URGENT, OVERDUE, TODAY, THIS_WEEK, LATER, WAITING):
        groups[name].sort(key=by_deadline)
    groups[NO_DEADLINE].sort(key=lambda t: t.created, reverse=True)
    groups[DONE].sort(key=lambda t: (t.completed or date.min, t.title.lower()), reverse=True)
    return [(g, groups[g]) for g in GROUP_ORDER if groups[g]]


_DATE_HEADING_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE)


def add_update_section(body: str, today: date) -> tuple[str, int]:
    """Ensure a `## YYYY-MM-DD` section for today exists.

    Returns the (possibly modified) body and the cursor offset at the end of
    today's section, where new text should go.
    """
    stamp = today.isoformat()
    headings = list(_DATE_HEADING_RE.finditer(body))
    for i, m in enumerate(headings):
        if m.group(1) == stamp:
            end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
            section = body[m.end() : end]
            cursor = m.end() + len(section.rstrip())
            if cursor == m.end():  # empty section: put cursor on a fresh line
                insert = "\n"
                body = body[:cursor] + insert + body[cursor:]
                cursor += len(insert)
            return body, cursor

    stripped = body.rstrip()
    prefix = stripped + "\n\n" if stripped else ""
    new_body = f"{prefix}## {stamp}\n"
    return new_body, len(new_body)
