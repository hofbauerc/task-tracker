"""Vault: a folder of Markdown files with YAML front-matter.

Files are the single source of truth. The vault is scanned into memory on
startup; every write goes straight to disk.
"""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from pathlib import Path
from urllib.parse import quote, unquote

import yaml

TASKS_DIR = "tasks"
DAILY_DIR = "daily"
NOTES_DIR = "notes"
PROJECTS_DIR = "projects"
TEMPLATES_DIR = "templates"
ATTACHMENTS_DIR = "attachments"
TRASH_DIR = ".trash"

STATUSES = ("todo", "in-progress", "waiting", "done")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
LINK_SAFE = "/._-~+()!,;=&'@$"  # characters left unencoded in relative links
VIDEO_EXTENSIONS = {".webm", ".mp4", ".m4v", ".mov", ".mkv", ".ogv"}

_FRONT_MATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
CHECKBOX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[([ xX])\]", re.MULTILINE)
WIKILINK_RE = re.compile(r"\[\[([^\[\]|#\n]+)(?:[#|][^\[\]\n]*)?\]\]")


ITEM_DIRS = ("tasks", "daily", "notes", "templates")

STARTER_TEMPLATES = {
    "standup.md": """---
title: Standup
note_title: Standup
---

## Yesterday
- {{cursor}}

## Today
- 

## Blockers
- 
""",
    "meeting.md": """---
title: Meeting
note_title: Meeting
---

**Attendees:** {{cursor}}

## Agenda
- 

## Notes
- 

## Action items
- [ ] 
""",
}


def render_template(text: str, now: datetime) -> tuple[str, int | None]:
    """Fill {{date}}, {{time}}, {{weekday}}, {{yesterday}}; returns (text, cursor offset)."""
    values = {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "weekday": now.strftime("%A"),
        "yesterday": (now - timedelta(days=1)).strftime("%Y-%m-%d"),
    }
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    cursor = text.find("{{cursor}}")
    if cursor == -1:
        return text, None
    return text.replace("{{cursor}}", "", 1), cursor


class Kind(Enum):
    TASK = "task"
    DAILY = "daily"
    PAGE = "page"
    TEMPLATE = "template"  # daily-note templates; not listed, searched or linked


# --------------------------------------------------------------------------- helpers


def slugify(title: str, max_len: int = 60) -> str:
    text = unicodedata.normalize("NFKD", title)
    text = text.replace("ß", "ss")
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = text[:max_len].rstrip("-")
    return text or "untitled"


def parse_front_matter(text: str) -> tuple[dict, str]:
    """Split a Markdown file into (metadata, body). Invalid YAML -> empty meta."""
    m = _FRONT_MATTER_RE.match(text)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    if not isinstance(meta, dict):
        return {}, text
    body = text[m.end() :]
    if body.startswith("\r\n"):  # the blank separator line written by dump_front_matter
        body = body[2:]
    elif body.startswith("\n"):
        body = body[1:]
    return meta, body


def dump_front_matter(meta: dict, body: str) -> str:
    clean = {k: v for k, v in meta.items() if v is not None and v != ""}
    head = yaml.safe_dump(clean, sort_keys=False, allow_unicode=True, width=1000)
    sep = "\n" if body else ""  # one blank line between front-matter and text
    return f"---\n{head}---\n{sep}{body}"


def format_datetime(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M")


def _to_datetime(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(value.strip(), fmt)
            except ValueError:
                pass
    return None


def _to_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    dt = _to_datetime(value)
    return dt.date() if dt else None


def extract_links(body: str) -> list[str]:
    return [m.group(1).strip() for m in WIKILINK_RE.finditer(body)]


# --------------------------------------------------------------------------- item


@dataclass(eq=False)
class Item:
    kind: Kind
    path: Path
    meta: dict = field(default_factory=dict)
    body: str = ""
    mtime: float = 0.0

    # -- common
    @property
    def title(self) -> str:
        t = self.meta.get("title")
        return str(t) if t not in (None, "") else self.path.stem

    @property
    def created(self) -> datetime:
        dt = _to_datetime(self.meta.get("created"))
        if dt is None and self.kind is Kind.DAILY:
            dt = _date_from_daily_filename(self.path.name)
        return dt or datetime.fromtimestamp(self.mtime or 0)

    @property
    def links(self) -> list[str]:
        return extract_links(self.body)

    @property
    def checklist(self) -> tuple[int, int]:
        """(checked, total) of Markdown checkboxes in the body."""
        marks = CHECKBOX_RE.findall(self.body)
        return sum(m != " " for m in marks), len(marks)

    # -- tasks
    @property
    def status(self) -> str:
        s = str(self.meta.get("status") or "todo")
        return s if s in STATUSES else "todo"

    @property
    def deadline(self) -> date | None:
        return _to_date(self.meta.get("deadline"))

    @property
    def project(self) -> str:
        p = self.meta.get("project")
        return str(p) if p not in (None, "") else ""

    @property
    def completed(self) -> date | None:
        return _to_date(self.meta.get("completed"))

    @property
    def archived(self) -> bool:
        return bool(self.meta.get("archived"))

    @property
    def urgent(self) -> bool:
        return bool(self.meta.get("urgent"))

    # -- pages
    @property
    def pinned(self) -> bool:
        return bool(self.meta.get("pinned"))

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Item({self.kind.value}, {self.title!r}, {self.path.name})"


def _date_from_daily_filename(name: str) -> datetime | None:
    m = re.match(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})", name)
    if m:
        return _to_datetime(f"{m.group(1)}T{m.group(2)}:{m.group(3)}")
    m = re.match(r"(\d{4}-\d{2}-\d{2})", name)
    return _to_datetime(m.group(1)) if m else None


# --------------------------------------------------------------------------- vault


class Vault:
    def __init__(self, root: str | os.PathLike):
        self.root = Path(root).expanduser().resolve()
        self.items: dict[Path, Item] = {}
        self.project_files: dict[str, Path] = {}  # project name -> projects/<slug>.md
        self.project_meta: dict[str, dict] = {}  # project name -> front-matter

    # ---------------------------------------------------------------- setup / scan
    @staticmethod
    def is_vault(path: str | os.PathLike) -> bool:
        p = Path(path)
        return any((p / d).is_dir() for d in (TASKS_DIR, DAILY_DIR, NOTES_DIR))

    def ensure_structure(self) -> None:
        for d in (TASKS_DIR, DAILY_DIR, NOTES_DIR, PROJECTS_DIR, ATTACHMENTS_DIR):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        templates = self.root / TEMPLATES_DIR
        if not templates.exists():  # first time: seed two starter templates
            templates.mkdir(parents=True)
            for name, text in STARTER_TEMPLATES.items():
                (templates / name).write_text(text, encoding="utf-8")

    def kind_for_path(self, path: Path) -> Kind | None:
        try:
            rel = path.resolve().relative_to(self.root)
        except ValueError:
            return None
        if path.suffix.lower() != ".md" or not rel.parts:
            return None
        top = rel.parts[0]
        if top == TASKS_DIR and len(rel.parts) == 2:
            return Kind.TASK
        if top == NOTES_DIR and len(rel.parts) == 2:
            return Kind.PAGE
        if top == DAILY_DIR and len(rel.parts) >= 2:
            return Kind.DAILY
        if top == TEMPLATES_DIR and len(rel.parts) == 2:
            return Kind.TEMPLATE
        return None

    def scan(self) -> None:
        self.items.clear()
        for sub in ITEM_DIRS:
            base = self.root / sub
            if not base.is_dir():
                continue
            for path in base.rglob("*.md"):
                self.load_file(path)
        self.scan_projects()

    def scan_projects(self) -> None:
        """Projects are plain containers: projects/<slug>.md holds just the name."""
        self.project_files.clear()
        self.project_meta.clear()
        base = self.root / PROJECTS_DIR
        if not base.is_dir():
            return
        for path in sorted(base.glob("*.md")):
            meta, _ = parse_front_matter(path.read_text(encoding="utf-8", errors="replace"))
            name = str(meta.get("title") or path.stem).strip()
            if name and name not in self.project_files:
                self.project_files[name] = path.resolve()
                self.project_meta[name] = meta

    def load_file(self, path: Path) -> Item | None:
        """(Re)load one file into the index. Returns None if it is not a vault item."""
        path = path.resolve()
        kind = self.kind_for_path(path)
        if kind is None or not path.is_file():
            self.items.pop(path, None)
            return None
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body = parse_front_matter(text)
        item = self.items.get(path)
        if item is None:
            item = Item(kind=kind, path=path)
            self.items[path] = item
        item.meta, item.body, item.mtime = meta, body, path.stat().st_mtime
        return item

    def forget(self, path: Path) -> None:
        self.items.pop(path.resolve(), None)

    # ---------------------------------------------------------------- queries
    def of_kind(self, kind: Kind) -> list[Item]:
        return [i for i in self.items.values() if i.kind is kind]

    def all_items(self) -> list[Item]:
        """Tasks, daily notes and pages (templates are excluded)."""
        return [i for i in self.items.values() if i.kind is not Kind.TEMPLATE]

    def templates(self) -> list[Item]:
        return sorted(self.of_kind(Kind.TEMPLATE), key=lambda t: t.title.lower())

    def default_template(self) -> Item | None:
        return next((t for t in self.templates() if t.meta.get("default")), None)

    def set_default_template(self, template: Item | None) -> None:
        for t in self.templates():
            want = t is template
            if bool(t.meta.get("default")) != want:
                t.meta["default"] = True if want else None
                self._write(t)

    def projects(self) -> list[str]:
        """All project names: those with a project file plus any used by a task or note."""
        names = set(self.project_files) | {i.project for i in self._project_members() if i.project}
        return sorted(names, key=str.lower)

    def is_project_archived(self, name: str) -> bool:
        return bool(self.project_meta.get(name, {}).get("archived"))

    def active_projects(self) -> list[str]:
        return [p for p in self.projects() if not self.is_project_archived(p)]

    def archived_projects(self) -> list[str]:
        return [p for p in self.projects() if self.is_project_archived(p)]

    def set_project_archived(self, name: str, archived: bool) -> None:
        if name not in self.project_files:
            self.create_project(name)
        meta = dict(self.project_meta.get(name) or {"title": name})
        meta["archived"] = True if archived else None
        path = self.project_files[name]
        path.write_text(dump_front_matter(meta, ""), encoding="utf-8")
        self.project_meta[name] = {k: v for k, v in meta.items() if v is not None}

    def visible_tasks(self, project: str | None) -> list[Item]:
        """Tasks shown for a sidebar scope: All tasks / Inbox hide archived projects."""
        tasks = self.tasks_in(project)
        if not project:
            tasks = [t for t in tasks if not (t.project and self.is_project_archived(t.project))]
        return tasks

    def notes_in(self, project: str) -> list[Item]:
        """Notes (pages) that belong to a project."""
        return [p for p in self.of_kind(Kind.PAGE) if p.project == project]

    def _project_members(self) -> list[Item]:
        """Items that can belong to a project: tasks and notes."""
        return [i for i in self.items.values() if i.kind in (Kind.TASK, Kind.PAGE)]

    def tasks_in(self, project: str | None) -> list[Item]:
        """Tasks of a project; "" = Inbox (no project); None = all tasks."""
        tasks = self.of_kind(Kind.TASK)
        if project is None:
            return tasks
        return [t for t in tasks if t.project == project]

    # ---------------------------------------------------------------- projects
    def create_project(self, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("project name is empty")
        for existing in self.project_files:
            if existing.lower() == name.lower():
                return existing
        # keep the spelling already used by tasks, if any
        name = next((p for p in self.projects() if p.lower() == name.lower()), name)
        path = self._unique(self.root / PROJECTS_DIR / f"{slugify(name)}.md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dump_front_matter({"title": name}, ""), encoding="utf-8")
        self.project_files[name] = path.resolve()
        self.project_meta[name] = {"title": name}
        return name

    def rename_project(self, old: str, new: str) -> int:
        """Rename a project; its tasks and notes follow. Returns the number of items changed."""
        new = new.strip()
        if not new:
            raise ValueError("project name is empty")
        merge_into = next(
            (p for p in self.project_files if p.lower() == new.lower() and p != old), None
        )
        new = merge_into or new
        changed = 0
        for item in self._project_members():
            if item.project == old:
                item.meta["project"] = new
                self._write(item)
                changed += 1
        was_archived = self.is_project_archived(old)
        self.project_meta.pop(old, None)
        path = self.project_files.pop(old, None)
        if path is not None and path.exists():
            path.unlink()
        if merge_into is None:
            self.create_project(new)
            if was_archived:
                self.set_project_archived(new, True)
        return changed

    def delete_project(self, name: str) -> int:
        """Delete a project; its tasks move to the Inbox and its notes lose the project.

        Returns the number of items changed."""
        moved = 0
        for item in self._project_members():
            if item.project == name:
                item.meta.pop("project", None)
                self._write(item)
                moved += 1
        self.project_meta.pop(name, None)
        path = self.project_files.pop(name, None)
        if path is not None and path.exists():
            dest = self._unique(self.root / TRASH_DIR / PROJECTS_DIR / path.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), dest)
        return moved

    def resolve(self, title: str) -> Item | None:
        """Find an item by title (case-insensitive). Tasks win over pages over daily."""
        key = title.strip().lower()
        order = {Kind.TASK: 0, Kind.PAGE: 1, Kind.DAILY: 2}
        hits = [i for i in self.all_items() if i.title.lower() == key]
        hits.sort(key=lambda i: (order[i.kind], -i.created.timestamp()))
        return hits[0] if hits else None

    def backlinks(self, target: Item) -> list[tuple[Item, str]]:
        """Items linking to `target` by title, each with a one-line snippet."""
        key = target.title.lower()
        out = []
        for item in self.all_items():
            if item is target:
                continue
            for m in WIKILINK_RE.finditer(item.body):
                if m.group(1).strip().lower() == key:
                    out.append((item, _line_snippet(item.body, m.start())))
                    break
        out.sort(key=lambda p: p[0].created, reverse=True)
        return out

    # ---------------------------------------------------------------- paths
    def _unique(self, path: Path, current: Path | None = None) -> Path:
        candidate, n = path, 2
        while candidate.exists() and candidate != current:
            candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
            n += 1
        return candidate

    def path_for(self, kind: Kind, title: str, created: datetime) -> Path:
        slug = slugify(title)
        if kind is Kind.TASK:
            return self.root / TASKS_DIR / f"{slug}.md"
        if kind is Kind.PAGE:
            return self.root / NOTES_DIR / f"{slug}.md"
        if kind is Kind.TEMPLATE:
            return self.root / TEMPLATES_DIR / f"{slug}.md"
        stamp = created.strftime("%Y-%m-%d_%H%M")
        return self.root / DAILY_DIR / f"{created:%Y}" / f"{stamp}_{slug}.md"

    # ---------------------------------------------------------------- create / save
    def create(self, kind: Kind, title: str, now: datetime | None = None, **meta) -> Item:
        now = (now or datetime.now()).replace(second=0, microsecond=0)
        full = {"title": title}
        if kind is Kind.TASK:
            full.update(status="todo", deadline=None, project=None)
        full["created"] = format_datetime(now)
        full.update(meta)
        path = self._unique(self.path_for(kind, title, now))
        item = Item(kind=kind, path=path, meta=full, body="")
        self._write(item)
        self.items[path] = item
        return item

    def save(self, item: Item) -> None:
        """Write the item, renaming its file if title (or daily date) changed."""
        desired = self.path_for(item.kind, item.title, item.created)
        if desired.parent != item.path.parent or not _same_slug(desired, item.path):
            new_path = self._unique(desired, current=item.path)
            if new_path != item.path:
                new_path.parent.mkdir(parents=True, exist_ok=True)
                if item.path.exists():
                    item.path.rename(new_path)
                self.items.pop(item.path, None)
                self._fix_relative_links(item, item.path.parent, new_path.parent)
                item.path = new_path
                self.items[new_path] = item
        self._write(item)

    def _write(self, item: Item) -> None:
        item.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = item.path.with_name(f".{item.path.name}.tmp")
        tmp.write_text(dump_front_matter(item.meta, item.body), encoding="utf-8")
        os.replace(tmp, item.path)
        item.mtime = item.path.stat().st_mtime

    def _fix_relative_links(self, item: Item, old_dir: Path, new_dir: Path) -> None:
        """Rewrite relative image paths when a file moves to another directory depth."""
        if old_dir == new_dir:
            return

        def repl(m: re.Match) -> str:
            target = m.group(2)
            if re.match(r"^[a-z]+:", target) or target.startswith(("/", "#")):
                return m.group(0)
            absolute = (old_dir / unquote(target)).resolve()
            new = quote(Path(os.path.relpath(absolute, new_dir)).as_posix(), safe=LINK_SAFE)
            return f"{m.group(1)}{new}{m.group(3)}"

        # images, videos and file links: ![..](path) and [..](path)
        item.body = re.sub(r"(!?\[[^\]\n]*\]\()([^)\s]+)(\))", repl, item.body)

    def set_status(self, item: Item, status: str, today: date | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(status)
        item.meta["status"] = status
        if status == "done":
            if not item.completed:
                item.meta["completed"] = today or date.today()
        else:
            item.meta.pop("completed", None)

    # ---------------------------------------------------------------- delete
    def delete(self, item: Item) -> Path:
        """Move the item's file into .trash/, mirroring its relative path."""
        rel = item.path.relative_to(self.root)
        dest = self._unique(self.root / TRASH_DIR / rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if item.path.exists():
            shutil.move(str(item.path), dest)
        self.items.pop(item.path, None)
        return dest

    def restore(self, trashed: Path, original: Path) -> Item | None:
        """Undo `delete`: move a trashed file back (to a free name near `original`)."""
        if not trashed.exists():
            return None
        target = self._unique(original)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(trashed), target)
        return self.load_file(target)

    # ---------------------------------------------------------------- links
    def rename_links(self, old_title: str, new_title: str, exclude: Item | None = None) -> int:
        """Replace [[old_title]] with [[new_title]] everywhere. Returns #files changed."""
        key = old_title.strip().lower()
        changed = 0

        def repl(m: re.Match) -> str:
            if m.group(1).strip().lower() != key:
                return m.group(0)
            return m.group(0).replace(m.group(1), new_title, 1)

        for item in list(self.items.values()):
            if item is exclude:
                continue
            new_body = WIKILINK_RE.sub(repl, item.body)
            if new_body != item.body:
                item.body = new_body
                self._write(item)
                changed += 1
        return changed

    def count_links_to(self, title: str, exclude: Item | None = None) -> int:
        key = title.strip().lower()
        return sum(
            1
            for i in self.items.values()
            if i is not exclude and any(t.lower() == key for t in i.links)
        )

    # ---------------------------------------------------------------- attachments
    def _attachment_path(self, ext: str, now: datetime) -> Path:
        ext = ext.lower().lstrip(".") or "png"
        folder = self.root / ATTACHMENTS_DIR / f"{now:%Y}" / f"{now:%m}"
        folder.mkdir(parents=True, exist_ok=True)
        base = folder / f"{now:%Y-%m-%d_%H%M%S}.{ext}"
        candidate, n = base, 2
        while candidate.exists():
            candidate = base.with_name(f"{base.stem}_{n}.{ext}")
            n += 1
        return candidate

    def save_attachment(self, data: bytes, ext: str, now: datetime | None = None) -> Path:
        path = self._attachment_path(ext, now or datetime.now())
        path.write_bytes(data)
        return path

    def copy_attachment(self, source: Path, now: datetime | None = None) -> Path:
        """Copy a file into attachments/YYYY/MM/.

        Images get timestamp names (screenshots have meaningless names); videos and
        other files keep their original name (with a numeric suffix on collisions).
        """
        now = now or datetime.now()
        if source.suffix.lower() in IMAGE_EXTENSIONS:
            path = self._attachment_path(source.suffix, now)
        else:
            folder = self.root / ATTACHMENTS_DIR / f"{now:%Y}" / f"{now:%m}"
            folder.mkdir(parents=True, exist_ok=True)
            name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", source.name).strip() or "file"
            path = folder / name
            n = 2
            while path.exists():
                path = folder / f"{Path(name).stem}_{n}{Path(name).suffix}"
                n += 1
        shutil.copy2(source, path)
        return path

    @staticmethod
    def relative_link(attachment: Path, note_path: Path) -> str:
        """Relative, URL-encoded link (spaces become %20) from a note to a file."""
        rel = Path(os.path.relpath(attachment, note_path.parent)).as_posix()
        return quote(rel, safe=LINK_SAFE)

    @staticmethod
    def attachment_snippet(attachment: Path, note_path: Path) -> str:
        """Markdown for an attachment: ![](…) for images/videos, [name](…) for other files."""
        link = Vault.relative_link(attachment, note_path)
        ext = attachment.suffix.lower()
        if ext in IMAGE_EXTENSIONS or ext in VIDEO_EXTENSIONS:
            return f"![]({link})"
        label = attachment.name.replace("[", "(").replace("]", ")")
        return f"[{label}]({link})"


def _same_slug(a: Path, b: Path) -> bool:
    """True if b is a/its collision variant (foo.md vs foo-2.md)."""
    if a.name == b.name:
        return True
    return re.fullmatch(re.escape(a.stem) + r"-\d+", b.stem) is not None


def _line_snippet(text: str, pos: int, width: int = 120) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    line = text[start : end if end != -1 else len(text)].strip()
    if len(line) > width:
        offset = max(0, pos - start - width // 2)
        line = ("…" if offset else "") + line[offset : offset + width] + "…"
    return line
