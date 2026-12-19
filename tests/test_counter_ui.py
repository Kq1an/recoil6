"""Clicks through the app offscreen (nothing is shown, nothing is saved, no mouse/keyboard input is sent)."""
import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from counter import app as A, model, theme as T, winput as W

A.save_settings = lambda s: None
W.mouse_move = lambda dx, dy: (_ for _ in ()).throw(AssertionError("UI test must not move the mouse"))


def test_click_through():
    qa = QApplication.instance() or QApplication([])
    qa.setStyleSheet(T.QSS)
    s = dict(model.DEFAULTS)
    s.update({"deg_per_count_x": 0.03, "deg_per_count_y": 0.03})
    w = A.MainWindow(model.Data(), s)
    w.show()
    qa.processEvents()
    g = w.p_ops.grid
    # click the 9th attacker tile (Fuze) with the mouse
    r = g._frame(8)
    QTest.mouseClick(g, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(r.center().x()), int(r.center().y())))
    assert w.op == "Fuze", w.op
    # F switches to defenders, arrow keys move the selection
    QTest.keyClick(w, Qt.Key.Key_F)
    assert w.side == "defense"
    QTest.keyClick(w, Qt.Key.Key_Right)
    QTest.keyClick(w, Qt.Key.Key_Right)
    assert w.op is not None
    QTest.keyClick(w, Qt.Key.Key_Return)
    assert w.page == 1
    # step the primary weapon with the right arrow
    lo = w.data.operator_loadout(w.op)
    first = w.picked_weapon("primary")
    if len(lo["primary"]) > 1:
        box = w.p_load.boxes["primary"]
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(box.width() - 25, box.height() // 2))
        i0 = lo["primary"].index(first)
        assert w.picked_weapon("primary") == lo["primary"][(i0 + 1) % len(lo["primary"])], (w.picked_weapon("primary"), lo["primary"])
        QTest.keyClick(w, Qt.Key.Key_Left)
        assert w.picked_weapon("primary") == first
    # attachment choice changes the plan
    row = w.p_load.rows["primary"]
    wp = w.picked_weapon("primary")
    if row.btn["grip"].items and any(k == "vertical_grip" for k, _, _ in row.btn["grip"].items):
        row.btn["grip"].chosen.emit("vertical_grip")
        assert w.s["attach_pick"][wp]["grip"] in ("vertical_grip", None)
    assert w.engine.plans["primary"] is not None or w.data.weapons[w.picked_weapon("primary")]["usable"] == "unreliable"
    QTest.keyClick(w, Qt.Key.Key_Return)
    assert w.page == 2
    d = A.SettingsDialog(w)                                    # master strength and options live in SETTINGS now
    d.master.setValue(90)
    d.opt["beep"].setChecked(False)
    d.dpi.setValue(1200)
    d._save()
    assert w.engine.strength == (0.0, 0.9) and w.s["beep"] is False, (w.engine.strength, w.s["beep"])
    w.s.update({"deg_per_count_x": 0.03, "deg_per_count_y": 0.03, "hip_x": None})
    w.changed()
    gun = w.picked_weapon(w.slot)
    w.p_ready.sliders["side"][0].setValue(-30)              # pull 0.30 deg left per shot
    w.p_ready.sliders["gain"][0].setValue(110)
    plan = w.engine.plans[w.slot]
    assert w.s["side_bias"][gun] == -0.3 and abs(plan.side_bias + 0.3) < 1e-9 and abs(plan.gain - 1.1) < 1e-9
    from counter.model import to_counts
    c = to_counts(plan, 0.01, 0.01, (0.0, 1.0))
    assert all(abs(dx - (-30.0)) < 1e-6 for _, dx, _ in c), c[:2]         # -0.3 deg / 0.01 deg per count = 30 left
    w.tune_gun("side", 0.05)                                  # F4 = a bit more right
    assert w.s["side_bias"][gun] == -0.25
    # end of spray: only shots from 9 on get more pull-down
    w.p_ready.sliders["late"][0].setValue(30)
    plan = w.engine.plans[w.slot]
    assert abs(plan.late - 0.3) < 1e-9
    c = to_counts(plan, 0.01, 0.01, (0.0, 1.0))
    base = [p_ / 0.01 for _, _, p_ in plan.shots]          # (the per-gun gain is applied by the engine)
    assert all(abs(c[i][2] - base[i]) < 1e-6 for i in range(min(8, len(c)))), "first 8 shots must not change"
    if len(c) > 15:
        assert abs(c[15][2] - base[15] * 1.3) < 1e-6
    # a magnified sight: the counter needs zoom x the mouse movement while aiming
    w.s.setdefault("sight_pick", {})[gun] = 2.5
    w.changed()
    plan = w.engine.plans[w.slot]
    assert abs(plan.dpc_ads[1] - 0.03 / 2.5) < 1e-12, plan.dpc_ads
    w.p_load.load()
    w.engine.stop()
    print("ok click-through; operator", w.op, "weapons", w.picked_weapon("primary"), w.picked_weapon("secondary"))


def test_nothing_squashed():
    """Every label gets at least the height its text needs, on every screen, at the normal and at the smallest size."""
    from PySide6.QtWidgets import QLabel
    qa = QApplication.instance() or QApplication([])
    qa.setStyleSheet(T.QSS)
    qa.setFont(T.body(15))
    s = dict(model.DEFAULTS)
    s.update({"deg_per_count_x": 0.03, "deg_per_count_y": 0.03, "hip_x": 5, "hip_y": 5, "ads": 16, "dpi": 1200})
    w = A.MainWindow(model.Data(), s)
    w.show()
    bad = []
    for side, op in (("attack", "Hibana"), ("defense", "Thunderbird"), ("attack", "Blackbeard")):
        w.side, w.op = side, op
        for size in ((1360, 860), (w.minimumSizeHint().width(), w.minimumSizeHint().height())):
            w.resize(*size)
            for page in range(3):
                w.go(page)
                w._tick()
                for _ in range(3):
                    qa.processEvents()
                for l in w.stack.currentWidget().findChildren(QLabel):
                    if l.isVisible() and l.text() and l.height() + 1 < l.minimumSizeHint().height():
                        bad.append((op, size, page, l.text()[:40], l.height(), l.minimumSizeHint().height()))
    w.engine.stop()
    assert w.minimumSizeHint().width() <= 1360 and w.minimumSizeHint().height() <= 860, w.minimumSizeHint()
    assert not bad, bad[:8]
    print("ok nothing squashed; smallest window", w.minimumSizeHint().width(), "x", w.minimumSizeHint().height())


def test_popup_never_takes_focus():
    """The in-game popup must never become the window in front (Siege would lose focus and the counter would pause)."""
    from PySide6.QtCore import Qt
    from counter.overlay import Toast
    qa = QApplication.instance() or QApplication([])
    t = Toast()
    f = t.windowFlags()
    assert f & Qt.WindowType.WindowDoesNotAcceptFocus and f & Qt.WindowType.WindowTransparentForInput and f & Qt.WindowType.Tool
    assert t.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    t.show_msg("M4", "Pull down 106%")
    qa.processEvents()
    assert t.isVisible()          # (the offscreen test platform focuses every window it shows, so focus itself can
                                  #  only be judged on the real screen; the flags above are what Windows goes by)
    t.hide()
    print("ok popup flags")


if __name__ == "__main__":
    test_click_through()
    test_nothing_squashed()
    test_popup_never_takes_focus()
