"""Strip tracking used by the sensitivity setup (same method as the recoil bot, so the degrees match the sheet):
follow three textured strips above the gun, turn their on-screen motion into camera yaw/pitch (radians)."""
import math

import cv2
import numpy as np

REF_W, REF_H = 1920, 1080
BAND_Y0, BAND_Y1 = 96, 288
TILE_W = 256
FOCAL_PX = (REF_H / 2) / math.tan(math.radians(85.0) / 2)      # the sheet was made with a vertical FOV of 85 degrees


def pick_tiles(band, tile_w=TILE_W):
    W = band.shape[1]
    xs, scores = [], []
    for lo, hi in ((0, W // 3), (W // 3, 2 * W // 3), (2 * W // 3, W)):
        best = None
        for x in range(lo, min(hi - 1, W - tile_w) + 1, 32):
            t = band[:, x:x + tile_w]
            m = float(t.mean())
            if m > 238 or m < 8:
                continue
            s = float(cv2.Laplacian(t, cv2.CV_32F).var())
            if best is None or s > best[0]:
                best = (s, x)
        if best:
            scores.append(best[0])
            xs.append(best[1])
    return xs, scores


def _jac(u, v, f):
    return -np.array([[f + u * u / f, u * v / f], [u * v / f, f + v * v / f]])


class Estimator:
    MIN_RESP, MAX_STEP_PX, KEY_STEP_PX = 0.03, 60.0, 7.0

    def __init__(self, xs, band_h, tile_w=TILE_W):
        self.xs, self.w, self.h = xs, tile_w, band_h
        self.win = cv2.createHanningWindow((tile_w, band_h), cv2.CV_32F)
        cy = BAND_Y0 + band_h / 2.0
        self.uv = [((x + tile_w / 2.0) - REF_W / 2.0, REF_H / 2.0 - cy) for x in xs]
        n = len(xs)
        self.key = None
        self.keyP = np.zeros((n, 2))
        self.P = np.zeros((n, 2))
        self.last = None
        self.t, self.inc = [], []

    def feed(self, t, band):
        tiles = [np.ascontiguousarray(band[:, x:x + self.w]) for x in self.xs]
        n = len(tiles)
        if self.last is None:
            self.last = tiles
            self.key = [a.astype(np.float32) for a in tiles]
            self.t.append(t)
            self.inc.append(np.zeros((n, 2)))
            return
        if all(np.array_equal(a, b) for a, b in zip(self.last, tiles)):
            return
        self.last = tiles
        cur = [a.astype(np.float32) for a in tiles]
        inc = np.full((n, 2), np.nan)
        Pn = self.P.copy()
        big, nvalid = 0.0, 0
        for i, (a, b) in enumerate(zip(self.key, cur)):
            (dx, dy), resp = cv2.phaseCorrelate(a, b, self.win)
            if resp < self.MIN_RESP or abs(dx) > self.MAX_STEP_PX or abs(dy) > self.MAX_STEP_PX:
                continue
            Pn[i] = self.keyP[i] + (dx, dy)
            inc[i] = Pn[i] - self.P[i]
            big = max(big, abs(dx), abs(dy))
            nvalid += 1
        self.P = Pn
        if nvalid == 0 or big >= self.KEY_STEP_PX:
            self.key, self.keyP = cur, self.P.copy()
        self.t.append(t)
        self.inc.append(inc)

    def result(self):
        return {"t": np.array(self.t), "inc": np.array(self.inc), "uv": self.uv}


def solve_angles(rec, f=FOCAL_PX):
    """Cumulative camera yaw (+right) and pitch (+up) in radians for every recorded frame."""
    inc = rec["inc"]
    Jinv = np.array([np.linalg.inv(_jac(u, v, f)) for u, v in rec["uv"]])
    vec = np.stack([inc[..., 0], -inc[..., 1]], -1)
    sol = np.einsum("nij,tnj->tni", Jinv, np.nan_to_num(vec))
    sol[np.isnan(inc[..., 0])] = np.nan
    with np.errstate(all="ignore"):
        step = np.nanmedian(sol, axis=1)
    step = np.nan_to_num(step)
    return np.cumsum(step[:, 0]), np.cumsum(step[:, 1])
