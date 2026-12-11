"""Quick add (Ctrl+Space): one line like `Fix export #Calibration !fri`."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from . import theme
from .rail import project_color

WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}  # fmt: skip


@dataclass
class ParsedTask:
    title: str
    project: str | None  # None = not given
    deadline: date | None
    new_project: bool = False
    bad_date: str | None = None
    urgent: bool = False


def parse_when(token: str, today: date) -> date | None:
    t = token.lower().strip()
    if t in ("today", "tod", "now"):
        return today
    if t in ("tomorrow", "tom", "tmr"):
        return today + timedelta(days=1)
    if t in ("nextweek", "nw"):
        return today + timedelta(days=7 - today.weekday())
    if t in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS[t] - today.weekday()) % 7)
    if m := re.fullmatch(r"\+?(\d+)([dw]?)", t):
        n = int(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2) == "w" else 1))
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t):
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if m := re.fullmatch(r"(\d{1,2})-(\d{1,2})", t):  # MM-DD, next occurrence
        return _next_occurrence(today, int(m.group(1)), int(m.group(2)))
    if m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.?(\d{2,4})?", t):  # DD.MM.[YYYY]
        day, month = int(m.group(1)), int(m.group(2))
        if m.group(3):
            year = int(m.group(3))
            return _safe_date(year + 2000 if year < 100 else year, month, day)
        return _next_occurrence(today, month, day)
    return None


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _next_occurrence(today: date, month: int, day: int) -> date | None:
    d = _safe_date(today.year, month, day)
    if d is not None and d < today:
        d = _safe_date(today.year + 1, month, day)
    return d


def parse(text: str, projects: list[str], today: date) -> ParsedTask:
    rest = text
    project: str | None = None
    new_project = False

    # #project: known names may contain spaces (longest match wins); #"quoted name"; #word
    m = re.search(r'(?:^|\s)#"([^"]+)"', rest)
    if m:
        name = m.group(1).strip()
        project = next((p for p in projects if p.lower() == name.lower()), name)
        rest = rest[: m.start()] + " " + rest[m.end() :]
    else:
        for m in re.finditer(r"(?:^|\s)#", rest):
            after = rest[m.end() :]
            best = None
            for p in sorted(projects, key=len, reverse=True):
                if after.lower().startswith(p.lower()) and (
                    len(after) == len(p) or after[len(p)].isspace()
                ):
                    best = p
                    break
            if best is not None:
                project = best
                rest = rest[: m.start()] + " " + after[len(best) :]
                break
            word = re.match(r"\S+", after)
            if word:
                project = word.group(0)
                rest = rest[: m.start()] + " " + after[word.end() :]
                break
    if project is not None:
        new_project = not any(p.lower() == project.lower() for p in projects)

    urgent = False
    m = re.search(r"(?:^|\s)!!(?=\s|$)", rest)  # standalone "!!" marks the task urgent
    if m:
        urgent = True
        rest = rest[: m.start()] + " " + rest[m.end() :]

    deadline = None
    bad = None
    m = re.search(r"(?:^|\s)!(\S+)", rest)
    if m:
        deadline = parse_when(m.group(1), today)
        if deadline is None:
            bad = m.group(1)
        else:
            rest = rest[: m.start()] + " " + rest[m.end() :]

    title = " ".join(rest.split())
    return ParsedTask(title, project, deadline, new_project, bad, urgent)


class QuickAddDialog(QDialog):
    """Popup: type, preview, Enter to add (Ctrl+Enter adds and opens)."""

    submitted = Signal(object, bool)  # ParsedTask, open_after

    def __init__(self, projects: list[str], today: date, default_project: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quick add task")
        self.setObjectName("QuickAdd")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.projects = projects
        self.today = today
        self.default_project = default_project or None

        self.input = QLineEdit()
        self.input.setObjectName("QuickAddInput")
        self.input.setPlaceholderText("New task…   e.g.  Fix export #Calibration !fri")
        self.input.textChanged.connect(self._update)
        self.input.installEventFilter(self)  # Enter / Ctrl+Enter handled in eventFilter
        self.preview = QLabel()
        self.preview.setObjectName("QuickAddPreview")
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        hint = QLabel(
            "<b>#project</b> &nbsp; <b>!today</b> <b>!tomorrow</b> <b>!fri</b> "
            "<b>!20.11.</b> <b>!+3d</b> <b>!2w</b> &nbsp; <b>!!</b> urgent &nbsp;·&nbsp; "
            "Enter adds · Ctrl+Enter adds and opens · Esc closes"
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(10)
        lay.addWidget(self.input)
        row = QHBoxLayout()
        row.addWidget(self.preview, 1)
        lay.addLayout(row)
        lay.addWidget(hint)
        self._update("")

    def eventFilter(self, obj, e):  # noqa: N802
        if (
            obj is self.input
            and e.type() == QEvent.Type.KeyPress
            and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self._submit(bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))
            return True
        return super().eventFilter(obj, e)

    def parsed(self) -> ParsedTask:
        p = parse(self.input.text(), self.projects, self.today)
        if p.project is None:
            p.project = self.default_project
        return p

    def _chip(self, text: str, fg: str, bg: str) -> str:
        return f"<span style='background:{bg};color:{fg};font-weight:600'>&nbsp;{text}&nbsp;</span>"

    def _update(self, _text: str) -> None:
        t = theme.current()
        p = self.parsed()
        parts = []
        if p.project:
            dot = f"<span style='color:{project_color(p.project)}'>■</span>"
            label = f"{dot} {p.project}" + (" (new project)" if p.new_project else "")
            parts.append(self._chip(label, t.text, t.hover))
        else:
            parts.append(self._chip("Inbox", t.muted, t.hover))
        if p.deadline:
            fg, bg = (t.accent_text, t.accent_soft)
            if p.deadline < self.today:
                fg, bg = (t.danger, t.danger_soft)
            parts.append(self._chip(f"Due {p.deadline:%a %Y-%m-%d}", fg, bg))
        if p.urgent:
            parts.append(self._chip("Urgent", t.danger, t.danger_soft))
        if p.bad_date:
            parts.append(self._chip(f"can't read date “{p.bad_date}”", t.danger, t.danger_soft))
        title = p.title or "<i>title…</i>"
        self.preview.setText(f"<b>{title}</b> &nbsp;&nbsp; " + " &nbsp;".join(parts))

    def _submit(self, open_after: bool) -> None:
        p = self.parsed()
        if not p.title:
            return
        self.submitted.emit(p, open_after)
        if open_after:
            self.accept()
        else:
            self.input.clear()
