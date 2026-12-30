"""recoil6 - main window, setup dialog, entry point."""
import ctypes
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import theme as T
from . import siege_settings
from . import winput as W
from .engine import Engine
from .model import Data, load_settings, make_plan, save_settings
from .loadout import LoadoutPage
from .pages import OperatorsPage, ReadyPage, lab, set_text
from .widgets import FlatButton, NoScrollSlider, NoScrollSpinBox, RedButton, Stepper, _fit_font


class StatusPill(QWidget):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.text, self.color = "COUNTER OFF", T.MUTED
        self.setFixedSize(300, 44)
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
        p.setFont(_fit_font(T.head(22), self.text, r.width() - 52, 14))
        p.setPen(T.WHITE)
        p.drawText(QRectF(40, 0, r.width() - 46, r.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)


# ============================================================================================= settings dialog ===
# Each entry: (section_title, [(key, title, hint, slider_spec_or_None), ...])
# slider_spec: None (no slider), or dict with keys lo/hi/default/suffix/setting_key/label_fn
SECTIONS = (
    ("BEHAVIOR", [
        ("ads_only", "Only while aiming",
         "Counter works while right mouse is held. Turn off for toggle-aim or hip fire.", None),
        ("follow_slots", "Follow weapon swaps",
         "1 / Mouse 5 = primary,  2 / Mouse 4 = secondary.", None),
        ("auto_side", "Measured sideways pull",
         "Off = no sideways pull unless you set one for a gun.", None),
        ("start_on", "Counter on at start",
         "Switches on as soon as the app opens.", None),
    ]),
    ("FEEL", [
        ("ramp_up", "Smart ramp-up",
         "First 3 shots of a spray at 60% / 80% / 95% of the full pull. Eases in so it looks less robotic.", None),
        ("jitter", "Humanized jitter",
         "Adds ±X% per-shot random variation so the pattern isn't perfectly repeating. Deterministic per spray.",
         {"key": "jitter_pct", "lo": 1, "hi": 15, "suffix": "%", "label": "amount"}),
        ("burst_detect", "Burst detection",
         "If you release LMB by the Nth shot, the counter treats it as a tap/burst and doesn't keep pulling.",
         {"key": "burst_shots", "lo": 2, "hi": 6, "suffix": " shots", "label": "threshold"}),
        ("continuous_glide", "Continuous glide",
         "One velocity-continuous cumulative curve instead of per-shot yanks - the crosshair slides into place "
         "with no yank moment. The SMOOTHNESS slider widens the per-shot velocity bell.",
         {"key": "glide_lead_ms", "lo": 0, "hi": 20, "suffix": " ms", "label": "lead time"}),
    ]),
    ("SAFETY", [
        ("strict_safety", "Strict fail-safe",
         "Refuses to counter unless the Pico HID bridge is connected AND the ammo detector is running.", None),
        ("extreme_tuning", "Extreme tuning range",
         "Opens PULL DOWN to 500% and END OF SPRAY to ±400%. For stubborn guns; very high values yank the aim.",
         None),
    ]),
    ("SCREEN READING", [
        ("ammo_detector", "Read ammo from screen",
         "Watches the mag digits in Siege's HUD. Stops counter at 0, resumes after reload. Needs 1080p (auto-scales).",
         None),
        ("auto_gun_detect", "Auto gun detection",
         "Reads the gun icon from Siege's HUD and sets primary/secondary automatically. No more clicking.",
         None),
        ("closed_loop", "Closed-loop correction",
         "Watches the crosshair drift during a spray and corrects in real time so late shots stay on target. "
         "Needs the ammo detector on (it uses the HUD baseline).",
         {"key": "closed_loop_gain", "lo": 0, "hi": 100, "suffix": "%", "label": "correction strength"}),
        ("stop_at_bullets_left", "Stop counter when low on ammo",
         "When the ammo detector reads at or below the chosen bullet count, the counter stops firing until "
         "reload. Useful for conserving mag awareness - you feel the last few shots naturally. Requires the "
         "ammo detector to be on.",
         {"key": "stop_bullets_threshold", "lo": 1, "hi": 30, "suffix": " bullets left", "label": "stop at"}),
    ]),
    ("LEARNING", [
        ("learn_from_sprays", "Learn from your sprays",
         "After each spray, nudge the gun's PULL DOWN and END OF SPRAY toward what would have zeroed the drift. "
         "Needs the closed-loop correction on (it measures the drift).",
         {"key": "learn_rate", "lo": 0, "hi": 100, "suffix": "%", "label": "learn rate"}),
    ]),
    ("DISPLAY", [
        ("overlay", "In-game popup",
         "Shows what F8 / F6 / F7 / F3 / F4 just did, top of the screen. Needs Siege borderless.", None),
        ("status_chip", "Status chip over Siege",
         "Tiny always-on-top badge bottom-left of the screen - green ON, grey OFF, red DRY, amber WAIT.", None),
        ("beep", "Beeps",
         "Sound for on / off and for the tuning keys.", None),
    ]),
)


# Flat view for backwards compat (profile export whitelist, etc.)
OPTIONS = tuple((k, t, h) for _, items in SECTIONS for (k, t, h, *_rest) in items)


class SettingsDialog(QDialog):
    """SENSITIVITY (read from Siege - you only type your mouse DPI) and OPTIONS.  Nothing changes until SAVE."""

    def __init__(self, app):
        super().__init__(app)
        from .pages import OptionTile
        from .widgets import Divider
        self.app = app
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.setMinimumSize(1080, 820)
        self.resize(1200, 900)
        self.setStyleSheet("QDialog { background: #2a3242; }"
                           "QSpinBox, QDoubleSpinBox { background: rgba(14,18,26,220); border: 1px solid #56627a; "
                           "padding: 6px 10px; color: #f7fafc; min-width: 110px; }"
                           "QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #ff3d2f; }"
                           "QScrollArea { background: transparent; border: none; }"
                           "QScrollArea > QWidget { background: transparent; }")
        from PySide6.QtWidgets import QScrollArea, QFrame as _QFrame
        from .pages import CollapsibleArea
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 24, 40, 24)
        root.setSpacing(14)
        root.addWidget(lab("SETTINGS", T.head(42)))
        s = app.s

        # Everything lives inside one big scrollable column - a single long page the user scrolls through.
        page_scroll = QScrollArea()
        page_scroll.setWidgetResizable(True)
        page_scroll.setFrameShape(_QFrame.Shape.NoFrame)
        page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page_inner = QWidget()
        page = QVBoxLayout(page_inner)
        page.setContentsMargins(0, 0, 18, 0)
        page.setSpacing(28)                                 # big gap between section cards
        page_scroll.setWidget(page_inner)
        root.addWidget(page_scroll, 1)

        def section_card(title, hint=""):
            """A card with a red section title, thin rule, optional one-line hint. Returns its inner layout."""
            card = QFrame()
            card.setObjectName("sectionCard")
            card.setStyleSheet("#sectionCard { background: rgba(28,34,46,180); "
                               "border: 1px solid rgba(255,255,255,20); }")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(0)
            hdr_w = QWidget()
            hdr = QHBoxLayout(hdr_w)
            hdr.setContentsMargins(22, 16, 22, 12)
            hdr.addWidget(lab(title, T.head(20), T.RED))
            hdr.addStretch(1)
            cv.addWidget(hdr_w)
            rule = _QFrame()
            rule.setFixedHeight(1)
            rule.setStyleSheet("background: rgba(255,61,47,120);")
            cv.addWidget(rule)
            body_w = QWidget()
            bv = QVBoxLayout(body_w)
            bv.setContentsMargins(4, 10, 4, 14)
            bv.setSpacing(4)
            if hint:
                h = lab(hint, T.body(13), T.MUTED, wrap=True)
                h.setContentsMargins(22, 0, 22, 8)
                bv.addWidget(h)
            cv.addWidget(body_w)
            page.addWidget(card)
            return bv

        # ---- SENSITIVITY (always-visible card at the top) ----
        sens = section_card("SENSITIVITY")
        self.src = lab("Filled in from your Siege settings. Only the DPI is up to you.",
                       T.body(13), T.MUTED, wrap=True)
        self.src.setContentsMargins(22, 0, 22, 6)
        sens.addWidget(self.src)

        def spin(lo, hi, val, dec=0, step=1, special=""):
            sp = NoScrollSpinBox()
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

        def sens_row(title, hint, *widgets):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(22, 8, 22, 8)
            h.setSpacing(18)
            tv = QVBoxLayout()
            tv.setSpacing(2)
            tv.addWidget(lab(title, T.head(20)))
            if hint:
                tv.addWidget(lab(hint, T.body(12), T.DIM))
            h.addLayout(tv, 1)
            for widget in widgets:
                h.addWidget(widget)
            sens.addWidget(w)

        self.dpi = spin(0, 32000, s.get("dpi") or 0, 0, 50, "TYPE DPI")
        sens_row("MOUSE DPI", "From your mouse software (Siege does not store it).", self.dpi)
        self.res = lab("", T.head(22), align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sens_row("RESOLUTION", "From Siege.", self.res)
        self.hx = spin(1, 100, 10)
        self.hy = spin(1, 100, 10)
        sens_row("SENSITIVITY", "Horizontal / vertical, as in Siege.", self.hx, self.hy)
        self.ads = spin(1, 200, 50)
        sens_row("ADS SENSITIVITY  (1x)", "Siege's aiming value for red dots / holo / iron sights.", self.ads)
        # Per-zoom ADS (Siege's Advanced ADS lets you set a different mouse value for scopes).  Leave 0 to use
        # the 1x value for that zoom.  The 2.5x covers Magnified scopes; 3.5x covers Telescopic scopes.
        _zoom = s.get("ads_zoom") or {}
        self.ads_25 = spin(0, 200, float(_zoom.get("2.5", 0) or 0), 0, 1, "USE 1x")
        sens_row("ADS SENSITIVITY  (2.5x)", "For Magnified scopes.  Leave blank to use the 1x value.", self.ads_25)
        self.ads_35 = spin(0, 200, float(_zoom.get("3.5", 0) or 0), 0, 1, "USE 1x")
        sens_row("ADS SENSITIVITY  (3.5x)", "For Telescopic scopes.  Leave blank to use the 1x value.", self.ads_35)
        self.result = lab("", T.body(14, True), T.GOOD, wrap=True)
        self.result.setContentsMargins(22, 6, 22, 0)
        self.result.setMinimumHeight(40)
        sens.addWidget(self.result)

        # ---- MASTER + SMOOTHNESS (visible, not collapsed - they're the bread and butter) ----
        master_card = section_card("MASTER", "Global gain and how smoothly the counter is delivered.")

        def big_slider(label, hint, lo, hi, val, suffix="%", text_fn=None):
            """A full-width slider row inside a section card."""
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(22, 10, 22, 10)
            v.setSpacing(6)
            top = QHBoxLayout()
            top.addWidget(lab(label, T.head(20)))
            top.addStretch(1)
            val_lbl = lab("", T.head(22), T.WHITE, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(val_lbl)
            v.addLayout(top)
            sld = NoScrollSlider(Qt.Orientation.Horizontal)
            sld.setRange(lo, hi)
            sld.setValue(val)
            def on_change(x):
                val_lbl.setText(text_fn(x) if text_fn else f"{x}{suffix}")
            sld.valueChanged.connect(on_change)
            on_change(val)
            v.addWidget(sld)
            if hint:
                v.addWidget(lab(hint, T.body(12), T.DIM, wrap=True))
            master_card.addWidget(w)
            return sld

        self.master = big_slider("ALL GUNS  (master up / down)",
                                 "Leave at 100%. Every gun has its own tuning on the READY screen.",
                                 80, 120, int(s.get("strength", 100)))
        self.smooth = big_slider("SMOOTHNESS",
                                 "0% snaps each shot in (sharp). 100% spreads each shot's counter smoothly over the "
                                 "whole gap (softer feel).",
                                 0, 100, int(s.get("smoothness", 50)),
                                 text_fn=lambda x: f"{x}%  ·  {self._smooth_label(x)}")
        reset_row = QHBoxLayout()
        reset_row.setContentsMargins(22, 0, 22, 8)
        self.reset_note = lab("", T.body(12), T.DIM, wrap=True)
        reset_row.addWidget(self.reset_note, 1)
        self.reset_all = FlatButton("RESET ALL GUNS", 15, 32)
        self.reset_all.clicked.connect(self._reset_all)
        reset_row.addWidget(self.reset_all)
        reset_w = QWidget(); reset_w.setLayout(reset_row)
        master_card.addWidget(reset_w)

        # ---- SECTIONS (BEHAVIOR / FEEL / SAFETY / SCREEN READING / LEARNING / DISPLAY) ----
        self.opt = {}
        self.opt_slider = {}
        for section_title, items in SECTIONS:
            body = section_card(section_title)
            for key, title, hint, *rest in items:
                slider_spec = rest[0] if rest else None
                tile = OptionTile(title, hint, bool(s.get(key)))
                self.opt[key] = tile.toggle
                body.addWidget(tile)
                if slider_spec:
                    sub = QWidget()
                    sv = QVBoxLayout(sub)
                    sv.setContentsMargins(0, 0, 0, 0)
                    sv.setSpacing(2)
                    sv.addLayout(self._make_sub_slider(s, slider_spec))
                    body.addWidget(CollapsibleArea(sub, "Hide advanced", "Advanced settings"))
                # thin separator between options
                sep = _QFrame()
                sep.setFixedHeight(1)
                sep.setStyleSheet("background: rgba(255,255,255,10);")
                sep.setContentsMargins(22, 0, 22, 0)
                body.addWidget(sep)

        # push everything up; let the scroll bar handle overflow
        page.addStretch(1)

        bot = QHBoxLayout()
        reload_btn = FlatButton("RELOAD FROM SIEGE", 18, 40)
        reload_btn.clicked.connect(self._load_file)
        bot.addWidget(reload_btn)
        exp_btn = FlatButton("EXPORT PROFILE", 16, 40)
        exp_btn.clicked.connect(self._export_profile)
        bot.addWidget(exp_btn)
        imp_btn = FlatButton("IMPORT PROFILE", 16, 40)
        imp_btn.clicked.connect(self._import_profile)
        bot.addWidget(imp_btn)
        log_btn = FlatButton("VIEW LOG", 16, 40)
        log_btn.clicked.connect(lambda: self.app.open_log())
        bot.addWidget(log_btn)
        bot.addStretch(1)
        cancel = FlatButton("CANCEL", 22, 44)
        cancel.clicked.connect(self.reject)
        bot.addWidget(cancel)
        self.save = RedButton("SAVE", 30, 50)
        self.save.setFixedWidth(170)
        self.save.clicked.connect(self._save)
        bot.addWidget(self.save)
        root.addLayout(bot)
        self.extra = {"msu": s.get("msu") or 0.02, "ads_mu": s.get("ads_mu") or 0.02, "ads_zoom": dict(s.get("ads_zoom") or {})}
        if s.get("hip_x"):
            for w, k in ((self.hx, "hip_x"), (self.hy, "hip_y"), (self.ads, "ads")):
                w.setValue(s[k])
            self.res.setText(s.get("res", "1920 x 1080"))
            self.src.setText("Your saved values. RELOAD FROM SIEGE reads the game's settings file again.")
        else:
            self._load_file()
        self._update()

    def _make_sub_slider(self, settings, spec):
        """A compact slider that lives directly under an option toggle.  Spec: {key, lo, hi, suffix, label}."""
        key = spec["key"]
        row = QHBoxLayout()
        row.setContentsMargins(28, 2, 10, 10)             # inset so it lines up under the title text, not under the toggle
        row.setSpacing(14)
        name = lab(spec.get("label", key), T.body(13), T.MUTED)
        name.setFixedWidth(150)
        row.addWidget(name)
        sld = NoScrollSlider(Qt.Orientation.Horizontal)
        sld.setRange(spec["lo"], spec["hi"])
        sld.setValue(int(settings.get(key, spec.get("default", spec["lo"]))))
        row.addWidget(sld, 1)
        val = lab(f"{sld.value()}{spec.get('suffix', '')}", T.body(14, True), T.WHITE)
        val.setFixedWidth(84)
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(val)
        sld.valueChanged.connect(lambda v, s=spec, lb=val: lb.setText(f"{v}{s.get('suffix', '')}"))
        self.opt_slider[key] = sld
        return row

    @staticmethod
    def _smooth_label(x):
        if x <= 10:
            return "snappy"
        if x <= 35:
            return "crisp"
        if x <= 65:
            return "balanced"
        if x <= 85:
            return "soft"
        return "very smooth"

    def _reset_all(self):
        a = self.app
        a.s.update({"strength": 100, "strength_x": 0, "weapon_gain": {}, "side_bias": {}, "late_gain": {}})
        self.master.setValue(100)
        a.changed()
        set_text(self.reset_note, "Done - every gun is back to 100 % with no sideways or end-of-spray change.", T.GOOD)

    def _load_file(self):
        v = siege_settings.read()
        if not v:
            set_text(self.src, "Siege's settings file was not found - type your values in.", T.AMBER)
            return
        for w, k in ((self.hx, "hip_x"), (self.hy, "hip_y"), (self.ads, "ads")):
            w.blockSignals(True)
            w.setValue(v[k])
            w.blockSignals(False)
        self.extra = {"msu": v["msu"], "ads_mu": v["ads_mu"], "ads_zoom": v.get("ads_zoom") or {}}
        # push per-zoom values into the editable spinboxes (0 = fall back to 1x)
        for sp, key in ((self.ads_25, "2.5"), (self.ads_35, "3.5")):
            sp.blockSignals(True)
            sp.setValue(float((self.extra["ads_zoom"] or {}).get(key, 0) or 0))
            sp.blockSignals(False)
        self.res.setText(f"{v['res_w']} x {v['res_h']}")
        note = "Filled in from your Siege settings. Only the DPI is up to you."
        if v["ads_specific"]:
            note += " You use per-zoom ADS values; each sight uses its own."
        if v["toggle_aim"]:
            note += " You use toggle-aim: turn off 'Only while aiming'."
        if v.get("window_mode") and v["window_mode"] != "borderless":
            note += f" Siege is {v['window_mode']}: the in-game popup needs borderless."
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
            set_text(self.result, f"Hip-fire  {r['cm360_hip']:.1f} cm / 360\u00b0      Aiming (1x)  {r['cm360_ads']:.1f} cm / 360\u00b0\n"
                                  f"Should match how far you move your mouse for a full turn in game.", T.GOOD)
        else:
            set_text(self.result, "Type your mouse DPI to finish.", T.AMBER)

    # -- profile share (Export / Import) -----------------------------------------------------------
    PROFILE_EXT = "r6cp"
    PROFILE_KEYS = (
        "weapon_gain", "side_bias", "late_gain", "sight_pick", "attach_pick", "weapon_pick",
        "ads_only", "follow_slots", "lag_ms", "auto_side", "beep", "overlay", "start_on",
        "use_anyway", "gun_off", "strength", "strength_x", "extreme_tuning", "ammo_detector",
        "ramp_up", "jitter", "strict_safety", "burst_detect", "status_chip", "smoothness",
        "continuous_glide", "glide_lead_ms", "jitter_pct", "burst_shots",
        "auto_gun_detect", "closed_loop", "closed_loop_gain", "learn_from_sprays", "learn_rate",
        "stop_at_bullets_left", "stop_bullets_threshold",
    )

    def _export_profile(self):
        """Write a .r6cp (JSON) file with the per-gun tuning + option toggles.  Sensitivity is NOT exported
        (every player has their own DPI/sens)."""
        from PySide6.QtWidgets import QFileDialog
        import json
        default = str(Path.home() / "Downloads" / "r6counter-profile.r6cp")
        path, _ = QFileDialog.getSaveFileName(self, "Export profile", default,
                                              f"R6 Counter profile (*.{self.PROFILE_EXT})")
        if not path:
            return
        payload = {"format": "r6counter-profile", "version": 1,
                   "settings": {k: self.app.s[k] for k in self.PROFILE_KEYS if k in self.app.s}}
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            self.app._log(f"exported profile to {path}")
        except Exception as ex:
            self.app._log(f"export failed: {ex}")

    def _import_profile(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        import json
        path, _ = QFileDialog.getOpenFileName(self, "Import profile", str(Path.home() / "Downloads"),
                                              f"R6 Counter profile (*.{self.PROFILE_EXT});;All files (*.*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                payload = json.load(f)
            if payload.get("format") != "r6counter-profile":
                raise ValueError("not an R6 Counter profile file")
            incoming = payload.get("settings") or {}
            # merge only keys we whitelist, so a crafted file can't inject arbitrary settings
            for k in self.PROFILE_KEYS:
                if k in incoming:
                    self.app.s[k] = incoming[k]
            self.app.changed()
            for k, t in self.opt.items():
                if k in self.app.s:
                    t.setChecked(bool(self.app.s[k]))
            QMessageBox.information(self, "Imported", f"Loaded profile from {Path(path).name}.")
            self.app._log(f"imported profile from {path}")
        except Exception as ex:
            QMessageBox.warning(self, "Import failed", str(ex))
            self.app._log(f"import failed: {ex}")

    def _collect_ads_zoom(self):
        """Merge the user-entered per-zoom ADS spinboxes back into the ads_zoom dict.  Blank (0) = fall back to 1x."""
        z = dict(self.extra.get("ads_zoom") or {})
        for key, sp in (("2.5", self.ads_25), ("3.5", self.ads_35)):
            v = float(sp.value() or 0)
            if v > 0:
                z[key] = v
            else:
                z.pop(key, None)
        return z

    def _save(self):
        a, r = self.app, self._calc()
        a.s.update({"dpi": int(self.dpi.value()), "hip_x": self.hx.value(), "hip_y": self.hy.value(), "ads": self.ads.value(),
                    "msu": self.extra["msu"], "ads_mu": self.extra["ads_mu"],
                    "ads_zoom": self._collect_ads_zoom(),
                    "res": self.res.text(), "deg_per_count_x": r["ads"][0], "deg_per_count_y": r["ads"][1],
                    "hip_dpc_x": r["hip"][0], "hip_dpc_y": r["hip"][1], "calib_quality": "from Siege settings",
                    "strength": self.master.value(), "smoothness": self.smooth.value()})
        for k, t in self.opt.items():
            a.s[k] = t.isChecked()
        for k, sld in self.opt_slider.items():
            a.s[k] = sld.value()
        a.changed()
        self.accept()


SetupDialog = SettingsDialog          # old name


class LogWindow(QDialog):
    """Live view of counter.log in an app window.  Auto-refreshes every 1 s while open.  Colour-coded lines:
    spray starts green, spray ends grey, refusals red, Pico/ammo events amber."""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("recoil6 - Log")
        self.setMinimumSize(900, 600)
        self.resize(1100, 720)
        self.setStyleSheet("QDialog { background: #1c222e; }"
                           "QPlainTextEdit { background: #0e121a; color: #e6ecf5; "
                           "border: 1px solid #343d4e; font-family: Consolas, monospace; font-size: 12px; padding: 10px; }")
        from PySide6.QtWidgets import QPlainTextEdit
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)
        hdr = QHBoxLayout()
        hdr.addWidget(lab("COUNTER LOG", T.head(26)))
        hdr.addStretch(1)
        self.path_lbl = lab("", T.body(12), T.MUTED)
        hdr.addWidget(self.path_lbl)
        root.addLayout(hdr)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        root.addWidget(self.view, 1)
        toolbar = QHBoxLayout()
        self.auto = Toggle(True)
        toolbar.addWidget(lab("Auto-refresh", T.body(13), T.MUTED))
        toolbar.addWidget(self.auto)
        toolbar.addSpacing(16)
        self.follow_tail = Toggle(True)
        toolbar.addWidget(lab("Follow latest", T.body(13), T.MUTED))
        toolbar.addWidget(self.follow_tail)
        toolbar.addStretch(1)
        reveal = FlatButton("OPEN IN NOTEPAD", 14, 30)
        reveal.clicked.connect(self._open_external)
        toolbar.addWidget(reveal)
        clear = FlatButton("CLEAR", 14, 30)
        clear.clicked.connect(self._clear)
        toolbar.addWidget(clear)
        close = FlatButton("CLOSE", 14, 30)
        close.clicked.connect(self.close)
        toolbar.addWidget(close)
        root.addLayout(toolbar)
        self._path = None
        from PySide6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(1000)
        self._refresh()

    def _log_path(self):
        if self._path is None:
            from .model import settings_path
            self._path = settings_path().with_name("counter.log")
            self.path_lbl.setText(str(self._path))
        return self._path

    def _refresh(self):
        if not self.auto.isChecked() and self.view.toPlainText():
            return
        try:
            p = self._log_path()
            if not p.exists():
                self.view.setPlainText("(log file does not exist yet - open the app and run a spray)")
                return
            text = p.read_text(encoding="utf-8", errors="replace")
            cur = self.view.toPlainText()
            if text == cur:
                return
            self.view.setPlainText(text)
            if self.follow_tail.isChecked():
                sb = self.view.verticalScrollBar()
                sb.setValue(sb.maximum())
        except Exception as ex:
            self.view.setPlainText(f"(log read failed: {ex})")

    def _clear(self):
        try:
            p = self._log_path()
            p.write_text("", encoding="utf-8")
            self._refresh()
        except Exception as ex:
            self.app._log(f"log clear failed: {ex}")

    def _open_external(self):
        try:
            import os
            os.startfile(str(self._log_path()))
        except Exception as ex:
            self.app._log(f"could not open log externally: {ex}")


# ================================================================================================= main window ===
class MainWindow(QWidget):
    def __init__(self, data, settings):
        super().__init__()
        self.data, self.s = data, settings
        self.engine = Engine()
        self.side = settings["side"]
        self.op = settings["operator"]
        self.slot = settings["slot"]
        self.setWindowTitle("recoil6")
        self.setMinimumSize(1150, 760)                       # layouts enforce the absolute floor
        geo = settings.get("win_geometry")
        if isinstance(geo, list) and len(geo) == 4 and all(isinstance(n, (int, float)) for n in geo):
            self.setGeometry(int(geo[0]), int(geo[1]), int(geo[2]), int(geo[3]))
        else:
            self.resize(1360, 860)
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
        self.setup_top = FlatButton("SETTINGS", 22, 44)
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
        from .pico import pico as _pico
        _pico().set_log(self._log)
        _pico().start()
        from .ammo import ammo as _ammo
        _ammo().set_log(self._log)
        _ammo().enabled = bool(self.s.get("ammo_detector"))
        _ammo().stop_at_low = bool(self.s.get("stop_at_bullets_left")) and _ammo().enabled
        _ammo().stop_threshold = max(0, int(self.s.get("stop_bullets_threshold", 5)))
        if _ammo().enabled:
            _ammo().start()
        from .closedloop import closedloop as _cl
        _cl().set_log(self._log)
        _cl().enabled = bool(self.s.get("closed_loop"))
        _cl().gain = max(0.0, min(1.0, int(self.s.get("closed_loop_gain", 50)) / 100.0))
        # Hook the engine's spray-end event into the learner.  The learner only acts when
        # 'Learn from your sprays' is on AND the residual is non-zero (closed-loop measured it).
        from .engine import set_spray_end_hook as _set_hook
        from .learning import note_spray
        def _learn(weapon, expected, residual):
            if not self.s.get("learn_from_sprays"):
                return
            if expected <= 0:
                return
            old, new, step = note_spray(self.s, weapon, residual, expected, int(self.s.get("learn_rate", 20)))
            if new is not None and abs(step) > 0:
                self._log(f"learn: {weapon} gain {old:.3f} -> {new:.3f} (step {step:+.3f})")
                save_settings(self.s)
        _set_hook(_learn)
        self._log(f"--- recoil6 started: {self.op} / slot {self.slot} / master {self.s['strength']}% / "
                  f"deg per count aiming {self.dpc[0]}")
        self._log("   " + self.engine.describe_setup())
        self._log(f"   mouse input route: {W.input_route()}")
        try:
            v = siege_settings.read()
            raw = "?"
            if v.get("path"):
                import configparser
                cp = configparser.ConfigParser(strict=False, interpolation=None)
                cp.read(v["path"], encoding="utf-8-sig")
                raw = cp.get("INPUT", "RawInputMouseKeyboard", fallback="?")
            self._log(f"   Siege settings: raw input {raw}, window mode {v.get('window_mode') or '?'}, "
                      f"resolution {v.get('res_w')}x{v.get('res_h')}, toggle aim {v.get('toggle_aim')}")
        except Exception as ex:
            self._log(f"   Siege settings unreadable: {ex}")
        self.engine.start()
        self.toast = None                       # in-game popup, made the first time it is needed
        self.chip = None                        # always-on status chip, made when the user turns it on
        if self.s.get("start_on") and self.dpc[0]:
            self.engine.enabled = True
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
        if self.page == 0 and self.p_ops.grid.sel >= 0:
            self.p_ops.show_operator(self.side, self.p_ops.grid.sel)
        if self.page == 1:
            self.p_load.refresh()
        if self.page == 2:
            self.p_ready.refresh()
        from .ammo import ammo as _ammo
        want = bool(self.s.get("ammo_detector"))
        if want != _ammo().enabled:
            _ammo().enabled = want
            if want:
                _ammo().start()
            else:
                _ammo().stop()
        _ammo().stop_at_low = bool(self.s.get("stop_at_bullets_left")) and _ammo().enabled
        _ammo().stop_threshold = max(0, int(self.s.get("stop_bullets_threshold", 5)))
        from .closedloop import closedloop as _cl
        _cl().enabled = bool(self.s.get("closed_loop"))
        _cl().gain = max(0.0, min(1.0, int(self.s.get("closed_loop_gain", 50)) / 100.0))
        if save:
            save_settings(self.s)

    def push_engine(self):
        e = self.engine
        for slot in ("primary", "secondary"):
            w = self.picked_weapon(slot)
            plan = None
            if w and w not in self.s.get("gun_off", []):
                wd = self.data.weapons[w]
                if wd["usable"] != "unreliable" or w in self.s["use_anyway"]:
                    plan = make_plan(self.data, w, self.s["attach_pick"].get(w))
                    plan.gain = self.gun_gain(w)          # F6/F7 / READY slider
                    plan.side_bias = self.gun_side(w)     # F3/F4 / READY slider, else the measured default
                    plan.late = self.gun_late(w)          # Shift+F6/F7: end of the spray only
                    plan.zoom = self.gun_sight(w)         # LOADOUT sight: a 2.5x scope needs 2.5x the mouse movement
                    plan.dpc_ads = self.ads_dpc(plan.zoom)
            e.plans[slot] = plan
        e.slot = self.slot
        e.dpc = self.dpc
        e.dpc_hip = (self.s.get("hip_dpc_x"), self.s.get("hip_dpc_y"))
        e.strength = (self.s.get("strength_x", 0) / 100.0, self.s["strength"] / 100.0)
        e.ads_only = self.s["ads_only"]
        e.follow_slots = self.s["follow_slots"]
        e.lag = self.s["lag_ms"] / 1000.0
        e.smoothness = max(0.0, min(1.0, int(self.s.get("smoothness", 50)) / 100.0))
        e.continuous_glide = bool(self.s.get("continuous_glide"))
        e.glide_lead = max(0.0, min(0.025, int(self.s.get("glide_lead_ms", 4)) / 1000.0))
        e.ramp_up = bool(self.s.get("ramp_up"))
        e.jitter = bool(self.s.get("jitter"))
        e.jitter_pct = int(self.s.get("jitter_pct", 4))
        e.burst_detect = bool(self.s.get("burst_detect"))
        e.burst_shots = int(self.s.get("burst_shots", 3))
        e.strict_safety = bool(self.s.get("strict_safety"))
        # inject external status for strict_safety (engine doesn't import pico/ammo back)
        from .pico import pico as _p
        from .ammo import ammo as _a
        e.hid_ok = _p().connected()
        e.ammo_running = _a().enabled and _a().ready()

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

    def gun_late(self, w):
        return float(self.s.get("late_gain", {}).get(w, 0.0))

    def gun_sight(self, w):
        return float(self.s.get("sight_pick", {}).get(w, 1.0))

    def ads_dpc(self, zoom):
        """Degrees per mouse count while aiming through a sight of this zoom.  Siege turns the camera `zoom` times less
        per count on a magnified sight; with per-zoom ADS values in Siege each zoom also has its own ADS value."""
        s = self.s
        if not self.dpc[0]:
            return None
        if s.get("hip_x") and s.get("ads"):
            ads = float((s.get("ads_zoom") or {}).get(f"{zoom:g}") or s["ads"])
            r = siege_settings.compute(s["hip_x"], s["hip_y"] or s["hip_x"], ads, s.get("msu") or 0.02, s.get("ads_mu") or 0.02)
            return (r["ads"][0] / zoom, r["ads"][1] / zoom)
        return (self.dpc[0] / zoom, self.dpc[1] / zoom)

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
            self.popup(w.upper(), f"Pull down {g[w] * 100:.0f}%")
        elif what == "late":
            g = self.s.setdefault("late_gain", {})
            g[w] = round(max(-0.4, min(0.4, float(g.get(w, 0.0)) + d)), 3)
            self._tone(600 + 600 * g[w])
            self.popup(w.upper(), "End of spray " + ("normal" if abs(g[w]) < 1e-9 else f"{g[w] * 100:+.0f}%"))
        else:
            b = self.s.setdefault("side_bias", {})
            b[w] = round(max(-0.6, min(0.6, self.gun_side(w) + d)), 3)
            self._tone(800 + 600 * b[w])
            self.popup(w.upper(), "No sideways pull" if abs(b[w]) < 1e-9 else
                       f"Pull {abs(b[w]):.2f}\u00b0 {'right' if b[w] > 0 else 'left'} a shot")
        self.changed()

    def popup(self, title, text="", color=None):
        """In-game popup (Settings > In-game popup)."""
        if not self.s.get("overlay"):
            return
        try:
            if self.toast is None:
                from .overlay import Toast
                self.toast = Toast()
            self.toast.show_msg(title, text, color)
        except Exception as ex:
            self._log(f"popup failed: {ex}")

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
        SettingsDialog(self).exec()
        self.engine.enabled = was and bool(self.dpc[0])
        self.push_engine()
        if self.page == 2:
            self.p_ready.load()

    def open_help(self):
        from .help import HowToTune
        HowToTune(self).exec()

    def open_log(self):
        """Open the counter.log viewer as a non-modal window (you can keep it next to the main app)."""
        if getattr(self, "_log_win", None) is None:
            self._log_win = LogWindow(self)
        self._log_win.show()
        self._log_win.raise_()
        self._log_win.activateWindow()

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
            w = (self.picked_weapon(self.slot) or "").upper()
            if ev[0] == "toggle":
                self._beep(ev[1])
                self.popup("COUNTER ON" if ev[1] else "COUNTER OFF", w if ev[1] else "", T.RED if ev[1] else T.DIM)
            elif ev[0] in ("gain", "side", "late"):
                self.tune_gun(ev[0], ev[1])
            elif ev[0] == "abort":
                self._beep(False)
                self.popup("COUNTER STOPPED", "F10 - press F8 to start again", T.AMBER)
            elif ev[0] == "slot":
                self.slot = ev[1]
                self.s["slot"] = ev[1]
                self.popup(f"{ev[1].upper()}  \u00b7  {(self.picked_weapon(ev[1]) or 'none').upper()}", "", T.MUTED)
                if self.page == 1:
                    self.p_load.refresh()
                if self.page == 2:
                    self.p_ready.refresh()
        st = e.status
        need = not self.dpc[0]
        if need:
            self.pill.set("SETUP NEEDED", T.AMBER)
        elif e.enabled:
            w = (self.picked_weapon(self.slot) or "").upper()
            self.pill.set(f"ON  \u00b7  {w}" if st["in_game"] else "ON  \u00b7  WAITING FOR SIEGE", T.RED if st["in_game"] else T.AMBER)
        else:
            self.pill.set("COUNTER OFF", T.MUTED)
        if self.page == 2:
            self.p_ready.update_live(self, e, need)
        self._update_chip(e, st, need)

    def _update_chip(self, e, st, need):
        """Keep the always-on status chip in sync with the settings toggle and engine state."""
        want = bool(self.s.get("status_chip"))
        if not want:
            if self.chip and self.chip.isVisible():
                self.chip.hide()
            return
        try:
            if self.chip is None:
                from .overlay import StatusChip
                self.chip = StatusChip()
            if need:
                label, color = "SETUP", T.AMBER
            elif not e.enabled:
                label, color = "OFF", T.MUTED
            elif not st.get("in_game"):
                label, color = "WAIT", T.AMBER
            else:
                from .ammo import ammo as _a
                if self.s.get("ammo_detector") and _a().ready() and not _a().firing_ok():
                    label, color = "DRY", T.RED
                else:
                    label, color = "ON", T.GOOD
            self.chip.set_state(label, color)
            self.chip.place_bottom_left()
            self.chip.show_chip()
        except Exception as ex:
            self._log(f"status chip failed: {ex}")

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
            if self.page == 1 and k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                self.p_load.step_weapon(-1 if k == Qt.Key.Key_Left else 1)
                return
            if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):          # LOADOUT and READY: which weapon is in hand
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

    def restore_geometry(self):
        """Open where it was last time (if that place is still on a screen)."""
        g = self.s.get("window")
        if not (isinstance(g, list) and len(g) == 4):
            return
        x, y, w, h = (int(v) for v in g)
        w, h = max(w, self.minimumSizeHint().width()), max(h, self.minimumSizeHint().height())
        scr = QApplication.screenAt(QPointF(x + 60, y + 30).toPoint())
        if scr is None:
            return
        self.resize(w, h)
        self.move(x, y)

    def closeEvent(self, ev):
        """Closing the window ENDS the app - no counter may keep running in the background."""
        g = self.geometry()
        if not self.isMaximized() and not self.isMinimized():
            self.s["win_geometry"] = [self.x(), self.y(), g.width(), g.height()]
        self.engine.enabled = False
        self.engine.stop()
        save_settings(self.s)
        self._log("--- recoil6 closed")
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
    from .help import HowToTune
    from .overlay import Toast
    for dlg in (SettingsDialog(win), HowToTune(win)):
        dlg.show()
        app.processEvents()
        assert not dlg.grab().isNull()
        dlg.close()
    Toast().show_msg("SELFTEST", "popup")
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
    win.restore_geometry()
    win.show()
    if not win.dpc[0]:
        QTimer.singleShot(700, win.open_setup)
    rc = app.exec()
    single.release()
    import os
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
