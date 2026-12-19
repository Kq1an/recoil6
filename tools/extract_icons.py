"""Cuts every operator tile out of the four reference screenshots (2 attack, 2 defense; the second of each pair
shows the tile that was highlighted in the first).  Output: counter/assets/ops/<side>_<index>.png (88x88, soft edge)
plus the tab icons.   python tools/extract_icons.py <dir with 1.webp .. 4.webp>"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "counter" / "assets"
FRAME = np.array([31, 38, 49])
SIZE = 88          # output tile size; the 72px frame sits in the middle, icon art may overflow it


def frames(a):
    m = (np.abs(a - FRAME).max(axis=2) <= 7).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    return [tuple(int(v) for v in s[:4]) for s in st[1:] if 68 <= s[2] <= 76 and 68 <= s[3] <= 76]


def fit_grid(boxes):
    """x of the 7 columns and y of the 7 rows, fitted to the detected frames (first column/row may be undetected)."""
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    while x0 - 106 >= 20:
        x0 -= 106
    while y0 - 96.2 >= 20:
        y0 -= 96.2
    x0 = float(np.median([b[0] - 106 * round((b[0] - x0) / 106) for b in boxes]))
    y0 = float(np.median([b[1] - 96.2 * round((b[1] - y0) / 96.2) for b in boxes]))
    return [x0 + 106 * c for c in range(7)], [y0 + 96.2 * r for r in range(7)]


def feather(img, edge=0):
    """Pixels connected to the border that match the menu background become transparent."""
    h, w = img.shape[:2]
    ring = np.concatenate([img[:3].reshape(-1, 3), img[-3:].reshape(-1, 3), img[:, :3].reshape(-1, 3), img[:, -3:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    cand = (np.abs(img.astype(int) - bg).max(axis=2) <= 13).astype(np.uint8)
    n, lab, _, _ = cv2.connectedComponentsWithStats(cand, 4)
    border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    clear = np.isin(lab, [l for l in border if l != 0 and cand[lab == l][0] == 1])
    alpha = np.where(clear, 0.0, 1.0).astype(np.float32)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 0.9)
    alpha[:2, :] = alpha[-2:, :] = 0
    alpha[:, :2] = alpha[:, -2:] = 0
    rgba = np.dstack([img, (alpha * 255).astype(np.uint8)])
    return Image.fromarray(rgba, "RGBA")


def tile(a, xs, ys, col, row):
    cx = xs[col] + 36
    cy = ys[row] + 36
    x0, y0 = int(round(cx - SIZE / 2)), int(round(cy - SIZE / 2))
    return a[y0:y0 + SIZE, x0:x0 + SIZE].astype(np.uint8)


def main(src):
    src = Path(src)
    (OUT / "ops").mkdir(parents=True, exist_ok=True)
    ops = json.load(open(ROOT / "data" / "research" / "INPUT_operators.json", encoding="utf-8"))["operators_in_game_order"]
    imgs = {i: np.asarray(Image.open(src / f"{i}.webp").convert("RGB")).astype(int) for i in (1, 2, 3, 4)}
    grids = {i: fit_grid(frames(imgs[i])) for i in imgs}
    # (primary image, image holding the tile that is highlighted in the primary one)
    plan = {"attack": (1, 2), "defense": (3, 4)}
    report = {}
    for side, (main_i, alt_i) in plan.items():
        names = ops[side]
        for idx, name in enumerate(names):
            col, row = idx % 7, idx // 7
            # the highlighted tile in image main_i is the last-but-N one; use the other image for it
            # image main_i highlights tile sel[main_i], image alt_i highlights sel[alt_i]; a highlight's red border
            # bleeds into the tiles beside / above it, so use the image whose highlight is not next to this tile
            sel = {1: 38, 2: 37, 3: 37, 4: 38}
            def bad(img):
                s_ = sel[img]
                return s_ in (idx, idx + 7, idx - 7)
            use = main_i if not bad(main_i) else alt_i
            xs, ys = grids[use]
            t = tile(imgs[use], xs, ys, col, row)
            feather(t).save(OUT / "ops" / f"{side}_{idx:02d}.png")
        report[side] = len(names)
    # tab icons (white with alpha, from the first screenshot)
    a1 = imgs[1]
    def mask(box, bg):
        x0, y0, x1, y1 = box
        crop = a1[y0:y1, x0:x1]
        lum = crop.mean(axis=2)
        al = np.clip((lum - bg) / (255 - bg), 0, 1)
        out = np.dstack([np.full(lum.shape, 255), np.full(lum.shape, 255), np.full(lum.shape, 255), (al * 255)])
        return Image.fromarray(out.astype(np.uint8), "RGBA")
    mask((198, 20, 236, 56), 110).save(OUT / "swords.png")
    mask((316, 28, 342, 60), 45).save(OUT / "rook.png")
    print("tiles written:", report)


if __name__ == "__main__":
    main(sys.argv[1])
