import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2, config, vision, plan
from vision import best_match
F = Path(__file__).parent / "fixtures"
ok = True
def check(label, cond, extra=""):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + label, extra)

im = {k: cv2.imread(str(F / f"{k}.png")) for k in ("attackers", "defenders", "loadout", "world")}
check("state attackers = operators", vision.detect_state(im["attackers"]) == "operators")
check("state defenders = operators", vision.detect_state(im["defenders"]) == "operators")
check("state loadout = loadout", vision.detect_state(im["loadout"]) == "loadout")
check("state in-game = world", vision.detect_state(im["world"]) == "world")
for k, want in (("attackers", 39), ("defenders", 39)):
    n = sum(vision.cell_filled(im[k], i) for i in range(config.GRID_COLS * config.GRID_ROWS))
    check(f"filled cells on {k} grid", n == want, f"found {n}, expected {want}")

ops, weapons = plan.load()
names = [o["name"] for o in ops]
texts = vision.ocr_many([vision.prep(im["defenders"], config.OP_NAME_BOX, 1.0),
                         vision.prep(im["attackers"], config.OP_NAME_BOX, 1.0),
                         vision.prep(im["loadout"], (680, 258, 1100, 312), 0.7),
                         vision.prep(im["loadout"], (680, 690, 930, 755), 3.0)])
print("OCR:", texts)
check("defender name -> Rook", best_match(" ".join(texts[0]), ["Rook", "Pulse"])[0] == "Rook")
check("attacker panel -> Striker (recruit, not in plan)", "STRIKER" in " ".join(texts[1]).upper())
check("loadout title -> TCSG12", best_match(" ".join(texts[2]), list(weapons))[0] == "TCSG12")
check("magazine text has 10+1", any("10" in t and "1" in t for t in texts[3]))
# name matching robustness
for raw, want in (("AUG A3", "AUG A3"), ("AUG AZ", "AUG A2"), ("5.7 USG", "5.7 USG"), ("SG-CQB", "SG-CQB"),
                  ("Mk17 CQB", "Mk17 CQB"), ("M249 SAW", "M249 SAW"), ("M249", "M249"), ("SIX12 SD", "SIX12 SD"),
                  ("SIX12", "SIX12"), ("P-10C", "P-10C"), ("P10 RONI", "P10 RONI"), ("SPAS-12", "SPAS-12"), ("SPAS-15", "SPAS-15")):
    got = best_match(raw, list(weapons))[0]
    check(f"match {raw!r}", got == want, f"-> {got}")
sys.exit(0 if ok else 1)
