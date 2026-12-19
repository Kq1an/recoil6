"""Extract digit templates (0-9) from an ammo-capture frame folder.

For every frame where we can confidently split the mag number into separate digits, we save each digit as
a small PNG template under counter/ammo_data/digits/<digit>_<src>.png.  Later the runtime matcher compares
every candidate digit against all templates and picks the best match.

We only need ONE clean template per digit to start - more is better for robustness.
"""
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


ROI = (1690, 950, 1820, 1005)                        # (left, top, right, bottom) in a 1920x1080 frame
THRESH_BLACK = (60, 60, 60)                          # all RGB components below this = black digit
THRESH_RED_R = 120                                   # red component minimum for red digits
THRESH_RED_GB = 70                                   # green & blue components max for red digits


def digit_mask(rgb):
    """Boolean mask: True where the pixel is a digit stroke (black or red)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    black = (r < THRESH_BLACK[0]) & (g < THRESH_BLACK[1]) & (b < THRESH_BLACK[2])
    red = (r > THRESH_RED_R) & (g < THRESH_RED_GB) & (b < THRESH_RED_GB)
    return black | red


def digit_boxes(rgb):
    """Return list of digit-shaped blob bboxes (x0,y0,x1,y1) in rgb, left-to-right.

    A digit is: tall (height >= 18 px at 1080p), roughly 1:1 to 4:1 h/w ratio (a '1' is tall-thin).
    Rejects: the ∞ sign (short-wide), the gun icon (huge area), noise (<40 px area).
    """
    from scipy.ndimage import label as _label
    mask = digit_mask(rgb)
    labels, n = _label(mask)
    boxes = []
    for i in range(1, n + 1):
        ys, xs = np.where(labels == i)
        area = len(xs)
        if area < 40 or area > 4000:
            continue
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        w = x1 - x0 + 1
        h = y1 - y0 + 1
        if h < 18:                      # too short, probably noise or ∞ loop
            continue
        if h < w:                       # digits are never wider than tall
            continue
        if h > 5.0 * w:                 # letterbox bar or an artifact
            continue
        boxes.append((x0, y0, x1, y1))
    boxes.sort(key=lambda b: b[0])
    # merge boxes that overlap horizontally (a '5' has two disconnected strokes sometimes)
    merged = []
    for b in boxes:
        if merged and b[0] <= merged[-1][2] - 1:
            lx0, ly0, lx1, ly1 = merged[-1]
            merged[-1] = (min(lx0, b[0]), min(ly0, b[1]), max(lx1, b[2]), max(ly1, b[3]))
        else:
            merged.append(b)
    return merged


def extract_one(frame_path):
    """Return list of (digit_image, bbox) crops for the mag region of this frame."""
    im = np.array(Image.open(frame_path).convert("RGB"))
    roi = im[ROI[1]:ROI[3], ROI[0]:ROI[2]]
    boxes = digit_boxes(roi)
    crops = []
    for (x0, y0, x1, y1) in boxes:
        pad = 2
        y0p, x0p = max(0, y0 - pad), max(0, x0 - pad)
        y1p, x1p = min(roi.shape[0], y1 + pad + 1), min(roi.shape[1], x1 + pad + 1)
        crops.append(roi[y0p:y1p, x0p:x1p])
    return crops


# Hand-labeled: for each frame number we captured, what number is shown.  From ammo_timeline.png.
LABELS = {
    0: 150, 25: 147, 50: 140, 75: 133, 100: 126, 125: 118, 150: 111, 175: 103,
    200: 95, 225: 88, 250: 80, 275: 73, 300: 66, 325: 59, 350: 51,
    375: 43, 400: 36, 425: 28, 450: 21, 475: 13, 500: 5, 525: 0,
}


def main():
    if len(sys.argv) < 2:
        print("usage: ammo_extract_templates.py <capture_folder>")
        return
    src = Path(sys.argv[1])
    out = Path(__file__).resolve().parents[1] / "counter" / "ammo_data" / "digits"
    out.mkdir(parents=True, exist_ok=True)
    kept = {d: 0 for d in "0123456789"}
    for frame_idx, number in LABELS.items():
        f = src / f"frame_{frame_idx:06d}.png"
        if not f.exists():
            print(f"  skip {f.name}: missing")
            continue
        crops = extract_one(f)
        label = str(number)
        if len(crops) != len(label):
            print(f"  skip frame {frame_idx} (number {number}): found {len(crops)} blobs, expected {len(label)}")
            continue
        for d, crop in zip(label, crops):
            tag = "r" if number <= 43 else "k"               # red when low, black otherwise
            n = kept[d]
            kept[d] += 1
            Image.fromarray(crop).save(out / f"{d}_{tag}_{n:02d}.png")
    print()
    print("templates per digit:")
    for d, n in kept.items():
        print(f"  {d}: {n}")
    print(f"written to {out}")


if __name__ == "__main__":
    main()
