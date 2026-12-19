"""Merges everything the app needs into ONE file: data/app_data.json
   recoil.json (measured sheet) + loadouts (verified by research, else the checklist workbook) + attachments + effects.
Safe to run at any stage: missing research files are skipped and reported.   python build_app_data.py"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
D = ROOT / "data"
R = D / "research"
F_PX = 540 / math.tan(math.radians(42.5))           # focal length in px for the 85 degree vertical FOV at 1080p

PRETTY = {"flash_hider": "Flash Hider", "compensator": "Compensator", "muzzle_brake": "Muzzle Brake",
          "suppressor": "Suppressor", "extended_barrel": "Extended Barrel", "vertical_grip": "Vertical Grip",
          "angled_grip": "Angled Grip", "none": "None", "laser": "Laser"}


def jload(p):
    return json.load(open(p, encoding="utf-8")) if Path(p).exists() else None


def pretty(k):
    return PRETTY.get(k) or k.replace("_", " ").title()


def to_degrees(pattern):
    """Cumulative on-screen px -> camera angle (atan at the crosshair), per-shot kick in degrees. + = right / up."""
    out, cx, cy, ax, ay = [], 0.0, 0.0, 0.0, 0.0
    for s in pattern:
        cx += s["kx"]
        cy += s["ky"]
        nx, ny = math.degrees(math.atan(cx / F_PX)), math.degrees(math.atan(cy / F_PX))
        out.append({"t": s["t"], "yaw": round(nx - ax, 4), "pitch": round(ny - ay, 4)})
        ax, ay = nx, ny
    return out


MODEL_ZONE, MODEL_LATE = 16.0, 1.0      # picked with tools/fit_model.py against the guns learned in game


def norm(s_):
    """Same file-name key as vision.norm: no accents, lower case, letters and digits only."""
    import unicodedata
    s_ = "".join(ch for ch in unicodedata.normalize("NFKD", s_) if not unicodedata.combining(ch))
    return "".join(ch for ch in s_.lower() if ch.isalnum())


def smooth_keep_total(c):
    """5-shot average from shot 2 on (the first shot is a real bigger kick), same total as before."""
    c = [float(v) for v in c]
    if len(c) < 4:
        return c
    sm = c[:1] + [sum(c[max(1, i - 2):i + 3]) / len(c[max(1, i - 2):i + 3]) for i in range(1, len(c))]
    tot, tsm = sum(c[1:]), sum(sm[1:])
    if abs(tsm) > 1e-9:
        sm = sm[:1] + [v * tot / tsm for v in sm[1:]]
    return sm


def early_side(pattern):
    """Recorded sideways movement per shot over the first 12 shots (deg, + = right)."""
    head = pattern[:12]
    return math.degrees(math.atan(sum(s_["kx"] for s_ in head) / F_PX)) / max(1, len(head))


def fit_line(pairs):
    """Least squares y = a + b x (falls back to the mean when there is too little data)."""
    if len(pairs) < 4:
        return (sum(y for _, y in pairs) / len(pairs) if pairs else 0.0), 0.0
    n = len(pairs)
    mx = sum(x for x, _ in pairs) / n
    my = sum(y for _, y in pairs) / n
    vx = sum((x - mx) ** 2 for x, _ in pairs)
    b = sum((x - mx) * (y - my) for x, y in pairs) / vx if vx > 1e-12 else 0.0
    return my - b * mx, b


def side_factor(pattern):
    """Recordings that swing a lot sideways early on under-read the climb (learned in game: AK-12 1.18x, M4 1.26x,
    AK-74M 1.35x, Commando 9 1.59x; guns with little sideways ~1.0x).  Fit: 1 + 0.34 x (sideways/up - 0.5), max 1.6."""
    head = pattern[:12]
    up = sum(max(0.0, s_["ky"]) for s_ in head)
    if up <= 1e-6:
        return 1.0
    ratio = sum(abs(s_["kx"]) for s_ in head) / up
    return min(1.6, 1.0 + 0.34 * max(0.0, ratio - 0.5))


def predict_counter(r, n, zone=16.0, late=1.0, drop=0.45):
    """Up/down counter (deg per shot) for a full magazine from a recording's per-shot climb r (deg).
    In-game learning (16 guns) showed: the recording is right (~0.97x) for the first stretch; then the view hits
    Siege's look-up limit and the recording flattens or even drops - but with the counter on, the gun keeps climbing
    at about its early rate for the whole magazine (learned / early rate = 1.0 median).  So: keep the recording until
    it has climbed `zone` degrees OR its climb collapses below `drop` x the early rate, then continue at the early
    rate up to the magazine size."""
    import statistics
    r = [float(v) for v in r]
    if len(r) < 3:
        return r + [0.0] * max(0, n - len(r))
    head = r[1:min(9, len(r))]
    e = statistics.median(head)
    if e <= 0.05:                                    # no real climb in the recording at all
        return r + [0.0] * max(0, n - len(r))
    cum, k0 = r[0], None
    for i in range(1, len(r)):
        w3 = sum(r[max(1, i - 1):i + 2]) / len(r[max(1, i - 1):i + 2])
        if cum >= zone or (i >= 3 and cum >= 10.0 and w3 < drop * e):    # a collapse only counts once the view
                                                                          # has climbed a fair way (ACS12 just fades)
            k0 = i
            break
        cum += r[i]
    if k0 is None:                                   # recording covers the whole spray cleanly
        out = r + [statistics.median(r[-8:]) * late] * max(0, n - len(r))
        return smooth_keep_total(out)
    steady = statistics.median(r[1:k0]) * late
    return smooth_keep_total(r[:k0]) + [steady] * max(0, n - k0)


def clean_auto(pattern, mag):
    """Full-auto recordings end with rows where the gun had already stopped (the view settles back DOWN) and have
    noisy single shots.  Cut that tail, smooth the shot-to-shot noise (5-shot average, same total), and continue the
    gun's steady climb up to the magazine size so a full spray is covered.  Returns (pattern, info)."""
    import statistics
    ky = [s["ky"] for s in pattern]
    n = len(ky)
    m = statistics.median(ky[:max(4, n // 2)])
    if m <= 2.0:                                 # no clear climb: leave it alone
        return pattern, {"kept": n, "cut": 0, "extended": 0, "note": "no clear climb, left as recorded"}
    end = n
    while end > 4 and ky[end - 1] < 0.35 * m:
        end -= 1
    kept = [dict(s) for s in pattern[:end]]
    for key in ("ky", "kx"):
        raw = [s[key] for s in kept]
        sm = raw[:2] + [sum(raw[max(2, i - 2):i + 3]) / len(raw[max(2, i - 2):i + 3]) for i in range(2, len(raw))]
        tail_raw, tail_sm = sum(raw[2:]), sum(sm[2:])
        if len(raw) > 2 and abs(tail_sm) > 1e-6:
            sm = sm[:2] + [v * tail_raw / tail_sm for v in sm[2:]]
        for s_, v in zip(kept, sm):
            s_[key] = round(v, 2)
    dts = [b["t"] - a["t"] for a, b in zip(kept, kept[1:])]
    dt = statistics.median(dts) if dts else 0.08
    target = max(n, mag or 0)
    return kept, {"kept": end, "cut": n - end, "extended": target - end, "dt": round(dt, 4)}


def extend_degrees(deg, info):
    """Continue the steady climb (in DEGREES, the same angle every shot) up to the magazine size."""
    import statistics
    if not info or info.get("extended", 0) <= 0:
        return deg
    last = deg[-min(8, len(deg)):]
    p = statistics.median([s["pitch"] for s in last])
    y = sum(s["yaw"] for s in last) / len(last)
    out = list(deg)
    for _ in range(info["extended"]):
        out.append({"t": round(out[-1]["t"] + info["dt"], 4), "yaw": round(y, 4), "pitch": round(p, 4)})
    info["steady_deg"] = round(p, 3)
    return out


def main():
    rec = jload(D / "recoil.json")["weapons"]
    ops_in = jload(R / "INPUT_operators.json")
    notes = []
    ver = jload(R / "loadouts_verified.json")
    if ver:
        loadouts = {o: {"primary": v["primary"], "secondary": v["secondary"], "status": v.get("status", ""),
                        "other": v.get("other_weapons", [])} for o, v in ver["operators"].items()}
        notes.append("loadouts: verified by research")
    else:
        loadouts = {o: dict(v, status="workbook_only") for o, v in ops_in["workbook_loadouts"].items()}
        notes.append("loadouts: WORKBOOK ONLY (research not merged yet)")

    prim = jload(R / "attachments_primary.json") or {}
    sec = jload(R / "attachments_secondary.json") or {}
    att = {**prim, **sec}
    notes.append(f"attachments: {len(att)} of {len(rec)} weapons have data")
    eff_raw = jload(R / "attachment_effects.json")
    effects = {}
    if eff_raw:
        for k, v in eff_raw.get("effects", {}).items():
            effects[k] = {"v": v.get("vertical"), "h": v.get("horizontal"), "other": v.get("other", ""),
                          "confidence": v.get("confidence", "low"), "applies_to": v.get("applies_to", "")}
            # the muzzle brake is a "first shot" effect (Ubisoft Y8S1: first-shot kick -50%); the research file keeps the
            # number in its text, so it is encoded here explicitly
            if k == "barrel.muzzle_brake" and "first" in (v.get("other", "") + v.get("quote_or_evidence", "")).lower():
                effects[k]["first"] = 0.5
        notes.append(f"effects: {len(effects)} attachment types, "
                     f"{sum(1 for e in effects.values() if e['v'] is not None or e['h'] is not None)} with numbers")
    overrides = (eff_raw or {}).get("per_weapon_overrides", [])

    raw = jload(ROOT / "output" / "recoil_data.json") or {}
    mags = {v.get("weapon"): v.get("magazine_read") for v in raw.values() if isinstance(v, dict)}
    weapons = {}
    modelled = []
    for name, w in rec.items():
        a = att.get(name, {})
        deg = to_degrees(w["pattern"])
        info = None
        # full-auto only: semi-autos/shotguns kick several degrees per click and were only checked on full-autos,
        # so they keep their recording exactly as measured
        if w["fire_type"] == "Full auto" and w["usable"] != "unreliable" and len(deg) >= 3:
            n = max(len(deg), int(mags.get(name) or 0))
            sf = side_factor(w["pattern"])
            pr = [v * sf for v in predict_counter([s_["pitch"] for s_ in deg], n, zone=MODEL_ZONE, late=MODEL_LATE)]
            ts = [s_["t"] for s_ in deg]
            gaps = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
            dt = gaps[len(gaps) // 2] if gaps else 0.08
            while len(ts) < len(pr):
                ts.append(round(ts[-1] + dt, 4))
            deg = [{"t": ts[i], "yaw": deg[i]["yaw"] if i < len(deg) else 0.0, "pitch": round(pr[i], 4)} for i in range(len(pr))]
            info = {"recorded_shots": len(w["pattern"]), "shots": len(pr), "side_factor": round(sf, 3)}
            modelled.append(name)
        weapons[name] = {
            "slot": w["slot"], "fire_type": w["fire_type"], "rpm": w["rpm_measured"] or w["rpm_sheet"],
            "trigger": w["trigger"], "usable": w["usable"], "cautions": w["cautions"], "tested_on": w["tested_on"],
            "note": w.get("note", ""), "pattern": deg, "clean": info,
            "px_total": [round(sum(s["kx"] for s in w["pattern"]), 1), round(sum(s["ky"] for s in w["pattern"]), 1)],
            "att": {"barrels": a.get("barrels") or [], "grips": a.get("grips") or [],
                    "underbarrels": a.get("underbarrels") or [], "sights": a.get("sights") or [],
                    "default": a.get("default") or {},
                    "fixed": a.get("fixed", ""), "confidence": a.get("confidence", "none")} if a else None,
        }
    # up/down counter LEARNED in game (tools/learn.py) replaces the recording for that gun; every other gun gets the
    # in-game scale measured on the M4 (the recordings read the climb ~1.35x too low)
    learned_n = 0
    for name, wd in weapons.items():
        L = jload(D / "learned" / f"{norm(name)}.json")
        if L and L["sprays"][-1]["max_off_deg"] > 6.0:        # did not settle in game: keep the recording
            notes.append(f"learned counter for {name} not used (last spray drifted {L['sprays'][-1]['max_off_deg']} deg)")
            L = None
        if L:
            c = smooth_keep_total(L["counter_pitch_deg"])
            mag = mags.get(name) or len(c)
            if len(c) < mag:                               # learned on the first part of a long magazine only
                steady = sorted(c[-8:])[len(c[-8:]) // 2]
                c = c + [steady] * (mag - len(c))
            yaws = [s_["yaw"] for s_ in wd["pattern"]]
            wd["pattern"] = [{"t": round(i * L["dt"], 4), "yaw": yaws[i] if i < len(yaws) else 0.0, "pitch": round(v, 4)}
                             for i, v in enumerate(c)]
            wd["learned"] = {"sprays": L["sprays"], "operator": L["operator"]}
            learned_n += 1
        else:
            wd["learned"] = None
    notes.append(f"learned in game: {learned_n} guns; {len(modelled) - learned_n} more use the recording up to the "
                 f"look-up limit and then their early climb rate (tools/fit_model.py)")
    # sideways: with the counter holding the view level, each gun drifts sideways by about the same amount every spray
    # (in-game sprays in data/learned).  Learned guns get their measured drift as the default pull (opposite way);
    # others get a fit from their recording's early sideways (recordings swinging >0.8 deg/shot were unreliable there).
    pairs = []
    for name, wd in weapons.items():
        L = jload(D / "learned" / f"{norm(name)}.json")
        if L:
            drift = sum(sp["end_side_deg"] for sp in L["sprays"]) / len(L["sprays"]) / L["shots"]
            wd["side_default"] = round(-drift, 3)
            rx = early_side(rec[name]["pattern"])
            if abs(rx) <= 0.8:
                pairs.append((rx, drift))
    a_, b_ = fit_line(pairs)
    for name, wd in weapons.items():
        if "side_default" in wd or wd["fire_type"] != "Full auto" or wd["usable"] == "unreliable":
            wd.setdefault("side_default", 0.0)
            continue
        rx = early_side(rec[name]["pattern"])
        wd["side_default"] = round(-(a_ + (b_ * rx if abs(rx) <= 0.8 else 0.0)), 3)
    notes.append(f"sideways default: learned drift for {len(pairs)}+ guns, others drift = {a_:+.3f} + {b_:.2f} x recorded")
    # defaults read from the game's own loadout screen (build_defaults.py) beat researched ones
    cap = jload(R / "defaults_captured.json") or {}
    for name, c in cap.items():
        if name in weapons and weapons[name]["att"] is not None:
            dflt = dict(weapons[name]["att"]["default"] or {})
            dflt.update({k: c[k] for k in ("barrel", "grip", "underbarrel")})
            weapons[name]["att"]["default"] = dflt
    notes.append(f"defaults captured from loadout screenshots: {len(cap)} weapons")
    # the app only needs to know the sides + icon names
    operators = {}
    for side in ("attack", "defense"):
        operators[side] = [{"name": n, "icon": f"{side}_{i:02d}"} for i, n in enumerate(ops_in["operators_in_game_order"][side])]

    # sanity report
    all_names = [o["name"] for s in operators.values() for o in s]
    miss_lo = [n for n in all_names if n not in loadouts]
    unknown = sorted({w for v in loadouts.values() for w in v["primary"] + v["secondary"]} - set(weapons))
    unused = sorted(set(weapons) - {w for v in loadouts.values() for w in v["primary"] + v["secondary"]})
    out = {"operators": operators, "loadouts": loadouts, "weapons": weapons, "effects": effects,
           "weapon_effect_overrides": overrides, "pretty": {k: pretty(k) for k in PRETTY}}
    (D / "app_data.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for n in notes:
        print(n)
    print("operators without a loadout:", miss_lo)
    print("loadout weapons unknown to the sheet:", unknown)
    print("weapons nobody can pick:", unused)
    print("app_data.json:", round((D / "app_data.json").stat().st_size / 1024), "KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
