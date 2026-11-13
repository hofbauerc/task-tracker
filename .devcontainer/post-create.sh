#!/usr/bin/env bash
set -euo pipefail

# The uv cache volume is created root-owned on first use.
sudo chown -R "$(id -u):$(id -g)" "$HOME/.cache/uv" 2>/dev/null || true

if [[ -f pyproject.toml ]]; then
    echo "pyproject.toml found -> uv sync"
    uv sync --all-extras --all-groups
else
    echo "No pyproject.toml yet. Bootstrap with e.g.:"
    echo "  uv init --package && uv add pyside6 && uv add --dev jupyterlab ipykernel pytest pytest-qt ruff"
fi

echo
if [[ -n "${DISPLAY:-}" ]]; then
    echo "DISPLAY=$DISPLAY (test the X11 forwarding with: xeyes)"
else
    echo "DISPLAY is not set; GUI windows will not show. Use 'xvfb-run' for headless runs."
fi
