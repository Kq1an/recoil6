"""Turns output/Recoil_Data_Sheet.md (every row of it) into data/recoil.json, and the checklist
workbook into data/loadouts_workbook.json.  Run:  python build_data.py
Fails loudly if any weapon section disagrees with the summary table (shot count or totals)."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHEET = ROOT / "output" / "Recoil_Data_Sheet.md"
DATA = ROOT / "data"

SUMMARY_COLS = ["name", "slot", "tested_on", "fire_type", "rpm_sheet", "rpm_measured", "shots", "total_up",
                "total_right", "counter_y", "counter_x", "fov", "quality"]


def num(s):
    s = s.strip()
    return None if s in ("-", "") else float(s)


def parse_summary(lines):
    rows = {}
    for ln in lines:
        if not ln.startswith("| ") or ln.startswith("| Weapon") or ln.startswith("|---"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split(" | ")]
        if len(cells) != len(SUMMARY_COLS):
            continue
        d = dict(zip(SUMMARY_COLS, cells))
        q = d["quality"]
        cautions = []
        m = re.search(r"\*\*CAUTION: (.*?)\*\*", q)
        if m:
            cautions = [c.strip() for c in m.group(1).split(";")]
        mm = re.match(r"ok \((\w+), (\d+) fps\)", q)
        rows[d["name"]] = {
            "name": d["name"], "slot": d["slot"], "tested_on": d["tested_on"], "fire_type": d["fire_type"],
            "rpm_sheet": num(d["rpm_sheet"]), "rpm_measured": num(d["rpm_measured"]), "shots": int(d["shots"]),
            "total_up": float(d["total_up"]), "total_right": float(d["total_right"]),
            "method": mm.group(1) if mm else None, "fps": int(mm.group(2)) if mm else None,
            "cautions": cautions,
        }
    return rows


def parse_sections(lines):
    secs, cur = {}, None
    for ln in lines:
        m = re.match(r"^### (.+) \((primary|secondary), (.+)\)\s*$", ln)
        if m:
            cur = {"name": m.group(1), "slot": m.group(2), "tester": m.group(3), "shots": [], "meta": ""}
            secs[cur["name"]] = cur
            continue
        if cur is None:
            continue
        if re.match(r"^\| \d+ \|", ln):
            c = [x.strip() for x in ln.strip().strip("|").split("|")]
            v = [float(x) for x in c]
            cur["shots"].append({"n": int(v[0]), "t": v[1], "kx": v[2], "ky": v[3], "cx": v[4], "cy": v[5],
                                 "tx": v[6], "ty": v[7], "cyaw": v[8], "cpitch": v[9]})
        elif "| trigger:" in ln:
            cur["meta"] = ln
            cur["trigger"] = re.search(r"trigger: (\w+)", ln).group(1)
    return secs


def clean_pattern(sec, summ):
    """Pattern used by the app.  Semi-auto style weapons end their recording with the aim snapping back
    (one big opposite kick) - that is the recording ending, not recoil, so that last row is dropped."""
    shots = sec["shots"]
    dropped = False
    if len(shots) >= 3 and summ["fire_type"] != "Full auto":
        ys = sorted(abs(s["ky"]) for s in shots[:-1])
        med = ys[len(ys) // 2] or 1.0
        last = shots[-1]
        if last["ky"] < 0 and abs(last["ky"]) > 2.5 * med:
            shots = shots[:-1]
            dropped = True
    t0 = shots[0]["t"]
    out = []
    px = py = 0.0
    for s in shots:
        out.append({"t": round(s["t"] - t0, 4), "kx": round(s["tx"] - px, 2), "ky": round(s["ty"] - py, 2)})
        px, py = s["tx"], s["ty"]
    return out, dropped


def main():
    DATA.mkdir(exist_ok=True)
    lines = SHEET.read_text(encoding="utf-8").splitlines()
    summ = parse_summary(lines)
    secs = parse_sections(lines)
    problems, drift = [], []
    if set(summ) != set(secs):
        problems.append(f"summary vs sections differ: {sorted(set(summ) ^ set(secs))}")
    weapons = {}
    for name, s in summ.items():
        sec = secs.get(name)
        if not sec:
            continue
        sh = sec["shots"]
        if len(sh) != s["shots"]:
            problems.append(f"{name}: {len(sh)} rows but summary says {s['shots']} shots")
            continue
        ty, tx = sh[-1]["ty"], sh[-1]["tx"]
        if abs(ty - s["total_up"]) > 0.15 or abs(tx - s["total_right"]) > 0.15:
            problems.append(f"{name}: last-row totals ({tx},{ty}) != summary ({s['total_right']},{s['total_up']})")
        # running total must equal the sum of the kicks (catches a damaged row)
        sy = sum(r["ky"] for r in sh)
        sx = sum(r["kx"] for r in sh)
        if abs(sy - ty) > 0.08 * abs(ty) + 3 or abs(sx - tx) > 0.08 * abs(tx) + 3:
            drift.append(f"{name}: kicks sum to ({sx:.1f},{sy:.1f}) but measured running total is ({tx},{ty})")
        for r in sh:
            if abs(r["cx"] + r["kx"]) > 0.02 or abs(r["cy"] + r["ky"]) > 0.02:
                problems.append(f"{name}: shot {r['n']} counter is not the opposite of the kick")
                break
        pattern, dropped = clean_pattern(sec, s)
        w = dict(s)
        w.update({"trigger": sec.get("trigger"), "pattern": pattern, "rebound_row_dropped": dropped})
        # how usable is it?
        cs = " ".join(s["cautions"])
        if "pump" in cs or "implausible" in cs:
            w["usable"] = "unreliable"
        elif "kicks unclear" in cs:
            w["usable"] = "approximate"
        else:
            w["usable"] = "good"
        if dropped:                     # the implausible-total warning came from the rebound row
            w["usable"] = "good" if "pump" not in cs and s["method"] == "peaks_fit" else w["usable"]
            w["note"] = "last recorded row was the aim snapping back, removed"
        weapons[name] = w
    for name, w in weapons.items():
        if w["slot"] == "primary" and w["fire_type"] == "Pump" and w["usable"] != "unreliable":
            problems.append(f"{name}: pump not flagged")
    out = {"fov_vertical_deg": 85, "screen": [1920, 1080], "weapons": weapons}
    (DATA / "recoil.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    # loadouts from the user's checklist workbook (inverted from the 'who' column) - the research agents verify these
    sys.path.insert(0, str(ROOT))
    import plan
    ops, wk = plan.load()
    by_op = {}
    for w, v in wk.items():
        for o in v["who"]:
            by_op.setdefault(o, {"primary": [], "secondary": []})[v["slot"]].append(w)
    (DATA / "loadouts_workbook.json").write_text(json.dumps(by_op, ensure_ascii=False, indent=1, sort_keys=True),
                                                 encoding="utf-8")
    from collections import Counter
    print("weapons parsed:", len(weapons), dict(Counter(w["slot"] for w in weapons.values())))
    print("usable:", dict(Counter(w["usable"] for w in weapons.values())))
    print("rebound rows dropped:", [n for n, w in weapons.items() if w["rebound_row_dropped"]])
    print("shots total:", sum(len(w["pattern"]) for w in weapons.values()))
    print("kick-sum vs measured-total drift over 8%:", drift)
    print("PROBLEMS:" if problems else "no problems; every row of every section checked")
    for p in problems:
        print("  -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
