"""Where do program-made mouse moves go?  Sends a few 1-count nudges (right, then left again: net zero) and watches
   1. a low-level mouse hook (sees every mouse event early, marked 'injected' if a program made it), and
   2. the raw-input stream (what games read; injected events have no device handle).
No window is shown.  Prints one summary.     python tools/input_probe.py"""
import ctypes
import time
from ctypes import wintypes

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.DefWindowProcW.restype = LRESULT
u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
u32.CallNextHookEx.restype = LRESULT
u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
u32.SetWindowsHookExW.restype = wintypes.HHOOK
u32.GetRawInputData.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT]
k32.GetModuleHandleW.restype = wintypes.HMODULE
u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
u32.CreateWindowExW.restype = wintypes.HWND
u32.RegisterClassW.argtypes = [ctypes.c_void_p]
u32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
u32.GetForegroundWindow.restype = wintypes.HWND
u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT), ("dwFlags", wintypes.DWORD),
                ("hwndTarget", wintypes.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD), ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", wintypes.USHORT), ("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT),
                ("ulRawButtons", wintypes.ULONG), ("lLastX", wintypes.LONG), ("lLastY", wintypes.LONG),
                ("ulExtraInformation", wintypes.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


MARK = 0x5236          # dwExtraInfo on our own nudges, so we can recognise them in the hook
stats = {"hook_ours": 0, "hook_injected_other": 0, "hook_real": 0, "raw_injected": 0, "raw_injected_dx": 0,
         "raw_real": 0}


@HOOKPROC
def hook(n, wp, lp):
    if n == 0 and wp == 0x0200:                                    # WM_MOUSEMOVE
        m = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        if m.dwExtraInfo == MARK:
            stats["hook_ours"] += 1
        elif m.flags & 1:
            stats["hook_injected_other"] += 1
        else:
            stats["hook_real"] += 1
    return u32.CallNextHookEx(None, n, wp, lp)


@WNDPROC
def wndproc(h, msg, wp, lp):
    if msg == 0x00FF:                                              # WM_INPUT
        size = wintypes.UINT(0)
        u32.GetRawInputData(lp, 0x10000003, None, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER))
        buf = ctypes.create_string_buffer(size.value)
        if u32.GetRawInputData(lp, 0x10000003, buf, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER)) == size.value:
            ri = ctypes.cast(buf, ctypes.POINTER(RAWINPUT)).contents
            if ri.header.dwType == 0 and (ri.mouse.lLastX or ri.mouse.lLastY):
                if not ri.header.hDevice:
                    stats["raw_injected"] += 1
                    stats["raw_injected_dx"] += ri.mouse.lLastX
                else:
                    stats["raw_real"] += 1
    return u32.DefWindowProcW(h, msg, wp, lp)


def pump(seconds):
    end = time.perf_counter() + seconds
    msg = wintypes.MSG()
    while time.perf_counter() < end:
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.002)


def nudge(dx):
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(dx, 0, 0, 0x0001, 0, MARK)
    return u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))


def foreground():
    buf = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(u32.GetForegroundWindow(), buf, 256)
    return buf.value


def main():
    hinst = k32.GetModuleHandleW(None)
    wc = WNDCLASSW(lpfnWndProc=wndproc, hInstance=hinst, lpszClassName="R6CounterInputProbe")
    u32.RegisterClassW(ctypes.byref(wc))
    hwnd = u32.CreateWindowExW(0, "R6CounterInputProbe", "probe", 0, 0, 0, 0, 0, wintypes.HWND(-3), None, hinst, None)
    ok_raw = u32.RegisterRawInputDevices(ctypes.byref(RAWINPUTDEVICE(1, 2, 0x00000100, hwnd)), 1, ctypes.sizeof(RAWINPUTDEVICE))
    hk = u32.SetWindowsHookExW(14, hook, hinst, 0)                 # WH_MOUSE_LL
    pump(0.2)
    sent = 0
    for _ in range(6):
        sent += nudge(1)
        pump(0.06)
        sent += nudge(-1)
        pump(0.06)
    pump(0.3)
    u32.UnhookWindowsHookEx(hk)
    print(f"in front: {foreground()} | raw input registered: {bool(ok_raw)} | low-level hook installed: {bool(hk)}")
    print(f"sent {sent} of 12 nudges (Windows accepted them)")
    print(f"low-level hook saw our nudges: {stats['hook_ours']} of 12   (other injected moves: {stats['hook_injected_other']}, "
          f"real mouse moves: {stats['hook_real']})")
    print(f"raw input (what games read) got injected moves: {stats['raw_injected']} (net dx {stats['raw_injected_dx']:+d}), "
          f"real mouse moves: {stats['raw_real']}")


if __name__ == "__main__":
    main()
