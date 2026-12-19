"""Windows SendInput wrapper (mouse + scan-code keyboard) with a global abort key."""
import ctypes
import time
from ctypes import wintypes

import config

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


MOVE, LDOWN, LUP, RDOWN, RUP = 0x0001, 0x0002, 0x0004, 0x0008, 0x0010
XDOWN, XUP = 0x0080, 0x0100
XBUTTON = {4: 0x0001, 5: 0x0002}          # mouse button 4 = XBUTTON1, 5 = XBUTTON2
KEYUP, SCAN = 0x0002, 0x0008

SCANCODES = {"esc": 0x01, "backspace": 0x0E, "tab": 0x0F, "enter": 0x1C, "space": 0x39, "lshift": 0x2A, "lctrl": 0x1D,
             "q": 0x10, "w": 0x11, "e": 0x12, "r": 0x13, "t": 0x14, "y": 0x15, "u": 0x16, "i": 0x17,
             "o": 0x18, "p": 0x19, "a": 0x1E, "s": 0x1F, "d": 0x20, "f": 0x21, "g": 0x22, "h": 0x23,
             "j": 0x24, "k": 0x25, "l": 0x26, "z": 0x2C, "x": 0x2D, "c": 0x2E, "v": 0x2F, "b": 0x30,
             "n": 0x31, "m": 0x32}
for _i, _c in enumerate("1234567890"):
    SCANCODES[_c] = 0x02 + _i
for _i in range(10):
    SCANCODES["f%d" % (_i + 1)] = 0x3B + _i


class Aborted(Exception):
    pass


class Input:
    def __init__(self, dry_run=False, log=print):
        self.dry = dry_run
        self.log = log
        self.guard = lambda: None      # set by the bot: blocks until Siege is the active window
        self.w = user32.GetSystemMetrics(0)
        self.h = user32.GetSystemMetrics(1)
        self.sx = self.w / config.REF_W
        self.sy = self.h / config.REF_H

    # -- safety -----------------------------------------------------------
    def check_abort(self):
        if user32.GetAsyncKeyState(config.ABORT_KEY_VK) & 0x8000:
            self.release_all()
            raise Aborted("abort key (F10) pressed")

    def release_all(self):
        """Always lets go of both mouse buttons (never blocked by the focus guard)."""
        if not self.dry:
            self._send(MOUSEINPUT(0, 0, 0, LUP, 0, 0))
            self._send(MOUSEINPUT(0, 0, 0, RUP, 0, 0))

    def right_down(self):
        self.guard()
        if not self.dry:
            self._send(MOUSEINPUT(0, 0, 0, RDOWN, 0, 0))

    def right_up(self):
        if not self.dry:
            self._send(MOUSEINPUT(0, 0, 0, RUP, 0, 0))

    # -- low level --------------------------------------------------------
    def _send(self, mi=None, ki=None):
        inp = INPUT()
        if mi is not None:
            inp.type = 0
            inp.mi = mi
        else:
            inp.type = 1
            inp.ki = ki
        if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
            raise OSError("SendInput failed")

    def sleep(self, s):
        end = time.perf_counter() + s
        while True:
            self.check_abort()
            left = end - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(left, 0.02))

    # -- mouse ------------------------------------------------------------
    def move(self, x, y):
        """Move cursor to reference-resolution coordinates."""
        self.guard()
        px, py = int(round(x * self.sx)), int(round(y * self.sy))
        self.log(f"  move {x},{y}")
        if self.dry:
            return
        user32.SetCursorPos(px, py)
        self._send(MOUSEINPUT(1, 0, 0, MOVE, 0, 0))     # nudge so the UI sees a real mouse move
        self._send(MOUSEINPUT(-1, 0, 0, MOVE, 0, 0))

    def click(self, x, y, settle=config.T_CLICK_SETTLE):
        self.check_abort()
        self.move(x, y)
        self.sleep(settle)
        self.guard()
        self.log(f"  click {x},{y}")
        if self.dry:
            return
        self._send(MOUSEINPUT(0, 0, 0, LDOWN, 0, 0))
        self.sleep(0.05)
        self._send(MOUSEINPUT(0, 0, 0, LUP, 0, 0))
        self.sleep(settle)

    def mouse_down(self):
        if not self.dry:
            self._send(MOUSEINPUT(0, 0, 0, LDOWN, 0, 0))

    def mouse_up(self):
        if not self.dry:
            self._send(MOUSEINPUT(0, 0, 0, LUP, 0, 0))

    def mouse_rel(self, dx, dy):
        self.guard()
        self.log(f"  mouse_rel {dx},{dy}")
        if not self.dry:
            self._send(MOUSEINPUT(int(dx), int(dy), 0, MOVE, 0, 0))

    def mouse_button(self, n, hold=0.06):
        """Side mouse buttons: 4 (back) or 5 (forward)."""
        self.check_abort()
        self.guard()
        self.log(f"  mouse button {n}")
        if self.dry:
            return
        self._send(MOUSEINPUT(0, 0, XBUTTON[n], XDOWN, 0, 0))
        self.sleep(hold)
        self._send(MOUSEINPUT(0, 0, XBUTTON[n], XUP, 0, 0))
        self.sleep(0.05)

    def press(self, binding):
        kind, what = binding
        if kind == "mouse":
            self.mouse_button(what)
        else:
            self.key(what)

    # -- keyboard ---------------------------------------------------------
    def key(self, name, hold=0.06):
        self.check_abort()
        self.guard()
        sc = SCANCODES[name.lower()]
        self.log(f"  key {name}")
        if self.dry:
            return
        self._send(ki=KEYBDINPUT(0, sc, SCAN, 0, 0))
        self.sleep(hold)
        self._send(ki=KEYBDINPUT(0, sc, SCAN | KEYUP, 0, 0))
        self.sleep(0.05)
