"""
Impedance Test Panel
  - Multiplexer: Arduino + MCP23017 (0x20) + 2 x ADG1606 (serial, sketch mux_test/mux_test.ino)
  - AD5933:      EVAL-AD5933EBZ over its own USB (ADI driver, via ad5933_bridge.py in 32-bit Python)

Run:  baslat.bat   (or: python mux_app.py)
Needs: Python 3 64-bit + PySide6 + pyserial, arduino-cli (for Verify/Upload),
       a 32-bit Python for the AD5933 bridge (uv python install cpython-3.12-windows-x86-none)
"""

import sys

from PySide6.QtWidgets import QApplication

# the app is split into modules; these re-exports keep `import mux_app` working
from config import *          # noqa: F401,F403
from calibration import *     # noqa: F401,F403
from hardware import *        # noqa: F401,F403
from widgets import *         # noqa: F401,F403
from main_window import Main  # noqa: F401
from widgets import QSS, WheelGuard


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    guard = WheelGuard(app)
    app.installEventFilter(guard)
    w = Main()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
