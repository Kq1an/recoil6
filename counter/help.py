"""HOW TO TUNE - one screen that shows what to press for each thing you can see while spraying at a wall."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from . import theme as T
from .widgets import FlatButton, _text, keycap

# (title, keys, what it does, crosshair path in a 0..1 box, y up; the mark is at (0.5, 0.25))
CASES = (
    ("ENDS ABOVE THE MARK", ("F7",), "more pull down",
     [(0.5, 0.25), (0.5, 0.36), (0.51, 0.47), (0.5, 0.58), (0.51, 0.68), (0.5, 0.78)]),
    ("ENDS BELOW THE MARK", ("F6",), "less pull down",
     [(0.5, 0.25), (0.5, 0.2), (0.51, 0.14), (0.5, 0.09), (0.51, 0.05)]),
    ("GOOD START, CLIMBS AT THE END", ("SHIFT", "F7"), "more pull down from shot ~10",
     [(0.5, 0.25), (0.51, 0.26), (0.5, 0.25), (0.51, 0.27), (0.5, 0.36), (0.51, 0.5), (0.5, 0.66)]),
    ("GOOD START, SINKS AT THE END", ("SHIFT", "F6"), "less pull down from shot ~10",
     [(0.5, 0.55), (0.51, 0.56), (0.5, 0.55), (0.51, 0.54), (0.5, 0.42), (0.51, 0.28), (0.5, 0.14)]),
    ("DRIFTS RIGHT", ("F3",), "pull more to the left",
     [(0.3, 0.45), (0.38, 0.46), (0.47, 0.45), (0.56, 0.46), (0.65, 0.45), (0.74, 0.46)]),
    ("DRIFTS LEFT", ("F4",), "pull more to the right",
     [(0.7, 0.45), (0.62, 0.46), (0.53, 0.45), (0.44, 0.46), (0.35, 0.45), (0.26, 0.46)]),
)


class CaseCard(QWidget):
    def __init__(self, title, keys, what, path):
        super().__init__()
        self.title, self.keys, self.what, self.path = title, keys, what, path
        self.setMinimumSize(440, 140)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(20, 25, 34, 200))
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawRect(r)
        # the wall with the mark and where the crosshair went
        side = min(r.height() - 24, 150)
        box = QRectF(r.left() + 12, r.top() + (r.height() - side) / 2, side, side)
        p.fillRect(box, QColor(58, 66, 82))

        def P(x, y):
            return QPointF(box.left() + x * box.width(), box.bottom() - y * box.height())
        mark = self.path[0] if self.title.startswith(("DRIFTS",)) else (0.5, 0.25)
        if "SINKS" in self.title:
            mark = (0.5, 0.55)
        p.setPen(QPen(QColor(255, 255, 255, 170), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(P(*mark), 7, 7)
        p.drawLine(P(*mark) + QPointF(-11, 0), P(*mark) + QPointF(11, 0))
        p.drawLine(P(*mark) + QPointF(0, -11), P(*mark) + QPointF(0, 11))
        good = 4 if "AT THE END" in self.title else 1          # 'good start' cases: the first shots are fine (green)
        pts = [P(x, y) for x, y in self.path]
        p.setPen(QPen(T.GOOD, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF(pts[:good]))
        p.setPen(QPen(T.RED, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF(pts[good - 1:]))
        p.setBrush(T.WHITE)
        p.setPen(Qt.PenStyle.NoPen)
        for i, pt in enumerate(pts):
            p.drawEllipse(pt, 2.4 if i < len(pts) - 1 else 4.2, 2.4 if i < len(pts) - 1 else 4.2)
        # text and keys
        x0 = box.right() + 16
        tw = r.right() - x0 - 10
        _text(p, QRectF(x0, r.top() + 16, tw, 56), self.title, T.head(22), T.WHITE,
              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap)
        x = x0
        cy = r.bottom() - 52
        for k in self.keys:
            x += keycap(p, x, cy, k, 28) + 6
        _text(p, QRectF(x0, r.bottom() - 32, tw, 22), self.what, T.body(16), T.MUTED,
              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


class HowToTune(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("How to tune")
        self.setModal(True)
        self.setFixedSize(1040, 760)
        self.setStyleSheet("QDialog { background: #2a3242; }")
        from .pages import lab
        v = QVBoxLayout(self)
        v.setContentsMargins(34, 26, 34, 24)
        v.setSpacing(10)
        v.addWidget(lab("HOW TO TUNE A GUN", T.head(40)))
        steps = QHBoxLayout()
        steps.setSpacing(18)
        for n, text in (("1", "Shooting Range: aim at a mark on a wall about 10 m away."),
                        ("2", "Counter on (F8). Aim and hold fire for the whole magazine."),
                        ("3", "See where the crosshair went, press the key below, spray again.")):
            h = QHBoxLayout()
            h.setSpacing(10)
            num = lab(n, T.head(34), T.RED)
            num.setFixedWidth(22)
            h.addWidget(num, 0, Qt.AlignmentFlag.AlignTop)
            h.addWidget(lab(text, T.body(16), T.WHITE, wrap=True), 1)
            steps.addLayout(h, 1)
        v.addLayout(steps)
        v.addSpacing(6)
        grid = QGridLayout()
        grid.setSpacing(12)
        for i, c in enumerate(CASES):
            grid.addWidget(CaseCard(*c), i // 2, i % 2)
        v.addLayout(grid, 1)
        v.addWidget(lab("Each press is a small step (3 % up/down, 0.02° a shot sideways) and is saved for that gun only.  "
                        "The keys only work while Siege is in front; the READY screen has the same as sliders.",
                        T.body(14), T.MUTED, wrap=True))
        bot = QHBoxLayout()
        bot.addStretch(1)
        ok = FlatButton("GOT IT", 22, 44)
        ok.setFixedWidth(160)
        ok.clicked.connect(self.accept)
        bot.addWidget(ok)
        v.addLayout(bot)
