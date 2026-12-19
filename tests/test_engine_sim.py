"""End-to-end check of the live engine against a simulated game (real threads, real timing, fake input):
the 'game' kicks the camera exactly like the gun's plan (26 ms after the trigger, each kick spread over 40 ms) and
turns mouse counts into degrees.  With a perfect plan the view must stay near zero; signs, timing, rounding and the
sideways pull are all exercised."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from counter import engine as E, model, winput as W

DPC = 0.0078   # degrees per count (the user's ADS value)


class Game:
    def __init__(self, plan, onset=0.026, spread=0.04):
        self.plan, self.onset, self.spread = plan, onset, spread
        self.yaw = self.pitch = 0.0
        self.lock = threading.Lock()
        self.lmb = self.rmb = False
        self.t_press = None
        self.applied = 0.0

    def mouse(self, dx, dy):
        with self.lock:
            self.yaw += dx * DPC          # mouse right -> view right
            self.pitch -= dy * DPC        # mouse down  -> view down

    def kicks(self, now, auto=True, clicks=None, release=None):
        """Camera pitch/yaw added by the gun up to time `now` (since the first press); a full-auto gun only fires
        while the trigger is held (shots whose time comes after `release` never happen)."""
        up = right = 0.0
        times = [self.onset + t for t, _, _ in self.plan.shots] if auto else [c + self.onset for c in clicks]
        if auto and release is not None:
            times = [t for t, (ts, _, _) in zip(times, self.plan.shots) if ts < release]
        for i, t0 in enumerate(times):
            if i >= len(self.plan.shots):
                break
            f = min(1.0, max(0.0, (now - t0) / self.spread))
            _, yaw, pitch = self.plan.shots[i]
            up += pitch * f
            right += yaw * f
        return right, up


def run(plan, auto=True, side_bias=0.0, gain=1.0, clicks=None, hold=None, zoom=1.0, cursor=False):
    plan.side_bias, plan.gain = side_bias, gain
    g = Game(plan)
    if zoom != 1.0:                                   # aiming through a scope: the game turns zoom x less per count
        plan.dpc_ads = (DPC / zoom, DPC / zoom)

        def mouse(dx, dy):
            with g.lock:
                g.yaw += dx * DPC / zoom
                g.pitch -= dy * DPC / zoom
        g.mouse = mouse
    W.mouse_move = g.mouse
    W.game_in_front = lambda: True
    W.cursor_visible = lambda: cursor
    keys = {}
    W.key_down = lambda vk: keys.get(vk, False)
    e = E.Engine()
    e.plans, e.slot, e.dpc, e.dpc_hip = {"primary": plan, "secondary": None}, "primary", (DPC, DPC), (DPC, DPC)
    e.strength, e.lag, e.enabled, e.ads_only = (0.0, 1.0), 0.006, True, True
    e.start()
    keys[W.VK_RBUTTON] = True
    time.sleep(0.3)
    t0 = time.perf_counter()
    worst = 0.0
    if auto:
        keys[W.VK_LBUTTON] = True
        end = plan.shots[-1][0] + 0.25 if hold is None else hold
        while time.perf_counter() - t0 < end:
            now = time.perf_counter() - t0
            kr, ku = g.kicks(now, release=end)
            with g.lock:
                worst = max(worst, abs(g.pitch + ku))
            time.sleep(0.002)
        keys[W.VK_LBUTTON] = False
        release = time.perf_counter() - t0
    else:
        release = None
        for c in clicks:
            while time.perf_counter() - t0 < c:
                time.sleep(0.001)
            keys[W.VK_LBUTTON] = True
            time.sleep(0.02)
            keys[W.VK_LBUTTON] = False
        time.sleep(0.3)
    time.sleep(0.2)
    now = time.perf_counter() - t0
    kr, ku = g.kicks(now, auto, clicks, release)
    e.stop()
    return g.yaw + kr, g.pitch + ku, worst


def test_full_auto_cancels():
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    side, up, worst = run(plan)
    total = sum(s[2] for s in plan.shots)
    print(f"R4-C: total climb {total:.1f} deg, left after the spray {up:+.2f} deg up, worst during {worst:.2f}, sideways {side:+.2f}")
    assert abs(up) < 0.6 and worst < 3.5, (up, worst)


def test_release_early_stops_counter():
    d = model.Data()
    plan = model.make_plan(d, "M4")
    n = 10
    side, up, worst = run(plan, hold=n * plan.interval + 0.005)
    # the game only fired ~10 shots; the counter must not keep pulling after release
    print(f"M4 released after ~{n} shots: left {up:+.2f} deg up")
    assert abs(up) < 2.5, up


def test_sideways_pull_sign():
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    plan.shots = [(t, 0.0, p) for t, _, p in plan.shots]           # no sideways kick in this test
    side, up, worst = run(plan, side_bias=-0.2)
    expect = -0.2 * len(plan.shots)
    print(f"sideways pull -0.2 deg/shot x {len(plan.shots)} shots -> view moved {side:+.2f} deg (expected {expect:+.2f})")
    assert abs(side - expect) < 0.5, side


def test_semi_auto_clicks():
    d = model.Data()
    plan = model.make_plan(d, "P12")
    clicks = [0.0, 0.15, 0.3, 0.45, 0.6, 0.75]
    side, up, worst = run(plan, auto=False, clicks=clicks)
    total = sum(s[2] for s in plan.shots[:len(clicks)])
    print(f"P12 6 clicks: climb {total:.1f} deg, left {up:+.2f}")
    assert abs(up) < 0.6, up


def test_tuning_keys_only_in_siege_and_last_spray():
    """F3/F4/F6/F7 pressed while another game is in front must change nothing; in Siege they do.  After a spray the
    READY screen gets a plain summary."""
    d = model.Data()
    plan = model.make_plan(d, "M4")
    front = {"siege": False}
    keys = {}
    W.mouse_move = lambda dx, dy: None
    W.game_in_front = lambda: front["siege"]
    W.game_running = lambda: True
    W.foreground_exe = lambda: "rocketleague.exe"
    W.cursor_visible = lambda: False
    W.key_down = lambda vk: keys.get(vk, False)
    e = E.Engine()
    e.plans, e.slot, e.dpc, e.dpc_hip = {"primary": plan, "secondary": None}, "primary", (DPC, DPC), (DPC, DPC)
    e.strength, e.enabled = (0.0, 1.0), True
    e.start()

    def tap(vk):
        keys[vk] = True
        time.sleep(0.03)
        keys[vk] = False
        time.sleep(0.03)
    time.sleep(1.2)                                   # running / in-front state is refreshed about once a second
    assert e.status["running"] and e.status["fg"] == "rocketleague.exe", e.status
    for vk in (0x72, 0x73, 0x75, 0x76):
        tap(vk)
    assert not [ev for ev in e.events if ev[0] in ("gain", "side")], e.events
    front["siege"] = True
    time.sleep(0.2)
    tap(0x76)                                         # F7 in Siege: more pull-down
    tap(0x72)                                         # F3 in Siege: pull left
    keys[0x10] = True                                 # Shift+F6: less pull-down at the end of the spray only
    tap(0x75)
    keys[0x10] = False
    assert ("gain", 0.03) in e.events and ("side", -0.02) in e.events and ("late", -0.03) in e.events, e.events
    keys[W.VK_RBUTTON] = True
    keys[W.VK_LBUTTON] = True
    time.sleep(0.5)
    keys[W.VK_LBUTTON] = False
    time.sleep(0.1)
    e.stop()
    print("last spray:", e.status["last"])
    assert e.status["last"].startswith("M4: countered ") and e.status["sprays"] == 1, e.status


def test_scope_zoom():
    """With a 2.5x scope the game turns 2.5x less per mouse count; the plan's own aiming deg/count must cover that."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    side, up, worst = run(plan, zoom=2.5)
    print(f"R4-C through a 2.5x scope: left after the spray {up:+.2f} deg up, worst during {worst:.2f}")
    assert abs(up) < 0.6 and worst < 2.0, (up, worst)


def test_works_when_siege_reports_a_cursor_while_aiming():
    """Siege can report its cursor as 'showing' during play (seen after leaving the Shooting Range, 2026-12-18).
    Holding right mouse means you are in the game, so the counter must still work."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    side, up, worst = run(plan, cursor=True)
    print(f"R4-C with a 'visible' cursor while aiming: left after the spray {up:+.2f} deg up")
    assert abs(up) < 0.6, up


def test_cursor_log_shows_a_cursor_stuck_at_the_edge():
    """The diagnostic log line must say when the counter's moves did not move the cursor (stuck at the clip edge)."""
    cur = {"x": 960, "y": 1030}
    clip = (0, 0, 1920, 1032)

    def move(dx, dy):                                   # a cursor that cannot go below the clip edge
        cur["x"] = max(clip[0], min(clip[2] - 1, cur["x"] + dx))
        cur["y"] = max(clip[1], min(clip[3] - 1, cur["y"] + dy))
        return True
    saved = (W.mouse_move, W.cursor_pos, W.clip_rect)
    W.mouse_move, W.cursor_pos, W.clip_rect = move, lambda: (cur["x"], cur["y"]), lambda: clip
    try:
        e = E.Engine()
        e._diag_reset()
        e._segs = [E.Seg(0.0, 0.0, 0.0, 0, 500)]       # one 500-count pull-down, all at once
        e._pump(1.0)
        e._segs = [E.Seg(0.0, 0.0, 0.0, 0, 500)]
        e._pump(2.0)
        text = e._diag_text()
    finally:
        W.mouse_move, W.cursor_pos, W.clip_rect = saved
    print(text)
    assert "did not move on 1" in text and "at the clip edge 2" in text and "sent +0,+1000" in text, text


def test_ramp_up_softens_first_three_shots():
    """With ramp-up on, the first 3 shots' counter is scaled 60/80/95 so the counter eases in."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    raw = E.to_counts_cached(plan, DPC, DPC, (0.0, 1.0))
    mod = E.apply_mods(raw, ramp_up=True, jitter=False)
    # shot 0: 60% of raw, shot 1: 80%, shot 2: 95%, shot 3: unchanged
    for i, (expect_scale) in enumerate([0.60, 0.80, 0.95, 1.0]):
        assert mod[i][0] == raw[i][0]                                         # time preserved
        assert abs(mod[i][2] - raw[i][2] * expect_scale) < 1e-6, (i, mod[i], raw[i], expect_scale)


def test_jitter_is_deterministic_per_seed():
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    raw = E.to_counts_cached(plan, DPC, DPC, (0.0, 1.0))
    a = E.apply_mods(raw, jitter=True, seed=42)
    b = E.apply_mods(raw, jitter=True, seed=42)
    c = E.apply_mods(raw, jitter=True, seed=99)
    for i in range(len(raw)):
        assert a[i] == b[i], (i, a[i], b[i])
        assert a[i] != c[i] or (raw[i][1] == 0 and raw[i][2] == 0), (i, a[i], c[i])
    # jitter magnitude stays within ±4%
    for i in range(len(raw)):
        if raw[i][2] == 0:
            continue
        ratio = a[i][2] / raw[i][2]
        assert 0.96 <= ratio <= 1.04, (i, ratio, a[i], raw[i])


def test_burst_detect_skips_first_three_shots():
    """With burst_detect on, the engine should schedule nothing for the first 3 shots."""
    d = model.Data()
    plan = model.make_plan(d, "M4")
    g = Game(plan)
    W.mouse_move = g.mouse
    W.game_in_front = lambda: True
    W.cursor_visible = lambda: False
    keys = {}
    W.key_down = lambda vk: keys.get(vk, False)
    e = E.Engine()
    e.plans, e.slot, e.dpc, e.dpc_hip = {"primary": plan, "secondary": None}, "primary", (DPC, DPC), (DPC, DPC)
    e.strength, e.lag, e.enabled, e.ads_only = (0.0, 1.0), 0.006, True, True
    e.burst_detect = True
    e.start()
    keys[W.VK_RBUTTON] = True
    time.sleep(0.1)
    keys[W.VK_LBUTTON] = True
    time.sleep(0.15)                            # ~2 shots at M4's RPM
    keys[W.VK_LBUTTON] = False
    time.sleep(0.2)
    e.stop()
    # should have sent very little (skipped shot 0, 1, 2)
    print(f"burst_detect sent: {e._sent[1]} down counts")
    full_mag = sum(abs(my) for _, _, my in E.to_counts_cached(plan, DPC, DPC, (0.0, 1.0)))
    assert abs(e._sent[1]) < full_mag * 0.1, (e._sent, full_mag)


def test_smoothness_eases_delivery_but_preserves_total():
    """Smoothness changes HOW each shot's counter is delivered over time, not HOW MUCH.  So a R4-C spray at
    smoothness=1.0 should settle at the same total pitch as smoothness=0.0, just more gently."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    rough_up = None
    smooth_up = None
    for sm, label in [(0.0, "snap"), (1.0, "eased")]:
        plan._counts = None                              # bust the cached counts
        g = Game(plan)
        W.mouse_move = g.mouse
        W.game_in_front = lambda: True
        W.cursor_visible = lambda: False
        keys = {}
        W.key_down = lambda vk: keys.get(vk, False)
        e = E.Engine()
        e.plans = {"primary": plan, "secondary": None}
        e.slot, e.dpc, e.dpc_hip = "primary", (DPC, DPC), (DPC, DPC)
        e.strength, e.lag, e.enabled, e.ads_only = (0.0, 1.0), 0.006, True, True
        e.smoothness = sm
        e.start()
        keys[W.VK_RBUTTON] = True
        time.sleep(0.25)
        t0 = time.perf_counter()
        keys[W.VK_LBUTTON] = True
        end = plan.shots[-1][0] + 0.4
        worst = 0.0
        while time.perf_counter() - t0 < end:
            now = time.perf_counter() - t0
            kr, ku = g.kicks(now, release=end)
            with g.lock:
                worst = max(worst, abs(g.pitch + ku))
            time.sleep(0.002)
        keys[W.VK_LBUTTON] = False
        time.sleep(0.25)
        now = time.perf_counter() - t0
        kr, ku = g.kicks(now, release=end)
        e.stop()
        final = g.pitch + ku
        if label == "snap":
            rough_up = final
        else:
            smooth_up = final
        print(f"  smoothness {sm}: final pitch {final:+.2f}, worst during {worst:.2f}")
    # both should settle close to zero (within the tolerance the base test uses)
    assert abs(rough_up) < 0.8 and abs(smooth_up) < 0.8, (rough_up, smooth_up)


def test_continuous_glide_delivers_full_pull_and_cancels_on_release():
    """With continuous_glide on, the engine should steer the view to zero across the whole spray and
    stop pulling when LMB is released (no post-release drift)."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    g = Game(plan)
    W.mouse_move = g.mouse
    W.game_in_front = lambda: True
    W.cursor_visible = lambda: False
    keys = {}
    W.key_down = lambda vk: keys.get(vk, False)
    e = E.Engine()
    e.plans = {"primary": plan, "secondary": None}
    e.slot, e.dpc, e.dpc_hip = "primary", (DPC, DPC), (DPC, DPC)
    e.strength, e.lag, e.enabled, e.ads_only = (0.0, 1.0), 0.006, True, True
    e.continuous_glide = True
    e.smoothness = 0.6
    e.start()
    keys[W.VK_RBUTTON] = True
    time.sleep(0.25)
    t0 = time.perf_counter()
    keys[W.VK_LBUTTON] = True
    end = plan.shots[-1][0] + 0.4
    while time.perf_counter() - t0 < end:
        now = time.perf_counter() - t0
        g.kicks(now, release=end)
        time.sleep(0.002)
    keys[W.VK_LBUTTON] = False
    time.sleep(0.5)                                 # let the glide tail finish
    now = time.perf_counter() - t0
    kr, ku = g.kicks(now, release=end)
    e.stop()
    final = g.pitch + ku
    print(f"continuous glide (sm 0.6): final pitch {final:+.2f}")
    assert abs(final) < 1.5, final                  # a touch looser than per-shot test (Gaussian blur = more latency)


def test_continuous_glide_velocity_has_no_spikes():
    """A velocity-continuous glide (Hann bells) must never show a velocity JUMP (sudden tick-to-tick change)
    larger than ~1000 counts/s.  The old impulse-Gaussian glide would spike at the start of each shot."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    e = E.Engine()
    raw = E.to_counts_cached(plan, DPC, DPC, (0.0, 1.0))
    curve = e._build_glide(raw, plan.interval, smoothness=0.3, lag=0.006, lead=0.004)
    # per-tick velocity
    vel = []
    for i in range(1, len(curve)):
        dt = curve[i][0] - curve[i - 1][0]
        if dt > 0:
            vel.append((curve[i][2] - curve[i - 1][2]) / dt)
    # Look at JUMPS between adjacent velocity samples - a Hann bell moves smoothly, so adjacent velocities
    # should differ by a small amount.  A yank would show as a large per-tick acceleration.
    jumps = [abs(vel[i] - vel[i - 1]) for i in range(1, len(vel))]
    max_jump = max(jumps)
    print(f"glide: peak velocity {max(vel):.0f} counts/s, peak per-ms acceleration {max_jump:.0f} counts/s^2")
    assert max_jump < 2000, max_jump                   # catches a discontinuous kernel


def test_glide_lead_shifts_curve_earlier():
    """Non-zero lead should place the counter's cumulative pull earlier in time by roughly `lead` seconds
    compared to lead=0."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    e = E.Engine()
    raw = E.to_counts_cached(plan, DPC, DPC, (0.0, 1.0))
    no_lead = e._build_glide(raw, plan.interval, smoothness=0.0, lag=0.006, lead=0.0)
    led = e._build_glide(raw, plan.interval, smoothness=0.0, lag=0.006, lead=0.010)
    # find the time at which both curves cross half of the total pull-down
    target = sum(my for _, _, my in raw) * 0.5
    t_no = next((t for (t, _, y) in no_lead if y >= target), None)
    t_le = next((t for (t, _, y) in led if y >= target), None)
    assert t_no is not None and t_le is not None
    print(f"half-point time: no-lead {t_no * 1000:.1f} ms, lead 10 ms {t_le * 1000:.1f} ms, diff {(t_no - t_le) * 1000:.1f}")
    # the led curve should hit the halfway point ~10 ms earlier
    assert 7 < (t_no - t_le) * 1000 < 13, (t_no, t_le)


def test_continuous_glide_curve_monotonic_down():
    """The built glide curve must be monotonically non-decreasing in cumulative dy (the counter only ever
    pulls down for a weapon whose shots all kick up).  If smoothing introduced oscillation, this would catch it."""
    d = model.Data()
    plan = model.make_plan(d, "R4-C")
    e = E.Engine()
    raw = E.to_counts_cached(plan, DPC, DPC, (0.0, 1.0))
    curve = e._build_glide(raw, plan.interval, smoothness=1.0, lag=0.006)
    ys = [y for _, _, y in curve]
    assert ys == sorted(ys), "glide y-curve should be monotonically non-decreasing"
    # final cumulative ~ sum of all my
    total = sum(my for _, _, my in raw)
    assert abs(ys[-1] - total) < 2.0, (ys[-1], total)


def test_strict_safety_blocks_without_hid_and_ammo():
    d = model.Data()
    plan = model.make_plan(d, "M4")
    g = Game(plan)
    W.mouse_move = g.mouse
    W.game_in_front = lambda: True
    W.cursor_visible = lambda: False
    keys = {}
    W.key_down = lambda vk: keys.get(vk, False)
    e = E.Engine()
    e.plans, e.slot, e.dpc, e.dpc_hip = {"primary": plan, "secondary": None}, "primary", (DPC, DPC), (DPC, DPC)
    e.strength, e.lag, e.enabled, e.ads_only = (0.0, 1.0), 0.006, True, True
    e.strict_safety = True
    e.hid_ok = False
    e.ammo_running = False
    e.start()
    keys[W.VK_RBUTTON] = True
    time.sleep(0.1)
    keys[W.VK_LBUTTON] = True
    time.sleep(0.5)
    keys[W.VK_LBUTTON] = False
    time.sleep(0.1)
    e.stop()
    # nothing should have been fired
    assert e._sent == [0, 0], e._sent


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
