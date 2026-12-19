"""R6 Counter - main window, setup dialog, entry point."""
import ctypes
import sys
import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout,
                               QWidget)

from . import theme as T
from . import siege_settings
from . import winput as W
from .engine import Engine
from .model import Data, load_settings, make_plan, save_settings
from .loadout import LoadoutPage
from .pages import OperatorsPage, ReadyPage, lab, set_text
from .widgets import FlatButton, RedButton, Stepper


class StatusPill(QWidget):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.text, self.color = "COUNTER OFF", T.MUTED
        self.setFixedSize(260, 44)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def set(self, text, color):
        if (text, color) != (self.text, self.color):
            self.text, self.color = text, color
            self.update()

    def mousePressEvent(self, _):
        self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(20, 25, 35, 210))
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.drawRect(r)
        p.setBrush(self.color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(22, r.center().y()), 6, 6)
        p.setFont(T.head(22))
        p.setPen(T.WHITE)
        p.drawText(QRectF(40, 0, r.width() - 46, r.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)


# ================================================================================================ setup dialog ===
class SetupDialog(QDialog):
    """Sensitivity from your Siege settings file - you only type your mouse DPI."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("Sensitivity")
        self.setModal(True)
        self.setFixedSize(660, 600)
        self.setStyleSheet("QDialog { background: #2a3242; }"
                           "QSpinBox, QDoubleSpinBox { background: rgba(14,18,26,220); border: 1px solid #56627a; "
                           "padding: 6px 10px; color: #f7fafc; min-width: 120px; }"
                           "QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #ff3d2f; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(36, 28, 36, 28)
        v.setSpacing(10)
        v.addWidget(lab("SENSITIVITY", T.head(46)))
        self.src = lab("", T.body(14), T.MUTED, wrap=True)
        v.addWidget(self.src)
        v.addSpacing(10)
        s = app.s

        def spin(lo, hi, val, dec=0, step=1, special=""):
            sp = QDoubleSpinBox()
            sp.setDecimals(dec)
            sp.setRange(lo, hi)
            sp.setSingleStep(step)
            sp.setValue(val)
            sp.setFont(T.head(24))
            sp.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            sp.setAlignment(Qt.AlignmentFlag.AlignRight)
            if special:
                sp.setSpecialValueText(special)
            sp.valueChanged.connect(self._update)
            return sp

        def row(title, hint, *widgets):
            h = QHBoxLayout()
            tv = QVBoxLayout()
            tv.setSpacing(0)
            tv.addWidget(lab(title, T.head(24)))
            if hint:
                tv.addWidget(lab(hint, T.body(13), T.MUTED))
            h.addLayout(tv, 1)
            for w in widgets:
                h.addWidget(w)
            v.addLayout(h)
            v.addSpacing(6)

        self.dpi = spin(0, 32000, s.get("dpi") or 0, 0, 50, "TYPE DPI")
        row("MOUSE DPI", "From your mouse software (Siege does not store it).", self.dpi)
        self.res = lab("", T.head(24), align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row("RESOLUTION", "From Siege.", self.res)
        self.hx = spin(1, 100, 10)
        self.hy = spin(1, 100, 10)
        row("SENSITIVITY", "Horizontal / vertical, as in Siege's mouse settings.", self.hx, self.hy)
        self.ads = spin(1, 200, 50)
        row("ADS SENSITIVITY", "Siege's ADS value (50 = about 85% of normal on 1x sights).", self.ads)
        self.result = lab("", T.body(16, True), T.GOOD, wrap=True)
        self.result.setMinimumHeight(54)
        v.addWidget(self.result)
        v.addStretch(1)
        bot = QHBoxLayout()
        reload_btn = FlatButton("RELOAD FROM SIEGE", 18, 40)
        reload_btn.clicked.connect(self._load_file)
        bot.addWidget(reload_btn)
        bot.addStretch(1)
        cancel = FlatButton("CANCEL", 22, 44)
        cancel.clicked.connect(self.reject)
        bot.addWidget(cancel)
        self.save = RedButton("SAVE", 30, 50)
        self.save.setFixedWidth(170)
        self.save.clicked.connect(self._save)
        bot.addWidget(self.save)
        v.addLayout(bot)
        self.extra = {"msu": s.get("msu") or 0.02, "ads_mu": s.get("ads_mu") or 0.02}
        if s.get("hip_x"):
            for w, k in ((self.hx, "hip_x"), (self.hy, "hip_y"), (self.ads, "ads")):
                w.setValue(s[k])
            self.res.setText(s.get("res", "1920 x 1080"))
            self.src.setText("Your saved values. RELOAD FROM SIEGE reads the game's settings file again.")
        else:
            self._load_file()
        self._update()

    def _load_file(self):
        v = siege_settings.read()
        if not v:
            set_text(self.src, "Siege's settings file was not found - type your values in.", T.AMBER)
            return
        for w, k in ((self.hx, "hip_x"), (self.hy, "hip_y"), (self.ads, "ads")):
            w.blockSignals(True)
            w.setValue(v[k])
            w.blockSignals(False)
        self.extra = {"msu": v["msu"], "ads_mu": v["ads_mu"]}
        self.res.setText(f"{v['res_w']} x {v['res_h']}")
        note = "Filled in from your Siege settings. Only the DPI is up to you."
        if v["ads_specific"]:
            note += " You use per-zoom ADS values; the 1x one is used."
        if v["toggle_aim"]:
            note += " You use toggle-aim: turn off 'Only while aiming' on the READY screen."
        set_text(self.src, note, T.MUTED)
        self._update()

    def _calc(self):
        return siege_settings.compute(self.hx.value(), self.hy.value(), self.ads.value(), self.extra["msu"],
                                      self.extra["ads_mu"], dpi=self.dpi.value() or None)

    def _update(self, *_):
        r = self._calc()
        ok = self.dpi.value() > 0
        self.save.setEnabled(ok)
        if ok:
            set_text(self.result, f"Hip-fire  {r['cm360_hip']:.1f} cm / 360\u00b0      Aiming  {r['cm360_ads']:.1f} cm / 360\u00b0\n"
                                  f"Should match how far you move your mouse for a full turn in game.", T.GOOD)
        else:
            set_text(self.result, "Type your mouse DPI to finish.", T.AMBER)

    def _save(self):
        a, r = self.app, self._calc()
        a.s.update({"dpi": int(self.dpi.value()), "hip_x": self.hx.value(), "hip_y": self.hy.value(), "ads": self.ads.value(),
                    "msu": self.extra["msu"], "ads_mu": self.extra["ads_mu"], "res": self.res.text(),
                    "deg_per_count_x": r["ads"][0], "deg_per_count_y": r["ads"][1],
                    "hip_dpc_x": r["hip"][0], "hip_dpc_y": r["hip"][1], "calib_quality": "from Siege settings"})
        a.changed()
        self.accept()


# ================================================================================================= main window ===
class MainWindow(QWidget):
    def __init__(self, data, settings):
        super().__init__()
        self.data, self.s = data, settings
        self.engine = Engine()
        self.side = settings["side"]
        self.op = settings["operator"]
        self.slot = settings["slot"]
        self.setWindowTitle("R6 Counter")
        self.resize(1360, 860)
        self.setMinimumSize(1200, 780)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(46, 18, 46, 30)
        outer.setSpacing(6)
        top = QHBoxLayout()
        self.stepper = Stepper()
        top.addWidget(self.stepper)
        top.addStretch(1)
        self.pill = StatusPill()
        self.pill.clicked.connect(self.toggle_counter)
        top.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignTop)
        self.setup_top = FlatButton("SETUP", 22, 44)
        self.setup_top.clicked.connect(self.open_setup)
        top.addWidget(self.setup_top, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(top)
        self.stack = QStackedWidget()
        self.p_ops, self.p_load, self.p_ready = OperatorsPage(self), LoadoutPage(self), ReadyPage(self)
        for p in (self.p_ops, self.p_load, self.p_ready):
            self.stack.addWidget(p)
        outer.addWidget(self.stack, 1)
        self.stepper.clicked.connect(self.go)
        self.p_ops.proceed.connect(lambda: self.go(1))
        self.p_load.proceed.connect(lambda: self.go(2))
        self.page = 0
        self.p_ops.load(self.side, self.op)
        self.go(0)
        self._recompute_sens()
        self.push_engine()
        self.engine.log = self._log
        self._log(f"--- R6 Counter started: {self.op} / slot {self.slot} / master {self.s['strength']}% / "
                  f"deg per count aiming {self.dpc[0]}")
        self.engine.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)

    # -- derived state -------------------------------------------------------------------------------------
    @property
    def dpc(self):
        return (self.s["deg_per_count_x"], self.s["deg_per_count_y"])

    def picked_weapon(self, slot):
        if not self.op:
            return None
        names = self.data.operator_loadout(self.op)[slot]
        if not names:
            return None
        pick = self.s["weapon_pick"].get(self.op, {}).get(slot)
        if pick in names:
            return pick
        return next((n for n in names if self.data.weapons[n]["usable"] != "unreliable"), names[0])

    # -- actions -------------------------------------------------------------------------------------------
    def go(self, i):
        if i > 0 and not self.op:
            return
        self.page = i
        self.stack.setCurrentIndex(i)
        self.stepper.set_state(i, 2 if self.op else 0)
        if i == 0:
            self.p_ops.load(self.side, self.op)
        elif i == 1:
            self.p_load.load()
        else:
            self.p_ready.load()
        self.setFocus()

    def set_side(self, side):
        self.side = side
        self.s["side"] = side
        sel = next((i for i, o in enumerate(self.data.operators(side)) if o["name"] == self.op), -1)
        self.p_ops.load(side, self.op if sel >= 0 else None)

    def select_operator(self, side, idx):
        self.op = self.data.operators(side)[idx]["name"]
        self.s["operator"], self.s["side"] = self.op, side
        self.stepper.set_state(self.page, 2)
        self.changed()

    def pick_weapon(self, slot, name):
        self.s["weapon_pick"].setdefault(self.op, {})[slot] = name
        self.changed()

    def set_slot(self, slot):
        self.slot = slot
        self.s["slot"] = slot
        self.engine.slot = slot
        self.changed()

    def changed(self, save=True):
        self.push_engine()
        if self.page == 1:
            self.p_load.refresh()
        if self.page == 2:
            self.p_ready.refresh()
        if save:
            save_settings(self.s)

    def push_engine(self):
        e = self.engine
        for slot in ("primary", "secondary"):
            w = self.picked_weapon(slot)
            plan = None
            if w:
                wd = self.data.weapons[w]
                if wd["usable"] != "unreliable" or w in self.s["use_anyway"]:
                    plan = make_plan(self.data, w, self.s["attach_pick"].get(w))
                    plan.gain = self.gun_gain(w)          # F6/F7 / READY slider
                    plan.side_bias = self.gun_side(w)     # F3/F4 / READY slider, else the measured default
            e.plans[slot] = plan
        e.slot = self.slot
        e.dpc = self.dpc
        e.dpc_hip = (self.s.get("hip_dpc_x"), self.s.get("hip_dpc_y"))
        e.strength = (self.s.get("strength_x", 0) / 100.0, self.s["strength"] / 100.0)
        e.ads_only = self.s["ads_only"]
        e.follow_slots = self.s["follow_slots"]
        e.lag = self.s["lag_ms"] / 1000.0

    def _recompute_sens(self):
        s = self.s
        if s.get("hip_x") and s.get("ads"):
            r = siege_settings.compute(s["hip_x"], s["hip_y"] or s["hip_x"], s["ads"], s.get("msu") or 0.02, s.get("ads_mu") or 0.02)
            s["deg_per_count_x"], s["deg_per_count_y"] = r["ads"]
            s["hip_dpc_x"], s["hip_dpc_y"] = r["hip"]

    def _log(self, msg):
        """counter.log next to the settings - what the counter did on every spray, or why it did nothing."""
        try:
            from .model import settings_path
            p = settings_path().with_name("counter.log")
            if p.exists() and p.stat().st_size > 300_000:
                p.write_text("", encoding="utf-8")
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("%H:%M:%S ") + msg + "\n")
        except Exception:
            pass

    def gun_gain(self, w):
        return float(self.s.get("weapon_gain", {}).get(w, 1.0))

    def gun_side(self, w):
        """Sideways pull for this gun (deg per shot, + = right): your own setting, else the measured default."""
        mine = self.s.get("side_bias", {})
        if w in mine:
            return float(mine[w])
        # the confirmed-working build had no sideways pull; the measured pull is only used when switched on
        return float(self.data.weapons[w].get("side_default", 0.0)) if self.s.get("auto_side") else 0.0

    def tune_gun(self, what, d):
        """Live per-gun tuning for the weapon in hand: what = 'gain' (up/down x) or 'side' (deg per shot, + = right)."""
        w = self.picked_weapon(self.slot)
        if not w:
            return
        if what == "gain":
            g = self.s.setdefault("weapon_gain", {})
            g[w] = round(max(0.7, min(1.4, float(g.get(w, 1.0)) + d)), 3)
            self._tone(500 + 400 * g[w])
        else:
            b = self.s.setdefault("side_bias", {})
            b[w] = round(max(-0.6, min(0.6, self.gun_side(w) + d)), 3)
            self._tone(800 + 600 * b[w])
        if self.page == 2:
            self.p_ready.load()
        self.changed()

    def nudge_strength(self, d):
        self.s["strength"] = max(0, min(150, int(self.s["strength"]) + d))
        self._tone(700 + 4 * self.s["strength"])
        if self.page == 2:
            self.p_ready.load()
        self.changed()

    def _tone(self, hz):
        if not self.s["beep"]:
            return
        try:
            import winsound
            threading.Thread(target=winsound.Beep, args=(int(hz), 45), daemon=True).start()
        except Exception:
            pass

    def toggle_counter(self):
        if not self.dpc[0]:
            self.open_setup()
            return
        self.engine.enabled = not self.engine.enabled
        self.engine.status["aborted"] = False
        self._beep(self.engine.enabled)

    def open_setup(self):
        was = self.engine.enabled
        self.engine.enabled = False
        SetupDialog(self).exec()
        self.engine.enabled = was and bool(self.dpc[0])
        self.p_ready.refresh()
        self.push_engine()

    def _beep(self, on):
        if not self.s["beep"]:
            return
        try:
            import winsound
            threading.Thread(target=winsound.Beep, args=(1000 if on else 520, 70), daemon=True).start()
        except Exception:
            pass

    def _tick(self):
        e = self.engine
        while e.events:
            ev = e.events.pop(0)
            if ev[0] == "toggle":
                self._beep(ev[1])
            elif ev[0] == "strength":
                self.nudge_strength(ev[1])
            elif ev[0] in ("gain", "side"):
                self.tune_gun(ev[0], ev[1])
            elif ev[0] == "abort":
                self._beep(False)
            elif ev[0] == "slot":
                self.slot = ev[1]
                self.s["slot"] = ev[1]
                if self.page == 1:
                    self.p_load.refresh()
                if self.page == 2:
                    self.p_ready.refresh()
        st = e.status
        need = not self.dpc[0]
        if need:
            self.pill.set("SETUP NEEDED", T.AMBER)
        elif e.enabled:
            w = self.picked_weapon(self.slot) or ""
            g = self.gun_gain(w) if w else 1.0
            b = self.gun_side(w) if w else 0.0
            side = f"{abs(b):.2f}\u00b0 {'R' if b > 0 else 'L'}" if abs(b) > 1e-9 else "0\u00b0"
            self.pill.set(f"ON  \u00b7  {g * 100:.0f}%  \u00b7  {side}" if st["in_game"] else "ON - WAITING FOR SIEGE",
                          T.RED if st["in_game"] else T.AMBER)
        else:
            self.pill.set("COUNTER OFF", T.MUTED)
        if self.page == 2:
            self.p_ready.update_status(e.enabled, st["in_game"], need, ("DID NOTHING: " + st["why"]) if st["why"] else st["last"], st["aborted"])

    # -- keyboard --------------------------------------------------------------------------------------------
    def keyPressEvent(self, ev):
        k = ev.key()
        if self.page == 0:
            g = self.p_ops.grid
            n = len(g.items)
            if k == Qt.Key.Key_F:
                self.set_side("defense" if self.side == "attack" else "attack")
                return
            move = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -7, Qt.Key.Key_Down: 7}.get(k)
            if move and n:
                i = max(0, min(n - 1, (g.sel if g.sel >= 0 else 0) + (move if g.sel >= 0 else 0)))
                g.set_selected(i)
                self.select_operator(self.side, i)
                self.p_ops.show_operator(self.side, i)
                return
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.op:
                self.go(1)
                return
        else:
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.page == 1:
                self.go(2)
                return
            if k == Qt.Key.Key_Escape:
                self.go(self.page - 1)
                return
            if self.page == 1:
                if k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                    self.p_load.step_weapon(-1 if k == Qt.Key.Key_Left else 1)
                    return
                if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    self.set_slot("secondary" if self.slot == "primary" else "primary")
                    return
        super().keyPressEvent(ev)

    def paintEvent(self, _):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, T.BG_TOP)
        g.setColorAt(1, T.BG_BOT)
        p.fillRect(self.rect(), g)
        # soft light from the upper right, like the game's menu backdrop
        rg = QLinearGradient(self.width(), 0, self.width() * 0.4, self.height() * 0.8)
        rg.setColorAt(0, QColor(255, 255, 255, 16))
        rg.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(self.rect(), rg)

    def showEvent(self, ev):
        super().showEvent(ev)
        try:                                           # dark title bar
            ctypes.windll.dwmapi.DwmSetWindowAttribute(int(self.winId()), 20, ctypes.byref(ctypes.c_int(1)), 4)
        except Exception:
            pass

    def closeEvent(self, ev):
        """Closing the window ENDS the app - no counter may keep running in the background."""
        self.engine.enabled = False
        self.engine.stop()
        save_settings(self.s)
        self._log("--- R6 Counter closed")
        from . import single
        single.release()
        super().closeEvent(ev)
        import os
        os._exit(0)


def selftest():
    """Builds every screen without showing anything - used to check the packaged exe is complete."""
    import os
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    app = QApplication(sys.argv[:1])
    app.setStyleSheet(T.QSS)
    data = Data()
    s = dict(load_settings())
    s.update({"operator": "Ash", "side": "attack"})
    win = MainWindow(data, s)
    win.show()
    for i in range(3):
        win.go(i)
        app.processEvents()
        assert not win.grab().isNull()
    win.engine.stop()
    msg = f"SELFTEST OK  weapons={len(data.weapons)} operators={sum(len(v) for v in data.sides.values())}"
    print(msg)
    if len(sys.argv) > 2:                         # the windowed exe has no console: write the result to a file too
        open(sys.argv[2], "w", encoding="utf-8").write(msg)
    return 0


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv[1:])
    if "--selftest" in argv:
        return selftest()
    from . import single
    app = QApplication(sys.argv[:1])
    app.setStyleSheet(T.QSS)
    app.setFont(T.body(15))
    data = Data()
    s = load_settings()
    win = MainWindow(data, s)
    single.take_over(win._log)
    win.show()
    if not win.dpc[0]:
        QTimer.singleShot(700, win.open_setup)
    rc = app.exec()
    single.release()
    import os
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
