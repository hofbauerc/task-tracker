from datetime import datetime

import pytest
from PySide6.QtGui import QColor, QGuiApplication, QImage

from task_tracker.editor_widget import EditorWidget
from task_tracker.vault import Kind, Vault

NOW = datetime(2026, 11, 13, 14, 32, 1)


def run_js(qtbot, editor, script):
    result = {}
    editor.page().runJavaScript(script, 0, lambda r: result.setdefault("v", r))
    qtbot.waitUntil(lambda: "v" in result, timeout=5000)
    return result["v"]


@pytest.fixture
def editor(qtbot, tmp_path):
    vault = Vault(tmp_path)
    vault.ensure_structure()
    w = EditorWidget()
    w.vault = vault
    w.now = lambda: NOW
    qtbot.addWidget(w)
    w.resize(800, 600)
    w.show()
    qtbot.waitUntil(lambda: w.is_ready, timeout=20000)
    return w


def test_set_document_and_edit_roundtrip(qtbot, editor):
    item = editor.vault.create(Kind.TASK, "T", now=NOW)
    doc = editor.set_document(item.path, "## 2026-11-13\nhello", cursor=None)
    assert run_js(qtbot, editor, "window.editorApi.getText()") == "## 2026-11-13\nhello"

    with qtbot.waitSignal(editor.textEdited, timeout=3000) as sig:
        run_js(qtbot, editor, "window.editorApi.replaceText('changed', 7); 1")
    assert sig.args == [doc, "changed"]


def test_paste_image_from_clipboard(qtbot, editor):
    item = editor.vault.create(Kind.DAILY, "Standup", now=NOW)
    editor.set_document(item.path, "", focus=True)
    img = QImage(20, 10, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    QGuiApplication.clipboard().setImage(img)
    result = editor.paste_from_clipboard()
    assert result == {"snippets": ["![](../../attachments/2026/11/2026-11-13_143201.png)"]}
    saved = editor.vault.root / "attachments/2026/11/2026-11-13_143201.png"
    assert QImage(str(saved)).size() == img.size()


def test_paste_text_from_clipboard(qtbot, editor):
    item = editor.vault.create(Kind.PAGE, "P", now=NOW)
    editor.set_document(item.path, "")
    QGuiApplication.clipboard().setText("plain text")
    assert editor.paste_from_clipboard() == {"text": "plain text"}


def test_image_widget_renders(qtbot, editor):
    item = editor.vault.create(Kind.TASK, "Img", now=NOW)
    img = QImage(40, 30, QImage.Format.Format_RGB32)
    img.fill(QColor("blue"))
    path = editor.vault.root / "attachments" / "x.png"
    img.save(str(path))
    editor.set_document(item.path, "text\n![|400](../attachments/x.png)\n")
    qtbot.waitUntil(
        lambda: (
            run_js(
                qtbot,
                editor,
                "(() => { const i = document.querySelector('.cm-images img');"
                " return i && i.complete && i.naturalWidth; })()",
            )
            == 40
        ),
        timeout=5000,
    )
