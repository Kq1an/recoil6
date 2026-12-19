"""Screenshot every operator's loadout screen (attackers, then defenders), once per primary and once per secondary.
Never spawns into the range. No attachments. F10 = emergency stop.

  python snap_loadouts.py                      everything
  python snap_loadouts.py --only Ash           one operator
  python snap_loadouts.py --side defense       one side
  python snap_loadouts.py --redo               re-shoot operators that already have a folder
  python snap_loadouts.py --full               save the whole 1920x1080 frame instead of the loadout crop

Output: loadout_screenshots/<Attackers|Defenders>/<NN_Operator>/<Operator>__<Primary>__<Secondary>.png
        loadout_screenshots/manifest.csv
Per operator it shoots (primaries) with the first secondary, then (secondaries) with the first primary,
so every gun appears on screen at least once next to its stats.
"""
import argparse
import csv
import json
import re
import sys
import time
import traceback

import cv2
import numpy as np

import config
import vision
from bot import Bot, GRID, OUT, log
from inputs import Aborted
from vision import best_match, norm

SHOTS = config.ROOT / "loadout_screenshots"
CROP = (0, 72, 1920, 938)                       # same area as your example (everything under the top bar)
PRIM_PIC = (100, 365, 460, 500)                 # primary weapon box (picture + name + pager dots)
SEC_PIC = (100, 545, 460, 700)                  # secondary weapon box
SETTLE_REGION = (40, 230, 1500, 720)
RESPAWN, PRIMARY, SECONDARY = 0, 1, 2           # keyboard focus order on the loadout screen
T_KEY = 0.12                                    # pause after a focus key
T_STEP = 0.50                                   # wait after A/D for the weapon picture to swap
T_SHOT = 0.35                                   # extra margin before the screenshot, on top of the settle check


def safe(name):
    return re.sub(r"[^\w .+-]", "", name).strip().replace(" ", "_") or "unknown"


class Snapper(Bot):
    def __init__(self, full=False):
        super().__init__()
        self.full = full
        self.pos = None
        self.rows = []
        self.op_guns = {}                            # norm(operator) -> {"primary": [...], "secondary": [...]}
        for gun, info in self.weapons.items():
            for who in info.get("who", []):
                d = self.op_guns.setdefault(norm(who), {"primary": [], "secondary": []})
                d["secondary" if info["slot"] == "secondary" else "primary"].append(gun)

    # ------------------------------------------------------------ focus ---
    def goto(self, pos):
        """Move keyboard focus: RESPAWN <-> primary <-> secondary (tracked; W x3 resyncs)."""
        if self.pos is None:
            for _ in range(3):
                self.inp.key("w")
                self.inp.sleep(0.05)
            self.pos = RESPAWN
        while self.pos < pos:
            self.inp.key("s")
            self.inp.sleep(T_KEY)
            self.pos += 1
        while self.pos > pos:
            self.inp.key("w")
            self.inp.sleep(T_KEY)
            self.pos -= 1

    def region(self, img, box):
        x0, y0, x1, y1 = box
        return cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)

    def changed(self, a, b):
        """Did the weapon picture/name change? (fraction of clearly different pixels)"""
        return float(np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16)) > 40)) > 0.006

    def step(self, slot, key="d"):
        """Press D (next) / A (previous) with the slot focused. True if the weapon changed."""
        box = PRIM_PIC if slot == "primary" else SEC_PIC
        before = self.region(self.shot(), box)
        self.inp.key(key)
        self.inp.sleep(T_STEP)
        after = self.region(self.shot(), box)
        return self.changed(before, after)

    def to_first(self, slot):
        self.goto(PRIMARY if slot == "primary" else SECONDARY)
        for _ in range(8):
            if not self.step(slot, "a"):
                break

    # ------------------------------------------------------- screenshots ---
    def settle(self, timeout=2.5):
        """Wait until the menu has stopped animating (two frames in a row match)."""
        prev, t0 = None, time.time()
        while time.time() - t0 < timeout:
            cur = self.region(self.shot(), SETTLE_REGION)[::4, ::4].astype(np.int16)
            if prev is not None and float(np.mean(np.abs(cur - prev))) < 1.2:
                return
            prev = cur
            self.inp.sleep(0.12)

    def read_names(self, img, op_name):
        """(primary, secondary) names. Candidates = that operator's own guns first, then every gun."""
        out = []
        for slot, box in (("primary", config.PRIM_NAME_BOX), ("secondary", config.SEC_NAME_BOX)):
            cands = self.op_guns.get(norm(op_name), {}).get(slot, [])
            found, raw = None, ""
            for scale in (2.0, 1.0, 3.0):
                lines = vision.ocr_many([vision.prep(img, box, scale)])[0]
                raw = " ".join(lines).strip()
                if not raw:
                    continue
                for pool in (cands, self.weapon_names):
                    if pool:
                        m, _ = best_match(raw, pool, 0.75)
                        if m:
                            found = m
                            break
                if found:
                    break
            out.append(found or "unknown")
        return out

    def fix_unknowns(self, side_dir, op_dir, op_name):
        """Short names (M4, F2) defeat the OCR: if exactly one of the operator's guns was never seen, it is that one."""
        folder = SHOTS / side_dir / op_dir
        rows = [r for r in self.rows if r[0] == side_dir and r[1] == op_name]
        for idx, slot in ((3, "primary"), (4, "secondary")):
            cands = {norm(g): g for g in self.op_guns.get(norm(op_name), {}).get(slot, [])}
            seen = {norm(r[idx]) for r in rows if r[idx] != "unknown"}
            left = [g for k, g in cands.items() if k not in seen]
            if any(r[idx] == "unknown" for r in rows) and len(left) == 1:
                for r in rows:
                    if r[idx] == "unknown":
                        f = folder / r[2]
                        parts = f.stem.split("__")
                        parts[idx - 2] = safe(left[0])
                        nf = f.with_name("__".join(parts) + ".png")
                        if f.exists() and not nf.exists():
                            f.rename(nf)
                            r[2] = nf.name
                        r[idx] = left[0]
                log(f"    (named the unreadable {slot} '{left[0]}' by elimination)")

    def snap(self, side_dir, op_dir, op_name, tag):
        self.goto(RESPAWN)
        self.inp.sleep(T_SHOT)
        self.settle()
        img = self.shot()
        if vision.detect_state(img) != "loadout":
            raise RuntimeError("the loadout screen is not showing")
        prim, sec = self.read_names(img, op_name)
        name = f"{safe(op_name)}__{safe(prim)}__{safe(sec)}.png"
        path = SHOTS / side_dir / op_dir / name
        n = 2
        while path.exists():                        # same pair twice (e.g. only one weapon each) -> keep both
            path = path.with_name(f"{path.stem}_{n}.png")
            n += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        out = img if self.full else img[CROP[1]:CROP[3], CROP[0]:CROP[2]]
        cv2.imwrite(str(path), out)
        self.rows.append([side_dir, op_name, path.name, prim, sec, tag])
        log(f"    saved {path.name}")

    # ---------------------------------------------------- one operator ---
    def select_cell(self, side, cell):
        for attempt in range(1, 4):
            self.ensure_operators()
            if self.state() != "operators":
                self.inp.sleep(1.0)
                continue
            self.set_side(side)
            self.inp.click(*vision.cell_center(cell["index"]))
            self.inp.sleep(0.6)
            if self.state() != "operators":          # Enter here would respawn
                self.inp.sleep(1.0)
                continue
            self.inp.key("enter")
            try:
                self.wait_state(("loadout",), 5)
            except RuntimeError:
                continue
            self.park()
            self.pos = None
            return
        raise RuntimeError(f"could not open the loadout of {cell['name']}")

    def do_operator(self, side, side_dir, number, cell):
        name = cell["name"]
        op_dir = f"{number:02d}_{safe(name)}"
        log(f"{side_dir[:-1]}: {name}")
        self.select_cell(side, cell)
        self.to_first("primary")
        self.to_first("secondary")
        # every primary, secondary left on its first weapon
        i = 1
        while True:
            self.snap(side_dir, op_dir, name, f"primary {i}")
            self.goto(PRIMARY)
            if i >= 10 or not self.step("primary", "d"):
                break
            i += 1
        # every further secondary, primary back on its first weapon
        self.to_first("primary")
        self.goto(SECONDARY)
        j = 1
        while j < 10 and self.step("secondary", "d"):
            j += 1
            self.snap(side_dir, op_dir, name, f"secondary {j}")
            self.goto(SECONDARY)
        self.goto(RESPAWN)
        self.fix_unknowns(side_dir, op_dir, name)
        self.inp.key("q")                            # back to the operator list (nothing is spawned)
        self.pos = None
        self.wait_state(("operators",), 5)

    # ------------------------------------------------------------- run ---
    def run_all(self, only=None, only_side=None, redo=False):
        grid = json.loads(GRID.read_text(encoding="utf-8"))
        SHOTS.mkdir(exist_ok=True)
        man = SHOTS / "manifest.csv"
        if man.exists():
            with open(man, newline="", encoding="utf-8") as fh:
                self.rows = list(csv.reader(fh))[1:]
        fails = 0
        total = sum(len(grid[s]) for s in grid)
        done = 0
        for side, side_dir in (("attack", "Attackers"), ("defense", "Defenders")):
            if only_side and only_side != side:
                continue
            for number, cell in enumerate(grid[side], 1):
                done += 1
                if only and norm(only) != norm(cell["name"]):
                    continue
                folder = SHOTS / side_dir / f"{number:02d}_{safe(cell['name'])}"
                if folder.exists() and any(folder.iterdir()) and not redo:
                    continue
                try:
                    self.do_operator(side, side_dir, number, cell)
                    fails = 0
                except Aborted:
                    raise
                except Exception as e:
                    fails += 1
                    log(f"  FAILED {cell['name']}: {e}")
                    traceback.print_exc()
                    if folder.exists():                # half-done folder: remove so a rerun redoes it
                        for f in folder.iterdir():
                            f.unlink()
                        folder.rmdir()
                    self.rows = [r for r in self.rows if not (r[0] == side_dir and r[1] == cell["name"])]
                    if fails >= 3:
                        log("3 operators in a row failed - stopping")
                        break
                finally:
                    with open(man, "w", newline="", encoding="utf-8") as fh:
                        w = csv.writer(fh)
                        w.writerow(["side", "operator", "file", "primary", "secondary", "shot"])
                        w.writerows(self.rows)
        log(f"finished - screenshots in {SHOTS}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only")
    ap.add_argument("--side", choices=["attack", "defense"])
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    s = Snapper(full=a.full)
    print("EMERGENCY STOP = F10. Bringing Siege to the front...")
    vision.focus_game()
    time.sleep(1)
    try:
        s.run_all(a.only, a.side, a.redo)
    except Aborted as e:
        log(f"STOPPED: {e}")
    except Exception as e:
        log(f"ERROR: {e}")
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
