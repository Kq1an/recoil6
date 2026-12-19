"""Synthetic footage: a pinhole camera looking at a textured wall, with a KNOWN recoil path.
Used to prove the estimator recovers true yaw/pitch."""
import math
import numpy as np
import cv2

import config
import recoil


def make_wall(seed=1, size=7000):
    rng = np.random.default_rng(seed)
    a = rng.random((size // 4, size // 4)).astype(np.float32)
    b = rng.random((size // 16, size // 16)).astype(np.float32)
    w = cv2.resize(a, (size, size)) * 0.5 + cv2.resize(b, (size, size)) * 0.5
    w += rng.random((size, size)).astype(np.float32) * 0.2
    return (255 * (w - w.min()) / (w.max() - w.min())).astype(np.uint8)


class Camera:
    def __init__(self, wall, fov_v):
        self.wall = wall
        self.f = recoil.focal_px(fov_v)
        h = config.BAND_Y1 - config.BAND_Y0
        uu, vv = np.meshgrid(np.arange(config.REF_W) - config.REF_W / 2 + 0.5,
                             config.REF_H / 2 - (np.arange(config.BAND_Y0, config.BAND_Y1) + 0.5))
        self.d = np.stack([uu, vv, np.full_like(uu, self.f)], -1).astype(np.float64)
        self.cx = wall.shape[1] / 2
        self.cy = wall.shape[0] / 2

    def render(self, yaw, pitch):
        cy_, sy_, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
        Rx = np.array([[1, 0, 0], [0, cp, sp], [0, -sp, cp]])      # pitch up: forward tips toward +y
        Ry = np.array([[cy_, 0, sy_], [0, 1, 0], [-sy_, 0, cy_]])  # yaw right: forward tips toward +x
        w = self.d @ (Ry @ Rx).T
        mx = (self.cx + self.f * w[..., 0] / w[..., 2]).astype(np.float32)
        my = (self.cy - self.f * w[..., 1] / w[..., 2]).astype(np.float32)
        return cv2.remap(self.wall, mx, my, cv2.INTER_LINEAR)


def kick_path(n_shots, rpm, kicks_deg, fps, t_fire, t_total, settle=0.025):
    """Camera yaw/pitch (rad) over time: each shot adds its kick with a smooth rise over `settle` seconds."""
    period = 60.0 / rpm
    times = np.arange(0, t_total, 1.0 / fps)
    yaw = np.zeros_like(times)
    pit = np.zeros_like(times)
    for k in range(n_shots):
        ts = t_fire + k * period
        ramp = np.clip((times - ts) / settle, 0, 1)
        ramp = ramp * ramp * (3 - 2 * ramp)
        yaw += math.radians(kicks_deg[k][0]) * ramp
        pit += math.radians(kicks_deg[k][1]) * ramp
    return times, yaw, pit
