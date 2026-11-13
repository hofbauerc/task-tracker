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

## Install on the host

```bash
packaging/build-deb.sh                 # inside the devcontainer
sudo apt install ./packaging/out/task-tracker_*_amd64.deb   # on the host
```
