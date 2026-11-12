"""Dark / light colour palettes and the application-wide Qt style sheet."""
from __future__ import annotations

from string import Template

from PySide6.QtGui import QFontDatabase

from core.utils import resource_path

ACCENT = "#5B9DFF"
ICON_GRAY = "#8E8E93"   # icon colour that reads well on both themes

PALETTES = {
    "dark": {
        "bg": "#1F1F1F", "sidebar": "#191919", "card": "#2A2A2A", "input": "#232323",
        "button": "#2F2F2F", "hover": "#383838", "pressed": "#262626", "selected": "#2D2D2D",
        "border": "#353535", "border_strong": "#5A5A5A", "text": "#F3F3F3", "muted": "#9A9A9A",
        "track": "#3A3A3A", "thumb": "#333333", "scroll": "#4A4A4A",
        "accent_hover": "#76AEFF", "accent_soft": "rgba(91,157,255,0.16)", "accent_text": "#8CBBFF",
        "success": "#3FB950", "success_bg": "rgba(63,185,80,0.08)", "success_border": "rgba(63,185,80,0.45)",
        "danger": "#F85149", "danger_border": "rgba(248,81,73,0.45)", "danger_soft_bg": "rgba(248,81,73,0.14)", "warn": "#E3A008",
        "warn_soft": "rgba(227,160,8,0.14)", "warn_text": "#F2B84B", "warn_border": "rgba(227,160,8,0.45)",
        "overlay": "rgba(20,20,20,0.82)", "shadow": "rgba(0,0,0,0.55)",
    },
    "light": {
        "bg": "#F3F3F3", "sidebar": "#EBEBEB", "card": "#FFFFFF", "input": "#FFFFFF",
        "button": "#FBFBFB", "hover": "#EDEDED", "pressed": "#E2E2E2", "selected": "#FFFFFF",
        "border": "#DEDEDE", "border_strong": "#9A9A9A", "text": "#1B1B1B", "muted": "#606060",
        "track": "#E3E3E3", "thumb": "#E6E6E6", "scroll": "#C4C4C4",
        "accent_hover": "#4A8BEF", "accent_soft": "rgba(91,157,255,0.14)", "accent_text": "#2F6FD6",
        "success": "#1A8F3A", "success_bg": "rgba(26,143,58,0.06)", "success_border": "rgba(26,143,58,0.40)",
        "danger": "#CF2E2E", "danger_border": "rgba(207,46,46,0.40)", "danger_soft_bg": "rgba(207,46,46,0.10)", "warn": "#B7791F",
        "warn_soft": "rgba(183,121,31,0.12)", "warn_text": "#9A6212", "warn_border": "rgba(183,121,31,0.45)",
        "overlay": "rgba(243,243,243,0.86)", "shadow": "rgba(0,0,0,0.25)",
    },
}


def pick_font() -> str:
    """Inter if installed, otherwise the Windows 11 / Windows 10 system font."""
    families = set(QFontDatabase.families())
    for name in ("Inter", "Segoe UI Variable Text", "Segoe UI"):
        if name in families:
            return name
    return "Sans Serif"


_QSS = Template(r"""
* { font-family: "$font"; font-size: 13px; color: $text; }
QWidget#Root { background: $bg; border: 1px solid $border; }
QWidget#Page, QWidget#PageContent { background: $bg; }
QToolTip { background: $card; color: $text; border: 1px solid $border; padding: 4px 8px; }

/* ---- title bar & sidebar ---- */
QFrame#TitleBar { background: $sidebar; }
QLabel#TitleText { color: $muted; font-size: 12px; }
QPushButton#TitleBtn, QPushButton#CloseBtn { background: transparent; border: none; border-radius: 0; padding: 0; }
QPushButton#TitleBtn:hover { background: $hover; }
QPushButton#CloseBtn:hover { background: #C42B1C; }
QFrame#Sidebar { background: $sidebar; }
QPushButton#NavButton { text-align: left; padding: 0 12px; border: none; border-radius: 6px;
    background: transparent; font-size: 13px; }
QPushButton#NavButton:hover { background: $hover; }
QPushButton#NavButton:checked { background: $selected; font-weight: 600; }
QLabel#NavBadge { background: $accent; color: #FFFFFF; border-radius: 9px; font-size: 11px;
    font-weight: 600; padding: 0 6px; }
QLabel#NavAccent { background: $accent; border-radius: 2px; }
QLabel#StatusText { color: $muted; font-size: 11px; }
QLabel#Dot { border-radius: 4px; background: $muted; }
QLabel#Dot[state="ok"] { background: $success; }
QLabel#Dot[state="bad"] { background: $danger; }
QLabel#Dot[state="warn"] { background: $warn; }

/* ---- text ---- */
QLabel#H1 { font-size: 26px; font-weight: 600; }
QLabel#Sub, QLabel#Muted { color: $muted; }
QLabel#Section { font-size: 15px; font-weight: 600; }
QLabel#Caption { color: $muted; font-size: 11px; font-weight: 600; letter-spacing: 1px; }
QLabel#CardTitle { font-size: 16px; font-weight: 600; }
QLabel#RowTitle { font-weight: 600; }
QLabel#Message[kind="error"] { color: $danger; }
QLabel#Message[kind="info"] { color: $muted; }
QLabel#Message[kind="ok"] { color: $success; }
QLabel#RowStatus { color: $muted; font-size: 12px; }
QLabel#RowStatus[kind="done"] { color: $success; font-weight: 600; }
QLabel#RowStatus[kind="error"] { color: $danger; }
QLabel#Empty { color: $muted; padding: 18px; }

/* ---- containers ---- */
QFrame#Card { background: $card; border: 1px solid $border; border-radius: 10px; }
QFrame#Row { background: $card; border: 1px solid $border; border-radius: 8px; }
QFrame#Row[state="done"] { background: $success_bg; border: 1px solid $success_border; }
QFrame#Row[state="failed"] { border: 1px solid $danger_border; }
QFrame#UrlBox { background: $input; border: 1px solid $border; border-radius: 8px; }
QFrame#UrlBox[focused="true"] { border: 1px solid $accent; }
QFrame#Divider { background: $border; max-height: 1px; min-height: 1px; border: none; }
QLabel#Thumb { background: $thumb; border-radius: 6px; }
QLabel#DurationTag { background: rgba(0,0,0,0.78); color: #FFFFFF; border-radius: 4px;
    padding: 1px 5px; font-size: 11px; font-weight: 600; }
QLabel#Badge { border-radius: 10px; padding: 3px 9px; font-size: 11px; font-weight: 600;
    background: $accent_soft; color: $accent_text; }
QLabel#Badge[site="youtube"] { background: rgba(255,60,60,0.16); color: #FF6B6B; }
QLabel#Badge[site="ph"] { background: rgba(255,153,0,0.18); color: #FFA31A; }

/* ---- inputs ---- */
QLineEdit { background: $input; border: 1px solid $border; border-radius: 6px; padding: 6px 10px;
    selection-background-color: $accent; selection-color: #FFFFFF; }
QLineEdit:focus { border: 1px solid $accent; }
QLineEdit#UrlInput { background: transparent; border: none; padding: 0; font-size: 14px; }
QComboBox { background: $input; border: 1px solid $border; border-radius: 6px; padding: 5px 10px;
    min-width: 150px; }
QComboBox:hover { border: 1px solid $border_strong; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$chevron"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: $card; border: 1px solid $border; outline: 0;
    selection-background-color: $accent_soft; selection-color: $text; padding: 4px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator, QListWidget::indicator { width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid $border_strong; background: $input; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: $accent;
    border: 1px solid $accent; image: url("$check"); }

/* ---- buttons ---- */
QPushButton { background: $button; border: 1px solid $border; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $pressed; }
QPushButton:disabled { color: $muted; }
QPushButton#Primary, QPushButton#BigPrimary { background: $accent; border: 1px solid $accent;
    color: #FFFFFF; font-weight: 600; }
QPushButton#Primary:hover, QPushButton#BigPrimary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#Primary:disabled, QPushButton#BigPrimary:disabled { background: $button; border-color: $border; color: $muted; }
QPushButton#BigPrimary { font-size: 15px; border-radius: 8px; }
QPushButton#Segment, QPushButton#Quality { background: $button; border: 1px solid $border;
    padding: 7px 12px; border-radius: 6px; }
QPushButton#Segment:hover, QPushButton#Quality:hover { background: $hover; }
QPushButton#Segment:checked, QPushButton#Quality:checked { background: $accent_soft;
    border: 1px solid $accent; color: $accent_text; font-weight: 600; }
QPushButton#Quality:disabled { color: $muted; background: $button; border: 1px solid $border; }
QPushButton#IconBtn { background: transparent; border: none; border-radius: 6px; padding: 6px; }
QPushButton#IconBtn:hover { background: $hover; }
QPushButton#Link { background: transparent; border: none; color: $accent_text; padding: 2px 4px; }
QPushButton#Link:hover { text-decoration: underline; }
QPushButton#Danger { background: $danger; border: 1px solid $danger; color: #FFFFFF; font-weight: 600; }
QPushButton#Danger:hover { background: $danger; border-color: $danger_border; }
/* small icon-only buttons in History rows and the Download page header */
QPushButton#RowIcon { background: $button; border: 1px solid $border; border-radius: 6px;
    padding: 0; min-width: 34px; max-width: 34px; min-height: 30px; max-height: 30px; }
QPushButton#RowIcon:hover { background: $hover; }
QPushButton#RowIcon[danger="true"]:hover { background: $danger_soft_bg; border-color: $danger_border; }
QLabel#Thumb[clickable="true"]:hover { border: 2px solid $accent; border-radius: 8px; }

/* ---- progress ---- */
QProgressBar { background: $track; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }
QProgressBar[state="done"]::chunk { background: $success; }
QProgressBar[state="failed"]::chunk { background: $danger; }
QProgressBar[state="paused"]::chunk, QProgressBar[state="queued"]::chunk { background: $muted; }

/* ---- lists & tables ---- */
QListWidget { background: $input; border: 1px solid $border; border-radius: 8px; padding: 4px; outline: 0; }
QListWidget::item { padding: 6px; border-radius: 4px; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $accent_soft; color: $text; }
QTableWidget { background: $card; border: 1px solid $border; border-radius: 10px;
    gridline-color: transparent; outline: 0; }
QTableWidget::item { padding: 6px 8px; border-bottom: 1px solid $border; }
QTableWidget::item:selected { background: $accent_soft; color: $text; }
QHeaderView { background: transparent; }
QHeaderView::section { background: $card; border: none; border-bottom: 1px solid $border;
    padding: 8px; color: $muted; font-weight: 600; font-size: 12px; }
QTableCornerButton::section { background: $card; border: none; }

/* ---- scrolling ---- */
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 3px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 3px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QMenu { background: $card; border: 1px solid $border; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: $hover; }
QMenu::separator { height: 1px; background: $border; margin: 4px 6px; }

/* ---- spin boxes, date/time ---- */
QSpinBox, QDateTimeEdit { background: $input; border: 1px solid $border; border-radius: 6px;
    padding: 5px 8px; min-height: 22px; }
QSpinBox:focus, QDateTimeEdit:focus { border: 1px solid $accent; }
QSpinBox:disabled, QDateTimeEdit:disabled, QLineEdit:disabled, QComboBox:disabled { color: $muted; }
QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }
QDateTimeEdit::drop-down { border: none; width: 24px; }
QDateTimeEdit::down-arrow { image: url("$chevron"); width: 12px; height: 12px; }
QCalendarWidget QWidget { alternate-background-color: $card; }
QCalendarWidget QToolButton { background: transparent; border: none; padding: 4px 8px; }
QCalendarWidget QToolButton:hover { background: $hover; border-radius: 4px; }
QCalendarWidget QAbstractItemView { background: $card; selection-background-color: $accent;
    selection-color: #FFFFFF; outline: 0; }
QRadioButton { spacing: 8px; }
QRadioButton::indicator { width: 16px; height: 16px; border-radius: 8px;
    border: 1px solid $border_strong; background: $input; }
QRadioButton::indicator:checked { border: 5px solid $accent; background: #FFFFFF; }

/* ---- batch mode ---- */
QPlainTextEdit#LinksEdit { background: $input; border: 1px solid $border; border-radius: 8px;
    font-family: "$mono"; font-size: 12px; padding: 4px 4px 4px 0;
    selection-background-color: $accent; selection-color: #FFFFFF; }
QPlainTextEdit#LinksEdit:focus { border: 1px solid $accent; }
QLabel#Counter { color: $muted; font-size: 12px; }
QLabel#Counter[warn="true"] { color: $warn_text; }
QFrame#BatchRow { background: transparent; border: none; border-bottom: 1px solid $border; border-radius: 0; }
QFrame#BatchRow[state="failed"] { background: rgba(248,81,73,0.05); }
QFrame#BatchRow[state="dup"] { background: $warn_soft; }
QLabel#RowNumber { color: $muted; font-size: 11px; }
QLabel#State { font-size: 12px; color: $muted; }
QLabel#State[kind="ready"] { color: $success; }
QLabel#State[kind="failed"] { color: $danger; }
QLabel#State[kind="dup"] { color: $warn_text; font-weight: 600; }
QLabel#State[kind="busy"] { color: $accent_text; }
QFrame#BottomBar { background: $card; border: 1px solid $border; border-radius: 10px; }
QPushButton#Small { padding: 2px 8px; font-size: 12px; border-radius: 5px; }
QPushButton#SmallLink { background: transparent; border: none; color: $accent_text; padding: 0 4px; font-size: 12px; }
QPushButton#SmallLink:hover { text-decoration: underline; }
QComboBox#Mini { min-width: 76px; padding: 3px 8px; }

/* ---- badges / chips ---- */
QLabel#Pill { border-radius: 9px; padding: 2px 8px; font-size: 11px; font-weight: 600;
    background: $accent_soft; color: $accent_text; }
QLabel#Pill[kind="amber"] { background: $warn_soft; color: $warn_text; }
QLabel#Pill[kind="green"] { background: $success_bg; color: $success; }
QPushButton#Chip { background: $accent_soft; color: $accent_text; border: 1px solid transparent;
    border-radius: 11px; padding: 3px 10px; font-size: 12px; font-family: "$mono"; }
QPushButton#Chip:hover { border: 1px solid $accent; }
QLabel#Preview { font-family: "$mono"; font-size: 12px; background: $input; border: 1px solid $border;
    border-radius: 6px; padding: 6px 10px; }
QLabel#NameHint { color: $muted; font-size: 11px; }
QLabel#Note { color: $muted; font-size: 11px; }
QLabel#Note[kind="error"] { color: $danger; }
QLabel#Note[kind="warn"] { color: $warn_text; }
QFrame#Row[state="scheduled"] { border: 1px solid $warn_border; }
QProgressBar[state="scheduled"]::chunk { background: $warn; }
QLabel#RowStatus[kind="scheduled"] { color: $warn_text; font-weight: 600; }
QLabel#RowStatus[kind="waiting"] { color: $warn_text; }
QPushButton#ClockBtn { padding: 0 12px; border-radius: 8px; }
QPushButton#ClockBtn[active="true"] { background: $warn_soft; border: 1px solid $warn_border; }

/* ---- popups / dialogs / overlay ---- */
QFrame#PopupCard, QFrame#DialogCard { background: $card; border: 1px solid $border_strong; border-radius: 12px; }
QLabel#PopupTitle { font-size: 13px; font-weight: 600; }
QLabel#DialogTitle { font-size: 16px; font-weight: 600; }
QLabel#Countdown { color: $muted; font-size: 11px; }
QLabel#ErrorText { color: $danger; font-size: 12px; }
QFrame#ScheduleRow { background: $input; border: 1px solid $border; border-radius: 8px; }
QFrame#ScheduleRow[on="true"] { border: 1px solid $accent; }
QFrame#SettingsCard { background: $card; border: 1px solid $border; border-radius: 10px; }
""")

_current = {"theme": "dark"}
MONO_FONTS = ("Cascadia Mono", "Cascadia Code", "Consolas", "Courier New")


def pick_mono_font() -> str:
    families = set(QFontDatabase.families())
    return next((name for name in MONO_FONTS if name in families), "Courier New")


def colors() -> dict:
    """The active palette (plus 'accent'), for widgets that paint themselves."""
    palette = dict(PALETTES.get(_current["theme"], PALETTES["dark"]))
    palette["accent"] = ACCENT
    return palette


def build_qss(theme: str, font: str) -> str:
    _current["theme"] = theme if theme in PALETTES else "dark"
    values = colors()
    values.update(
        font=font,
        mono=pick_mono_font(),
        chevron=resource_path("assets", "chevron-down.svg").replace("\\", "/"),
        check=resource_path("assets", "check.svg").replace("\\", "/"),
    )
    return _QSS.substitute(values)
