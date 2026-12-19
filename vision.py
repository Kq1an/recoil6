"""Screen capture, screen-state detection, and Windows built-in OCR (no extra installs)."""
import ctypes
import json
import subprocess
import tempfile
import time
import unicodedata
import difflib
import os
from ctypes import wintypes
from pathlib import Path

import cv2
import mss
import numpy as np

import config

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
OCR_PS1 = str(config.ROOT / "ocr.ps1")


# ---------------------------------------------------------------- capture ---
class Screen:
    def __init__(self):
        self.sct = mss.mss()
        self.mon = self.sct.monitors[1]
        self.w, self.h = self.mon["width"], self.mon["height"]

    def grab(self):
        """Full screen as BGR, always resampled to 1920x1080 reference size."""
        a = np.asarray(self.sct.grab(self.mon))[:, :, :3]
        if (self.w, self.h) != (config.REF_W, config.REF_H):
            a = cv2.resize(a, (config.REF_W, config.REF_H), interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(a)

    def grab_band_gray(self, y0, y1):
        sy = self.h / config.REF_H
        mon = {"left": self.mon["left"], "top": self.mon["top"] + int(y0 * sy),
               "width": self.w, "height": int((y1 - y0) * sy)}
        a = np.asarray(self.sct.grab(mon))
        g = cv2.cvtColor(a, cv2.COLOR_BGRA2GRAY)
        if self.w != config.REF_W:
            g = cv2.resize(g, (config.REF_W, y1 - y0), interpolation=cv2.INTER_AREA)
        return g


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
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(h)


def foreground_class():
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def game_in_front():
    return foreground_class() == "R6Game" or foreground_exe().lower() == config.GAME_EXE.lower()


# ------------------------------------------------------------ screen state ---
def _near(img, xy, rgb, tol=40):
    x, y = xy
    b, g, r = [int(v) for v in img[y, x]]
    return abs(r - rgb[0]) < tol and abs(g - rgb[1]) < tol and abs(b - rgb[2]) < tol


def detect_state(img):
    """'operators' | 'loadout' | 'world'"""
    if _near(img, config.PROBE_LOADOUT, config.RED):
        return "loadout"
    if _near(img, config.PROBE_OPERATORS, config.RED):
        return "operators"
    return "world"


def cell_center(index):
    r, c = divmod(index, config.GRID_COLS)
    return config.GRID_X0 + c * config.GRID_DX, config.GRID_Y0 + r * config.GRID_DY


def cell_filled(img, index):
    """Real operator icons are busy (std ~80+); empty/locked placeholders are flat (std ~10)."""
    x, y = cell_center(index)
    return float(img[y - 30:y + 30, x - 30:x + 30].std()) > 40.0


# --------------------------------------------------------------------- OCR ---
def prep(img, box, scale=2.0, pad=24):
    x0, y0, x1, y1 = box
    g = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=scale, fy=scale,
                   interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(g, pad, pad, pad, pad, cv2.BORDER_REPLICATE)


def ocr_many(images):
    """images: list of grayscale arrays -> list of list[str] lines. One PowerShell launch per call."""
    if not images:
        return []
    with tempfile.TemporaryDirectory() as d:
        paths = []
        for i, im in enumerate(images):
            p = os.path.join(d, f"{i:04d}.png")
            cv2.imwrite(p, im)
            paths.append(p)
        for attempt in range(3):
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                "-File", OCR_PS1, *paths], capture_output=True, timeout=180)
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            if r.returncode == 0 and out:
                r.stdout = out
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("OCR failed: " + (r.stderr or b"")[:300].decode("utf-8", errors="replace"))
        data = json.loads(r.stdout)
        return [data.get(p, []) for p in paths]


def ocr_lines_y(images):
    """Like ocr_many but each line comes with its vertical centre: list of list[(text, y)] (y in that image's pixels)."""
    if not images:
        return []
    with tempfile.TemporaryDirectory() as d:
        paths = []
        for i, im in enumerate(images):
            p = os.path.join(d, f"{i:04d}.png")
            cv2.imwrite(p, im)
            paths.append(p)
        for attempt in range(3):
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                "-File", OCR_PS1, *paths], capture_output=True, timeout=180)
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            if r.returncode == 0 and out:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("OCR failed")
        data = json.loads(out)
        res = []
        for p in paths:
            t, y = data.get(p, []), data.get(p + "#y", [])
            if isinstance(t, str):
                t = [t]
            if isinstance(y, int):
                y = [y]
            res.append(list(zip(t, y)))
        return res


def ocr_one(img, box, scale=2.0):
    return ocr_many([prep(img, box, scale)])[0]


# --------------------------------------------------------- name matching ---
_FOLD = str.maketrans({"o": "0", "l": "1", "i": "1", "s": "5", "b": "8", "z": "2", "g": "9"})


def norm(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return "".join(c for c in s.lower() if c.isalnum())


def best_match(text, candidates, min_ratio=0.80):
    """Fuzzy-match OCR text to the closest name in `candidates`; returns (name, ratio) or (None, ratio)."""
    t = norm(text).translate(_FOLD)
    if not t:
        return None, 0.0
    best, br = None, 0.0
    for c in candidates:
        r = difflib.SequenceMatcher(None, t, norm(c).translate(_FOLD)).ratio()
        if r > br:
            best, br = c, r
    return (best, br) if br >= min_ratio else (None, br)


def focus_game():
    """Bring the Siege window to the front. Returns True if it is in front afterwards."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        if buf.value == "R6Game" and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True
    user32.EnumWindows(cb, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    fg = user32.GetForegroundWindow()
    cur = kernel32.GetCurrentThreadId()
    fg_t = user32.GetWindowThreadProcessId(fg, None)
    user32.AttachThreadInput(cur, fg_t, True)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(cur, fg_t, False)
    time.sleep(0.4)
    return game_in_front()


def current_side(img):
    """Operator screen tab that is active: the active tab is filled light grey, the other stays dark."""
    att = int(img[262, 100].mean())
    dfn = int(img[262, 470].mean())
    if att - dfn > 30:
        return "attack"
    if dfn - att > 30:
        return "defense"
    return "?"
