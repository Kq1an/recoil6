"""Data + maths checks for the counter app (no game, no window)."""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from counter import model, winput as W
from counter.engine import Engine


def test_every_operator_has_usable_plans():
    d = model.Data()
    sides = {s: len(v) for s, v in d.sides.items()}
    assert sides == {"attack": 39, "defense": 39}, sides
    names = set()
    for side in d.sides.values():
        for o in side:
            lo = d.operator_loadout(o["name"])
            assert lo["primary"] or lo["secondary"], o["name"]
            for slot in ("primary", "secondary"):
                for w in lo[slot]:
                    assert w in d.weapons, (o["name"], w)
                    names.add(w)
            assert (model.ASSETS / "ops" / f"{o['icon']}.png").exists(), o["icon"]
    assert names == set(d.weapons), set(d.weapons) ^ names          # every measured weapon can be picked by someone
    for w in d.weapons:
        plan = model.make_plan(d, w)
        assert plan.shots and plan.shots[0][0] == 0.0
        assert all(b[0] >= a[0] for a, b in zip(plan.shots, plan.shots[1:])), w


def test_counts_cancel_the_recorded_movement():
    d = model.Data()
    for w in ("416-C Carbine", "AK-74M", "1911 TACOPS"):
        plan = model.make_plan(d, w)
        dpc = 0.03
        c = model.to_counts(plan, dpc, dpc, 1.0)
        # mouse counts * degrees per count must undo the kick (view right kick -> mouse left, view up kick -> mouse down)
        assert abs(sum(x for _, x, _ in c) * dpc + sum(s[1] for s in plan.shots)) < 1e-6
        assert abs(sum(y for _, _, y in c) * dpc - sum(s[2] for s in plan.shots)) < 1e-6


def test_attachment_factors():
    d = model.Data()
    w = "416-C Carbine"                         # default not captured: compared with nothing fitted
    assert d.default_attachment(w, "grip") is None
    fv, fh, f1, _ = d.factor(w, {"grip": "vertical_grip"})
    assert math.isclose(fv, 0.8) and math.isclose(fh, 1.0) and math.isclose(f1, 1.0)
    fv, fh, f1, _ = d.factor(w, {"barrel": "muzzle_brake"})
    assert math.isclose(f1, 0.5) and math.isclose(fv, 1.0)
    fv, fh, f1, _ = d.factor(w, {"barrel": "compensator"})
    assert math.isclose(fh, 0.65) and math.isclose(fv, 1.0)
    assert d.factor(w, None)[:3] == (1.0, 1.0, 1.0)
    # R4-C was recorded with flash hider + vertical grip (read from the loadout screen)
    w = "R4-C"
    assert d.default_attachment(w, "barrel") == "flash_hider" and d.default_attachment(w, "grip") == "vertical_grip"
    assert d.factor(w, {"barrel": "flash_hider", "grip": "vertical_grip"})[:3] == (1.0, 1.0, 1.0)
    fv, fh, f1, _ = d.factor(w, {"barrel": "compensator", "grip": "angled_grip"})
    assert math.isclose(fv, 1 / 0.8 / 0.8) and math.isclose(fh, 0.65)


def test_engine_idles_safely():
    e = Engine()
    sent = []
    W.mouse_move = lambda dx, dy: sent.append((dx, dy))
    e.start()
    time.sleep(0.4)
    e.stop()
    assert not sent and e.status["need_setup"]


def test_extreme_tuning_widens_gain_range():
    """With extreme_tuning on, per-gun gain up to 5.0 survives load; without it, the same value clamps to 1.4."""
    import json, tempfile, os
    from counter import model
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "settings.json"
        orig = model.settings_path
        model.settings_path = lambda: p
        try:
            # extreme off: 3.0 clamps to 1.4
            p.write_text(json.dumps({"weapon_gain": {"M4": 3.0}, "extreme_tuning": False, "strength_rev": 5}))
            s = model.load_settings()
            assert s["weapon_gain"].get("M4") == 1.4, s["weapon_gain"]
            # extreme on: 3.0 stays as 3.0
            p.write_text(json.dumps({"weapon_gain": {"M4": 3.0}, "extreme_tuning": True, "strength_rev": 5}))
            s = model.load_settings()
            assert s["weapon_gain"].get("M4") == 3.0, s["weapon_gain"]
            # extreme on, 7.0 above the 5.0 ceiling: clamps to 5.0
            p.write_text(json.dumps({"weapon_gain": {"M4": 7.0}, "extreme_tuning": True, "strength_rev": 5}))
            s = model.load_settings()
            assert s["weapon_gain"].get("M4") == 5.0, s["weapon_gain"]
            # late_gain same story: -2.0 survives with extreme on, clamps to -0.4 with it off
            p.write_text(json.dumps({"late_gain": {"M4": -2.0}, "extreme_tuning": True, "strength_rev": 5}))
            s = model.load_settings()
            assert s["late_gain"].get("M4") == -2.0, s["late_gain"]
            p.write_text(json.dumps({"late_gain": {"M4": -2.0}, "extreme_tuning": False, "strength_rev": 5}))
            s = model.load_settings()
            assert s["late_gain"].get("M4") == -0.4, s["late_gain"]
        finally:
            model.settings_path = orig


def test_extreme_tuning_is_per_gun():
    """Per-gun form: M4 extreme on, AK normal. M4's 3.0 survives; AK's 3.0 clamps to 1.4."""
    import json, tempfile
    from counter import model
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "settings.json"
        orig = model.settings_path
        model.settings_path = lambda: p
        try:
            p.write_text(json.dumps({
                "weapon_gain": {"M4": 3.0, "AK-12": 3.0},
                "extreme_tuning": {"M4": True},
                "strength_rev": 5,
            }))
            s = model.load_settings()
            assert s["weapon_gain"].get("M4") == 3.0, s["weapon_gain"]
            assert s["weapon_gain"].get("AK-12") == 1.4, s["weapon_gain"]
            # extreme_tuning survives as a dict (not coerced back to a bool)
            assert isinstance(s["extreme_tuning"], dict) and s["extreme_tuning"].get("M4") is True
            assert "AK-12" not in s["extreme_tuning"]
        finally:
            model.settings_path = orig


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
