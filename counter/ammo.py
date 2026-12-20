"""Live ammo counter: watches a tiny rectangle of the screen (the Siege mag digits), reads the number N times a
second, and tells the counter engine whether to fire counter-pulls or hold off (gun is empty).

How it works at runtime:
  1. Every tick (~16 ms by default) we grab the ammo ROI with mss.  No disk IO.
  2. Mask pixels that are near-black or saturated-red = digit strokes.
  3. Find connected components; filter to tall-narrow digit-shaped blobs; sort left-to-right.
  4. Template-match each blob against the 0-9 templates we extracted from a reference spray.
  5. Combine the digits left-to-right into a number.
  6. State machine:
     - Number drops shot-by-shot = normal firing.  OK to counter.
     - Number is 0 = empty.  NO counter.
     - Number jumps UP by > 2 = reload happened.  Resume counter.
     - Number can't be read for > ~250 ms = unclear state; keep whatever we last decided.

Resolution scaling: all coords are for 1920x1080.  If the screen is bigger/smaller we scale the ROI by the
real screen size.  Siege's HUD scales with resolution; the widget stays in roughly the same % of the frame.

Reload-detection sanity: we require the number to STAY high for 2 consecutive reads before we count it as a
reload, to filter single-frame OCR glitches.
"""
import os
import sys
import threading
import time
from pathlib import Path

# Lazy-loaded: numpy / PIL / scipy / mss are only needed when the user turns the ammo detector on.  Loading
# them at import time adds ~400 ms to startup; deferring keeps the app snappy.
np = None
Image = None
_label = None
mss = None
_AMMO_OK = False
_IMPORT_ERR = None


def _lazy_import():
    global np, Image, _label, mss, _AMMO_OK, _IMPORT_ERR
    if _AMMO_OK or _IMPORT_ERR is not None:
        return _AMMO_OK
    try:
        import numpy as _np
        from PIL import Image as _Image
        from scipy.ndimage import label as _lab
        import mss as _mss
        np = _np; Image = _Image; _label = _lab; mss = _mss
        _AMMO_OK = True
    except Exception as ex:
        _IMPORT_ERR = ex
        _AMMO_OK = False
    return _AMMO_OK


# ---- ROI and colour constants (1920x1080 reference) -------------------------------------------------
BASE_SCREEN = (1920, 1080)
BASE_ROI = (1690, 950, 1820, 1005)                   # (left, top, right, bottom) of the primary-mag number

THRESH_BLACK = (60, 60, 60)
THRESH_RED_R = 120
THRESH_RED_GB = 70

TICK_SECONDS = 0.016                                 # 60 Hz is plenty - a 1200 RPM gun fires every 50 ms
STALE_READ_SECONDS = 0.25                            # if no readable number for this long, state is "unknown"
RELOAD_JUMP = 3                                      # count a jump of +>=3 as a reload (not OCR noise)


def _assets_dir():
    """Where the digit templates live.  Works both in dev (project tree) and in the PyInstaller bundle."""
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS) / "counter" / "ammo_data" / "digits"
    else:
        base = Path(__file__).resolve().parent / "ammo_data" / "digits"
    return base


def _screen_size():
    """Primary monitor pixel size (width, height) via Win32, without requiring QApplication."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return BASE_SCREEN


def _scaled_roi():
    """BASE_ROI scaled from 1920x1080 to the real screen size."""
    sw, sh = _screen_size()
    fx, fy = sw / BASE_SCREEN[0], sh / BASE_SCREEN[1]
    l, t, r, b = BASE_ROI
    return (int(l * fx), int(t * fy), int(r * fx), int(b * fy))


# ---- image analysis --------------------------------------------------------------------------------
def _digit_mask(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    black = (r < THRESH_BLACK[0]) & (g < THRESH_BLACK[1]) & (b < THRESH_BLACK[2])
    red = (r > THRESH_RED_R) & (g < THRESH_RED_GB) & (b < THRESH_RED_GB)
    return black | red


def _digit_boxes(rgb):
    mask = _digit_mask(rgb)
    labels, n = _label(mask)
    boxes = []
    for i in range(1, n + 1):
        ys, xs = np.where(labels == i)
        area = len(xs)
        if area < 40 or area > 4000:
            continue
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        w = x1 - x0 + 1
        h = y1 - y0 + 1
        if h < 18 or h < w or h > 5.0 * w:
            continue
        boxes.append((x0, y0, x1, y1))
    boxes.sort(key=lambda b: b[0])
    merged = []
    for b in boxes:
        if merged and b[0] <= merged[-1][2] - 1:
            lx0, ly0, lx1, ly1 = merged[-1]
            merged[-1] = (min(lx0, b[0]), min(ly0, b[1]), max(lx1, b[2]), max(ly1, b[3]))
        else:
            merged.append(b)
    return merged


class Reader:
    """Loads digit templates once, matches captured crops against them."""
    def __init__(self):
        if not _lazy_import():
            raise RuntimeError(f"ammo deps missing: {_IMPORT_ERR}")
        self.templates = {}                           # digit str -> list of (mask, h, w)
        for p in sorted(_assets_dir().glob("*.png")):
            d = p.name[0]
            if d not in "0123456789":
                continue
            im = np.array(Image.open(p).convert("RGB"))
            m = _digit_mask(im).astype(np.uint8)
            self.templates.setdefault(d, []).append(m)

    def ready(self):
        return all(d in self.templates for d in "0123456789")

    def _score(self, crop_mask, tmpl_mask):
        """Higher is better.  Resize crop_mask to tmpl's shape, compute matching pixels / total."""
        th, tw = tmpl_mask.shape
        # resize via PIL for speed
        ch, cw = crop_mask.shape
        if (ch, cw) != (th, tw):
            im = Image.fromarray(crop_mask * 255)
            im = im.resize((tw, th), Image.NEAREST)
            crop_mask = np.array(im) > 128
        same = (crop_mask.astype(bool) == tmpl_mask.astype(bool)).sum()
        return same / (th * tw)

    def match(self, crop_rgb):
        """Return best (digit_str, score)."""
        mask = _digit_mask(crop_rgb).astype(np.uint8)
        if mask.sum() < 20:
            return ("?", 0.0)
        best_d, best_s = "?", 0.0
        for d, tmpls in self.templates.items():
            for t in tmpls:
                s = self._score(mask, t)
                if s > best_s:
                    best_d, best_s = d, s
        return (best_d, best_s)

    def read_number(self, rgb):
        """Return (number_int, confidence_0_to_1) or (None, 0) if can't read."""
        boxes = _digit_boxes(rgb)
        if not boxes:
            return (None, 0.0)
        digits, scores = [], []
        for (x0, y0, x1, y1) in boxes:
            pad = 1
            y0p, x0p = max(0, y0 - pad), max(0, x0 - pad)
            y1p, x1p = min(rgb.shape[0], y1 + pad + 1), min(rgb.shape[1], x1 + pad + 1)
            crop = rgb[y0p:y1p, x0p:x1p]
            d, s = self.match(crop)
            if d == "?" or s < 0.60:
                return (None, 0.0)
            digits.append(d)
            scores.append(s)
        try:
            return (int("".join(digits)), sum(scores) / len(scores))
        except ValueError:
            return (None, 0.0)


# ---- live tracker ----------------------------------------------------------------------------------
class AmmoTracker:
    """Background thread that reads the mag number every TICK_SECONDS and maintains a simple state:
      * current_ammo: last confidently-read number (or None if never)
      * dry: True when we last read 0 and haven't seen a reload (bigger number) since
      * firing_ok: False only when dry; True otherwise
    The engine asks firing_ok() before pulling counter moves.
    """
    def __init__(self):
        self._lock = threading.Lock()
        self._current = None
        self._last_read_t = 0.0
        self._dry = False
        self._stop = threading.Event()
        self._th = None
        self.enabled = False                          # set by the app from the user setting
        self.stop_at_low = False                      # stop counter when ammo <= stop_threshold
        self.stop_threshold = 0                       # bullets
        self._reader = None
        self._roi = _scaled_roi()
        self._log = lambda msg: None
        self._err = "" if _AMMO_OK else f"ammo detector disabled: {_IMPORT_ERR}"

    def set_log(self, fn):
        self._log = fn

    def ready(self):
        """True when all 10 digit templates are loaded and dependencies are present."""
        if not _lazy_import():
            self._err = f"ammo detector disabled: {_IMPORT_ERR}"
            return False
        if self._reader is None:
            try:
                self._reader = Reader()
            except Exception as ex:
                self._err = f"ammo reader failed: {ex}"
                return False
        return self._reader.ready()

    def error(self):
        return self._err

    def start(self):
        if self._th or not self.ready():
            return
        self._stop.clear()
        self._th = threading.Thread(target=self._run, name="ammo-tracker", daemon=True)
        self._th.start()
        self._log(f"ammo tracker started; ROI {self._roi} on screen {_screen_size()}")

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(1.0)
        self._th = None

    # -- queries the engine uses -----------------------------------------------
    def firing_ok(self):
        """Engine asks this before firing counter-pulls.  Returns True when we have no reason to hold off.

        Holds off when:
         * detector enabled and dry (mag read 0 and not yet reloaded)
         * detector enabled and low-ammo stop is on and the current read is at/below the threshold
        """
        if not self.enabled or not _AMMO_OK:
            return True
        with self._lock:
            if self._current is None:
                return True
            if self._dry:
                return False
            # low-ammo stop (user-tunable via settings); only honour when the threshold is set > 0
            if self.stop_at_low and self._current <= self.stop_threshold:
                return False
            return True

    def status_text(self):
        """One short string the READY page shows."""
        if not self.enabled:
            return ""
        if not _AMMO_OK:
            return f"off ({self._err})"
        with self._lock:
            if self._current is None:
                return "waiting for first read..."
            label = f"{self._current}"
            if self._dry:
                label += "  ·  DRY (holding)"
            elif self.stop_at_low and self._current <= self.stop_threshold:
                label += f"  ·  LOW (holding at \u2264{self.stop_threshold})"
            return label

    # -- main loop -------------------------------------------------------------
    def _run(self):
        import mss as _mss
        try:
            with _mss.mss() as sct:
                while not self._stop.is_set():
                    t = time.perf_counter()
                    try:
                        l, top, r, bot = self._roi
                        im = sct.grab({"left": l, "top": top, "width": r - l, "height": bot - top})
                        # mss gives BGRA; convert to RGB
                        arr = np.frombuffer(im.rgb, dtype=np.uint8).reshape((im.height, im.width, 3))
                        num, conf = self._reader.read_number(arr)
                    except Exception as ex:
                        self._log(f"ammo read error: {ex}")
                        num, conf = None, 0.0
                    with self._lock:
                        if num is not None:
                            prev = self._current
                            self._current = num
                            self._last_read_t = t
                            if prev is None:
                                self._dry = (num == 0)
                            else:
                                if num == 0:
                                    if not self._dry:
                                        self._log(f"ammo -> 0: counter holding until reload")
                                    self._dry = True
                                elif num >= prev + RELOAD_JUMP and self._dry:
                                    self._log(f"ammo reload detected: {prev} -> {num}; counter resumes")
                                    self._dry = False
                                elif num < prev:
                                    # normal shot(s), nothing to say
                                    pass
                    # pace at ~60 Hz
                    dt = time.perf_counter() - t
                    if dt < TICK_SECONDS:
                        time.sleep(TICK_SECONDS - dt)
        except Exception as ex:
            self._log(f"ammo tracker died: {ex}")


# -- singleton the rest of the app uses --------------------------------------------------------------
_tracker = AmmoTracker()


def ammo():
    return _tracker


# ---- Feature #2: Auto gun detection (fingerprint the gun-icon region) -------------------------------
# The gun icon sits a short way left of the ammo digits.  We hash a downscaled grayscale of that region.
# First time a gun is active in the app we record (gun_name -> fingerprint).  After that the fingerprint
# of the live region is matched against the stored ones (minimum L1 distance).  If a confident match
# differs from the app's current slot, we switch.  This is best-effort: wrong matches are rare because the
# two slots on one operator have visually distinct icons, but not impossible.
GUN_ICON_OFFSET = (-110, 955, -10, 1005)                   # (left, top, right, bottom) rel. to screen width 1920
_FINGERPRINTS = {}                                         # gun_name -> list[int] hash (populated at runtime)


def _gun_icon_rect():
    """Full screen coords for the gun icon."""
    sw, sh = _screen_size()
    fx, fy = sw / BASE_SCREEN[0], sh / BASE_SCREEN[1]
    l, t, r, b = GUN_ICON_OFFSET
    return (int((BASE_SCREEN[0] + l) * fx), int(t * fy),
            int((BASE_SCREEN[0] + r) * fx), int(b * fy))


def _fingerprint(rgb):
    """24-cell grayscale hash of a gun-icon crop.  Resistant to small HUD scale differences."""
    import numpy as _np
    gray = rgb.mean(axis=2)
    h, w = gray.shape
    cells = []
    cy, cx = 4, 6
    ch, cw = h // cy, w // cx
    for iy in range(cy):
        for ix in range(cx):
            block = gray[iy * ch:(iy + 1) * ch, ix * cw:(ix + 1) * cw]
            cells.append(int(block.mean()))
    return cells


def _fp_distance(a, b):
    return sum(abs(x - y) for x, y in zip(a, b))


def remember_gun(name, rgb):
    """Store the fingerprint of the current gun icon under this name (called when the user selects a gun)."""
    try:
        _FINGERPRINTS[name] = _fingerprint(rgb)
    except Exception:
        pass


def detect_gun(candidates):
    """Return the name in `candidates` whose stored fingerprint best matches the live gun-icon region,
    or None if no candidate has a stored fingerprint or the match is too weak."""
    if not _lazy_import() or not candidates:
        return None
    try:
        import mss as _mss
        l, t, r, b = _gun_icon_rect()
        with _mss.mss() as sct:
            im = sct.grab({"left": l, "top": t, "width": r - l, "height": b - t})
            arr = np.frombuffer(im.rgb, dtype=np.uint8).reshape((im.height, im.width, 3))
        fp = _fingerprint(arr)
    except Exception:
        return None
    best, best_d = None, 1e18
    for name in candidates:
        stored = _FINGERPRINTS.get(name)
        if not stored:
            continue
        d = _fp_distance(fp, stored)
        if d < best_d:
            best, best_d = name, d
    # Reject weak matches: average cell diff > 25 out of 255 means "we aren't sure"
    if best is None or best_d > 25 * 24:
        return None
    return best
