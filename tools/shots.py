"""Renders every screen of the app to PNG files (offscreen, nothing appears on screen, settings are not saved).
   python tools/shots.py <out dir> [operator] [side]"""
import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from counter import model, theme as T
model.save_settings = lambda s: None
from counter import app as A
A.save_settings = lambda s: None

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
op = sys.argv[2] if len(sys.argv) > 2 else "Hibana"
side = sys.argv[3] if len(sys.argv) > 3 else "attack"
qa = QApplication([])
qa.setStyleSheet(T.QSS)
qa.setFont(T.body(15))
s = dict(model.DEFAULTS)
s.update({"side": side, "operator": op, "deg_per_count_x": 0.00458, "deg_per_count_y": 0.00458, "hip_x": 5, "hip_y": 5,
          "ads": 16, "dpi": 800, "res": "1920 x 1080"})
w = A.MainWindow(model.Data(), s)
w.show()
qa.processEvents()
for i, name in enumerate(("1_operators", "2_loadout", "3_ready")):
    w.go(i)
    w._tick()
    qa.processEvents(); qa.processEvents(); qa.processEvents()
    w.grab().save(str(out / f"{name}_{side}_{op}.png"))
d = A.SettingsDialog(w)
d.show(); qa.processEvents()
d.grab().save(str(out / "4_settings.png"))
from counter.help import HowToTune
h = HowToTune(w)
h.show(); qa.processEvents()
h.grab().save(str(out / "5_help.png"))
w.engine.stop()
print("saved to", out)
