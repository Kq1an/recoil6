"""Measures what the counter REALLY does in game: the bot fires the same weapon with the counter OFF and ON and
tracks the view (same method as the recordings).  Prints, per axis, how much stronger/weaker the counter must be,
and whether an axis is flipped.   F10 = stop.
    python tools/counter_check.py [weapon] [seconds]      (stand in the Shooting Range, facing a detailed wall)"""
import json
import math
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


def net_view(rec):
    """Degrees the view moved (right, up) from the still baseline to the moment the trigger was released."""
    yaw, pit = recoil.solve_angles(rec, recoil.focal_px(config.FOV_VERTICAL_DEG))
    t = rec["t"]
    base = t < rec["t_fire"] - 0.03
    end = (t >= rec["t_release"] - 0.05) & (t <= rec["t_release"] + 0.02)
    if base.sum() < 3 or end.sum() < 1:
        raise RuntimeError("not enough frames to measure")
    dx = math.degrees(float(np.median(yaw[end]) - np.mean(yaw[base])))
    dy = math.degrees(float(np.median(pit[end]) - np.mean(pit[base])))
    return dx, dy


def main():
    weapon = sys.argv[1] if len(sys.argv) > 1 else "M4"
    hold = float(sys.argv[2]) if len(sys.argv) > 2 else 1.4
    s_up = float(sys.argv[3]) / 100 if len(sys.argv) > 3 else 1.0          # up/down strength to test (percent)
    s_side = float(sys.argv[4]) / 100 if len(sys.argv) > 4 else 0.0        # recorded sideways (app default 0)
    data = model.Data()
    plan = model.make_plan(data, weapon, None)
    plan.side_bias = float(data.weapons[weapon].get("side_default", 0.0))   # exactly what the app does by default
    v = siege_settings.read()
    sens = siege_settings.compute(v["hip_x"], v["hip_y"], v["ads"], v["msu"], v["ads_mu"])
    eng = E.Engine()
    eng.plans = {"primary": plan, "secondary": None}
    eng.slot, eng.dpc, eng.dpc_hip, eng.lag = "primary", sens["ads"], sens["hip"], 0.020
    eng.strength, eng.ads_only, eng.follow_slots = (s_side, s_up), True, False
    eng.start()
    if not vision.focus_game():
        print("Siege window not found / not in front")
        return 1
    screen, inp = vision.Screen(), Input()
    inp.guard = lambda: None
    # the expected kick over the same time, from the recording
    exp = [(t, y, p) for t, y, p in plan.shots if t <= hold]
    exp_dx, exp_dy = sum(s[1] for s in exp), sum(s[2] for s in exp)
    runs = []
    for i, on in enumerate((False, True, False, True)):
        eng.enabled = on
        time.sleep(0.6)
        rec = recoil.record_burst(screen, inp, "hold", hold, ads=True, log=lambda *a: None)
        eng.enabled = False
        dx, dy = net_view(rec)
        runs.append({"counter": on, "view_right_deg": round(dx, 3), "view_up_deg": round(dy, 3)})
        print(f"run {i + 1}: counter {'ON ' if on else 'OFF'}  view moved {dx:+.2f} deg right, {dy:+.2f} deg up")
        inp.key("r")                     # reload for the next burst
        inp.sleep(3.2)
    eng.stop()
    off = [r for r in runs if not r["counter"]]
    on = [r for r in runs if r["counter"]]
    ox = np.mean([r["view_right_deg"] for r in off]); oy = np.mean([r["view_up_deg"] for r in off])
    nx = np.mean([r["view_right_deg"] for r in on]); ny = np.mean([r["view_up_deg"] for r in on])
    # counter effect = on - off; the ideal effect is -off.  needed multiplier = -off / effect
    fx = -ox / (nx - ox) * s_side if abs(nx - ox) > 1e-6 else float("nan")
    fy = -oy / (ny - oy) * s_up if abs(ny - oy) > 1e-6 else float("nan")
    out = {"weapon": weapon, "hold_s": hold, "expected_from_recording": {"right": round(exp_dx, 2), "up": round(exp_dy, 2)},
           "runs": runs, "needed_strength_multiplier": {"sideways": round(fx, 3), "up_down": round(fy, 3)},
           "ads_deg_per_count": sens["ads"]}
    (ROOT / "output" / "counter_check.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"\nrecording says {exp_dx:+.2f} right / {exp_dy:+.2f} up over {hold}s;  counter OFF measured {ox:+.2f} / {oy:+.2f}")
    print(f"tested at {s_up * 100:.0f}% up/down, {s_side * 100:.0f}% sideways; best would be about {fy * 100:.0f}% up/down, {fx * 100:.0f}% sideways")
    return 0


if __name__ == "__main__":
    sys.exit(main())
