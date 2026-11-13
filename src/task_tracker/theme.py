"""Design tokens, Qt stylesheet and light/dark switching.

All colours live here; the editor (CodeMirror) receives the same tokens as CSS
variables so the whole window is one consistent theme.
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

MODES = ("system", "light", "dark")
FONT_DIR = Path(__file__).parent / "resources" / "fonts"
UI_FAMILY = "Inter Variable"
FALLBACK_FAMILIES = ["Inter", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans"]


@dataclass(frozen=True)
class Tokens:
    dark: bool
    window: str  # sidebar / app chrome
    panel: str  # middle list pane
    base: str  # detail pane / editor
    elevated: str  # inputs, popups, cards
    border: str
    border_strong: str
    hover: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_hover: str
    accent_soft: str
    accent_text: str
    danger: str
    danger_soft: str
    warning: str
    warning_soft: str
    success: str
    success_soft: str
    selection: str
    code: str
    search_hl: str
    scrollbar: str


LIGHT = Tokens(
    dark=False,
    window="#f3f3f6",
    panel="#fafafc",
    base="#ffffff",
    elevated="#ffffff",
    border="#e4e4ea",
    border_strong="#d2d2da",
    hover="#ebebf0",
    text="#1c1c21",
    muted="#6b6b76",
    faint="#a3a3ad",
    accent="#5b5bd6",
    accent_hover="#4c4cc4",
    accent_soft="#ececfd",
    accent_text="#4040b0",
    danger="#e5484d",
    danger_soft="#fdeced",
    warning="#d9822b",
    warning_soft="#fdf1e3",
    success="#2f9e67",
    success_soft="#e6f6ee",
    selection="#d9d9fb",
    code="#b4416a",
    search_hl="#fff1a8",
    scrollbar="#cfcfd8",
)

DARK = Tokens(
    dark=True,
    window="#141518",
    panel="#191a1e",
    base="#1e1f24",
    elevated="#26272d",
    border="#2c2d33",
    border_strong="#3a3b42",
    hover="#2a2b31",
    text="#e7e7ea",
    muted="#9a9ba3",
    faint="#62636b",
    accent="#7b7bf0",
    accent_hover="#8c8cf5",
    accent_soft="#2b2b4d",
    accent_text="#b4b4ff",
    danger="#f2555a",
    danger_soft="#3a1f23",
    warning="#f0a047",
    warning_soft="#3a2a17",
    success="#3fb87c",
    success_soft="#1b3328",
    selection="#363670",
    code="#f08cb0",
    search_hl="#5c4d00",
    scrollbar="#3b3c43",
)

_current: Tokens = LIGHT


def current() -> Tokens:
    return _current


def color(name: str) -> QColor:
    return QColor(getattr(_current, name))


def css_vars(t: Tokens | None = None) -> dict[str, str]:
    """Tokens as CSS custom properties for the editor page."""
    t = t or _current
    return {f"--{k.replace('_', '-')}": v for k, v in asdict(t).items() if isinstance(v, str)}


# ---------------------------------------------------------------------------- fonts

_fonts_loaded = False


def load_fonts() -> None:
    global _fonts_loaded
    if _fonts_loaded:
        return
    for f in FONT_DIR.glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))
    _fonts_loaded = True


def ui_font(point_size: float = 10.0) -> QFont:
    font = QFont(UI_FAMILY)
    font.setFamilies([UI_FAMILY, *FALLBACK_FAMILIES])
    font.setPointSizeF(point_size)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


# ---------------------------------------------------------------------------- system mode


def system_is_dark() -> bool:
    scheme = QGuiApplication.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Light:
        return False
    return False


def is_dark(mode: str) -> bool:
    if mode == "dark":
        return True
    if mode == "light":
        return False
    return system_is_dark()


# ---------------------------------------------------------------------------- palette


def palette(t: Tokens) -> QPalette:
    p = QPalette()
    R = QPalette.ColorRole
    roles = {
        R.Window: t.window,
        R.WindowText: t.text,
        R.Base: t.elevated,
        R.AlternateBase: t.panel,
        R.ToolTipBase: t.elevated,
        R.ToolTipText: t.text,
        R.PlaceholderText: t.faint,
        R.Text: t.text,
        R.Button: t.elevated,
        R.ButtonText: t.text,
        R.BrightText: t.danger,
        R.Highlight: t.accent,
        R.HighlightedText: "#ffffff",
        R.Link: t.accent,
        R.Light: t.border,
        R.Midlight: t.border,
        R.Mid: t.border_strong,
        R.Dark: t.border_strong,
        R.Shadow: "#000000",
    }
    for role, value in roles.items():
        p.setColor(role, QColor(value))
    for role in (R.Text, R.WindowText, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.faint))
    return p


# ---------------------------------------------------------------------------- stylesheet

_icon_dir = Path(tempfile.mkdtemp(prefix="task-tracker-icons-"))


def _icon_file(name: str, stroke: str) -> str:
    from .icons import svg

    path = _icon_dir / f"{name}-{stroke.lstrip('#')}.svg"
    if not path.exists():
        path.write_text(svg(name, stroke))
    return path.as_posix()


def stylesheet(t: Tokens) -> str:
    chevron = _icon_file("chevron-down", t.muted)
    check = _icon_file("check", "#ffffff")
    left = _icon_file("chevron-left", t.text)
    right = _icon_file("chevron-right", t.text)
    return f"""
* {{ outline: 0; }}
QMainWindow, QDialog {{ background: {t.window}; }}
QWidget {{ color: {t.text}; }}
QToolTip {{
    background: {t.elevated}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 6px; padding: 4px 8px;
}}

/* ---------- chrome ---------- */
QMenuBar {{ background: {t.window}; border: none; padding: 3px 6px; }}
QMenuBar::item {{
    padding: 4px 10px; border-radius: 6px; background: transparent; color: {t.muted};
}}
QMenuBar::item:selected {{ background: {t.hover}; color: {t.text}; }}
QMenu {{
    background: {t.elevated}; border: 1px solid {t.border}; border-radius: 10px; padding: 6px;
}}
QMenu::item {{ padding: 6px 28px 6px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.accent}; color: #ffffff; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 6px; }}
QStatusBar {{ background: {t.window}; color: {t.muted}; }}
QSplitter::handle {{ background: {t.border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}

#Rail {{ background: {t.window}; }}
#ListPane {{ background: {t.panel}; }}
#DetailPage, #EmptyState {{ background: {t.base}; }}
#RailTitle {{ font-weight: 700; font-size: 11pt; }}
#RailFooter {{ color: {t.faint}; font-size: 8.5pt; }}
#RailSection {{ color: {t.faint}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
#RailScroll, #RailProjects {{ background: transparent; }}
#SectionSubtitle {{ color: {t.faint}; font-size: 9pt; }}
#SectionTitle {{ font-size: 15pt; font-weight: 700; }}
#Muted, #Hint {{ color: {t.muted}; }}
#EmptyTitle {{ font-size: 14pt; font-weight: 600; color: {t.muted}; }}
#EmptyText {{ color: {t.faint}; }}
#KindLabel {{
    color: {t.muted}; font-size: 8.5pt; font-weight: 600;
    background: {t.hover}; border-radius: 9px; padding: 2px 9px;
}}

/* ---------- quick add ---------- */
#QuickAdd {{ background: {t.base}; }}
#QuickAddInput {{ font-size: 13pt; padding: 9px 12px; border-radius: 10px; }}
#QuickAddPreview {{ padding: 2px 2px; }}

/* ---------- toast ---------- */
#Toast {{
    background: {t.text}; border-radius: 10px;
}}
#ToastText {{ color: {t.base}; font-weight: 500; }}
#ToastAction {{
    background: transparent; border: none; color: {t.accent_soft}; font-weight: 700;
    padding: 4px 10px;
}}
#ToastAction:hover {{ background: rgba(127,127,127,0.25); border-radius: 6px; }}

/* ---------- rail buttons ---------- */
#RailButton {{
    text-align: left; border: none; border-radius: 8px; padding: 7px 10px;
    color: {t.muted}; background: transparent; font-weight: 500;
}}
#RailButton:hover {{ background: {t.hover}; color: {t.text}; }}
#RailButton[archived="true"] {{ color: {t.faint}; }}
#RailButton:checked {{ background: {t.accent_soft}; color: {t.accent_text}; font-weight: 600; }}

/* ---------- inputs ---------- */
QLineEdit, QComboBox, QDateEdit, QDateTimeEdit, QSpinBox {{
    background: {t.elevated}; border: 1px solid {t.border}; border-radius: 8px;
    padding: 5px 9px; selection-background-color: {t.accent}; selection-color: #ffffff;
    min-height: 18px;
}}
QLineEdit:hover, QComboBox:hover, QDateEdit:hover, QDateTimeEdit:hover {{
    border-color: {t.border_strong};
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDateTimeEdit:focus,
QComboBox:on {{ border-color: {t.accent}; }}
QLineEdit:disabled, QDateEdit:disabled {{ color: {t.faint}; background: {t.panel}; }}
QComboBox::drop-down, QDateEdit::drop-down, QDateTimeEdit::drop-down {{
    border: none; width: 22px; subcontrol-origin: padding; subcontrol-position: center right;
}}
QComboBox::down-arrow, QDateEdit::down-arrow, QDateTimeEdit::down-arrow {{
    image: url({chevron}); width: 12px; height: 12px;
}}
QComboBox QAbstractItemView {{
    background: {t.elevated}; border: 1px solid {t.border}; border-radius: 8px;
    padding: 4px; selection-background-color: {t.accent_soft}; selection-color: {t.text};
}}
#TitleEdit {{
    background: transparent; border: none; padding: 0; font-size: 20pt; font-weight: 700;
}}
#SearchField {{ border-radius: 9px; padding: 6px 10px; background: {t.elevated}; }}
#Chip, #ChipButton {{
    border-radius: 14px; padding: 4px 12px; background: {t.elevated};
    border: 1px solid {t.border}; min-height: 18px;
}}
#ChipButton:hover {{ background: {t.hover}; }}
#ChipButton[active="true"] {{
    background: {t.accent_soft}; color: {t.accent_text}; border-color: {t.accent_soft};
}}
#ChipButton[danger="true"] {{
    background: {t.danger_soft}; color: {t.danger}; border-color: {t.danger_soft};
}}

/* ---------- buttons ---------- */
QPushButton {{
    background: {t.elevated}; border: 1px solid {t.border}; border-radius: 8px;
    padding: 6px 14px; font-weight: 500;
}}
QPushButton:hover {{ background: {t.hover}; }}
QPushButton:pressed {{ background: {t.border}; }}
QPushButton#Primary {{
    background: {t.accent}; color: #ffffff; border: 1px solid {t.accent}; font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QToolButton {{ border: none; border-radius: 7px; padding: 5px; background: transparent; }}
QToolButton:hover {{ background: {t.hover}; }}
QToolButton:checked {{ background: {t.accent_soft}; color: {t.accent_text}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
#SplitButton {{ padding-right: 18px; }}
#SplitButton::menu-button {{ border: none; width: 16px; border-radius: 6px; }}
#SplitButton::menu-button:hover {{ background: {t.border}; }}
#SplitButton::menu-arrow {{ image: url({chevron}); width: 10px; height: 10px; }}
#IconButton {{ padding: 6px; }}
#DangerButton:hover {{ background: {t.danger_soft}; }}
#Disclosure {{ color: {t.muted}; font-weight: 600; font-size: 8.5pt; padding: 4px 6px; }}
#Disclosure:checked {{ background: transparent; color: {t.muted}; }}
#Disclosure:hover {{ background: {t.hover}; color: {t.text}; }}

QCheckBox {{ spacing: 8px; color: {t.muted}; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 4px; border: 1px solid {t.border_strong};
    background: {t.elevated};
}}
QCheckBox::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked {{
    background: {t.accent}; border-color: {t.accent}; image: url({check});
}}

/* ---------- lists ---------- */
QTreeView, QListView {{ background: transparent; border: none; }}
QTreeView::item, QListView::item {{ border: none; }}
QTreeView::branch {{ background: transparent; image: none; border: none; }}
#Backlinks {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 10px; }}
#SearchResults::item {{ border-radius: 8px; margin: 1px 2px; }}
#SearchResults::item:hover {{ background: {t.hover}; }}
#SearchResults::item:selected {{ background: {t.accent_soft}; }}

/* ---------- scrollbars ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 2px 2px 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0 2px 2px 2px; }}
QScrollBar::handle {{ background: {t.scrollbar}; border-radius: 4px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: {t.faint}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------- calendar ---------- */
QCalendarWidget {{ background: {t.panel}; }}
QMenu QCalendarWidget, QMenu QCalendarWidget QAbstractItemView {{ background-color: {t.elevated}; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background: transparent; padding: 2px; min-height: 30px;
}}
QCalendarWidget QToolButton {{
    color: {t.text}; font-weight: 600; padding: 4px 8px; border-radius: 6px;
    background: transparent;
}}
QCalendarWidget QToolButton:hover {{ background: {t.hover}; }}
QCalendarWidget QToolButton#qt_calendar_prevmonth {{ qproperty-icon: url({left}); }}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{ qproperty-icon: url({right}); }}
QCalendarWidget QSpinBox {{ padding: 2px 4px; }}
QCalendarWidget QAbstractItemView {{
    background-color: {t.panel}; alternate-background-color: {t.panel};
    selection-background-color: {t.accent};
    selection-color: #ffffff; outline: 0; border: none;
}}
QCalendarWidget QAbstractItemView:enabled {{ color: {t.text}; }}
QCalendarWidget QAbstractItemView:disabled {{ color: {t.faint}; }}
"""


# ---------------------------------------------------------------------------- apply


def apply(dark: bool) -> Tokens:
    global _current
    _current = DARK if dark else LIGHT
    app = QApplication.instance()
    if app is not None:
        load_fonts()
        app.setFont(ui_font())
        app.setPalette(palette(_current))
        app.setStyleSheet(stylesheet(_current))
    return _current
