"""Builds RECOIL_REPORT.md, recoil_counter.csv and a pattern picture per weapon from recoil_data.json."""
import csv

import cv2
import numpy as np

import config
from vision import norm


def _plot(rec, path):
    shots = rec.get("shots") or []
    if not shots:
        return
    size, m = 520, 50
    img = np.full((size, size, 3), 24, np.uint8)
    pts = np.array([[0.0, 0.0]] + [[s["total_x_px"], s["total_y_px"]] for s in shots])
    span = max(float(np.abs(pts).max()), 5.0) * 1.15
    sc = (size / 2 - m / 2) / span

    def P(p):
        return int(size / 2 + p[0] * sc), int(size / 2 - p[1] * sc)
    cv2.line(img, (size // 2, 0), (size // 2, size), (60, 60, 60), 1)
    cv2.line(img, (0, size // 2), (size, size // 2), (60, 60, 60), 1)
    for i in range(1, len(pts)):
        c = (int(255 * (1 - i / len(pts))), 200, int(255 * i / len(pts)))
        cv2.line(img, P(pts[i - 1]), P(pts[i]), (120, 120, 120), 1)
        cv2.circle(img, P(pts[i]), 4, c, -1)
    cv2.circle(img, P(pts[0]), 5, (255, 255, 255), 1)
    cv2.putText(img, f"{rec['weapon']}  view path (px at crosshair)  span +/-{span:.0f}", (8, 18),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)
    cv2.putText(img, "up = view rises, right = view turns right", (8, size - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, (160, 160, 160), 1, cv2.LINE_AA)
    cv2.imwrite(str(path), img)


def caution(r):
    """Reasons a result should be treated with care (empty = fine)."""
    why = []
    mag = r.get("magazine_read")
    if r["total_y_px"] > 900 or r["total_y_px"] < -30:
        why.append("implausible vertical total")
    if r["fire_type"] == "Pump":
        why.append("pump: aim breaks after every shot, numbers unreliable")
    if r["shot_time_source"] == "rpm_grid":
        why.append("kicks unclear, shot timing from RPM")
    if mag and r["shots_measured"] < 0.8 * mag and r["fire_type"].lower().startswith("full"):
        why.append(f"only {r['shots_measured']} of {mag} shots")
    return why


def write(data, weapons):
    out = config.OUT
    (out / "plots").mkdir(parents=True, exist_ok=True)
    recs = list(data.values())
    ok = [r for r in recs if r.get("status") in ("ok", "low_fps")]
    bad = [r for r in recs if r.get("status") not in ("ok", "low_fps")]
    tested = {norm(r["weapon"]) for r in ok}
    todo = [w for w in weapons if norm(w) not in tested]

    L = ["# Recoil data sheet", "",
         "Per-shot view movement for each weapon, measured while aiming. **x + = view moves right, y + = view moves up.** "
         "*Kick* = how far one shot moved the view; *counter* = the opposite move that brings the view back "
         "(net 0). **px** = pixels at the crosshair on a 1920x1080 screen. Degrees are true camera angles "
         "(vertical FOV 85).", "",
         f"**{len(ok)} of {len(weapons)} weapons recorded**" + (f", {len(bad)} failed" if bad else "") + ".", "",
         "## Summary", "",
         "| Weapon | Slot | Tested on | Fire type | RPM sheet | RPM measured | Shots | Total up px | Total right px | Counter y px | Counter x px | FOV | Quality |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(ok, key=lambda r: (r["slot"], r["weapon"].lower())):
        fov = f"{r.get('fov_vertical_deg', r.get('fov_vertical_deg_measured', config.FOV_VERTICAL_DEG)):.0f}"
        L.append(f"| {r['weapon']} | {r['slot']} | {r['operator']} | {r['fire_type']} | {r.get('rpm_sheet') or '-'} | "
                 f"{r.get('rpm_measured') or '-'} | {r['shots_measured']} | {r['total_y_px']:.1f} | "
                 f"{r['total_x_px']:.1f} | {r['total_counter_y_px']:.1f} | {r['total_counter_x_px']:.1f} | {fov} | "
                 f"{r['status']} ({r['shot_time_source']}, {r['unique_fps']:.0f} fps)" + (" **CAUTION: " + "; ".join(caution(r)) + "**" if caution(r) else "") + " |")
    if bad:
        L += ["", "## Failed", ""] + [f"- **{r['weapon']}** ({r.get('operator')}): {r.get('error') or r.get('note') or r.get('status')}" for r in bad]
    if todo:
        L += ["", "## Not yet recorded", ""] + [f"- {w}" for w in todo]

    L += ["", "## Per-shot detail", ""]
    flat = out / "recoil_counter.csv"
    with open(flat, "w", newline="", encoding="utf-8") as fh:
        cw = csv.writer(fh)
        cw.writerow(["weapon", "slot", "operator", "shot", "time_s", "kick_x_px", "kick_y_px", "counter_x_px",
                     "counter_y_px", "total_x_px", "total_y_px", "kick_yaw_deg", "kick_pitch_deg",
                     "counter_yaw_deg", "counter_pitch_deg", "total_yaw_deg", "total_pitch_deg"])
        for r in sorted(ok, key=lambda r: r["weapon"].lower()):
            for s in r["shots"]:
                cw.writerow([r["weapon"], r["slot"], r["operator"], s["n"], s["t_s"], s["kick_x_px"], s["kick_y_px"],
                             s["counter_x_px"], s["counter_y_px"], s["total_x_px"], s["total_y_px"],
                             s["kick_yaw_deg"], s["kick_pitch_deg"], s["counter_yaw_deg"], s["counter_pitch_deg"],
                             s["total_yaw_deg"], s["total_pitch_deg"]])
            _plot(r, out / "plots" / f"{norm(r['weapon'])}.png")
    for r in sorted(ok, key=lambda r: r["weapon"].lower()):
        L += [f"### {r['weapon']} ({r['slot']}, {r['operator']})", "",
              f"{r['fire_type']} | sheet {r.get('rpm_sheet') or '-'} RPM | measured {r.get('rpm_measured') or '-'} RPM | "
              f"trigger: {r['trigger_mode']} | {r.get('aim', 'ADS')} | trace: `{r['trace_csv']}` | picture: `plots/{norm(r['weapon'])}.png`", "",
              "| Shot | Time s | Kick x px | Kick y px | Counter x px | Counter y px | Total x px | Total y px | Counter yaw deg | Counter pitch deg |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for s in r["shots"]:
            L.append(f"| {s['n']} | {s['t_s']:.3f} | {s['kick_x_px']:.2f} | {s['kick_y_px']:.2f} | "
                     f"{s['counter_x_px']:.2f} | {s['counter_y_px']:.2f} | {s['total_x_px']:.1f} | {s['total_y_px']:.1f} | "
                     f"{s['counter_yaw_deg']:.4f} | {s['counter_pitch_deg']:.4f} |")
        L.append("")
    (out / "Recoil_Data_Sheet.md").write_text("\n".join(L), encoding="utf-8")
