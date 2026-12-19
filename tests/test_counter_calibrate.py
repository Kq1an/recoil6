"""Offline check of the sensitivity setup: a simulated camera with a KNOWN degrees-per-count is measured by the setup code."""
import math
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from counter import calibrate, vision_lite as V


class Sim:
    def __init__(self, dpc_x, dpc_y, seed=3):
        rng = np.random.default_rng(seed)
        tex = np.zeros((1024, 2048), np.float32)
        for scale, amp in ((2, 60), (4, 70), (8, 60), (16, 50), (40, 40)):
            n = rng.random((max(2, 1024 // scale), max(2, 2048 // scale))).astype(np.float32)
            tex += amp * cv2.resize(n, (2048, 1024), interpolation=cv2.INTER_CUBIC)
        self.tex = cv2.normalize(tex, None, 20, 235, cv2.NORM_MINMAX)
        self.dpc = (dpc_x, dpc_y)
        self.yaw = self.pitch = 0.0
        self.t = 0.0
        f = V.FOCAL_PX
        ys, xs = np.mgrid[V.BAND_Y0:V.BAND_Y1, 0:V.REF_W].astype(np.float32)
        self.cx, self.cy = xs - V.REF_W / 2, V.REF_H / 2 - ys
        self.f = f

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def move(self, dx, dy):
        self.yaw += math.radians(dx * self.dpc[0])
        self.pitch -= math.radians(dy * self.dpc[1])

    def grab(self):
        self.t += 1 / 118
        d = np.stack([self.cx, self.cy, np.full_like(self.cx, self.f)], -1)
        d /= np.linalg.norm(d, axis=-1, keepdims=True)
        cp, sp, cyw, syw = math.cos(self.pitch), math.sin(self.pitch), math.cos(self.yaw), math.sin(self.yaw)
        y1 = d[..., 1] * cp + d[..., 2] * sp
        z1 = -d[..., 1] * sp + d[..., 2] * cp
        x2 = d[..., 0] * cyw + z1 * syw
        z2 = -d[..., 0] * syw + z1 * cyw
        lon, lat = np.arctan2(x2, z2), np.arcsin(np.clip(y1, -1, 1))
        mx = ((lon / (2 * math.pi) + 0.5) * 2048).astype(np.float32)
        my = ((0.5 - lat / math.pi) * 1024).astype(np.float32)
        return cv2.remap(self.tex, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP).astype(np.uint8)


def test_setup_measures_known_sensitivity():
    for dx, dy in ((0.031, 0.031), (0.0165, 0.0165), (0.05, 0.047)):
        sim = Sim(dx, dy)
        r = calibrate.run(sim.grab, sim.move, clock=sim.clock, sleep=sim.sleep)
        ex, ey = abs(r["dpc_x"] - dx) / dx, abs(r["dpc_y"] - dy) / dy
        print(f"true ({dx},{dy}) measured ({r['dpc_x']:.4f},{r['dpc_y']:.4f}) err {ex*100:.1f}% / {ey*100:.1f}% quality {r['quality']}")
        assert ex < 0.04 and ey < 0.04, (dx, dy, r)


if __name__ == "__main__":
    test_setup_measures_known_sensitivity()
    print("ok")
