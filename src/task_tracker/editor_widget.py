"""QWebEngineView hosting the CodeMirror Markdown editor."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QImage
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from .vault import IMAGE_EXTENSIONS, Vault

EDITOR_HTML = Path(__file__).parent / "resources" / "editor" / "editor.html"


def image_to_png(image: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


class Bridge(QObject):
    """Object exposed to JavaScript as `bridge`."""

    def __init__(self, editor: EditorWidget):
        super().__init__(editor)
        self._editor = editor

    @Slot()
    def ready(self) -> None:
        self._editor._on_ready()

    @Slot(int, str)
    def textChanged(self, doc_id: int, text: str) -> None:  # noqa: N802 (JS API)
        self._editor._on_text(doc_id, text)

    @Slot(str)
    def openLink(self, title: str) -> None:  # noqa: N802
        self._editor.linkActivated.emit(title)

    @Slot(str)
    def openUrl(self, url: str) -> None:  # noqa: N802
        QDesktopServices.openUrl(QUrl(url))

    @Slot(result=str)
    def handlePaste(self) -> str:  # noqa: N802
        return json.dumps(self._editor.paste_from_clipboard())

    @Slot(str, str, result=str)
    def saveImageData(self, name: str, b64: str) -> str:  # noqa: N802
        return self._editor.save_image_data(name, base64.b64decode(b64))


class _Page(QWebEnginePage):
    """Keep navigation inside the editor; open external links in the browser."""

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return False
        return nav_type != QWebEnginePage.NavigationType.NavigationTypeLinkClicked


class EditorWidget(QWebEngineView):
    """Markdown editor. Emits `textEdited(doc_id, text)` whenever the user types."""

    textEdited = Signal(int, str)
    linkActivated = Signal(str)
    loaded = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vault: Vault | None = None
        self.note_path: Path | None = None  # path of the document being edited
        self.now: Callable[[], datetime] = datetime.now
        self.is_ready = False
        self._queue: list[str] = []
        self._doc_counter = 0
        self.doc_id = 0

        page = _Page(self)
        self.setPage(page)
        s = page.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False)

        self._bridge = Bridge(self)
        self._channel = QWebChannel(page)
        self._channel.registerObject("bridge", self._bridge)
        page.setWebChannel(self._channel)
        self.load(QUrl.fromLocalFile(str(EDITOR_HTML)))

    # ------------------------------------------------------------------ file drops
    # Files dragged from a file manager are handled here (the inner Chromium widget
    # does not accept drops, so Qt delivers them to the view). Copying straight from
    # disk keeps large videos out of the JavaScript bridge.
    @staticmethod
    def _local_files(mime) -> list[Path]:
        if mime is None or not mime.hasUrls():
            return []
        return [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]

    def dragEnterEvent(self, event):  # noqa: N802
        if self.note_path is not None and self._local_files(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):  # noqa: N802
        if self.note_path is not None and self._local_files(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):  # noqa: N802
        files = self._local_files(event.mimeData())
        if self.note_path is None or not files:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        pos = event.position()
        snippets = self.attach_files(files)
        if snippets:
            self._call("insertAt", pos.x(), pos.y(), snippets)

    # ------------------------------------------------------------------ JS plumbing
    def _on_ready(self) -> None:
        self.is_ready = True
        for script in self._queue:
            self.page().runJavaScript(script)
        self._queue.clear()
        self.loaded.emit()

    def _call(self, fn: str, *args) -> None:
        script = f"window.editorApi.{fn}({', '.join(json.dumps(a) for a in args)});"
        if self.is_ready:
            self.page().runJavaScript(script)
        else:
            self._queue.append(script)

    def _on_text(self, doc_id: int, text: str) -> None:
        self.textEdited.emit(doc_id, text)

    # ------------------------------------------------------------------ public API
    def set_document(
        self, path: Path | None, text: str, cursor: int | None = None, focus: bool = False
    ) -> int:
        """Show a new document. Returns the doc id used in `textEdited`."""
        self._doc_counter += 1
        self.doc_id = self._doc_counter
        self.note_path = path
        base = QUrl.fromLocalFile(str(path.parent) + "/").toString() if path else ""
        self._call("setDocument", self.doc_id, text, base, cursor, focus)
        return self.doc_id

    def update_path(self, path: Path) -> None:
        """The current document was renamed/moved (links are relative to it)."""
        self.note_path = path

    def replace_text(self, text: str, cursor: int | None = None) -> None:
        self._call("replaceText", text, cursor)

    def set_titles(self, titles: list[dict]) -> None:
        self._call("setTitles", titles)

    def set_theme(self, dark: bool, css_vars: dict[str, str]) -> None:
        """Apply the app theme (CSS custom properties from theme.css_vars)."""
        if bg := css_vars.get("--base"):
            self.page().setBackgroundColor(QColor(bg))  # no white flash while loading
        self._call("setTheme", dark, css_vars)

    def select_range(self, offset: int, length: int = 0) -> None:
        self._call("selectRange", offset, length)

    def focus_editor(self) -> None:
        self.setFocus()
        self._call("focus")

    def flush(self) -> None:
        self._call("flush")

    # ------------------------------------------------------------------ images
    def _snippet(self, attachment: Path) -> str:
        assert self.note_path is not None
        return Vault.attachment_snippet(attachment, self.note_path)

    def attach_files(self, files: list[Path]) -> list[str]:
        """Copy local files into attachments; returns their Markdown snippets."""
        if self.vault is None or self.note_path is None:
            return []
        return [
            self._snippet(self.vault.copy_attachment(f, self.now())) for f in files if f.is_file()
        ]

    def save_image_data(self, name: str, data: bytes) -> str:
        if self.vault is None or self.note_path is None or not data:
            return ""
        ext = Path(name).suffix.lower()
        if ext not in IMAGE_EXTENSIONS:
            ext = ".png"
        return self._snippet(self.vault.save_attachment(data, ext, self.now()))

    def paste_from_clipboard(self) -> dict:
        """Decide what Ctrl+V inserts: {'snippets': [...]} for files/images, else {'text': ...}."""
        mime = QGuiApplication.clipboard().mimeData()
        if mime is None:
            return {}
        can_attach = self.vault is not None and self.note_path is not None

        if can_attach and mime.hasUrls():
            files = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
            files = [f for f in files if f.is_file()]  # copied files of any type
            if files:
                return {"snippets": self.attach_files(files)}

        text = mime.text() if mime.hasText() else ""
        if can_attach and mime.hasImage() and not text.strip():
            image = QImage(mime.imageData())
            if not image.isNull():
                path = self.vault.save_attachment(image_to_png(image), "png", self.now())
                return {"snippets": [self._snippet(path)]}
        return {"text": text}
