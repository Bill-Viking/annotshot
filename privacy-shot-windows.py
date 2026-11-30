"""Real render of Settings -> Capture for the privacy page (s51).

Runs the source copy with a PRIVATE, empty settings file (factory defaults), forces the
Light colour scheme in this process only, opens the real Settings dialog on its Capture tab
and saves the dialog's own widget render (QWidget.grab) as a PNG. Nothing is drawn by hand.

ASSUMES: annotshot.mainwindow / theme / capture are the only modules that open QSettings
(the same assumption as keycheck_launch.py).

Start from the repo root (paths by ENVIRONMENT, never on the start line):
  PRIVACY_INI=<empty or missing .ini>  PRIVACY_OUT=<png path>
  <venv python> -c "import runpy; runpy.run_path('docs/briefs/tools/privacy_shot.py', run_name='__main__')"
It prints one line, OK <path> <width>x<height> or STOP <reason>, and quits by itself.
"""
import importlib, os, sys
sys.path.insert(0, os.getcwd())
ini, out = os.environ["PRIVACY_INI"], os.environ["PRIVACY_OUT"]
sys.argv = ["Annotshot"]
from PySide6.QtCore import QSettings, QTimer, Qt
for name in ("annotshot.mainwindow", "annotshot.theme", "annotshot.capture"):
    m = importlib.import_module(name)
    m.QSettings = lambda *a, **k: QSettings(ini, QSettings.IniFormat)
from PySide6.QtWidgets import QApplication
from annotshot.app import main
from annotshot.mainwindow import MainWindow
from annotshot.settings_dialog import SettingsDialog
box = {}


def done(line):
    print(line, flush=True)
    os._exit(0 if line.startswith("OK") else 1)


def shoot():
    try:
        d = box["d"]
        img = d.grab()
        if not img.save(out, "PNG"):
            done(f"STOP could not write {out}")
        c = d.tabs.currentWidget()
        done(f"OK {out} {img.width()}x{img.height()} tab={d.tabs.tabText(d.tabs.currentIndex())} "
             f"copy={d.quick_copy.isChecked()} captures_to_keep={d.keep_recent.text()} note={d.count_control.note.text()!r}")
    except Exception as e:  # report, never hang
        done(f"STOP {type(e).__name__}: {e}")


def open_settings():
    try:
        ws = [x for x in QApplication.topLevelWidgets() if isinstance(x, MainWindow)]
        if not ws:
            done("STOP no main window")
        w = next((x for x in ws if x.isVisible()), ws[0])
        d = SettingsDialog(w)
        d.tabs.setCurrentIndex(1)
        d.show(); d.raise_(); d.activateWindow()
        box["d"] = d
        QTimer.singleShot(1500, shoot)
    except Exception as e:
        done(f"STOP {type(e).__name__}: {e}")


def arm():
    QApplication.styleHints().setColorScheme(Qt.ColorScheme.Light)
    QTimer.singleShot(2500, open_settings)
    QTimer.singleShot(60000, lambda: done("STOP timed out after 60 s"))


QTimer.singleShot(0, arm)
raise SystemExit(main([sys.argv[0]]))
