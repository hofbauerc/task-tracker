#!/usr/bin/env bash
# Build a self-contained task-tracker_<version>_amd64.deb.
#
# Layout installed on the host:
#   /opt/task-tracker/python/        standalone CPython (python-build-standalone via uv)
#                                    with PySide6 + task_tracker installed into it
#   /usr/bin/task-tracker            launcher
#   /usr/share/applications/…        desktop entry
#   /usr/share/icons/hicolor/…       icon
#   /etc/apparmor.d/task-tracker     lets QtWebEngine's sandbox use user namespaces
#
# Run inside the devcontainer (Debian bookworm, older glibc than Ubuntu 24.04).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
OUT="$HERE/out"
WORK="$OUT/work"
ROOT="$WORK/root"
PY_VERSION="${PY_VERSION:-3.12}"

BASE_VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$REPO/pyproject.toml" | head -1)"
# Every build gets a newer Debian version (base+timestamp), so installing a fresh
# build over an older one is a normal upgrade. RELEASE=1 builds the plain version.
if [[ "${RELEASE:-0}" == "1" ]]; then
    VERSION="$BASE_VERSION"
else
    VERSION="${BASE_VERSION}+$(date +%Y%m%d%H%M)"
fi
ARCH="amd64"
DEB="$OUT/task-tracker_${VERSION}_${ARCH}.deb"

echo "==> Building task-tracker $VERSION"
rm -rf "$WORK"
mkdir -p "$ROOT/opt/task-tracker" "$WORK/dist"

echo "==> Building wheel"
(cd "$REPO" && uv build --wheel --out-dir "$WORK/dist" >/dev/null)
WHEEL="$(ls "$WORK"/dist/task_tracker-*.whl)"

echo "==> Fetching standalone Python $PY_VERSION"
UV_PYTHON_PREFERENCE=only-managed uv python install "$PY_VERSION" \
    --install-dir "$WORK/python-dl" --no-bin >/dev/null
PY_SRC="$(find "$WORK/python-dl" -maxdepth 1 -type d -name "cpython-${PY_VERSION}*-linux-x86_64-gnu" | head -1)"
[[ -n "$PY_SRC" ]] || { echo "standalone Python not found" >&2; exit 1; }
cp -a "$PY_SRC" "$ROOT/opt/task-tracker/python"
PY="$ROOT/opt/task-tracker/python/bin/python3"
rm -f "$ROOT/opt/task-tracker/python/lib/python${PY_VERSION}/EXTERNALLY-MANAGED"

echo "==> Installing app + dependencies (locked versions)"
(cd "$REPO" && uv export --frozen --no-dev --no-emit-project --no-hashes \
    --format requirements-txt > "$WORK/requirements.txt")
uv pip install --python "$PY" --no-cache --compile-bytecode \
    -r "$WORK/requirements.txt" "$WHEEL" >/dev/null

echo "==> Trimming"
PYLIB="$ROOT/opt/task-tracker/python/lib/python${PY_VERSION}"
rm -rf "$PYLIB/test" "$PYLIB/idlelib" "$PYLIB/tkinter" "$PYLIB/turtledemo" \
       "$PYLIB/ensurepip" "$PYLIB"/lib2to3 \
       "$ROOT/opt/task-tracker/python/share" "$ROOT/opt/task-tracker/python/include"
rm -f "$ROOT/opt/task-tracker/python/lib/"libtcl* "$ROOT/opt/task-tracker/python/lib/"libtk*
rm -rf "$ROOT/opt/task-tracker/python/lib/"tcl* "$ROOT/opt/task-tracker/python/lib/"tk*
rm -f "$PYLIB"/lib-dynload/_tkinter*.so
SITE="$PYLIB/site-packages"
rm -rf "$SITE"/pip "$SITE"/pip-*.dist-info "$ROOT/opt/task-tracker/python/bin/"pip*
"$PY" -I "$HERE/trim_pyside.py" "$SITE"
find "$ROOT/opt/task-tracker" -name "*.a" -delete
find "$ROOT/opt/task-tracker" -type d -name "__pycache__" -path "*/test*/*" -prune -exec rm -rf {} +

echo "==> Desktop integration"
install -Dm755 "$HERE/files/task-tracker.sh" "$ROOT/usr/bin/task-tracker"
install -Dm644 "$HERE/files/task-tracker.desktop" "$ROOT/usr/share/applications/task-tracker.desktop"
install -Dm644 "$REPO/src/task_tracker/resources/icons/task-tracker.svg" \
    "$ROOT/usr/share/icons/hicolor/scalable/apps/task-tracker.svg"
install -Dm644 "$HERE/files/apparmor-task-tracker" "$ROOT/etc/apparmor.d/task-tracker"

echo "==> Smoke test (staged tree)"
"$PY" -I -c "import task_tracker, PySide6.QtWebEngineWidgets, yaml; print('  imports ok, PySide6', PySide6.__version__)"
if command -v xvfb-run >/dev/null 2>&1; then
    QTWEBENGINE_DISABLE_SANDBOX=1 QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu \
        xvfb-run -a "$PY" -I "$HERE/smoke_test.py" 2>&1 | grep -E "^  |Error|Traceback" || true
    QTWEBENGINE_DISABLE_SANDBOX=1 QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu \
        xvfb-run -a "$PY" -I "$HERE/smoke_test.py" >/dev/null 2>&1 \
        || { echo "GUI smoke test failed" >&2; exit 1; }
else
    echo "  (xvfb-run not available, skipping GUI smoke test)"
fi

echo "==> Control files"
mkdir -p "$ROOT/DEBIAN"
SIZE_KB="$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)"
cat > "$ROOT/DEBIAN/control" <<EOF
Package: task-tracker
Version: $VERSION
Architecture: $ARCH
Maintainer: Task Tracker <noreply@localhost>
Installed-Size: $SIZE_KB
Section: utils
Priority: optional
Depends: libc6 (>= 2.28), libgl1, libegl1, libopengl0, libfontconfig1, libfreetype6,
 libglib2.0-0t64 | libglib2.0-0, libdbus-1-3, libx11-6, libx11-xcb1, libxcb1,
 libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0,
 libxcb-render-util0, libxcb-shape0, libxcb-shm0, libxcb-sync1, libxcb-xfixes0,
 libxcb-xinerama0, libxcb-xkb1, libxkbcommon0, libxkbcommon-x11-0, libxrender1,
 libxi6, libsm6, libice6, libwayland-client0, libwayland-cursor0, libwayland-egl1,
 libnss3, libnspr4, libxcomposite1, libxdamage1, libxrandr2, libxtst6, libxshmfence1,
 libxkbfile1, libgbm1, libdrm2, libasound2t64 | libasound2, libexpat1,
 libxcb-dri3-0, libxcb-glx0, libxcb-render0, libxcb-util1, libxext6, libxfixes3,
 libxss1, libwayland-server0, libpng16-16t64 | libpng16-16
Recommends: apparmor, fonts-noto-color-emoji
Homepage: https://localhost/task-tracker
Description: Personal task tracker with dated Markdown notes
 Tasks with deadlines and a dated log, several titled daily notes per day and
 undated reference pages, stored as Markdown files in a folder of your choice.
 Screenshots can be pasted straight into notes. Self-contained: ships its own
 Python and Qt under /opt/task-tracker.
EOF
echo "/etc/apparmor.d/task-tracker" > "$ROOT/DEBIAN/conffiles"

cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    if command -v apparmor_parser >/dev/null 2>&1 && [ -d /sys/kernel/security/apparmor ]; then
        apparmor_parser -r -T -W /etc/apparmor.d/task-tracker 2>/dev/null || \
            echo "task-tracker: could not load AppArmor profile (older AppArmor?); continuing" >&2
    fi
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && \
        gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
fi
exit 0
EOF
cat > "$ROOT/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    if command -v apparmor_parser >/dev/null 2>&1 && [ -d /sys/kernel/security/apparmor ]; then
        apparmor_parser -R /etc/apparmor.d/task-tracker 2>/dev/null || true
    fi
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || true
fi
exit 0
EOF
chmod 755 "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"

echo "==> dpkg-deb"
rm -f "$DEB"
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$DEB" >/dev/null
# keep only the newest build, plus a stable name for the install command
find "$OUT" -maxdepth 1 -name 'task-tracker_*_amd64.deb' ! -name "$(basename "$DEB")" -delete
ln -sf "$(basename "$DEB")" "$OUT/task-tracker_latest_amd64.deb"
echo "==> Done: $DEB ($(du -h "$DEB" | cut -f1), installed ~$((SIZE_KB / 1024)) MB)"
