"""R6 Counter HID bridge for Raspberry Pi Pico (CircuitPython).

Design:
 - The host app sends 'M dx dy\\n' lines over USB CDC at whatever rate it computes - often 500-1000 Hz.
 - CircuitPython's HID polling is host-driven at ~125 Hz (8 ms), so if we fired a report every incoming
   line the reports would pile up in the endpoint buffer and the host would miss most of them.
 - Instead we ACCUMULATE incoming deltas into (acc_x, acc_y) and let a tight loop fire HID reports as fast
   as the device can send them, each report carrying the current accumulated delta clamped to [-127,127].
 - This way no motion is ever lost: if accumulation gets ahead of HID polling, the next report just
   carries a bigger delta.  Over a spray the integral matches the host's intent exactly.

Protocol (one command per line, terminated by \\n):
  M <dx> <dy>     accumulate dx, dy (signed ints)
  B <btn> <on>    mouse button: 1=left 2=right 3=middle, on: 1=press 0=release
  P               ping - replies "OK\\n"
"""
import board
import digitalio
import supervisor
import time
import usb_cdc
import usb_hid
from adafruit_hid.mouse import Mouse


while not supervisor.runtime.usb_connected:
    time.sleep(0.01)

mouse = Mouse(usb_hid.devices)
led = digitalio.DigitalInOut(board.LED)
led.direction = digitalio.Direction.OUTPUT
led.value = False

serial = usb_cdc.data if usb_cdc.data is not None else usb_cdc.console
buf = bytearray()

# Accumulated host-intent deltas.  The main loop drains them one HID report at a time (max 127 per axis).
acc_x = 0
acc_y = 0
BTN_MAP = {1: Mouse.LEFT_BUTTON, 2: Mouse.RIGHT_BUTTON, 3: Mouse.MIDDLE_BUTTON}


def _sign_clamp(v):
    if v > 127:
        return 127
    if v < -127:
        return -127
    return v


while True:
    # Drain all pending serial input first - don't let the HID report starve.
    n = serial.in_waiting
    if n:
        buf.extend(serial.read(n))
        while b"\n" in buf:
            line, _, rest = buf.partition(b"\n")
            buf = rest
            text = line.strip().decode("ascii", "ignore")
            if not text:
                continue
            try:
                parts = text.split()
                cmd = parts[0]
                if cmd == "M" and len(parts) == 3:
                    acc_x += int(parts[1])
                    acc_y += int(parts[2])
                elif cmd == "B" and len(parts) == 3:
                    btn = BTN_MAP.get(int(parts[1]))
                    if btn is not None:
                        if int(parts[2]):
                            mouse.press(btn)
                        else:
                            mouse.release(btn)
                elif cmd == "P":
                    serial.write(b"OK\n")
            except Exception as ex:
                serial.write(b"ERR " + str(ex).encode("ascii", "ignore") + b"\n")

    # Fire one HID report per loop iteration if there's motion to send.  The host polls at whatever its
    # bInterval allows; each report it collects carries the current accumulated delta.  Reports whose
    # delta would be zero are skipped so the HID stream only has real motion in it.
    if acc_x or acc_y:
        step_x = _sign_clamp(acc_x)
        step_y = _sign_clamp(acc_y)
        try:
            mouse.move(x=step_x, y=step_y)
            acc_x -= step_x
            acc_y -= step_y
        except OSError:
            # USB endpoint busy - try again next loop
            pass
