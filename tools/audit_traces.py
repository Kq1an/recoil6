"""Frame-by-frame look at every recording (output/traces): where the climb stops, how steady it was before that,
and whether tracking was healthy.  python tools/audit_traces.py"""
import csv
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vision import norm


def load_trace(w):
    rows = list(csv.DictReader(open(ROOT / "output" / "traces" / f"{norm(w)}.csv", encoding="utf-8")))
    t = [float(r["t_s"]) for r in rows]
    p = [float(r["pitch_deg"]) for r in rows]
    y = [float(r["yaw_deg"]) for r in rows]
    n = [int(r["tiles_tracked"]) for r in rows]
    q = [float(r["match_quality"]) for r in rows]
    down = [r["trigger"] == "down" for r in rows]
    return t, p, y, n, q, down


def main():
    rec = json.load(open(ROOT / "data" / "recoil.json", encoding="utf-8"))["weapons"]
    print(f"{'gun':18s} {'fire s':>6s} {'max up':>6s} {'@s':>5s} {'rate d/s':>8s} {'plateau':>7s} {'lost%':>5s} {'q_min':>5s}  yaw@max")
    out = {}
    for w, v in rec.items():
        if v["fire_type"] != "Full auto":
            continue
        t, p, y, n, q, down = load_trace(w)
        fire = [i for i, d in enumerate(down) if d]
        if not fire:
            continue
        t_rel = t[fire[-1]]
        pm = max(p)
        i_m = p.index(pm)
        # early rate: slope between 3 and 15 degrees of climb
        i3 = next((i for i in fire if p[i] >= 3), None)
        i15 = next((i for i in fire if p[i] >= 15), None)
        rate = (p[i15] - p[i3]) / (t[i15] - t[i3]) if i3 is not None and i15 is not None and t[i15] > t[i3] else float("nan")
        # plateau: highest pitch reached and how long it stayed within 1 deg of it while still firing
        hold = sum(1 for i in fire if p[i] >= pm - 1.0) / max(1, len(fire))
        lost = 100.0 * sum(1 for i in fire if n[i] < 2) / max(1, len(fire))
        qmin = min(q[i] for i in fire)
        out[w] = {"fire_s": t_rel, "max_up": pm, "t_max": t[i_m], "rate": rate, "plateau_frac": hold, "lost_pct": lost}
        print(f"{w:18s} {t_rel:6.2f} {pm:6.1f} {t[i_m]:5.2f} {rate:8.1f} {hold:7.2f} {lost:5.1f} {qmin:5.2f}  {y[i_m]:+6.1f}")
    json.dump(out, open(ROOT / "output" / "trace_audit.json", "w"), indent=1)


if __name__ == "__main__":
    main()
