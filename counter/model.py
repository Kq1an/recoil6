"""Data + maths of the counter (no windows, no Qt):  weapons, loadouts, attachments, per-shot counter plans."""
import json
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path


def base_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def settings_path() -> Path:
    if getattr(sys, "frozen", False):                      # the packaged exe keeps its settings in %APPDATA%
        import os, shutil
        appdata = Path(os.environ.get("APPDATA") or Path.home())
        d = appdata / "recoil6"
        d.mkdir(parents=True, exist_ok=True)
        # One-time migration from the old "R6Counter" folder so existing settings aren't lost on rename.
        old = appdata / "R6Counter"
        for name in ("settings.json", "counter.log"):
            old_f, new_f = old / name, d / name
            if old_f.exists() and not new_f.exists():
                try:
                    shutil.copy2(old_f, new_f)
                except Exception:
                    pass
        return d / "settings.json"
    return Path(__file__).resolve().parent.parent / "recoil6_settings.json"


ASSETS = base_dir() / "counter" / "assets"
BARREL, GRIP = "barrel", "grip"
SLOT_LABEL = {"barrel": "BARREL", "grip": "GRIP"}
AUTO_FIRE = ("Full auto",)


# Siege's sights in 2026: every non-magnifying sight (iron, red dot, holo, reflex) is 1.0x, MAGNIFIED A/B/C is 2.5x,
# TELESCOPIC A/B is 3.5x (attacking DMRs only).  Since Y5S3 aiming sensitivity scales linearly with the zoom
# ("the more you zoom in, the less the camera will rotate in degrees"), so a scope needs zoom x the mouse movement for the
# same recoil in degrees.  The recordings were made with 1x sights.
SIGHT_NAMES = {1.0: "1X SIGHT", 2.5: "MAGNIFIED 2.5X", 3.5: "TELESCOPIC 3.5X"}
LATE_FROM, LATE_SPAN = 8, 6       # 'end of spray' tuning starts at shot 9 and is fully on from shot 15


def sight_label(z):
    return SIGHT_NAMES.get(float(z)) or f"SCOPE {float(z):g}X"


def late_ramp(i):
    """0 for the first 8 shots, then up to 1 by shot 15."""
    return min(1.0, max(0.0, (i - LATE_FROM) / LATE_SPAN))


def pretty(key):
    return {"none": "No attachment", "as_measured": "As measured"}.get(key, key.replace("_", " ").title())


class Data:
    def __init__(self, path=None):
        p = Path(path) if path else base_dir() / "data" / "app_data.json"
        self.raw = json.loads(p.read_text(encoding="utf-8"))
        self.weapons = self.raw["weapons"]
        self.loadouts = self.raw["loadouts"]
        self.effects = self.raw.get("effects", {})
        self.overrides = {(o["weapon"], o["attachment"]): o for o in self.raw.get("weapon_effect_overrides", [])}
        self.sides = self.raw["operators"]

    def operators(self, side):
        return self.sides[side]

    def operator_loadout(self, name):
        return self.loadouts.get(name, {"primary": [], "secondary": []})

    # -- attachments ---------------------------------------------------------------------------------
    def options(self, weapon, slot):
        """Attachment keys selectable for this weapon in 'barrel' or 'grip' ([] = none known / none exist)."""
        att = self.weapons[weapon].get("att")
        if not att:
            return []
        return list(att.get("barrels" if slot == BARREL else "grips") or [])

    def sight_options(self, weapon):
        """Zoom levels this weapon can have: always 1x, plus 2.5x / 3.5x when it takes Magnified / Telescopic scopes."""
        zs = [1.0]
        for name in ((self.weapons[weapon].get("att") or {}).get("sights") or []):
            u = name.upper()
            m = re.search(r"(\d+(?:\.\d+)?)X SCOPE", u)
            z = float(m.group(1)) if m else 2.5 if "MAGNIFIED" in u else 3.5 if "TELESCOPIC" in u else None
            if z and z not in zs:
                zs.append(z)
        return sorted(zs)

    def default_attachment(self, weapon, slot):
        att = self.weapons[weapon].get("att") or {}
        return (att.get("default") or {}).get(slot)

    def effect(self, weapon, slot, key):
        """(vertical multiplier, horizontal multiplier, first-shot multiplier, known?) of one attachment on one weapon.
        The first-shot multiplier applies to shot 1 only (muzzle brake)."""
        full = f"{slot}.{key}"
        o = self.overrides.get((weapon, full))
        e = self.effects.get(full)
        src = o or (e and {"vertical": e["v"], "horizontal": e["h"], "first": e.get("first")})
        if key == "none" and not src:
            return 1.0, 1.0, 1.0, True
        if not src:
            return 1.0, 1.0, 1.0, False
        v, h, f = src.get("vertical"), src.get("horizontal"), src.get("first")
        known = v is not None or h is not None or f is not None
        return (1.0 if v is None else float(v)), (1.0 if h is None else float(h)), (1.0 if f is None else float(f)), known

    def factor(self, weapon, choice):
        """choice = {'barrel': key|None, 'grip': key|None}  (None = the weapon's default, i.e. as measured).
        Returns (vertical factor, horizontal factor, first-shot factor, notes[]) relative to the default the sheet was
        measured with."""
        fv = fh = f1 = 1.0
        notes = []
        for slot in (BARREL, GRIP):
            sel = (choice or {}).get(slot)
            if sel is None:
                continue
            base = self.default_attachment(weapon, slot)
            sv, sh, sf, sk = self.effect(weapon, slot, sel)
            if base is None:
                bv, bh, bf, bk = 1.0, 1.0, 1.0, True      # default unknown: assume the measurement had nothing on
                notes.append(f"{SLOT_LABEL[slot].title()}: default unknown, compared against no attachment")
            else:
                bv, bh, bf, bk = self.effect(weapon, slot, base)
            if sel == base:
                continue
            if not (sk and bk):
                notes.append(f"{pretty(sel)}: no recoil numbers known, counted as no change")
            fv *= sv / bv if bv else 1.0
            fh *= sh / bh if bh else 1.0
            f1 *= sf / bf if bf else 1.0
        return fv, fh, f1, notes


@dataclass
class Plan:
    """Everything the engine needs for ONE weapon: the shots (time, kick yaw deg, kick pitch deg) already scaled for the
    chosen attachments.  The counter is the opposite of the kick."""
    name: str
    auto: bool
    shots: list = field(default_factory=list)          # [(t_seconds, kick_yaw_deg, kick_pitch_deg)]
    interval: float = 0.1
    usable: str = "good"
    notes: list = field(default_factory=list)


def make_plan(data: Data, weapon: str, choice=None) -> Plan:
    w = data.weapons[weapon]
    fv, fh, f1, notes = data.factor(weapon, choice)
    shots = [(s["t"], s["yaw"] * fh * (f1 if i == 0 else 1.0), s["pitch"] * fv * (f1 if i == 0 else 1.0))
             for i, s in enumerate(w["pattern"])]
    ts = [b[0] - a[0] for a, b in zip(shots, shots[1:]) if b[0] - a[0] > 0]
    interval = statistics.median(ts) if ts else 60.0 / (w["rpm"] or 600.0)
    return Plan(weapon, w["fire_type"] in AUTO_FIRE, shots, interval, w["usable"], notes)


def path_points(plan: Plan):
    """Cumulative view path (yaw deg, pitch deg) after each shot, starting at 0,0 - used by the picture."""
    x = y = 0.0
    pts = [(0.0, 0.0)]
    for _, dy, dp in plan.shots:
        x += dy
        y += dp
        pts.append((x, y))
    return pts


def to_counts(plan: Plan, deg_per_count_x, deg_per_count_y, strength=1.0):
    """[(t, mouse dx, mouse dy)] floats.  Counter = opposite of the kick: view right kick -> mouse left;
    view up kick -> mouse down (dy positive).  strength = one number, or (sideways, up/down)."""
    sx, sy = strength if isinstance(strength, (tuple, list)) else (strength, strength)
    bias = float(getattr(plan, "side_bias", 0.0))      # deg per shot, + = pull the mouse right, - = pull left
    late = float(getattr(plan, "late", 0.0))           # extra pull-down for the end of the spray (+0.1 = 10 % more)
    return [(t, (-yaw * sx + bias) / deg_per_count_x, pitch * sy * (1.0 + late * late_ramp(i)) / deg_per_count_y)
            for i, (t, yaw, pitch) in enumerate(plan.shots)]


# ------------------------------------------------------------------------------------------ settings ---
DEFAULTS = {
    "deg_per_count_x": None, "deg_per_count_y": None, "calib_quality": "", "strength_x": 0, "strength_rev": 5, "dpi": None, "hip_x": None,
    "hip_y": None, "ads": None, "msu": 0.02, "ads_mu": 0.02, "hip_dpc_x": None, "hip_dpc_y": None, "res": "", "strength": 100,
    "ads_only": True, "follow_slots": True, "lag_ms": 6, "auto_side": False, "weapon_gain": {}, "side_bias": {}, "beep": True,
    "late_gain": {}, "sight_pick": {}, "ads_zoom": {}, "overlay": False, "start_on": False, "force_mode": False,
    "side": "attack", "operator": None, "slot": "primary", "weapon_pick": {}, "attach_pick": {}, "use_anyway": [],
    "gun_off": [], "extreme_tuning": {}, "ammo_detector": False,
    # Batch 1 behavior toggles (all opt-in)
    "ramp_up": False,             # first 3 shots: 60/80/95% of full pull, easing in so it feels less robotic
    "jitter": False,              # each shot ±4% deterministic jitter so it isn't a perfectly repeating pattern
    "strict_safety": False,       # refuse to counter unless Pico connected AND ammo detector running
    "burst_detect": False,        # if LMB released by shot 4, don't schedule the later-spray counter
    "status_chip": False,         # always-on-top mini chip showing counter state while in game
    "smoothness": 50,             # 0 = snap, 100 = heavily eased; each shot's counter spread over up to 2.5x the gap
    "continuous_glide": False,    # off: per-shot windows (snappy); on: one smoothed cumulative curve (buttery)
    "glide_lead_ms": 4,           # how many ms the glide starts BEFORE each kick lands, to prevent yank
    # Tunable knobs for Feel toggles
    "jitter_pct": 4,              # ±% random variation per shot when jitter is on
    "burst_shots": 3,             # tap-fire threshold: release by shot N treated as a burst
    # Screen-reading additions
    "auto_gun_detect": False,     # read the gun icon from the HUD and auto-set primary/secondary
    "closed_loop": False,         # measure crosshair drift during a spray and correct in real time
    "closed_loop_gain": 50,       # 0-100: how aggressively to apply the correction (0 off, 100 full)
    "stop_at_bullets_left": False,  # only works with ammo_detector on - stop firing counter at N bullets left
    "stop_bullets_threshold": 5,    # N bullets - counter stops when ammo <= this
    # Learning
    "learn_from_sprays": False,   # after each spray, nudge the gun's per-gun gain toward zero drift
    "learn_rate": 20,             # 0-100: fraction of the measured error to apply per spray
    "learned_history": {},        # weapon -> list of recent drift samples (for display / diagnostics)
    "win_geometry": None,         # [x, y, w, h] - main window position + size restored on launch
}


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except Exception:
        pass
    if s.get("strength_rev") in (3, 4):                     # 2026-12-17: reset every strength once (user asked) and
        s.update({"strength": 100, "strength_x": 0, "weapon_gain": {}, "side_bias": {}, "strength_rev": 5,
                  "lag_ms": 6, "auto_side": False})      # back to the confirmed-working timing
    if not 80 <= float(s.get("strength", 100)) <= 120:      # 0 % turned the whole up/down counter off
        s["strength"] = 100
    s["smoothness"] = max(0, min(100, int(s.get("smoothness", 50) or 0)))
    s["gun_off"] = [x for x in (s.get("gun_off") or []) if isinstance(x, str)]
    # Extreme tuning (opt-in, per-gun): lets gain / end-of-spray go up to 5x for guns the user has flipped on.
    # Normal range is the sensible default.  Migrate the old single-bool setting: if it was on, every gun
    # with a currently-stored out-of-normal-range value stays extreme; everything else starts off.
    raw_extreme = s.get("extreme_tuning")
    if isinstance(raw_extreme, bool):
        if raw_extreme:
            extreme = {k: True for k, v in (s.get("weapon_gain") or {}).items()
                       if abs(float(v) - 1.0) > 0.4}  # anything outside the 0.0-1.4 normal band
            extreme.update({k: True for k, v in (s.get("late_gain") or {}).items() if abs(float(v)) > 0.4})
        else:
            extreme = {}
    else:
        extreme = {str(k): True for k, v in (raw_extreme or {}).items() if v}
    s["extreme_tuning"] = extreme
    def _clamp_map(m, lo_normal, hi_normal, lo_extreme=None, hi_extreme=None):
        out = {}
        for k, v in (m or {}).items():
            try:
                lo = lo_extreme if (lo_extreme is not None and extreme.get(k)) else lo_normal
                hi = hi_extreme if (hi_extreme is not None and extreme.get(k)) else hi_normal
                out[k] = round(max(lo, min(hi, float(v))), 3)
            except Exception:
                pass
        return out
    s["weapon_gain"] = _clamp_map(s.get("weapon_gain"), 0.0, 1.4, 0.0, 5.0)
    s["side_bias"] = _clamp_map(s.get("side_bias"), -0.6, 0.6)
    s["late_gain"] = _clamp_map(s.get("late_gain"), -0.4, 0.4, -4.0, 4.0)
    s["sight_pick"] = {k: float(v) for k, v in (s.get("sight_pick") or {}).items() if 1.0 < float(v) <= 12}
    if s.get("strength_rev") not in (3, 4, 5):  # 2026-12-17: the in-game scale now lives in the data (learned / model)
        s.update({"strength": 100, "strength_x": 0, "strength_rev": 5, "weapon_gain": {}, "side_bias": {}, "lag_ms": 6,
                  "auto_side": False})
    return s


def save_settings(s):
    try:
        settings_path().write_text(json.dumps(s, indent=1), encoding="utf-8")
    except Exception:
        pass
