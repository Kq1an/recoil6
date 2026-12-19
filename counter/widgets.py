"""Custom-painted widgets in the Siege menu style."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QAbstractButton, QDoubleSpinBox, QSizePolicy, QSlider, QWidget


class NoScrollSlider(QSlider):
    """QSlider that ignores mouse-wheel events so idle scrolling in the Settings dialog can't nudge a tuning
    value without the user realising."""
    def wheelEvent(self, event):
        event.ignore()


class NoScrollSpinBox(QDoubleSpinBox):
    """QDoubleSpinBox that ignores mouse-wheel events (same reason)."""
    def wheelEvent(self, event):
        event.ignore()

from . import theme as T
from .model import ASSETS


def pix(name):
    return QPixmap(str(ASSETS / name))


def _text(p, rect, text, font, color=T.WHITE, align=Qt.AlignmentFlag.AlignCenter):
    p.setFont(font)
    p.setPen(color)
    p.drawText(rect, align, text)


def _fit_font(font, text, width, min_px=9):
    f = QFont(font)
    while f.pixelSize() > min_px and QFontMetricsF(f).horizontalAdvance(text) > width:
        f.setPixelSize(f.pixelSize() - 1)
    return f


# ------------------------------------------------------------------------------------------------ stepper ---
class Stepper(QWidget):
    """OPERATORS --o-- LOADOUT --o-- READY, like the game's top bar."""
    clicked = Signal(int)
    LABELS = ["OPERATORS", "LOADOUT", "READY"]

    def __init__(self):
        super().__init__()
        self.current, self.reach = 0, 0
        self.setFixedSize(540, 84)
        self.setMouseTracking(True)

    def set_state(self, current, reach):
        self.current, self.reach = current, reach
        self.update()

    def _cx(self, i):
        return (110, 290, 455)[i]

    def mousePressEvent(self, e):
        for i in range(3):
            if abs(e.position().x() - self._cx(i)) < 70 and i <= self.reach:
                self.clicked.emit(i)

    def mouseMoveEvent(self, e):
        hit = any(abs(e.position().x() - self._cx(i)) < 70 and i <= self.reach for i in range(3))
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = 64
        c = [self._cx(i) for i in range(3)]
        p.setPen(QPen(QColor(255, 255, 255, 120), 2))
        p.drawLine(QPointF(c[0], y), QPointF(c[self.current], y))
        pen = QPen(QColor(255, 255, 255, 90), 2, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([3, 3])
        p.setPen(pen)
        p.drawLine(QPointF(c[self.current], y), QPointF(c[2], y))
        start = c[self.current - 1] + (c[self.current] - c[self.current - 1]) * 0.45 if self.current else c[0] - 44
        p.setPen(QPen(T.RED, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(start, y), QPointF(c[self.current] + (30 if self.current < 2 else 0), y))
        for i in range(3):
            active = i == self.current
            on = i <= self.reach
            col = T.WHITE if (active or on) else T.DIM
            _text(p, QRectF(c[i] - 130, 8, 260, 44), self.LABELS[i], T.head(34 if active else 26), col)
            p.setBrush(QColor(54, 63, 78))
            p.setPen(QPen(T.RED if active else QColor(255, 255, 255, 200 if on else 110), 2))
            p.drawEllipse(QPointF(c[i], y), 8, 8)
            if active:
                p.setBrush(T.RED)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(c[i], y), 4, 4)
            elif i == 2:
                p.setPen(QPen(QColor(255, 255, 255, 140), 2))
                p.drawLine(QPointF(c[i] - 5, y + 5), QPointF(c[i] + 5, y - 5))


# ---------------------------------------------------------------------------------------------- side tabs ---
class SideTabs(QWidget):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.side = "attack"
        self.setFixedSize(540, 56)
        self._sw, self._rk = pix("swords.png"), pix("rook.png")
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def set_side(self, side):
        if side != self.side:
            self.side = side
            self.update()

    def mousePressEvent(self, e):
        side = "attack" if e.position().x() < self.width() / 2 else "defense"
        if side != self.side:
            self.side = side
            self.update()
            self.changed.emit(side)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        tabs = [("attack", QRectF(1, 1, w / 2 - 5, h - 2), "ATTACKERS"), ("defense", QRectF(w / 2 + 3, 1, w / 2 - 5, h - 2), "DEFENDERS")]
        for side, r, label in tabs:
            on = side == self.side
            p.setBrush(T.TAB_ON if on else T.TAB_OFF)
            p.setPen(QPen(T.TAB_ON_LINE if on else T.TAB_OFF_LINE, 1))
            p.drawRect(r)
            font = T.head(30)
            fm = QFontMetricsF(font)
            tw = fm.horizontalAdvance(label)
            icon = self._sw if side == "attack" else self._rk
            ih = 28
            iw = icon.width() * ih / icon.height()
            total = tw + 12 + iw
            x0 = r.center().x() - total / 2
            if side == "attack":
                _text(p, QRectF(x0, r.top(), tw, r.height()), label, font, T.WHITE, Qt.AlignmentFlag.AlignCenter)
                p.drawPixmap(QRectF(x0 + tw + 12, r.center().y() - ih / 2, iw, ih), icon, QRectF(icon.rect()))
            else:
                p.drawPixmap(QRectF(x0 + 8, r.center().y() - ih / 2, iw, ih), icon, QRectF(icon.rect()))
                _text(p, QRectF(x0 + iw + 22, r.top(), tw, r.height()), label, font, T.WHITE, Qt.AlignmentFlag.AlignCenter)
        cap = QRectF(w / 2 - 15, h / 2 - 15, 30, 30)
        p.setBrush(T.WHITE)
        p.setPen(QPen(QColor(20, 24, 32), 1))
        p.drawRoundedRect(cap, 6, 6)
        _text(p, cap, "F", T.head(24), QColor(15, 18, 24))


# ------------------------------------------------------------------------------------------- operator grid ---
class OperatorGrid(QWidget):
    selected = Signal(int)
    activated = Signal(int)
    COLS, ROWS = 7, 6

    def __init__(self):
        super().__init__()
        self.items = []                 # [(name, QPixmap)]
        self.sel, self.hover = -1, -1
        self.empty = pix("swords.png")
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(560, 470)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_items(self, items, empty_icon, sel=-1):
        self.items, self.empty, self.sel, self.hover = items, empty_icon, sel, -1
        self.update()

    def set_selected(self, i):
        self.sel = i
        self.update()

    def _metrics(self):
        pw = self.width() / self.COLS
        ph = pw * 96 / 106
        # room for 6 rows plus the selected tile's box hanging below the last row
        cap = (self.height() - 8) / 6.4
        if ph > cap:
            ph = cap
            pw = ph * 106 / 96
        return pw, ph, 4

    def _frame(self, i):
        pw, ph, top = self._metrics()
        col, row = i % self.COLS, i // self.COLS
        fs = 72 / 106 * pw
        return QRectF(col * pw + (pw - fs) / 2, top + row * ph + (ph - fs) / 2 + 2, fs, fs)

    def _hit(self, pos):
        for i in range(self.COLS * self.ROWS):
            if self._frame(i).adjusted(-6, -6, 6, 6).contains(pos):
                return i if i < len(self.items) else -1
        return -1

    def mouseMoveEvent(self, e):
        i = self._hit(e.position())
        if i != self.hover:
            self.hover = i
            self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor))
            self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._hit(e.position())
        if i >= 0:
            self.sel = i
            self.update()
            self.selected.emit(i)

    def mouseDoubleClickEvent(self, e):
        i = self._hit(e.position())
        if i >= 0:
            self.activated.emit(i)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pw = self._metrics()[0]
        scale = pw / 106
        for i in range(self.COLS * self.ROWS):
            fr = self._frame(i)
            if i >= len(self.items):
                p.setBrush(QColor(255, 255, 255, 12))
                p.setPen(QPen(QColor(255, 255, 255, 10), 1))
                p.drawRect(fr)
                ic = self.empty
                s = fr.width() * 0.5
                p.setOpacity(0.18)
                p.drawPixmap(QRectF(fr.center().x() - s / 2, fr.center().y() - s * ic.height() / ic.width() / 2,
                                    s, s * ic.height() / ic.width()), ic, QRectF(ic.rect()))
                p.setOpacity(1)
                continue
            p.setBrush(T.FRAME)
            p.setPen(QPen(T.FRAME_LINE, 1))
            p.drawRect(fr)
            if i == self.sel:
                continue
            name, ic = self.items[i]
            sz = 88 * scale
            p.drawPixmap(QRectF(fr.center().x() - sz / 2, fr.center().y() - sz / 2, sz, sz), ic, QRectF(ic.rect()))
            if i == self.hover:
                p.setBrush(QColor(255, 255, 255, 26))
                p.setPen(QPen(QColor(255, 255, 255, 150), 1))
                p.drawRect(fr)
        if 0 <= self.sel < len(self.items):
            self._paint_selected(p, self.sel, scale)
        if 0 <= self.hover < len(self.items) and self.hover != self.sel:      # name under the icon you point at
            name = self.items[self.hover][0].upper()
            fr = self._frame(self.hover)
            f = T.body(14, True)
            tw = QFontMetricsF(f).horizontalAdvance(name) + 16
            r = QRectF(fr.center().x() - tw / 2, fr.bottom() + 2, tw, 22)
            r.moveLeft(max(1.0, min(self.width() - tw - 1, r.left())))
            p.setBrush(QColor(12, 15, 21, 235))
            p.setPen(QPen(QColor(255, 255, 255, 120), 1))
            p.drawRect(r)
            _text(p, r, name, f, T.WHITE)

    def _paint_selected(self, p, i, scale):
        name, ic = self.items[i]
        fr = self._frame(i)
        pw, ph, _ = self._metrics()
        # the box stays inside the tile's own cell, so it never covers the icons around it
        cx, cy = fr.center().x(), fr.center().y()
        bw = min(pw - 4, fr.width() * 1.5)
        bh = ph - 3
        box = QRectF(cx - bw / 2, cy - bh / 2, bw, bh)
        g = QLinearGradient(box.topLeft(), box.bottomLeft())
        g.setColorAt(0.0, QColor(30, 34, 44))
        g.setColorAt(0.6, QColor(36, 30, 36))
        g.setColorAt(0.86, QColor(120, 34, 34))
        g.setColorAt(1.0, QColor(255, 61, 47))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor(255, 80, 66), 1.4))
        p.drawRect(box)
        strip = max(16.0, bh * 0.22)
        sz = min(bh - strip - 6, 88 * scale)
        p.drawPixmap(QRectF(cx - sz / 2, box.top() + 3, sz, sz), ic, QRectF(ic.rect()))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 61, 47))
        p.drawRect(QRectF(box.left() + 1, box.bottom() - 4, box.width() - 2, 3.5))
        lab = QRectF(box.left() + 3, box.bottom() - strip - 3, box.width() - 6, strip)
        f = _fit_font(T.body(max(12, int(strip * 0.78)), True), name.upper(), lab.width() - 4)
        _text(p, lab, name.upper(), f, T.WHITE)


# --------------------------------------------------------------------------------------------- red button ---
class RedButton(QAbstractButton):
    def __init__(self, text, px=34, h=64):
        super().__init__()
        self.setText(text)
        self.px = px
        self.setFixedHeight(h)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._hover = False

    def enterEvent(self, _):
        self._hover = True
        self.update()

    def leaveEvent(self, _):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = QRectF(self.rect())
        if not self.isEnabled():
            p.fillRect(r, QColor(52, 58, 72))
            p.fillRect(QRectF(0, r.bottom() - 5, r.width(), 5), QColor(78, 86, 104))
            _text(p, r.adjusted(0, 0, 0, -5), self.text(), T.head(self.px), T.DIM)
            return
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        k = 1.12 if self._hover else 1.0
        if self.isDown():
            k = 0.88
        def c(a, b, cc):
            return QColor(min(255, int(a * k)), min(255, int(b * k)), min(255, int(cc * k)))
        g.setColorAt(0, c(120, 36, 38))
        g.setColorAt(0.7, c(190, 46, 40))
        g.setColorAt(1, c(236, 56, 44))
        p.fillRect(r, QBrush(g))
        p.fillRect(QRectF(0, r.bottom() - 6, r.width(), 6), QColor(255, 61, 47))
        _text(p, r.adjusted(0, 0, 0, -5), self.text(), T.head(self.px), T.WHITE)


class FlatButton(QAbstractButton):
    """Small outlined button."""

    def __init__(self, text, px=22, h=40):
        super().__init__()
        self.setText(text)
        self.px = px
        self.setFixedHeight(h)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._hover = False
        self.setMinimumWidth(int(QFontMetricsF(T.head(px)).horizontalAdvance(text)) + 36)

    def enterEvent(self, _):
        self._hover = True
        self.update()

    def leaveEvent(self, _):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        checked = self.isCheckable() and self.isChecked()
        if checked:
            p.setBrush(QColor(T.RED.red(), T.RED.green(), T.RED.blue(), 150 if self._hover else 110))
            p.setPen(QPen(T.RED, 1))
        else:
            p.setBrush(QColor(255, 255, 255, 40 if self._hover else 14))
            p.setPen(QPen(QColor(255, 255, 255, 150 if self._hover else 90), 1))
        p.drawRect(r)
        _text(p, r, self.text(), T.head(self.px), T.WHITE if self.isEnabled() else T.DIM)


# ----------------------------------------------------------------------------------------------- toggle ---
class Toggle(QAbstractButton):
    def __init__(self, on=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setFixedSize(50, 26)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on = self.isChecked()
        p.setBrush(T.RED if on else QColor(255, 255, 255, 40))
        p.setPen(QPen(T.RED if on else QColor(255, 255, 255, 90), 1))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.right() - d - 3 if on else r.left() + 3
        p.setBrush(T.WHITE)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))


# ---------------------------------------------------------------------------------------- arrow picker ---
class ArrowPicker(QWidget):
    """‹  NAME  ›  - step through a list.  index() is the current position."""
    changed = Signal(int)

    def __init__(self, big=True):
        super().__init__()
        self.big = big
        self.labels, self.sub, self.idx, self.warn = [], [], 0, []
        self.setFixedHeight(66 if big else 46)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_items(self, labels, idx=0, sub=None):
        self.labels, self.idx = list(labels), idx if labels else 0
        self.sub = list(sub) if sub else [""] * len(self.labels)
        self.update()

    def index(self):
        return self.idx

    def _step(self, d):
        n = len(self.labels)
        if n > 1:
            self.idx = (self.idx + d) % n
            self.update()
            self.changed.emit(self.idx)

    def mousePressEvent(self, e):
        if len(self.labels) > 1:
            self._step(-1 if e.position().x() < self.width() / 2 else 1)

    def wheelEvent(self, e):
        self._step(-1 if e.angleDelta().y() > 0 else 1)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        multi = len(self.labels) > 1
        for left in (True, False):
            b = QRectF(2, r.height() / 2 - 20, 34, 40) if left else QRectF(r.width() - 36, r.height() / 2 - 20, 34, 40)
            if multi:
                p.setBrush(QColor(255, 255, 255, 14))
                p.setPen(QPen(QColor(255, 255, 255, 90), 1))
                p.drawRect(b)
            cx, cy = b.center().x(), b.center().y()
            s = 7 if left else -7
            p.setPen(QPen(QColor(255, 255, 255, 235 if multi else 50), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(cx + s * 0.5, cy - 9), QPointF(cx - s * 0.5, cy), QPointF(cx + s * 0.5, cy + 9)]))
        if not self.labels:
            _text(p, r, "NONE", T.head(28), T.DIM)
            return
        text = self.labels[self.idx].upper()
        sub = self.sub[self.idx] if self.idx < len(self.sub) else ""
        main = QRectF(44, 0, r.width() - 88, r.height() * (0.62 if sub else 1.0))
        _text(p, main, text, _fit_font(T.head(30 if self.big else 25), text, main.width()), T.WHITE)
        if sub:
            _text(p, QRectF(44, r.height() * 0.58, r.width() - 88, r.height() * 0.36), sub.upper(), T.body(13), T.MUTED)


# --------------------------------------------------------------------------------------------- path plot ---
class PathPlot(QWidget):
    """Where the view goes while you hold the trigger (degrees; right = right, up = up)."""

    def __init__(self):
        super().__init__()
        self.base, self.cur = [(0, 0)], [(0, 0)]
        self.setMinimumSize(300, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.empty_text = ""

    def set_paths(self, base, cur, empty_text=""):
        self.base, self.cur, self.empty_text = base, cur, empty_text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(34, 12, -14, -26)
        if self.empty_text:
            _text(p, QRectF(self.rect()), self.empty_text, T.head(26), T.DIM)
            return
        pts = self.base + self.cur
        xs = [a for a, _ in pts] + [0]
        ys = [b for _, b in pts] + [0]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        span = max(x1 - x0, y1 - y0, 4.0)
        pad = span * 0.12
        # equal scale on both axes so the shape is what you really get
        s = min(r.width() / (x1 - x0 + 2 * pad if x1 - x0 + 2 * pad > 4 else 4),
                r.height() / (y1 - y0 + 2 * pad if y1 - y0 + 2 * pad > 4 else 4))
        cx = r.center().x() - (x0 + x1) / 2 * s
        cy = r.center().y() + (y0 + y1) / 2 * s

        def P(a, b):
            return QPointF(cx + a * s, cy - b * s)

        step = next(st for st in (1, 2, 5, 10, 20, 50) if st * s >= 38)
        p.setFont(T.body(12))
        gx = math.floor((r.left() - cx) / s / step) * step
        while cx + gx * s <= r.right() + 1:
            if cx + gx * s >= r.left() - 1:
                p.setPen(QPen(QColor(255, 255, 255, 50 if gx == 0 else 20), 1))
                p.drawLine(QPointF(cx + gx * s, r.top()), QPointF(cx + gx * s, r.bottom()))
                p.setPen(T.DIM)
                p.drawText(QRectF(cx + gx * s - 20, r.bottom() + 3, 40, 16), Qt.AlignmentFlag.AlignCenter, f"{gx:g}°")
            gx += step
        gy = math.floor((cy - r.bottom()) / s / step) * step
        while cy - gy * s >= r.top() - 1:
            if cy - gy * s <= r.bottom() + 1:
                p.setPen(QPen(QColor(255, 255, 255, 50 if gy == 0 else 20), 1))
                p.drawLine(QPointF(r.left(), cy - gy * s), QPointF(r.right(), cy - gy * s))
                p.setPen(T.DIM)
                p.drawText(QRectF(r.left() - 34, cy - gy * s - 8, 30, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{gy:g}°")
            gy += step
        if self.base != self.cur:
            pen = QPen(QColor(255, 255, 255, 90), 1.5, Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([3, 3])
            p.setPen(pen)
            p.drawPolyline(QPolygonF([P(a, b) for a, b in self.base]))
        p.setPen(QPen(T.RED, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF([P(a, b) for a, b in self.cur]))
        p.setBrush(T.WHITE)
        p.setPen(Qt.PenStyle.NoPen)
        for i, (a, b) in enumerate(self.cur):
            p.drawEllipse(P(a, b), 2.6 if i else 4.2, 2.6 if i else 4.2)


# ------------------------------------------------------------------------------------------------ chip row ---
class ChipRow(QWidget):
    """A row of one-click choices (wraps onto more lines if needed).  Used for weapons and attachments."""
    picked = Signal(int)

    def __init__(self, px=24, h=46, pad=18, gap=8):
        super().__init__()
        self.px, self.h, self.pad, self.gap = px, h, pad, gap
        self.labels, self.sel, self.dots, self.tags, self.hover = [], -1, [], [], -1
        self.empty_text = ""
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(h)

    def set_items(self, labels, sel=0, dots=None, tags=None, empty_text=""):
        self.labels, self.sel = list(labels), sel
        self.dots = list(dots) if dots else [None] * len(self.labels)
        self.tags = list(tags) if tags else [""] * len(self.labels)
        self.empty_text, self.hover = empty_text, -1
        self._relayout()
        self.update()

    def _chip_w(self, i):
        w = QFontMetricsF(T.head(self.px)).horizontalAdvance(self.labels[i].upper()) + 2 * self.pad
        if self.dots[i] is not None:
            w += 16
        if self.tags[i]:
            w += QFontMetricsF(T.body(11, True)).horizontalAdvance(self.tags[i]) + 10
        return w

    def _rects(self, width=None):
        width = width or self.width() or 400
        x = y = 0.0
        out = []
        for i in range(len(self.labels)):
            w = min(self._chip_w(i), width)
            if x and x + w > width:
                x, y = 0.0, y + self.h + self.gap
            out.append(QRectF(x, y, w, self.h))
            x += w + self.gap
        return out

    def _relayout(self):
        rs = self._rects()
        need = int(max([r.bottom() for r in rs] + [self.h]))
        if need != self.height():
            self.setFixedHeight(need)
            self.updateGeometry()

    def resizeEvent(self, e):
        self._relayout()

    def _hit(self, pos):
        for i, r in enumerate(self._rects()):
            if r.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        i = self._hit(e.position())
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._hit(e.position())
        if i >= 0:
            if i != self.sel:
                self.sel = i
                self.update()
            self.picked.emit(i)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.labels:
            _text(p, QRectF(0, 0, self.width(), self.h), self.empty_text, T.head(20), T.DIM, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            return
        for i, r in enumerate(self._rects()):
            on = i == self.sel
            rr = r.adjusted(0.5, 0.5, -0.5, -0.5)
            if on:
                p.setBrush(QColor(103, 112, 127, 215))
                p.setPen(QPen(QColor(160, 170, 186), 1))
            else:
                p.setBrush(QColor(255, 255, 255, 30 if i == self.hover else 10))
                p.setPen(QPen(QColor(255, 255, 255, 110 if i == self.hover else 55), 1))
            p.drawRect(rr)
            if on:
                p.fillRect(QRectF(rr.left(), rr.bottom() - 3, rr.width(), 3), T.RED)
            x = r.left() + self.pad
            if self.dots[i] is not None:
                p.setBrush(self.dots[i])
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(x - 2, r.center().y() - (1 if on else 0)), 4, 4)
                x += 14
            label = self.labels[i].upper()
            font = T.head(self.px)
            tw = QFontMetricsF(font).horizontalAdvance(label)
            _text(p, QRectF(x, r.top(), tw + 2, r.height() - (3 if on else 0)), label, font, T.WHITE if on else QColor(224, 230, 240),
                  Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            if self.tags[i]:
                _text(p, QRectF(x + tw + 8, r.top(), 80, r.height() - (3 if on else 0)), self.tags[i], T.body(11, True),
                      QColor(255, 255, 255, 170) if on else T.DIM, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


def fit_label_font(label, font, width, min_px=14):
    """Shrink a label's font until its text fits in width (long operator / weapon names)."""
    label.setFont(_fit_font(font, label.text(), width, min_px))


# ------------------------------------------------------------------------------------------------ divider ---
class Divider(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _):
        QPainter(self).fillRect(self.rect(), QColor(255, 255, 255, 30))


# ---------------------------------------------------------------------------------------------- key hints ---
def keycap(p, x, cy, key, h=24):
    """White key cap with a dark letter (same look as the F key on the ATTACKERS / DEFENDERS tabs).  Returns its width."""
    f = T.head(15)
    w = max(h + 4, QFontMetricsF(f).horizontalAdvance(key) + 14)
    r = QRectF(x, cy - h / 2, w, h)
    p.setBrush(QColor(236, 240, 246))
    p.setPen(QPen(QColor(20, 24, 32), 1))
    p.drawRoundedRect(r, 4, 4)
    _text(p, r, key, f, QColor(15, 18, 24))
    return w


class KeyHints(QWidget):
    """Key caps + what they do, in two columns."""

    def __init__(self, rows, row_h=34):
        super().__init__()
        self.rows, self.row_h = rows, row_h          # [((keys...), text), ...]  filled left column first
        self.setFixedHeight(int(row_h * math.ceil(len(rows) / 2)))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        half = math.ceil(len(self.rows) / 2)
        colw = self.width() / 2
        for i, (keys, text) in enumerate(self.rows):
            col, row = (0, i) if i < half else (1, i - half)
            x = col * colw
            cy = row * self.row_h + self.row_h / 2
            for k in keys:
                x += keycap(p, x, cy, k) + 5
            _text(p, QRectF(x + 5, cy - 12, colw - (x - col * colw) - 8, 24), text,
                  _fit_font(T.body(15), text, colw - (x - col * colw) - 10, 11), T.MUTED,
                  Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


# ------------------------------------------------------------------------------------------- weapon lines ---
class WeaponLines(QWidget):
    """Operator panel list:  | NAME                 ●●●○○
                              | FULL AUTO · 855 RPM   TAG        (red bar = the weapon picked for this operator)"""
    ROW = 44

    def __init__(self):
        super().__init__()
        self.items = []                     # [(name, sub, dots 0..5, tag, tag colour, picked)]
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.ROW)

    def set_items(self, items):
        self.items = list(items)
        self.setFixedHeight(max(1, len(self.items)) * self.ROW)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        if not self.items:
            _text(p, QRectF(12, 0, w, self.ROW), "NONE FOR THIS OPERATOR", T.head(19), T.DIM,
                  Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            return
        dots_w = 5 * 13
        for i, (name, sub, dots, tag, tc, picked) in enumerate(self.items):
            y = i * self.ROW
            x = 12
            if picked:
                p.fillRect(QRectF(0, y + 4, 3, self.ROW - 10), T.RED)
            nm = name.upper()
            _text(p, QRectF(x, y + 1, w - x - dots_w - 10, 24), nm, _fit_font(T.head(21), nm, w - x - dots_w - 14),
                  T.WHITE if picked else QColor(196, 204, 218), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            p.setPen(Qt.PenStyle.NoPen)
            for k in range(5):
                p.setBrush(T.WHITE if k < dots else QColor(255, 255, 255, 50))
                p.drawEllipse(QPointF(w - dots_w + 5 + k * 13, y + 13), 4.2, 4.2)
            _text(p, QRectF(x, y + 24, w - x, 17), sub.upper(), T.body(13), T.MUTED, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            if tag:
                _text(p, QRectF(x, y + 24, w - x, 17), tag, T.body(12, True), tc, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
