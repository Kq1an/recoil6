"""R6 Counter HID bridge for Raspberry Pi Pico (CircuitPython).

What it does:
 - Appears to Windows as a standard HID mouse (indistinguishable from a real USB mouse)
 - Also appears as a USB CDC serial port
 - Reads lines of the form "dx dy\n" from the serial port and emits real HID mouse
   reports with those relative deltas
 - Clamps each report to [-127, +127] and splits larger moves across multiple reports
 - The on-board LED blinks once per received packet so you can see it working

Protocol (one command per line, terminated by \n):
  M <dx> <dy>     move mouse by dx, dy   (signed ints, screen pixels)
  B <btn> <on>    mouse button: btn 1=left 2=right 3=middle, on 1=press 0=release
  P               ping - replies "OK\n"

Example: PC sends "M 0 10\n" -> Pico sends an HID report (0, 10) to the host.

Install: hold BOOTSEL, plug Pico in, drop the CircuitPython UF2 on the RPI-RP2 drive,
copy this file to CIRCUITPY/code.py and the adafruit_hid folder to CIRCUITPY/lib/.
"""
import board
import digitalio
import supervisor
import sys
import time
import usb_cdc
import usb_hid
from adafruit_hid.mouse import Mouse


# wait for USB enumeration (CircuitPython brings USB up async)
while not supervisor.runtime.usb_connected:
    time.sleep(0.01)

mouse = Mouse(usb_hid.devices)
led = digitalio.DigitalInOut(board.LED)
led.direction = digitalio.Direction.OUTPUT
led.value = True                                        # solid on until first packet, then blinks


def send_move(dx, dy):
    """One HID report carries at most [-127, 127] on each axis.  Split bigger moves."""
    while dx or dy:
        step_x = max(-127, min(127, dx))
        step_y = max(-127, min(127, dy))
        mouse.move(x=step_x, y=step_y)
        dx -= step_x
        dy -= step_y


serial = usb_cdc.data if usb_cdc.data is not None else usb_cdc.console
buf = bytearray()
led.value = False

BTN_MAP = {1: Mouse.LEFT_BUTTON, 2: Mouse.RIGHT_BUTTON, 3: Mouse.MIDDLE_BUTTON}

while True:
    n = serial.in_waiting
    if n:
        buf.extend(serial.read(n))
        # Process every newline-terminated line in the buffer before going back to sleep.  This keeps
        # latency low when the host flushes a burst and still lets us idle cheaply when nothing's coming.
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
                    send_move(int(parts[1]), int(parts[2]))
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
    # No idle sleep: the tight loop lets us drain the serial buffer as fast as USB CDC delivers it,
    # which keeps the host's serial write from ever blocking under a burst.  CPU cost is negligible
    # on the RP2350 - CircuitPython yields naturally between loop iterations.
