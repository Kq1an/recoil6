"""One-click sensitivity setup: while you aim in the Shooting Range the app turns the camera by a known number of mouse
counts (out and back) and measures how many degrees that was.  Result: degrees per mouse count, horizontal + vertical."""
import math
import time

import numpy as np

from . import vision_lite as V

X_COUNTS, Y_COUNTS = 400, 250
PHASES = [("base", 0.6, 0, 0), ("move", 0.8, 1, 0), ("hold", 0.6, 0, 0), ("move", 0.8, -1, 0), ("hold", 0.6, 0, 0),
          ("move", 0.7, 0, 1), ("hold", 0.6, 0, 0), ("move", 0.7, 0, -1), ("hold", 0.6, 0, 0)]


class CalibrationError(Exception):
    pass


def _timeline(x_counts, y_counts):
    """[(t_start, t_end, kind, cum_x_at_start, cum_y_at_start, dx, dy)]"""
    out, t, cx, cy = [], 0.0, 0, 0
    for kind, dur, ux, uy in PHASES:
        out.append((t, t + dur, kind, cx, cy, ux * x_counts, uy * y_counts))
        t += dur
        cx += ux * x_counts
        cy += uy * y_counts
    return out, t


def _ease(p):
    return p * p * (3 - 2 * p)


def run(grab_band, send_move, progress=lambda s: None, should_abort=lambda: False, clock=time.perf_counter,
        sleep=time.sleep, x_counts=X_COUNTS, y_counts=Y_COUNTS):
    """grab_band() -> grayscale band (rows 96..288, 1920 wide).  send_move(dx, dy) -> sends relative mouse counts.
    Returns dict(dpc_x, dpc_y, quality, detail)."""
    first = grab_band()
    xs, scores = V.pick_tiles(first)
    if len(xs) < 2 or min(scores) < 8:
        raise CalibrationError("There is not enough detail on screen. Aim at a wall or object with texture, "
                               "not at the sky or a plain surface, then try again.")
    est = V.Estimator(xs, V.BAND_Y1 - V.BAND_Y0)
    tl, total = _timeline(x_counts, y_counts)
    sent_x = sent_y = 0
    t0 = clock()
    marks = []                                    # (phase kind, start, end, counts moved so far at the end of the phase)
    while True:
        if should_abort():
            raise CalibrationError("Stopped.")
        t = clock() - t0
        if t >= total:
            break
        for (a, b, kind, cx, cy, dx, dy) in tl:
            if a <= t < b:
                p = _ease((t - a) / (b - a)) if kind == "move" else 0.0
                tx, ty = cx + dx * p, cy + dy * p
                mx, my = int(round(tx)) - sent_x, int(round(ty)) - sent_y
                if mx or my:
                    send_move(mx, my)
                    sent_x += mx
                    sent_y += my
                break
        est.feed(t, grab_band())
        sleep(0.001)
    # make sure the last counts were sent
    final_x, final_y = tl[-1][3], tl[-1][4]
    if (final_x - sent_x) or (final_y - sent_y):
        send_move(final_x - sent_x, final_y - sent_y)
    rec = est.result()
    if len(rec["t"]) < 40:
        raise CalibrationError("The screen was captured too slowly to measure (fewer than 40 frames). "
                               "Close other programs and try again.")
    yaw, pitch = V.solve_angles(rec)
    t = rec["t"]

    def level(a, b, arr):
        """Camera angle at the end of a still period (frames repeat while nothing moves, so take the last few)."""
        i = int(np.searchsorted(t, b, side="right")) - 1
        if i < 0:
            raise CalibrationError("Not enough captured frames during the measurement.")
        return float(np.median(arr[max(0, i - 2):i + 1]))

    holds = [(a, b) for (a, b, kind, *_r) in tl if kind in ("base", "hold")]
    levels_y = [level(a, b, yaw) for a, b in holds]       # base, after yaw+, after yaw-, after pitch+, after pitch-
    levels_p = [level(a, b, pitch) for a, b in holds]
    # hold levels: [0]=base, [1]=after yaw+, [2]=after yaw-, [3]=after pitch+ (view goes DOWN), [4]=after pitch- (back up)
    out_x, back_x = levels_y[1] - levels_y[0], levels_y[1] - levels_y[2]
    dx_deg = [math.degrees(v) / x_counts for v in (out_x, back_x)]
    dy_deg = [math.degrees(v) / y_counts for v in (-(levels_p[3] - levels_p[2]), levels_p[4] - levels_p[3])]
    dpc_x, dpc_y = float(np.mean(dx_deg)), float(np.mean(dy_deg))
    if dpc_x <= 0 or dpc_y <= 0:
        raise CalibrationError("The view did not turn the way expected (is the game in the aiming view?). Try again.")
    spread = max(abs(dx_deg[0] - dx_deg[1]) / dpc_x, abs(dy_deg[0] - dy_deg[1]) / dpc_y)
    quality = "good" if spread < 0.06 else "ok" if spread < 0.15 else "rough"
    return {"dpc_x": dpc_x, "dpc_y": dpc_y, "quality": quality, "spread": spread,
            "detail": f"{dpc_x:.4f}° per count across, {dpc_y:.4f}° up/down, agreement {100 * (1 - spread):.0f}%"}


# --------------------------------------------------------------------------- live screen capture ---
class ScreenBand:
    def __init__(self):
        import cv2
        import mss
        self.cv2 = cv2
        self.sct = mss.mss()
        self.mon = self.sct.monitors[1]
        self.w, self.h = self.mon["width"], self.mon["height"]

    def __call__(self):
        sy = self.h / V.REF_H
        mon = {"left": self.mon["left"], "top": self.mon["top"] + int(V.BAND_Y0 * sy), "width": self.w,
               "height": int((V.BAND_Y1 - V.BAND_Y0) * sy)}
        a = np.asarray(self.sct.grab(mon))
        g = self.cv2.cvtColor(a, self.cv2.COLOR_BGRA2GRAY)
        if self.w != V.REF_W:
            g = self.cv2.resize(g, (V.REF_W, V.BAND_Y1 - V.BAND_Y0), interpolation=self.cv2.INTER_AREA)
        return g
