"""Recoil measurement: capture footage while firing (aiming down sights), convert on-screen scene motion into
true camera rotation (yaw / pitch), then split it into per-shot kicks.

The camera's focal length (i.e. the field of view of whatever sight is up) is ESTIMATED from the footage itself,
so results in pixels at the crosshair are right for every optic without knowing its zoom.

Conventions (all results):
    yaw   : + = view turned RIGHT        pitch : + = view tilted UP
    kick  : how far the view moved because of that shot
    counter = -kick : the correction that brings the view back to where it was (net 0)
    px    : pixels at the crosshair on a 1920x1080 screen (what you would see the scene move)
"""
import csv
import math
import threading
import time

import cv2
import numpy as np

import config
import vision


def focal_px(fov_v_deg):
    return (config.REF_H / 2) / math.tan(math.radians(fov_v_deg) / 2)


def fov_from_focal(f):
    return math.degrees(2 * math.atan((config.REF_H / 2) / f))


# ----------------------------------------------------------- tile choice ---
def pick_tiles(band, tile_w=config.TILE_W):
    """Best textured strip in each horizontal third of the band (left / middle / right).
    Spread-out strips are what lets the camera's field of view be measured. Returns (xs, scores)."""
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


# ------------------------------------------------------------- estimator ---
class Estimator:
    """Feed it band frames (grayscale). Records, for every NEW frame, how far the scene moved inside each strip.

    Each frame is compared with a KEYFRAME (not just the previous frame): sub-pixel shifts between consecutive
    frames are under-estimated by phase correlation, and summing thousands of them would compound the bias. A new
    keyframe is only taken once the scene has moved a few pixels, so errors never accumulate."""

    MIN_RESP = 0.03
    MAX_STEP_PX = 60.0
    KEY_STEP_PX = 7.0

    def __init__(self, xs, band_h, tile_w=config.TILE_W):
        self.xs, self.w, self.h = xs, tile_w, band_h
        self.win = cv2.createHanningWindow((tile_w, band_h), cv2.CV_32F)
        cy = config.BAND_Y0 + band_h / 2.0
        self.uv = [((x + tile_w / 2.0) - config.REF_W / 2.0, config.REF_H / 2.0 - cy) for x in xs]
        n = len(xs)
        self.key = None
        self.keyP = np.zeros((n, 2))
        self.P = np.zeros((n, 2))
        self.last = None
        self.t, self.inc, self.nv, self.resp = [], [], [], []
        self.dups = 0

    def feed(self, t, band):
        tiles = [np.ascontiguousarray(band[:, x:x + self.w]) for x in self.xs]
        n = len(tiles)
        if self.last is None:
            self.last = tiles
            self.key = [a.astype(np.float32) for a in tiles]
            self.t.append(t); self.inc.append(np.zeros((n, 2))); self.nv.append(n); self.resp.append(1.0)
            return
        if all(np.array_equal(a, b) for a, b in zip(self.last, tiles)):
            self.dups += 1                       # display hasn't produced a new frame yet
            return
        self.last = tiles
        cur = [a.astype(np.float32) for a in tiles]
        inc = np.full((n, 2), np.nan)
        Pn = self.P.copy()
        rsum, big, nvalid = 0.0, 0.0, 0
        for i, (a, b) in enumerate(zip(self.key, cur)):
            (dx, dy), resp = cv2.phaseCorrelate(a, b, self.win)
            if resp < self.MIN_RESP or abs(dx) > self.MAX_STEP_PX or abs(dy) > self.MAX_STEP_PX:
                continue
            Pn[i] = self.keyP[i] + (dx, dy)
            inc[i] = Pn[i] - self.P[i]
            rsum += resp; nvalid += 1; big = max(big, abs(dx), abs(dy))
        self.P = Pn
        if nvalid == 0 or big >= self.KEY_STEP_PX:
            self.key, self.keyP = cur, self.P.copy()
        self.t.append(t); self.inc.append(inc); self.nv.append(nvalid); self.resp.append(rsum / nvalid if nvalid else 0.0)

    def result(self):
        return {"t": np.array(self.t), "inc": np.array(self.inc), "nv": np.array(self.nv),
                "resp": np.array(self.resp), "uv": self.uv, "dups": self.dups}


def solve_angles(rec, f):
    """Per-frame scene motion in each strip -> camera yaw/pitch (radians, cumulative)."""
    inc = rec["inc"]                                           # (T, n, 2) px, nan = strip not tracked
    Jinv = np.array([np.linalg.inv(_jac(u, v, f)) for u, v in rec["uv"]])      # (n, 2, 2)
    vec = np.stack([inc[..., 0], -inc[..., 1]], -1)            # screen motion with v pointing up
    sol = np.einsum("nij,tnj->tni", Jinv, np.nan_to_num(vec))
    sol[np.isnan(inc[..., 0])] = np.nan
    with np.errstate(all="ignore"):
        step = np.nanmedian(sol, axis=1)                       # robust across strips
    step = np.nan_to_num(step)
    return np.cumsum(step[:, 0]), np.cumsum(step[:, 1])


def _fit_focal(B, uv):
    """Best focal length for a set of per-frame strip motions B (T x 2n), or None if it hits the search edge."""
    A_cache = {}

    def resid(f):
        if f not in A_cache:
            A = np.vstack([_jac(u, v, f) for u, v in uv])
            A_cache[f] = A @ np.linalg.pinv(A)
        P = A_cache[f]
        return float(((B - B @ P.T) ** 2).sum())
    grid = np.geomspace(300, 6000, 90)
    r = np.array([resid(float(f)) for f in grid])
    k = int(np.argmin(r))
    if k in (0, len(grid) - 1):
        return None
    x = np.log(grid[k - 1:k + 2]); y = r[k - 1:k + 2]
    den = y[0] - 2 * y[1] + y[2]
    if den <= 0:
        return float(grid[k])
    return float(np.exp(x[1] + (x[2] - x[1]) * 0.5 * (y[0] - y[2]) / den))


def estimate_focal(rec, prior_f):
    """Find the focal length (= field of view of the current sight) that best explains how the strips moved relative
    to each other. Returns (f, trusted); trusted = first half and second half of the burst agree within 6%."""
    inc = rec["inc"]
    full = ~np.isnan(inc).any(axis=(1, 2))
    if inc.shape[1] < 2 or full.sum() < 20:
        return prior_f, False
    B = np.concatenate([inc[full][..., 0:1], -inc[full][..., 1:2]], -1).reshape(int(full.sum()), -1)
    B = B[np.linalg.norm(B, axis=1) > 0.15]
    if len(B) < 20:
        return prior_f, False
    f = _fit_focal(B, rec["uv"])
    if f is None:
        return prior_f, False
    h = len(B) // 2
    f1, f2 = _fit_focal(B[:h], rec["uv"]), _fit_focal(B[h:], rec["uv"])
    trusted = f1 is not None and f2 is not None and abs(f1 - f) / f < 0.06 and abs(f2 - f) / f < 0.06
    return f, bool(trusted)


# ----------------------------------------------------------- trigger/IO ---
class Trigger:
    """hold = hold the button (full auto). spam = click as fast as possible (semi/pump/bolt/revolver)."""

    def __init__(self, inp, mode):
        self.inp, self.mode = inp, mode
        self._stop = threading.Event()
        self._th = None

    def start(self):
        if self.mode == "hold":
            self.inp.mouse_down()
            return
        self._stop.clear()

        def spam():
            while not self._stop.is_set():
                self.inp.mouse_down()
                time.sleep(0.004)
                self.inp.mouse_up()
                time.sleep(0.004)
        self._th = threading.Thread(target=spam, daemon=True)
        self._th.start()

    def stop(self):
        if self.mode == "hold":
            self.inp.mouse_up()
        else:
            self._stop.set()
            if self._th:
                self._th.join(1.0)
            self.inp.mouse_up()


def record_burst(screen, inp, mode, hold_s, ads=True, log=print):
    """Hold ADS, capture a still baseline, fire, release, keep capturing. Capture ALWAYS runs before the first
    shot, and the trigger is only pulled once enough baseline frames exist."""
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass
    y0, y1 = config.BAND_Y0, config.BAND_Y1
    try:
        if ads:
            inp.right_down()
            inp.sleep(config.T_ADS_SETTLE)                 # zoom-in animation must be finished before the baseline
        first = screen.grab_band_gray(y0, y1)
        xs, scores = pick_tiles(first)
        if len(xs) < 2 or min(scores) < 8:
            raise RuntimeError(f"not enough detail on screen to measure (texture scores {[round(s) for s in scores]})")
        est = Estimator(xs, y1 - y0)
        trig = Trigger(inp, mode)
        t0 = time.perf_counter()
        t_fire = t_rel = None
        frames = 0
        while True:
            inp.check_abort()
            if not vision.game_in_front():
                raise RuntimeError("Siege lost focus during the burst")
            t = time.perf_counter() - t0
            if t_fire is None and t >= config.BASELINE_S and frames >= config.MIN_BASELINE_FRAMES:
                trig.start()
                t_fire = t
            if t_fire is None and t > config.BASELINE_S + 2.0:
                raise RuntimeError("screen capture too slow to record a baseline - not firing")
            if t_fire is not None and t_rel is None and t >= t_fire + hold_s:
                trig.stop()
                t_rel = t
            if t_rel is not None and t >= t_rel + config.TAIL_S:
                break
            est.feed(t, screen.grab_band_gray(y0, y1))
            frames += 1
    finally:
        try:
            trig.stop()
        except Exception:
            pass
        if ads:
            inp.right_up()
        inp.release_all()
    out = est.result()
    out.update({"t_fire": t_fire, "t_release": t_rel, "xs": xs, "frames": frames,
                "unique": len(out["t"]), "unique_fps": len(out["t"]) / max(float(out["t"][-1] - out["t"][0]), 1e-6)})
    return out


# --------------------------------------------------------------- analysis ---
def _smooth(a, k=3):
    if k <= 1 or len(a) < k:
        return a
    return np.convolve(a, np.ones(k) / k, mode="same")


def _peaks(speed, t, thr, min_dt):
    idx = []
    for i in range(1, len(speed) - 1):
        if speed[i] >= thr and speed[i] >= speed[i - 1] and speed[i] > speed[i + 1]:
            if idx and t[i] - t[idx[-1]] < min_dt:
                if speed[i] > speed[idx[-1]]:
                    idx[-1] = i
                continue
            idx.append(i)
    return idx


def analyse(rec, rpm, n_shots, prior_fov_v_deg=None, mode="hold", n_guess=False):
    """Turn raw footage into per-shot results. Adds arrays _t/_yaw/_pitch (radians) for the trace file."""
    prior_f = focal_px(prior_fov_v_deg or config.FOV_VERTICAL_DEG)
    f_fit, trusted = estimate_focal(rec, prior_f)      # diagnostic only: the fit proved unreliable on real footage
    f = prior_f                                        # Siege does not zoom the world outside the sight when aiming
    yaw, pit = solve_angles(rec, f)
    t = rec["t"]
    base = t < rec["t_fire"] - 0.03
    yaw = yaw - yaw[base].mean()
    pit = pit - pit[base].mean()
    noise = max(float(yaw[base].std()), float(pit[base].std()), 2e-5)
    dev = np.hypot(yaw, pit)
    thr = max(6 * noise, math.radians(0.012))
    if float(dev[base].max()) > max(math.radians(0.06), 12 * noise):
        return {"status": "moving_before_fire",
                "note": "the view was drifting before the first shot - re-run this weapon"}
    post = np.where(t >= rec["t_fire"] - 0.01)[0]
    hit = [i for i in post if dev[i] > thr]
    if not hit:
        return {"status": "no_movement", "note": "view never moved - did the gun fire?"}
    i = hit[0]
    dt_med = float(np.median(np.diff(t)))
    if i > 0 and dev[i] > dev[i - 1]:
        t_on = float(t[i - 1] + (t[i] - t[i - 1]) * (thr - dev[i - 1]) / max(dev[i] - dev[i - 1], 1e-12))
        t_on = max(t_on, float(t[i]) - 2.0 * dt_med)        # a gap of identical frames must not drag the onset back
    else:
        t_on = float(t[i])

    period = 60.0 / rpm if rpm else None
    magazine_ran_dry_after = None
    if mode == "hold" and period and n_guess:
        # Held trigger + magazine empties -> the camera starts recovering while the button is still down.
        w = np.where((t >= t_on) & (t <= rec["t_release"]))[0]
        if len(w) > 5:
            i_pk = w[int(np.argmax(pit[w]))]
            t_pk, rise = float(t[i_pk]), float(pit[i_pk])
            fall = rise - float(pit[w[-1]])
            if rec["t_release"] - t_pk > 3 * period and rise > 0 and fall > 0.4 * rise:
                # real dry-fire = smooth recovery: after the peak the view almost never moves UP any more, whereas a
                # recoil pattern that merely curves back down still kicks upward on every shot
                pv = np.gradient(pit, t)
                firing = (t >= t_on) & (t <= t_pk)
                a = (t >= t_pk + 3 * period) & (t <= rec["t_release"])
                scale = float(np.percentile(np.abs(pv[firing]), 75)) if np.any(firing) else 0.0
                if np.any(a) and scale > 0 and float(np.mean(pv[a] > 0.25 * scale)) < 0.15:
                    magazine_ran_dry_after = int((t_pk - t_on) / period) + 1
                    n_shots = min(n_shots, magazine_ran_dry_after)
    vy, vx = np.gradient(pit, t), np.gradient(yaw, t)
    speed = _smooth(np.hypot(vx, vy), 3)
    win_ = (t >= t_on - 0.02) & (t <= rec["t_release"] + 0.1)
    ref_speed = float(np.percentile(speed[win_], 90)) if np.any(win_) else float(speed.max())
    pk_thr = max(8 * float(np.std(np.hypot(vx, vy)[base])), 0.30 * ref_speed)
    pk = _peaks(speed, t, pk_thr, 0.55 * period if period else 0.15)
    pk_t = [float(t[p]) for p in pk if t_on - 0.05 <= t[p] <= rec["t_release"] + 0.12]

    source = "rpm_grid"
    ramp = min(max((pk_t[0] - t_on) if pk_t else 0.015, 0.0), 0.05)
    if period is None or (n_guess and mode != "hold" and n_shots >= 3 and 1 <= len(pk_t) < 0.9 * n_shots):
        # unknown RPM, or far fewer kicks than planned (magazine was smaller than assumed): trust the real kicks
        centers = pk_t[:n_shots]
        source = "peaks"
    else:
        centers = [t_on + ramp + k * period for k in range(n_shots)]
        if n_shots >= 3 and len(pk_t) >= max(3, int(0.7 * n_shots)):
            ref0 = pk_t[0] if abs(pk_t[0] - centers[0]) < 0.12 else centers[0]
            centers = [ref0 + k * period for k in range(n_shots)]
            idx = [int(round((p - ref0) / period)) for p in pk_t]
            pairs = {}
            for i_, p in zip(idx, pk_t):
                if 0 <= i_ < n_shots and (i_ not in pairs or abs(p - centers[i_]) < abs(pairs[i_] - centers[i_])):
                    pairs[i_] = p
            if len(pairs) >= max(3, int(0.7 * n_shots)):
                ks = np.array(sorted(pairs))
                ts = np.array([pairs[k] for k in ks])
                P, a = np.polyfit(ks, ts, 1)
                if abs(P - period) / period < 0.08:
                    centers = [float(a + k * P) for k in range(n_shots)]
                    source = "peaks_fit"
    n = len(centers)
    if n == 0:
        return {"status": "no_shots_found", "note": "no kicks detected"}
    rpm_meas = 60.0 / float(np.median(np.diff(centers))) if n >= 3 else None
    t_end = float(t[-1])

    def at(tq):
        tq = min(max(tq, t[0]), t_end)
        return float(np.interp(tq, t, yaw)), float(np.interp(tq, t, pit))

    def px(a):
        return f * math.tan(a)

    pp = period or (float(np.median(np.diff(centers))) if n >= 2 else 0.5)
    slow = pp > 0.20
    shots = []
    if slow:
        # per-shot kick = movement from just before the shot to ~0.14 s after it; total = sum of kicks
        cy_ = cp_ = 0.0
        windows = []
        for c in centers:
            p0_ = at(c - 0.03)
            ts_ = np.linspace(c - 0.01, c + 0.14, 16)
            ex = [(at(x)[1] - p0_[1], x) for x in ts_]
            xk = max(ex, key=lambda e: e[0])[1]        # moment of the highest point of the kick
            windows.append((p0_, at(xk)))
    else:
        bounds = [max(centers[0] - 0.5 * pp, rec["t_fire"] - 0.02)]
        bounds += [0.5 * (centers[k] + centers[k + 1]) for k in range(n - 1)]
        bounds.append(centers[-1] + min(0.5 * pp, 0.30))
        zero = at(bounds[0])
        windows = [(at(bounds[k]), at(bounds[k + 1])) for k in range(n)]
    for k in range(n):
        p0, p1 = windows[k]
        ky, kp = p1[0] - p0[0], p1[1] - p0[1]
        if slow:
            cy_ += ky
            cp_ += kp
        else:
            cy_, cp_ = p1[0] - zero[0], p1[1] - zero[1]
        kx_px, ky_px = px(p1[0]) - px(p0[0]), px(p1[1]) - px(p0[1])
        shots.append({
            "n": k + 1, "t_s": round(centers[k] - t_on, 4),
            "kick_x_px": round(kx_px, 3), "kick_y_px": round(ky_px, 3),
            "counter_x_px": round(-kx_px, 3), "counter_y_px": round(-ky_px, 3),
            "total_x_px": round(px(cy_), 3), "total_y_px": round(px(cp_), 3),
            "kick_yaw_deg": round(math.degrees(ky), 5), "kick_pitch_deg": round(math.degrees(kp), 5),
            "counter_yaw_deg": round(-math.degrees(ky), 5), "counter_pitch_deg": round(-math.degrees(kp), 5),
            "total_yaw_deg": round(math.degrees(cy_), 5), "total_pitch_deg": round(math.degrees(cp_), 5),
        })
    last = shots[-1]
    status = "ok" if rec["unique_fps"] >= config.MIN_UNIQUE_FPS else "low_fps"
    return {
        "status": status, "shot_time_source": source, "shots_planned": n_shots, "shots_measured": n,
        "kick_window": "peak of each kick within 0.14 s" if slow else "full shot-to-shot",
        "kicks_detected": len(pk_t), "magazine_ran_dry_after_shots": magazine_ran_dry_after, "rpm_measured": round(rpm_meas, 1) if rpm_meas else None,
        "focal_px": round(f, 1), "fov_vertical_deg": round(fov_from_focal(f), 2),
        "fov_vertical_deg_fit_diagnostic": round(fov_from_focal(f_fit), 1),
        "onset_latency_s": round(t_on - rec["t_fire"], 4), "noise_deg": round(math.degrees(noise), 5),
        "unique_fps": round(rec["unique_fps"], 1), "duplicate_frames": int(rec["dups"]),
        "total_x_px": last["total_x_px"], "total_y_px": last["total_y_px"],
        "total_counter_x_px": -last["total_x_px"], "total_counter_y_px": -last["total_y_px"],
        "total_yaw_deg": last["total_yaw_deg"], "total_pitch_deg": last["total_pitch_deg"],
        "total_counter_yaw_deg": -last["total_yaw_deg"], "total_counter_pitch_deg": -last["total_pitch_deg"],
        "shots": shots,
        "_t": t, "_yaw": yaw, "_pitch": pit, "_f": f,
    }


def save_trace(rec, res, path):
    f, t, yaw, pit = res["_f"], res["_t"], res["_yaw"], res["_pitch"]
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_s", "x_px", "y_px", "yaw_deg", "pitch_deg", "tiles_tracked", "match_quality", "trigger"])
        for k in range(len(t)):
            trig = "down" if rec["t_fire"] <= t[k] < rec["t_release"] else "up"
            w.writerow([round(t[k] - rec["t_fire"], 5), round(f * math.tan(yaw[k]), 3), round(f * math.tan(pit[k]), 3),
                        round(math.degrees(yaw[k]), 5), round(math.degrees(pit[k]), 5), int(rec["nv"][k]),
                        round(float(rec["resp"][k]), 3), trig])
