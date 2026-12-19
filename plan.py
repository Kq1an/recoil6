"""Reads your checklist workbook (stdlib only) and builds the test queue."""
import re
import xml.etree.ElementTree as ET
import zipfile

import config
from vision import norm

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
Q = "{%s}" % NS["m"]


def _col(ref):
    return re.match(r"[A-Z]+", ref).group(0)


def _read_sheets(path):
    z = zipfile.ZipFile(path)
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            ss.append("".join(t.text or "" for t in si.iter(Q + "t")))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    names = [s.get("name") for s in wb.find("m:sheets", NS)]
    out = {}
    for i, name in enumerate(names, 1):
        rows = []
        root = ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml"))
        for row in root.iter(Q + "row"):
            d = {}
            for c in row.findall("m:c", NS):
                v = c.find("m:v", NS)
                t = c.get("t")
                if t == "s" and v is not None:
                    val = ss[int(v.text)]
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(Q + "t"))
                else:
                    val = v.text if v is not None else ""
                d[_col(c.get("r"))] = val.strip()
            rows.append(d)
        out[name] = rows[1:]            # drop header
    return out


def _split(cell):
    cell = (cell or "").strip()
    if cell in ("", "-"):
        return []
    return [p.strip() for p in cell.split(",") if p.strip()]


def load(path=None):
    """Returns (operators, weapons).
    operators: list of dict(name, side, primaries[], secondaries[])
    weapons:   dict(name -> dict(rpm, fire_type, slot, test_with))"""
    sheets = _read_sheets(path or config.CHECKLIST_XLSX)
    ops = []
    for r in sheets["Test plan"]:
        if not r.get("A"):
            continue
        ops.append({"name": r["A"], "side": "attack" if r.get("C", "").lower().startswith("att") else "defense",
                    "primaries": _split(r.get("D")), "secondaries": _split(r.get("E"))})
    weapons = {}
    for r in sheets["All weapons"]:
        if not r.get("A"):
            continue
        slot = r.get("F", "").lower()
        if slot == "shield":
            continue
        rpm = None
        try:
            rpm = float(r.get("B", ""))
        except ValueError:
            pass
        weapons[r["A"]] = {"rpm": rpm, "fire_type": r.get("D", ""), "slot": slot, "test_with": r.get("G", ""),
                           "who": _split(r.get("I"))}
    return ops, weapons


def build_queue(ops, weapons, grid_order=None):
    """Operators in screen order (attack first, then defense, left-to-right, top-to-bottom).
    A weapon is queued only for the first operator that has it; later duplicates are dropped.
    grid_order: {"attack": [names in grid order], "defense": [...]} from scan-grid; falls back to sheet order."""
    def rank(op):
        order = (grid_order or {}).get(op["side"])
        if order:
            for i, n in enumerate(order):
                if norm(n) == norm(op["name"]):
                    return i
        return 10_000
    ordered = sorted(enumerate(ops), key=lambda p: (0 if p[1]["side"] == "attack" else 1, rank(p[1]), p[0]))
    queue, seen = [], set()
    for _, op in ordered:
        jobs = []
        for slot, names in (("primary", op["primaries"]), ("secondary", op["secondaries"])):
            for w in names:
                if norm(w) in seen:
                    continue
                seen.add(norm(w))
                jobs.append({"weapon": w, "slot": slot})
        if jobs:
            queue.append({"operator": op["name"], "side": op["side"], "jobs": jobs})
    return queue


def coverage_problems(ops, weapons):
    """Sanity check of the workbook itself: every weapon covered exactly once, names consistent."""
    problems = []
    planned = {}
    for op in ops:
        for w in op["primaries"] + op["secondaries"]:
            planned.setdefault(norm(w), []).append(op["name"])
    names = {norm(w): w for w in weapons}
    for k, w in names.items():
        if k not in planned:
            problems.append(f"not in test plan: {w} (sheet says test with {weapons[w]['test_with']})")
    for k in planned:
        if k not in names:
            problems.append(f"in test plan but missing from All weapons sheet: {k}")
    return problems
