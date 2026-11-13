#!/bin/sh
# Launcher for the self-contained Task Tracker install in /opt/task-tracker.
export PYTHONNOUSERSITE=1
unset PYTHONPATH PYTHONHOME
exec /opt/task-tracker/python/bin/python3 -I -m task_tracker.app "$@"
