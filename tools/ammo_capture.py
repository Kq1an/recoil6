"""Burst-captures the whole screen at the monitor's refresh rate.

Two-phase capture so writing to disk doesn't bottleneck the frame rate:
  1. During F6-hold: grab raw pixel buffers into RAM only (very fast).
  2. On release: write PNGs to disk in one batch.

Usage:  python tools/ammo_capture.py
  - alt-tab to Siege with your gun equipped
  - hold F6 while you fire (press F6 to start capturing, release to stop)
  - press ESC any time to quit; the folder is wiped on quit

Capture is bounded (~2000 frames max) in case F6 gets stuck.  Output goes to
%TEMP%\\r6_ammo_capture\\<timestamp>\\frame_000001.png (full-screen for the first run so we can pick
the ammo-counter rect).  Prints the folder path on start and on exit.
"""
import ctypes
import os
import shutil
import sys
import tempfile
import time

import mss

user32 = ctypes.windll.user32
VK_F6 = 0x75
VK_ESCAPE = 0x1B
MAX_FRAMES = 2000


def refresh_hz():
    """Primary monitor refresh rate via EnumDisplaySettingsW."""
    dm = (ctypes.c_ubyte * 220)()
    user32.EnumDisplaySettingsW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ubyte * 220)]
    user32.EnumDisplaySettingsW.restype = ctypes.c_int
    if not user32.EnumDisplaySettingsW(None, 0xFFFFFFFF, ctypes.byref(dm)):
        return 60
    # dmDisplayFrequency: DWORD at offset 184 in DEVMODEW
    return int.from_bytes(bytes(dm[184:188]), "little") or 60


def key_held(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def main():
    hz = refresh_hz()
    frame_period = 1.0 / hz
    base = os.path.join(tempfile.gettempdir(), "r6_ammo_capture")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    outdir = os.path.join(base, stamp)
    os.makedirs(outdir, exist_ok=True)
    print(f"Capture at {hz} Hz ({frame_period * 1000:.2f} ms per frame)")
    print(f"Saving full-screen PNGs to {outdir}")
    print("HOLD F6 while you fire a mag.  ESC = quit (wipes the folder).")
    print()

    frames = []                                 # list of (bgra bytes, size)
    size = None
    escaped = False
    try:
        with mss.mss() as sct:
            mon = sct.monitors[1]
            waiting = True
            t_start = None
            last_frame_t = 0.0
            while True:
                if key_held(VK_ESCAPE):
                    print("\nESC - wiping and exiting")
                    escaped = True
                    break
                if waiting:
                    if key_held(VK_F6):
                        waiting = False
                        t_start = time.perf_counter()
                        last_frame_t = 0.0
                        print("Capturing to RAM (hold F6 to continue, release to stop)...")
                        continue
                    time.sleep(0.01)
                    continue
                if not key_held(VK_F6):
                    dur = time.perf_counter() - t_start
                    print(f"\nF6 released after {dur:.2f} s and {len(frames)} frames (~{len(frames) / dur:.0f} fps).")
                    break
                now = time.perf_counter()
                if now - last_frame_t < frame_period:
                    continue                    # busy-wait is fine at 240 Hz; sleep would overshoot
                last_frame_t = now
                img = sct.grab(mon)
                frames.append((bytes(img.rgb), img.size))
                size = img.size
                if len(frames) >= MAX_FRAMES:
                    print(f"\nHit {MAX_FRAMES}-frame cap - stopping to protect the disk.")
                    break
    finally:
        if escaped:
            shutil.rmtree(outdir, ignore_errors=True)
            print(f"wiped {outdir}")
            return
        if frames:
            print(f"Writing {len(frames)} PNGs to {outdir} ...")
            w, h = size
            # keep every Nth frame if we captured more than ~400 so the user doesn't drown in files;
            # 400 frames at 240 Hz = ~1.7 s of footage which is already more than a full-auto spray.
            step = max(1, len(frames) // 400)
            kept = 0
            for i in range(0, len(frames), step):
                rgb, s = frames[i]
                mss.tools.to_png(rgb, s, output=os.path.join(outdir, f"frame_{i:06d}.png"))
                kept += 1
            print(f"wrote {kept} / {len(frames)} frames ({'every one' if step == 1 else f'every {step}th'})")
            print(f"  folder: {outdir}")


if __name__ == "__main__":
    main()
