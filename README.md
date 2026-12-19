# R6 Counter

A recoil-countering tool for Rainbow Six Siege that pairs a desktop app with a USB microcontroller.

## Intent

**This tool is fully intended for private matches or Shooting Range, and I do not endorse using it in
public matches.** This is purely intended to show people how tools like this work, or just messing
with friends, as the ban risk is minimal. This tool is not modifying or injecting code into the game
files — it is sending inputs via a microcontroller, making it be in the same class of device as a XIM.

## How it works (one paragraph)

The app computes the per-shot counter-pull needed to zero a given gun's recoil, and streams those moves
over USB serial to a small microcontroller. The microcontroller presents itself to Windows as a standard
HID mouse, so the game sees the input as if a second physical mouse were plugged in. No kernel drivers,
no game file modification, no process injection — it's hardware input, same as plugging in a Logitech.

## Supported microcontrollers

**This tool only works with a microcontroller.** Any board with a native-USB chip and CircuitPython
support will work. Confirmed / known-good options:

- Raspberry Pi Pico (RP2040) — ~$5 AUD
- Raspberry Pi Pico 2 (RP2350) — ~$7 AUD
- Seeed XIAO RP2040 — ~$10 AUD, smaller form factor
- Seeed XIAO RP2350 — ~$12 AUD, USB-C, smallest option
- Adafruit KB2040 / QT Py RP2040 — ~$10 AUD
- Arduino Pro Micro / Leonardo (ATmega32u4) — ~$10 AUD, uses Arduino sketch instead of CircuitPython

**Won't work**: ESP32-C3, original ESP32, ESP8266, Arduino Uno/Nano (no native USB-HID).

## Usage

1. Download `R6 Counter.exe` from the latest Release and double-click to run (Windows, no install).
2. Flash your microcontroller with CircuitPython + the firmware in `pico-firmware.zip` (also in
   Releases). Full install steps are inside the zip's README.
3. Plug the microcontroller in. The app auto-detects it — the HID row on the READY page turns green.
4. Open Siege, go to Shooting Range or a private match, fire. The counter does the rest.

## Building from source

```
python -m pip install pyside6 pyserial numpy scipy mss pillow
python run_counter.py
```

To build the single-file exe:

```
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```
