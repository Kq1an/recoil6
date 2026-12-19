"""Auto-tune ONE weapon for (almost) zero climb: the bot sprays it with the counter off and at two strengths, measures
where the view ends up, and saves the exact strength for that gun into R6 Counter's settings (weapon_gain).
Close R6 Counter first (it would overwrite the settings).  Stand in the Shooting Range facing a detailed wall with
the weapon in hand.  F10 = stop.
    python tools/tune.py "M4"            (weapon name as in the app)"""
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np

import config
import recoil
import vision
from inputs import Input
from counter import engine as E
from counter import model, siege_settings

SETTINGS = Path(os.environ["APPDATA"]) / "R6Counter" / "settings.json"


def path_deg(rec):
    yaw, pit = recoil.solve_angles(rec, recoil.focal_px(config.FOV_VERTICAL_DEG))
    t = rec["t"]
    base = t < rec["t_fire"] - 0.03
    return t, np.degrees(yaw - yaw[base].mean()), np.degrees(pit - pit[base].mean())


def measure(rec):
    """(sideways, up) where the view settled just after release, and the highest climb during the spray."""
    t, y, p = path_deg(rec)
    end = (t >= rec["t_release"] + 0.10) & (t <= rec["t_release"] + 0.25)
    during = (t >= rec["t_fire"]) & (t <= rec["t_release"])
    if end.sum() < 1 or during.sum() < 3:
        raise RuntimeError("not enough frames")
    return float(np.median(y[end])), float(np.median(p[end])), float(np.max(np.abs(p[during])))


def main():
    weapon = sys.argv[1] if len(sys.argv) > 1 else "M4"
    s = json.loads(SETTINGS.read_text(encoding="utf-8"))
    data = model.Data()
    plan = model.make_plan(data, weapon, s.get("attach_pick", {}).get(weapon))
    hold = min(2.3, plan.shots[-1][0] + 0.02) if plan.auto else None
    if not hold:
        print("auto-tune is for full-auto weapons")
        return 1
    v = siege_settings.read()
    sens = siege_settings.compute(v["hip_x"], v["hip_y"], v["ads"], v["msu"], v["ads_mu"])
    eng = E.Engine()
    eng.plans = {"primary": plan, "secondary": None}
    eng.slot, eng.dpc, eng.dpc_hip, eng.lag = "primary", sens["ads"], sens["hip"], 0.002
    eng.ads_only, eng.follow_slots = True, False
    eng.start()
    if not vision.focus_game():
        print("Siege window not found / not in front")
        return 1
    screen, inp = vision.Screen(), Input()
    strengths = [None, 1.30, 1.60, None, 1.30, 1.60]          # None = counter off
    runs = []
    for i, st in enumerate(strengths):
        eng.strength = (0.0, st or 0.0)
        eng.enabled = st is not None
        time.sleep(0.6)
        rec = recoil.record_burst(screen, inp, "hold", hold, ads=True, log=lambda *a: None)
        eng.enabled = False
        x, y, peak = measure(rec)
        runs.append({"strength": st, "right": round(x, 2), "up": round(y, 2), "peak_up": round(peak, 2)})
        print(f"spray {i + 1}: {'off      ' if st is None else f'{st * 100:.0f}% up/dn'}  ended {y:+6.2f} deg up, {x:+6.2f} right   (highest {peak:.1f})")
        inp.key("r")
        inp.sleep(3.2)
    eng.stop()
    off = np.mean([r["up"] for r in runs if r["strength"] is None])
    ks = [(off - r["up"]) / r["strength"] for r in runs if r["strength"]]
    k = float(np.mean(ks))
    best = off / k
    glob = s.get("strength", 100) / 100.0
    gain = best / glob
    s.setdefault("weapon_gain", {})[weapon] = round(gain, 3)
    s["lag_ms"] = 2
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")
    side_off = np.mean([r["right"] for r in runs if r["strength"] is None])
    print(f"\n{weapon}: counter off climbs {off:.1f} deg over {hold:.1f}s.  Best up/down strength = {best * 100:.0f}%")
    print(f"saved: {weapon} tuned x{gain:.2f} on top of your {glob * 100:.0f}% slider  (sideways drift without counter: {side_off:+.1f} deg)")
    (ROOT / "output" / f"tune_{weapon.replace(' ', '_')}.json").write_text(json.dumps(
        {"weapon": weapon, "hold_s": hold, "runs": runs, "off_climb": off, "best_strength": best, "gain": gain}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
