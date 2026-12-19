"""Closed-loop drift measurement via screen capture.

At spray start we capture two baseline strips from the screen:
  - CROSSHAIR strip: a small region around the screen centre.  Siege's crosshair stays put, so the pixels there
    move exactly as the game's view rotates.  Vertical shift of the strip vs the baseline == pitch drift.
  - HUD strip: a region of the ammo widget (bottom right).  This region is HUD-locked, so it should NEVER
    move.  We use it as a sanity check: if it shifts, our measurement is noisy (motion blur, texture change)
    and we discount the frame.

During the spray we re-sample every ~32 ms, compute the drift, and keep a running cumulative pitch error in
'mouse counts' (so the engine can feed it straight into the learner).

Designed to be cheap: strips are small (40x40 crosshair, 200x80 HUD), grayscale cross-correlation only.
"""
from __future__ import annotations
import threading
import time


_CROSS_SIZE = 40
_HUD_WIDTH, _HUD_HEIGHT = 200, 80
_SAMPLE_INTERVAL = 0.032                                         # 32 ms (~30 Hz)


def _lazy():
    """Import numpy/mss/PIL lazily so startup stays fast when closed-loop is off."""
    try:
        import numpy as _np
        import mss as _mss
        return _np, _mss
    except Exception as _ex:
        return None, _ex


class ClosedLoop:
    """One per-app instance.  engine calls start_spray/end_spray; it owns its own capture thread."""
    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._baseline_cross = None                              # grayscale ndarray of _CROSS_SIZE square
        self._baseline_hud = None
        self._cross_rect = None                                  # screen coords
        self._hud_rect = None
        self._cum_pitch_counts = 0.0                             # running measured drift in mouse-counts
        self._deg_per_count_y = 0.0078                           # updated by the engine
        self._log = lambda msg: None
        self.enabled = False
        self.gain = 0.5                                          # user slider 0..1 how strongly to apply

    def set_log(self, fn):
        self._log = fn

    def set_deg_per_count(self, dy):
        if dy:
            self._deg_per_count_y = float(dy)

    def _screen_size(self):
        import ctypes
        u = ctypes.windll.user32
        return u.GetSystemMetrics(0), u.GetSystemMetrics(1)

    def start_spray(self):
        """Grab baselines and start the sampler thread."""
        if not self.enabled:
            return
        np, mss_mod = _lazy()
        if np is None:
            return
        try:
            sw, sh = self._screen_size()
            cx, cy = sw // 2, sh // 2
            self._cross_rect = (cx - _CROSS_SIZE // 2, cy - _CROSS_SIZE // 2, _CROSS_SIZE, _CROSS_SIZE)
            # HUD strip: top of the ammo widget area (we already scale coords in ammo.py; replicate at 1920x1080 ref)
            fx, fy = sw / 1920.0, sh / 1080.0
            self._hud_rect = (int((1920 - _HUD_WIDTH - 20) * fx), int((1080 - _HUD_HEIGHT - 20) * fy),
                              int(_HUD_WIDTH * fx), int(_HUD_HEIGHT * fy))
            with mss_mod.mss() as sct:
                cross = self._grab_gray(sct, self._cross_rect, np)
                hud = self._grab_gray(sct, self._hud_rect, np)
            with self._lock:
                self._baseline_cross = cross
                self._baseline_hud = hud
                self._cum_pitch_counts = 0.0
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="closed-loop-sampler", daemon=True)
            self._thread.start()
        except Exception as ex:
            self._log(f"closed-loop start failed: {ex}")

    def end_spray(self):
        """Stop sampling, return the residual pitch in mouse-counts (positive = view ended HIGH / counter under-pulled)."""
        if not self.enabled or self._thread is None:
            return 0.0
        self._stop.set()
        self._thread.join(0.5)
        self._thread = None
        with self._lock:
            residual = self._cum_pitch_counts * self.gain
            self._cum_pitch_counts = 0.0
            self._baseline_cross = None
            self._baseline_hud = None
        return residual

    def _grab_gray(self, sct, rect, np):
        """Capture rect -> 2D grayscale ndarray."""
        x, y, w, h = rect
        im = sct.grab({"left": x, "top": y, "width": w, "height": h})
        arr = np.frombuffer(im.rgb, dtype=np.uint8).reshape((im.height, im.width, 3))
        return arr.mean(axis=2)

    def _measure_offset(self, baseline, live, np):
        """Vertical pixel offset of `live` vs `baseline` via 1-D cross-correlation of mean rows.
        Positive offset means the view has moved DOWN since baseline (scene shifted up on screen)."""
        base_rows = baseline.mean(axis=1)
        live_rows = live.mean(axis=1)
        n = len(base_rows)
        best_off, best_score = 0, -1e18
        search = min(10, n // 2)
        for off in range(-search, search + 1):
            if off >= 0:
                a = base_rows[:n - off]
                b = live_rows[off:]
            else:
                a = base_rows[-off:]
                b = live_rows[:n + off]
            score = -float(((a - b) ** 2).mean())            # negative SSE; highest = best match
            if score > best_score:
                best_score = score
                best_off = off
        return best_off

    def _loop(self):
        np, mss_mod = _lazy()
        if np is None:
            return
        try:
            with mss_mod.mss() as sct:
                while not self._stop.is_set():
                    time.sleep(_SAMPLE_INTERVAL)
                    if self._baseline_cross is None:
                        continue
                    try:
                        live_cross = self._grab_gray(sct, self._cross_rect, np)
                        live_hud = self._grab_gray(sct, self._hud_rect, np)
                    except Exception:
                        continue
                    with self._lock:
                        base_c = self._baseline_cross
                        base_h = self._baseline_hud
                    hud_drift = self._measure_offset(base_h, live_hud, np)
                    if abs(hud_drift) > 2:
                        # HUD moved - we're probably measuring motion blur or a scene cut, skip this frame.
                        continue
                    cross_drift = self._measure_offset(base_c, live_cross, np)
                    # Convert pixel offset to mouse-count drift.  One pixel of camera pitch == one mouse count
                    # if sensitivity * dpi lines up with Siege's pitch-per-count.  We use the ratio deg/pixel
                    # from FOV: fov_v=85deg over `screen_h` pixels -> deg per pixel ~ 85 / screen_h.  Convert
                    # that to counts via deg_per_count_y.
                    deg_per_px = 85.0 / self._baseline_cross.shape[0] / 10.0  # screen tall pixels -> / 10 for strip
                    drift_deg = cross_drift * deg_per_px
                    drift_counts = drift_deg / max(self._deg_per_count_y, 1e-6)
                    with self._lock:
                        self._cum_pitch_counts += drift_counts
        except Exception as ex:
            self._log(f"closed-loop sampler died: {ex}")


_cl = ClosedLoop()


def closedloop():
    return _cl
