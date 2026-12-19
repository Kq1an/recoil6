# R6 Counter HID bridge — Pico firmware

Turns a Raspberry Pi Pico / Pico 2 / Seeed XIAO RP2040 / XIAO RP2350 / any native-USB
CircuitPython board into a real USB HID mouse that the R6 Counter app controls over a
USB serial port.

Why: Siege / BattlEye filter software-injected mouse input in private matches. Input
from a real USB mouse is not filtered — because it IS a real mouse to Windows.

## One-time setup

### 1. Flash CircuitPython

Download the right `.uf2` for your board from circuitpython.org/downloads:

- **Raspberry Pi Pico (original)** → "Raspberry Pi Pico"
- **Raspberry Pi Pico 2** → "Raspberry Pi Pico 2"
- **Seeed XIAO RP2040** → "Seeed XIAO RP2040"
- **Seeed XIAO RP2350** → "Seeed XIAO RP2350"
- **Adafruit KB2040 / QT Py RP2040** → matching entry

Then: hold the BOOTSEL button (RP2040 Pico) or BOOT button (XIAO) while plugging the
board into your PC. A drive called `RPI-RP2` appears. Drag the `.uf2` file onto it.
The board reboots; the drive turns into `CIRCUITPY`.

### 2. Install the HID library

Grab the Adafruit CircuitPython bundle (matching your CircuitPython version) from
circuitpython.org/libraries. Open the `.zip`, go into `lib/`, copy the `adafruit_hid`
**folder** onto `CIRCUITPY/lib/` on the board. That's the only library we need.

### 3. Copy our firmware

Copy these two files from this folder onto the `CIRCUITPY` drive:

- `boot.py`      → `CIRCUITPY/boot.py`
- `code.py`      → `CIRCUITPY/code.py`

Eject the drive. **Unplug and replug the board.** (`boot.py` only takes effect after a
hard reset.) The LED lights up briefly, then goes off: the board is ready.

## How to confirm it works

- Windows Device Manager → "Mice and other pointing devices" should list a second HID
  mouse.
- Windows Device Manager → "Ports (COM & LPT)" should list two new USB serial ports.
- Launch R6 Counter — the READY page shows **HID BRIDGE: Pico on COMn · real HID**
  (green). If not plugged in it shows **Not plugged in · using software input**.
- Click TEST MOUSE on the READY page — your pointer slides right then left, driven by
  the Pico.

## Protocol (for debugging over serial)

Any serial terminal at 115200 baud talking to the board's data port:

```
M <dx> <dy>     move mouse by dx, dy   (signed integers)
B <btn> <on>    mouse button: 1=left 2=right 3=middle, on: 1=press 0=release
P               ping - replies "OK"
```

## Updating the firmware later

Just drag a new `code.py` onto `CIRCUITPY` — CircuitPython reboots and runs it. No
re-flashing CircuitPython itself. Keep `boot.py` as-is unless the protocol changes.
