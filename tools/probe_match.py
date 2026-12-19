"""Private-match input probe.  Launch it, alt-tab to Siege, aim in a private match, hold LMB.
It sends 10 small down-counts via user32.mouse_event every 100 ms while LMB is down.
Watch the crosshair:
  - crosshair drifts down steadily = mouse_event IS seen by Siege; our counter should work
  - crosshair is rock steady       = mouse_event is NOT seen by Siege in this mode -> real issue
Prints a running tally to the console.
"""
import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
MOVE = 0x0001
VK_LBUTTON = 0x01
VK_ESCAPE = 0x1B

print("Probe running.  Alt-tab to Siege, aim, HOLD LMB in a private match.")
print("Each + = 10 counts of mouse_event pull-down sent.  ESC to quit.")
print()

sent = 0
t0 = time.perf_counter()
while True:
    if user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
        break
    if user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000:
        user32.mouse_event(MOVE, 0, 10, 0, 0)
        sent += 10
        print(f"+ (sent {sent} total, {time.perf_counter() - t0:.1f}s)")
    time.sleep(0.1)
print(f"done; {sent} counts sent in {time.perf_counter() - t0:.1f}s")
