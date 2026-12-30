"""Pico bridge tests.  Without pyserial installed the module must still import and report 'not connected';
with a mocked pyserial that answers the ping, moves must go to the serial port.  Covers serial-number tracking,
50 ms retry cadence, and the keepalive thread."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from counter import pico as P


class FakePortInfo:
    def __init__(self, device, vid, serial_number=""):
        self.device = device
        self.vid = vid
        self.pid = 0
        self.serial_number = serial_number
        self.description = ""


class FakeSerial:
    """Mimics the subset of serial.Serial the bridge uses."""
    instances = []

    def __init__(self, dev, baud, timeout=None, write_timeout=None):
        self.dev = dev
        self.baud = baud
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.is_open = True
        self._in = bytearray()
        self.written = bytearray()
        self._pending_ok = True                      # answer the first P\n with OK\n
        self.in_waiting = 0
        FakeSerial.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def reset_input_buffer(self):
        self._in = bytearray()
        self.in_waiting = 0

    def write(self, data):
        self.written.extend(data)
        if self._pending_ok and data.strip() == b"P":
            self._in.extend(b"OK\n")
            self.in_waiting = len(self._in)
        return len(data)

    def flush(self):
        pass

    def readline(self):
        if b"\n" in self._in:
            line, _, rest = self._in.partition(b"\n")
            self._in = rest
            self.in_waiting = len(self._in)
            return bytes(line) + b"\n"
        return b""

    def read(self, n=1):
        n = min(n, len(self._in))
        if n <= 0:
            return b""
        out = bytes(self._in[:n])
        del self._in[:n]
        self.in_waiting = len(self._in)
        return out

    def close(self):
        self.is_open = False


class FakeSerialTimeout(Exception):
    pass


def _install_fake(ports):
    """Install a fake serial and list_ports into the pico module."""
    FakeSerial.instances = []

    class FakeModule:
        Serial = FakeSerial
        SerialTimeoutException = FakeSerialTimeout

    class FakeListPorts:
        @staticmethod
        def comports():
            return ports

    P.serial = FakeModule
    P.list_ports = FakeListPorts


def test_no_pyserial_means_not_connected():
    p = P.Pico()
    P.serial = None
    P.list_ports = None
    assert not p.connected()
    assert p.move(5, 5) is False
    assert p.port_name() == ""


def test_no_pico_plugged_in():
    _install_fake(ports=[])
    p = P.Pico()
    p._last_try = -999
    p.poll()
    assert not p.connected()
    assert p.port_name() == ""
    assert p.move(5, 5) is False


def test_pico_connects_and_receives_moves():
    _install_fake(ports=[FakePortInfo("COM7", 0x2e8a, "E1234")])
    p = P.Pico()
    p._last_try = -999
    p.poll()
    assert p.connected()
    assert p.port_name() == "COM7"
    assert p._serial_id == "E1234"                  # serial number remembered
    # Moves are batched - first move goes out immediately, subsequent moves within the batch interval
    # accumulate and flush together.  flush() drains whatever is pending.
    assert p.move(3, 20) is True
    assert p.move(-100, 7) is True
    assert p.move(0, 0) is True
    p.flush()
    sent = bytes(p._port.written).decode("ascii")
    # Expected: the total pending is (3-100+0, 20+7+0) = (-97, 27) delivered across one or two writes.
    assert "M " in sent, sent
    # the cumulative dx/dy should equal the sum of all moves we sent
    import re
    pairs = re.findall(r"M (-?\d+) (-?\d+)", sent)
    total_dx = sum(int(x) for x, _ in pairs)
    total_dy = sum(int(y) for _, y in pairs)
    assert total_dx == -97, (total_dx, pairs)
    assert total_dy == 27, (total_dy, pairs)


def test_reconnect_retries_every_50ms_not_every_second():
    _install_fake(ports=[])
    p = P.Pico()
    p._last_try = -999
    p.poll()
    assert not p.connected()
    # plug in - should reconnect within ~60 ms
    _install_fake(ports=[FakePortInfo("COM7", 0x2e8a, "E1234")])
    time.sleep(0.06)
    p.poll()
    assert p.connected(), "should have reconnected within 60 ms"


def test_serial_number_sticks_across_com_rename():
    """Pico moves from COM7 to COM9 (Windows sometimes does this).  The device is the same (same serial number)
    so we reconnect to the new COM, keeping the same conceptual connection."""
    _install_fake(ports=[FakePortInfo("COM7", 0x2e8a, "E1234")])
    p = P.Pico()
    p._last_try = -999
    p.poll()
    assert p.port_name() == "COM7"
    # user replugs, port renames to COM9 but keeps serial number
    with p._lock:
        p._close_port()
    _install_fake(ports=[FakePortInfo("COM9", 0x2e8a, "E1234")])
    p._last_try = -999
    p.poll()
    assert p.port_name() == "COM9"
    assert p._serial_id == "E1234"


def test_non_pico_vid_is_ignored():
    _install_fake(ports=[FakePortInfo("COM3", 0x1234, "Z")])
    p = P.Pico()
    p._last_try = -999
    p.poll()
    assert not p.connected()
    assert p.move(5, 5) is False


def test_write_failure_closes_port_for_retry():
    _install_fake(ports=[FakePortInfo("COM7", 0x2e8a, "E1234")])
    p = P.Pico()
    p._last_try = -999
    p.poll()
    assert p.connected()
    def boom(data):
        raise OSError("device gone")
    p._port.write = boom
    # queue a move then flush it - non-timeout OSError tears down the port
    p.move(1, 1)
    p.flush()
    assert not p.connected()


def test_keepalive_thread_pings_and_handles_dead_link():
    """With a very short keepalive interval, a Pico that stops answering the ping should get dropped silently."""
    _install_fake(ports=[FakePortInfo("COM7", 0x2e8a, "E1234")])
    p = P.Pico()
    original_interval = P.KEEPALIVE_INTERVAL
    original_reply = P.KEEPALIVE_REPLY_TIMEOUT
    try:
        P.KEEPALIVE_INTERVAL = 0.6                   # tick ~every 0.5s + 0.5s (rounded in the loop)
        P.KEEPALIVE_REPLY_TIMEOUT = 0.1
        p._last_try = -999
        p.poll()
        assert p.connected()
        p.start()
        # make the Pico "dead": subsequent P\n no longer answers OK
        p._port._pending_ok = False
        time.sleep(1.6)
        # after one keepalive cycle the port should be closed
        assert not p.connected(), "keepalive should have dropped the dead Pico"
    finally:
        p.stop()
        P.KEEPALIVE_INTERVAL = original_interval
        P.KEEPALIVE_REPLY_TIMEOUT = original_reply


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
