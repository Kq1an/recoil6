# R6 Counter

Recoil-counter tool for personal recoil practice in Rainbow Six Siege private matches.

## What it is

- Desktop app (Windows, Python + PySide6) that reads Siege's recoil patterns for 114 weapons and sends
  per-shot mouse counter-pull moves while you fire.
- Optional HID bridge: a Raspberry Pi Pico or compatible RP2040/RP2350 microcontroller flashed with the
  firmware in `pico/` presents itself as a real USB mouse, so Siege sees the input as a physical device.
- Features: per-gun tuning, screen-reading ammo detector, continuous-glide delivery with lead-time,
  humanized jitter, burst detection, closed-loop drift correction, learning-from-sprays.

## Intended use

Private matches, Shooting Range, personal practice to build muscle memory.  Ubisoft's EULA bans all
recoil-compensation tools; using this in ranked, casual or any match with non-consenting players is
cheating and is on you.

## Running

1. Download the latest `R6 Counter.exe` from Releases.
2. Install the Pico firmware (`pico/README.md`) if you want it to work in private matches.
3. Launch the exe, set your DPI + Siege sensitivity in Settings, pick an operator.

## Building from source

```
python -m pip install pyside6 pyserial numpy scipy mss pillow
python run_counter.py
```

To build the single-file exe:

```
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```

## Status

Works in Shooting Range with software input only.  Needs the Pico HID bridge for private matches
(Siege/BattlEye filters out software-injected input in online modes).
