"""Windows input helpers: send relative mouse moves, read buttons/keys, tell which window is in front.

Mouse moves go through the Pico (real USB HID mouse) when one is connected - Siege / BattlEye see it as a second
physical mouse, so it works in private matches too.  When the Pico is not connected we fall back to the
user32.mouse_event API (software injection), which works in Shooting Range but is filtered in private matches."""
import ctypes
import os
from ctypes import wintypes

from .pico import pico

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


MOVE, RDOWN, RUP = 0x0001, 0x0008, 0x0010
VK_LBUTTON, VK_RBUTTON, VK_XBUTTON1, VK_XBUTTON2 = 0x01, 0x02, 0x05, 0x06
VK_F8, VK_F9, VK_F10 = 0x77, 0x78, 0x79
GAME_EXES = ("rainbowsix.exe", "rainbowsix_vulkan.exe", "rainbowsix_be.exe")


def _send(dx=0, dy=0, flags=MOVE):
    inp = INPUT()
    inp.type = 0
    inp.mi = MOUSEINPUT(int(dx), int(dy), 0, flags, 0, 0)
    return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1


def mouse_move(dx, dy):
    """Move the mouse by (dx, dy) counts.  Routed through the Pico (real HID mouse) when one is connected, else
    the mouse_event software API.  Returns True on success, False on refusal."""
    if dx == 0 and dy == 0:
        return True
    p = pico()
    if p.connected():
        return p.move(dx, dy)
    try:
        user32.mouse_event(MOVE, int(dx), int(dy), 0, 0)
        return True
    except Exception:
        return False


def move_cursor_abs(dx, dy):
    """Same path as mouse_move - used by the TEST MOUSE button so you can prove the Pico works before entering a
    private match."""
    return mouse_move(dx, dy)


def input_route():
    """Human-readable label for the READY screen: which path the next mouse_move will take."""
    p = pico()
    if p.connected():
        return f"Pico on {p.port_name()}"
    return "mouse_event (no Pico)"


def right_down():
    user32.mouse_event(RDOWN, 0, 0, 0, 0)


def right_up():
    user32.mouse_event(RUP, 0, 0, 0, 0)


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE),
                ("ptScreenPos", wintypes.POINT)]


def _cursor_info():
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    return ci if user32.GetCursorInfo(ctypes.byref(ci)) else None


def cursor_visible():
    """A real, drawn mouse cursor (Siege's menus).  A game can hide its cursor by setting an empty one while Windows
    still reports 'showing', so an empty cursor counts as hidden."""
    ci = _cursor_info()
    return bool(ci and ci.flags & 1 and ci.hCursor)


def cursor_debug():
    """One line for the log when the menu guard holds the counter back."""
    ci = _cursor_info()
    if not ci:
        return "no cursor info"
    clip = wintypes.RECT()
    user32.GetClipCursor(ctypes.byref(clip))
    return (f"flags={ci.flags} cursor={'none' if not ci.hCursor else hex(ci.hCursor)} at ({ci.ptScreenPos.x},{ci.ptScreenPos.y}) "
            f"clip=({clip.left},{clip.top},{clip.right},{clip.bottom})")


def foreground_exe():
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def foreground_class():
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(user32.GetForegroundWindow(), buf, 256)
    return buf.value


def game_in_front():
    return foreground_class() == "R6Game" or foreground_exe() in GAME_EXES


def timer_1ms(on=True):
    try:
        (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
    except Exception:
        pass


def game_running():
    """Siege has a game window open (in front or not)."""
    try:
        return bool(user32.FindWindowW("R6Game", None))
    except Exception:
        return False


# -- diagnostics (for the log only: where the cursor is, what Windows does with the counter's moves) -------------------
def cursor_pos():
    pt = wintypes.POINT()
    return (pt.x, pt.y) if user32.GetCursorPos(ctypes.byref(pt)) else (None, None)


def clip_rect():
    r = wintypes.RECT()
    user32.GetClipCursor(ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def foreground_rects():
    """(window rect, client rect in screen coordinates) of the window in front."""
    hwnd = user32.GetForegroundWindow()
    w, c = wintypes.RECT(), wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(w))
    user32.GetClientRect(hwnd, ctypes.byref(c))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (w.left, w.top, w.right, w.bottom), (pt.x, pt.y, pt.x + c.right, pt.y + c.bottom)


def mouse_settings():
    """Windows pointer speed (1-20, 10 = default) and 'Enhance pointer precision' (acceleration) - both change how far
    a program's relative mouse move moves the cursor."""
    speed = ctypes.c_int(0)
    acc = (ctypes.c_int * 3)()
    user32.SystemParametersInfoW(0x70, 0, ctypes.byref(speed), 0)        # SPI_GETMOUSESPEED
    user32.SystemParametersInfoW(0x03, 0, acc, 0)                        # SPI_GETMOUSE
    return {"speed": speed.value, "enhance_precision": bool(acc[2]), "thresholds": (acc[0], acc[1])}


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
