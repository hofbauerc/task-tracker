"""Small programmatic icons (no icon theme dependency)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

APP_ICON = Path(__file__).parent / "resources" / "icons" / "task-tracker.svg"

STATUS_COLORS = {
    "todo": QColor("#8c959f"),
    "in-progress": QColor("#2f81f7"),
    "waiting": QColor("#d29922"),
    "done": QColor("#2da44e"),
}


def app_icon() -> QIcon:
    return QIcon(str(APP_ICON))


def _round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


@cache
def status_icon(status: str) -> QIcon:
    size, dpr = 16, 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = STATUS_COLORS.get(status, STATUS_COLORS["todo"])
    rect = QRectF(2.5, 2.5, 11, 11)
    if status == "todo":
        p.setPen(QPen(color, 1.6))
        p.drawEllipse(rect)
    elif status == "in-progress":
        p.setPen(QPen(color, 1.6))
        p.drawEllipse(rect)
        path = QPainterPath()
        path.moveTo(rect.center())
        path.arcTo(rect, 90, -180)
        path.closeSubpath()
        p.fillPath(path, color)
    elif status == "waiting":
        p.setPen(QPen(color, 1.6))
        p.drawEllipse(rect)
        p.setPen(_round_pen(color, 1.8))
        p.drawLine(QPointF(6.7, 5.8), QPointF(6.7, 10.2))
        p.drawLine(QPointF(9.3, 5.8), QPointF(9.3, 10.2))
    else:  # done
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(rect)
        p.setPen(_round_pen(QColor("white"), 1.8))
        p.drawPolyline([QPointF(5.3, 8.2), QPointF(7.2, 10.1), QPointF(10.8, 6.2)])
    p.end()
    return QIcon(pm)
