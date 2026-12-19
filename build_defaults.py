"""Reads the attachments each gun STARTS with from the loadout screenshots made by snap_loadouts.py
(loadout_screenshots/manifest.csv), using Windows' built-in OCR.  Output: data/research/defaults_captured.json,
which build_app_data.py uses in place of the (mostly unknown) researched defaults.
    python build_defaults.py
"""
import csv
import json
import sys
from pathlib import Path

import cv2

import vision
from vision import norm

ROOT = Path(__file__).resolve().parent
SHOTS = ROOT / "loadout_screenshots"
OUT = ROOT / "data" / "research" / "defaults_captured.json"
# regions inside the saved screenshot (it is the 1920x1080 frame cropped at y=72): primary / secondary attachment list
REGION = {"primary": (1215, 300, 1760, 468), "secondary": (1215, 468, 1760, 640)}
TERMS = {"flash hider": ("barrel", "flash_hider"), "compensator": ("barrel", "compensator"),
         "muzzle brake": ("barrel", "muzzle_brake"), "suppressor": ("barrel", "suppressor"),
         "extended barrel": ("barrel", "extended_barrel"), "vertical grip": ("grip", "vertical_grip"),
         "angled grip": ("grip", "angled_grip"), "horizontal grip": ("grip", "horizontal_grip"),
         "laser": ("underbarrel", "laser")}


def parse(lines):
    found = {}
    for text in lines:
        name, ratio = vision.best_match(text, list(TERMS), min_ratio=0.75)
        if name:
            slot, key = TERMS[name]
            found.setdefault(slot, key)
    return found


def main():
    rows = list(csv.DictReader(open(SHOTS / "manifest.csv", encoding="utf-8")))
    jobs = []                       # (weapon, slot, image region)
    for r in rows:
        slot = "primary" if r["shot"].startswith("primary") else "secondary"
        weapon = r[slot]
        folder = SHOTS / r["side"]
        img_path = next(folder.rglob(r["file"]), None)
        if img_path is None:
            print("missing", r["file"])
            continue
        img = cv2.imread(str(img_path))
        x0, y0, x1, y1 = REGION[slot]
        jobs.append((weapon, slot, r["operator"], img_path.name, vision.prep(img, (x0, y0, x1, y1), 1.5)))
    texts = vision.ocr_many([j[4] for j in jobs])
    # Siege saves attachments PER OPERATOR, so what counts is the gun on the operator it was recorded with
    rec = json.loads((ROOT / "data" / "recoil.json").read_text(encoding="utf-8"))["weapons"]
    seen = {}
    for (weapon, slot, op, fname, _), lines in zip(jobs, texts):
        if isinstance(lines, str):
            lines = [lines]
        f = parse(lines)
        seen.setdefault(weapon, []).append({"barrel": f.get("barrel", "none"), "grip": f.get("grip", "none"),
                                            "underbarrel": f.get("underbarrel", "none"), "read": lines,
                                            "from": f"{op}: {fname}", "operator": op})
    out = {}
    for weapon, cands in seen.items():
        tester = norm(rec.get(weapon, {}).get("tested_on", ""))
        best = next((c for c in cands if norm(c["operator"]) == tester), None)
        if best is None:
            best = dict(cands[0])
            print(f"note: {weapon} has no screenshot on {rec.get(weapon, {}).get('tested_on')} (recorded there) - "
                  f"using {best['operator']}")
        best["matches_recording_operator"] = norm(best["operator"]) == tester
        out[weapon] = best
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for w, e in sorted(out.items()):
        print(f"{w:22s} barrel={e['barrel']:15s} grip={e['grip']:15s} underbarrel={e['underbarrel']:6s} OCR={e['read']}")
    print(f"{len(out)} weapons -> {OUT}")


if __name__ == "__main__":
    sys.exit(main())
