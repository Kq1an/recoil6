"""In-game learning of the exact up/down counter for every full-auto gun (Shooting Range).

For each gun: pick its operator + weapon (same bot steps as the recordings), then spray a FULL magazine 3 times with
the counter ON.  After every spray the view's leftover movement per shot is measured and added to the counter
(iterative learning), so the counter ends up matching the real gun - including where the gun stops climbing
(Siege's vertical limit, ~30 degrees in the recordings) - without guessing.  Sideways is not countered (random).

Result per gun: data/learned/<gun>.json  (vertical counter in degrees per shot, same units R6 Counter uses).
Close R6 Counter first.  F10 = stop.  Resumes where it stopped.
    python tools/learn.py                  every full-auto gun
    python tools/learn.py --only M4        one gun
"""
import argparse
import json
import math
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np

import config
import recoil
from bot import Bot, log
from inputs import Aborted
from vision import norm
from counter import engine as E
from counter import model, siege_settings

LEARNED = ROOT / "data" / "learned"
SPRAYS = 3
KAPPA = 0.8              # how much of the measured leftover is added per spray (below 1 = never overshoots)
MAX_SHOTS = 150          # --max-shots: long magazines drift far sideways and off the wall; learn the start only
GOOD_DEG = 6.0           # a gun counts as learned when the last spray stayed within this many degrees
ONSET = 0.026            # first shot leaves ~26 ms after the trigger (median of the recordings)


def residual_per_shot(rec, n, dt):
    """Leftover view movement (degrees, + = up / right) during each shot interval, with the counter running."""
    yaw, pit = recoil.solve_angles(rec, recoil.focal_px(config.FOV_VERTICAL_DEG))
    t = rec["t"]
    base = t < rec["t_fire"] - 0.03
    pit = np.degrees(pit - pit[base].mean())
    yaw = np.degrees(yaw - yaw[base].mean())
    edges = [rec["t_fire"] + ONSET + (i + 1) * dt - 0.004 for i in range(n)]
    r = np.interp(edges, t, pit)
    ry = np.interp(edges, t, yaw)
    d = np.diff(np.concatenate([[0.0], r]))
    during = (t >= rec["t_fire"]) & (t <= rec["t_release"])
    return d, r, ry, float(np.max(np.abs(pit[during]))) if during.any() else float("nan")


def smooth3(a):
    a = np.asarray(a, float)
    if len(a) < 3:
        return a
    out = a.copy()
    out[1:-1] = (a[:-2] + a[1:-1] + a[2:]) / 3
    return out


class Learner(Bot):
    def __init__(self):
        super().__init__()
        app = json.loads((ROOT / "data" / "app_data.json").read_text(encoding="utf-8"))
        self.app = app["weapons"]
        self.rec = json.loads((ROOT / "data" / "recoil.json").read_text(encoding="utf-8"))["weapons"]
        raw = json.loads((ROOT / "output" / "recoil_data.json").read_text(encoding="utf-8"))
        self.mags = {v.get("weapon"): v.get("magazine_read") for v in raw.values()}
        v = siege_settings.read()
        self.sens = siege_settings.compute(v["hip_x"], v["hip_y"], v["ads"], v["msu"], v["ads_mu"])
        self.eng = E.Engine()
        self.eng.dpc, self.eng.dpc_hip, self.eng.lag = self.sens["ads"], self.sens["hip"], 0.020
        self.eng.ads_only, self.eng.follow_slots, self.eng.strength = True, False, (0.0, 1.0)
        self.eng.start()

    def first_guess(self, w, n, dt):
        """Recorded climb x1.35 (the M4 test), stopping where the recording stops climbing."""
        p = self.rec[w]["pattern"]
        ky = [s["ky"] for s in p]
        m = sorted(ky[:max(4, len(ky) // 2)])[len(ky[:max(4, len(ky) // 2)]) // 2]
        end = len(ky)
        while end > 4 and ky[end - 1] < 0.35 * m:
            end -= 1
        F = recoil.focal_px(config.FOV_VERTICAL_DEG)
        c, cum = [], 0.0
        for i in range(n):
            if i < end:
                a0 = math.degrees(math.atan(cum / F))
                cum += ky[i]
                c.append((math.degrees(math.atan(cum / F)) - a0) * 1.35)
            else:
                c.append(0.0)
        return np.array(c)

    def spray(self, slot, plan_c, dt, hold):
        plan = model.Plan("learn", True, [(i * dt, 0.0, float(c)) for i, c in enumerate(plan_c)], dt)
        self.eng.plans = {"primary": None, "secondary": None, slot: plan}
        self.eng.slot = slot
        self.eng.enabled = True
        try:
            return recoil.record_burst(self.screen, self.inp, "hold", hold, ads=True, log=log)
        finally:
            self.eng.enabled = False

    def learn_weapon(self, op, w, slot_hint, fresh):
        slot = self.equip(slot_hint, w, expected=op["primaries"] + op["secondaries"])
        pat = self.rec[w]["pattern"]
        dts = [b["t"] - a["t"] for a, b in zip(pat, pat[1:]) if b["t"] > a["t"]]
        dt = float(np.median(dts)) if dts else 60.0 / (self.rec[w]["rpm_measured"] or self.rec[w]["rpm_sheet"])
        n = min(int(self._mag_menu or self.mags.get(w) or len(pat)), MAX_SHOTS)
        hold = min(n * dt + 0.08, config.MAX_BURST_S)
        c = self.first_guess(w, n, dt)
        hist = []
        for k in range(SPRAYS):
            self.respawn()
            self.wait_state(("world",), config.T_RESPAWN_WAIT)
            self.inp.sleep(config.T_AFTER_SPAWN)
            self.countdown(config.T_OPERATOR_SWAP_WAIT if (fresh and k == 0) else config.T_BETWEEN_WEAPONS, "settle")
            self.inp.press(config.SLOT_BINDING[slot])
            self.inp.sleep(config.T_EQUIP)
            rec = self.spray(slot, c, dt, hold)
            d, r, ry, peak = residual_per_shot(rec, n, dt)
            hist.append({"spray": k + 1, "end_up_deg": round(float(r[-1]), 2), "max_off_deg": round(peak, 2),
                         "end_side_deg": round(float(ry[-1]), 2)})
            log(f"  {w} spray {k + 1}/{SPRAYS}: view ended {r[-1]:+.2f} deg up (furthest {peak:.2f}), sideways {ry[-1]:+.1f}")
            c = np.clip(c + KAPPA * smooth3(d), -0.5, 6.0)
            if k < SPRAYS - 1:
                self.back_to_loadout()
        out = {"weapon": w, "operator": op["name"], "slot": slot, "dt": round(dt, 4), "shots": n,
               "counter_pitch_deg": [round(float(v), 4) for v in c], "sprays": hist,
               "ads_deg_per_count": self.sens["ads"], "learned_at": time.strftime("%Y-%m-%d %H:%M")}
        LEARNED.mkdir(parents=True, exist_ok=True)
        (LEARNED / f"{norm(w)}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
        return out

    def run_all(self, only=None, redo_bad=False):
        guns = [w for w, v in self.rec.items() if v["fire_type"] == "Full auto" and v["usable"] != "unreliable"]
        if only:
            guns = [w for w in guns if norm(w) == norm(only)]

        def bad(w):
            f = LEARNED / f"{norm(w)}.json"
            if not f.exists():
                return True
            return redo_bad and json.loads(f.read_text(encoding="utf-8"))["sprays"][-1]["max_off_deg"] > GOOD_DEG
        todo = [w for w in guns if bad(w) or only]
        by_op = {}
        for w in todo:
            by_op.setdefault(self.rec[w]["tested_on"], []).append(w)
        log(f"learning {len(todo)} full-auto guns on {len(by_op)} operators ({len(guns) - len(todo)} already done)")
        for op_name, ws in by_op.items():
            op = next((o for o in self.ops if norm(o["name"]) == norm(op_name)), None)
            if not op:
                log(f"SKIPPED {op_name}: not in the checklist")
                continue
            try:
                self.select_operator(op)
            except Aborted:
                raise
            except Exception as e:
                log(f"SKIPPED operator {op_name}: {e}")
                continue
            for i, w in enumerate(ws):
                try:
                    slot_hint = "secondary" if w in op["secondaries"] else "primary"
                    self.learn_weapon(op, w, slot_hint, fresh=(i == 0))
                except Aborted:
                    raise
                except Exception as e:
                    log(f"  FAILED {w}: {e}")
                    traceback.print_exc()
                if i < len(ws) - 1:
                    self.back_to_loadout()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--redo-bad", action="store_true", help="re-learn guns whose last spray drifted more than 6 deg")
    ap.add_argument("--max-shots", type=int, default=150)
    ap.add_argument("--sprays", type=int, default=3)
    a = ap.parse_args()
    global MAX_SHOTS, SPRAYS
    MAX_SHOTS, SPRAYS = a.max_shots, a.sprays
    b = Learner()
    try:
        b.run_all(a.only, a.redo_bad)
    except Aborted as e:
        log(f"stopped: {e}")
    finally:
        b.eng.stop()
        b.inp.release_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
