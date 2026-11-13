"""Application entry point."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _in_container() -> bool:
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def _configure_webengine_env() -> None:
    # Chromium's sandbox needs user namespaces, which containers usually block.
    # On a normal host install the AppArmor profile shipped with the .deb allows it.
    if _in_container() or os.environ.get("TASK_TRACKER_NO_SANDBOX"):
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        if "--disable-gpu" not in flags:
            os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + " --disable-gpu").strip()


def choose_vault_interactively(parent=None) -> Path | None:
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    QMessageBox.information(
        parent,
        "Welcome to Task Tracker",
        "Choose a folder for your vault.\n\n"
        "Tasks, daily notes, pages and pasted images are stored there as plain "
        "Markdown and image files. Pick an empty folder to start fresh, or an "
        "existing vault to open it.",
    )
    path = QFileDialog.getExistingDirectory(
        parent, "Choose or create a vault folder", str(Path.home())
    )
    return Path(path) if path else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="task-tracker", description="Task Tracker")
    parser.add_argument("--vault", help="vault folder to open (overrides the saved setting)")
    args, qt_args = parser.parse_known_args(argv if argv is not None else sys.argv[1:])

    _configure_webengine_env()

    from PySide6.QtCore import QCoreApplication, QSettings, Qt
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QCoreApplication.setOrganizationName("task-tracker")
    QCoreApplication.setApplicationName("Task Tracker")
    app = QApplication(["task-tracker", *qt_args])  # argv[0] -> X11 WM_CLASS instance
    app.setStyle("Fusion")
    app.setDesktopFileName("task-tracker")

    from .icons import app_icon
    from .main_window import MainWindow
    from .vault import Vault

    app.setWindowIcon(app_icon())
    settings = QSettings()

    if args.vault:
        vault_path = Path(args.vault).expanduser()
    else:
        saved = settings.value("vault")
        vault_path = Path(saved) if saved and Path(saved).is_dir() else None
        if vault_path is None:
            vault_path = choose_vault_interactively()
            if vault_path is None:
                return 0
            settings.setValue("vault", str(vault_path))

    vault_path.mkdir(parents=True, exist_ok=True)
    window = MainWindow(Vault(vault_path), settings)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
