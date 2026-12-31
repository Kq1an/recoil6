"""The three screens: OPERATORS -> LOADOUT -> READY."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QSlider, QVBoxLayout,
                               QWidget)

from . import theme as T
from .model import ASSETS, BARREL, GRIP, SLOT_LABEL, make_plan, path_points, pretty, sight_label
from .widgets import (Divider, FlatButton, KeyHints, NoScrollSlider, OperatorGrid, RedButton, SideTabs, Toggle, WeaponLines,
                      fit_label_font, pix)


def lab(text="", font=None, color=T.WHITE, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, wrap=False):
    l = QLabel(text)
    l.setFont(font or T.body(15))
    l.setStyleSheet(f"color: rgb({color.red()},{color.green()},{color.blue()}); background: transparent;")
    l.setAlignment(align)
    l.setWordWrap(wrap)
    return l


def set_text(l, text, color=None):
    # Widgets whose text + color are drawn together (StatusPillBig) expose `set(text, color)` - use it so we
    # don't have to toggle colour via stylesheet.
    if color is not None and isinstance(l, StatusPillBig):
        l.set(text, color)
        return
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




def css(c):
    return f"rgb({c.red()},{c.green()},{c.blue()})"


class ClickCard(Card):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def mousePressEvent(self, _):
        self.clicked.emit()


class StatusPillBig(QFrame):
    """Big dominant status indicator at the top of the READY page.  Shows a coloured dot + bold text in a capsule.
    Visible at a glance when you're mid-game and alt-tab in to check if the counter is on."""
    def __init__(self):
        super().__init__()
        self._text = "COUNTER OFF"
        self._color = T.MUTED
        self.setFixedHeight(42)
        self.setMinimumWidth(260)

    def setText(self, t):
        if t != self._text:
            self._text = t
            self.update()

    def text(self):
        return self._text

    def set(self, text, color):
        if (text, color.rgb()) != (self._text, self._color.rgb()):
            self._text, self._color = text, color
            self.update()

    def paintEvent(self, _):
        from PySide6.QtGui import QPainter, QColor, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(14, 18, 26, 230))
        p.setPen(QPen(QColor(self._color.red(), self._color.green(), self._color.blue(), 160), 1.5))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        # coloured dot on the left
        dot_r = 8
        cx = r.left() + r.height() / 2
        cy = r.center().y()
        p.setBrush(self._color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), dot_r, dot_r)
        # label
        p.setPen(T.WHITE)
        p.setFont(T.head(19))
        text_rect = QRectF(cx + dot_r + 10, 0, r.right() - (cx + dot_r + 10) - 14, r.height())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._text)


def weapon_items(app, names, slot):
    """Rows for the operator panel's weapon lists."""
    from .loadout import difficulty
    d = app.data
    diff = difficulty(d)
    picked = app.picked_weapon(slot) if app.op else None
    out = []
    for n in names:
        wd = d.weapons[n]
        sub = f"{wd['fire_type']}  ·  {wd['rpm']:.0f} RPM" if wd["fire_type"] == "Full auto" else wd["fire_type"]
        tag, tc = "", T.MUTED
        if wd["usable"] == "unreliable":
            tag, tc = ("NO COUNTER" if n not in app.s["use_anyway"] else "UNRELIABLE"), T.RED
        elif wd["usable"] == "approximate":
            tag, tc = "APPROX. TIMING", T.AMBER
        elif n in app.s.get("weapon_gain", {}) or n in app.s.get("side_bias", {}):
            tag, tc = "TUNED", T.GOOD
        out.append((n, sub, diff.get(n, 0), tag, tc, n == picked))
    return out


# ================================================================================================= operators ===
class OperatorsPage(QWidget):
    proceed = Signal()
    NAME_W = 400 - 52 - 112 - 16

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
        pv.setContentsMargins(26, 22, 26, 24)
        pv.setSpacing(0)
        hh = QHBoxLayout()
        hh.setSpacing(16)
        self.icon = QLabel()
        self.icon.setFixedSize(112, 112)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hh.addWidget(self.icon)
        hv = QVBoxLayout()
        hv.setSpacing(0)
        hv.addStretch(1)
        self.name = lab("", T.head(48))
        self.side = lab("", T.body(15, True), T.RED)
        hv.addWidget(self.name)
        hv.addWidget(self.side)
        hv.addStretch(1)
        hh.addLayout(hv, 1)
        pv.addLayout(hh)
        pv.addSpacing(16)
        pv.addWidget(Divider())
        pv.addSpacing(14)
        self.prim_t, self.prim = lab("PRIMARY WEAPONS", T.body(13, True), T.MUTED), WeaponLines()
        self.sec_t, self.sec = lab("SECONDARY WEAPONS", T.body(13, True), T.MUTED), WeaponLines()
        for title, wl, gap in ((self.prim_t, self.prim, 14), (self.sec_t, self.sec, 0)):
            th = QHBoxLayout()
            th.addWidget(title)
            th.addStretch(1)
            rk = lab("RECOIL", T.body(12, True), T.DIM)
            th.addWidget(rk)
            pv.addLayout(th)
            pv.addSpacing(6)
            pv.addWidget(wl)
            if gap:
                pv.addSpacing(gap)
            title._recoil = rk
        pv.addSpacing(10)
        self.note = lab("", T.body(13), T.AMBER, wrap=True)
        pv.addWidget(self.note)
        pv.addStretch(1)
        self.go = RedButton("SELECT LOADOUT", 34, 64)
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
        for w in (self.prim_t, self.prim, self.sec_t, self.sec, self.prim_t._recoil, self.sec_t._recoil):
            w.setVisible(ok)
        if not ok:
            self.icon.clear()
            set_text(self.name, "PICK AN\nOPERATOR")
            self.name.setFont(T.head(32))
            set_text(self.side, "")
            self.note.setVisible(False)
            return
        o = ops[i]
        pm = self.icon_pix(o["icon"]).scaled(112, 112, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.icon.setPixmap(pm)
        set_text(self.name, o["name"].upper())
        fit_label_font(self.name, T.head(48), self.NAME_W)
        set_text(self.side, "ATTACKER" if side == "attack" else "DEFENDER")
        lo = self.app.data.operator_loadout(o["name"])
        self.prim.set_items(weapon_items(self.app, lo["primary"], "primary"))
        self.sec.set_items(weapon_items(self.app, lo["secondary"], "secondary"))
        other = lo.get("other") or []
        shields = [x.split(" (")[0] for x in other if "hield" in x]
        self.note.setVisible(bool(shields))
        self.note.setText(("Also carries: " + ", ".join(shields) + " (no recoil, nothing to counter).") if shields else "")


# ==================================================================================================== ready ===
class SlotCard(ClickCard):
    """PRIMARY / SECONDARY weapon on the READY screen.  Click = this is the weapon in hand (the one you tune)."""

    def __init__(self, title):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 12, 20, 12)
        v.setSpacing(1)
        top = QHBoxLayout()
        self.title = lab(title, T.body(13, True), T.MUTED)
        self.tag = lab("", T.body(12, True), T.RED)
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.tag)
        v.addLayout(top)
        self.name = lab("", T.head(34))
        self.att = lab("", T.body(14), T.MUTED)
        self.state = lab("", T.body(14, True), T.GOOD)
        for w in (self.name, self.att, self.state):
            v.addWidget(w)
        self.set_active(False)

    def set_active(self, on):
        c = "rgba(255,61,47,230)" if on else "rgba(255,255,255,26)"
        self.setStyleSheet(f"#card {{ background: rgba(28,34,46,{235 if on else 170}); border: 1px solid {c}; "
                           f"border-left: {4 if on else 1}px solid {c}; }}")
        self.tag.setText("IN HAND" if on else "")


class LiveCard(Card):
    """What the counter sees right now - the single source of truth for in-game state."""
    ROWS = (("siege", "SIEGE"), ("aim", "AIM"), ("mouse", "SENS"), ("pico", "HID"), ("ammo", "AMMO"),
            ("last", "LAST"))

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 14, 20, 16)
        v.setSpacing(0)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 10)
        hdr.addWidget(lab("RIGHT NOW", T.body(12, True), T.MUTED))
        hdr.addStretch(1)
        v.addLayout(hdr)
        self.rows, self._seen = {}, {}
        for i, (key, title) in enumerate(self.ROWS):
            h = QHBoxLayout()
            h.setContentsMargins(0, 4, 0, 4)
            h.setSpacing(12)
            dot = QLabel()
            dot.setFixedSize(8, 8)
            t = lab(title, T.body(12, True), T.DIM)
            t.setFixedWidth(42)
            val = lab("", T.body(14), wrap=True)
            h.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            h.addWidget(t, 0, Qt.AlignmentFlag.AlignVCenter)
            h.addWidget(val, 1)
            v.addLayout(h)
            self.rows[key] = (dot, val)
            if i < len(self.ROWS) - 1:
                sep = QLabel()
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: rgba(255,255,255,12);")
                v.addWidget(sep)

    def set_row(self, key, text, color):
        if self._seen.get(key) == (text, color.rgb()):
            return
        self._seen[key] = (text, color.rgb())
        dot, val = self.rows[key]
        dot.setStyleSheet(f"background: {css(color)}; border-radius: 4px;")
        val.setText(text)


class TuneRow(QWidget):
    """TITLE                     VALUE
       [-] ======o========== [+]
       hint"""

    def __init__(self, title, lo, hi, step, hint, fmt):
        super().__init__()
        self.fmt, self.step = fmt, step
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        top = QHBoxLayout()
        top.addWidget(lab(title, T.body(14, True), T.MUTED))
        top.addStretch(1)
        self.value = lab("", T.head(24), align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.value)
        v.addLayout(top)
        mid = QHBoxLayout()
        mid.setSpacing(12)
        self.minus = FlatButton("−", 22, 32)
        self.plus = FlatButton("+", 22, 32)
        for b in (self.minus, self.plus):
            b.setFixedWidth(40)
        self.slider = NoScrollSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setPageStep(step * 3)
        self.minus.clicked.connect(lambda: self.slider.setValue(self.slider.value() - self.step))
        self.plus.clicked.connect(lambda: self.slider.setValue(self.slider.value() + self.step))
        mid.addWidget(self.minus)
        mid.addWidget(self.slider, 1)
        mid.addWidget(self.plus)
        v.addLayout(mid)
        self.hint = lab(hint, T.body(13), T.DIM, wrap=True)
        v.addWidget(self.hint)

    def set_range(self, lo, hi, step=None):
        self.slider.blockSignals(True)
        self.slider.setRange(lo, hi)
        if step is not None:
            self.step = step
            self.slider.setPageStep(step * 3)
        self.slider.blockSignals(False)

    def show_value(self, v):
        self.value.setText(self.fmt(v))

    def set_enabled(self, on):
        for w in (self.slider, self.minus, self.plus):
            w.setEnabled(on)


class OptionTile(QWidget):
    """One option: title + hint on the left, toggle on the right.  Generous padding, expands with content."""
    def __init__(self, title, hint, on):
        super().__init__()
        self.setMinimumHeight(72)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        h = QHBoxLayout(self)
        h.setContentsMargins(22, 14, 22, 14)
        h.setSpacing(28)
        v = QVBoxLayout()
        v.setSpacing(5)
        v.setContentsMargins(0, 0, 0, 0)
        title_lbl = lab(title, T.head(20))
        hint_lbl = lab(hint, T.body(13), T.DIM, wrap=True)
        hint_lbl.setMinimumWidth(1)
        v.addWidget(title_lbl)
        v.addWidget(hint_lbl)
        h.addLayout(v, 1)
        self.toggle = Toggle(on)
        h.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignTop)


class CollapsibleArea(QWidget):
    """A thin reveal strip that shows/hides its inner widget.  Click the chevron to expand/collapse.
    Used under an OptionTile when the option has tunable sliders - keeps the tile itself tidy."""
    def __init__(self, inner, open_text="Advanced", closed_text="Advanced"):
        super().__init__()
        self._open = False
        self._open_text = open_text
        self._closed_text = closed_text
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self._header = QLabel()
        self._header.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._header.setContentsMargins(22, 0, 22, 8)
        self._header.setStyleSheet("color: rgba(176,186,202,220); background: transparent;")
        self._header.setFont(T.body(12, True))
        self._header.mousePressEvent = lambda _ev: self.set_open(not self._open)
        v.addWidget(self._header)
        self._inner_holder = QWidget()
        iv = QVBoxLayout(self._inner_holder)
        iv.setContentsMargins(22, 2, 22, 14)
        iv.setSpacing(6)
        iv.addWidget(inner)
        v.addWidget(self._inner_holder)
        self.set_open(False)

    def set_open(self, on):
        self._open = bool(on)
        self._inner_holder.setVisible(self._open)
        arrow = "▼" if self._open else "▶"
        self._header.setText(f"  {arrow}   {self._open_text if self._open else self._closed_text}")


def side_text(v):
    """Slider value (hundredths of a degree per shot) as words."""
    return "OFF" if v == 0 else f"{abs(v) / 100:.2f}° {'RIGHT' if v > 0 else 'LEFT'}"


KEYS = ((("F8",), "Counter on / off"), (("F6", "F7"), "Less / more down"), (("SHIFT", "F6/F7"), "End of spray"),
        (("1", "M5"), "Primary in hand"),
        (("F10",), "Stop at once"), (("F3", "F4"), "Pull left / right"), (("ESC",), "Back a screen"),
        (("2", "M4"), "Secondary in hand"))


def late_text(v):
    return "NORMAL" if v == 0 else f"{v:+d}%"


class ReadyPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(26)

        # left: who, which weapons, what the counter sees, keys ----------------------------------------------
        lw = QWidget()
        lw.setFixedWidth(450)
        left = QVBoxLayout(lw)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(14)
        self.op_icon = QLabel()
        self.op_icon.setFixedSize(64, 64)
        head.addWidget(self.op_icon)
        hv = QVBoxLayout()
        hv.setSpacing(0)
        self.op = lab("", T.head(44))
        self.op_side = lab("", T.body(14, True), T.RED)
        hv.addWidget(self.op)
        hv.addWidget(self.op_side)
        head.addLayout(hv, 1)
        left.addLayout(head)
        self.cards = {"primary": SlotCard("PRIMARY WEAPON"), "secondary": SlotCard("SECONDARY WEAPON")}
        for slot, c in self.cards.items():
            c.clicked.connect(lambda s=slot: app.set_slot(s))
            left.addWidget(c)
        left.addStretch(1)
        self.live = LiveCard()
        left.addWidget(self.live)
        left.addStretch(1)
        kc = Card()
        kv = QVBoxLayout(kc)
        kv.setContentsMargins(20, 12, 16, 12)
        kv.setSpacing(6)
        kv.addWidget(lab("KEYS  (work while Siege is in front)", T.body(13, True), T.MUTED))
        self.keys = KeyHints(KEYS, 31)
        kv.addWidget(self.keys)
        left.addWidget(kc)
        root.addWidget(lw)

        # right: switch, tune the gun in hand --------------------------------------------------------------------
        right = Card()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(28, 24, 28, 20)
        rv.setSpacing(0)
        self.btn = RedButton("TURN COUNTER ON", 36, 78)
        self.btn.clicked.connect(app.toggle_counter)
        rv.addWidget(self.btn)
        rv.addSpacing(10)
        self.status = lab("", T.head(26))              # status line (COUNTER ON / OFF / WAITING)
        rv.addWidget(self.status)
        self.detail = lab("", T.body(14), T.MUTED, wrap=True)
        rv.addWidget(self.detail)
        rv.addSpacing(16)
        rv.addWidget(Divider())
        rv.addSpacing(14)
        # tune header: title alone on one line, actions below - never cramped
        self.tune_title = lab("", T.head(24))
        rv.addWidget(self.tune_title)
        rv.addSpacing(2)
        self.sight_note = lab("", T.body(13), T.DIM, wrap=True)
        rv.addWidget(self.sight_note)
        rv.addSpacing(8)
        th = QHBoxLayout()
        th.setSpacing(8)
        self.help_btn = FlatButton("HOW TO TUNE", 14, 28)
        self.help_btn.clicked.connect(app.open_help)
        th.addWidget(self.help_btn)
        self.reset_gun = FlatButton("RESET", 14, 28)
        self.reset_gun.clicked.connect(self._reset_gun)
        th.addWidget(self.reset_gun)
        self.off_gun = FlatButton("COUNTER OFF FOR THIS GUN", 14, 28)
        self.off_gun.setCheckable(True)
        self.off_gun.clicked.connect(self._toggle_off_gun)
        th.addWidget(self.off_gun)
        self.extreme_gun = FlatButton("EXTREME RANGE", 14, 28)
        self.extreme_gun.setCheckable(True)
        self.extreme_gun.setToolTip("Opens PULL DOWN to 500% and END OF SPRAY to \u00b1400% for this gun only. "
                                    "For stubborn guns; very high values yank the aim.")
        self.extreme_gun.clicked.connect(self._toggle_extreme_gun)
        th.addWidget(self.extreme_gun)
        th.addStretch(1)
        rv.addLayout(th)
        rv.addSpacing(10)
        self.tune = {
            "gain": TuneRow("PULL DOWN  (whole spray)", 70, 140, 3,
                            "Crosshair ends above the mark = more (F7).  Ends below = less (F6).", lambda v: f"{v}%"),
            "late": TuneRow("END OF SPRAY  (from about shot 10)", -40, 40, 3,
                            "Good start but climbs at the end = more (Shift+F7).  Sinks at the end = less (Shift+F6).",
                            late_text),
            "side": TuneRow("SIDEWAYS PULL", -60, 60, 2, "Drifts right = pull left (F3).  Drifts left = pull right (F4).  "
                            "0.20° a shot is already a lot.", side_text),
        }
        for key, row in self.tune.items():
            row.slider.valueChanged.connect(lambda v, k=key: self._slide(k, v))
            rv.addWidget(row)
            rv.addSpacing(10)
        rv.addStretch(1)
        rv.addWidget(Divider())
        rv.addSpacing(12)
        bh = QHBoxLayout()
        bh.setSpacing(10)
        self.summary = lab("", T.body(13), T.MUTED, wrap=True)
        bh.addWidget(self.summary, 1)
        self.test_btn = FlatButton("TEST MOUSE", 14, 30)
        self.test_btn.clicked.connect(self._test_mouse)
        bh.addWidget(self.test_btn)
        self.settings_btn = FlatButton("SETTINGS", 14, 30)
        self.settings_btn.clicked.connect(app.open_setup)
        bh.addWidget(self.settings_btn)
        rv.addLayout(bh)
        root.addWidget(right, 1)
        # the names the rest of the app (and the tests) use
        self.sliders = {k: (r.slider, r.value) for k, r in self.tune.items()}

    # -- actions -------------------------------------------------------------------------------------------
    def _slide(self, key, v):
        a = self.app
        self.tune[key].show_value(v)
        w = a.picked_weapon(a.slot)
        if not w:
            return
        a.s.setdefault({"gain": "weapon_gain", "side": "side_bias", "late": "late_gain"}[key], {})[w] = round(v / 100.0, 3)
        a.changed()

    def _reset_gun(self):
        a = self.app
        w = a.picked_weapon(a.slot)
        if w:
            for k in ("weapon_gain", "side_bias", "late_gain"):
                a.s.get(k, {}).pop(w, None)
            a.changed()

    def _toggle_off_gun(self):
        a = self.app
        w = a.picked_weapon(a.slot)
        if not w:
            return
        off = a.s.setdefault("gun_off", [])
        if self.off_gun.isChecked():
            if w not in off:
                off.append(w)
        else:
            if w in off:
                off.remove(w)
        a.changed()

    def _toggle_extreme_gun(self):
        a = self.app
        w = a.picked_weapon(a.slot)
        if not w:
            return
        ex = a.s.setdefault("extreme_tuning", {})
        if not isinstance(ex, dict):
            ex = {}
            a.s["extreme_tuning"] = ex
        if self.extreme_gun.isChecked():
            ex[w] = True
        else:
            ex.pop(w, None)
        a.changed()
        self._sync()  # re-apply slider ranges for the new state

    def _test_mouse(self):
        """Prove the physical pointer moves: slide it 200 px right then 200 px left in small steps."""
        from PySide6.QtCore import QTimer
        from . import winput as W
        self._test_steps = [(10, 0)] * 20 + [(-10, 0)] * 20
        def step():
            if not self._test_steps:
                return
            dx, dy = self._test_steps.pop(0)
            W.move_cursor_abs(dx, dy)
            QTimer.singleShot(15, step)
        step()

    # -- filling -------------------------------------------------------------------------------------------
    def _sync(self):
        """Sliders show the gun in hand."""
        a = self.app
        w = a.picked_weapon(a.slot)
        # widen the gain / late-of-spray ranges when extreme_tuning is on FOR THIS GUN
        ex_map = a.s.get("extreme_tuning") or {}
        extreme = bool(w and isinstance(ex_map, dict) and ex_map.get(w))
        self.tune["gain"].set_range(0, 500 if extreme else 140, 5 if extreme else 3)
        self.tune["late"].set_range(-400 if extreme else -40, 400 if extreme else 40, 5 if extreme else 3)
        vals = {"gain": int(round(100 * a.gun_gain(w))) if w else 100,
                "late": int(round(100 * a.gun_late(w))) if w else 0,
                "side": int(round(100 * a.gun_side(w))) if w else 0}
        for key, row in self.tune.items():
            row.slider.blockSignals(True)
            row.slider.setValue(vals[key])
            row.slider.blockSignals(False)
            row.show_value(vals[key])
            row.set_enabled(bool(w))
        self.tune_title.setText(f"TUNE  {w.upper()}" if w else "TUNE")
        fit_label_font(self.tune_title, T.head(24), max(160, self.tune_title.width()), 16)
        tuned = bool(w) and any(w in a.s.get(k, {}) for k in ("weapon_gain", "side_bias", "late_gain"))
        self.reset_gun.setEnabled(tuned)
        self.off_gun.setEnabled(bool(w))
        self.off_gun.blockSignals(True)
        self.off_gun.setChecked(bool(w) and w in a.s.get("gun_off", []))
        self.off_gun.blockSignals(False)
        self.off_gun.update()
        self.extreme_gun.setEnabled(bool(w))
        self.extreme_gun.blockSignals(True)
        self.extreme_gun.setChecked(extreme)
        self.extreme_gun.blockSignals(False)
        self.extreme_gun.update()
        z = a.gun_sight(w) if w else 1.0
        self.sight_note.setText(f"Sight: {sight_label(z).title()} - the counter moves the mouse {z:g}x as far."
                                if z != 1 else "Sight: 1x.  Using a magnified scope?  Pick it on the LOADOUT screen.")
        bits = ["Only while aiming" if a.s["ads_only"] else "Aiming not needed",
                "follows weapon swaps" if a.s["follow_slots"] else "weapon swaps not followed",
                "in-game popup on" if a.s.get("overlay") else "in-game popup off"]
        if int(a.s.get("strength", 100)) != 100:
            bits.append(f"all guns {int(a.s['strength'])}%")
        self.summary.setText("  ·  ".join(bits))

    def load(self):
        a = self.app
        o = next((x for s in a.data.sides.values() for x in s if x["name"] == a.op), None)
        if o:
            self.op_icon.setPixmap(pix(f"ops/{o['icon']}.png").scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                                                     Qt.TransformationMode.SmoothTransformation))
        self.refresh()

    def refresh(self):
        a, d = self.app, self.app.data
        set_text(self.op, (a.op or "").upper())
        fit_label_font(self.op, T.head(44), 450 - 78)
        set_text(self.op_side, "ATTACKER" if a.side == "attack" else "DEFENDER")
        self._sync()
        for slot, card in self.cards.items():
            w = a.picked_weapon(slot)
            card.set_active(slot == a.slot)
            if not w:
                set_text(card.name, "NONE", T.DIM)
                card.att.setText(f"{(a.op or 'This operator').title()} has no {slot} weapon.")
                card.state.setText("")
                continue
            card.name.setStyleSheet(f"color: {css(T.WHITE)}; background: transparent;")
            wd = d.weapons[w]
            pick = a.s["attach_pick"].get(w) or {}
            parts = [pretty(pick[s]) for s in (BARREL, GRIP) if pick.get(s)]
            z = a.gun_sight(w)
            if z != 1:
                parts.insert(0, sight_label(z).title())
            card.name.setText(w.upper())
            fit_label_font(card.name, T.head(34), 450 - 46)
            card.att.setText("  ·  ".join(parts) if parts else "1x sight  ·  attachments as recorded")
            plan = a.engine.plans.get(slot)
            if plan is None:
                set_text(card.state, "NO COUNTER - recording unreliable (LOADOUT: use anyway)", T.RED)
                continue
            bits = ["READY" if wd["usable"] == "good" else "READY  ·  approx. timing"]
            g, b, late = a.gun_gain(w), a.gun_side(w), a.gun_late(w)
            if abs(g - 1) > 1e-9:
                bits.append(f"down {g * 100:.0f}%")
            if late:
                bits.append(f"end {late * 100:+.0f}%")
            if b:
                bits.append(f"pull {abs(b):.2f}° {'right' if b > 0 else 'left'}")
            set_text(card.state, "  ·  ".join(bits), T.GOOD if wd["usable"] == "good" else T.AMBER)

    def update_live(self, a, e, need_setup):
        """Called 10x a second: the switch, its status line and the RIGHT NOW card."""
        st = e.status
        enabled, in_game = e.enabled, st["in_game"]
        if need_setup:
            self.btn.setText("SET SENSITIVITY")
            set_text(self.status, "SETUP NEEDED", T.AMBER)
            self.detail.setText("Type your mouse DPI once - everything else is read from your Siege settings.")
        else:
            self.btn.setText("TURN COUNTER OFF" if enabled else "TURN COUNTER ON")
            if enabled and in_game:
                set_text(self.status, "COUNTER ON", T.RED)
                self.detail.setText("Hold fire - it pulls the mouse against the recoil, shot by shot.")
            elif enabled:
                set_text(self.status, "ON  -  WAITING FOR SIEGE", T.AMBER)
                self.detail.setText("It only acts while Siege is the window in front.")
            else:
                set_text(self.status, "COUNTER OFF", T.MUTED)
                self.detail.setText("Stopped with F10.  Press F8 to start again." if st["aborted"] else
                                    "Press F8 in Siege, or the button above.")
        L = self.live
        if in_game and st.get("cursor"):
            L.set_row("siege", "In front, cursor showing (works while you aim)", T.AMBER)
        elif in_game:
            L.set_row("siege", "In front", T.GOOD)
        elif st.get("running"):
            fg = st.get("fg") or "another window"
            L.set_row("siege", f"Running - {fg} is in front", T.AMBER)
        else:
            L.set_row("siege", "Not running", T.DIM)
        if not a.s["ads_only"]:
            L.set_row("aim", "Not needed (Only while aiming is off)", T.GOOD)
        elif st.get("ads") and in_game:
            L.set_row("aim", "Right mouse held", T.GOOD)
        else:
            L.set_row("aim", "Hold right mouse to aim", T.MUTED)
        if a.s.get("hip_x") and a.dpc[0]:
            L.set_row("mouse", f"Sens {a.s['hip_x']:g}  ·  ADS {a.s['ads']:g}  ·  {a.s.get('dpi') or '?'} DPI", T.GOOD)
        elif a.dpc[0]:
            L.set_row("mouse", "Set", T.GOOD)
        else:
            L.set_row("mouse", "Not set - press SETTINGS (top right)", T.AMBER)
        pico_port = st.get("pico", "")
        if pico_port:
            L.set_row("pico", f"Pico on {pico_port}  ·  real HID (works in matches)", T.GOOD)
        else:
            L.set_row("pico", "Not plugged in  ·  using software input (Shooting Range only)", T.AMBER)
        from .ammo import ammo as _ammo
        if not a.s.get("ammo_detector"):
            L.set_row("ammo", "Off  ·  turn on in SETTINGS", T.DIM)
        elif not _ammo().ready():
            L.set_row("ammo", _ammo().error() or "starting...", T.AMBER)
        else:
            txt = _ammo().status_text()
            if "DRY" in txt:
                L.set_row("ammo", txt, T.AMBER)
            else:
                L.set_row("ammo", txt, T.GOOD)
        if st.get("why"):
            L.set_row("last", "Did nothing: " + st["why"], T.RED)
        elif st.get("last"):
            L.set_row("last", st["last"], T.GOOD)
        else:
            L.set_row("last", "None yet", T.DIM)
