"""Ammo detector: can it read every frame of the reference capture, and does firing_ok go dry/wet properly."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from counter.ammo import Reader, AmmoTracker, BASE_ROI

import numpy as np
from PIL import Image


REFERENCE = r"C:\Users\user\AppData\Local\Temp\r6_ammo_capture\20261219_110854"
LABELS = {0: 150, 25: 147, 50: 140, 75: 133, 100: 126, 125: 118, 150: 111, 175: 103,
          200: 95, 225: 88, 250: 80, 275: 73, 300: 66, 325: 59, 350: 51,
          400: 36, 425: 28, 450: 21, 475: 13, 500: 5, 525: 0}


def _frame_roi(idx):
    im = np.array(Image.open(f"{REFERENCE}/frame_{idx:06d}.png").convert("RGB"))
    return im[BASE_ROI[1]:BASE_ROI[3], BASE_ROI[0]:BASE_ROI[2]]


def test_reader_loads_all_ten_digits():
    r = Reader()
    assert r.ready(), r.templates
    for d in "0123456789":
        assert d in r.templates and len(r.templates[d]) > 0, (d, r.templates)


def test_reader_reads_the_reference_capture_correctly():
    if not os.path.isdir(REFERENCE):
        print("  skipping: reference capture folder gone")
        return
    r = Reader()
    ok = bad = 0
    misses = []
    for idx, expect in LABELS.items():
        got, conf = r.read_number(_frame_roi(idx))
        if got == expect:
            ok += 1
        else:
            bad += 1
            misses.append((idx, expect, got))
    print(f"  {ok} ok / {bad} miss across {len(LABELS)} labelled frames")
    # at least 18 out of 21 must be correct (allow a few color-transition misreads)
    assert ok >= 18, misses


def test_tracker_firing_ok_follows_ammo_state():
    """Prime the tracker with reads; firing_ok should go False when we hit 0 and True again on reload."""
    t = AmmoTracker()
    t.enabled = True
    # with no reads yet, firing_ok is True (don't block firing when we don't know)
    assert t.firing_ok() is True
    # simulate reads by poking state directly (same path the thread uses)
    with t._lock:
        t._current, t._dry = 30, False
    assert t.firing_ok() is True
    with t._lock:
        t._current, t._dry = 0, True
    assert t.firing_ok() is False
    # reload: number jumps up and dry clears
    with t._lock:
        t._current, t._dry = 30, False
    assert t.firing_ok() is True


def test_disabled_tracker_always_allows_firing():
    t = AmmoTracker()
    t.enabled = False
    assert t.firing_ok() is True
    with t._lock:
        t._current, t._dry = 0, True
    # still True because enabled=False
    assert t.firing_ok() is True


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
