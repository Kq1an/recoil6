"""Look of the app: colours and fonts taken from Siege's own menus (slate blue background, dark tiles, red accent)."""
from PySide6.QtGui import QColor, QFont, QFontDatabase

BG_TOP = QColor(50, 60, 75)
BG_BOT = QColor(78, 86, 104)
PANEL = QColor(28, 34, 46, 215)
PANEL_LINE = QColor(255, 255, 255, 26)
FRAME = QColor(31, 38, 49)
FRAME_LINE = QColor(52, 61, 78)
TAB_ON = QColor(103, 112, 127, 215)
TAB_ON_LINE = QColor(160, 170, 186)
TAB_OFF = QColor(30, 36, 50, 240)
TAB_OFF_LINE = QColor(84, 94, 112)
RED = QColor(255, 61, 47)
RED_DARK = QColor(150, 30, 28)
WHITE = QColor(247, 250, 252)
MUTED = QColor(176, 186, 202)
DIM = QColor(120, 130, 148)
AMBER = QColor(255, 190, 70)
GOOD = QColor(120, 220, 150)

HEAD = "Bahnschrift SemiBold Condensed"
BODY = "Bahnschrift SemiCondensed"
_FALLBACKS = ["Bahnschrift", "Arial Narrow", "Segoe UI"]


def _family(name):
    fams = set(QFontDatabase.families())
    for n in [name] + _FALLBACKS:
        if n in fams:
            return n
    return "Segoe UI"


def head(px, spacing=0.4):
    f = QFont(_family(HEAD))
    f.setPixelSize(int(px))
    f.setWeight(QFont.Weight.DemiBold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def body(px, bold=False):
    f = QFont(_family(BODY))
    f.setPixelSize(int(px))
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


QSS = """
QWidget { color: #f7fafc; }
QToolTip { background: #1c222e; color: #f7fafc; border: 1px solid #4a566a; padding: 4px; }
QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,40); border-radius: 2px; }
QSlider::sub-page:horizontal { background: #ff3d2f; border-radius: 2px; }
QSlider::handle:horizontal { background: #f7fafc; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; }
QDoubleSpinBox, QLineEdit { background: rgba(14,18,26,200); border: 1px solid #4a566a; padding: 6px 8px; color: #f7fafc;
    selection-background-color: #ff3d2f; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,60); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""
