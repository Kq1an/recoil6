"""Reads Siege's own GameSettings.ini and turns the sensitivity settings into degrees per mouse count.

Hip-fire: deg/count = slider x (MouseSensitivityMultiplierUnit / 0.02) x 0.00572958   (community-measured constant,
          = 0.0001 rad per count per slider point at the default multiplier).
Aiming:   community-measured: with 1x sights an ADS value of 50 turns 85.4% as far per count as hip-fire, linear in the
          value and in ADSMouseMultiplierUnit / 0.02.  Ubisoft has not published this part; F6 / F7 / STRENGTH fine-tune."""
import configparser
import os
from pathlib import Path

DEG_PER_COUNT_PER_POINT = 0.00572957795       # at MouseSensitivityMultiplierUnit = 0.02
ADS_1X_AT_50 = 0.854                          # 1x sights: ADS 50 = 85.4% of hip-fire (senscalc.org table)


def candidates():
    homes = [Path.home() / "Documents", Path.home() / "OneDrive" / "Documents"]
    up = os.environ.get("USERPROFILE")
    if up:
        homes.append(Path(up) / "Documents")
    seen, out = set(), []
    for h in homes:
        root = h / "My Games" / "Rainbow Six - Siege"
        if root.is_dir():
            for f in root.glob("*/GameSettings.ini"):
                if f not in seen:
                    seen.add(f)
                    out.append(f)
    return sorted(out, key=lambda f: f.stat().st_mtime, reverse=True)


def read(path=None):
    """Values from GameSettings.ini (newest profile), or {} if it cannot be found."""
    path = Path(path) if path else (candidates() or [None])[0]
    if not path or not Path(path).exists():
        return {}
    cp = configparser.ConfigParser(strict=False, interpolation=None, comment_prefixes=(";", "#"),
                                   inline_comment_prefixes=None)
    cp.read(path, encoding="utf-8-sig")

    def g(sec, key, default, typ=float):
        try:
            return typ(cp.get(sec, key))
        except Exception:
            return default
    specific = g("INPUT", "ADSMouseUseSpecific", 0, int) == 1
    ads = g("INPUT", "ADSMouseSensitivity1x", 50) if specific else g("INPUT", "ADSMouseSensitivityGlobal", 50)
    # per-zoom ADS values ('Advanced' ADS in Siege).  Key names: 1x, 1xHalf = 1.5x, 2x, 2xHalf = 2.5x, 3x, 4x, 5x, 8x, 12x.
    # Today's 3.5x Telescopic has no key of its own; the 3x value is used for it (Siege does not document this).
    zoom = {}
    if specific:
        for z, key in (("1", "1x"), ("1.5", "1xHalf"), ("2", "2x"), ("2.5", "2xHalf"), ("3", "3x"), ("3.5", "3x"),
                       ("4", "4x"), ("5", "5x"), ("8", "8x"), ("12", "12x")):
            v = g("INPUT", "ADSMouseSensitivity" + key, None)
            if v is not None:
                zoom[z] = v
    return {
        "path": str(path),
        "hip_x": g("INPUT", "MouseYawSensitivity", 10), "hip_y": g("INPUT", "MousePitchSensitivity", 10),
        "msu": g("INPUT", "MouseSensitivityMultiplierUnit", 0.02),
        "ads": ads, "ads_specific": specific, "ads_zoom": zoom,
        "ads_mu": g("INPUT", "ADSMouseMultiplierUnit", g("INPUT", "XFactorAiming", 0.02)),
        "res_w": g("DISPLAY_SETTINGS", "ResolutionWidth", 1920, int), "res_h": g("DISPLAY_SETTINGS", "ResolutionHeight", 1080, int),
        "fov": g("DISPLAY_SETTINGS", "DefaultFOV", 85.0), "toggle_aim": g("INPUT", "ToggleAim", 0, int) == 1,
        "window_mode": {0: "fullscreen", 1: "windowed", 2: "borderless"}.get(g("DISPLAY_SETTINGS", "WindowMode", -1, int), ""),
    }


def compute(hip_x, hip_y, ads, msu=0.02, ads_mu=0.02, dpi=None):
    """Degrees per mouse count for hip-fire and aiming (x = across, y = up/down), plus cm per 360 if dpi is given."""
    hx = hip_x * (msu / 0.02) * DEG_PER_COUNT_PER_POINT
    hy = hip_y * (msu / 0.02) * DEG_PER_COUNT_PER_POINT
    pct = ADS_1X_AT_50 * (ads / 50.0) * (ads_mu / 0.02)
    r = {"hip": (hx, hy), "ads": (hx * pct, hy * pct), "ads_pct": pct * 100}
    if dpi:
        r["cm360_hip"] = 2.54 * 360 / (dpi * hx)
        r["cm360_ads"] = 2.54 * 360 / (dpi * hx * pct) if pct else float("inf")
    return r
