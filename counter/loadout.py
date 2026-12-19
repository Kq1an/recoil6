"""LOADOUT screen, laid out like Siege's own loadout screen:
left   = READY button, PRIMARY / SECONDARY weapon boxes (arrows + pager dashes, the recoil shape is the 'picture')
right  = operator header, one stats row per weapon (fire rate, kick, recoil dots, attachments), recoil path."""
import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy, QVBoxLayout, QWidget)

from . import theme as T
from .model import BARREL, GRIP, make_plan, path_points, pretty, sight_label
from .pages import Card, lab, row_toggle, set_text
from .widgets import PathPlot, RedButton, _fit_font, _text, pix

QUALITY = {"good": ("GOOD", T.GOOD), "approximate": ("APPROX.", T.AMBER), "unreliable": ("POOR", T.RED)}


def difficulty(data):
    """1..5 recoil dots per weapon (like the game's CONTROL DIFFICULTY), from the measured kick per shot."""
    if getattr(data, "_diff", None) is None:
        m = {}
        for n, w in data.weapons.items():
            p = w["pattern"]
            m[n] = sum(math.hypot(s["yaw"], s["pitch"]) for s in p) / max(1, len(p))
        ref = sorted(v for n, v in m.items() if data.weapons[n]["usable"] != "unreliable")
        cuts = [ref[int(len(ref) * q)] for q in (0.2, 0.4, 0.6, 0.8)]
        data._diff = {n: 1 + sum(v > c for c in cuts) for n, v in m.items()}
    return data._diff


def short_effect(data, w, slot, key):
    """Few words for the attachment menu: what this choice does to the counter."""
    default = data.default_attachment(w, slot)
    if key == "as_measured" or key == default:
        return "as recorded"
    fv, fh, f1, notes = data.factor(w, {slot: key})
    if any("no recoil numbers" in n for n in notes):
        return "effect unknown"
    bits = []
    if abs(fv - 1) > 0.004:
        bits.append(f"{100 * (fv - 1):+.0f}% up")
    if abs(fh - 1) > 0.004:
        bits.append(f"{100 * (fh - 1):+.0f}% sideways")
    if abs(f1 - 1) > 0.004:
        bits.append(f"{100 * (f1 - 1):+.0f}% first shot")
    return ", ".join(bits) if bits else "no recoil effect"


def entries(data, w, slot):
    """[(key, label, is_default)] choices for one attachment slot of one weapon."""
    keys = list(data.options(w, slot))
    default = data.default_attachment(w, slot)
    if not keys and default in (None, "none"):
        return []
    if default is None:
        return [("as_measured", "As recorded", False)] + [(k, pretty(k), False) for k in keys]
    if default not in keys:
        keys.insert(0, default)
    return [(k, pretty(k), k == default) for k in keys]


# ------------------------------------------------------------------------------------------------ pieces ---
class WeaponBox(QWidget):
    """The game's weapon box:  <   NAME / fire type / pager dashes   [>]   (text only, no made-up pictures)."""
    step = Signal(int)
    activated = Signal()

    def __init__(self):
        super().__init__()
        self.names, self.idx, self.subs, self.badge, self.active = [], 0, [], ("", T.AMBER), False
        self.setFixedHeight(132)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._hover = None

    def set_state(self, names, idx, subs, badge, active):
        self.names, self.idx, self.subs, self.badge, self.active = names, idx, subs, badge, active
        self.update()

    def _zone(self, x):
        if x < 64:
            return -1
        if x > self.width() - 64:
            return 1
        return 0

    def mousePressEvent(self, e):
        z = self._zone(e.position().x())
        self.activated.emit()
        if z and len(self.names) > 1:
            self.step.emit(z)

    def mouseMoveEvent(self, e):
        z = self._zone(e.position().x())
        if z != self._hover:
            self._hover = z
            self.update()

    def leaveEvent(self, _):
        self._hover = None
        self.update()

    def wheelEvent(self, e):
        if len(self.names) > 1:
            self.step.emit(-1 if e.angleDelta().y() > 0 else 1)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(20, 25, 34, 190 if self.active else 120))
        p.setPen(QPen(QColor(255, 255, 255, 150 if self.active else 55), 1))
        p.drawRect(r)
        if self.active:
            p.fillRect(QRectF(0, 0, 4, self.height()), T.RED)
        multi = len(self.names) > 1
        # left chevron (plain) and right chevron (boxed), like the game
        cy = r.center().y()
        lc = QColor(255, 255, 255, (230 if self._hover == -1 else 150) if multi else 40)
        p.setPen(QPen(lc, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(36, cy - 13), QPointF(27, cy), QPointF(36, cy + 13)]))
        rb = QRectF(r.right() - 52, cy - 36, 44, 72)
        if multi:
            p.setBrush(QColor(255, 255, 255, 40 if self._hover == 1 else 14))
            p.setPen(QPen(QColor(255, 255, 255, 130), 1))
            p.drawRect(rb)
        p.setPen(QPen(QColor(255, 255, 255, 240 if multi else 40), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        x = rb.center().x()
        p.drawPolyline(QPolygonF([QPointF(x - 4, cy - 13), QPointF(x + 5, cy), QPointF(x - 4, cy + 13)]))
        if not self.names:
            _text(p, r, "NO WEAPON", T.head(24), T.DIM)
            return
        name = self.names[self.idx].upper()
        nr = QRectF(70, 26, r.width() - 140, 44)
        _text(p, nr, name, _fit_font(T.head(38), name, nr.width()), T.WHITE)
        sub = self.subs[self.idx] if self.idx < len(self.subs) else ""
        _text(p, QRectF(70, 70, r.width() - 140, 22), sub.upper(), T.body(14), T.MUTED)
        # pager dashes
        n = len(self.names)
        dw, gap = 18, 6
        x0 = r.center().x() - (n * dw + (n - 1) * gap) / 2
        for i in range(n):
            p.fillRect(QRectF(x0 + i * (dw + gap), 108, dw, 3), T.WHITE if i == self.idx else QColor(255, 255, 255, 70))
        if self.badge[0]:
            f = T.body(11, True)
            tw = QFontMetricsF(f).horizontalAdvance(self.badge[0]) + 14
            br = QRectF(r.center().x() - tw / 2, 6, tw, 18)
            c = self.badge[1]
            p.setBrush(QColor(0, 0, 0, 90))
            p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), 170), 1))
            p.drawRect(br)
            _text(p, br, self.badge[0], f, c)


class Dots(QWidget):
    """RECOIL  ●●●○○  (the game shows CONTROL DIFFICULTY like this)."""

    def __init__(self, title):
        super().__init__()
        self.title, self.n = title, 0
        self.setFixedHeight(52)

    def set(self, n):
        self.n = n
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(T.body(15))
        p.setPen(T.MUTED)
        p.drawText(QRectF(0, 0, self.width(), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(5):
            p.setBrush(T.WHITE if i < self.n else QColor(255, 255, 255, 60))
            p.drawEllipse(QPointF(8 + i * 22, 36), 7, 7)


class Stat(QWidget):
    """TITLE / value / thin bar (bar optional)."""

    def __init__(self, title, bar=True):
        super().__init__()
        self.title, self.value, self.frac, self.color, self.bar = title, "", 0.0, T.WHITE, bar
        self.setFixedHeight(52)

    def set(self, value, frac=0.0, color=T.WHITE):
        self.value, self.frac, self.color = value, frac, color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        w = self.width()
        p.setFont(T.body(15))
        p.setPen(T.MUTED)
        p.drawText(QRectF(0, 0, w, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        p.setFont(_fit_font(T.head(26), self.value, w - 2))
        p.setPen(self.color)
        p.drawText(QRectF(0, 17, w, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.value)
        if self.bar:
            p.fillRect(QRectF(0, 47, w, 3), QColor(255, 255, 255, 40))
            p.fillRect(QRectF(0, 47, w * max(0.0, min(1.0, self.frac)), 3), T.WHITE)


class AttachButton(QAbstractButton):
    """[icon]  FLASH HIDER  ▾   - click opens the list of this weapon's choices."""
    chosen = Signal(str)

    def __init__(self, slot):
        super().__init__()
        self.slot = slot
        self.items, self.current, self.hints = [], None, {}
        self.footer = ""
        self.setFixedHeight(36)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._hover = False
        self.clicked.connect(self._menu)

    def set_items(self, items, current, hints, footer=""):
        self.items, self.current, self.hints, self.footer = items, current, hints, footer
        self.setEnabled(bool(items))
        self.update()

    def enterEvent(self, _):
        self._hover = True
        self.update()

    def leaveEvent(self, _):
        self._hover = False
        self.update()

    def _icon(self, p, x, cy, col):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        if self.slot == "sight":           # scope: ring with a cross
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(col, 2))
            p.drawEllipse(QPointF(x + 11, cy), 7, 7)
            p.drawLine(QPointF(x + 11, cy - 11), QPointF(x + 11, cy - 4))
            p.drawLine(QPointF(x + 11, cy + 4), QPointF(x + 11, cy + 11))
            p.drawLine(QPointF(x, cy), QPointF(x + 4, cy))
            p.drawLine(QPointF(x + 18, cy), QPointF(x + 22, cy))
            return
        if self.slot == BARREL:            # muzzle device, as drawn in the game's list
            p.drawRoundedRect(QRectF(x, cy - 4, 14, 8), 1.5, 1.5)
            p.drawRect(QRectF(x + 16, cy - 4, 2.2, 8))
            p.drawRect(QRectF(x + 19.6, cy - 4, 2.2, 8))
        else:                              # grip
            p.drawRoundedRect(QRectF(x + 3, cy - 9, 15, 4), 1, 1)
            path = QPainterPath()
            path.addRoundedRect(QRectF(x + 7, cy - 6, 7, 16), 2.5, 2.5)
            p.drawPath(path)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        if self._hover and self.isEnabled():
            p.fillRect(r, QColor(255, 255, 255, 22))
        col = T.WHITE if self.isEnabled() else T.DIM
        self._icon(p, 6, r.center().y(), col)
        if not self.items:
            text = "NONE"
        else:
            text = next((lbl for k, lbl, _ in self.items if k == self.current), "").upper()
        _text(p, QRectF(38, 0, r.width() - 64, r.height()), text, _fit_font(T.head(22), text, r.width() - 70), col,
              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if self.isEnabled():
            cx, cy = r.right() - 14, r.center().y()
            p.setPen(QPen(QColor(255, 255, 255, 200), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(cx - 5, cy - 2.5), QPointF(cx, cy + 2.5), QPointF(cx + 5, cy - 2.5)]))

    def _menu(self):
        if not self.items:
            return
        m = QMenu(self)
        m.setFont(T.head(20))
        m.setStyleSheet("QMenu { background: #1b212c; border: 1px solid #56627a; padding: 6px 0; }"
                        "QMenu::item { color: #f7fafc; padding: 9px 26px 9px 18px; }"
                        "QMenu::item:selected { background: #ff3d2f; }"
                        "QMenu::item:disabled { color: #8a95a8; }"
                        "QMenu::indicator { width: 0; }"
                        "QMenu::separator { height: 1px; background: #3a4456; margin: 6px 10px; }")
        acts = {}
        for k, lbl, is_def in self.items:
            mark = "●  " if k == self.current else "     "
            a = m.addAction(f"{mark}{lbl.upper()}{'   (DEFAULT)' if is_def else ''}\t{self.hints.get(k, '')}")
            acts[a] = k
        if self.footer:
            m.addSeparator()
            f = m.addAction(self.footer)
            f.setEnabled(False)
        a = m.exec(self.mapToGlobal(QPoint(0, self.height() + 2)))
        if a in acts and acts[a] != self.current:
            self.chosen.emit(acts[a])


class StatsRow(QFrame):
    """One weapon's row in the stats panel: fire rate / kick | recoil dots / data | attachments."""
    activated = Signal()
    attach = Signal(str, str)              # slot, key

    def __init__(self, slot_title):
        super().__init__()
        self.active = False
        self.setObjectName("statsrow")
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 12, 18, 12)
        v.setSpacing(6)
        self.head = lab(slot_title, T.body(13, True), T.MUTED)
        v.addWidget(self.head)
        h = QHBoxLayout()
        h.setSpacing(30)
        c1, c2, c3 = QVBoxLayout(), QVBoxLayout(), QVBoxLayout()
        for c in (c1, c2, c3):
            c.setSpacing(8)
        self.rpm = Stat("FIRE RATE")
        self.kick = Stat("KICK", bar=False)
        c1.addWidget(self.rpm)
        c1.addWidget(self.kick)
        self.dots = Dots("RECOIL")
        self.data = Stat("RECORDING", bar=False)
        c2.addWidget(self.dots)
        c2.addWidget(self.data)
        self.btn = {"sight": AttachButton("sight"), BARREL: AttachButton(BARREL), GRIP: AttachButton(GRIP)}
        c3.setSpacing(2)
        for s, b in self.btn.items():
            b.chosen.connect(lambda k, s=s: self.attach.emit(s, k))
            c3.addWidget(b)
        self.att_note = lab("", T.body(12), T.DIM, wrap=True)
        c3.addWidget(self.att_note)
        c3.addStretch(1)
        h.addLayout(c1, 5)
        h.addLayout(c2, 4)
        h.addLayout(c3, 6)
        v.addLayout(h)

    def mousePressEvent(self, e):
        self.activated.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(r, QColor(20, 25, 34, 150 if self.active else 70))
        if self.active:
            p.fillRect(QRectF(0, 0, 4, r.height()), T.RED)


# ------------------------------------------------------------------------------------------------ page ---
class LoadoutPage(QWidget):
    proceed = Signal()

    def __init__(self, app):
        super().__init__()
        self.app = app
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(34)
        # left column -----------------------------------------------------------------------------------
        left = QVBoxLayout()
        left.setSpacing(0)
        self.go = RedButton("READY", 38, 70)
        self.go.clicked.connect(self.proceed.emit)
        left.addWidget(self.go)
        self.boxes = {}
        for slot, title in (("primary", "PRIMARY WEAPON"), ("secondary", "SECONDARY WEAPON")):
            left.addSpacing(22)
            left.addWidget(lab(title, T.head(22)))
            left.addSpacing(8)
            b = WeaponBox()
            b.activated.connect(lambda s=slot: self.app.set_slot(s))
            b.step.connect(lambda d, s=slot: self._step(s, d))
            left.addWidget(b)
            self.boxes[slot] = b
        left.addStretch(1)
        left.addWidget(lab("← →  change weapon      ↑ ↓  primary / secondary", T.body(13), T.DIM))
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(450)
        root.addWidget(lw)
        # right side ----------------------------------------------------------------------------------
        right = QVBoxLayout()
        right.setSpacing(14)
        head = QFrame()
        head.setObjectName("ophead")
        head.setStyleSheet("#ophead { background: rgba(20,25,34,150); }")
        head.setFixedHeight(84)
        hh = QHBoxLayout(head)
        hh.setContentsMargins(16, 8, 16, 8)
        hh.setSpacing(16)
        self.op_icon = QLabel()
        self.op_icon.setFixedSize(66, 66)
        hh.addWidget(self.op_icon)
        hv = QVBoxLayout()
        hv.setSpacing(0)
        self.op_name = lab("", T.head(40))
        self.op_side = lab("", T.body(16), T.MUTED)
        hv.addWidget(self.op_name)
        hv.addWidget(self.op_side)
        hh.addLayout(hv, 1)
        right.addWidget(head)
        stats = QVBoxLayout()
        stats.setSpacing(2)
        self.rows = {"primary": StatsRow("PRIMARY"), "secondary": StatsRow("SECONDARY")}
        for slot, row in self.rows.items():
            row.activated.connect(lambda s=slot: self.app.set_slot(s))
            row.attach.connect(lambda sl, k, s=slot: self._attach(s, sl, k))
            stats.addWidget(row)
        right.addLayout(stats)
        plotcard = QFrame()
        plotcard.setObjectName("plotcard")
        plotcard.setStyleSheet("#plotcard { background: rgba(20,25,34,150); }")
        pv = QHBoxLayout(plotcard)
        pv.setContentsMargins(22, 14, 22, 14)
        pv.setSpacing(24)
        info = QVBoxLayout()
        info.setSpacing(6)
        self.p_title = lab("", T.head(24))
        info.addWidget(lab("RECOIL PATH", T.body(13, True), T.MUTED))
        info.addWidget(self.p_title)
        self.p_text = lab("", T.body(14), T.MUTED, wrap=True)
        info.addWidget(self.p_text)
        info.addStretch(1)
        self.use_row, self.use_toggle = row_toggle("Use anyway", "Recording was unreliable.", False)
        self.use_toggle.toggled.connect(self._use_anyway)
        info.addWidget(self.use_row)
        iw = QWidget()
        iw.setLayout(info)
        iw.setFixedWidth(250)
        pv.addWidget(iw)
        self.plot = PathPlot()
        self.plot.setMinimumSize(200, 160)
        pv.addWidget(self.plot, 1)
        right.addWidget(plotcard, 1)
        root.addLayout(right, 1)

    # -- filling -----------------------------------------------------------------------------------------
    def load(self):
        a, d = self.app, self.app.data
        o = next((x for s in d.sides.values() for x in s if x["name"] == a.op), None)
        if o:
            self.op_icon.setPixmap(pix(f"ops/{o['icon']}.png").scaled(66, 66, Qt.AspectRatioMode.KeepAspectRatio,
                                                                     Qt.TransformationMode.SmoothTransformation))
        set_text(self.op_name, (a.op or "").upper())
        lo = d.operator_loadout(a.op) if a.op else {"other": []}
        shields = [x.split(" (")[0] for x in lo.get("other", []) if "hield" in x]
        side = "ATTACKER" if a.side == "attack" else "DEFENDER"
        set_text(self.op_side, side + (f"   ·   also carries {', '.join(shields)} (no recoil data)" if shields else ""))
        self.refresh()

    def refresh(self):
        a, d = self.app, self.app.data
        diff = difficulty(d)
        lo = d.operator_loadout(a.op) if a.op else {"primary": [], "secondary": []}
        for slot in ("primary", "secondary"):
            names = lo[slot]
            w = a.picked_weapon(slot)
            row, box = self.rows[slot], self.boxes[slot]
            row.active = slot == a.slot
            row.update()
            subs = [f"{d.weapons[n]['fire_type']}  \u00b7  {d.weapons[n]['rpm']:.0f} RPM" for n in names]
            badge = ("", T.AMBER)
            if w:
                u = d.weapons[w]["usable"]
                if u == "unreliable":
                    badge = ("COUNTER OFF", T.RED) if w not in a.s["use_anyway"] else ("UNRELIABLE", T.AMBER)
                elif u == "approximate":
                    badge = ("APPROX. TIMING", T.AMBER)
            box.set_state(names, names.index(w) if w in names else 0, subs, badge, slot == a.slot)
            self._fill_row(row, slot, w, diff)
        w = a.picked_weapon(a.slot)
        if not w:
            set_text(self.p_title, "NO WEAPON")
            self.p_text.setText("")
            self.plot.set_paths([(0, 0)], [(0, 0)], "NO WEAPON")
            self.use_row.setVisible(False)
            return
        wd = d.weapons[w]
        base, cur = make_plan(d, w, None), make_plan(d, w, a.s["attach_pick"].get(w))
        bp, cp = path_points(base), path_points(cur)
        self.plot.set_paths(bp, cp, "")
        set_text(self.p_title, w.upper())
        n = len(cur.shots)
        up, sd = cp[-1][1], cp[-1][0]
        what = "shots" if cur.auto else "clicks"
        lines = [f"{n} {what}  \u00b7  {cur.shots[-1][0]:.1f} s" if n > 1 else f"1 {what[:-1]}",
                 f"Without the counter the view climbs {up:.1f}\u00b0 and drifts {abs(sd):.1f}\u00b0 "
                 f"{'right' if sd >= 0 else 'left'}."]
        g, b = a.gun_gain(w), a.gun_side(w)
        tune = [f"pull down {g * 100:.0f}%", ("no sideways pull" if not b else f"pull {abs(b):.2f}\u00b0 {'right' if b > 0 else 'left'} a shot")]
        late = a.gun_late(w)
        if late:
            tune.insert(1, f"end of spray {late * 100:+.0f}%")
        lines.append("Your tune: " + ", ".join(tune) + ".")
        z = a.gun_sight(w)
        if z != 1:
            lines.append(f"{sight_label(z).title()}: the counter moves the mouse {z:g}x as far.")
        if bp != cp:
            lines.append("Dashed line = as recorded, solid = with your attachments.")
        self.p_text.setText("\n".join(lines))
        self.use_row.setVisible(wd["usable"] == "unreliable")
        self.use_toggle.blockSignals(True)
        self.use_toggle.setChecked(w in a.s["use_anyway"])
        self.use_toggle.blockSignals(False)

    def _fill_row(self, row, slot, w, diff):
        a, d = self.app, self.app.data
        if not w:
            row.head.setText(slot.upper())
            for s in (row.rpm, row.kick, row.data):
                s.set("-", 0)
            row.dots.set(0)
            for b in row.btn.values():
                b.set_items([], None, {})
            row.att_note.setText("")
            return
        wd = d.weapons[w]
        row.head.setText(f"{slot.upper()}   ·   {w.upper()}")
        pts = path_points(make_plan(d, w, a.s["attach_pick"].get(w)))
        up, sd = pts[-1][1], pts[-1][0]
        row.rpm.bar = wd["fire_type"] == "Full auto"
        row.rpm.set(f"{wd['rpm']:.0f} RPM" if wd["fire_type"] == "Full auto" else f"{wd['fire_type'].upper()}",
                    min(1, wd["rpm"] / 1300) if wd["fire_type"] == "Full auto" else 0)
        row.kick.set(f"{up:.1f}° UP  ·  {abs(sd):.1f}° {'RIGHT' if sd >= 0 else 'LEFT'}")
        row.dots.set(diff.get(w, 0))
        q = QUALITY[wd["usable"]]
        row.data.set(q[0], 0, q[1])
        pick = a.s["attach_pick"].get(w) or {}
        zs = d.sight_options(w)
        cur_z = a.gun_sight(w)
        row.btn["sight"].set_items([(f"{z:g}", sight_label(z), z == 1.0) for z in zs], f"{cur_z:g}",
                                   {f"{z:g}": ("as recorded" if z == 1 else f"counter moves the mouse {z:g}x as far") for z in zs},
                                   "Recorded with 1x sights.  Siege turns the camera less per mouse move when zoomed in.")
        unknown = False
        for sl, b in ((k, v) for k, v in row.btn.items() if k != "sight"):
            ent = entries(d, w, sl)
            default = d.default_attachment(w, sl)
            cur = pick.get(sl) or default or "as_measured"
            hints = {k: short_effect(d, w, sl, k) for k, _, _ in ent}
            foot = "Recorded loadout not captured: compared with nothing fitted" if (ent and default is None) else ""
            b.set_items(ent, cur, hints, foot)
            unknown = unknown or (bool(ent) and default is None and pick.get(sl) not in (None, "as_measured"))
        if not any(entries(d, w, sl) for sl in (BARREL, GRIP)):
            row.att_note.setText("No barrel or grip choice")
        elif unknown:
            row.att_note.setText("Compared with nothing fitted (recorded loadout not captured)")
        else:
            row.att_note.setText("")

    # -- actions -----------------------------------------------------------------------------------------
    def _step(self, slot, d):
        a = self.app
        names = a.data.operator_loadout(a.op)[slot]
        if len(names) < 2:
            return
        cur = names.index(a.picked_weapon(slot))
        a.pick_weapon(slot, names[(cur + d) % len(names)])
        a.set_slot(slot)

    def step_weapon(self, d):
        self._step(self.app.slot, d)

    def _attach(self, slot, att_slot, key):
        a = self.app
        w = a.picked_weapon(slot)
        if att_slot == "sight":
            z = float(key)
            if z == 1.0:
                a.s.setdefault("sight_pick", {}).pop(w, None)
            else:
                a.s.setdefault("sight_pick", {})[w] = z
            a.set_slot(slot)
            return
        default = a.data.default_attachment(w, att_slot)
        pick = a.s["attach_pick"].setdefault(w, {})
        pick[att_slot] = None if key in ("as_measured", default) else key
        a.set_slot(slot)

    def _use_anyway(self, on):
        a = self.app
        w = a.picked_weapon(a.slot)
        ua = a.s["use_anyway"]
        if on and w not in ua:
            ua.append(w)
        if not on and w in ua:
            ua.remove(w)
        a.changed()
