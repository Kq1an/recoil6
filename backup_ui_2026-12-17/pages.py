"""The three screens: OPERATORS -> LOADOUT -> READY."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from . import theme as T
from .model import ASSETS, BARREL, GRIP, SLOT_LABEL, make_plan, path_points, pretty
from .widgets import FlatButton, OperatorGrid, RedButton, SideTabs, Toggle, pix


def lab(text="", font=None, color=T.WHITE, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, wrap=False):
    l = QLabel(text)
    l.setFont(font or T.body(15))
    l.setStyleSheet(f"color: rgb({color.red()},{color.green()},{color.blue()}); background: transparent;")
    l.setAlignment(align)
    l.setWordWrap(wrap)
    return l


def set_text(l, text, color=None):
    l.setText(text)
    if color is not None:
        l.setStyleSheet(f"color: rgb({color.red()},{color.green()},{color.blue()}); background: transparent;")


class Card(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.setStyleSheet("#card { background: rgba(28,34,46,215); border: 1px solid rgba(255,255,255,26); }")


def row_toggle(text, hint, on):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 4, 0, 4)
    v = QVBoxLayout()
    v.setSpacing(0)
    v.addWidget(lab(text, T.head(21)))
    if hint:
        v.addWidget(lab(hint, T.body(13), T.MUTED))
    h.addLayout(v, 1)
    t = Toggle(on)
    h.addWidget(t)
    return w, t


# ================================================================================================= operators ===
class OperatorsPage(QWidget):
    proceed = Signal()

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._icons = {}
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(26)
        left = QVBoxLayout()
        left.setSpacing(18)
        self.tabs = SideTabs()
        left.addWidget(self.tabs)
        self.grid = OperatorGrid()
        left.addWidget(self.grid, 1)
        root.addLayout(left, 1)
        self.panel = Card()
        self.panel.setFixedWidth(400)
        pv = QVBoxLayout(self.panel)
        pv.setContentsMargins(26, 24, 26, 24)
        pv.setSpacing(6)
        self.icon = QLabel()
        self.icon.setFixedSize(150, 150)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pv.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignLeft)
        self.name = lab("", T.head(64))
        self.side = lab("", T.body(15, True), T.RED)
        pv.addWidget(self.name)
        pv.addWidget(self.side)
        pv.addSpacing(12)
        self.prim_t, self.prim = lab("PRIMARY WEAPONS", T.head(20), T.MUTED), lab("", T.body(19), wrap=True)
        self.sec_t, self.sec = lab("SECONDARY WEAPONS", T.head(20), T.MUTED), lab("", T.body(19), wrap=True)
        pv.addWidget(self.prim_t)
        pv.addWidget(self.prim)
        pv.addSpacing(14)
        pv.addWidget(self.sec_t)
        pv.addWidget(self.sec)
        self.note = lab("", T.body(14), T.AMBER, wrap=True)
        pv.addWidget(self.note)
        pv.addStretch(1)
        self.go = RedButton("SELECT LOADOUT", 36, 66)
        self.go.clicked.connect(self.proceed.emit)
        pv.addWidget(self.go)
        root.addWidget(self.panel)
        self.tabs.changed.connect(self._side_changed)
        self.grid.selected.connect(self._picked)
        self.grid.activated.connect(lambda i: self.proceed.emit())

    def icon_pix(self, icon):
        if icon not in self._icons:
            self._icons[icon] = pix(f"ops/{icon}.png")
        return self._icons[icon]

    def load(self, side, op_name):
        self.tabs.set_side(side)
        ops = self.app.data.operators(side)
        empty = pix("swords.png" if side == "attack" else "rook.png")
        sel = next((i for i, o in enumerate(ops) if o["name"] == op_name), -1)
        self.grid.set_items([(o["name"], self.icon_pix(o["icon"])) for o in ops], empty, sel)
        self.show_operator(side, sel)

    def _side_changed(self, side):
        self.app.set_side(side)

    def _picked(self, i):
        self.app.select_operator(self.app.side, i)
        self.show_operator(self.app.side, i)

    def show_operator(self, side, i):
        ops = self.app.data.operators(side)
        ok = 0 <= i < len(ops)
        self.go.setEnabled(ok)
        if not ok:
            self.icon.clear()
            set_text(self.name, "SELECT AN OPERATOR")
            self.name.setFont(T.head(36))
            set_text(self.side, "")
            for w in (self.prim_t, self.prim, self.sec_t, self.sec, self.note):
                w.setVisible(False)
            return
        o = ops[i]
        self.name.setFont(T.head(64 if len(o["name"]) < 9 else 48))
        pm = self.icon_pix(o["icon"]).scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.icon.setPixmap(pm)
        set_text(self.name, o["name"].upper())
        set_text(self.side, "ATTACKER" if side == "attack" else "DEFENDER")
        lo = self.app.data.operator_loadout(o["name"])
        for t, w, names in ((self.prim_t, self.prim, lo["primary"]), (self.sec_t, self.sec, lo["secondary"])):
            t.setVisible(True)
            w.setVisible(True)
            w.setText("  ·  ".join(names) if names else "—")
        other = lo.get("other") or []
        shields = [x.split(" (")[0] for x in other if "hield" in x]
        self.note.setVisible(bool(shields))
        self.note.setText(("Shield: " + ", ".join(shields) + " - shields have no recoil data.") if shields else "")


# ==================================================================================================== ready ===
class SummaryCard(Card):
    def __init__(self, title):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 16, 24, 16)
        v.setSpacing(2)
        self.title = lab(title, T.head(20), T.MUTED)
        self.name = lab("", T.head(40))
        self.att = lab("", T.body(15), T.MUTED, wrap=True)
        self.state = lab("", T.body(14, True), T.GOOD)
        for w in (self.title, self.name, self.att, self.state):
            v.addWidget(w)
        self.setStyleSheet("#card { background: rgba(28,34,46,215); border: 1px solid rgba(255,255,255,26); }")

    def set_active(self, on):
        c = "rgba(255,61,47,230)" if on else "rgba(255,255,255,26)"
        self.setStyleSheet(f"#card {{ background: rgba(28,34,46,215); border: 1px solid {c}; border-left: {4 if on else 1}px solid {c}; }}")


class ReadyPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(30)
        left = QVBoxLayout()
        left.setSpacing(14)
        self.op = lab("", T.head(48))
        left.addWidget(self.op)
        self.cards = {"primary": SummaryCard("PRIMARY WEAPON"), "secondary": SummaryCard("SECONDARY WEAPON")}
        for c in self.cards.values():
            left.addWidget(c)
        left.addStretch(1)
        self.keys = lab("", T.body(15), T.MUTED, wrap=True)
        left.addWidget(self.keys)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(470)
        root.addWidget(lw)

        right = Card()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(30, 26, 30, 26)
        rv.setSpacing(10)
        self.btn = RedButton("TURN COUNTER ON", 40, 78)
        self.btn.clicked.connect(app.toggle_counter)
        rv.addWidget(self.btn)
        self.status = lab("", T.head(30))
        rv.addWidget(self.status)
        self.detail = lab("", T.body(15), T.MUTED, wrap=True)
        rv.addWidget(self.detail)
        rv.addSpacing(10)
        self.tune_title = lab("", T.head(24))
        rv.addWidget(self.tune_title)
        self.sliders = {}

        def slider(key, title, lo, hi, hint):
            rv.addWidget(lab(title, T.body(14, True), T.MUTED))
            sh = QHBoxLayout()
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(lo, hi)
            sl.valueChanged.connect(lambda v, k=key: self._slide(k, v))
            sh.addWidget(sl, 1)
            val = lab("", T.head(26), align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val.setFixedWidth(130)
            sh.addWidget(val)
            rv.addLayout(sh)
            if hint:
                rv.addWidget(lab(hint, T.body(13), T.MUTED, wrap=True))
            rv.addSpacing(2)
            self.sliders[key] = (sl, val)
        slider("gain", "UP / DOWN", 70, 140, "Spray at a wall.  Crosshair sinks = too much (F6),  still climbs = too little (F7).")
        slider("side", "SIDEWAYS PULL", -60, 60, "Gun drifts right = pull left (F3).  Drifts left = pull right (F4).  Small steps - 0.20\u00b0 a shot is already a lot.")
        slider("strength", "ALL GUNS  (master up / down)", 80, 120, "Leave at 100% - each gun already has its own setting above.")
        self.slider = self.sliders["strength"][0]
        rb = QHBoxLayout()
        rb.addStretch(1)
        self.reset_gun = FlatButton("RESET THIS GUN", 18, 36)
        self.reset_gun.clicked.connect(self._reset_gun)
        rb.addWidget(self.reset_gun)
        self.reset_all = FlatButton("RESET ALL STRENGTHS", 18, 36)
        self.reset_all.clicked.connect(self._reset_all)
        rb.addWidget(self.reset_all)
        rv.addLayout(rb)
        self.r_ads, self.t_ads = row_toggle("Only while aiming down sights", "The recoil was recorded while aiming. Turn off for hip fire, or if you use toggle-aim.", True)
        self.r_slot, self.t_slot = row_toggle("Follow my weapon buttons", "Mouse 5 / key 1 = primary, Mouse 4 / key 2 = secondary.", True)
        self.r_beep, self.t_beep = row_toggle("Beep when switched on / off", "", True)
        self.r_side, self.t_side = row_toggle("Measured sideways pull", "Off = no sideways pull unless you set one with F3 / F4.", False)
        for r in (self.r_ads, self.r_slot, self.r_beep, self.r_side):
            rv.addWidget(r)
        self.t_side.toggled.connect(lambda v: self._set("auto_side", v))
        self.t_ads.toggled.connect(lambda v: self._set("ads_only", v))
        self.t_slot.toggled.connect(lambda v: self._set("follow_slots", v))
        self.t_beep.toggled.connect(lambda v: self._set("beep", v))
        rv.addStretch(1)
        sens = QHBoxLayout()
        self.sens = lab("", T.body(15), wrap=True)
        sens.addWidget(self.sens, 1)
        self.setup_btn = FlatButton("SENSITIVITY", 22, 44)
        self.setup_btn.clicked.connect(app.open_setup)
        sens.addWidget(self.setup_btn)
        rv.addLayout(sens)
        root.addWidget(right, 1)

    @staticmethod
    def _label(key, v):
        if key == "side":
            return "OFF" if v == 0 else f"{abs(v) / 100:.2f}\u00b0 {'RIGHT' if v > 0 else 'LEFT'}"
        return f"{v}%"

    def _slide(self, key, v):
        a = self.app
        self.sliders[key][1].setText(self._label(key, v))
        if key == "strength":
            a.s["strength"] = v
        else:
            w = a.picked_weapon(a.slot)
            if not w:
                return
            a.s.setdefault("weapon_gain" if key == "gain" else "side_bias", {})[w] = round(v / 100.0, 3)
        a.changed()

    def _reset_gun(self):
        a = self.app
        w = a.picked_weapon(a.slot)
        if w:
            a.s.get("weapon_gain", {}).pop(w, None)
            a.s.get("side_bias", {}).pop(w, None)
            a.changed()
            self._sync()

    def _reset_all(self):
        a = self.app
        a.s.update({"strength": 100, "strength_x": 0, "weapon_gain": {}, "side_bias": {}})
        a.changed()
        self._sync()

    def _sync(self):
        """Show the values of the gun in hand (and the master slider)."""
        a = self.app
        w = a.picked_weapon(a.slot)
        vals = {"strength": int(a.s.get("strength", 100)),
                "gain": int(round(100 * float(a.s.get("weapon_gain", {}).get(w, 1.0)))) if w else 100,
                "side": int(round(100 * a.gun_side(w))) if w else 0}
        for key, (sl, val) in self.sliders.items():
            sl.blockSignals(True)
            sl.setValue(vals[key])
            sl.blockSignals(False)
            val.setText(self._label(key, vals[key]))
            sl.setEnabled(bool(w) or key == "strength")
        self.tune_title.setText(f"TUNE  {w.upper()}" if w else "TUNE")

    def _set(self, key, v):
        self.app.s[key] = bool(v)
        self.app.changed()

    def load(self):
        a, d = self.app, self.app.data
        for t, k in ((self.t_ads, "ads_only"), (self.t_slot, "follow_slots"), (self.t_beep, "beep"), (self.t_side, "auto_side")):
            t.blockSignals(True)
            t.setChecked(bool(a.s[k]))
            t.blockSignals(False)
        self.refresh()

    def refresh(self):
        a, d = self.app, self.app.data
        set_text(self.op, (a.op or "").upper())
        self._sync()
        for slot, card in self.cards.items():
            w = a.picked_weapon(slot)
            card.set_active(slot == a.slot)
            if not w:
                card.name.setText("NONE")
                card.att.setText("")
                card.state.setText("")
                continue
            wd = d.weapons[w]
            pick = a.s["attach_pick"].get(w) or {}
            parts = []
            for s in (BARREL, GRIP):
                k = pick.get(s) or d.default_attachment(w, s)
                if k:
                    parts.append(f"{SLOT_LABEL[s].title()}: {pretty(k)}")
            card.name.setText(w.upper())
            card.att.setText("  ·  ".join(parts) if parts else "Attachments: as measured")
            plan = a.engine.plans.get(slot)
            if plan is None:
                card.state.setText("COUNTER OFF - data unreliable")
                card.state.setStyleSheet(f"color: rgb({T.RED.red()},{T.RED.green()},{T.RED.blue()}); background: transparent;")
            else:
                txt = "READY" if wd["usable"] == "good" else "READY (approximate timing)"
                g = a.gun_gain(w)
                b = a.gun_side(w)
                if g and abs(g - 1) > 1e-9:
                    txt += f"   \u00b7   UP/DOWN {g * 100:.0f}%"
                if b:
                    txt += f"   \u00b7   PULL {abs(b):.2f}\u00b0 {'RIGHT' if b > 0 else 'LEFT'}"
                card.state.setText(txt)
                c = T.GOOD if wd["usable"] == "good" else T.AMBER
                card.state.setStyleSheet(f"color: rgb({c.red()},{c.green()},{c.blue()}); background: transparent;")
        self.keys.setText("F8  on / off        F10  stop\n"
                          "F6 / F7  up/down less / more        F3 / F4  pull left / right\n"
                          "Mouse 5 / 1  primary        Mouse 4 / 2  secondary")
        calibrated = a.dpc[0] is not None
        if calibrated:
            if a.s.get("hip_x"):
                self.sens.setText(f"Sensitivity {a.s['hip_x']:g}  \u00b7  ADS {a.s['ads']:g}  \u00b7  {a.s.get('dpi') or '?'} DPI  "
                                  f"\u00b7  {a.s.get('res') or '1920 x 1080'}")
            else:
                self.sens.setText(f"Sensitivity: {a.dpc[0]:.4f}\u00b0 per mouse count.")
            self.sens.setStyleSheet(f"color: rgb({T.GOOD.red()},{T.GOOD.green()},{T.GOOD.blue()}); background: transparent;")
        else:
            self.sens.setText("Sensitivity not set yet - type your mouse DPI once and it is done.")
            self.sens.setStyleSheet(f"color: rgb({T.AMBER.red()},{T.AMBER.green()},{T.AMBER.blue()}); background: transparent;")

    def update_status(self, enabled, in_game, need_setup, last, aborted):
        if need_setup:
            self.btn.setText("SET SENSITIVITY")
            set_text(self.status, "SETUP NEEDED", T.AMBER)
            self.detail.setText("The counter needs your mouse DPI. Everything else is read from your Siege settings.")
            return
        self.btn.setText("TURN COUNTER OFF" if enabled else "TURN COUNTER ON")
        if enabled:
            set_text(self.status, "COUNTER ON" if in_game else "COUNTER ON - WAITING FOR SIEGE", T.RED if in_game else T.AMBER)
            self.detail.setText((last if last.startswith("DID NOTHING") else "Last: " + last) if last
                                else "Hold fire in Siege. The counter moves your mouse the opposite way, shot by shot.")
        else:
            set_text(self.status, "COUNTER OFF", T.MUTED)
            self.detail.setText("Stopped with F10. Press F8 to start again." if aborted else "Press F8 in the game, or the button above.")
