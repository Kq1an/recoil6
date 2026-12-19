"""The live counter: watches the mouse buttons and, while you fire in Siege, plays the opposite of the recorded recoil
as small relative mouse moves.  Acts only while Siege is the window in front and no menu cursor is showing."""
import threading
import time

from . import winput as W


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
        self.status = {"in_game": False, "firing": False, "shots": 0, "last": "", "need_setup": True, "aborted": False,
                       "why": ""}
        self.events = []                                       # ("toggle", bool) | ("slot", str) | ("abort",)
        self.calibrating = False                               # engine stays quiet while setup is measuring
        self.log = lambda msg: None                            # set by the app: one line per spray / refusal
        self._sent = [0, 0]
        self._stop = threading.Event()
        self._th = None
        self._segs = []
        self._ax = self._ay = 0.0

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
        for s in self._segs:
            frac = 1.0 if s.dur <= 0 else min(1.0, max(0.0, (now - s.start) / s.dur))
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
            W.mouse_move(sx, sy)
            self._sent[0] += sx
            self._sent[1] += sy

    def _cancel_future(self, now):
        """Trigger let go: drop the counters of shots that will never be fired.  A shot whose time has already come
        WAS fired (its kick lands a moment later), so its counter is kept."""
        self._segs = [s for s in self._segs if s.shot <= now]

    # -- main loop -------------------------------------------------------------------------------------
    def _run(self):
        W.timer_1ms(True)
        prev = {k: False for k in ("f3", "f4", "f6", "f7", "f8", "f10", "lmb", "x1", "x2", "k1", "k2")}
        in_game, in_game_t, cursor = False, 0.0, False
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
                if rise["f10"]:
                    self.enabled = False
                    self._segs.clear()
                    self.events.append(("abort",))
                    self.status["aborted"] = True
                elif rise["f8"]:
                    self.enabled = not self.enabled
                    self.log(f"F8: counter {'ON' if self.enabled else 'OFF'}  (Siege in front: {in_game})")
                    self._segs.clear()
                    self.status["aborted"] = False
                    self.events.append(("toggle", self.enabled))
                if rise["f6"] or rise["f7"]:                 # this gun: F6 less pull-down, F7 more
                    self.events.append(("gain", -0.03 if rise["f6"] else 0.03))
                if rise["f3"] or rise["f4"]:                 # this gun: F3 pull more LEFT, F4 pull more RIGHT
                    self.events.append(("side", -0.02 if rise["f3"] else 0.02))
                if in_game and self.follow_slots:
                    pick = "primary" if (rise["x2"] or rise["k1"]) else "secondary" if (rise["x1"] or rise["k2"]) else None
                    if pick and pick != self.slot:
                        self.slot = pick
                        self.events.append(("slot", pick))
                if self.enabled != seen_enabled or in_game != seen_in_game:
                    self.log(f"counter {'ON' if self.enabled else 'OFF'}, Siege in front: {in_game}, slot {self.slot}, "
                             f"strength {self.strength}")
                    seen_enabled, seen_in_game = self.enabled, in_game
                ads_held = W.key_down(W.VK_RBUTTON)
                dx_, dy_ = self.dpc if (ads_held or not self.dpc_hip[0]) else self.dpc_hip
                ready = (self.enabled and in_game and not cursor and not self.calibrating
                         and dx_ and dy_ and self._plan() is not None)
                self.status["need_setup"] = not (dx_ and dy_)
                aim = ads_held or not self.ads_only
                plan = self._plan()
                if rise["lmb"] and self.enabled and not (ready and aim):
                    why = (f"Siege is not the window in front (in front: {W.foreground_exe() or W.foreground_class()})" if not in_game else
                           "a menu cursor is showing" if cursor else
                           "sensitivity is not set" if not (dx_ and dy_) else
                           f"no counter for the {self.slot} weapon (none, or its recording is unreliable)" if plan is None else
                           "setup is measuring" if self.calibrating else
                           "you are not aiming (right mouse not held) - turn off 'Only while aiming' if you use toggle-aim")
                    self.status["why"] = why
                    self.log(f"fire pressed but the counter did nothing: {why}")
                if ready and plan is not None:
                    if plan.auto:
                        if cur["lmb"] and aim and not firing:
                            firing, burst_t0 = True, now
                            sh = to_counts_cached(plan, dx_, dy_, self._gain(plan))
                            for i, (t, mx, my) in enumerate(sh):
                                gap = (sh[i + 1][0] - t) if i + 1 < len(sh) else (t - sh[i - 1][0] if i else plan.interval)
                                self._schedule(now, t, mx, my, min(0.05, max(0.012, 0.75 * gap)))   # as in the confirmed-working build
                            self.status["last"] = f"{plan.name}: {len(sh)} shots"
                            self.status["why"] = ""
                            self._sent = [0, 0]
                            self.log(f"spray start: {plan.name} ({self.slot})  strength {self._gain(plan)}  side pull "
                                     f"{getattr(plan, 'side_bias', 0.0):+.2f} deg/shot  deg/count {dx_:.5f}  "
                                     f"{'aiming' if ads_held else 'hip fire'}")
                        elif firing and not (cur["lmb"] and aim):
                            firing = False
                            self._cancel_future(now)
                            self.log(f"spray end after {now - burst_t0:.2f}s: mouse moved {self._sent[0]:+d} right, "
                                     f"{self._sent[1]:+d} down so far (counts)")
                    else:
                        if rise["lmb"] and aim:
                            if now - last_click > max(0.5, 2.2 * plan.interval):
                                semi_idx = 0
                            if semi_idx < len(plan.shots):
                                _, mx, my = to_counts_cached(plan, dx_, dy_, self._gain(plan))[semi_idx]
                                self._schedule(now, 0.0, mx, my, 0.03)
                            semi_idx += 1
                            last_click = now
                            self.status["last"] = f"{plan.name}: shot {semi_idx}"
                            self.status["why"] = ""
                            self.log(f"click {semi_idx}: {plan.name} ({self.slot})")
                else:
                    if firing:
                        firing = False
                    if not ready:
                        self._segs.clear()
                        self._ax = self._ay = 0.0
                self.status["firing"] = firing
                if self._segs:
                    self._pump(now)
                prev = cur
                time.sleep(0.002)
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
