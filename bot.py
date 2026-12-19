"""R6 Siege recoil bot (Shooting Range). Screen capture + normal mouse/keyboard only. F10 = emergency stop.

  python bot.py plan                    show the test queue (no game needed)
  python bot.py probe                   which screen is the game on? saves a screenshot (sends NO input)
  python bot.py scan-grid               click every operator cell once and read the names (builds grid_map.json)
  python bot.py run [--only Kaid] [--side attack|defense] [--limit N] [--redo] [--dry-run]
  python bot.py report                  rebuild Recoil_Data_Sheet.md from saved data
"""
import argparse
import json
import math
import sys
import time
import traceback
from datetime import datetime

import cv2

import config
import plan as planmod
import recoil
import report as reportmod
import vision
from inputs import Aborted, Input
from vision import best_match, norm

OUT = config.OUT
DATA = OUT / "recoil_data.json"
GRID = config.ROOT / "grid_map.json"
LOG = OUT / "run.log"


def log(msg):
    line = f"{datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    OUT.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def load_data():
    return json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}


def save_data(d):
    OUT.mkdir(exist_ok=True)
    DATA.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")


class Bot:
    def __init__(self, dry=False):
        self.dry = dry
        self.screen = None if dry else vision.Screen()
        self.inp = Input(dry_run=dry, log=lambda m: None)
        self.inp.guard = self.wait_front            # input is only ever sent while Siege is the active window
        self.ops, self.weapons = planmod.load()
        self.weapon_names = list(self.weapons)

    # ------------------------------------------------------------ helpers ---
    def shot(self):
        return self.screen.grab()

    def snapshot(self, tag):
        OUT.mkdir(exist_ok=True)
        p = OUT / f"debug_{tag}_{datetime.now():%H%M%S}.png"
        cv2.imwrite(str(p), self.shot())
        return p

    def wait_front(self):
        """Pause (not fail) if the game isn't the active window."""
        warned = False
        t0 = time.time()
        last_try = 0.0
        while not vision.game_in_front():
            if not warned:
                log("game window not in front - bringing Siege back to the front")
                warned = True
            if time.time() - t0 > 1.5 and time.time() - last_try > 4.0:
                last_try = time.time()
                vision.focus_game()
            self.inp.sleep(0.5)

    def state(self):
        return vision.detect_state(self.shot())

    def wait_state(self, want, timeout):
        end = time.time() + timeout
        while time.time() < end:
            self.wait_front()
            st = self.state()
            if st in want:
                if st in ("operators", "loadout"):
                    self.inp.sleep(1.0)              # menu panels slide in; let them finish before reading anything
                return st
            self.inp.sleep(0.25)
        raise RuntimeError(f"expected screen {want}, still on '{self.state()}' after {timeout}s "
                           f"(see {self.snapshot('wait_state').name})")

    # ------------------------------------------------------- menu actions ---
    # Verified in the live game: click a tile = select operator, Enter = to loadout, Q = back to operators,
    # F = attackers/defenders, W/S = focus primary/secondary, A/D = previous/next weapon, 7 = open menu.
    def park(self):
        self.inp.move(700, 850)                      # neutral spot so no box is mouse-hovered

    def ensure_operators(self):
        st = self.state()
        if st == "world":
            self.inp.key(config.KEY_OPEN_MENU)
            st = self.wait_state(("operators", "loadout"), 6)
        if st == "loadout":
            self.inp.key("q")
            self.wait_state(("operators",), 4)

    def set_side(self, side):
        for _ in range(3):
            if vision.current_side(self.shot()) == side:
                return
            self.inp.key("f")
            self.inp.sleep(0.8)
        raise RuntimeError(f"could not switch to the {side} tab (see {self.snapshot('side').name})")

    def read_op_name(self, candidates):
        raw = ""
        for scale in (0.7, 1.0, 0.5, 1.4):
            txt = vision.ocr_one(self.shot(), config.OP_NAME_BOX, scale)
            raw = " ".join(txt)
            name, r = best_match(raw, candidates, 0.8)
            if name:
                return name, raw
            self.inp.sleep(0.3)
        return None, raw

    def select_operator(self, op):
        grid = json.loads(GRID.read_text(encoding="utf-8")) if GRID.exists() else None
        if not grid:
            raise RuntimeError("grid_map.json missing - run `python bot.py scan-grid` first")
        cell = next((c for c in grid[op["side"]] if norm(c["name"]) == norm(op["name"])), None)
        if cell is None:
            raise RuntimeError(f"operator {op['name']} not found on the {op['side']} grid")
        for attempt in range(1, 4):
            self.ensure_operators()
            if self.state() != "operators":
                log(f"  (attempt {attempt}: not on the operator screen, state={self.state()}) - retrying")
                self.inp.sleep(1.0)
                continue
            self.set_side(op["side"])
            if self.state() != "operators":
                continue
            self.inp.click(*vision.cell_center(cell["index"]))
            self.inp.sleep(0.6)
            name, raw = self.read_op_name([op["name"]])
            if not name:
                letters = "".join(ch for ch in raw if ch.isalpha())
                if len(letters) >= 4:
                    raise RuntimeError(f"clicked cell {cell['index']} for {op['name']} but the panel says '{raw}'")
            st = self.state()
            if st != "operators":                    # Enter here would respawn instead of advancing
                log(f"  (attempt {attempt}: screen changed to '{st}' before Enter) - retrying")
                self.inp.sleep(1.0)
                continue
            self.inp.key("enter")
            try:
                self.wait_state(("loadout",), 5)
            except RuntimeError as e:
                log(f"  (attempt {attempt}: Enter did not open the loadout) - retrying")
                continue
            self.park()
            log(f"operator: {op['name']} ({op['side']})")
            return
        raise RuntimeError(f"could not select {op['name']} after 3 attempts (see {self.snapshot('select').name})")

    def back_to_loadout(self):
        """From the range back to the loadout screen of the current operator."""
        st = self.state()
        if st == "world":
            self.inp.key(config.KEY_OPEN_MENU)
            st = self.wait_state(("operators", "loadout"), 6)
        if st == "operators":
            self.inp.key("enter")
            self.wait_state(("loadout",), 5)
        self.park()

    def focus_top(self):
        """Keyboard focus goes RESPAWN -> primary -> secondary; W three times always lands on RESPAWN."""
        for _ in range(3):
            self.inp.key("w")
            self.inp.sleep(0.12)

    def respawn(self):
        self.park()
        self.focus_top()
        self.inp.key("enter")

    def read_slots(self):
        """(primary_name, secondary_name). The loadout layout shifts (one-primary operators, shield operators,
        hover/focus), so the left column is OCR'd in overlapping strips and each weapon name found is assigned
        by height: primary names sit above y=565, secondary names below."""
        img = self.shot()
        ys = list(range(440, 740, 30))
        res = vision.ocr_many([vision.prep(img, (40, y0, 520, y0 + 60), 2.0, pad=24) for y0 in ys])
        best = {"primary": (0.0, None), "secondary": (0.0, None)}
        raw = {"primary": "", "secondary": ""}
        for y0, lines in zip(ys, res):
            slot = "primary" if y0 + 30 < 565 else "secondary"
            for t in lines:
                if any(w in t.upper() for w in ("PRIMARY", "SECOND", "CUSTOMIZ", "WEAPON")):
                    continue
                raw[slot] = raw[slot] or t
                m, r = (None, 0.0)
                if getattr(self, "_cands", None):               # this operator's own guns win over look-alikes
                    m, r = best_match(t, self._cands, 0.75)
                if not m:
                    m, r = best_match(t, self.weapon_names, 0.75)
                if m and r > best[slot][0]:
                    best[slot] = (r, m)
        return (best["primary"][1] or f"?{raw['primary']}"), (best["secondary"][1] or f"?{raw['secondary']}")

    def read_slot(self, slot):
        p, s = self.read_slots()
        return p if slot == "primary" else s

    def equip(self, slot_hint, target, expected=()):
        """Find `target` in either slot's list (some operators keep their rifles in the secondary box).
        Focus a slot with W/S, step with A/D. Returns the slot it was actually found in.
        `expected` = the operator's planned weapons: if exactly one of them is still unaccounted for and one
        list entry is unreadable (very short names like M4 / F2 defeat the OCR), that entry is the target."""
        self._seen = set()
        self._cands = [w for w in self.weapon_names if norm(w) in {norm(e) for e in expected}]
        p0, s0 = self.read_slots()                   # both names currently shown count as "accounted for"
        for nm in (p0, s0):
            if not nm.startswith("?"):
                self._seen.add(norm(nm))
        last = None
        self._mag_menu = None
        for slot in (slot_hint, "secondary" if slot_hint == "primary" else "primary"):
            found, last = self._equip_in(slot, target, {norm(e) for e in expected})
            if found:
                self.inp.sleep(0.4)
                self._mag_menu = self.read_mag_menu()
                return slot
        raise RuntimeError(f"{target} not found in either weapon slot; last seen '{last}' (see {self.snapshot('equip').name})")

    def _hit(self, n, target, expected):
        if norm(n) == norm(target):
            return True
        if n.startswith("?") and expected:
            if expected - self._seen == {norm(target)}:
                log(f"  (name of '{target}' unreadable - it is the only unaccounted-for gun, so taking it)")
                return True
        if not n.startswith("?"):
            self._seen.add(norm(n))
        return False

    def _equip_in(self, slot, target, expected):
        self.park()
        self.focus_top()
        self.inp.key("s")                            # RESPAWN -> primary
        if slot == "secondary":
            self.inp.key("s")                        # primary -> secondary
        self.inp.sleep(0.4)
        cur = self.read_slot(slot)
        if self._hit(cur, target, expected):
            return True, cur
        prev = cur
        for _ in range(8):                           # walk back to the start of the list
            self.inp.key("a")
            self.inp.sleep(0.4)
            n = self.read_slot(slot)
            if n == prev:
                break
            if self._hit(n, target, expected):
                return True, n
            prev = n
        prev = None
        for _ in range(8):                           # then forward through it
            self.inp.key("d")
            self.inp.sleep(0.4)
            n = self.read_slot(slot)
            if n == prev:
                break
            if self._hit(n, target, expected):
                return True, n
            prev = n
        return False, n

    def read_mag_menu(self):
        """Magazine size from the loadout details panel ('MAGAZINE 33+1' -> 34). Layout shifts, so scan strips."""
        import re
        img = self.shot()
        ys = list(range(360, 800, 30))
        res = vision.ocr_many([vision.prep(img, (680, y0, 960, y0 + 90), 2.0, pad=24) for y0 in ys])
        for lines in res:
            for i, t in enumerate(lines):
                m = re.search(r"(?<!\d)(\d{1,3})\s*\+\s*(\d{1,2})(?!\d)", t)
                if m:
                    return int(m.group(1)) + int(m.group(2))
        return None

    def read_ammo(self, slot):
        """Magazine size from the in-game ammo counter of the equipped slot (full magazine right after spawning)."""
        import re
        boxes = config.HUD_AMMO_PRIMARY if slot == "primary" else config.HUD_AMMO_SECONDARY
        img = self.shot()
        crops = []
        for box in boxes:
            for scale in (0.7, 1.5, 2.0, 3.0, 1.0):
                crops.append(vision.prep(img, box, scale, pad=30))
        for lines in vision.ocr_many(crops):
            for ln in lines:
                for m in re.finditer(r"(?<!\d)(\d{1,3})(?!\d)", ln):
                    if 2 <= int(m.group(1)) <= 200:
                        return int(m.group(1))
        OUT.mkdir(exist_ok=True)
        cv2.imwrite(str(OUT / f"debug_hud_{slot}_{datetime.now():%H%M%S}.png"), img[930:1040, 1600:1880])
        return None

    # ---------------------------------------------------------- the test ---
    def countdown(self, seconds, why):
        log(f"  waiting {seconds:.0f} s ({why}) - no shooting during this wait")
        end = time.time() + seconds
        nxt = seconds
        while time.time() < end:
            self.wait_front()
            left = end - time.time()
            if left <= nxt - 5:
                log(f"  ... {left:.0f} s left")
                nxt = left
            self.inp.sleep(0.25)

    def test_weapon(self, op, job, fresh_operator):
        w = job["weapon"]
        info = self.weapons[w]
        slot = self.equip(job["slot"], w, expected=op["primaries"] + op["secondaries"])
        job = dict(job, slot_planned=job["slot"], slot=slot)
        mag = None
        full_auto = info["fire_type"].lower().startswith("full")
        mode = "hold" if full_auto else "spam"
        rpm = info["rpm"]
        period = 60.0 / rpm if rpm else 1.0
        log(f"  {w}: slot={job['slot']} type={info['fire_type']} rpm={info['rpm']}")

        rec = res = None
        last = "no attempt"
        for attempt in range(1, config.MAX_ATTEMPTS + 1):
            self.respawn()
            self.wait_state(("world",), config.T_RESPAWN_WAIT)
            self.inp.sleep(config.T_AFTER_SPAWN)
            if fresh_operator and attempt == 1:
                self.countdown(config.T_OPERATOR_SWAP_WAIT, "operator swap")
            else:
                self.countdown(config.T_BETWEEN_WEAPONS, "gun swap")
            for step in config.PRE_BURST_STEPS:
                if step[0] == "key":
                    self.inp.key(step[1], hold=step[2])
                elif step[0] == "mouse_rel":
                    self.inp.mouse_rel(step[1], step[2])
                    self.inp.sleep(0.3)
            self.inp.press(config.SLOT_BINDING[job["slot"]])
            self.inp.sleep(config.T_EQUIP)
            mag_hud = self.read_ammo(job["slot"])
            mag = self._mag_menu or mag_hud
            if self._mag_menu and mag_hud and mag_hud != self._mag_menu:
                log(f"  note: loadout says magazine {self._mag_menu}, HUD says {mag_hud} - using the loadout value")
            slow_type = info["fire_type"].lower() in ("pump", "bolt action", "double barrel", "revolver", "single shot")
            n = min(mag or (10 if slow_type else (config.DEFAULT_MAG if full_auto else 20)), 150)
            hold = n * period + 0.08 if full_auto else n * period * 1.15 + 0.5     # release only AFTER the last shot
            hold = min(hold, config.MAX_BURST_S)
            log(f"  magazine {mag} (loadout {self._mag_menu}, HUD {mag_hud}) -> {n} shots, {mode} for {hold:.1f} s")
            try:
                rec = recoil.record_burst(self.screen, self.inp, mode, hold, ads=config.ADS, log=log)
                res = recoil.analyse(rec, rpm, n, mode=mode, n_guess=(mag is None))
                last = res.get("note") or res["status"]
            except Aborted:
                raise
            except Exception as e:
                res, last = None, str(e)
            if res and res["status"] in ("ok", "low_fps"):
                break
            log(f"  attempt {attempt}/{config.MAX_ATTEMPTS} recorded nothing usable ({last}) - respawning for a fresh magazine")
            self.back_to_loadout()
        else:
            raise RuntimeError(f"no usable recording after {config.MAX_ATTEMPTS} attempts: {last}")

        OUT.joinpath("traces").mkdir(parents=True, exist_ok=True)
        OUT.joinpath("raw").mkdir(parents=True, exist_ok=True)
        import numpy as np
        np.savez_compressed(OUT / "raw" / f"{norm(w)}.npz", t=rec["t"], inc=rec["inc"], nv=rec["nv"], resp=rec["resp"],
                            uv=np.array(rec["uv"]), t_fire=rec["t_fire"], t_release=rec["t_release"],
                            dups=rec["dups"], unique_fps=rec["unique_fps"], rpm=rpm or 0, n=n, mode=mode, n_guess=mag is None)
        tfile = f"traces/{norm(w)}.csv"
        recoil.save_trace(rec, res, OUT / tfile)
        for k in [k for k in res if k.startswith("_")]:
            res.pop(k)
        rec_out = {
            "weapon": w, "slot": job["slot"], "operator": op["name"], "side": op["side"],
            "fire_type": info["fire_type"], "rpm_sheet": rpm, "trigger_mode": mode, "magazine_read": mag,
            "aim": "ADS" if config.ADS else "hip", "tested_at": datetime.now().isoformat(timespec="seconds"),
            "trace_csv": tfile, **res}
        log(f"  -> {res['status']} shots={res['shots_measured']} total x={res['total_x_px']} y={res['total_y_px']} px "
            f""
            f"fps={res['unique_fps']}")
        return rec_out

    def run(self, only=None, side=None, limit=None, redo=False):
        grid = json.loads(GRID.read_text(encoding="utf-8")) if GRID.exists() else None
        order = {s: [c["name"] for c in grid[s]] for s in ("attack", "defense")} if grid else None
        queue = planmod.build_queue(self.ops, self.weapons, order)
        data = load_data()
        done = 0
        fails = 0
        log(f"queue: {len(queue)} operators, {sum(len(q['jobs']) for q in queue)} weapons; "
            f"{sum(1 for v in data.values() if v.get('status') in ('ok', 'low_fps'))} already saved")
        for q in queue:
            if only and norm(only) != norm(q["operator"]):
                continue
            if side and side != q["side"]:
                continue
            jobs = [j for j in q["jobs"] if redo or data.get(norm(j["weapon"]), {}).get("status") not in ("ok", "low_fps")]
            if not jobs:
                continue
            op = next(o for o in self.ops if o["name"] == q["operator"])
            try:
                for attempt in (1, 2):
                    try:
                        self.select_operator(op)
                        break
                    except Aborted:
                        raise
                    except Exception as e:
                        if attempt == 2:
                            raise
                        log(f"  operator select attempt 1 failed ({e}) - retrying")
                        self.inp.sleep(1.0)
                for ji, j in enumerate(jobs):
                    try:
                        data[norm(j["weapon"])] = self.test_weapon(op, j, fresh_operator=(ji == 0))
                    except Aborted:
                        raise
                    except Exception as e:
                        log(f"  FAILED {j['weapon']}: {e}")
                        data[norm(j["weapon"])] = {"weapon": j["weapon"], "operator": op["name"], "slot": j["slot"],
                                                   "status": "failed", "error": str(e)}
                        traceback.print_exc()
                    save_data(data)
                    reportmod.write(data, self.weapons)
                    done += 1
                    if limit and done >= limit:
                        return
                    if j is not jobs[-1]:
                        self.back_to_loadout()      # next weapon of the same operator
                fails = 0
            except Aborted:
                raise
            except Exception as e:
                fails += 1
                log(f"SKIPPED operator {q['operator']}: {e}")
                if fails >= 3:
                    log("3 operators in a row failed - stopping (check KEY_OPEN_MENU / grid_map.json / game state)")
                    return
        log("finished")

    def check_mags(self):
        """Verify stored magazine sizes against the loadout screen (no firing); drop results that disagree."""
        names = {norm(n) for n in json.load(open(OUT / "_unconfirmed_mag.json", encoding="utf-8"))}
        data = load_data()
        grid = json.loads(GRID.read_text(encoding="utf-8")) if GRID.exists() else None
        order = {s: [c["name"] for c in grid[s]] for s in ("attack", "defense")} if grid else None
        bad, checked = [], 0
        for q in planmod.build_queue(self.ops, self.weapons, order):
            jobs = [j for j in q["jobs"] if norm(j["weapon"]) in names]
            if not jobs:
                continue
            op = next(o for o in self.ops if o["name"] == q["operator"])
            try:
                self.select_operator(op)
                for j in jobs:
                    try:
                        slot = self.equip(j["slot"], j["weapon"], expected=op["primaries"] + op["secondaries"])
                        mag = self._mag_menu
                        old = data[norm(j["weapon"])].get("magazine_read")
                        ok = (mag is not None and mag == old)
                        log(f"  {j['weapon']}: stored magazine {old}, loadout says {mag} -> {'ok' if ok else 'MISMATCH'}")
                        checked += 1
                        if not ok:
                            bad.append(j["weapon"])
                            data.pop(norm(j["weapon"]), None)
                    except Aborted:
                        raise
                    except Exception as e:
                        log(f"  {j['weapon']}: could not check ({e}) - will be re-measured")
                        bad.append(j["weapon"])
                        data.pop(norm(j["weapon"]), None)
            except Aborted:
                raise
            except Exception as e:
                log(f"SKIPPED operator {q['operator']}: {e}")
                for j in jobs:
                    bad.append(j["weapon"])
                    data.pop(norm(j["weapon"]), None)
            save_data(data)
        log(f"magazine check done: {checked} checked, {len(bad)} to re-measure: {bad}")

    # ------------------------------------------------------- grid scan ---
    def scan_grid(self):
        """Click every filled cell (attack, then defense), read the operator name. Order = left-to-right, top-to-bottom."""
        names = [o["name"] for o in self.ops]
        result = {}
        for side in ("attack", "defense"):
            self.ensure_operators()
            self.set_side(side)
            self.inp.sleep(0.6)
            filled = [i for i in range(config.GRID_COLS * config.GRID_ROWS) if vision.cell_filled(self.shot(), i)]
            lst, seen, prev_raw = [], set(), None
            for idx in filled:
                if self.state() != "operators":
                    self.ensure_operators()
                    self.set_side(side)
                self.inp.click(*vision.cell_center(idx), settle=0.15)
                self.inp.sleep(0.55)
                nm = raw = None
                for attempt in range(3):
                    nm, raw = self.read_op_name(names + [c["name"] for c in lst])
                    raw = raw.strip()
                    if raw and raw != prev_raw:
                        break
                    self.inp.sleep(0.5)             # panel still showing the previous operator
                prev_raw = raw
                shown = nm or raw.title() or f"?cell{idx}"
                if not nm and (not raw or shown.startswith("?")):
                    (OUT / "cells").mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(OUT / "cells" / f"{side}_{idx}.png"), self.shot()[225:330, 830:1500])
                if norm(shown) in seen:
                    continue
                seen.add(norm(shown))
                lst.append({"index": idx, "name": shown, "in_plan": bool(nm and any(norm(nm) == norm(n) for n in names)), "raw": raw})
            result[side] = lst
            log(f"{side}: {len(lst)} operators: " + ", ".join(c["name"] for c in lst))
        GRID.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        missing = [n for n in names if norm(n) not in {norm(c["name"]) for s in result.values() for c in s}]
        if missing:
            log("WARNING plan operators not found on the grid: " + ", ".join(missing))
        new = [c["name"] for s in result.values() for c in s if not c["in_plan"]]
        if new:
            log("operators on the grid that are NOT in your checklist (skipped): " + ", ".join(new))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["plan", "probe", "scan-grid", "run", "report", "reanalyze", "check-mags"])
    ap.add_argument("--only")
    ap.add_argument("--side", choices=["attack", "defense"])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--redo", action="store_true", help="re-test weapons that already have saved data")
    ap.add_argument("--dry-run", action="store_true", help="print actions, send nothing")
    a = ap.parse_args()

    if a.cmd == "plan":
        ops, weapons = planmod.load()
        for p in planmod.coverage_problems(ops, weapons):
            print("PROBLEM:", p)
        grid = json.loads(GRID.read_text(encoding="utf-8")) if GRID.exists() else None
        order = {s: [c["name"] for c in grid[s]] for s in ("attack", "defense")} if grid else None
        print("order:", "from grid_map.json (screen order)" if grid else "sheet order (run scan-grid for screen order)")
        q = planmod.build_queue(ops, weapons, order)
        for x in q:
            print(f"{x['side']:7} {x['operator']:12} " + ", ".join(f"{j['weapon']} [{j['slot'][0]}]" for j in x["jobs"]))
        print(f"{len(q)} operators, {sum(len(x['jobs']) for x in q)} weapons")
        return
    if a.cmd == "report":
        ops, weapons = planmod.load()
        reportmod.write(load_data(), weapons)
        print("wrote", OUT / "Recoil_Data_Sheet.md")
        return
    if a.cmd == "reanalyze":
        import numpy as np
        ops, weapons = planmod.load()
        data = load_data()
        n_done = 0
        for k, r in data.items():
            f = OUT / "raw" / f"{k}.npz"
            if not f.exists() or r.get("status") not in ("ok", "low_fps"):
                continue
            z = np.load(f, allow_pickle=True)
            rec = {"t": z["t"], "inc": z["inc"], "nv": z["nv"], "resp": z["resp"], "uv": [tuple(u) for u in z["uv"]],
                   "t_fire": float(z["t_fire"]), "t_release": float(z["t_release"]), "dups": int(z["dups"]),
                   "unique_fps": float(z["unique_fps"])}
            rpm = float(z["rpm"]) or None
            res = recoil.analyse(rec, rpm, int(z["n"]), mode=str(z["mode"]), n_guess=bool(z["n_guess"]))
            if res.get("status") not in ("ok", "low_fps"):
                print("  reanalysis of", r["weapon"], "->", res.get("status"), "(kept previous result)")
                continue
            recoil.save_trace(rec, res, OUT / r["trace_csv"])
            for kk in [kk for kk in res if kk.startswith("_")]:
                res.pop(kk)
            keep = {x: r[x] for x in ("weapon", "slot", "operator", "side", "fire_type", "rpm_sheet", "trigger_mode",
                                      "magazine_read", "aim", "tested_at", "trace_csv", "slot_planned") if x in r}
            data[k] = {**keep, **res}
            n_done += 1
        save_data(data)
        reportmod.write(data, weapons)
        print(f"re-analysed {n_done} weapons from raw footage; report rebuilt")
        return
    if a.cmd == "probe":
        b = Bot()
        img = b.shot()
        p = b.snapshot("probe")
        print("foreground:", vision.foreground_exe(), "| screen state:", vision.detect_state(img), "| saved", p)
        return

    if a.dry_run:
        print("--dry-run: showing the queue only (the bot must see the real game to run).")
        sys.argv = [sys.argv[0], "plan"]
        return main()
    bot = Bot()
    print("EMERGENCY STOP = F10. Bringing Siege to the front...")
    if not vision.focus_game():
        print("Could not focus Siege automatically - click into the game window.")
    time.sleep(1)
    try:
        if a.cmd == "scan-grid":
            bot.scan_grid()
        elif a.cmd == "check-mags":
            bot.check_mags()
        else:
            bot.run(a.only, a.side, a.limit, a.redo)
    except Aborted as e:
        log(f"STOPPED: {e}")
    except Exception as e:
        log(f"ERROR: {e}")
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
