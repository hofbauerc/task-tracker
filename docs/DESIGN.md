# Task Tracker — Design (v1)

A personal, single-user desktop app for work tasks with deadlines, dated daily
notes and undated reference notes. Markdown everywhere, screenshots pasted
inline. Agreed in a design interview on 2026-11-13.

## Stack

- Python 3.12, PySide6 (Qt 6), managed with `uv`.
- Editor: CodeMirror 6 running in a `QWebEngineView`, talking to Python over
  `QWebChannel`. The JS bundle is built with npm + esbuild and **committed**
  (`src/task_tracker/resources/editor/`), so installs need no Node and never
  load anything from a CDN.
- Distributed as a self-contained `.deb` (own standalone Python with the app
  installed into it under `/opt/task-tracker`), targeting Ubuntu 24.04 and newer.

## Content types

| Type | Identity | Dated? | Metadata |
|---|---|---|---|
| **Task** | title | dated log (`## YYYY-MM-DD` sections) | status, deadline, project, urgent, created, completed |
| **Daily note** | title | yes — several titled notes per day | title, created |
| **Page** ("overall note") | title | no — refined in place | title, created, pinned, project |

### Tasks
- `deadline`: optional, date only.
- `status`: `todo` | `in-progress` | `waiting` | `done`.
- `project`: optional; see *Projects* below.
- `urgent`: optional flag (flag button in the detail header, `Ctrl+Shift+U`). Open
  urgent tasks form an **Urgent** group at the top of the list (by deadline) with a red
  flag; waiting urgent tasks stay in *Waiting*, sorted first. No other priorities.
- No structured subtasks (use `- [ ]` in the text), no recurrence.
- Description is a dated log. **Add update** jumps to today's `## YYYY-MM-DD`
  heading, creating it at the end if missing (one section per task per day).
- Marking done sets `completed: YYYY-MM-DD`; reopening removes it.

### Projects
- Plain containers for tasks and notes (no page or status). `projects/<slug>.md`
  stores the name so a project can exist before it has tasks; tasks and notes link
  via `project:`.
- Sidebar lists **All tasks**, **Inbox** (tasks without project) and every project
  with its open-task count (red overdue count when any are overdue).
- Selecting a project scopes the task list (same urgency groups); `+` / `Ctrl+T`
  creates the task inside it. Right-click a project to rename (tasks and notes follow;
  renaming onto an existing name merges) or delete (tasks move to the Inbox, notes
  lose the project, file to `.trash`).
- A project's notes appear in a collapsible **Notes** group above its tasks (pinned
  first, then last edited); opening one keeps the project view. *New note in this
  project* (`…` menu) or `Ctrl+Shift+N` while a project is open creates the note
  inside it. All tasks and Inbox show no notes.

### Archive
- Tasks: archive toggle in the detail header (`Ctrl+E`) and *Archive done tasks*
  in the list's `…` menu. Archived tasks (`archived: true`) leave the urgency groups,
  badges and counts and appear in a collapsed **Archived** group.
- Projects: right-click → Archive. Archived projects move to a collapsible
  *Archived* section in the sidebar; their tasks are hidden from All tasks / Inbox
  but visible inside the project and in search.

### Quick add (`Ctrl+Space`, also from the top-bar menu)
- One line: `Fix export #Calibration !fri`. `#project` matches known names (spaces
  allowed), `#"quoted name"`, or creates a new project. `!today`, `!tomorrow`, `!fri`,
  `!nextweek`, `!+3d`, `!2w`, `!20.11.`, `!20.11.2026`, `!11-20`, `!2026-11-20`.
  A standalone `!!` marks the task urgent.
- Enter adds and keeps the dialog open; Ctrl+Enter adds and opens the task.

### Daily notes
- Many per day, each with a title. **New note** creates one dated now, cursor
  in the title field.
- `Ctrl+Shift+T` inserts the current time anywhere (all editors).
- Templates in `templates/*.md` (seeded: Standup, Meeting) with `{{date}}`, `{{time}}`,
  `{{weekday}}`, `{{yesterday}}`, `{{cursor}}`. The daily `+` is a split button
  (click = default template or blank; arrow = pick / edit / new template). A
  template can be marked as default.

### Pages
- Undated titled documents. Flat list: pinned first, then by last edit; rows show
  the note's project. Optional project chip in the detail header (see *Projects*).

## Vault layout (files are the single source of truth, no database)

```
<vault>/
├── tasks/<slug>.md
├── daily/<YYYY>/<YYYY-MM-DD>_<HHMM>_<slug>.md
├── notes/<slug>.md
├── projects/<slug>.md   (just `title:`)
├── attachments/<YYYY>/<MM>/<YYYY-MM-DD>_<HHMMSS>[_n].<ext>
└── .trash/            (deleted items are moved here, mirroring their path)
```

Front-matter example (task):

```markdown
---
title: Fix calibration export
status: in-progress
deadline: 2026-11-20
project: Calibration
created: 2026-11-10T09:12
---

## 2026-11-10
Initial scope …
```

- Files are renamed when the title changes (slug of title, collisions get `-2`, `-3`, …).
- Image links are relative to the note file, so renames never break them.
- The whole vault is scanned on startup and kept in memory (titles, metadata,
  full text, links). `QFileSystemWatcher` picks up external edits; if the open
  document changed on disk while unsaved edits exist, the user chooses.
- Vault location is chosen on first launch (create or open a folder), stored in
  `QSettings`, switchable via *File → Open vault…*, overridable with `--vault`.

## Editor (Obsidian-style live preview)

- Markdown source stays visible and is styled (headings larger, bold, code, …).
- Images (`![](path)`, optional width `![|400](path)`) render inline below the
  link line, scaled down to editor width; click opens a full-size overlay.
- **Paste** (`Ctrl+V`): clipboard image → saved as PNG into attachments; copied
  image files → copied into attachments keeping their format; otherwise plain
  text. **Drag & drop** of image files → copied into attachments. Each image
  gets its own `![](…)` line. No recompression.
- Any other file pasted or dropped (videos, PDFs, documents…) is copied into
  attachments keeping its name; videos embed as `![](x.webm)` with an inline player
  (H.264 MP4 is not decodable by QtWebEngine's open codecs → "open in player"
  fallback), other files become `[name](…)` links rendered as clickable file chips.
  File-manager drops are handled in Qt so large files never go through JavaScript.
  Links are relative and URL-encoded.
- Removing an image link never deletes the file (*Tools → Clean unused
  attachments* is a later feature).
- `[[wikilinks]]` by title with autocomplete on `[[`; `Ctrl+Click` opens the
  target. Unresolved links are greyed out.
- Autosave ~1 s after typing stops. Theme follows the system light/dark setting.
- Markdown-ish shortcuts: `Ctrl+B`, `Ctrl+I`, `Ctrl+Shift+T` (time).

## Main window

Three panes:

1. **Left rail**: Tasks / Daily / Notes (`Ctrl+1/2/3`). Tasks shows an
   overdue-count badge.
2. **Middle list**
   - Tasks: project filter + title filter; groups *Urgent* (red), *Overdue* (red), *Today*,
     *This week* (Mon–Sun), *Later*, *No deadline*, then collapsible *Waiting*
     and *Done* (last 30 days by default, "show all" toggle; sorted by
     completion date).
   - Daily: calendar with markers on days that have notes; notes grouped by
     day (`Thu 2026-11-13`), newest first.
   - Notes: pinned first, then last edited.
3. **Right pane**: metadata strip (title, status, deadline, project / pin) +
   editor + collapsible **Mentioned in** backlinks panel with snippets.

- One open document at a time, Back/Forward with `Alt+←/→`.
- `Ctrl+N` new item in current section, `Ctrl+T` new task, `Ctrl+Shift+D`
  new daily note.
- Renaming an item offers to update `[[links]]` that point to it.
- Task rows show checklist progress (`✓ 2/5`). Task and note rows can be dragged
  onto a project or the Inbox in the sidebar (a note dropped on Inbox loses its project).
- Deleting is a 1-second hold on the trash button; a toast offers **Undo**.
- **Delete** asks for confirmation and moves the file to `<vault>/.trash/`.

## Search

- **Quick switcher** `Ctrl+P`: fuzzy match on titles of all items.
- **Full-text search** `Ctrl+Shift+F`: case-insensitive, all words must occur;
  results with highlighted snippet, type filter and optional date range;
  opening a result scrolls to the match.

## Deadlines & top bar

Red overdue items, highlighted Today / This week groups, overdue badges. On desktops
with a tray/AppIndicator area (Ubuntu's top bar) the app shows an icon with the
overdue count and a menu of urgent / overdue / today / this-week tasks, Quick add, Open and
Quit; closing the window keeps it running there (toggle under *View*).

## Packaging

- `packaging/build-deb.sh` builds `task-tracker_<version>_amd64.deb` inside the
  devcontainer: standalone CPython (python-build-standalone via uv, relocatable)
  with the locked dependencies and the app wheel installed directly into it under
  `/opt/task-tracker/python`, launcher `/usr/bin/task-tracker`, `.desktop` entry
  and icon. No venv, because venvs hard-code absolute build paths.
- `packaging/trim_pyside.py` keeps only the Qt modules/plugins the app uses and
  the Qt libraries they link against (ldd closure): ~135 MB .deb, ~480 MB installed.
- The build runs a GUI smoke test of the staged tree under Xvfb.
- Ships an AppArmor profile (`/etc/apparmor.d/task-tracker`) so QtWebEngine's
  Chromium sandbox works with Ubuntu's user-namespace restrictions.
- `Depends:` lists the Qt system libraries, with t64 alternatives
  (e.g. `libasound2t64 | libasound2`) for 24.04+.

## Visual design

- Design tokens (light + dark) in `theme.py` drive a generated Qt stylesheet and
  are passed to the editor as CSS variables, so the whole window is one theme.
- Bundled **Inter** variable font (SIL OFL, `resources/fonts/`), indigo accent,
  rounded controls, custom-painted list rows with status glyphs and deadline chips,
  hand-drawn SVG line icons.
- Sidebar with section navigation, overdue badge and a dark-mode toggle
  (`Ctrl+Shift+L`); *View → Theme* also offers "System".

## Defaults

English UI, ISO dates, week starts Monday, no spell check, tests with pytest
and pytest-qt (under Xvfb).

## Out of scope for v1

Desktop notifications, priority levels, recurrence, tags, OCR of images, git auto-commit, attachment cleanup
tool, tabs/multiple windows, Today view, weekly report export.
