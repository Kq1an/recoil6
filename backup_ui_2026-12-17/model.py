"""Data + maths of the counter (no windows, no Qt):  weapons, loadouts, attachments, per-shot counter plans."""
import json
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path


def base_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def settings_path() -> Path:
    if getattr(sys, "frozen", False):                      # the packaged exe keeps its settings in %APPDATA%
        import os
        d = Path(os.environ.get("APPDATA") or Path.home()) / "R6Counter"
        d.mkdir(parents=True, exist_ok=True)
        return d / "settings.json"
    return Path(__file__).resolve().parent.parent / "R6Counter_settings.json"


ASSETS = base_dir() / "counter" / "assets"
BARREL, GRIP = "barrel", "grip"
SLOT_LABEL = {"barrel": "BARREL", "grip": "GRIP"}
AUTO_FIRE = ("Full auto",)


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
    return [(t, (-yaw * sx + bias) / deg_per_count_x, pitch * sy / deg_per_count_y) for t, yaw, pitch in plan.shots]


# ------------------------------------------------------------------------------------------ settings ---
DEFAULTS = {
    "deg_per_count_x": None, "deg_per_count_y": None, "calib_quality": "", "strength_x": 0, "strength_rev": 5, "dpi": None, "hip_x": None,
    "hip_y": None, "ads": None, "msu": 0.02, "ads_mu": 0.02, "hip_dpc_x": None, "hip_dpc_y": None, "res": "", "strength": 100,
    "ads_only": True, "follow_slots": True, "lag_ms": 6, "auto_side": False, "weapon_gain": {}, "side_bias": {}, "beep": True,
    "side": "attack", "operator": None, "slot": "primary", "weapon_pick": {}, "attach_pick": {}, "use_anyway": [],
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
    s["weapon_gain"] = {k: v for k, v in (s.get("weapon_gain") or {}).items() if 0.7 <= float(v) <= 1.4}
    s["side_bias"] = {k: v for k, v in (s.get("side_bias") or {}).items() if -0.6 <= float(v) <= 0.6}
    if s.get("strength_rev") not in (3, 4, 5):  # 2026-12-17: the in-game scale now lives in the data (learned / model)
        s.update({"strength": 100, "strength_x": 0, "strength_rev": 5, "weapon_gain": {}, "side_bias": {}, "lag_ms": 6,
                  "auto_side": False})
    return s


def save_settings(s):
    try:
        settings_path().write_text(json.dumps(s, indent=1), encoding="utf-8")
    except Exception:
        pass
