"""Offline check of the recording -> counter model against the guns learned in game (data/learned).
Prints, per learned gun, how far the predicted counter drifts from the learned one over the magazine."""
import glob
import json
import math
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_app_data as B

F = 540 / math.tan(math.radians(42.5))


def rec_deg(p):
    out, cy, ay = [], 0.0, 0.0
    for s in p:
        cy += s["ky"]
        ny = math.degrees(math.atan(cy / F))
        out.append(ny - ay)
        ay = ny
    return out


def old_method(w, rec, mags):
    pat, info = B.clean_auto(rec[w]["pattern"], mags.get(w))
    deg = B.extend_degrees(B.to_degrees(pat), info)
    return [s["pitch"] * 1.35 for s in deg]


def main():
    rec = json.load(open(ROOT / "data" / "recoil.json", encoding="utf-8"))["weapons"]
    raw = json.load(open(ROOT / "output" / "recoil_data.json", encoding="utf-8"))
    mags = {v.get("weapon"): v.get("magazine_read") for v in raw.values()}
    L = {}
    for f in glob.glob(str(ROOT / "data" / "learned" / "*.json")):
        d = json.load(open(f, encoding="utf-8"))
        if d["sprays"][-1]["max_off_deg"] <= 6:
            L[d["weapon"]] = d["counter_pitch_deg"]
    for zone in (16, 18, 20, 22):
        for late in (1.0, 1.05, 1.1):
            errs_new, errs_old = [], []
            for w, c in L.items():
                p = B.predict_counter(rec_deg(rec[w]["pattern"]), max(len(c), mags.get(w) or 0), zone=zone, late=late)[:len(c)]
                o = old_method(w, rec, mags)[:len(c)]
                def worst(q):
                    a = b = 0.0
                    m = 0.0
                    for x, y in zip(q, c):
                        a += x
                        b += y
                        m = max(m, abs(a - b))
                    return m
                errs_new.append(worst(p))
                errs_old.append(worst(o))
            print(f"zone {zone:2d} late x{late:.2f}:  new model worst drift median {st.median(errs_new):5.1f} deg, "
                  f"mean {st.mean(errs_new):5.1f}  |  old (x1.35) median {st.median(errs_old):5.1f}, mean {st.mean(errs_old):5.1f}")
    print()
    zone, late = float(sys.argv[1]) if len(sys.argv) > 1 else 20, float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    for w, c in sorted(L.items()):
        sf = B.side_factor(rec[w]["pattern"])
        p = [v * sf for v in B.predict_counter(rec_deg(rec[w]["pattern"]), max(len(c), mags.get(w) or 0), zone=zone, late=late)][:len(c)]
        o = old_method(w, rec, mags)[:len(c)]
        cp = cc = co = 0.0
        mx_new = mx_old = 0.0
        for x, y, z in zip(p, c, o):
            cp += x; cc += y; co += z
            mx_new = max(mx_new, abs(cp - cc)); mx_old = max(mx_old, abs(co - cc))
        print(f"  {w:16s} {len(c):3d} shots   learned total {cc:5.1f}  new {cp:5.1f} (worst drift {mx_new:4.1f})   old {co:5.1f} (worst {mx_old:4.1f})")


if __name__ == "__main__":
    main()
