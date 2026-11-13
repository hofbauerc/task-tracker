# Task Tracker

Personal desktop task tracker: tasks with deadlines and a dated log, several
titled daily notes per day, undated reference pages — all stored as Markdown
files in a folder ("vault"), with screenshots pasted inline.

See [docs/DESIGN.md](docs/DESIGN.md).

## Development (devcontainer)

```bash
uv sync
uv run task-tracker --vault ~/TaskTracker   # opens the GUI (X11 forwarded)
uv run pytest
```

Rebuild the editor bundle after changing `editor/src`:

```bash
cd editor && npm install && npm run build
```

## Install on the host (Ubuntu 24.04+)

```bash
packaging/build-deb.sh                                           # in the devcontainer
sudo apt install ./packaging/out/task-tracker_latest_amd64.deb   # on the host, in the repo folder
```

Then start *Task Tracker* from the app menu (or `task-tracker`). On first launch
it asks for the vault folder. Uninstall with `sudo apt remove task-tracker`
(your vault is never touched).

**Updating:** every build gets a newer version (`<version>+<timestamp>`), so after
changes just run the same two commands again; apt upgrades in place and keeps your
vault and settings. `RELEASE=1 packaging/build-deb.sh` builds the plain version.

Theme follows the system; override via *View → Theme*. If QtWebEngine's sandbox
fails on an unusual setup, start with `TASK_TRACKER_NO_SANDBOX=1 task-tracker`.
