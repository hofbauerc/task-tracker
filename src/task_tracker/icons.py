"""Line icons (inline SVG, drawn for this app) and status icons."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import theme

APP_ICON = Path(__file__).parent / "resources" / "icons" / "task-tracker.svg"

# 24x24 stroke icons; "currentColor" is replaced by the requested colour.
_PATHS = {
    "tasks": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
    "daily": '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/>'
    '<path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "notes": '<path d="M14 3H7.5A2.5 2.5 0 0 0 5 5.5v13A2.5 2.5 0 0 0 7.5 21h9a2.5 2.5 0 0 0 '
    '2.5-2.5V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "plus-circle": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18'
    'l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4L6 18M18 6l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12'
    'M9 7V4.5h6V7"/>',
    "pin": '<path d="M12 16.5V21M8.5 3.5h7l-1 5.5 3 3v2h-11v-2l3-3z"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/>'
    '<path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6"/>',
    "chevron-left": '<path d="M15 6l-6 6 6 6"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
    '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "folder": '<path d="M3.5 7.5A2.5 2.5 0 0 1 6 5h3.5l2 2.5H18a2.5 2.5 0 0 1 2.5 2.5v7.5A2.5 '
    '2.5 0 0 1 18 20H6a2.5 2.5 0 0 1-2.5-2.5z"/>',
    "inbox": '<path d="M3.5 13.5l2.6-7.2A2 2 0 0 1 8 5h8a2 2 0 0 1 1.9 1.3l2.6 7.2V18a2 2 0 0 1-2 '
    '2h-13a2 2 0 0 1-2-2z"/><path d="M3.5 13.5H8l1.5 2.5h5l1.5-2.5h4.5"/>',
    "archive": '<rect x="3.5" y="4" width="17" height="5" rx="1.5"/>'
    '<path d="M5.5 9v9a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V9M10 13h4"/>',
    "more": '<circle cx="5.5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/>'
    '<circle cx="18.5" cy="12" r="1.2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5V12l3 2"/>',
    "flag": '<path d="M5.5 21V4.5"/><path d="M5.5 4.5h11l-2.5 4 2.5 4h-11"/>',
}


def svg(name: str, stroke: str, width: float = 2.0) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
        f'fill="none" stroke="{stroke}" stroke-width="{width}" stroke-linecap="round" '
        f'stroke-linejoin="round">{_PATHS[name]}</svg>'
    )


@cache
def _icon(name: str, stroke: str, size: int) -> QIcon:
    pm = QPixmap()
    pm.loadFromData(QByteArray(svg(name, stroke).encode()), "SVG")
    if pm.isNull():  # SVG image plugin missing: fall back to an empty icon
        return QIcon()
    return QIcon(
        pm.scaled(
            size * 2,
            size * 2,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    )


def icon(name: str, color: str | QColor | None = None, size: int = 18) -> QIcon:
    c = color.name() if isinstance(color, QColor) else (color or theme.current().muted)
    return _icon(name, c, size)


def app_icon() -> QIcon:
    return QIcon(str(APP_ICON))


# ---------------------------------------------------------------------------- status


def status_color(status: str) -> QColor:
    t = theme.current()
    return QColor(
        {"todo": t.faint, "in-progress": t.accent, "waiting": t.warning, "done": t.success}.get(
            status, t.faint
        )
    )


def _round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def paint_status(p: QPainter, rect: QRectF, status: str) -> None:
    """Draw the status glyph into `rect` (square)."""
    color = status_color(status)
    s = rect.width()
    r = QRectF(rect.x() + s * 0.12, rect.y() + s * 0.12, s * 0.76, s * 0.76)
    lw = max(1.4, s * 0.1)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if status == "done":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(r)
        p.setPen(_round_pen(QColor("white"), lw))
        c = r.center()
        u = r.width() / 10
        p.drawPolyline(
            [
                QPointF(c.x() - 2.6 * u, c.y()),
                QPointF(c.x() - 0.6 * u, c.y() + 2 * u),
                QPointF(c.x() + 2.8 * u, c.y() - 2 * u),
            ]
        )
    else:
        p.setPen(QPen(color, lw))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
        if status == "in-progress":
            path = QPainterPath()
            inner = r.adjusted(lw * 1.2, lw * 1.2, -lw * 1.2, -lw * 1.2)
            path.moveTo(inner.center())
            path.arcTo(inner, 90, -180)
            path.closeSubpath()
            p.fillPath(path, color)
        elif status == "waiting":
            p.setPen(_round_pen(color, lw))
            c = r.center()
            u = r.width() / 10
            p.drawLine(
                QPointF(c.x() - 1.5 * u, c.y() - 2 * u), QPointF(c.x() - 1.5 * u, c.y() + 2 * u)
            )
            p.drawLine(
                QPointF(c.x() + 1.5 * u, c.y() - 2 * u), QPointF(c.x() + 1.5 * u, c.y() + 2 * u)
            )
    p.restore()


@cache
def _status_icon(status: str, dark: bool) -> QIcon:
    size, dpr = 16, 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_status(p, QRectF(0, 0, size, size), status)
    p.end()
    return QIcon(pm)


def status_icon(status: str) -> QIcon:
    return _status_icon(status, theme.current().dark)
