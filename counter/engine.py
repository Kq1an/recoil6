"""The live counter: watches the mouse buttons and, while you fire in Siege, plays the opposite of the recorded recoil
as small relative mouse moves.  Acts only while Siege is the window in front and no menu cursor is showing."""
import threading
import time

from . import winput as W
from .pico import pico as _pico_ref
from .ammo import ammo as _ammo_ref
from .closedloop import closedloop as _cl_ref


# Called by the engine at spray end with (weapon_name, expected_pitch_counts, residual_pitch_counts).
# The app overrides this to invoke learning.note_spray; the default is a no-op so the engine stays decoupled.
_spray_end_hook = None


def set_spray_end_hook(fn):
    global _spray_end_hook
    _spray_end_hook = fn


class Seg:
    __slots__ = ("shot", "start", "dur", "dx", "dy", "done")

    def __init__(self, shot, start, dur, dx, dy):
        self.shot, self.start, self.dur, self.dx, self.dy, self.done = shot, start, dur, dx, dy, 0.0


class Engine:
    def __init__(self):
        self.enabled = False
        self.plans = {"primary": None, "secondary": None}      # model.Plan scaled by the attachments, or None
        self.slot = "primary"
        self.dpc = (None, None)                                # degrees per mouse count while aiming (x, y)
        self.dpc_hip = (None, None)                            # ... and in hip fire
        self.strength = 1.0
        self.ads_only = True
        self.follow_slots = True
        self.lag = 0.006
        self.smoothness = 0.5                                   # 0 = snappy (old behavior), 1 = heavily eased
        self.continuous_glide = False                           # opt-in continuous-curve delivery, buttery
        self.glide_lead = 0.004                                 # seconds the glide starts BEFORE each kick lands
        # Batch 1 behavior toggles - app writes these from settings
        self.ramp_up = False
        self.jitter = False
        self.jitter_pct = 4
        self.burst_detect = False
        self.burst_shots = 3                                   # release by shot N = tap/burst
        self.strict_safety = False
        # strict_safety status flags (app sets these so the engine doesn't import the modules back)
        self.hid_ok = False
        self.ammo_running = False
        # Per-gun ammo tracker.  Each gun starts with a full mag (len(plan.shots)).  Full-auto: time held x RPM.
        # Semi-auto: one bullet per click.  R refills.  When the counter has already fired as many shots as the mag
        # holds, we stop counter-pulling further moves (gun is dry).  Guns in the excluded list keep no ammo count
        # because their plan is None.
        self._ammo = {}                                        # weapon name -> bullets left (float), or None for full
        self.status = {"in_game": False, "firing": False, "shots": 0, "last": "", "need_setup": True, "aborted": False,
                       "why": "", "running": False, "fg": "", "cursor": False, "ads": False, "sprays": 0, "pico": ""}
        self.events = []                                       # ("toggle", bool) | ("slot", str) | ("abort",)
        self.calibrating = False                               # engine stays quiet while setup is measuring
        self.log = lambda msg: None                            # set by the app: one line per spray / refusal
        self._sent = [0, 0]
        self._refused = 0                                      # moves Windows itself would not send (SendInput failed)
        self._diag_reset()
        self._stop = threading.Event()
        self._th = None
        self._segs = []
        self._ax = self._ay = 0.0
        # Continuous-glide state - populated on spray start when self.continuous_glide is True.
        # _glide: list of (t_from_burst_start, cum_dx, cum_dy) samples at 1 ms spacing.
        # _glide_t0: perf_counter() moment the spray began (so we can compute time-into-spray).
        # _glide_sent: counts already delivered on this glide; curve_delta = curve[now] - _glide_sent.
        self._glide = None
        self._glide_t0 = 0.0
        self._glide_sent = [0.0, 0.0]

    # -- life cycle ------------------------------------------------------------------------------------
    def start(self):
        if self._th:
            return
        self._th = threading.Thread(target=self._run, name="counter-engine", daemon=True)
        self._th.start()

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(1.0)
        self._th = None

    # -- diagnostics: did the counter's moves really move the cursor? ---------------------------------------------
    def _diag_reset(self):
        self._dg = {"moves": 0, "moved": 0, "stuck": 0, "sent_dy": 0, "seen_dy": 0, "sent_dx": 0, "seen_dx": 0,
                    "y_min": None, "y_max": None, "at_edge": 0, "start": W.cursor_pos() if hasattr(W, "cursor_pos") else None}

    def _diag_move(self, before, after, dx, dy):
        d = self._dg
        d["moves"] += 1
        d["sent_dx"] += dx
        d["sent_dy"] += dy
        if before[0] is None or after[0] is None:
            return
        mx, my = after[0] - before[0], after[1] - before[1]
        d["seen_dx"] += mx
        d["seen_dy"] += my
        if mx or my:
            d["moved"] += 1
        else:
            d["stuck"] += 1
        y = after[1]
        d["y_min"] = y if d["y_min"] is None else min(d["y_min"], y)
        d["y_max"] = y if d["y_max"] is None else max(d["y_max"], y)
        try:
            clip = W.clip_rect()
            if y >= clip[3] - 1 or y <= clip[1] or after[0] >= clip[2] - 1 or after[0] <= clip[0]:
                d["at_edge"] += 1
        except Exception:
            pass

    def _diag_text(self):
        d = self._dg
        try:
            end, clip = W.cursor_pos(), W.clip_rect()
        except Exception:
            end, clip = None, None
        return (f"CURSOR start {d['start']} end {end}, clip {clip} | {d['moves']} moves: cursor moved on {d['moved']}, "
                f"did not move on {d['stuck']}, at the clip edge {d['at_edge']} | sent {d['sent_dx']:+d},{d['sent_dy']:+d} "
                f"counts, cursor moved {d['seen_dx']:+d},{d['seen_dy']:+d} px | y range {d['y_min']}..{d['y_max']}")

    def describe_setup(self):
        """One line for the log: Windows mouse settings and the screen."""
        try:
            m = W.mouse_settings()
            return (f"Windows pointer speed {m['speed']}/20, enhance pointer precision {'ON' if m['enhance_precision'] else 'off'}, "
                    f"screen {W.screen_size()}")
        except Exception as ex:
            return f"Windows mouse settings unreadable: {ex}"

    # -- helpers ---------------------------------------------------------------------------------------
    def _plan(self):
        return self.plans.get(self.slot)

    def _gain(self, plan):
        """(sideways, up/down) strength for this weapon: the global sliders x the weapon's own tuned gain."""
        sx, sy = self.strength if isinstance(self.strength, (tuple, list)) else (self.strength, self.strength)
        return (sx, sy * getattr(plan, "gain", 1.0))

    def _schedule(self, now, t, dx, dy, window):
        self._segs.append(Seg(now + t, now + t + self.lag, window, dx, dy))

    def _pump(self, now):
        ax, ay = self._ax, self._ay
        alive = []
        sm = self.smoothness                                   # 0..1 - how eased to make each shot's delivery
        for s in self._segs:
            raw = 1.0 if s.dur <= 0 else min(1.0, max(0.0, (now - s.start) / s.dur))
            # Ease-out: fast response at the start (counter reacts quickly to the kick), gentle landing.
            # 1 - (1-t)^3 is the classic cubic ease-out.  Mixed with linear by smoothness so sm=0 is pure
            # linear (snappy) and sm=1 is fully eased (soft).
            eased = 1.0 - (1.0 - raw) ** 3
            frac = raw * (1.0 - sm) + eased * sm
            d = frac - s.done
            if d > 0:
                ax += s.dx * d
                ay += s.dy * d
                s.done = frac
            if s.done < 1.0:
                alive.append(s)
        self._segs = alive
        sx, sy = int(ax), int(ay)                  # whole counts now, keep the fractions for later
        self._ax, self._ay = ax - sx, ay - sy
        if sx or sy:
            before = W.cursor_pos() if hasattr(W, "cursor_pos") else (None, None)
            if W.mouse_move(sx, sy) is False:
                self._refused += 1
            after = W.cursor_pos() if hasattr(W, "cursor_pos") else (None, None)
            self._diag_move(before, after, sx, sy)
            self._sent[0] += sx
            self._sent[1] += sy

    def _cancel_future(self, now):
        """Trigger let go: drop the counters of shots that will never be fired.  A shot whose time has already come
        WAS fired (its kick lands a moment later), so its counter is kept."""
        self._segs = [s for s in self._segs if s.shot <= now]

    # -- continuous glide --------------------------------------------------------------------------------
    # Siege's per-shot kick lasts ~35 ms before the view settles.  Our velocity bell should last roughly this
    # long so the counter's velocity matches the kick's velocity point-for-point.
    _KICK_DURATION = 0.035

    def _build_glide(self, sh, interval, smoothness, lag, lead=0.0):
        """Build a cumulative (t, cum_dx, cum_dy) sample list at 1 ms spacing from the per-shot counts.

        Velocity-continuous construction:
          1. Pick a per-shot bell width = kick_duration * (1 + 2*smoothness).  At smoothness=0 the bell is
             ~35 ms (matching Siege's kick), at smoothness=1 it's ~105 ms (bells heavily overlap - buttery).
          2. Each shot contributes a raised-cosine (Hann) bell centered at (shot_time + lag - lead).  Hann is
             smooth, starts and ends at zero velocity, so there are no velocity discontinuities between shots
             and no yank at the start of any shot.
          3. Integrate the sum of all bells -> cumulative position curve the mouse should follow.
          4. `lead` shifts the whole curve earlier so our mouse is already in motion when the game's kick
             actually starts.  Typical 4-10 ms.
        """
        if not sh:
            return []
        import math
        dt = 0.001                                           # 1 ms grid
        bell_width = max(self._KICK_DURATION, self._KICK_DURATION * (1.0 + 2.0 * smoothness))
        half = int(bell_width * 0.5 / dt) + 1               # bell spans [-half*dt, +half*dt]
        # Raised cosine (Hann) kernel: 0.5*(1 - cos(2*pi*(k+half)/(2*half))) for k in -half..half.
        # Integral = half * dt (triangle area under a Hann of width 2*half*dt) normalized so sum == 1.
        kernel = []
        n_k = 2 * half + 1
        for k in range(n_k):
            kernel.append(0.5 * (1.0 - math.cos(2.0 * math.pi * k / (n_k - 1))))
        ksum = sum(kernel) or 1.0
        kernel = [v / ksum for v in kernel]
        pad = half + 2
        total_end = sh[-1][0] + lag + max(interval * 0.75, 0.02)
        n = int(total_end / dt) + 2 * pad
        dx = [0.0] * n
        dy = [0.0] * n
        for (t, mx, my) in sh:
            # shot time + per-shot lag, minus the lead so the counter leads the kick
            centre = int((t + lag - lead) / dt) + pad
            for k_i, w in enumerate(kernel):
                i = centre - half + k_i
                if 0 <= i < n:
                    dx[i] += mx * w
                    dy[i] += my * w
        samples = []
        cx = cy = 0.0
        for i in range(n):
            cx += dx[i]
            cy += dy[i]
            if i >= pad:
                samples.append(((i - pad) * dt, cx, cy))
        return samples

    def _glide_pump(self, now):
        """Compute where the cumulative curve says we should be, send the delta."""
        if not self._glide:
            return
        t = now - self._glide_t0
        # curve finished - drop it so segments can run afterwards without interference
        if t > self._glide[-1][0] + 0.02:
            self._glide = None
            return
        # find the pair of samples straddling t and linearly interpolate
        samples = self._glide
        if t <= samples[0][0]:
            tx, ty = samples[0][1], samples[0][2]
        elif t >= samples[-1][0]:
            tx, ty = samples[-1][1], samples[-1][2]
        else:
            # binary search for first sample >= t
            lo, hi = 0, len(samples) - 1
            while lo < hi:
                mid = (lo + hi) // 2
                if samples[mid][0] < t:
                    lo = mid + 1
                else:
                    hi = mid
            i1 = lo
            i0 = i1 - 1
            t0, x0, y0 = samples[i0]
            t1, x1, y1 = samples[i1]
            f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
            tx = x0 + (x1 - x0) * f
            ty = y0 + (y1 - y0) * f
        want_dx = tx - self._glide_sent[0]
        want_dy = ty - self._glide_sent[1]
        # accumulate fractional counts across ticks (otherwise 0.3 counts/ms would never fire)
        ax = self._ax + want_dx
        ay = self._ay + want_dy
        sx, sy = int(ax), int(ay)
        self._ax, self._ay = ax - sx, ay - sy
        if sx or sy:
            before = W.cursor_pos() if hasattr(W, "cursor_pos") else (None, None)
            if W.mouse_move(sx, sy) is False:
                self._refused += 1
            after = W.cursor_pos() if hasattr(W, "cursor_pos") else (None, None)
            self._diag_move(before, after, sx, sy)
            self._sent[0] += sx
            self._sent[1] += sy
            self._glide_sent[0] += sx
            self._glide_sent[1] += sy

    # -- main loop -------------------------------------------------------------------------------------
    def _run(self):
        W.timer_1ms(True)
        prev = {k: False for k in ("f3", "f4", "f6", "f7", "f8", "f10", "lmb", "x1", "x2", "k1", "k2")}
        in_game, in_game_t, cursor, run_t = False, 0.0, False, -9.0
        burst_sh, burst_name = [], ""
        firing = False
        burst_t0, semi_idx, last_click = 0.0, 0, -9.0
        seen_enabled, seen_in_game = None, None
        try:
            while not self._stop.is_set():
              try:
                now = time.perf_counter()
                cur = {"f3": W.key_down(0x72), "f4": W.key_down(0x73), "f6": W.key_down(0x75), "f7": W.key_down(0x76), "f8": W.key_down(W.VK_F8), "f10": W.key_down(W.VK_F10), "lmb": W.key_down(W.VK_LBUTTON),
                       "x1": W.key_down(W.VK_XBUTTON1), "x2": W.key_down(W.VK_XBUTTON2),
                       "k1": W.key_down(0x31), "k2": W.key_down(0x32)}
                rise = {k: cur[k] and not prev[k] for k in cur}
                if now - in_game_t > 0.12:
                    in_game = W.game_in_front()
                    cursor = W.cursor_visible() if in_game else False
                    in_game_t = now
                    self.status["in_game"] = in_game
                    self.status["cursor"] = cursor
                    if now - run_t > 1.0:                    # for the READY screen: is Siege open, what is in front
                        run_t = now
                        self.status["running"] = in_game or W.game_running()
                        self.status["fg"] = "" if in_game else (W.foreground_exe() or W.foreground_class())
                        _pico_ref().poll()                  # try to connect / notice a disconnect once per second
                        self.status["pico"] = _pico_ref().port_name()
                if rise["f10"]:
                    self.enabled = False
                    self._segs.clear()
                    self._glide = None
                    self.events.append(("abort",))
                    self.status["aborted"] = True
                elif rise["f8"]:
                    self.enabled = not self.enabled
                    self.log(f"F8: counter {'ON' if self.enabled else 'OFF'}  (Siege in front: {in_game})")
                    self._segs.clear()
                    self._glide = None
                    self.status["aborted"] = False
                    self.events.append(("toggle", self.enabled))
                # tuning keys only count while Siege is in front - F3/F4/F6/F7 pressed in another game must not
                # quietly change your guns
                if in_game and (rise["f6"] or rise["f7"]):   # this gun: F6 less pull-down, F7 more (+Shift: end of spray)
                    self.events.append(("late" if W.key_down(0x10) else "gain", -0.03 if rise["f6"] else 0.03))
                if in_game and (rise["f3"] or rise["f4"]):   # this gun: F3 pull more LEFT, F4 pull more RIGHT
                    self.events.append(("side", -0.02 if rise["f3"] else 0.02))
                if in_game and self.follow_slots:
                    pick = "primary" if (rise["x2"] or rise["k1"]) else "secondary" if (rise["x1"] or rise["k2"]) else None
                    if pick and pick != self.slot:
                        self.slot = pick
                        self.events.append(("slot", pick))
                if self.enabled != seen_enabled or in_game != seen_in_game:
                    self.log(f"counter {'ON' if self.enabled else 'OFF'}, Siege in front: {in_game}, slot {self.slot}, "
                             f"strength {self.strength}")
                    if in_game and in_game != seen_in_game:
                        try:
                            wr, cr = W.foreground_rects()
                            self.log(f"   Siege window {wr}, picture area {cr}, cursor clip {W.clip_rect()}, cursor at "
                                     f"{W.cursor_pos()} ({W.cursor_debug()})")
                        except Exception as ex:
                            self.log(f"   Siege window unreadable: {ex}")
                    seen_enabled, seen_in_game = self.enabled, in_game
                ads_held = W.key_down(W.VK_RBUTTON)
                self.status["ads"] = ads_held
                plan = self._plan()
                if ads_held or not self.dpc_hip[0]:          # aiming: this weapon's sight decides (a 2.5x scope turns
                    dx_, dy_ = getattr(plan, "dpc_ads", None) or self.dpc      # the camera 2.5x less per count)
                else:
                    dx_, dy_ = self.dpc_hip
                # menu guard: a visible cursor means a menu - unless you are holding right mouse (aiming) OR left mouse
                # (firing), both of which only happen in the game.  (Siege sometimes reports its cursor as showing
                # while you play; the old rule then silently did nothing.)
                menu = cursor and not ads_held and not cur["lmb"]
                ready = (self.enabled and in_game and not menu and not self.calibrating
                         and dx_ and dy_ and self._plan() is not None)
                self.status["need_setup"] = not (dx_ and dy_)
                aim = ads_held or not self.ads_only
                if rise["lmb"] and self.enabled and not (ready and aim):
                    why = (f"Siege is not the window in front (in front: {W.foreground_exe() or W.foreground_class()})" if not in_game else
                           f"a menu cursor is showing and right mouse is not held ({W.cursor_debug()})" if menu else
                           "sensitivity is not set" if not (dx_ and dy_) else
                           f"no counter for the {self.slot} weapon (none, or its recording is unreliable)" if plan is None else
                           "setup is measuring" if self.calibrating else
                           "you are not aiming (right mouse not held) - turn off 'Only while aiming' if you use toggle-aim")
                    self.status["why"] = why
                    self.log(f"fire pressed but the counter did nothing: {why}")
                if ready and plan is not None:
                    ammo_ok = _ammo_ref().firing_ok()       # False only when the screen-read ammo says dry
                    safe_ok = (not self.strict_safety) or (self.hid_ok and self.ammo_running and ammo_ok)
                    if plan.auto:
                        if cur["lmb"] and aim and not firing and ammo_ok and safe_ok:
                            firing, burst_t0 = True, now
                            raw = to_counts_cached(plan, dx_, dy_, self._gain(plan))
                            sh = apply_mods(raw, ramp_up=self.ramp_up, jitter=self.jitter,
                                            jitter_pct=self.jitter_pct, seed=int(now * 1000) & 0xFFFF)
                            # burst_detect: skip the first N shots' counter entirely so tap-fire is uninterrupted
                            start_i = int(self.burst_shots) if self.burst_detect else 0
                            sh_fire = sh[start_i:]
                            if self.continuous_glide:
                                # One velocity-continuous cumulative curve instead of per-shot windows.
                                # lead > 0 makes the counter start moving BEFORE each kick lands, so there's no
                                # yank at the beginning of each shot.
                                self._glide = self._build_glide(sh_fire, plan.interval, self.smoothness, self.lag,
                                                                lead=self.glide_lead)
                                self._glide_t0 = now
                                self._glide_sent = [0.0, 0.0]
                                self._ax = self._ay = 0.0
                            else:
                                for i, (t, mx, my) in enumerate(sh_fire):
                                    gap = (sh_fire[i + 1][0] - t) if i + 1 < len(sh_fire) else (
                                        t - sh_fire[i - 1][0] if i else plan.interval)
                                    base_win = max(0.012, 0.75 * gap)
                                    win = base_win * (1.0 + 1.5 * self.smoothness)
                                    self._schedule(now, t, mx, my, min(0.12, win))
                            self.status["last"] = f"{plan.name}: firing..."
                            self.status["why"] = ""
                            burst_sh, burst_name = sh, plan.name
                            self._sent = [0, 0]
                            self._refused = 0
                            self._diag_reset()
                            # closed-loop starts measuring the view's drift from now
                            _cl_ref().set_deg_per_count(dy_)
                            _cl_ref().start_spray()
                            mods = []
                            if self.ramp_up: mods.append("ramp")
                            if self.jitter: mods.append("jitter")
                            if self.burst_detect: mods.append(f"burst-skip-first-{start_i}")
                            if self.continuous_glide: mods.append(f"glide({len(self._glide or ())} samples)")
                            mod_s = f"  [{'+'.join(mods)}]" if mods else ""
                            self.log(f"spray start: {plan.name} ({self.slot})  strength {self._gain(plan)}  side pull "
                                     f"{getattr(plan, 'side_bias', 0.0):+.2f} deg/shot  deg/count {dx_:.5f}  "
                                     f"{'aiming' if ads_held else 'hip fire'}{mod_s}")
                        elif cur["lmb"] and aim and not firing and not safe_ok:
                            # strict safety said no - log once
                            self.status["why"] = "strict safety: HID bridge / ammo detector not ready"
                            if rise["lmb"]:
                                self.log(f"strict safety blocked spray: hid_ok={self.hid_ok} ammo_running={self.ammo_running} ammo_ok={ammo_ok}")
                        elif firing and (cur["lmb"] and aim) and not ammo_ok and (self._segs or self._glide):
                            # mid-spray: ammo detector just saw 0 - cancel pending counter pulls
                            self._cancel_future(now)
                            self._glide = None
                            self.log(f"{plan.name}: ammo detector says 0 - cancelling remaining counter")
                        elif firing and not (cur["lmb"] and aim):
                            firing = False
                            # Sum the pitch-counts for shots whose time already came - that's what the counter was
                            # asked to pull.  The residual = sum of shots for which the counter did NOT land in
                            # time (or where closed-loop measured leftover drift).  Without closed-loop we treat
                            # residual = 0 and the learner is a no-op.
                            dur = now - burst_t0
                            expected = sum(my for (t, _, my) in burst_sh if t <= dur)
                            residual = _cl_ref().end_spray()
                            if _spray_end_hook is not None:
                                try:
                                    _spray_end_hook(plan.name, expected, residual)
                                except Exception as ex:
                                    self.log(f"spray-end hook error: {ex}")
                            self._cancel_future(now)
                            # Continuous glide: truncate the curve to "what was fired + a short tail so the
                            # remaining Gaussian-blurred counter for the last shot is still delivered".
                            # Without this the view would visibly rise at release because the blurred
                            # trailing half of each shot's counter wouldn't arrive.
                            if self._glide:
                                t_now = now - self._glide_t0
                                # Gaussian sigma scales with smoothness; keep the trailing 4-sigma so the
                                # already-fired shots' blurs land in full (the view doesn't visibly rise at release).
                                sigma = max(0.006, plan.interval * (0.30 + 1.2 * self.smoothness))
                                tail = min(0.4, 4.0 * sigma)
                                self._glide = [(t, dx, dy) for (t, dx, dy) in self._glide if t <= t_now + tail]
                                if not self._glide:
                                    self._glide = None
                            dur = now - burst_t0
                            n = sum(1 for t, _, _ in burst_sh if t <= dur)
                            self.status["sprays"] += 1
                            self.status["last"] = (f"{burst_name}: countered {n} shot{'s' if n != 1 else ''} in {dur:.1f} s"
                                                   + ("  (whole magazine)" if n >= len(burst_sh) else ""))
                            self.log(f"spray end after {now - burst_t0:.2f}s: mouse moved {self._sent[0]:+d} right, "
                                     f"{self._sent[1]:+d} down so far (counts)"
                                     + (f"  - WINDOWS REFUSED {self._refused} of the moves" if self._refused else
                                        "  - Windows accepted every move"))
                            self.log("   " + self._diag_text())
                    else:
                        if rise["lmb"] and aim and ammo_ok and safe_ok:
                            if now - last_click > max(0.5, 2.2 * plan.interval):
                                semi_idx = 0
                            if semi_idx < len(plan.shots):
                                raw = to_counts_cached(plan, dx_, dy_, self._gain(plan))
                                sh = apply_mods(raw, ramp_up=self.ramp_up, jitter=self.jitter,
                                                seed=(int(now * 1000) & 0xFFFF) + semi_idx)
                                _, mx, my = sh[semi_idx]
                                self._schedule(now, 0.0, mx, my, 0.03 * (1.0 + 1.5 * self.smoothness))
                            semi_idx += 1
                            last_click = now
                            self.status["last"] = f"{plan.name}: click {semi_idx}, countered"
                            self.status["why"] = ""
                            self.log(f"click {semi_idx}: {plan.name} ({self.slot})   previous click: " + self._diag_text())
                            self._diag_reset()
                else:
                    if firing:
                        firing = False
                    if not ready:
                        self._segs.clear()
                        self._glide = None
                        self._ax = self._ay = 0.0
                self.status["firing"] = firing
                if self._glide:
                    self._glide_pump(now)
                elif self._segs:
                    self._pump(now)
                # drain any batched Pico deltas so nothing sits in the queue at spray end
                _pico_ref().flush()
                prev = cur
                # faster tick when the glide is active: 1 ms vs 2 ms, so the glide samples at its real resolution
                time.sleep(0.001 if self._glide else 0.002)
              except Exception as ex:                   # keep running, but say what went wrong
                import traceback
                self.log("ENGINE ERROR: " + "".join(traceback.format_exception_only(type(ex), ex)).strip())
                self._segs.clear()
                time.sleep(0.05)
        finally:
            W.timer_1ms(False)


def to_counts_cached(plan, dpx, dpy, strength):
    from .model import to_counts
    key = (dpx, dpy, strength)
    c = getattr(plan, "_counts", None)
    if c is None or c[0] != key:
        c = plan._counts = (key, to_counts(plan, dpx, dpy, strength))
    return c[1]


_RAMP = (0.60, 0.80, 0.95)                                   # first 3 shots at these fractions of full counter


def apply_mods(shots, ramp_up=False, jitter=False, jitter_pct=4, seed=0):
    """Return a modified copy of shots with ramp-up and/or jitter applied.

    ramp_up: first 3 shots scaled by _RAMP (60/80/95%) so the counter eases in.
    jitter:  ±jitter_pct% deterministic per-shot variation, seeded so the same spray yields the same jitter.
    """
    if not shots:
        return shots
    out = list(shots)
    import random
    rng = random.Random(seed) if jitter else None
    span = 2.0 * (jitter_pct / 100.0)                       # e.g. 4% -> 0.08 range
    for i, (t, mx, my) in enumerate(out):
        sx = sy = 1.0
        if ramp_up and i < len(_RAMP):
            sx *= _RAMP[i]
            sy *= _RAMP[i]
        if jitter:
            sx *= 1.0 + (rng.random() - 0.5) * span
            sy *= 1.0 + (rng.random() - 0.5) * span
        if sx != 1.0 or sy != 1.0:
            out[i] = (t, mx * sx, my * sy)
    return out
