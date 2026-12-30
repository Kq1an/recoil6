"""Bridge to the Raspberry Pi Pico running pico/code.py.  When a Pico is connected, every mouse move the counter
wants to make is sent over USB serial to the Pico, which then emits a real HID mouse report - indistinguishable
from a physical mouse to Windows, BattlEye and everything else.

Stability + latency tuning (2026-12-18 pass):
  * Retries a lost connection every 50 ms (not 1 s) so unplug/replug is near-invisible.
  * Tracks the Pico by its USB serial number, so Windows renaming the COM port doesn't lose us.
  * 250000 baud (CircuitPython CDC accepts any value; the number is ignored on USB-CDC but some
    OS layers behave better at 115200+; we go higher for header-byte parity with the Pico).
  * Write timeout 3 ms - a move that cannot leave the kernel buffer in 3 ms is considered a
    dead link and triggers reconnection, rather than blocking the engine thread.
  * Background keepalive thread pings every 10 minutes (invisible to the user) and treats
    'no OK within 500 ms' as a dead link - we drop and reopen without the user ever noticing.
"""
import threading
import time

try:
    import serial                                            # pyserial
    from serial.tools import list_ports
except Exception:
    serial = None
    list_ports = None


CIRCUITPYTHON_VIDS = (0x239a, 0x2e8a, 0x2886)                # Adafruit, Raspberry Pi, Seeed
BAUD = 250000
RECONNECT_INTERVAL = 0.05                                    # retry every 50 ms when disconnected
WRITE_TIMEOUT = 0.0                                          # non-blocking write: a full buffer skips this tick (we'll
                                                             # catch up next tick) rather than stalling the engine thread
BATCH_INTERVAL = 0.004                                       # 4 ms (~250 Hz) - smaller, snappier batches
MAX_BATCH_COUNTS = 100                                       # one HID report caps at 127; send smaller batches so the
                                                             # Pico never has a queued HID backlog growing underneath us
KEEPALIVE_INTERVAL = 600.0                                   # 10 min between silent ping checks
KEEPALIVE_REPLY_TIMEOUT = 0.5                                # a dead Pico should answer within 500 ms


class Pico:
    def __init__(self):
        self._lock = threading.Lock()                        # protects _port, _port_name, _serial_id
        self._port = None                                    # serial.Serial instance or None
        self._port_name = ""                                 # "COM7" or "" - current session
        self._last_good_port = ""                            # sticky: COM name we last succeeded on, survives disconnects
        self._serial_id = ""                                 # USB serial number of the connected Pico
        self._pending_dx = 0                                 # accumulated deltas, flushed every BATCH_INTERVAL
        self._pending_dy = 0
        self._last_flush = 0.0
        self._last_try = 0.0
        self._last_ping = 0.0
        self._log = lambda msg: None                         # set by the app
        self._stop = threading.Event()
        self._keepalive_th = None

    # -- lifecycle ------------------------------------------------------------------------------
    def start(self):
        """Begin the background keepalive thread.  Safe to call more than once."""
        if self._keepalive_th and self._keepalive_th.is_alive():
            return
        self._stop.clear()
        self._keepalive_th = threading.Thread(target=self._keepalive_loop, name="pico-keepalive", daemon=True)
        self._keepalive_th.start()

    def stop(self):
        self._stop.set()
        if self._keepalive_th:
            self._keepalive_th.join(1.0)
        self._keepalive_th = None
        with self._lock:
            self._close_port()

    def set_log(self, fn):
        self._log = fn

    # -- discovery -----------------------------------------------------------------------------
    def _candidates(self):
        """All USB-serial ports that could be a CircuitPython board.  Each entry: (device, serial_number)."""
        if list_ports is None:
            return []
        return [(p.device, getattr(p, "serial_number", "") or "")
                for p in list_ports.comports() if (p.vid or 0) in CIRCUITPYTHON_VIDS]

    def _find_port(self, prefer_serial_id="", prefer_device=""):
        """Find a Pico's DATA serial port.  Returns (device, serial_number) or ('', '').

        A CircuitPython board exposes TWO serial ports with the same VID/PID - the REPL console and
        our data port.  We ping each: the data port answers 'OK' because our code.py is listening on
        it, the console doesn't.  prefer_device (if given) is tried FIRST and alone - if it answers
        we skip the other port to avoid poking CircuitPython's REPL which can nudge its internal
        state.  prefer_serial_id biases the search when the device name has changed.
        """
        if serial is None:
            return ("", "")
        cands = self._candidates()
        # fast path: last-known-good port still enumerated and still responding -> done.  No side-effects
        # on the REPL port, keepalive stays cheap, no flakiness from probing both every time.
        if prefer_device:
            for dev, sn in cands:
                if dev == prefer_device and self._ping(dev):
                    return (dev, sn)
        # full scan: try the data port of the known board first by serial number, then anything else.
        # Higher COM number first - CircuitPython tends to put the data port second in enumeration order.
        if prefer_serial_id:
            cands.sort(key=lambda c: (0 if c[1] == prefer_serial_id else 1, -int(c[0][3:] or 0)))
        else:
            cands.sort(key=lambda c: -int(c[0][3:] or 0))
        for dev, sn in cands:
            if self._ping(dev):
                return (dev, sn)
        return ("", "")

    def _ping(self, dev):
        """Open the port briefly, send P\\n, expect OK\\n within 200 ms."""
        try:
            with serial.Serial(dev, BAUD, timeout=0.2, write_timeout=0.2) as s:
                s.reset_input_buffer()
                s.write(b"P\n")
                s.flush()
                return s.readline().strip() == b"OK"
        except Exception:
            return False

    def _close_port(self):
        """Caller must hold self._lock."""
        if self._port:
            try:
                self._port.close()
            except Exception:
                pass
        self._port = None
        self._port_name = ""

    def _ensure_open(self):
        """Keep the connection to the Pico healthy.  Caller must hold self._lock."""
        if self._port and self._port.is_open:
            return True
        now = time.monotonic()
        if now - self._last_try < RECONNECT_INTERVAL:
            return False
        self._last_try = now
        if serial is None:
            return False
        was = self._port_name
        dev, sn = self._find_port(prefer_serial_id=self._serial_id, prefer_device=self._last_good_port)
        if not dev:
            if was:
                self._log(f"Pico disconnected (was {was})")
                self._port_name = ""
            return False
        try:
            self._port = serial.Serial(dev, BAUD, timeout=0.05, write_timeout=WRITE_TIMEOUT)
            self._port_name = dev
            self._last_good_port = dev                       # sticky so fast path uses it on reconnect
            self._serial_id = sn                             # remember so a COM rename doesn't lose us
            self._last_ping = now
            tag = f" (serial {sn})" if sn else ""
            if was and was != dev:
                self._log(f"Pico reconnected on {dev} (was {was}){tag}")
            else:
                self._log(f"Pico connected on {dev}{tag}")
            return True
        except Exception as ex:
            self._log(f"Pico {dev} failed to open: {ex}")
            self._close_port()
            return False

    # -- queries the app uses ------------------------------------------------------------------
    def connected(self):
        with self._lock:
            return bool(self._port and self._port.is_open)

    def port_name(self):
        with self._lock:
            return self._port_name

    def poll(self):
        """Called by the engine every second or so - lets us retry a lost connection on the engine's cadence too,
        on top of the keepalive thread."""
        with self._lock:
            self._ensure_open()

    # -- the one call the engine uses ----------------------------------------------------------
    def move(self, dx, dy):
        """Accumulate (dx, dy) and send one 'M dx dy' packet to the Pico at most every BATCH_INTERVAL.
        The engine sends per-ms deltas; the serial link can't do 1 kHz of 15-byte packets, so we coalesce
        and let the Pico's HID stream carry the burst.  Returns True on queued/sent, False on genuine drop."""
        if dx == 0 and dy == 0:
            return True
        with self._lock:
            self._pending_dx += int(dx)
            self._pending_dy += int(dy)
            now = time.monotonic()
            if now - self._last_flush < BATCH_INTERVAL:
                return True                                   # queued - will go out on the next flush tick
            return self._flush_locked(now)

    def _flush_locked(self, now=None):
        """Flush pending deltas.  Caller holds self._lock.

        Chunks so neither axis exceeds MAX_BATCH_COUNTS per packet - this keeps the Pico from
        queuing more than one HID report's worth of motion at a time, which is what made the
        serial buffer back up and stall the host.
        """
        if self._pending_dx == 0 and self._pending_dy == 0:
            return True
        if not self._ensure_open():
            return False
        self._last_flush = now or time.monotonic()
        # Take one chunk off the pending counter.  Anything we can't fit in this packet stays pending.
        dx = self._pending_dx
        dy = self._pending_dy
        if abs(dx) > MAX_BATCH_COUNTS:
            dx = MAX_BATCH_COUNTS if dx > 0 else -MAX_BATCH_COUNTS
        if abs(dy) > MAX_BATCH_COUNTS:
            dy = MAX_BATCH_COUNTS if dy > 0 else -MAX_BATCH_COUNTS
        self._pending_dx -= dx
        self._pending_dy -= dy
        if dx == 0 and dy == 0:
            return True
        try:
            # write_timeout=0 is non-blocking; a full buffer raises SerialTimeoutException immediately
            # instead of parking the engine thread.  We push the chunk back and try again next tick.
            self._port.write(f"M {dx} {dy}\n".encode("ascii"))
            return True
        except Exception as ex:
            self._pending_dx += dx
            self._pending_dy += dy
            serial_timeout = getattr(serial, "SerialTimeoutException", Exception) if serial else Exception
            if isinstance(ex, serial_timeout):
                # buffer-full is normal under a hot spray - the Pico is just mid-HID-report.  Silent
                # retry; no log spam, no port teardown.
                return False
            self._log(f"Pico write failed on {self._port_name}: {ex} - will reconnect")
            self._close_port()
            return False

    def flush(self):
        """Engine can call this once per tick to drain any pending batch regardless of interval."""
        with self._lock:
            if self._pending_dx or self._pending_dy:
                self._flush_locked()

    # -- keepalive --------------------------------------------------------------------------------
    def _keepalive_loop(self):
        """Ping the Pico every KEEPALIVE_INTERVAL seconds.  On failure, drop the port so the next move
        (or the next 50 ms retry tick) reconnects.  Silent - nothing in the UI changes, only the log line."""
        while not self._stop.is_set():
            # sleep in short slices so stop() returns promptly
            waited = 0.0
            while waited < KEEPALIVE_INTERVAL and not self._stop.is_set():
                time.sleep(0.5)
                waited += 0.5
            if self._stop.is_set():
                return
            if not self.connected():
                continue                                      # nothing to ping, reconnect logic handles it
            with self._lock:
                if not (self._port and self._port.is_open):
                    continue
                try:
                    self._port.reset_input_buffer()
                    self._port.write(b"P\n")
                    self._port.flush()
                    # read with a bounded timeout even if the port's default is lower
                    deadline = time.monotonic() + KEEPALIVE_REPLY_TIMEOUT
                    reply = b""
                    while time.monotonic() < deadline:
                        chunk = self._port.read(self._port.in_waiting or 1)
                        if chunk:
                            reply += chunk
                            if b"\n" in reply:
                                break
                        else:
                            time.sleep(0.01)
                    if reply.strip().endswith(b"OK"):
                        continue                              # healthy, nothing to say
                    self._log(f"Pico keepalive got no OK ({reply!r}) - dropping port")
                except Exception as ex:
                    self._log(f"Pico keepalive failed: {ex} - dropping port")
                self._close_port()


# One global instance, imported by winput and the app
_pico = Pico()


def pico():
    return _pico
