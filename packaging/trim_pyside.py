"""Remove unused parts of PySide6/Qt from the staged .deb tree.

Keeps the Python modules the app imports plus the Qt plugins needed for a
desktop session, then keeps exactly the Qt shared libraries those link against
(transitively, as reported by ldd). Everything else in PySide6/Qt/lib goes.

Usage: python trim_pyside.py <site-packages>
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

KEEP_MODULES = {
    "QtCore",
    "QtGui",
    "QtWidgets",
    "QtNetwork",
    "QtWebChannel",
    "QtWebEngineCore",
    "QtWebEngineWidgets",
    "QtPrintSupport",
}
KEEP_PLUGIN_DIRS = {
    "platforms",
    "platformthemes",
    "platforminputcontexts",
    "imageformats",
    "iconengines",
    "xcbglintegrations",
    "generic",
    "tls",
    "networkinformation",
    "wayland-decoration-client",
    "wayland-graphics-integration-client",
    "wayland-shell-integration",
}
# Plugins in kept dirs that pull in libraries we do not want.
DROP_PLUGINS = re.compile(r"libqpdf|libqwebp?view|libqtvirtualkeyboard|libqsvgicon_quick")


class Unresolved(Exception):
    pass


def ldd_qt_deps(path: Path, qt_lib: Path) -> set[str]:
    out = subprocess.run(["ldd", str(path)], capture_output=True, text=True).stdout
    deps = set()
    for line in out.splitlines():
        m = re.match(r"\s*(\S+) => (\S+)", line)
        if m and Path(m.group(2)).parent.resolve() == qt_lib.resolve():
            deps.add(m.group(1))
        elif "not found" in line and line.strip().startswith("libQt6"):
            raise Unresolved(f"{path.name}: {line.strip()}")
    return deps


def lib_stem(name: str) -> str:
    return name.split(".so")[0]


def main(site: Path) -> None:
    pyside = site / "PySide6"
    qt = pyside / "Qt"
    qt_lib = qt / "lib"
    before = sum(f.stat().st_size for f in pyside.rglob("*") if f.is_file())

    # 1. Python binding modules
    for f in pyside.glob("Qt*.abi3.so"):
        if f.name.split(".")[0] not in KEEP_MODULES:
            f.unlink()
    for f in pyside.glob("Qt*.pyi"):
        if f.stem not in KEEP_MODULES:
            f.unlink()

    # 2. Plugins, QML, metatypes
    for d in (qt / "plugins").iterdir():
        if d.name not in KEEP_PLUGIN_DIRS:
            shutil.rmtree(d)
    for f in (qt / "plugins").rglob("*.so"):
        if DROP_PLUGINS.search(f.name):
            f.unlink()
    for d in ("qml", "metatypes"):
        shutil.rmtree(qt / d, ignore_errors=True)

    # 3. Dependency closure of what is left
    required = [*pyside.glob("Qt*.abi3.so"), *(site / "shiboken6").glob("*.so*")]
    required += [p for p in (qt / "libexec").iterdir() if p.is_file()]
    keep: set[str] = set()
    for s in required:
        keep |= {lib_stem(n) for n in ldd_qt_deps(s, qt_lib)}  # Unresolved -> build fails
    for plugin in (qt / "plugins").rglob("*.so"):
        try:
            keep |= {lib_stem(n) for n in ldd_qt_deps(plugin, qt_lib)}
        except Unresolved as e:
            print(f"  dropping plugin with missing Qt dependency: {e}")
            plugin.unlink()

    removed = 0
    for f in qt_lib.iterdir():
        if f.name.endswith(".so") or ".so." in f.name:
            if lib_stem(f.name) not in keep:
                f.unlink()
                removed += 1

    # 4. Translations: keep WebEngine locale paks (needed at runtime) + English Qt base.
    tr = qt / "translations"
    for f in tr.glob("*.qm"):
        if not re.match(r"qt(base)?_(en|de)\.qm$", f.name):
            f.unlink()

    after = sum(f.stat().st_size for f in pyside.rglob("*") if f.is_file())
    print(
        f"  PySide6: {before / 2**20:.0f} MB -> {after / 2**20:.0f} MB "
        f"({removed} Qt libs removed, {len(keep)} kept)"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
