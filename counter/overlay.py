"""Small status popup over the game (Siege runs borderless): shows what a counter key just did, then fades.
It can never take focus or clicks - otherwise Siege would stop being the window in front and the counter would pause."""
import ctypes

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from . import theme as T

WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT = 0x08000000, 0x00000080, 0x00000020


class Toast(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.title, self.text, self.color = "", "", T.RED
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.timeout.connect(self.hide)
        self._styled = False

    def _never_activate(self):
        try:
            hwnd = int(self.winId())
            u = ctypes.windll.user32
            ex = u.GetWindowLongW(hwnd, -20)
            u.SetWindowLongW(hwnd, -20, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT)
        except Exception:
            pass

    def show_msg(self, title, text="", color=None, ms=1500):
        self.title, self.text, self.color = title, text, color or T.RED
        w = int(max(QFontMetricsF(T.head(26)).horizontalAdvance(title),
                    QFontMetricsF(T.body(16)).horizontalAdvance(text)) + 64)
        h = 74 if text else 50
        scr = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(scr.x() + (scr.width() - w) // 2, scr.y() + int(scr.height() * 0.11), w, h)
        if not self._styled:
            self._never_activate()
            self._styled = True
        u = ctypes.windll.user32
        before = u.GetForegroundWindow()
        if not self.isVisible():
            self.show()                                  # WA_ShowWithoutActivating: never steals focus
        self.update()
        self._hide.start(ms)
        # safety net: if Windows handed this app the focus anyway, give it straight back to the game
        for delay in (0, 60, 250):
            QTimer.singleShot(delay, lambda b=before: self._give_back(b))

    def _give_back(self, before):
        try:
            import os
            u = ctypes.windll.user32
            pid = ctypes.c_ulong()
            u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
            if before and pid.value == os.getpid():
                bpid = ctypes.c_ulong()
                u.GetWindowThreadProcessId(before, ctypes.byref(bpid))
                if bpid.value != os.getpid():
                    u.SetForegroundWindow(before)
        except Exception:
            pass

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.fillRect(r, QColor(16, 20, 28, 225))
        p.fillRect(QRectF(0, 0, 5, r.height()), self.color)
        p.setPen(T.WHITE)
        p.setFont(T.head(26))
        p.drawText(QRectF(22, 6, r.width() - 30, 36), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        if self.text:
            p.setPen(T.MUTED)
            p.setFont(T.body(16))
            p.drawText(QRectF(22, 40, r.width() - 30, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)


class StatusChip(QWidget):
    """Always-on-top, click-through status chip over Siege.  Tiny pill with a coloured dot + one word.
    Shows the counter's state so you always know, at a glance, whether it's active while you play.
    Updates ~10 Hz."""
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._label = "READY"
        self._color = T.MUTED
        self._styled = False
        self.resize(120, 32)

    def _never_activate(self):
        try:
            hwnd = int(self.winId())
            u = ctypes.windll.user32
            ex = u.GetWindowLongW(hwnd, -20)
            u.SetWindowLongW(hwnd, -20, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT)
        except Exception:
            pass

    def set_state(self, label, color):
        if (label, color.rgb()) == (self._label, self._color.rgb()):
            return
        self._label, self._color = label, color
        # size pill to text
        w = int(QFontMetricsF(T.head(17)).horizontalAdvance(label)) + 46
        self.resize(w, 32)
        self.update()

    def place_bottom_left(self, margin_x=24, margin_y=140):
        scr = QGuiApplication.primaryScreen().geometry()
        self.move(scr.x() + margin_x, scr.y() + scr.height() - self.height() - margin_y)

    def show_chip(self):
        if not self.isVisible():
            self.show()
            if not self._styled:
                self._never_activate()
                self._styled = True

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(14, 18, 26, 210))
        p.setPen(QColor(self._color.red(), self._color.green(), self._color.blue(), 160))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        dot_r = 6
        cx = r.left() + r.height() / 2
        cy = r.center().y()
        p.setBrush(self._color)
        p.setPen(Qt.PenStyle.NoPen)
        from PySide6.QtCore import QPointF
        p.drawEllipse(QPointF(cx, cy), dot_r, dot_r)
        p.setPen(T.WHITE)
        p.setFont(T.head(17))
        text_rect = QRectF(cx + dot_r + 8, 0, r.right() - (cx + dot_r + 8) - 10, r.height())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)
