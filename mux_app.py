"""
Impedance Test Panel
  - Multiplexer: Arduino + MCP23017 (0x20) + 2 x ADG1606 (serial, sketch mux_test/mux_test.ino)
  - AD5933:      EVAL-AD5933EBZ over its own USB (ADI driver, via ad5933_bridge.py in 32-bit Python)

Run:  baslat.bat   (or: python mux_app.py)
Needs: Python 3 64-bit + PySide6 + pyserial, arduino-cli (for Verify/Upload),
       a 32-bit Python for the AD5933 bridge (uv python install cpython-3.12-windows-x86-none)
"""

import csv
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from PySide6.QtCore import Qt, QObject, Signal, QTimer, QPointF, QMargins, QEvent
from PySide6.QtGui import QFont, QColor, QPen, QPainter, QTextCursor, QLinearGradient, QPainterPath, QBrush
from PySide6.QtWidgets import (
    QAbstractSpinBox, QAbstractScrollArea, QTabBar,
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QComboBox, QLineEdit,
    QSpinBox, QCheckBox, QRadioButton, QInputDialog, QButtonGroup, QHBoxLayout, QVBoxLayout, QGridLayout,
    QTabWidget, QPlainTextEdit, QScrollArea, QProgressBar, QTableWidget, QTableWidgetItem,
    QFileDialog, QMessageBox, QSplitter, QSizePolicy, QHeaderView, QFormLayout,
)
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis

import serial
import serial.tools.list_ports

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SKETCH_DIR = os.path.join(APP_DIR, "mux_test")
SKETCH_FILE = os.path.join(SKETCH_DIR, "mux_test.ino")
BRIDGE = os.path.join(APP_DIR, "ad5933_bridge.py")
SETTINGS_FILE = os.path.join(APP_DIR, "default_settings.json")
BAUD = 115200
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

BOARDS = {
    "Arduino Uno": "arduino:avr:uno",
    "Arduino Nano": "arduino:avr:nano",
    "Arduino Nano (Old Bootloader)": "arduino:avr:nano:cpu=atmega328old",
    "Arduino Mega 2560": "arduino:avr:mega",
}

# must match MUXA_BITS / MUXB_BITS in mux_test.ino : { EN, A0, A1, A2, A3 }
MUX = {"A": {"bits": [7, 6, 5, 4, 3], "port": "GPA"},
       "B": {"bits": [0, 1, 2, 4, 5], "port": "GPB"}}   # A2 -> GPB4, A3 -> GPB5 (rewired)
SIG_NAMES = ["EN", "A0", "A1", "A2", "A3"]
# ADG1606 TSSOP-28 control pins (verify against the datasheet for your package)
ADG_PINS = {"EN": 18, "A0": 17, "A1": 16, "A2": 15, "A3": 14, "D": 28}
S_PIN = [0, 19, 20, 21, 22, 23, 24, 25, 26, 11, 10, 9, 8, 7, 6, 5, 4]   # ADG1606 package pins
MUX_RE = re.compile(r"MUX ([AB]) -> (?:S(\d+)|OFF)")


def s_to_e(s):
    """Mux source -> electrode (same map for both muxes): S1..S8 = E1..E8, S9 = E16 ... S16 = E9."""
    return s if s <= 8 else 25 - s


e_to_s = s_to_e            # the map is its own inverse
SHORTCAL_DIR = os.path.join(APP_DIR, "shortcal")
HW_TAGS = ["breadboard", "pcb_v1"]
# AD5933 settings a zero table depends on; if any differs the table is invalid
SC_KEYS = ["start", "delta", "points", "settle", "settle_mult", "mclk", "ext_clock", "range", "pga"]

AD_REGS = {0x80: "Control (hi)", 0x81: "Control (lo)", 0x82: "Start freq [23:16]", 0x83: "Start freq [15:8]",
           0x84: "Start freq [7:0]", 0x85: "Freq inc [23:16]", 0x86: "Freq inc [15:8]", 0x87: "Freq inc [7:0]",
           0x88: "Num inc [8]", 0x89: "Num inc [7:0]", 0x8A: "Settling (hi)", 0x8B: "Settling (lo)",
           0x8F: "Status", 0x92: "Temp (hi)", 0x93: "Temp (lo)", 0x94: "Real (hi)", 0x95: "Real (lo)",
           0x96: "Imag (hi)", 0x97: "Imag (lo)"}
CAL_TYPES = ["Resistor only (R1)", "Capacitor only (C1)", "R1 in series with C1 (R1 + C1)",
             "R1 in parallel with C1 (R1 || C1)", "Complex circuit (R1 || C1) + R2"]
RANGES = ["Range 1 · 2 V p-p", "Range 2 · 1 V p-p", "Range 3 · 0.4 V p-p", "Range 4 · 0.2 V p-p"]

BLUE, GREEN, RED, ORANGE, GREY = "#0071e3", "#34c759", "#ff3b30", "#ff9500", "#8e8e93"

QSS = """
* { font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 10pt; color: #1d1d1f; }
QMainWindow, #page { background: #e9ebf0; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
#card { background: transparent; border: none; }
#cardTitle { font-size: 12pt; font-weight: 600; }
#cardSub, #hint { color: #6e6e73; }
#bigTitle { font-size: 19pt; font-weight: 700; }
QPushButton { background: #ffffff; border: 1px solid #d2d2d7; border-radius: 8px; padding: 6px 14px; }
QPushButton:hover { background: #f2f2f5; }
QPushButton:pressed { background: #e8e8ed; }
QPushButton:disabled { color: #b0b0b5; border-color: #e5e5ea; }
QPushButton#primary { background: #0071e3; color: white; border: none; font-weight: 600; }
QPushButton#primary:hover { background: #0077ed; }
QPushButton#primary:disabled { background: #a8cdf5; }
QPushButton#danger { color: #d70015; }
QPushButton#flat { border: none; background: transparent; color: #0071e3; padding: 4px 6px; }
QComboBox, QLineEdit, QSpinBox { background: #ffffff; border: 1px solid #d2d2d7; border-radius: 8px;
    padding: 5px 8px; min-height: 18px; selection-background-color: #0071e3; }
QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border: 1px solid #0071e3; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { border: 1px solid #d2d2d7; border-radius: 8px; background: white;
    selection-background-color: #0071e3; selection-color: white; padding: 4px; }
QLineEdit:disabled { background: #f5f5f7; color: #8e8e93; }
QTabWidget::pane { border: none; }
QTabBar { qproperty-drawBase: 0; }
QTabBar::tab { background: #dde0e8; color: #1d1d1f; padding: 7px 22px; margin: 0; border: none; font-weight: 600; }
QTabBar::tab:first { border-top-left-radius: 9px; border-bottom-left-radius: 9px; }
QTabBar::tab:last { border-top-right-radius: 9px; border-bottom-right-radius: 9px; }
QTabBar::tab:selected { background: #ffffff; color: #0071e3; }
#mainTabs > QTabBar::tab { padding: 8px 34px; font-size: 10.5pt; }
QProgressBar { background: #e8e8ed; border: none; border-radius: 4px; height: 8px; text-align: center; font-size: 1px; }
QProgressBar::chunk { background: #0071e3; border-radius: 4px; }
QPlainTextEdit#console { background: #1c1c1e; color: #e5e5ea; border: none; border-radius: 12px; padding: 8px;
    font-family: Consolas, "Cascadia Mono"; font-size: 9.5pt; }
QTableWidget { background: white; border: none; gridline-color: #f0f0f3; font-size: 9pt; }
QHeaderView::section { background: #f5f5f7; border: none; padding: 5px; font-weight: 600; color: #6e6e73; }
QCheckBox, QRadioButton { spacing: 6px; }
QSpinBox { padding-right: 20px; }
QSpinBox::up-button, QSpinBox::down-button { width: 18px; border: none; background: transparent; }
QSpinBox::up-arrow { image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-bottom: 5px solid #6e6e73; width: 0; height: 0; }
QSpinBox::down-arrow { image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid #6e6e73; width: 0; height: 0; }
QSplitter::handle { background: transparent; }
"""


# ======================================================================= helpers
def port_value(bits, ch):
    if ch < 1 or ch > 16:
        return 0
    v = 1 << bits[0]
    for i in range(4):
        if (ch - 1) & (1 << i):
            v |= 1 << bits[i + 1]
    return v


from deps import find_arduino_cli, find_python32, find_uv   # shared with the start-up checker


def num(text):
    """Parse '200E3', '15e-12', '16 000 000', '30k'."""
    t = text.strip().replace(" ", "").replace(",", ".")
    mult = {"k": 1e3, "M": 1e6, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12}
    if t and t[-1] in mult and not t[-1].isdigit():
        return float(t[:-1]) * mult[t[-1]]
    return float(t)


def fmt_ohm(v):
    if v is None or not math.isfinite(v):
        return "—"
    for s, d in (("MΩ", 1e6), ("kΩ", 1e3)):
        if abs(v) >= d:
            return f"{v / d:.4g} {s}"
    return f"{v:.4g} Ω"


def wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


def interp(xs, ys, x):
    if not xs:
        return 0.0
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            t = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return ys[-1]


def median(v):
    s = sorted(v)
    h = len(s) // 2
    return s[h] if len(s) % 2 else (s[h - 1] + s[h]) / 2


def robust_mean(runs, reject=True):
    """runs: R sweeps x F complex values -> (mean, std, rejected sweep indices).
    Whole sweeps that deviate far from the median curve (contact glitch, mux settling) are dropped."""
    R, F = len(runs), len(runs[0])
    rejected = []
    if reject and R >= 3:
        med = [complex(median([r[i].real for r in runs]), median([r[i].imag for r in runs])) for i in range(F)]
        dev = [math.sqrt(sum(abs(r[i] - med[i]) ** 2 for i in range(F)) / F) for r in runs]
        thr = 4 * median(dev)
        order = sorted(range(R), key=lambda k: dev[k])
        keep = [k for k in order if dev[k] <= thr] if thr > 0 else order
        keep = keep if len(keep) >= R // 2 + 1 else order[:R // 2 + 1]
        rejected = sorted(set(range(R)) - set(keep))
        runs = [runs[k] for k in sorted(keep)]
    n = len(runs)
    mean = [sum(r[i] for r in runs) / n for i in range(F)]
    std = [math.sqrt(sum(abs(r[i] - mean[i]) ** 2 for r in runs) / (n - 1)) if n > 1 else 0.0 for i in range(F)]
    return mean, std, rejected


def polyfit(x, y, deg):
    """Least-squares polynomial (x should be scaled to about -1..1) -> coefficients c0..c_deg."""
    m = deg + 1
    a = [[sum(xi ** (r + c) for xi in x) for c in range(m)] + [sum(yi * xi ** r for xi, yi in zip(x, y))]
         for r in range(m)]
    for c in range(m):                                   # Gauss-Jordan with partial pivoting
        p = max(range(c, m), key=lambda r: abs(a[r][c]))
        a[c], a[p] = a[p], a[c]
        if abs(a[c][c]) < 1e-15:
            return [sum(y) / len(y)] + [0.0] * deg
        for r in range(m):
            if r != c:
                k = a[r][c] / a[c][c]
                a[r] = [u - k * v for u, v in zip(a[r], a[c])]
    return [a[r][m] / a[r][r] for r in range(m)]


def polyval(c, x):
    return sum(ci * x ** i for i, ci in enumerate(c))


def smooth_shortcal(fs, el, deg=2):
    """Noise reduction for a ShortCal table, in place.
    Z0_k(f) = P_k(f) + C(f): P_k = low-order polynomial per electrode (on-resistance + wiring change slowly
    with frequency), C(f) = the frequency pattern every electrode shares (system phase/gain ripple — it is
    repeatable and also present in every measurement, so it must stay in the table). An electrode whose own
    residual is clearly above its noise keeps its raw curve. -> estimated correction noise (before, after) in ohm."""
    F, keys = len(fs), list(el)
    for e in el.values():
        e["re_raw"], e["im_raw"], e["smoothed"] = list(e["re"]), list(e["im"]), False
    if F < 8 or not keys:
        return None
    mid, half = (fs[0] + fs[-1]) / 2, (fs[-1] - fs[0]) / 2 or 1.0
    x = [(f - mid) / half for f in fs]
    fit, res = {}, {}
    for k in keys:
        for c in ("re", "im"):
            p = polyfit(x, el[k][c + "_raw"], deg)
            fit[k, c] = [polyval(p, xi) for xi in x]
            res[k, c] = [y - v for y, v in zip(el[k][c + "_raw"], fit[k, c])]
    common = {c: [sum(res[k, c][i] for k in keys) / len(keys) for i in range(F)] for c in ("re", "im")}
    before, after = [], []
    for k in keys:
        e = el[k]
        n = max(1, e.get("n_used", 1))
        se = math.sqrt(sum(s * s for s in e["std"]) / F / n)            # noise of the raw mean (complex)
        sm = {c: [fit[k, c][i] + common[c][i] for i in range(F)] for c in ("re", "im")}
        own = math.sqrt(sum((e["re_raw"][i] - sm["re"][i]) ** 2 + (e["im_raw"][i] - sm["im"][i]) ** 2
                            for i in range(F)) / F)
        e["resid"] = own
        if n > 1 and own > 2 * se + 1e-4:                                  # real structure -> keep raw
            continue
        e["re"], e["im"], e["smoothed"] = sm["re"], sm["im"], True
        before.append(se)
        after.append(se * math.sqrt((deg + 1) / F + 1 / len(keys)))
    if not before:
        return None
    return sum(before) / len(before), sum(after) / len(after)


GLASS_PAD = 5          # room around a card for its soft shadow


class GlassFrame(QFrame):
    """Card with a light 'liquid glass' look: soft shadow, frosted white fill with a sheen on top,
    a bright inner rim and a hairline outer edge."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setAttribute(Qt.WA_StyledBackground, False)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(GLASS_PAD, GLASS_PAD - 1, -GLASS_PAD, -GLASS_PAD - 1)
        rad = 16.0
        p.setPen(Qt.NoPen)
        for i in range(GLASS_PAD, 0, -1):                       # soft shadow, slightly below the card
            a = int(16 * (1 - i / (GLASS_PAD + 1)) ** 2) + 2
            p.setBrush(QColor(20, 30, 60, a))
            p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), rad + i, rad + i)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())        # frosted fill
        g.setColorAt(0.0, QColor(255, 255, 255, 250))
        g.setColorAt(0.45, QColor(252, 253, 255, 238))
        g.setColorAt(1.0, QColor(246, 248, 252, 236))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor(15, 25, 50, 34), 1))                # hairline outer edge
        p.drawRoundedRect(r, rad, rad)
        inner = r.adjusted(1, 1, -1, -1)                          # bright rim, strongest at the top
        rim = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        rim.setColorAt(0.0, QColor(255, 255, 255, 255))
        rim.setColorAt(0.25, QColor(255, 255, 255, 120))
        rim.setColorAt(1.0, QColor(255, 255, 255, 60))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QBrush(rim), 1.2))
        p.drawRoundedRect(inner, rad - 1, rad - 1)
        p.end()


def card(title=None, sub=None):
    f = GlassFrame()
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16 + GLASS_PAD, 14 + GLASS_PAD, 16 + GLASS_PAD, 14 + GLASS_PAD)
    lay.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("cardTitle")
        lay.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("cardSub")
        s.setWordWrap(True)
        lay.addWidget(s)
    return f, lay


def button(text, kind=None, cb=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if cb:
        b.clicked.connect(cb)
    return b


def row(*widgets, stretch=True, spacing=8):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    for x in widgets:
        if x is None:
            h.addStretch(1)
        elif isinstance(x, int):
            h.addSpacing(x)
        else:
            h.addWidget(x)
    if stretch and None not in widgets:
        h.addStretch(1)
    return w


class Dot(QLabel):
    """Small status indicator: coloured dot + text."""

    def set(self, text, color):
        self.setText(f'<span style="color:{color}; font-size:13pt;">●</span>&nbsp;<b>{text}</b>')


class Pill(QLabel):
    def __init__(self, name, pin):
        super().__init__(f"{name}\n{pin}")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(48)
        self.set(False)

    def set(self, on):
        bg, fg = (GREEN, "white") if on else ("#e8e8ed", "#6e6e73")
        self.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:9px; padding:6px 4px;"
                           f"font-family: Consolas; font-weight:600; font-size:9pt;")


class WheelGuard(QObject):
    """Mouse wheel over a dropdown / number box / tab bar scrolls the page instead of changing
    the value. A dropdown or number box only reacts to the wheel after you click into it."""

    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Wheel or not isinstance(obj, QWidget):
            return False
        target = obj
        if isinstance(obj.parentWidget(), QAbstractSpinBox):      # the line edit inside a spin box
            target = obj.parentWidget()
        if isinstance(target, QTabBar) or (isinstance(target, (QComboBox, QAbstractSpinBox))
                                           and not target.hasFocus()):
            p = target.parentWidget()
            while p is not None and not isinstance(p, QAbstractScrollArea):
                p = p.parentWidget()
            if p is not None:
                QApplication.sendEvent(p.viewport(), ev)
            return True
        return False


# ======================================================================= background I/O
class SerialLink(QObject):
    line = Signal(str)
    lost = Signal(str)

    def __init__(self):
        super().__init__()
        self.ser = None

    def open(self, port):
        self.ser = serial.Serial(port, BAUD, timeout=0.1)
        threading.Thread(target=self._loop, args=(self.ser,), daemon=True).start()

    def close(self):
        s, self.ser = self.ser, None
        if s:
            try:
                s.close()
            except Exception:
                pass

    def write(self, text):
        self.ser.write((text + "\n").encode())

    def _loop(self, s):
        buf = b""
        while self.ser is s:
            try:
                data = s.read(256)
            except Exception as ex:
                if self.ser is s:
                    self.lost.emit(str(ex))
                return
            buf += data
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                ln = ln.decode("utf-8", "replace").strip("\r")
                if ln.strip():
                    self.line.emit(ln)


class Runner(QObject):
    """Runs a command in a thread and streams its output."""
    out = Signal(str)
    done = Signal(int, object)

    def run(self, args, tag=None):
        def work():
            self.out.emit("$ " + " ".join(f'"{a}"' if " " in a else a for a in args))
            try:
                p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                for raw in p.stdout:
                    s = raw.decode("utf-8", "replace").rstrip()
                    if s:
                        self.out.emit(s)
                rc = p.wait()
            except Exception as ex:
                self.out.emit(f"Could not run: {ex}")
                rc = -1
            self.done.emit(rc, tag)
        threading.Thread(target=work, daemon=True).start()


class BridgeClient(QObject):
    """Starts ad5933_bridge.py in 32-bit Python and exchanges JSON lines with it."""
    message = Signal(dict)
    died = Signal(str)

    def __init__(self):
        super().__init__()
        self.p = None
        self.next_id = 1
        self.cbs = {}
        self.message.connect(self._dispatch)

    def running(self):
        return self.p is not None and self.p.poll() is None

    def start(self, python32):
        self.p = subprocess.Popen([python32, "-u", BRIDGE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=NO_WINDOW, text=True,
                                  encoding="utf-8", bufsize=1)
        threading.Thread(target=self._read, args=(self.p,), daemon=True).start()

    def stop(self):
        if self.p:
            try:
                self.p.stdin.close()
                self.p.wait(2)
            except Exception:
                self.p.kill()
            self.p = None

    def call(self, cmd, cb=None, stream=False, **kw):
        if not self.running():
            raise RuntimeError("AD5933 bridge is not running")
        rid = self.next_id
        self.next_id += 1
        self.cbs[rid] = (cb, stream)
        self.p.stdin.write(json.dumps(dict(kw, id=rid, cmd=cmd)) + "\n")
        self.p.stdin.flush()
        return rid

    def _read(self, p):
        for ln in p.stdout:
            try:
                self.message.emit(json.loads(ln))
            except ValueError:
                pass
        err = ""
        try:
            err = p.stderr.read()[-800:]
        except Exception:
            pass
        if self.p is p:
            self.died.emit(err.strip())

    def _dispatch(self, msg):
        rid = msg.get("id")
        if rid not in self.cbs:
            return
        cb, stream = self.cbs[rid]
        finished = (not stream and "ok" in msg) or msg.get("done") or msg.get("ok") is False
        if finished:
            del self.cbs[rid]
        if cb:
            cb(msg)


# ======================================================================= Multiplexer UI
class MuxCard(GlassFrame):
    def __init__(self, name, win):
        super().__init__()
        self.name, self.win = name, win
        cfg = MUX[name]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16 + GLASS_PAD, 14 + GLASS_PAD, 16 + GLASS_PAD, 14 + GLASS_PAD)
        lay.setSpacing(10)

        head = QLabel(f"Multiplexer {name}")
        head.setObjectName("cardTitle")
        sub = QLabel(f"ADG1606 · MCP23017 port {name}")
        sub.setObjectName("cardSub")
        self.state = QLabel()
        lay.addWidget(row(head, None, self.state))
        lay.addWidget(sub)

        self.combo = QComboBox()
        self.combo.addItem("Off  (EN low)", 0)
        for ch in range(1, 17):
            self.combo.addItem(f"S{ch}  ·  E{s_to_e(ch)}  ·  ADG1606 pin {S_PIN[ch]}", ch)
        self.combo.setMinimumWidth(180)
        self.combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.combo.activated.connect(lambda i: win.mux_select(name, self.combo.itemData(i)))
        lay.addWidget(row(QLabel("Channel"), self.combo,
                          button("‹", cb=lambda: win.mux_step(name, -1)),
                          button("›", cb=lambda: win.mux_step(name, +1))))
        lay.addWidget(row(button("Turn off", "danger", lambda: win.mux_select(name, 0)),
                          button("Scan S1 → S16", cb=lambda: win.send(f"scan {name.lower()}"))))

        pills = QWidget()
        g = QHBoxLayout(pills)
        g.setContentsMargins(0, 4, 0, 0)
        g.setSpacing(6)
        self.pills = []
        for i, s in enumerate(SIG_NAMES):
            p = Pill(s, f"{cfg['port']}{cfg['bits'][i]}")
            g.addWidget(p)
            self.pills.append(p)
        lay.addWidget(pills)
        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.info)
        self.show_state(0)

    def show_state(self, ch):
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(ch)
        self.combo.blockSignals(False)
        bits = MUX[self.name]["bits"]
        val = port_value(bits, ch)
        for i, p in enumerate(self.pills):
            p.set(bool(val & (1 << bits[i])))
        port = MUX[self.name]["port"]
        if ch == 0:
            self.state.setText(f'<span style="color:{GREY}">●</span> <b>Off</b>')
            self.info.setText(f"{port} = <span style='font-family:Consolas'>{val:08b}</span> (0x{val:02X}) · all switches open (OL)")
        else:
            self.state.setText(f'<span style="color:{GREEN}">●</span> <b>S{ch}</b> · E{s_to_e(ch)}')
            self.info.setText(f"A3..A0 = <span style='font-family:Consolas'>{ch - 1:04b}</span> · {port} = <span style='font-family:Consolas'>{val:08b}</span> (0x{val:02X})<br>"
                              f"Measure D (pin 28) ↔ S{ch} (pin {S_PIN[ch]}): ≈ 5–15 Ω, other S = OL")


# ======================================================================= main window
class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Impedance Test Panel — MCP23017 · ADG1606 · AD5933")
        self.resize(1360, 900)

        self.link = SerialLink()
        self.link.line.connect(self.on_serial_line)
        self.link.lost.connect(self.on_serial_lost)
        self.runner = Runner()
        self.runner.out.connect(lambda s: self.log(s, "build"))
        self.runner.done.connect(self.on_runner_done)
        self.bridge = BridgeClient()
        self.bridge.died.connect(self.on_bridge_died)

        self.busy_build = False
        self.scanning = False
        self.ch = {"A": 0, "B": 0}
        self.ad_connected = False
        self.sweep_rid = None
        self.sweep_kind = None
        self.sweep_params = None
        self.points = []          # measurement rows
        self.cal = None           # calibration data
        self.tare = None          # zero / tare baseline (complex Z per frequency)
        self.tare_pending = False
        self.short = None         # ShortCal zero table (per electrode complex Z0(f))
        self.sc_run = None        # ShortCal run in progress
        self.sweep_elec = (0, 0)  # electrodes on MUX A / MUX B when the sweep started
        self.verify_pending = None
        self.at_run = None        # All Test run in progress
        self.at_last_dir = None
        self.status_flag = None   # result of the last "status" command: ok / fail / mismatch
        self.wt_run = None        # Wiring Test (address-line matrix) in progress
        self.pt_lines = None      # collected "PT ..." lines of a running MCP pin test
        self.mux_err = 0          # counts mux write failures reported by the Arduino
        self.cli = None

        central = QWidget()
        central.setObjectName("page")
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)

        top = QHBoxLayout()
        t = QLabel("Impedance Test Panel")
        t.setObjectName("bigTitle")
        top.addWidget(t)
        top.addStretch(1)
        self.top_mux = Dot()
        self.top_ad = Dot()
        top.addWidget(self.top_mux)
        top.addSpacing(16)
        top.addWidget(self.top_ad)
        top.addSpacing(20)
        top.addWidget(button("Save as default", cb=self.save_defaults))
        top.addWidget(button("Restore factory settings", "flat", self.restore_factory))
        v.addLayout(top)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.addTab(self.build_mux_page(), "Multiplexer")
        self.tabs.addTab(self.build_ad_page(), "AD5933 Impedance")
        self.tabs.addTab(self.build_alltest_page(), "All Test")
        self.tabs.addTab(self.build_wiring_page(), "Wiring Test")
        self.tabs.currentChanged.connect(lambda *_: self.at_refresh())

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tabs)
        split.addWidget(self.build_console())
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([680, 190])
        v.addWidget(split, 1)

        self.refresh_ports()
        self.update_cli()
        self.update_top()
        self.update_cal_fields()

        # mouse wheel must scroll the page, not change an input the cursor happens to pass over
        for wdg in self.findChildren(QComboBox) + self.findChildren(QAbstractSpinBox):
            wdg.setFocusPolicy(Qt.StrongFocus)

        self.factory = self.get_settings()
        self.load_defaults()
        self.at_refresh()

    # ------------------------------------------------------------------ pages
    def scroll(self, inner):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(inner)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return sa

    def build_mux_page(self):
        page = QWidget()
        page.setObjectName("page")
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 10, 0, 0)
        grid.setSpacing(6)

        # Arduino connection
        c, l = card("Arduino", "Serial link to the Arduino running mux_test.ino (115200 baud)")
        self.port_cb = QComboBox()
        self.port_cb.setMinimumWidth(170)
        self.port_cb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.conn_btn = button("Connect", "primary", self.toggle_serial)
        l.addWidget(row(QLabel("Port"), self.port_cb, button("↻", cb=self.refresh_ports), self.conn_btn))
        self.ser_dot = Dot()
        self.mcp_dot = Dot()
        self.mcp_dot.setMinimumWidth(240)
        self.ser_dot.setMinimumWidth(200)
        l.addWidget(row(self.ser_dot, 20, self.mcp_dot))
        grid.addWidget(c, 0, 0)

        # Firmware
        c, l = card("Sketch", "Verify (compile) and upload mux_test.ino with arduino-cli")
        self.board_cb = QComboBox()
        self.board_cb.addItems(list(BOARDS))
        self.verify_btn = button("Verify", cb=lambda: self.build(False))
        self.upload_btn = button("Upload", "primary", lambda: self.build(True))
        l.addWidget(row(QLabel("Board"), self.board_cb, self.verify_btn, self.upload_btn))
        self.install_btn = button("Install arduino-cli", cb=self.install_cli)
        self.build_lbl = Dot()
        l.addWidget(row(button("Open sketch", "flat", lambda: os.startfile(SKETCH_FILE)), self.install_btn,
                        None, self.build_lbl))
        self.cli_lbl = QLabel()
        self.cli_lbl.setObjectName("hint")
        self.cli_lbl.setWordWrap(True)
        l.addWidget(self.cli_lbl)
        grid.addWidget(c, 0, 1)

        self.mux_cards = {m: MuxCard(m, self) for m in "AB"}
        grid.addWidget(self.mux_cards["A"], 1, 0)
        grid.addWidget(self.mux_cards["B"], 1, 1)

        # actions
        c, l = card("Actions")
        self.delay_sb = QSpinBox()
        self.delay_sb.setRange(100, 60000)
        self.delay_sb.setSingleStep(500)
        self.delay_sb.setValue(3000)
        self.delay_sb.setSuffix(" ms")
        l.addWidget(row(button("All off", "danger", lambda: self.send("off")),
                        button("Scan A → B", cb=lambda: self.send("scan")),
                        button("Stop scan", cb=self.stop_scan), 16,
                        QLabel("Time per channel"), self.delay_sb,
                        button("Set", cb=lambda: self.send(f"delay {self.delay_sb.value()}"))))
        l.addWidget(row(button("Read back pins", cb=lambda: self.send("status")),
                        button("I²C scan", cb=lambda: self.send("i2c")),
                        button("Help", "flat", lambda: self.send("help"))))
        grid.addWidget(c, 2, 0, 1, 2)
        grid.setRowStretch(3, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return self.scroll(page)

    def build_ad_page(self):
        page = QWidget()
        page.setObjectName("page")
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 10, 0, 0)
        h.setSpacing(6)

        left = QWidget()
        left.setObjectName("page")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(6)

        # connection
        c, l = card("EVAL-AD5933EBZ", "USB through the ADI driver. Close the ADI evaluation software first.")
        self.ad_btn = button("Connect", "primary", self.ad_toggle)
        self.sim_cb = QCheckBox("Simulation")
        self.sim_cb.setToolTip("Use a simulated AD5933 (10 kΩ ∥ 10 nF + 1 kΩ) to try the software without hardware")
        self.ad_dot = Dot()
        l.addWidget(row(self.ad_btn, self.sim_cb, None, self.ad_dot))
        self.temp_lbl = QLabel("—")
        self.temp_lbl.setStyleSheet("font-size:15pt; font-weight:600;")
        l.addWidget(row(QLabel("Temperature"), self.temp_lbl, None, button("Measure", cb=self.ad_temp)))
        self.py32_lbl = QLabel()
        self.py32_lbl.setObjectName("hint")
        self.py32_lbl.setWordWrap(True)
        self.py32_btn = button("Install 32-bit Python helper", cb=self.install_py32)
        l.addWidget(self.py32_lbl)
        l.addWidget(self.py32_btn)
        lv.addWidget(c)

        # sweep parameters
        c, l = card("Sweep parameters")
        f = QFormLayout()
        f.setHorizontalSpacing(12)
        f.setVerticalSpacing(8)
        self.e_start = QLineEdit("30000")
        self.e_delta = QLineEdit("2")
        self.sb_points = QSpinBox()
        self.sb_points.setRange(0, 511)
        self.sb_points.setValue(100)
        self.sb_settle = QSpinBox()
        self.sb_settle.setRange(0, 511)
        self.sb_settle.setValue(15)
        self.settle_mult = QComboBox()
        self.settle_mult.addItems(["× 1 (default)", "× 2 (double)", "× 4 (quadruple)"])
        self.e_mclk = QLineEdit("16000000")
        for wdg in (self.e_start, self.e_delta, self.e_mclk, self.sb_points, self.sb_settle):
            wdg.setMaximumWidth(120)
        f.addRow("Start frequency (Hz)", self.e_start)
        f.addRow("Delta frequency (Hz)", self.e_delta)
        f.addRow("Number of increments (9-bit)", self.sb_points)
        f.addRow("Settling time cycles", row(self.sb_settle, self.settle_mult, stretch=False))
        f.addRow("MCLK reference clock (Hz)", self.e_mclk)
        l.addLayout(f)
        self.range_lbl = QLabel()
        self.range_lbl.setObjectName("hint")
        l.addWidget(self.range_lbl)
        for w in (self.e_start, self.e_delta, self.e_mclk):
            w.textChanged.connect(self.update_range_lbl)
        self.sb_points.valueChanged.connect(self.update_range_lbl)
        lv.addWidget(c)

        # excitation
        c, l = card("Excitation & clock")
        self.clk_ext = QRadioButton("External clock")
        self.clk_int = QRadioButton("Internal oscillator")
        self.clk_ext.setChecked(True)
        self.clk_int.toggled.connect(self.on_clock_toggle)
        l.addWidget(row(QLabel("System clock"), self.clk_ext, self.clk_int))
        self.range_cb = QComboBox()
        self.range_cb.addItems(RANGES)
        self.pga_cb = QComboBox()
        self.pga_cb.addItems(["Gain × 1", "Gain × 5"])
        l.addWidget(row(QLabel("Output"), self.range_cb, QLabel("PGA"), self.pga_cb))
        lv.addWidget(c)

        # calibration
        c, l = card("Calibration", "Connect the calibration impedance, then calculate the gain factor.")
        self.cal_type = QComboBox()
        self.cal_type.addItems(CAL_TYPES)
        self.cal_type.currentIndexChanged.connect(self.update_cal_fields)
        l.addWidget(self.cal_type)
        f = QFormLayout()
        f.setHorizontalSpacing(12)
        self.e_r1 = QLineEdit("200E3")
        self.e_c1 = QLineEdit("15E-12")
        self.e_r2 = QLineEdit("200E3")
        for wdg in (self.e_r1, self.e_c1, self.e_r2):
            wdg.setMaximumWidth(140)
        f.addRow("Resistor R1 (Ω)", self.e_r1)
        f.addRow("Capacitor C1 (F)", self.e_c1)
        f.addRow("Resistor R2 (Ω)", self.e_r2)
        l.addLayout(f)
        self.cal_mid = QRadioButton("Mid-point")
        self.cal_multi = QRadioButton("Multi-point")
        self.cal_mid.setChecked(True)
        self.cal_mid.toggled.connect(lambda: self.recompute_all())
        l.addWidget(row(QLabel("Gain factor"), self.cal_mid, self.cal_multi))
        self.cal_btn = button("Calculate gain factor", "primary", lambda: self.start_sweep("cal"))
        l.addWidget(self.cal_btn)
        self.e_gf = QLineEdit("")
        self.e_gf.setPlaceholderText("not calibrated")
        self.e_gf.textEdited.connect(self.on_gf_edited)
        f2 = QFormLayout()
        f2.addRow("Gain factor", self.e_gf)
        l.addLayout(f2)
        self.cal_info = QLabel("No calibration yet.")
        self.cal_info.setObjectName("hint")
        self.cal_info.setWordWrap(True)
        l.addWidget(self.cal_info)
        self.theory_cb = QCheckBox("Show theoretical calibration profile")
        self.theory_cb.toggled.connect(self.redraw)
        self.invert_cb = QCheckBox("Invert phase sign")
        self.invert_cb.setToolTip("Default reports impedance phase (capacitor ≈ −90°). Tick to get the "
                                  "datasheet's raw convention (admittance phase).")
        self.invert_cb.toggled.connect(self.recompute_all)
        l.addWidget(self.theory_cb)
        l.addWidget(self.invert_cb)
        l.addWidget(row(button("Save calibration", "flat", self.save_cal),
                        button("Load calibration", "flat", self.load_cal)))
        lv.addWidget(c)

        # ShortCal: same-electrode short (zero) calibration through both muxes
        c, l = card("ShortCal · electrode short calibration",
                    "MUX A and MUX B select the same electrode k, so only the two mux on-resistances and the "
                    "wiring are measured. Z₀(k) is then removed from every measurement: "
                    "Z = Z_meas − (Z₀(i) + Z₀(j)) / 2. Run after the gain factor calibration; "
                    "needs the Arduino and the AD5933 connected.")
        f = QFormLayout()
        f.setHorizontalSpacing(12)
        self.sc_hw = QComboBox()
        self.sc_hw.setEditable(True)
        self.sc_hw.addItems(HW_TAGS)
        self.e_rfb = QLineEdit("200E3")
        self.sb_elec = QSpinBox()
        self.sb_elec.setRange(1, 16)
        self.sb_elec.setValue(16)
        self.sb_elec.setToolTip("Number of electrodes in use: E1..En are calibrated "
                                "(n ≤ 8 → S1..Sn; E9..E16 sit on S16..S9)")
        self.sb_sc_n = QSpinBox()
        self.sb_sc_n.setRange(1, 100)
        self.sb_sc_n.setValue(10)
        self.sb_sc_wait = QSpinBox()
        self.sb_sc_wait.setRange(0, 10000)
        self.sb_sc_wait.setSingleStep(100)
        self.sb_sc_wait.setValue(300)
        self.sb_sc_wait.setSuffix(" ms")
        self.e_sc_std = QLineEdit("0.2")
        self.e_sc_med = QLineEdit("2")
        for wdg in (self.sc_hw, self.sb_elec, self.e_rfb, self.sb_sc_n, self.sb_sc_wait, self.e_sc_std, self.e_sc_med):
            wdg.setMaximumWidth(140)
        f.addRow("Hardware tag", self.sc_hw)
        f.addRow("Electrodes used", self.sb_elec)
        f.addRow("RFB feedback resistor (Ω)", self.e_rfb)
        f.addRow("Sweeps per electrode (N)", self.sb_sc_n)
        f.addRow("Wait after mux switch", self.sb_sc_wait)
        f.addRow("Flag if std above (Ω)", self.e_sc_std)
        f.addRow("Flag if |Z₀| − median above (Ω)", self.e_sc_med)
        l.addLayout(f)
        self.sc_btn = button("Run ShortCal (E1 → E16)", "primary", self.sc_start)
        l.addWidget(self.sc_btn)
        self.sc_apply_cb = QCheckBox("Apply ShortCal correction to measurements")
        self.sc_apply_cb.setChecked(True)
        self.sc_apply_cb.toggled.connect(lambda: (self.update_sc_ui(), self.recompute_all()))
        l.addWidget(self.sc_apply_cb)
        self.sc_smooth_cb = QCheckBox("Robust average + smooth over frequency (recommended)")
        self.sc_smooth_cb.setChecked(True)
        self.sc_smooth_cb.setToolTip("Drops glitch sweeps (far from the median curve) and fits each electrode with a "
                                     "low-order curve plus the pattern all electrodes share. Lowers the noise the "
                                     "correction adds. Electrodes with real structure keep their raw curve.")
        l.addWidget(self.sc_smooth_cb)
        self.dc_btn = button("Drift check", cb=self.dc_start)
        self.dc_btn.setToolTip("Quick re-measure of one or two electrode shorts (E1 and En) and comparison with the "
                               "table. A common shift (e.g. a breadboard contact in the AD5933 ↔ mux D path) can "
                               "be removed without a full ShortCal.")
        l.addWidget(row(self.dc_btn, QLabel("re-measures E1 (and En) and compares with the table")))
        self.sc_dot = Dot()
        self.sc_dot.setWordWrap(True)
        l.addWidget(self.sc_dot)
        l.addWidget(row(button("Save table", "flat", self.sc_save), button("Load table", "flat", self.sc_load),
                        button("Clear", "flat", self.sc_clear)))
        self.e_verify = QLineEdit("100")
        self.e_verify.setMaximumWidth(90)
        self.verify_btn = button("Verify", cb=self.sc_verify)
        self.verify_btn.setToolTip("Put a known resistor between electrode i (MUX A) and electrode j (MUX B), "
                                   "select them on the Multiplexer tab, then press Verify.")
        l.addWidget(row(QLabel("Check: known resistor (Ω)"), self.e_verify, self.verify_btn))
        self.cal_mid.toggled.connect(lambda *_: self.update_sc_ui())
        for wdg in (self.sc_hw, self.e_rfb, self.e_r1, self.e_c1, self.e_r2, self.e_gf,
                    self.e_start, self.e_delta, self.e_mclk):
            (wdg.currentTextChanged if isinstance(wdg, QComboBox) else wdg.textChanged).connect(
                lambda *_: self.update_sc_ui())
        for wdg in (self.range_cb, self.pga_cb, self.settle_mult):
            wdg.currentIndexChanged.connect(lambda *_: self.update_sc_ui())
        for wdg in (self.sb_points, self.sb_settle, self.sb_elec):
            wdg.valueChanged.connect(lambda *_: self.update_sc_ui())
        self.clk_int.toggled.connect(lambda *_: self.update_sc_ui())
        lv.addWidget(c)

        # device / registers
        c, l = card("Device")
        l.addWidget(row(button("Program device registers", cb=self.ad_program),
                        button("Read registers", cb=self.ad_read_regs)))
        l.addWidget(row(button("Standby", cb=lambda: self.ad_simple("power", mode="standby")),
                        button("Power down", cb=lambda: self.ad_simple("power", mode="powerdown")),
                        button("Reset", "danger", lambda: self.ad_simple("reset"))))
        self.e_reg = QLineEdit("80")
        self.e_reg.setMaximumWidth(60)
        self.e_val = QLineEdit("B0")
        self.e_val.setMaximumWidth(60)
        l.addWidget(row(QLabel("Write reg 0x"), self.e_reg, QLabel("= 0x"), self.e_val,
                        button("Write", cb=self.ad_write_reg)))
        self.reg_view = QLabel("")
        self.reg_view.setStyleSheet("font-family: Consolas; font-size: 9pt; color:#3a3a3c;")
        self.reg_view.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.reg_view)
        lv.addWidget(c)
        lv.addStretch(1)

        ls = self.scroll(left)
        ls.setMinimumWidth(500)
        ls.setMaximumWidth(540)
        h.addWidget(ls)

        # right side: sweep controls + charts
        right = QVBoxLayout()
        right.setSpacing(6)
        c, l = card()
        self.sweep_btn = button("Start sweep", "primary", lambda: self.start_sweep("measure"))
        self.stop_btn = button("Stop", "danger", self.stop_sweep)
        self.stop_btn.setEnabled(False)
        self.cont_cb = QCheckBox("Continuous sweep")
        self.export_btn = button("Export CSV…", cb=self.export_csv)
        self.progress = QProgressBar()
        self.progress.setMaximumHeight(8)
        self.sweep_lbl = QLabel("Ready")
        self.sweep_lbl.setObjectName("hint")
        l.addWidget(row(self.sweep_btn, self.stop_btn, self.cont_cb, None, self.sweep_lbl, self.export_btn))
        l.addWidget(self.progress)
        self.tare_btn = button("Zero (tare)", cb=self.do_tare)
        self.tare_btn.setToolTip("Takes the current reading (last sweep, or a new one) as the zero baseline. "
                                 "Later sweeps show the difference: Z − Z₀ for every frequency (complex).")
        self.tare_clear_btn = button("Clear zero", "flat", self.clear_tare)
        self.tare_lbl = Dot()
        self.sc_apply_top = QCheckBox("Apply ShortCal correction")
        self.sc_apply_top.setToolTip("Same switch as in the ShortCal card. Off = gain factor only (raw impedance).")
        self.sc_apply_top.setChecked(self.sc_apply_cb.isChecked())
        self.sc_apply_top.toggled.connect(self.sc_apply_cb.setChecked)
        self.sc_apply_cb.toggled.connect(self.sc_apply_top.setChecked)
        l.addWidget(row(self.tare_btn, self.tare_clear_btn, 16, self.sc_apply_top, None, self.tare_lbl))
        self.update_tare_ui()
        right.addWidget(c)

        self.charts = QTabWidget()
        self.charts.setDocumentMode(True)
        self.ch_z = self.make_chart("|Z| (Ω)")
        self.ch_ph = self.make_chart("Phase (°)")
        self.ch_raw = self.make_chart("Raw DFT value", series=(("Real", BLUE), ("Imaginary", ORANGE), ("Magnitude", GREEN)))
        self.ch_gf = self.make_chart("Gain factor", series=(("Gain factor", BLUE),))
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Frequency (Hz)", "Real", "Imaginary", "Magnitude", "Raw phase (°)",
                                              "Gain factor", "|Z| (Ω)", "Phase (°)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        for ch, name in ((self.ch_z, "Absolute impedance |Z|"), (self.ch_ph, "Impedance phase Ø"),
                         (self.ch_raw, "Raw real / imaginary"), (self.ch_gf, "Calibration profile")):
            self.charts.addTab(ch["view"], name)
        self.charts.addTab(self.table, "Data")
        self.sc_table = QTableWidget(16, 8)
        self.sc_table.setHorizontalHeaderLabels(["Electrode", "Mux S", "|Z₀| (Ω)", "R₀ (Ω)", "X₀ (Ω)",
                                                 "Max std (Ω)", "Δ median (Ω)", "Status"])
        self.sc_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.sc_table.verticalHeader().setVisible(False)
        self.charts.addTab(self.sc_table, "ShortCal")
        self.update_sc_ui()
        cw, cl = card()
        cl.setContentsMargins(10, 10, 10, 10)
        cl.addWidget(self.charts)
        right.addWidget(cw, 1)
        rw = QWidget()
        rw.setLayout(right)
        h.addWidget(rw, 1)

        self.update_range_lbl()
        self.update_py32()
        return page

    def build_alltest_page(self):
        page = QWidget()
        page.setObjectName("page")
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 10, 0, 0)
        h.setSpacing(6)
        left = QWidget()
        left.setObjectName("page")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(6)

        # 1. connections (same serial link / bridge as the other tabs — nothing is opened twice)
        c, l = card("1 · Connections", "Uses the same Arduino and AD5933 connections as the other tabs. "
                                       "Connecting here or there is the same connection.")
        self.at_ard_btn = button("Connect Arduino", cb=self.toggle_serial)
        self.at_ad_btn = button("Connect AD5933", cb=self.ad_toggle)
        l.addWidget(row(self.at_ard_btn, self.at_ad_btn))
        l.addWidget(button("Check connections", "primary", lambda: self.at_start(check_only=True)))
        self.at_checks = {}
        for key, name in (("serial", "Arduino serial port"), ("mcp", "MCP23017 / mux control (status read-back)"),
                          ("ad", "AD5933 USB"), ("regs", "AD5933 registers (program + read-back, current settings)"),
                          ("gf", "Gain factor"), ("sc", "ShortCal table")):
            d = Dot()
            d.setWordWrap(True)
            self.at_checks[key] = (name, d)
            l.addWidget(d)
        lv.addWidget(c)

        # 2. measurement settings (taken from the AD5933 tab)
        c, l = card("2 · Measurement settings", "Sweep, clock, range and PGA come from the AD5933 tab.")
        self.at_set_lbl = QLabel()
        self.at_set_lbl.setObjectName("hint")
        self.at_set_lbl.setWordWrap(True)
        self.at_set_lbl.setTextFormat(Qt.RichText)
        l.addWidget(self.at_set_lbl)
        self.at_gf = QLineEdit()
        self.at_gf.setPlaceholderText("not calibrated")
        self.at_gf.setMaximumWidth(200)
        self.at_gf.textEdited.connect(lambda t: (self.e_gf.setText(t), self.on_gf_edited(t)))
        self.e_gf.textChanged.connect(lambda t: self.at_gf.text() != t and self.at_gf.setText(t))
        l.addWidget(row(QLabel("Gain factor"), self.at_gf,
                        button("Edit settings", "flat", lambda: self.tabs.setCurrentIndex(1))))
        lv.addWidget(c)

        # 3. electrodes and sequence
        c, l = card("3 · Electrodes & sequence",
                    "Every ordered pair i ≠ j is measured: MUX A = Ei, MUX B = Ej (E1→E2, E1→E3 … and back). "
                    "Both directions should give the same value — the difference is reported.")
        f = QFormLayout()
        f.setHorizontalSpacing(12)
        self.at_elec = QSpinBox()
        self.at_elec.setRange(1, 16)
        self.at_elec.setValue(self.sb_elec.value())
        self.at_elec.valueChanged.connect(self.sb_elec.setValue)
        self.sb_elec.valueChanged.connect(lambda v: (self.at_elec.setValue(v), self.at_refresh()))
        self.at_reps = QSpinBox()
        self.at_reps.setRange(1, 50)
        self.at_reps.setValue(1)
        self.at_reps.valueChanged.connect(lambda *_: self.at_refresh())
        self.at_wait = QSpinBox()
        self.at_wait.setRange(0, 10000)
        self.at_wait.setSingleStep(100)
        self.at_wait.setValue(300)
        self.at_wait.setSuffix(" ms")
        for wdg in (self.at_elec, self.at_reps, self.at_wait):
            wdg.setMaximumWidth(120)
        f.addRow("Electrodes used (shared)", self.at_elec)
        f.addRow("Sweeps per pair (averaged)", self.at_reps)
        f.addRow("Wait after mux switch", self.at_wait)
        l.addLayout(f)
        self.at_sc_cb = QCheckBox("Run ShortCal first (E1..En, settings from the AD5933 tab)")
        self.at_sc_cb.toggled.connect(lambda *_: self.at_refresh())
        l.addWidget(self.at_sc_cb)
        self.at_apply_cb = QCheckBox("Apply ShortCal correction to the pair measurements")
        self.at_apply_cb.setChecked(self.sc_apply_cb.isChecked())
        self.at_apply_cb.toggled.connect(self.sc_apply_cb.setChecked)
        self.sc_apply_cb.toggled.connect(self.at_apply_cb.setChecked)
        l.addWidget(self.at_apply_cb)
        self.at_plan = QLabel()
        self.at_plan.setObjectName("hint")
        self.at_plan.setWordWrap(True)
        l.addWidget(self.at_plan)
        lv.addWidget(c)
        lv.addStretch(1)
        ls = self.scroll(left)
        ls.setMinimumWidth(500)
        ls.setMaximumWidth(540)
        h.addWidget(ls)

        # right: run + results
        right = QVBoxLayout()
        right.setSpacing(6)
        c, l = card()
        self.at_btn = button("Start All Test", "primary", self.at_start)
        self.at_stop_btn = button("Stop", "danger", lambda: self.at_abort("stopped by user"))
        self.at_stop_btn.setEnabled(False)
        self.at_open_btn = button("Open results folder", "flat",
                                  lambda: self.at_last_dir and os.startfile(self.at_last_dir))
        self.at_open_btn.setEnabled(False)
        self.at_status = QLabel("Ready")
        self.at_status.setObjectName("hint")
        l.addWidget(row(self.at_btn, self.at_stop_btn, None, self.at_status, self.at_open_btn))
        self.at_prog = QProgressBar()
        self.at_prog.setMaximumHeight(8)
        l.addWidget(self.at_prog)
        self.at_sum = QLabel("")
        self.at_sum.setWordWrap(True)
        self.at_sum.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.at_sum)
        right.addWidget(c)
        cw, cl = card("|Z| matrix at the middle frequency", "Row = MUX A electrode, column = MUX B electrode (Ω)")
        self.at_matrix = QTableWidget(0, 0)
        self.at_matrix.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        cl.addWidget(self.at_matrix, 1)
        right.addWidget(cw, 1)
        rw = QWidget()
        rw.setLayout(right)
        h.addWidget(rw, 1)
        for name, d in self.at_checks.values():
            d.set(f"{name}: not checked", GREY)
        return page

    # ------------------------------------------------------------------ Wiring Test page
    @staticmethod
    def mcp_pin(port, bit):
        """GPA0..7 = DIP pins 21..28, GPB0..7 = DIP pins 1..8."""
        return (21 if port == "GPA" else 1) + bit

    def wiring_rows(self):
        """[(mux, signal, 'GPA4', mcp DIP pin, ADG1606 pin)] from the current bit tables."""
        out = []
        for m in "AB":
            cfg = MUX[m]
            for sig, bit in zip(SIG_NAMES, cfg["bits"]):
                out.append((m, sig, f"{cfg['port']}{bit}", self.mcp_pin(cfg["port"], bit), ADG_PINS[sig]))
        return out

    def build_wiring_page(self):
        page = QWidget()
        page.setObjectName("page")
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 10, 0, 0)
        h.setSpacing(6)
        left = QWidget()
        left.setObjectName("page")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(6)

        # reference
        c, l = card("Wiring reference", "What every control line must be connected to (from the bit tables in "
                                        "mux_test.ino). MCP23017 = DIP-28 pins, ADG1606 = TSSOP-28 pins — "
                                        "check the ADG1606 numbers against its datasheet for your package.")
        rows = self.wiring_rows()
        t = QTableWidget(len(rows) + 8, 4)
        t.setHorizontalHeaderLabels(["Mux / signal", "MCP23017 pin", "→ ADG1606 pin", "Note"])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.verticalHeader().setVisible(False)
        extra = [("MCP23017 VDD", "pin 9", "—", "3.3 V"), ("MCP23017 VSS", "pin 10", "—", "GND"),
                 ("MCP23017 SCL / SDA", "pin 12 / 13", "—", "level shifter → Arduino A5 / A4"),
                 ("MCP23017 A0 A1 A2", "pin 15 16 17", "—", "GND → address 0x20"),
                 ("MCP23017 RESET", "pin 18", "—", "3.3 V"),
                 ("ADG1606 D", "—", f"pin {ADG_PINS['D']}", "MUX A D → AD5933 VOUT, MUX B D → VIN"),
                 ("ADG1606 S1..S8", "—", "pins 19..26", "electrode nodes E1..E8 (same on both muxes)"),
                 ("ADG1606 S9..S16", "—", "pins 11..4", "electrode nodes E16..E9 (same on both muxes)")]
        for r, (m, sig, gp, dip, adg) in enumerate(rows):
            for col, v in enumerate([f"MUX {m} · {sig}", f"{gp} (pin {dip})", f"pin {adg}",
                                     "1 = switches on" if sig == "EN" else f"address bit {sig[1]}"]):
                t.setItem(r, col, QTableWidgetItem(v))
        for r, vals in enumerate(extra, len(rows)):
            for col, v in enumerate(vals):
                t.setItem(r, col, QTableWidgetItem(v))
        t.setMinimumHeight(30 * (len(rows) + 9))
        l.addWidget(t)
        lv.addWidget(c)

        # live levels
        c, l = card("Live levels", "Select a channel and measure the ADG1606 pins with a multimeter "
                                   "(against GND). They must match this table.")
        self.lv_mux = QComboBox()
        self.lv_mux.addItems(["MUX A", "MUX B"])
        self.lv_ch = QComboBox()
        for ch in range(1, 17):
            self.lv_ch.addItem(f"S{ch}  (E{s_to_e(ch)})", ch)
        self.lv_mux.currentIndexChanged.connect(lambda *_: self.lv_update())
        self.lv_ch.currentIndexChanged.connect(lambda *_: self.lv_update())
        l.addWidget(row(self.lv_mux, self.lv_ch, button("Select on the mux", "primary", self.lv_select)))
        self.lv_lbl = QLabel()
        self.lv_lbl.setTextFormat(Qt.RichText)
        self.lv_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.lv_lbl)
        lv.addWidget(c)

        # MCP pin test
        c, l = card("1 · MCP23017 pin test (Arduino only)",
                    "Checks every MCP23017 pin: pulled low by something, shorted to another line, or unable to "
                    "drive high/low. It cannot see a broken wire after the MCP pin — test 2 finds those.")
        l.addWidget(button("Run MCP pin test", "primary", self.pt_start))
        self.pt_sum = QLabel("Not run yet.")
        self.pt_sum.setWordWrap(True)
        self.pt_sum.setTextFormat(Qt.RichText)
        l.addWidget(self.pt_sum)
        self.pt_table = QTableWidget(16, 4)
        self.pt_table.setHorizontalHeaderLabels(["MCP pin", "Used as", "Result", "Details"])
        self.pt_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.pt_table.horizontalHeader().setStretchLastSection(True)
        self.pt_table.verticalHeader().setVisible(False)
        self.pt_table.setMinimumHeight(30 * 17)
        l.addWidget(self.pt_table)
        lv.addWidget(c)
        lv.addStretch(1)
        ls = self.scroll(left)
        ls.setMinimumWidth(560)
        ls.setMaximumWidth(600)
        h.addWidget(ls)

        # address-line test
        c, l = card("2 · Address-line test (Arduino + AD5933)",
                    "Every combination MUX A = Si, MUX B = Sj (16 × 16) is measured at one frequency. Only the "
                    "diagonal (i = j, same electrode) may show a signal. The pattern tells which address line of "
                    "which mux is wrong, e.g. \"MUX B A2 stuck LOW\": S5–S8 then behave like S1–S4.")
        f = QFormLayout()
        self.wt_freq = QLineEdit("30000")
        self.wt_thr = QLineEdit("auto")
        self.wt_wait = QSpinBox()
        self.wt_wait.setRange(0, 2000)
        self.wt_wait.setValue(30)
        self.wt_wait.setSuffix(" ms")
        for w in (self.wt_freq, self.wt_thr, self.wt_wait):
            w.setMaximumWidth(120)
        f.addRow("Frequency (Hz)", self.wt_freq)
        f.addRow("Signal threshold (raw magnitude)", self.wt_thr)
        f.addRow("Wait after mux switch", self.wt_wait)
        l.addLayout(f)
        self.wt_btn = button("Run address-line test (256 points)", "primary", self.wt_start)
        l.addWidget(row(self.wt_btn, None))
        self.wt_prog = QProgressBar()
        self.wt_prog.setMaximumHeight(8)
        l.addWidget(self.wt_prog)
        self.wt_sum = QLabel("Range, PGA, settling and clock come from the AD5933 tab. No gain factor needed.")
        self.wt_sum.setWordWrap(True)
        self.wt_sum.setTextFormat(Qt.RichText)
        self.wt_sum.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.wt_sum)
        self.wt_table = QTableWidget(16, 16)
        self.wt_table.setHorizontalHeaderLabels([f"B S{j}" for j in range(1, 17)])
        self.wt_table.setVerticalHeaderLabels([f"A S{i}" for i in range(1, 17)])
        self.wt_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.wt_table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
        l.addWidget(self.wt_table, 1)
        h.addWidget(c, 1)
        self.lv_update()
        return page

    def make_chart(self, ytitle, series=(("Measured", BLUE),)):
        chart = QChart()
        chart.setBackgroundRoundness(0)
        chart.setMargins(QMargins(4, 4, 4, 4))
        chart.legend().setAlignment(Qt.AlignBottom)
        ax, ay = QValueAxis(), QValueAxis()
        ax.setTitleText("Frequency (Hz)")
        ay.setTitleText(ytitle)
        for a in (ax, ay):
            a.setGridLineColor(QColor("#ececf0"))
            a.setLabelsColor(QColor("#6e6e73"))
            a.setTitleBrush(QColor("#6e6e73"))
            a.setLinePenColor(QColor("#d2d2d7"))
        ax.setLabelFormat("%.6g")
        ay.setLabelFormat("%.4g")
        chart.addAxis(ax, Qt.AlignBottom)
        chart.addAxis(ay, Qt.AlignLeft)
        out = {"chart": chart, "ax": ax, "ay": ay, "s": []}
        for name, color in series:
            s = QLineSeries()
            s.setName(name)
            s.setPen(QPen(QColor(color), 2))
            chart.addSeries(s)
            s.attachAxis(ax)
            s.attachAxis(ay)
            out["s"].append(s)
        th = QLineSeries()
        th.setName("Theoretical (calibration impedance)")
        pen = QPen(QColor(GREY), 1.6)
        pen.setStyle(Qt.DashLine)
        th.setPen(pen)
        chart.addSeries(th)
        th.attachAxis(ax)
        th.attachAxis(ay)
        out["th"] = th
        view = QChartView(chart)
        view.setRenderHint(QPainter.Antialiasing)
        out["view"] = view
        return out

    def build_console(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        v.setSpacing(6)
        self.cmd = QLineEdit()
        self.cmd.setPlaceholderText("Send a raw command to the Arduino (e.g. a5, b12, status) and press Enter")
        self.cmd.returnPressed.connect(self.send_raw)
        v.addWidget(row(QLabel("<b>Console</b>"), self.cmd, button("Send", cb=self.send_raw),
                        button("Clear", "flat", lambda: self.console.clear()), stretch=False))
        self.cmd.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.console = QPlainTextEdit()
        self.console.setObjectName("console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(5000)
        v.addWidget(self.console, 1)
        return w

    # ------------------------------------------------------------------ console
    def log(self, text, kind=None):
        colors = {"tx": "#64d2ff", "err": "#ff6961", "ok": "#30d158", "sys": "#ffd60a", "build": "#98989d",
                  "ad": "#bf5af2"}
        c = colors.get(kind, "#e5e5ea")
        esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.console.appendHtml(f'<span style="color:{c}">{esc}</span>')
        self.console.moveCursor(QTextCursor.End)

    def update_top(self):
        if self.link.ser:
            self.top_mux.set("Arduino " + self.port_name(), GREEN)
        else:
            self.top_mux.set("Arduino offline", GREY)
        self.top_ad.set("AD5933 connected" if self.ad_connected else "AD5933 offline",
                        GREEN if self.ad_connected else GREY)
        self.at_refresh()

    # ================================================================== Arduino / mux
    def refresh_ports(self):
        cur = self.port_cb.currentText()
        ports = sorted(serial.tools.list_ports.comports(), key=lambda p: p.device)
        items = [f"{p.device} — {p.description}" for p in ports]
        self.port_cb.clear()
        self.port_cb.addItems(items)
        if cur in items:
            self.port_cb.setCurrentText(cur)
        else:
            pick = next((i for i in items if re.search(r"arduino|ch340|usb.?seri|ft232|cp210", i, re.I)), None)
            pick = pick or next((i for i in items if not re.search("bluetooth", i, re.I)), None)
            if pick:
                self.port_cb.setCurrentText(pick)
            else:
                self.port_cb.setCurrentIndex(-1)
        self.update_serial_ui()

    def port_name(self):
        return self.port_cb.currentText().split(" — ")[0].strip()

    def update_serial_ui(self):
        on = self.link.ser is not None
        self.conn_btn.setText("Disconnect" if on else "Connect")
        self.ser_dot.set(f"Connected · {self.port_name()}" if on else "Not connected", GREEN if on else GREY)
        if not on:
            self.mcp_dot.set("MCP23017 ?", GREY)
        self.update_top()

    def toggle_serial(self):
        if self.link.ser:
            self.serial_close()
        else:
            self.serial_open()

    def serial_open(self, quiet=False):
        port = self.port_name()
        if not port:
            if not quiet:
                QMessageBox.warning(self, "Port", "No port selected. Plug in the Arduino and press ↻.")
            return False
        try:
            self.link.open(port)
        except Exception as ex:
            self.log(f"Could not open {port}: {ex}", "err")
            if not quiet:
                QMessageBox.critical(self, "Connection", f"Could not open {port}.\n\n{ex}\n\n"
                                     "The port may be in use by another program (e.g. Arduino IDE Serial Monitor).")
            return False
        self.log(f"Connected to {port} @ {BAUD} (Arduino is resetting…)", "sys")
        self.ch = {"A": 0, "B": 0}
        self.scanning = False
        for m in "AB":
            self.mux_cards[m].show_state(0)
        self.update_serial_ui()
        self.mcp_dot.set("MCP23017 ?", GREY)
        return True

    def serial_close(self):
        if self.link.ser:
            self.link.close()
            self.log("Disconnected.", "sys")
        self.update_serial_ui()

    def on_serial_lost(self, why):
        self.log("Serial connection lost: " + why, "err")
        self.serial_close()

    def send(self, text):
        if self.busy_build:
            self.log("Compile/upload in progress, please wait.", "err")
            return False
        if not self.link.ser:
            self.log(f"(not sent, Arduino not connected) > {text}", "err")
            return False
        try:
            self.link.write(text)
        except Exception as ex:
            self.log(f"Send error: {ex}", "err")
            self.serial_close()
            return False
        self.log("> " + text, "tx")
        return True

    def send_raw(self):
        t = self.cmd.text().strip()
        if t and self.send(t):
            self.cmd.clear()

    def on_serial_line(self, line):
        if line.startswith("PT "):
            if line.startswith("PT BEGIN"):
                self.pt_lines = []
                self.log("MCP pin test running…", "sys")
            elif line.startswith("PT END"):
                lines, self.pt_lines = self.pt_lines or [], None
                self.pt_analyse(lines)
            elif self.pt_lines is not None:
                self.pt_lines.append(line)
            return
        low = line.lower()
        kind = None
        if any(k in low for k in ("fail", "not found", "not answering", "warning", "unknown")):
            kind = "err"
        elif "found at 0x20" in low or "match the selection: ok" in low:
            kind = "ok"
        self.log(line, kind)
        if line.startswith("Scanning MUX"):
            self.scanning = True
        elif line.startswith("Scan stopped") or ("-> OFF" in line and self.scanning):
            self.scanning = False
        for mm in MUX_RE.finditer(line):
            m, ch = mm.group(1), int(mm.group(2) or 0)
            self.ch[m] = ch
            if hasattr(self, "lv_lbl"):
                self.lv_update()
            self.mux_cards[m].show_state(ch)
        if "match the selection: ok" in low:
            self.status_flag = "ok"
        elif "do not match" in low:
            self.status_flag = "mismatch"
        elif "mcp23017 not" in low or "read-back failed" in low:
            self.status_flag = "fail"
        if "mcp23017 found" in low or "match the selection: ok" in low:
            self.mcp_dot.set("MCP23017 OK", GREEN)
        elif "mcp23017 not" in low or "read-back failed" in low or "write failed" in low:
            self.mcp_dot.set("MCP23017 not answering", RED)
            self.mux_err += 1
            for m in "AB":                       # show what is really confirmed
                self.mux_cards[m].show_state(self.ch[m])

    def mux_select(self, m, ch):
        if self.sc_run or self.at_run or self.wt_run:
            self.log("ShortCal / All Test / Wiring Test is running — the muxes are under its control.", "err")
            self.mux_cards[m].show_state(self.ch[m])
            return
        if self.scanning and self.link.ser and not self.busy_build:
            self.send("x")                       # stop the scan first, otherwise the command is eaten
            self.scanning = False
            QTimer.singleShot(200, lambda: self.mux_select(m, ch))
            return
        if not self.send(f"{m.lower()}{ch}"):
            self.mux_cards[m].show_state(self.ch[m])
        # the card updates when the Arduino confirms ("MUX A -> S5")

    def mux_step(self, m, d):
        ch = self.ch[m] + d
        self.mux_select(m, 16 if ch < 1 else 1 if ch > 16 else ch)

    def stop_scan(self):
        if not self.scanning:
            self.log("No scan running.", "sys")
            return
        self.send("x")
        self.scanning = False

    # ------------------------------------------------------------------ arduino-cli
    def update_cli(self):
        self.cli = find_arduino_cli()
        self.install_btn.setVisible(self.cli is None)
        self.cli_lbl.setText(f"arduino-cli: {self.cli}" if self.cli else
                             "arduino-cli not found — install it to verify/upload")

    def set_build_busy(self, busy, text="", color=GREY):
        self.busy_build = busy
        self.verify_btn.setEnabled(not busy)
        self.upload_btn.setEnabled(not busy)
        if text:
            self.build_lbl.set(text, color)

    def build(self, upload):
        if self.busy_build:
            return
        self.update_cli()
        if not self.cli:
            if QMessageBox.question(self, "arduino-cli", "arduino-cli is required. Install it now?") == QMessageBox.Yes:
                self.install_cli()
            return
        port = self.port_name()
        if upload and not port:
            QMessageBox.warning(self, "Port", "Select a port to upload to.")
            return
        self._reconnect = bool(upload and self.link.ser)
        if self._reconnect:
            self.serial_close()                  # free the port for avrdude
        fqbn = BOARDS[self.board_cb.currentText()]
        self.set_build_busy(True, "Uploading…" if upload else "Compiling…", ORANGE)
        args = [self.cli, "compile", "--fqbn", fqbn, SKETCH_DIR]
        if upload:
            args[2:2] = ["--upload", "-p", port]
        self.runner.run(args, "upload" if upload else "verify")

    def on_runner_done(self, rc, tag):
        if tag in ("verify", "upload"):
            what = "Upload" if tag == "upload" else "Compile"
            if rc == 0:
                self.set_build_busy(False, f"{what} successful", GREEN)
                self.log(f"=== {what} successful ===", "ok")
            else:
                self.set_build_busy(False, f"{what} failed", RED)
                self.log(f"=== {what} failed — see messages above ===", "err")
                if tag == "upload":
                    self.log("Tip: correct board/port? Port open in another program? "
                             "Try 'Old Bootloader' for Nano clones.", "sys")
            if tag == "upload" and (rc == 0 or self._reconnect):
                QTimer.singleShot(1500, lambda: self.serial_open(quiet=True))
        elif tag == "install_cli":
            self.update_cli()
            if self.cli:
                self.runner.run([self.cli, "core", "install", "arduino:avr"], "core")
            else:
                self.set_build_busy(False, "Install failed", RED)
        elif tag == "core":
            self.set_build_busy(False, "arduino-cli ready" if rc == 0 else "Core install failed",
                                GREEN if rc == 0 else RED)
        elif tag == "py32":
            self.update_py32()
            self.py32_btn.setEnabled(True)

    def install_cli(self):
        if not shutil.which("winget"):
            QMessageBox.information(self, "winget missing",
                                    "Download arduino-cli from https://arduino.github.io/arduino-cli/ and put "
                                    f"arduino-cli.exe in:\n{os.path.join(APP_DIR, 'tools')}")
            return
        if QMessageBox.question(self, "Install arduino-cli",
                                "Install arduino-cli with winget (accepts the winget source/package agreements) "
                                "and download the Arduino AVR core?") != QMessageBox.Yes:
            return
        self.set_build_busy(True, "Installing arduino-cli…", ORANGE)
        self.runner.run(["winget", "install", "-e", "--id", "ArduinoSA.CLI",
                         "--accept-source-agreements", "--accept-package-agreements"], "install_cli")

    # ================================================================== AD5933
    def update_py32(self):
        self.py32 = find_python32()
        ok = self.py32 is not None
        self.py32_lbl.setText(f"32-bit helper: {self.py32}" if ok else
                              "The ADI USB driver is 32-bit, so a 32-bit Python helper is needed.")
        self.py32_btn.setVisible(not ok)

    def install_py32(self):
        uv = find_uv()
        if not uv:
            QMessageBox.information(self, "uv missing", "Install a 32-bit Python 3.12 from python.org "
                                    "(Windows installer 32-bit), then restart this app.")
            return
        self.py32_btn.setEnabled(False)
        self.runner.run([uv, "python", "install", "cpython-3.12-windows-x86-none"], "py32")

    def ensure_bridge(self):
        if self.bridge.running():
            return True
        self.update_py32()
        if not self.py32:
            QMessageBox.warning(self, "32-bit Python", "Install the 32-bit Python helper first.")
            return False
        try:
            self.bridge.start(self.py32)
        except Exception as ex:
            QMessageBox.critical(self, "Bridge", f"Could not start the AD5933 bridge:\n{ex}")
            return False
        return True

    def on_bridge_died(self, err):
        self.log("AD5933 bridge stopped. " + err, "err")
        self.ad_set_connected(False)
        self.sweep_finished()

    def ad_set_connected(self, on, info=""):
        self.ad_connected = on
        self.ad_btn.setText("Disconnect" if on else "Connect")
        self.ad_btn.setEnabled(True)
        self.ad_dot.set(info or ("Connected" if on else "Not connected"), GREEN if on else GREY)
        self.update_top()

    def ad_toggle(self):
        if self.ad_connected:
            if self.sweep_rid:
                self.stop_sweep()
            try:
                self.bridge.call("disconnect")
            except RuntimeError:
                pass
            self.ad_set_connected(False)
            self.log("AD5933 disconnected.", "ad")
            return
        if not self.ensure_bridge():
            return
        self.ad_btn.setEnabled(False)
        self.ad_dot.set("Connecting… (loading firmware)", ORANGE)

        def done(m):
            if m.get("ok"):
                self.ad_set_connected(True, m.get("info", "Connected"))
                self.log("AD5933: " + m.get("info", "connected"), "ok")
                self.ad_temp()
            else:
                self.ad_set_connected(False)
                self.ad_dot.set("Connection failed", RED)
                self.log("AD5933: " + m.get("error", "?"), "err")
                QMessageBox.warning(self, "AD5933", m.get("error", "Connection failed"))
        self.bridge.call("connect", done, sim=self.sim_cb.isChecked())

    def ad_call(self, cmd, cb=None, **kw):
        if not self.ad_connected:
            self.log("AD5933 not connected.", "err")
            return False
        if self.sweep_rid and cmd not in ("stop",):
            self.log("Sweep in progress — stop it first.", "err")
            return False

        def wrap(m):
            if not m.get("ok"):
                self.log(f"AD5933 {cmd}: {m.get('error')}", "err")
            elif cb:
                cb(m)
        try:
            self.bridge.call(cmd, wrap, **kw)
        except RuntimeError as ex:
            self.log(str(ex), "err")
            return False
        return True

    def ad_simple(self, cmd, **kw):
        self.ad_call(cmd, lambda m: self.log(f"AD5933 {cmd} {kw.get('mode', '')}: OK", "ad"), **kw)

    def ad_temp(self):
        def done(m):
            self.temp_lbl.setText(f"{m['temp']:.2f} °C")
            self.log(f"AD5933 temperature: {m['temp']:.2f} °C", "ad")
        self.ad_call("temp", done)

    def ad_read_regs(self):
        def done(m):
            vals = m["values"]
            lines = [f"0x{int(k, 16):02X}  {v:02X}  {v:08b}  {AD_REGS.get(int(k, 16), '')}" for k, v in vals.items()]
            self.reg_view.setText("\n".join(lines))
            self.log("AD5933 registers read.", "ad")
        self.ad_call("read", done, regs=list(AD_REGS))

    def ad_write_reg(self):
        try:
            reg, val = int(self.e_reg.text(), 16), int(self.e_val.text(), 16)
            assert 0x80 <= reg <= 0x97 and 0 <= val <= 255
        except Exception:
            QMessageBox.warning(self, "Register", "Register 80..97 and value 00..FF (hex).")
            return
        self.ad_call("write", lambda m: self.log(f"AD5933 wrote 0x{reg:02X} = 0x{val:02X}", "ad"), reg=reg, val=val)

    def on_clock_toggle(self, internal):
        t = self.e_mclk.text().strip()
        if internal and t in ("16000000", "16E6", "16e6"):
            self.e_mclk.setText("16776000")
        elif not internal and t == "16776000":
            self.e_mclk.setText("16000000")

    def sweep_settings(self):
        try:
            p = dict(start=num(self.e_start.text()), delta=num(self.e_delta.text()),
                     points=self.sb_points.value(), settle=self.sb_settle.value(),
                     settle_mult=[1, 2, 4][self.settle_mult.currentIndex()], mclk=num(self.e_mclk.text()),
                     range=self.range_cb.currentIndex() + 1, pga=1 if self.pga_cb.currentIndex() == 0 else 5,
                     ext_clock=self.clk_ext.isChecked())
        except ValueError:
            QMessageBox.warning(self, "Sweep parameters", "Start, delta and MCLK must be numbers (e.g. 30000, 2, 16E6).")
            return None
        if p["start"] <= 0 or p["delta"] < 0 or p["mclk"] <= 0:
            QMessageBox.warning(self, "Sweep parameters", "Frequencies and MCLK must be positive.")
            return None
        if p["start"] + p["points"] * p["delta"] > p["mclk"] / 4 * 0.999:
            QMessageBox.warning(self, "Sweep parameters", "The sweep goes above MCLK/4 — reduce the range.")
            return None
        return p

    def update_range_lbl(self):
        try:
            f0, df, n = num(self.e_start.text()), num(self.e_delta.text()), self.sb_points.value()
            mclk = num(self.e_mclk.text())
            f1 = f0 + n * df
            warn = "  ⚠ above 100 kHz (spec limit)" if f1 > 100e3 else ""
            self.range_lbl.setText(f"Sweep {f0:,.6g} Hz → {f1:,.6g} Hz · {n + 1} points · "
                                   f"resolution {mclk / 4 / 2 ** 27:.3g} Hz{warn}")
        except ValueError:
            self.range_lbl.setText("Enter valid numbers.")

    def ad_program(self):
        p = self.sweep_settings()
        if p:
            self.ad_call("program", lambda m: (self.log("Registers have been programmed successfully "
                                                        "(write/readback OK).", "ok"),
                                               QMessageBox.information(self, "AD5933",
                                                                       "Registers have been programmed successfully.")),
                         **p)

    # ------------------------------------------------------------------ calibration impedance
    def update_cal_fields(self):
        i = self.cal_type.currentIndex()
        self.e_r1.setEnabled(i in (0, 2, 3, 4))
        self.e_c1.setEnabled(i in (1, 2, 3, 4))
        self.e_r2.setEnabled(i == 4)
        if hasattr(self, "ch_z"):
            self.redraw()

    def zcal(self, f):
        i = self.cal_type.currentIndex()
        r1, c1, r2 = num(self.e_r1.text()), num(self.e_c1.text()), num(self.e_r2.text())
        w = 2 * math.pi * f
        zc = 1 / (1j * w * c1) if c1 > 0 else complex(1e30)
        if i == 0:
            return complex(r1)
        if i == 1:
            return zc
        if i == 2:
            return r1 + zc
        par = 1 / (1 / r1 + 1j * w * c1)
        return par if i == 3 else par + r2

    def phase_sign(self):
        return 1.0 if self.invert_cb.isChecked() else -1.0

    def on_gf_edited(self, text):
        try:
            g = num(text)
        except ValueError:
            return
        if g > 0:
            self.cal = None
            self.cal_info.setText("Using the manually entered gain factor (no system phase correction).")
            self.recompute_all()

    def apply_cal(self, f, mag, raw):
        """-> (gain factor, |Z|, phase deg)"""
        s = self.phase_sign()
        if self.cal:
            gf = self.cal["gf_mid"] if self.cal_mid.isChecked() else interp(self.cal["f"], self.cal["gf"], f)
            sys_ph = interp(self.cal["f"], self.cal["sys"], f)
        else:
            try:
                gf = num(self.e_gf.text())
            except ValueError:
                gf = 0.0
            sys_ph = 0.0
        z = 1.0 / (gf * mag) if gf > 0 and mag > 0 else float("nan")
        return gf, z, wrap180(s * (raw - sys_ph))

    def finish_cal(self, pts):
        if not pts:
            return
        zero = [i for i, p in enumerate(pts) if p["mag"] <= 0]
        mags = sorted(p["mag"] for p in pts)
        diag = (f"{len(zero)} of {len(pts)} points read exactly 0 (first at point {zero[0] + 1 if zero else '-'}); "
                f"raw magnitude min {mags[0]:.0f}, median {mags[len(mags) // 2]:.0f}, max {mags[-1]:.0f} "
                "(full scale ≈ 46000)")
        if zero:
            self.log("Calibration: " + diag, "err")
        if len(zero) > max(1, len(pts) // 10) or pts[len(pts) // 2]["mag"] <= 0:
            QMessageBox.warning(self, "Calibration", "Invalid gain factor: " + diag + ".\n\n"
                                "Median near 0 → no signal reaches VIN: calibration resistor not connected between "
                                "VOUT and VIN (if it goes through the muxes: both muxes ON and on the right "
                                "channels), or the ADI software is still open.\n"
                                "Median normal but some exact zeros → readout glitch: press Calibrate again.")
            return
        pts = [p for p in pts if p["mag"] > 0]          # a few dropped points are replaced by interpolation
        try:
            s = self.phase_sign()
            f, gf, sp = [], [], []
            for p in pts:
                zc = self.zcal(p["f"])
                f.append(p["f"])
                gf.append(1.0 / (abs(zc) * p["mag"]))
                sp.append(wrap180(p["raw"] - s * math.degrees(math.atan2(zc.imag, zc.real))))
        except (ValueError, ZeroDivisionError) as ex:
            QMessageBox.warning(self, "Calibration", "Invalid gain factor: check the calibration impedance "
                                f"connection and that MCLK is present.\n({ex})")
            return
        mid = len(gf) // 2
        self.cal = {"f": f, "gf": gf, "sys": sp, "gf_mid": gf[mid], "f_mid": f[mid],
                    "type": self.cal_type.currentText(), "r1": self.e_r1.text(), "c1": self.e_c1.text(),
                    "r2": self.e_r2.text(), "settings": self.sweep_params, "time": time.strftime("%Y-%m-%d %H:%M")}
        self.e_gf.setText(f"{gf[mid]:.10g}")
        spread = (max(gf) - min(gf)) / gf[mid] * 100 if gf[mid] else 0
        avg = sum(gf) / len(gf)
        self.cal_info.setText(f"Mid-point gain factor {gf[mid]:.6g} at {f[mid]:,.6g} Hz · average {avg:.6g} · "
                              f"variation over sweep {spread:.2f}% · system phase {sp[mid]:.2f}° · "
                              f"{len(gf)} points ({self.cal['time']})")
        self.log(f"Calibration done: GF = {gf[mid]:.6g} (mid), {len(gf)} points.", "ok")
        s_gf = self.ch_gf["s"][0]
        s_gf.replace([QPointF(a, b) for a, b in zip(f, gf)])
        self.fit(self.ch_gf, f, gf)
        self.recompute_all()

    def save_cal(self):
        if not self.cal:
            QMessageBox.information(self, "Calibration", "Nothing to save — calculate the gain factor first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save calibration", os.path.join(APP_DIR, "calibration.json"),
                                              "Calibration (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self.cal, fh, indent=1)
            self.log(f"Calibration saved to {path}", "sys")

    def load_cal(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load calibration", APP_DIR, "Calibration (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                cal = json.load(fh)
            assert cal["f"] and len(cal["f"]) == len(cal["gf"]) == len(cal["sys"])
        except Exception as ex:
            QMessageBox.warning(self, "Calibration", f"Not a valid calibration file.\n{ex}")
            return
        self.cal = cal
        self.e_gf.setText(f"{cal['gf_mid']:.10g}")
        self.cal_info.setText(f"Loaded calibration from {os.path.basename(path)} · GF {cal['gf_mid']:.6g} · "
                              f"{len(cal['f'])} points · {cal.get('type', '')}")
        st = cal.get("settings") or {}
        if st:
            self.log("Note: calibration was made with range %s, PGA x%s, settling %s — use the same settings."
                     % (st.get("range"), st.get("pga"), st.get("settle")), "sys")
        self.recompute_all()

    # ------------------------------------------------------------------ sweeps
    def start_sweep(self, kind):
        if self.sweep_rid:
            return
        if (self.sc_run and kind != "short") or (self.at_run and kind not in ("short", "pair")) or self.wt_run:
            self.log("ShortCal is running — wait for it to finish or stop it.", "err")
            return
        p = self.sweep_settings()
        if not p:
            return
        self.sweep_elec = (s_to_e(self.ch["A"]) if self.ch["A"] > 0 else 0,
                           s_to_e(self.ch["B"]) if self.ch["B"] > 0 else 0)
        if kind == "measure" and self.short and self.sc_apply_cb.isChecked():
            ok, why = self.sc_valid()
            if not ok:
                self.log("ShortCal table is INVALID (" + why + ") — not applied. Run a new ShortCal.", "err")
            elif not all(self.sweep_elec):
                self.log("ShortCal not applied: a mux is off or not confirmed.", "sys")
            elif any(str(e) not in self.short["electrodes"] for e in self.sweep_elec):
                self.log(f"ShortCal not applied: only E1..E{len(self.short['electrodes'])} are calibrated "
                         f"(selected E{self.sweep_elec[0]} / E{self.sweep_elec[1]}).", "err")
            else:
                self.log(f"ShortCal correction: E{self.sweep_elec[0]} (MUX A) / E{self.sweep_elec[1]} (MUX B).", "sys")
        if kind == "cal":
            try:
                for f in (p["start"], p["start"] + p["points"] * p["delta"]):
                    if abs(self.zcal(f)) <= 0:
                        raise ValueError
            except (ValueError, ZeroDivisionError):
                QMessageBox.warning(self, "Calibration", "Enter valid calibration component values.")
                return
        if kind == "measure" and not self.cal:
            try:
                ok = num(self.e_gf.text()) > 0
            except ValueError:
                ok = False
            if not ok:
                self.log("No gain factor yet: |Z| cannot be computed, only raw data will be shown.", "sys")
        self.sweep_kind, self.sweep_params = kind, p
        self.points = []
        self.table.setRowCount(0)
        for ch in (self.ch_z, self.ch_ph, self.ch_raw):
            for s in ch["s"]:
                s.clear()
        self.progress.setRange(0, p["points"] + 1)
        self.progress.setValue(0)
        self.redraw_theory()

        def on_msg(m):
            if "point" in m:
                self.on_point(*m["point"])
            elif m.get("done"):
                if m.get("ok") is False:
                    self.log("Sweep error: " + m.get("error", "?"), "err")
                    QMessageBox.warning(self, "AD5933", "Error completing sweep: " + m.get("error", "?"))
                self.sweep_done(stopped=bool(m.get("stopped")) or m.get("ok") is False)
            elif m.get("ok") is False:
                self.log("Sweep error: " + m.get("error", "?"), "err")
                self.sweep_done(stopped=True)
        try:
            self.sweep_rid = self.bridge.call("sweep", on_msg, stream=True, **p) if self.ad_connected else None
        except RuntimeError as ex:
            self.log(str(ex), "err")
            self.sweep_rid = None
        if not self.sweep_rid:
            self.log("AD5933 not connected.", "err")
            return
        self.sweep_btn.setEnabled(False)
        self.cal_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        if kind == "short":
            r = self.sc_run
            self.sweep_lbl.setText(f"{'Drift check' if r.get('mode') == 'drift' else 'ShortCal'} E{r['k']} · "
                                   f"sweep {r['rep'] + 1}/{r['N']}")
            return
        if kind == "pair":
            self.sweep_lbl.setText(f"All Test E{self.sweep_elec[0]} → E{self.sweep_elec[1]}")
            return
        self.sweep_lbl.setText("Calibrating…" if kind == "cal" else "Measuring…")
        self.log(("Calibration" if kind == "cal" else "Measurement") + " sweep started.", "ad")

    def on_point(self, k, f, re_, im):
        mag = math.hypot(re_, im)
        raw = math.degrees(math.atan2(im, re_))
        pt = {"f": f, "re": re_, "im": im, "mag": mag, "raw": raw}
        self.points.append(pt)
        self.progress.setValue(k + 1)
        pre = f"{'Drift check' if self.sc_run.get('mode') == 'drift' else 'ShortCal'} E{self.sc_run['k']} · {self.sc_run['rep'] + 1}/{self.sc_run['N']} · " if self.sc_run else             f"All Test E{self.sweep_elec[0]} → E{self.sweep_elec[1]} · " if self.sweep_kind == "pair" else ""
        self.sweep_lbl.setText(f"{pre}{k + 1} / {self.sweep_params['points'] + 1} · {f:,.6g} Hz")
        if self.sweep_kind in ("measure", "short", "pair"):
            self.add_point_views(pt)
        else:
            self.ch_raw["s"][0].append(f, re_)
            self.ch_raw["s"][1].append(f, im)
            self.ch_raw["s"][2].append(f, mag)
            self.fit_series(self.ch_raw)

    def add_point_views(self, pt):
        gf, z, ph = self.apply_cal(pt["f"], pt["mag"], pt["raw"])
        pt.update(gf=gf, zr=z, phr=ph)                 # zr/phr = gain factor only (before ShortCal and tare)
        corr = self.sc_corr(pt["f"]) if self.sweep_kind in ("measure", "pair") else None
        if corr is not None and math.isfinite(z):
            zc = complex(z * math.cos(math.radians(ph)), z * math.sin(math.radians(ph))) - corr
            z, ph = abs(zc), math.degrees(math.atan2(zc.imag, zc.real))
        pt.update(z0=z, ph0=ph)                        # z0/ph0 = before tare
        if self.tare and self.sweep_kind == "measure" and math.isfinite(z):
            zc = complex(z * math.cos(math.radians(ph)), z * math.sin(math.radians(ph)))
            zc -= complex(interp(self.tare["f"], self.tare["re"], pt["f"]),
                          interp(self.tare["f"], self.tare["im"], pt["f"]))
            z, ph = abs(zc), math.degrees(math.atan2(zc.imag, zc.real))
        pt.update(z=z, ph=ph)
        f = pt["f"]
        if math.isfinite(z):
            self.ch_z["s"][0].append(f, z)
            self.ch_ph["s"][0].append(f, ph)
        self.ch_raw["s"][0].append(f, pt["re"])
        self.ch_raw["s"][1].append(f, pt["im"])
        self.ch_raw["s"][2].append(f, pt["mag"])
        for ch in (self.ch_z, self.ch_ph, self.ch_raw):
            self.fit_series(ch)
        r = self.table.rowCount()
        self.table.insertRow(r)
        vals = [f"{f:.6g}", str(pt["re"]), str(pt["im"]), f"{pt['mag']:.2f}", f"{pt['raw']:.3f}",
                f"{gf:.6g}" if gf else "—", f"{z:.6g}" if math.isfinite(z) else "—",
                f"{ph:.3f}" if math.isfinite(z) else "—"]
        for c, v in enumerate(vals):
            self.table.setItem(r, c, QTableWidgetItem(v))

    # ------------------------------------------------------------------ zero / tare
    def update_tare_ui(self):
        if self.tare:
            self.tare_lbl.set(f"Zeroed {self.tare['time']} · {len(self.tare['f'])} points · showing Z − Z₀", ORANGE)
        else:
            self.tare_lbl.set("No zero applied", GREY)
        self.tare_clear_btn.setEnabled(self.tare is not None)

    def set_tare_from(self, pts):
        good = [p for p in pts if math.isfinite(p.get("z0", float("nan")))]
        if not good:
            QMessageBox.warning(self, "Zero", "Zero needs impedance values: calculate or enter a gain factor first.")
            return
        self.tare = {"f": [p["f"] for p in good],
                     "re": [p["z0"] * math.cos(math.radians(p["ph0"])) for p in good],
                     "im": [p["z0"] * math.sin(math.radians(p["ph0"])) for p in good],
                     "time": time.strftime("%H:%M:%S")}
        mid = good[len(good) // 2]
        self.log(f"Zero set from {len(good)} points (Z₀ ≈ {fmt_ohm(mid['z0'])} at {mid['f']:,.6g} Hz).", "ok")
        self.update_tare_ui()
        self.recompute_all()

    def do_tare(self):
        if self.sweep_rid:
            self.log("Wait for the sweep to finish, then press Zero.", "err")
            return
        if self.sweep_kind == "measure" and self.points:
            self.set_tare_from(self.points)
        else:
            self.tare_pending = True              # measure first, then zero
            self.start_sweep("measure")
            if not self.sweep_rid:
                self.tare_pending = False

    def clear_tare(self):
        self.tare = None
        self.update_tare_ui()
        self.log("Zero cleared.", "sys")
        self.recompute_all()

    def sweep_done(self, stopped=False):
        kind, pts = self.sweep_kind, list(self.points)
        self.sweep_finished()
        if kind == "short":
            self.sc_sweep_done(pts, stopped)
            return
        if kind == "pair":
            self.at_sweep_done(pts, stopped)
            return
        if kind == "measure" and self.verify_pending is not None:
            expect, self.verify_pending = self.verify_pending, None
            if not stopped:
                self.sc_verify_report(expect, pts)
        if kind == "measure" and self.tare_pending:
            self.tare_pending = False
            if not stopped:
                self.set_tare_from(pts)
        if kind == "cal":
            if stopped:
                self.log("Calibration stopped — gain factor not changed.", "sys")
            else:
                self.finish_cal(pts)
            self.sweep_lbl.setText("Calibration complete" if not stopped else "Stopped")
            return
        if pts:
            zs = [p["z"] for p in pts if math.isfinite(p.get("z", float("nan")))]
            if zs:
                self.sweep_lbl.setText(f"Sweep complete · |Z| {fmt_ohm(min(zs))} … {fmt_ohm(max(zs))}")
            else:
                self.sweep_lbl.setText("Sweep complete (no gain factor)")
        self.log("Sweep " + ("stopped." if stopped else "complete."), "ad")
        if not stopped and self.cont_cb.isChecked() and self.ad_connected:
            QTimer.singleShot(100, lambda: self.start_sweep("measure"))

    def sweep_finished(self):
        self.sweep_rid = None
        self.sweep_btn.setEnabled(True)
        self.cal_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def stop_sweep(self):
        self.cont_cb.setChecked(False)
        if self.wt_run:
            self.wt_abort("stopped by user")
        if self.at_run:
            self.at_abort("stopped by user")
        if self.sc_run:
            self.sc_abort("stopped by user")
        if self.sweep_rid:
            try:
                self.bridge.call("stop")
            except RuntimeError:
                self.sweep_finished()

    def recompute_all(self):
        if not hasattr(self, "table") or self.sweep_kind != "measure" or self.sweep_rid:
            self.redraw_theory()
            return
        pts = self.points
        self.table.setRowCount(0)
        for ch in (self.ch_z, self.ch_ph, self.ch_raw):
            for s in ch["s"]:
                s.clear()
        for p in pts:
            self.add_point_views(p)
        zs = [p["z"] for p in pts if math.isfinite(p.get("z", float("nan")))]
        if zs:
            self.sweep_lbl.setText(f"|Z| {fmt_ohm(min(zs))} … {fmt_ohm(max(zs))}" + ("  (zeroed)" if self.tare else ""))
        self.redraw_theory()

    # ------------------------------------------------------------------ ShortCal (electrode short / zero)
    def current_gf(self):
        try:
            return num(self.e_gf.text())
        except ValueError:
            return 0.0

    def sc_signature(self):
        """Everything a zero table depends on: AD5933 settings + hardware + RFB + RCAL + gain factor."""
        try:
            sig = dict(start=num(self.e_start.text()), delta=num(self.e_delta.text()), points=self.sb_points.value(),
                       settle=self.sb_settle.value(), settle_mult=[1, 2, 4][self.settle_mult.currentIndex()],
                       mclk=num(self.e_mclk.text()), ext_clock=self.clk_ext.isChecked(),
                       range=self.range_cb.currentIndex() + 1, pga=1 if self.pga_cb.currentIndex() == 0 else 5)
        except ValueError:
            return None
        sig.update(hardware=self.sc_hw.currentText().strip(), electrodes=self.sb_elec.value(), rfb=self.e_rfb.text().strip(),
                   rcal=f"{self.cal_type.currentText()} R1={self.e_r1.text()} C1={self.e_c1.text()} R2={self.e_r2.text()}"
                   if not self.cal else f"{self.cal.get('type')} R1={self.cal.get('r1')} C1={self.cal.get('c1')} "
                                        f"R2={self.cal.get('r2')}",
                   gain_factor=self.current_gf(), gf_mode="mid" if self.cal_mid.isChecked() else "multi")
        return sig

    def sc_valid(self):
        """-> (ok, reason). The table is only valid for exactly the settings it was measured with."""
        if not self.short:
            return False, "no table"
        cur, old = self.sc_signature(), dict(self.short.get("settings", {}))
        old.setdefault("electrodes", len(self.short["electrodes"]))     # tables saved before the count existed
        if cur is None:
            return False, "invalid sweep settings"
        names = dict(start="start frequency", delta="delta frequency", points="increments", settle="settling cycles",
                     settle_mult="settling multiplier", mclk="MCLK", ext_clock="clock source", range="output range",
                     pga="PGA", hardware="hardware tag", electrodes="electrode count", rfb="RFB", rcal="RCAL / calibration impedance",
                     gain_factor="gain factor", gf_mode="gain factor mode")
        diff = []
        for k, label in names.items():
            a, b = cur.get(k), old.get(k)
            if isinstance(a, float) and isinstance(b, (int, float)):
                if abs(a - b) > 1e-9 * max(abs(a), abs(b), 1e-30):
                    diff.append(label)
            elif a != b:
                diff.append(label)
        return (not diff), ("changed: " + ", ".join(diff)) if diff else ""

    def sc_active(self):
        return bool(self.short and self.sc_apply_cb.isChecked() and self.sc_valid()[0])

    def sc_corr(self, f):
        """Complex correction (Z0(i) + Z0(j)) / 2 at frequency f for the current sweep, or None."""
        i, j = self.sweep_elec
        if not (i and j and self.sc_active()):
            return None
        tab, fs = self.short["electrodes"], self.short["f"]
        if str(i) not in tab or str(j) not in tab:
            return None
        z = [complex(interp(fs, tab[str(e)]["re"], f), interp(fs, tab[str(e)]["im"], f)) for e in (i, j)]
        return (z[0] + z[1]) / 2

    def update_sc_ui(self):
        if not hasattr(self, "sc_table"):
            return
        r = self.sc_run
        drift = bool(r and r.get("mode") == "drift")
        self.sc_btn.setText("Stop ShortCal" if r and not drift else f"Run ShortCal (E1 → E{self.sb_elec.value()})")
        self.sc_btn.setObjectName("danger" if r and not drift else "primary")
        self.sc_btn.setEnabled(not drift)
        self.dc_btn.setText("Stop drift check" if drift else "Drift check")
        self.dc_btn.setEnabled(not r or drift)
        for b in (self.sc_btn, self.dc_btn):
            b.style().unpolish(b)
            b.style().polish(b)
        if r:
            self.sc_dot.set(f"{'Drift check' if drift else 'Running'} · E{r['k']} (S{e_to_s(r['k'])} on both muxes) · "
                            f"sweep {min(r['rep'] + 1, r['N'])}/{r['N']} · electrode {r['idx'] + 1}/{len(r['list'])}",
                            BLUE)
        elif not self.short:
            self.sc_dot.set("No ShortCal table — measurements are not short-corrected", GREY)
        else:
            ok, why = self.sc_valid()
            sh = self.short
            nflag = sum(1 for e in sh["electrodes"].values() if e["flags"])
            base = (f"ShortCal {sh['time']} · {sh['hardware']} · E1..E{len(sh['electrodes'])} · N={sh['n']} · "
                    f"{nflag} flagged" + (" · smoothed" if sh.get("smoothing") else "")
                    + (f" · re-zeroed {sh['drift'][-1]['time'][11:16]}" if sh.get("drift") else ""))
            if not ok:
                self.sc_dot.set(f"INVALID — {why}. Run a new ShortCal.", RED)
            elif not self.sc_apply_cb.isChecked():
                self.sc_dot.set(base + " · not applied", GREY)
            else:
                self.sc_dot.set(base + " · applied", ORANGE if nflag else GREEN)
        # result table
        sh = self.short
        for k in range(1, 17):
            e = sh["electrodes"].get(str(k)) if sh else None
            vals = [f"E{k}", f"S{e_to_s(k)}"]
            if e:
                m = len(sh["f"]) // 2
                vals += [f"{e['zmean']:.3f}", f"{e['re'][m]:.3f}", f"{e['im'][m]:.3f}", f"{e['std_max']:.3f}",
                         f"{e['dmed']:+.3f}",
                         (", ".join(e["flags"]) or "OK")
                         + (f" · {e['rejected']} sweep(s) dropped" if e.get("rejected") else "")
                         + (" · smoothed" if e.get("smoothed") else "")]
            else:
                vals += ["—"] * 5 + ["not used" if k > self.sb_elec.value() else "—"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 7 and e:
                    it.setForeground(QColor(RED if e["flags"] else GREEN))
                self.sc_table.setItem(k - 1, c, it)

    def sc_precheck(self, title):
        """Common checks for ShortCal and the drift check -> (sig, limits) or None."""
        if self.sweep_rid or self.wt_run:
            self.log("Wait for the current sweep / test to finish.", "err")
            return None
        if not self.link.ser:
            QMessageBox.warning(self, title, "Connect the Arduino first (Multiplexer tab).")
            return None
        if not self.ad_connected:
            QMessageBox.warning(self, title, "Connect the AD5933 first.")
            return None
        if self.current_gf() <= 0:
            QMessageBox.warning(self, title, "ShortCal needs a gain factor: calibrate (or enter the gain "
                                             "factor from the AD5933 software) first.")
            return None
        try:
            lim = (num(self.e_sc_std.text()), num(self.e_sc_med.text()))
        except ValueError:
            QMessageBox.warning(self, title, "The flag limits must be numbers.")
            return None
        p, sig = self.sweep_settings(), self.sc_signature()
        if not p or not sig:
            return None
        if not sig["hardware"]:
            QMessageBox.warning(self, title, "Enter a hardware tag (e.g. breadboard or pcb_v1).")
            return None
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.cont_cb.setChecked(False)
        return sig, lim

    def sc_start(self):
        if self.sc_run:
            self.sc_abort("stopped by user")
            return
        chk = self.sc_precheck("ShortCal")
        if not chk:
            return
        sig, lim = chk
        n = self.sb_elec.value()
        self.sc_run = {"mode": "cal", "list": list(range(1, n + 1)), "idx": 0, "k": 1, "rep": 0, "N": self.sb_sc_n.value(),
                       "n": n, "sig": sig, "lim": lim, "f": None, "data": {}}
        self.log(f"ShortCal started: E1..E{n}, {self.sc_run['N']} sweeps each, hardware '{sig['hardware']}'.", "ad")
        self.update_sc_ui()
        QTimer.singleShot(300, self.sc_select)       # give a stopped scan time to finish

    def dc_start(self):
        """Drift check: re-measure E1 (and the last electrode, other mux half) and compare with the table."""
        if self.sc_run:
            if self.sc_run.get("mode") == "drift":
                self.sc_abort("stopped by user")
            return
        if self.at_run:
            self.log("All Test is running.", "err")
            return
        ok, why = self.sc_valid()
        if not ok:
            QMessageBox.warning(self, "Drift check", "Needs a valid ShortCal table for the current settings"
                                + (f" ({why})" if why else "") + ".")
            return
        chk = self.sc_precheck("Drift check")
        if not chk:
            return
        sig, lim = chk
        n = min(len(self.short["electrodes"]), self.sb_elec.value())
        refs = [1] + ([n] if n > 1 else [])
        N = max(1, min(self.sb_sc_n.value(), 5))
        self.sc_run = {"mode": "drift", "list": refs, "idx": 0, "k": refs[0], "rep": 0, "N": N, "n": len(refs),
                       "sig": sig, "lim": lim, "f": None, "data": {}}
        self.log(f"Drift check started: {', '.join(f'E{e}' for e in refs)}, {N} sweeps each.", "ad")
        self.update_sc_ui()
        QTimer.singleShot(300, self.sc_select)

    def dc_finish(self):
        r, self.sc_run = self.sc_run, None
        self.send("off")
        sh, fs = self.short, r["f"]
        rows, deltas, noise = [], [], []
        for k in r["list"]:
            runs = r["data"][k]
            mean, std, rej = robust_mean(runs)
            e = sh["electrodes"][str(k)]
            d = [mean[i] - complex(interp(sh["f"], e["re"], f), interp(sh["f"], e["im"], f)) for i, f in enumerate(fs)]
            dm = sum(d) / len(d)
            # noise of the mean shift: sweep-to-sweep scatter of the per-sweep average
            per = [sum(run) / len(run) for run in runs]
            pm = sum(per) / len(per)
            noise.append(math.sqrt(sum(abs(x - pm) ** 2 for x in per) / max(1, len(per) - 1) / len(per))
                         if len(per) > 1 else 0.0)
            deltas.append(dm)
            rows.append(f"E{k}: Δ = {dm.real:+.3f} {dm.imag:+.3f}j Ω")
        dbar = sum(deltas) / len(deltas)
        spread = max(abs(a - b) for a in deltas for b in deltas)
        thr = max(0.05, 4 * max(noise))
        self.sweep_lbl.setText("Drift check complete")
        self.update_sc_ui()
        msg = (f"Drift check against the table of {sh['time']}:\n  " + "\n  ".join(rows)
               + f"\n  mean shift {dbar.real:+.3f} {dbar.imag:+.3f}j Ω (limit ±{thr:.3f} Ω)")
        if abs(dbar) <= thr and spread <= 2 * thr:
            self.log(msg + "\n  → no drift, the table is still good.", "ok")
            QMessageBox.information(self, "Drift check", msg + "\n\nNo drift — the table is still good.")
            return
        self.log(msg, "err")
        if spread > max(0.2, 0.25 * abs(dbar)):
            QMessageBox.warning(self, "Drift check", msg + f"\n\nThe reference electrodes moved differently "
                                f"(spread {spread:.3f} Ω): the change is not common to all paths. Check the "
                                "electrode wiring and run a full ShortCal.")
            return
        if QMessageBox.question(self, "Drift check", msg + "\n\nAll reference paths moved together, which points "
                                "to the common path (AD5933 VOUT/VIN ↔ mux D wiring, breadboard contacts).\n\n"
                                f"Shift the whole table by {dbar.real:+.3f} {dbar.imag:+.3f}j Ω and save it?") \
                != QMessageBox.Yes:
            return
        for e in sh["electrodes"].values():
            for c, v in (("re", dbar.real), ("im", dbar.imag)):
                e[c] = [x + v for x in e[c]]
                if c + "_raw" in e:
                    e[c + "_raw"] = [x + v for x in e[c + "_raw"]]
            e["zmean"] = sum(abs(complex(a, b)) for a, b in zip(e["re"], e["im"])) / len(e["re"])
        sh["median"] = median([e["zmean"] for e in sh["electrodes"].values()])
        for e in sh["electrodes"].values():
            e["dmed"] = e["zmean"] - sh["median"]
        sh.setdefault("drift", []).append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "refs": r["list"],
                                           "re": dbar.real, "im": dbar.imag})
        path = self.sc_write(os.path.join(SHORTCAL_DIR, time.strftime(
            f"shortcal_{re.sub(r'[^A-Za-z0-9_-]', '_', sh['hardware'])}_%Y%m%d_%H%M%S_rezero.json")))
        self.log(f"ShortCal table shifted by {dbar.real:+.3f} {dbar.imag:+.3f}j Ω"
                 + (f", saved to {path}" if path else "") + ".", "ok")
        self.update_sc_ui()
        self.recompute_all()

    def sc_compare_previous(self, path):
        """Compare the new table with the newest earlier one of the same hardware and settings."""
        sh = self.short
        best = None
        for fn in sorted(glob.glob(os.path.join(SHORTCAL_DIR, "*.json")), reverse=True):
            if path and os.path.abspath(fn) == os.path.abspath(path):
                continue
            try:
                with open(fn, encoding="utf-8") as fh:
                    old = json.load(fh)
            except (OSError, ValueError):
                continue
            if old.get("name") == "ShortCal" and old.get("settings") == sh["settings"] and old.get("f") == sh["f"]:
                best = old
                break
        if not best:
            return
        d = {k: e["zmean"] - best["electrodes"][k]["zmean"] for k, e in sh["electrodes"].items()
             if k in best["electrodes"]}
        if not d:
            return
        dm = median(list(d.values()))
        own = {k: v - dm for k, v in d.items() if abs(v - dm) > 0.3}
        txt = f"  compared with the table of {best['time']}: common shift {dm:+.3f} Ω"
        if abs(dm) > 0.2:
            txt += (" — all paths moved together: the common AD5933 ↔ mux D wiring changed (breadboard contact?). "
                    "Use 'Drift check' before measurements to catch this")
        self.log(txt + ".", "err" if abs(dm) > 0.2 or own else "sys")
        for k, v in own.items():
            self.log(f"  E{k} moved {v:+.3f} Ω on its own (electrode wiring / contact)", "err")

    def sc_select(self):
        r = self.sc_run
        if not r:
            return
        s = e_to_s(r["k"])
        r["s"], r["err0"], r["t0"] = s, self.mux_err, time.time()
        self.ch["A"] = self.ch["B"] = -1               # wait for fresh confirmations
        if not (self.send(f"a{s}") and self.send(f"b{s}")):
            self.sc_abort("could not send to the Arduino")
            return
        self.update_sc_ui()
        QTimer.singleShot(50, self.sc_wait_mux)

    def sc_wait_mux(self):
        r = self.sc_run
        if not r:
            return
        if self.mux_err > r["err0"]:
            self.sc_abort(f"mux write failed while selecting E{r['k']} (S{r['s']})")
        elif self.ch["A"] == r["s"] and self.ch["B"] == r["s"]:
            QTimer.singleShot(self.sb_sc_wait.value(), self.sc_sweep)
        elif time.time() - r["t0"] > 3:
            self.sc_abort(f"no confirmation from the Arduino for E{r['k']} (S{r['s']})")
        else:
            QTimer.singleShot(50, self.sc_wait_mux)

    def sc_sweep(self):
        r = self.sc_run
        if not r:
            return
        if self.mux_err > r["err0"]:
            self.sc_abort(f"mux write failed while selecting E{r['k']} (S{r['s']})")
            return
        if self.sc_signature() != r["sig"]:
            self.sc_abort("settings were changed during the calibration")
            return
        self.update_sc_ui()
        self.start_sweep("short")
        if not self.sweep_rid and self.sc_run:
            self.sc_abort("the sweep could not be started")

    def sc_sweep_done(self, pts, stopped):
        r = self.sc_run
        if not r:
            return
        if stopped:
            self.sc_abort("sweep stopped")
            return
        good = [p for p in pts if math.isfinite(p.get("zr", float("nan")))]
        if len(good) != len(pts) or not pts:
            mags = sorted(p["mag"] for p in pts) or [0]
            self.sc_abort(f"no valid impedance for E{r['k']}: {len(pts) - len(good)} of {len(pts)} points have "
                          f"zero DFT magnitude (raw magnitude min {mags[0]:.0f}, median {mags[len(mags) // 2]:.0f}, "
                          f"max {mags[-1]:.0f}; full scale ≈ 46000). Near 0 = no signal reaches VIN (open path, "
                          "missing common GND); near full scale = saturated (load far below the calibration range)")
            return
        fs = [p["f"] for p in pts]
        if r["f"] is None:
            r["f"] = fs
        elif len(fs) != len(r["f"]):
            self.sc_abort("sweep length changed")
            return
        r["data"].setdefault(r["k"], []).append(
            [complex(p["zr"] * math.cos(math.radians(p["phr"])), p["zr"] * math.sin(math.radians(p["phr"])))
             for p in pts])
        r["rep"] += 1
        if r["rep"] < r["N"]:
            QTimer.singleShot(30, self.sc_sweep)
            return
        r["idx"], r["rep"] = r["idx"] + 1, 0
        if r["idx"] >= len(r["list"]):
            self.dc_finish() if r["mode"] == "drift" else self.sc_finish()
        else:
            r["k"] = r["list"][r["idx"]]
            self.sc_select()

    def sc_finish(self):
        r, self.sc_run = self.sc_run, None
        fs, n = r["f"], r["N"]
        robust = self.sc_smooth_cb.isChecked()
        el = {}
        for k in r["list"]:
            runs = r["data"][k]
            mean, std, rej = robust_mean(runs, reject=robust)
            el[str(k)] = {"s": e_to_s(k), "re": [z.real for z in mean], "im": [z.imag for z in mean], "std": std,
                          "std_max": max(std), "n_used": n - len(rej), "rejected": len(rej)}
        noise = smooth_shortcal(fs, el) if robust else None
        if not robust:
            for e in el.values():
                e["re_raw"], e["im_raw"], e["smoothed"] = list(e["re"]), list(e["im"]), False
        for e in el.values():
            e["zmean"] = sum(abs(complex(a, b)) for a, b in zip(e["re"], e["im"])) / len(fs)
        med = median([e["zmean"] for e in el.values()])
        lim_std, lim_med = r["lim"]
        for e in el.values():
            e["dmed"] = e["zmean"] - med
            e["flags"] = []
            if e["std_max"] > lim_std:
                e["flags"].append("noisy (bad contact?)")
            if abs(e["dmed"]) > lim_med:
                e["flags"].append("off median")
            if n >= 4 and e["rejected"] > n // 4:
                e["flags"].append(f"unstable ({e['rejected']} of {n} sweeps rejected)")
        self.short = {"name": "ShortCal", "version": 2, "hardware": r["sig"]["hardware"],
                      "time": time.strftime("%Y-%m-%d %H:%M:%S"), "n": n, "median": med,
                      "limits": {"std": lim_std, "median": lim_med}, "smoothing": robust,
                      "map": "S1..S8 = E1..E8, S9 = E16 ... S16 = E9 (both muxes)",
                      "settings": r["sig"], "f": fs, "electrodes": el, "drift": []}
        self.send("off")
        bad = [f"E{k}: {', '.join(e['flags'])}" for k, e in el.items() if e["flags"]]
        path = self.sc_write(os.path.join(SHORTCAL_DIR, time.strftime(
            f"shortcal_{re.sub(r'[^A-Za-z0-9_-]', '_', self.short['hardware'])}_%Y%m%d_%H%M%S.json")))
        self.log(f"ShortCal done: median |Z₀| = {med:.3f} Ω, {len(bad)} flagged"
                 + (f", saved to {path}" if path else "") + ".", "ok" if not bad else "err")
        nrej = sum(e["rejected"] for e in el.values())
        if robust:
            self.log(f"  robust average: {nrej} glitch sweep(s) dropped"
                     + (f"; smoothing: {sum(e['smoothed'] for e in el.values())}/{len(el)} electrodes, "
                        f"correction noise ≈ {noise[0] * 1000:.1f} → {noise[1] * 1000:.1f} mΩ" if noise else
                        "; smoothing not used (too few points or real structure)"), "sys")
        self.sc_compare_previous(path)
        for b in bad:
            self.log("  " + b, "err")
        self.sweep_lbl.setText("ShortCal complete")
        self.update_sc_ui()
        self.charts.setCurrentWidget(self.sc_table)
        if bad:
            QMessageBox.warning(self, "ShortCal", "ShortCal finished, but these electrodes are flagged:\n\n"
                                + "\n".join(bad) + "\n\nCheck their contacts and run ShortCal again.")

    def sc_abort(self, why):
        if not self.sc_run:
            return
        name = "Drift check" if self.sc_run.get("mode") == "drift" else "ShortCal"
        self.sc_run = None
        if self.sweep_rid:
            try:
                self.bridge.call("stop")
            except RuntimeError:
                self.sweep_finished()
        self.send("off")
        self.log(f"{name} aborted: {why}. The table is unchanged.", "err")
        self.sweep_lbl.setText(f"{name} aborted")
        self.update_sc_ui()

    def sc_write(self, path):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self.short, fh, indent=1)
            return path
        except OSError as ex:
            self.log(f"Could not save the ShortCal table: {ex}", "err")
            return None

    def sc_save(self):
        if not self.short:
            QMessageBox.information(self, "ShortCal", "No ShortCal table yet.")
            return
        os.makedirs(SHORTCAL_DIR, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save ShortCal table", SHORTCAL_DIR, "ShortCal (*.json)")
        if path and self.sc_write(path):
            self.log(f"ShortCal table saved to {path}", "sys")

    def sc_load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load ShortCal table",
                                              SHORTCAL_DIR if os.path.isdir(SHORTCAL_DIR) else APP_DIR,
                                              "ShortCal (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                sh = json.load(fh)
            assert sh.get("name") == "ShortCal" and 1 <= len(sh["electrodes"]) <= 16
            assert all(len(e["re"]) == len(sh["f"]) for e in sh["electrodes"].values())
        except Exception as ex:
            QMessageBox.warning(self, "ShortCal", f"Not a valid ShortCal table.\n{ex}")
            return
        self.short = sh
        self.update_sc_ui()
        ok, why = self.sc_valid()
        self.log(f"ShortCal table loaded ({sh['hardware']}, {sh['time']}).", "sys")
        if not ok:
            QMessageBox.warning(self, "ShortCal", f"This table does not match the current setup ({why}).\n\n"
                                "It will not be applied — run a new ShortCal with the current settings.")
        self.recompute_all()

    def sc_clear(self):
        self.short = None
        self.update_sc_ui()
        self.log("ShortCal table cleared.", "sys")
        self.recompute_all()

    def sc_verify(self):
        try:
            expect = num(self.e_verify.text())
            if expect <= 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Verify", "Enter the known resistor value (e.g. 50 or 100).")
            return
        if self.ch["A"] <= 0 or self.ch["B"] <= 0:
            QMessageBox.warning(self, "Verify", "Select electrode i on MUX A and electrode j on MUX B first "
                                                "(the resistor goes between those two electrode terminals).")
            return
        ei, ej = s_to_e(self.ch["A"]), s_to_e(self.ch["B"])
        if not self.sc_active() or any(str(e) not in self.short["electrodes"] for e in (ei, ej)):
            if QMessageBox.question(self, "Verify", f"No valid ShortCal correction for E{ei} / E{ej}. "
                                                    "Measure anyway?") \
                    != QMessageBox.Yes:
                return
        self.verify_pending = expect
        self.start_sweep("measure")
        if not self.sweep_rid:
            self.verify_pending = None

    def sc_verify_report(self, expect, pts):
        zs = [p["z0"] for p in pts if math.isfinite(p.get("z0", float("nan")))]
        if not zs:
            self.log("Verify: no impedance values (gain factor missing?).", "err")
            return
        zr = [p["zr"] for p in pts if math.isfinite(p.get("zr", float("nan")))]
        rs = [p["z0"] * math.cos(math.radians(p["ph0"])) for p in pts if math.isfinite(p.get("z0", float("nan")))]
        zm, rm, zrm = sum(zs) / len(zs), sum(rs) / len(rs), sum(zr) / len(zr)
        err = zm - expect
        tol = max(0.5, 0.01 * expect)
        ok = abs(err) <= tol
        i, j = self.sweep_elec
        msg = (f"Verify E{i} (MUX A) – E{j} (MUX B), known {fmt_ohm(expect)}:\n"
               f"  corrected |Z| = {zm:.3f} Ω (real part {rm:.3f} Ω), error {err:+.3f} Ω ({err / expect * 100:+.2f}%)\n"
               f"  before ShortCal |Z| = {zrm:.3f} Ω\n"
               f"  {'PASS' if ok else 'FAIL'} (tolerance ±{tol:.2f} Ω)"
               + ("" if self.sc_corr(pts[0]["f"]) is not None else "\n  (no ShortCal applied)"))
        self.log(msg, "ok" if ok else "err")
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Verify", msg)

    # ------------------------------------------------------------------ All Test
    def at_check(self, key, state, text=""):
        name, d = self.at_checks[key]
        col = {"ok": GREEN, "fail": RED, "warn": ORANGE, "run": BLUE}.get(state, GREY)
        d.set(f"{name}: {text}", col)

    def at_refresh(self):
        if not hasattr(self, "at_matrix"):
            return
        on = self.link.ser is not None
        self.at_ard_btn.setText("Disconnect Arduino" if on else "Connect Arduino")
        self.at_ad_btn.setText("Disconnect AD5933" if self.ad_connected else "Connect AD5933")
        busy = self.at_run is not None
        for w in (self.at_ard_btn, self.at_ad_btn, self.at_btn, self.at_elec, self.at_reps, self.at_sc_cb):
            w.setEnabled(not busy)
        self.at_stop_btn.setEnabled(busy)
        if not busy and self.at_prog.maximum() == 0:          # leave the "busy" animation of a check
            self.at_prog.setRange(0, 1)
            self.at_prog.setValue(0)
        if self.at_gf.text() != self.e_gf.text():
            self.at_gf.setText(self.e_gf.text())
        try:
            f0, df, n = num(self.e_start.text()), num(self.e_delta.text()), self.sb_points.value()
            sweep = f"{f0:,.6g} → {f0 + n * df:,.6g} Hz, {n + 1} points"
        except ValueError:
            sweep = "invalid sweep settings"
        clk = "internal" if self.clk_int.isChecked() else "external"
        self.at_set_lbl.setText(
            f"Sweep: <b>{sweep}</b><br>Settling {self.sb_settle.value()} cycles "
            f"{self.settle_mult.currentText().split(' (')[0]} · MCLK {self.e_mclk.text()} ({clk})<br>"
            f"{self.range_cb.currentText()} · PGA {self.pga_cb.currentText()}<br>"
            f"Calibration: {self.cal_info.text()}<br>ShortCal: {re.sub('<[^>]+>|&nbsp;|●', '', self.sc_dot.text())}")
        ne = self.at_elec.value()
        pairs = ne * (ne - 1)
        sweeps = pairs * self.at_reps.value()
        self.at_plan.setText(f"{ne} electrodes → {pairs} ordered pairs × {self.at_reps.value()} sweep(s) = "
                             f"{sweeps} sweeps" + (f" (+ ShortCal {ne} × {self.sb_sc_n.value()} sweeps)"
                                                   if self.at_sc_cb.isChecked() else "")
                             + (" — need at least 2 electrodes" if ne < 2 else ""))

    def at_poll(self, cond, ok, fail, timeout, msg):
        """Call ok() when cond() is true, fail(msg) after timeout seconds; stops if the run was aborted."""
        t0, run = time.time(), self.at_run

        def tick():
            if self.at_run is not run or run is None:
                return
            r = cond()
            if r:
                ok()
            elif r is None or time.time() - t0 > timeout:
                fail(msg)
            else:
                QTimer.singleShot(50, tick)
        tick()

    def at_start(self, check_only=False):
        if self.at_run or self.sc_run or self.sweep_rid or self.wt_run:
            self.log("Something is already running — wait or stop it first.", "err")
            return
        ne = self.at_elec.value()
        if not check_only and ne < 2:
            QMessageBox.warning(self, "All Test", "Select at least 2 electrodes.")
            return
        if not self.sweep_settings():
            return
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.cont_cb.setChecked(False)
        pairs = [(i, j) for i in range(1, ne + 1) for j in range(1, ne + 1) if i != j]
        self.at_run = {"check_only": check_only, "n": ne, "pairs": pairs, "idx": 0, "rep": 0,
                       "R": self.at_reps.value(), "res": {}, "f": None, "t0": time.time(),
                       "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        for k in self.at_checks:
            self.at_check(k, "", "waiting")
        self.at_sum.setText("")
        self.at_prog.setRange(0, len(pairs) * self.at_reps.value() if not check_only else 0)
        self.at_prog.setValue(0)
        if not check_only:
            self.at_init_matrix(ne)
        self.at_status.setText("Checking connections…")
        self.log("All Test: " + ("connection check" if check_only else
                                 f"{ne} electrodes, {len(pairs)} ordered pairs") + " started.", "ad")
        self.at_refresh()
        self.at_check_serial()

    # --- connection checks
    def at_check_serial(self):
        if not self.link.ser:
            self.at_check("serial", "run", "opening…")
            if not self.serial_open():
                self.at_check("serial", "fail", "could not open the port (Multiplexer tab → port)")
                self.at_abort("Arduino not connected")
                return
            self.at_check("serial", "ok", f"opened {self.port_name()} (Arduino resetting…)")
            QTimer.singleShot(2500, self.at_check_mcp)        # opening the port resets the Arduino
        else:
            self.at_check("serial", "ok", f"connected · {self.port_name()} (existing connection reused)")
            self.at_check_mcp()

    def at_check_mcp(self):
        if not self.at_run:
            return
        self.at_check("mcp", "run", "reading back…")
        self.status_flag = None
        if not self.send("status"):
            self.at_check("mcp", "fail", "could not send")
            self.at_abort("Arduino not answering")
            return

        def ok():
            if self.status_flag == "ok":
                self.at_check("mcp", "ok", "MCP23017 answers, pins match the selection")
                self.at_check_ad()
            else:
                txt = {"fail": "MCP23017 not answering (SDA/SCL, 3.3 V, GND, RESET)",
                       "mismatch": "pins do NOT match the selection (short on a GPIO line?)"}[self.status_flag]
                self.at_check("mcp", "fail", txt)
                self.at_abort("MCP23017 check failed")

        def fail(msg):
            self.at_check("mcp", "fail", msg)
            self.at_abort("MCP23017 check failed")
        self.at_poll(lambda: self.status_flag is not None, ok, fail, 3,
                     "no answer to 'status' — is mux_test.ino uploaded?")

    def at_check_ad(self):
        if not self.ad_connected:
            self.at_check("ad", "run", "connecting (loading firmware)…")
            self.ad_toggle()
            if not self.bridge.running():
                self.at_check("ad", "fail", "32-bit helper not available")
                self.at_abort("AD5933 not connected")
                return
            self.at_poll(lambda: True if self.ad_connected else (None if self.ad_btn.isEnabled() else False),
                         self.at_check_ad2, lambda m: (self.at_check("ad", "fail", m),
                                                       self.at_abort("AD5933 not connected")),
                         25, "connection failed (close the ADI software, check USB)")
        else:
            self.at_check_ad2(reused=True)

    def at_check_ad2(self, reused=False):
        if not self.at_run:
            return
        self.at_check("regs", "run", "temperature + register read-back…")
        run = self.at_run
        res = {}

        def got(key):
            def cb(m):
                res[key] = m
            return cb
        try:
            self.bridge.call("temp", got("temp"))
            self.bridge.call("program", got("prog"), **self.sweep_settings())
        except RuntimeError as ex:
            self.at_check("ad", "fail", str(ex))
            self.at_abort("AD5933 not available")
            return

        def ok():
            if self.at_run is not run:
                return
            t, p = res["temp"], res["prog"]
            if not t.get("ok"):
                self.at_check("ad", "fail", "no answer: " + str(t.get("error")))
                self.at_abort("AD5933 check failed")
                return
            self.at_check("ad", "ok", ("connected (existing connection reused)" if reused else "connected")
                          + f" · temperature {t['temp']:.1f} °C")
            self.temp_lbl.setText(f"{t['temp']:.2f} °C")
            if not p.get("ok"):
                self.at_check("regs", "fail", str(p.get("error")))
                self.at_abort("AD5933 register check failed")
                return
            self.at_check("regs", "ok", "programmed with the AD5933-tab settings, read-back OK")
            self.at_check_cal()
        self.at_poll(lambda: "temp" in res and "prog" in res, ok,
                     lambda m: (self.at_check("regs", "fail", m), self.at_abort("AD5933 check failed")),
                     10, "no answer from the AD5933")

    def at_check_cal(self):
        gf = self.current_gf()
        if gf > 0:
            self.at_check("gf", "ok", f"{gf:.6g}" + (" (calibrated)" if self.cal else " (entered manually)"))
        else:
            self.at_check("gf", "fail" if not self.at_run["check_only"] else "warn",
                          "none — calibrate on the AD5933 tab or type it in section 2")
        if self.short:
            ok, why = self.sc_valid()
            self.at_check("sc", "ok" if ok else "warn",
                          f"valid · {self.short['time']} · E1..E{len(self.short['electrodes'])}" if ok else
                          f"invalid ({why})" + (" — will be re-run" if self.at_sc_cb.isChecked() else " — not applied"))
        else:
            self.at_check("sc", "warn", "none" + (" — will be run" if self.at_sc_cb.isChecked()
                                                   else " — raw values (gain factor only)"))
        if self.at_run["check_only"]:
            self.at_run = None
            self.at_status.setText("Connection check complete")
            self.log("All Test: connection check complete.", "ok")
            self.at_refresh()
            return
        if gf <= 0:
            self.at_abort("no gain factor")
            return
        if self.at_sc_cb.isChecked():
            self.at_status.setText("Running ShortCal…")
            before = self.short
            self.sc_start()
            if not self.sc_run:
                self.at_abort("ShortCal could not start")
                return

            def after():
                if self.short is before or not self.sc_valid()[0]:
                    self.at_check("sc", "fail", "ShortCal did not complete")
                    self.at_abort("ShortCal failed")
                else:
                    self.at_check("sc", "ok", f"new table · {self.short['time']}")
                    self.at_next_pair()
            self.at_poll(lambda: self.sc_run is None, after, lambda m: self.at_abort(m), 24 * 3600, "timeout")
        else:
            self.at_next_pair()

    # --- pair measurements
    def at_init_matrix(self, n):
        m = self.at_matrix
        m.clear()
        m.setRowCount(n)
        m.setColumnCount(n)
        m.setHorizontalHeaderLabels([f"E{j}" for j in range(1, n + 1)])
        m.setVerticalHeaderLabels([f"E{i}" for i in range(1, n + 1)])
        for i in range(n):
            it = QTableWidgetItem("—")
            it.setBackground(QColor("#f0f0f3"))
            m.setItem(i, i, it)

    def at_next_pair(self):
        r = self.at_run
        if not r:
            return
        if r["idx"] >= len(r["pairs"]):
            self.at_finish()
            return
        i, j = r["pairs"][r["idx"]]
        sa, sb = e_to_s(i), e_to_s(j)
        self.at_status.setText(f"Pair {r['idx'] + 1}/{len(r['pairs'])} · E{i} (S{sa}) → E{j} (S{sb})")
        err0 = self.mux_err
        self.ch["A"] = self.ch["B"] = -1
        if not (self.send(f"a{sa}") and self.send(f"b{sb}")):
            self.at_abort("could not send to the Arduino")
            return

        def ok():
            if self.mux_err > err0:
                self.at_abort(f"mux write failed at E{i} → E{j}")
            else:
                QTimer.singleShot(self.at_wait.value(), lambda: self.at_sweep(err0))
        self.at_poll(lambda: None if self.mux_err > err0 else (self.ch["A"] == sa and self.ch["B"] == sb),
                     ok, lambda m: self.at_abort(m), 3, f"no mux confirmation for E{i} → E{j}")

    def at_sweep(self, err0):
        if not self.at_run:
            return
        if self.mux_err > err0:
            self.at_abort("mux write failed")
            return
        self.start_sweep("pair")
        if not self.sweep_rid and self.at_run:
            self.at_abort("the sweep could not be started")

    def at_sweep_done(self, pts, stopped):
        r = self.at_run
        if not r:
            return
        if stopped:
            self.at_abort("sweep stopped")
            return
        good = [p for p in pts if math.isfinite(p.get("z0", float("nan")))]
        if not pts or len(good) != len(pts):
            self.at_abort("no valid impedance (zero magnitude — is the measurement path connected?)")
            return
        fs = [p["f"] for p in pts]
        if r["f"] is None:
            r["f"] = fs
        pair = r["pairs"][r["idx"]]
        d = r["res"].setdefault(pair, {"z": [], "zr": [], "raw": None, "gf": [p["gf"] for p in pts],
                                       "sc": self.sc_corr(fs[0]) is not None})
        cpx = lambda m, ph: complex(m * math.cos(math.radians(ph)), m * math.sin(math.radians(ph)))
        d["z"].append([cpx(p["z0"], p["ph0"]) for p in pts])
        d["zr"].append([cpx(p["zr"], p["phr"]) for p in pts])
        d["raw"] = [(p["re"], p["im"]) for p in pts]
        r["rep"] += 1
        self.at_prog.setValue(self.at_prog.value() + 1)
        if r["rep"] < r["R"]:
            QTimer.singleShot(30, lambda: self.at_sweep(self.mux_err))
            return
        mid = len(fs) // 2
        zm = sum(run[mid] for run in d["z"]) / len(d["z"])
        self.at_matrix.setItem(pair[0] - 1, pair[1] - 1, QTableWidgetItem(f"{abs(zm):.4g}"))
        r["idx"] += 1
        r["rep"] = 0
        self.at_next_pair()

    @staticmethod
    def at_stats(runs):
        n, L = len(runs), len(runs[0])
        mean = [sum(run[k] for run in runs) / n for k in range(L)]
        std = [math.sqrt(sum(abs(run[k] - mean[k]) ** 2 for run in runs) / (n - 1)) if n > 1 else 0.0
               for k in range(L)]
        return mean, std

    def at_finish(self, partial=False, why=""):
        r = self.at_run
        self.at_run = None
        self.send("off")
        done = [p for p in r["pairs"] if p in r["res"] and len(r["res"][p]["z"]) == r["R"]]
        if not done:
            self.at_status.setText("All Test aborted — nothing saved")
            self.at_refresh()
            return
        fs, n = r["f"], r["n"]
        mid = len(fs) // 2
        stats = {p: (self.at_stats(r["res"][p]["z"]), self.at_stats(r["res"][p]["zr"])[0]) for p in done}
        # reciprocity: Z(i→j) vs Z(j→i) at the middle frequency
        recip = []
        for (i, j) in done:
            if i < j and (j, i) in stats:
                a, b = stats[(i, j)][0][0][mid], stats[(j, i)][0][0][mid]
                mean = (abs(a) + abs(b)) / 2
                recip.append({"pair": f"E{i}-E{j}", "diff_ohm": abs(a - b),
                              "diff_pct": abs(a - b) / mean * 100 if mean else 0.0})
        worst = max(recip, key=lambda x: x["diff_pct"]) if recip else None
        folder = os.path.join(APP_DIR, "alltest", time.strftime("%Y%m%d_%H%M%S") +
                              f"_{re.sub(r'[^A-Za-z0-9_-]', '_', self.sc_hw.currentText())}_n{n}")
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "data.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["pair", "A_electrode", "B_electrode", "A_S", "B_S", "frequency_Hz", "Z_abs_ohm",
                            "phase_deg", "R_ohm", "X_ohm", "std_ohm", "Z_abs_before_shortcal_ohm",
                            "phase_before_shortcal_deg", "shortcal_applied", "raw_real_last", "raw_imag_last",
                            "gain_factor"])
                for idx, p in enumerate(done, 1):
                    (mean, std), before = stats[p]
                    d = r["res"][p]
                    for k, f in enumerate(fs):
                        z, zb = mean[k], before[k]
                        w.writerow([idx, p[0], p[1], e_to_s(p[0]), e_to_s(p[1]), f, f"{abs(z):.6g}",
                                    f"{math.degrees(math.atan2(z.imag, z.real)):.4f}", f"{z.real:.6g}",
                                    f"{z.imag:.6g}", f"{std[k]:.4g}", f"{abs(zb):.6g}",
                                    f"{math.degrees(math.atan2(zb.imag, zb.real)):.4f}", int(d["sc"]),
                                    d["raw"][k][0], d["raw"][k][1], f"{d['gf'][k]:.8g}"])
            with open(os.path.join(folder, f"matrix_Zabs_{fs[mid]:.0f}Hz.csv"), "w", newline="",
                      encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow([f"|Z| ohm at {fs[mid]:g} Hz (row = MUX A, column = MUX B)"] +
                           [f"E{j}" for j in range(1, n + 1)])
                for i in range(1, n + 1):
                    w.writerow([f"E{i}"] + ["" if (i, j) not in stats else f"{abs(stats[(i, j)][0][0][mid]):.6g}"
                                            for j in range(1, n + 1)])
            meta = {"test": "All Test", "time": r["time"], "duration_s": round(time.time() - r["t0"], 1),
                    "complete": not partial, "abort_reason": why, "hardware": self.sc_hw.currentText(),
                    "electrodes": n, "pairs_planned": len(r["pairs"]), "pairs_measured": len(done),
                    "sweeps_per_pair": r["R"], "map": "S1..S8 = E1..E8, S9 = E16 ... S16 = E9 (both muxes)",
                    "sweep_settings": self.sweep_settings(), "gain_factor": self.current_gf(),
                    "calibration": {k: v for k, v in (self.cal or {}).items() if k not in ("f", "gf", "sys")},
                    "shortcal": {"applied": any(r["res"][p]["sc"] for p in done),
                                 "table_time": self.short["time"] if self.short else None,
                                 "settings": self.short.get("settings") if self.short else None},
                    "middle_frequency_Hz": fs[mid], "reciprocity": recip, "worst_reciprocity": worst}
            with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as fh:
                json.dump(meta, fh, indent=1)
        except OSError as ex:
            QMessageBox.warning(self, "All Test", f"Could not save the results:\n{ex}")
            self.at_refresh()
            return
        self.at_last_dir = folder
        self.at_open_btn.setEnabled(True)
        txt = (f"{'Partial — ' + why + ' · ' if partial else ''}{len(done)}/{len(r['pairs'])} pairs measured in "
               f"{time.time() - r['t0']:.0f} s · saved to <b>{os.path.relpath(folder, APP_DIR)}</b>")
        if worst:
            txt += (f"<br>Reciprocity (A→B vs B→A at {fs[mid]:,.6g} Hz): worst {worst['pair']} "
                    f"{worst['diff_ohm']:.3g} Ω ({worst['diff_pct']:.2f}%)")
        self.at_sum.setText(txt)
        self.at_status.setText("All Test partial" if partial else "All Test complete")
        self.log(f"All Test {'stopped' if partial else 'complete'}: {len(done)} pairs saved to {folder}",
                 "err" if partial else "ok")
        self.at_refresh()

    def at_abort(self, why):
        r = self.at_run
        if not r:
            return
        if self.sc_run:
            self.sc_abort(why)
        if self.sweep_rid:
            try:
                self.bridge.call("stop")
            except RuntimeError:
                self.sweep_finished()
        self.log(f"All Test stopped: {why}.", "err")
        if r["check_only"] or not r["res"]:
            self.at_run = None
            if not r["check_only"]:
                self.send("off")
            self.at_status.setText(f"Stopped: {why}")
            self.at_refresh()
            return
        self.at_finish(partial=True, why=why)

    # ------------------------------------------------------------------ Wiring Test
    def lv_update(self):
        m = "AB"[self.lv_mux.currentIndex()]
        ch = self.lv_ch.currentData()
        code = ch - 1
        cfg = MUX[m]
        cells = []
        for sig, bit in zip(SIG_NAMES, cfg["bits"]):
            hi = True if sig == "EN" else bool(code & (1 << int(sig[1])))
            col = GREEN if hi else GREY
            cells.append(f"<tr><td><b>{sig}</b></td><td>{cfg['port']}{bit} (MCP pin {self.mcp_pin(cfg['port'], bit)})</td>"
                         f"<td>ADG1606 pin {ADG_PINS[sig]}</td><td style='color:{col}'><b>{'1 ≈ 3.3 V' if hi else '0 ≈ 0 V'}"
                         f"</b></td></tr>")
        conf = self.ch.get(m)
        now = (f"<span style='color:{GREEN}'>selected now (confirmed)</span>" if conf == ch else
               f"<span style='color:{GREY}'>not selected — press “Select on the mux”</span>")
        self.lv_lbl.setText(f"MUX {m} = S{ch}: code A3..A0 = <b style='font-family:Consolas'>{code:04b}</b> · "
                            f"D (pin {ADG_PINS['D']}) ↔ S{ch} (pin {S_PIN[ch]}) ≈ 5–15 Ω · {now}"
                            f"<table cellspacing=6>{''.join(cells)}</table>")

    def lv_select(self):
        m = "AB"[self.lv_mux.currentIndex()]
        self.mux_select(m, self.lv_ch.currentData())
        QTimer.singleShot(400, self.lv_update)

    # --- MCP pin test
    def pin_name(self, p):
        return (f"GPA{p}" if p < 8 else f"GPB{p - 8}"), self.mcp_pin("GPA" if p < 8 else "GPB", p % 8)

    def pin_role(self, p):
        port, bit = ("GPA", p) if p < 8 else ("GPB", p - 8)
        for m in "AB":
            if MUX[m]["port"] == port and bit in MUX[m]["bits"]:
                return f"MUX {m} {SIG_NAMES[MUX[m]['bits'].index(bit)]}"
        return "unused"

    def pt_start(self):
        if self.sc_run or self.at_run or self.wt_run:
            self.log("Wait for the running test to finish.", "err")
            return
        if not self.link.ser:
            QMessageBox.warning(self, "MCP pin test", "Connect the Arduino first (Multiplexer tab).")
            return
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.pt_sum.setText("Running…")
        QTimer.singleShot(250, lambda: self.send("pintest"))
        QTimer.singleShot(6000, lambda: self.pt_sum.text() == "Running…" and self.pt_sum.setText(
            f"<span style='color:{RED}'>No answer to 'pintest' — upload the new mux_test.ino "
            "(Multiplexer tab → Upload) and try again.</span>"))

    def pt_analyse(self, lines):
        pu, low, high = None, {}, {}
        for ln in lines:
            f = ln.split()
            try:
                if f[1] == "PULLUP":
                    pu = int(f[2]) | int(f[3]) << 8
                elif f[1] in ("LOW", "HIGH"):
                    (low if f[1] == "LOW" else high)[int(f[2])] = int(f[3]) | int(f[4]) << 8
            except (IndexError, ValueError):
                pass
        if pu is None or len(low) != 16 or len(high) != 16 or any(v < 0 for v in [pu, *low.values()]):
            self.pt_sum.setText(f"<span style='color:{RED}'>Incomplete answer from the Arduino "
                                "(MCP23017 not answering?).</span>")
            return
        out_only = {7, 15}          # GPA7 / GPB7: output-only on current MCP23017 parts, input reads are not valid
        bit = lambda w, p: (w >> p) & 1
        issues = {p: [] for p in range(16)}
        for p in range(16):
            name = self.pin_name(p)[0]
            if p not in out_only and not bit(pu, p):
                issues[p].append("reads LOW with pull-up → shorted to GND or to a line held low")
            for q in range(16):
                if q == p or q in out_only:
                    continue
                if bit(pu, q) and not bit(low[p], q):
                    issues[q].append(f"goes LOW when {name} is driven low → shorted to {name}")
            if not bit(high[p], p):
                issues[p].append("cannot drive HIGH → shorted to GND / another line")
            for q in range(16):
                if q != p and bit(high[p], q):
                    issues[q].append(f"goes HIGH when only {name} is high → shorted to {name} or to 3.3 V")
        bad_used = 0
        for p in range(16):
            name, dip = self.pin_name(p)
            role = self.pin_role(p)
            msgs = list(dict.fromkeys(issues[p]))
            ok = not msgs
            if not ok and role != "unused":
                bad_used += 1
            vals = [f"{name} (pin {dip})", role, "OK" if ok else "PROBLEM",
                    "; ".join(msgs) + ("  (input checks skipped: output-only pin)" if p in out_only else "")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 2:
                    it.setForeground(QColor(GREEN if ok else (RED if role != "unused" else ORANGE)))
                self.pt_table.setItem(p, c, it)
        if bad_used:
            self.pt_sum.setText(f"<span style='color:{RED}'><b>{bad_used} used pin(s) have a problem</b></span> — "
                                "see the table. A short between two lines makes both muxes pick wrong channels.")
            self.log(f"MCP pin test: {bad_used} used pin(s) with problems.", "err")
        else:
            self.pt_sum.setText(f"<span style='color:{GREEN}'><b>All used MCP23017 pins OK</b></span> — no shorts, "
                                "every pin drives high and low. If channels still fail, the fault is after the MCP "
                                "pin (wire / breadboard contact / ADG1606 pin): run test 2 and measure Live levels.")
            self.log("MCP pin test: all used pins OK.", "ok")

    # --- address-line matrix test
    def wt_start(self):
        if self.wt_run:
            self.wt_abort("stopped by user")
            return
        if self.sc_run or self.at_run or self.sweep_rid:
            self.log("Wait for the running test / sweep to finish.", "err")
            return
        if not self.link.ser or not self.ad_connected:
            QMessageBox.warning(self, "Address-line test", "Connect the Arduino and the AD5933 first.")
            return
        p = self.sweep_settings()
        if not p:
            return
        try:
            p.update(start=num(self.wt_freq.text()), delta=0.0, points=0)
            thr = None if self.wt_thr.text().strip().lower() in ("", "auto") else num(self.wt_thr.text())
        except ValueError:
            QMessageBox.warning(self, "Address-line test", "Frequency and threshold must be numbers (or 'auto').")
            return
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.cont_cb.setChecked(False)
        self.wt_run = {"i": 1, "j": 1, "mag": {}, "p": p, "thr": thr, "t0": time.time()}
        self.wt_table.clearContents()
        self.wt_prog.setRange(0, 256)
        self.wt_prog.setValue(0)
        self.wt_btn.setText("Stop")
        self.wt_sum.setText("Measuring…")
        self.log("Address-line test started (16 × 16).", "ad")
        QTimer.singleShot(250, self.wt_select)

    def wt_wait_for(self, cond, ok, why, timeout=3.0):
        run, t0 = self.wt_run, time.time()

        def tick():
            if self.wt_run is not run:
                return
            if cond():
                ok()
            elif time.time() - t0 > timeout:
                self.wt_abort(why)
            else:
                QTimer.singleShot(20, tick)
        tick()

    def wt_select(self):
        r = self.wt_run
        if not r:
            return
        i, j = r["i"], r["j"]
        err0 = self.mux_err
        cmds = []
        if self.ch["A"] != i:
            self.ch["A"] = -1
            cmds.append(f"a{i}")
        if self.ch["B"] != j:
            self.ch["B"] = -1
            cmds.append(f"b{j}")
        for c in cmds:
            if not self.send(c):
                self.wt_abort("could not send to the Arduino")
                return
        self.wt_wait_for(lambda: self.mux_err > err0 or (self.ch["A"] == i and self.ch["B"] == j),
                         lambda: self.wt_abort(f"mux write failed at A=S{i}, B=S{j}") if self.mux_err > err0
                         else QTimer.singleShot(self.wt_wait.value(), self.wt_measure),
                         f"no mux confirmation for A=S{i}, B=S{j}")

    def wt_measure(self):
        r = self.wt_run
        if not r:
            return
        got = {}

        def on_msg(m):
            if "point" in m:
                got["v"] = m["point"]
            elif m.get("done") or m.get("ok") is False:
                self.sweep_rid = None
                if self.wt_run is not r:
                    return
                if m.get("ok") is False or "v" not in got:
                    self.wt_abort("AD5933: " + str(m.get("error", "no data")))
                    return
                _, _, re_, im = got["v"]
                self.wt_point(math.hypot(re_, im))
        try:
            self.sweep_rid = self.bridge.call("sweep", on_msg, stream=True, **r["p"])
        except RuntimeError as ex:
            self.wt_abort(str(ex))

    def wt_point(self, mag):
        r = self.wt_run
        i, j = r["i"], r["j"]
        r["mag"][(i, j)] = mag
        it = QTableWidgetItem(f"{mag:.0f}")
        it.setTextAlignment(Qt.AlignCenter)
        self.wt_table.setItem(i - 1, j - 1, it)
        self.wt_prog.setValue(len(r["mag"]))
        j += 1
        if j > 16:
            i, j = i + 1, 1
        if i > 16:
            self.wt_finish()
            return
        r["i"], r["j"] = i, j
        self.wt_select()

    def wt_abort(self, why):
        if not self.wt_run:
            return
        self.wt_run = None
        if self.sweep_rid:
            try:
                self.bridge.call("stop")
            except RuntimeError:
                pass
            self.sweep_rid = None
        self.send("off")
        self.wt_btn.setText("Run address-line test (256 points)")
        self.wt_sum.setText(f"<span style='color:{RED}'>Stopped: {why}</span>")
        self.log(f"Address-line test stopped: {why}.", "err")

    @staticmethod
    def wt_models():
        """Fault models for one mux: (description, f(code) -> code or None)."""
        ms = [("OK", lambda c: c), ("EN never high (all switches open)", lambda c: None)]
        for k in range(4):
            ms.append((f"A{k} stuck LOW (never reaches 1)", lambda c, k=k: c & ~(1 << k)))
            ms.append((f"A{k} stuck HIGH (never reaches 0)", lambda c, k=k: c | (1 << k)))
        for k in range(4):
            for l in range(k + 1, 4):
                ms.append((f"A{k} and A{l} swapped",
                           lambda c, k=k, l=l: (c & ~((1 << k) | (1 << l))) | (((c >> k) & 1) << l) | (((c >> l) & 1) << k)))
        return ms

    def wt_finish(self):
        r, self.wt_run = self.wt_run, None
        self.send("off")
        self.wt_btn.setText("Run address-line test (256 points)")
        mag = r["mag"]
        vals = sorted(mag.values())
        thr = r["thr"] if r["thr"] else max(30.0, 0.25 * vals[-16:][len(vals[-16:]) // 2])
        sig = {k: v >= thr for k, v in mag.items()}
        for (i, j), on in sig.items():
            it = self.wt_table.item(i - 1, j - 1)
            if not it:
                continue
            exp = i == j
            col = "#d4f5dc" if on and exp else "#ffd6d3" if exp else "#ffe2b8" if on else "#ffffff"
            it.setBackground(QColor(col))
        # best fault-model pair
        models = self.wt_models()
        best = None
        for na, fa in models:
            ca = [fa(i - 1) for i in range(1, 17)]
            for nb, fb in models:
                cb = [fb(j - 1) for j in range(1, 17)]
                miss = sum(1 for i in range(16) for j in range(16)
                           if ((ca[i] is not None and ca[i] == cb[j]) != sig[(i + 1, j + 1)]))
                cost = miss + (0 if na == "OK" else 0.5) + (0 if nb == "OK" else 0.5)
                if best is None or cost < best[0]:
                    best = (cost, miss, na, nb, ca, cb)
        _, miss, na, nb, ca, cb = best
        lines = []
        if na == "OK" and nb == "OK" and miss == 0:
            lines.append(f"<span style='color:{GREEN}'><b>All address lines and switch paths OK</b></span> — "
                         "every Si connects only to Si.")
        else:
            for m, n in (("A", na), ("B", nb)):
                if n != "OK":
                    k = n[1] if n.startswith("A") else None
                    where = ""
                    if k is not None and k.isdigit():
                        bitn = MUX[m]["bits"][1 + int(k)]
                        port = MUX[m]["port"]
                        where = (f" — check {port}{bitn} (MCP pin {self.mcp_pin(port, bitn)}) → ADG1606 "
                                 f"A{k} (pin {ADG_PINS['A' + k]}) on MUX {m}")
                    lines.append(f"<span style='color:{RED}'><b>MUX {m}: {n}</b></span>{where}")
            # what the model does not explain = path faults on single channels
            pred = lambda i, j: ca[i - 1] is not None and ca[i - 1] == cb[j - 1]
            nopath = [c for c in range(1, 17) if pred(c, c) and not sig[(c, c)]]
            extra = [(i, j) for i in range(1, 17) for j in range(1, 17) if sig[(i, j)] and not pred(i, j)]
            if nopath:
                lines.append(f"<span style='color:{RED}'><b>No signal on S{', S'.join(map(str, nopath))}</b></span> "
                             "although addressing explains it — open S pin / electrode link between the two muxes "
                             f"(ADG1606 pins {', '.join(str(S_PIN[c]) for c in nopath)}).")
            if extra:
                lines.append(f"<span style='color:{ORANGE}'>Unexpected signal at "
                             + ", ".join(f"A S{i}/B S{j}" for i, j in extra[:12])
                             + (" …" if len(extra) > 12 else "") + " — two electrode nodes touching?</span>")
            wrong = [f"MUX {m} S{c + 1} → S{x + 1}" for m, cc in (("A", ca), ("B", cb))
                     for c, x in enumerate(cc) if x is not None and x != c]
            if wrong:
                lines.append("Channels that land on the wrong switch: " + ", ".join(wrong[:16])
                             + (" …" if len(wrong) > 16 else ""))
        lines.append(f"<span style='color:{GREY}'>Threshold {thr:.0f} (raw magnitude) · model mismatch {miss}/256 · "
                     f"{time.time() - r['t0']:.0f} s · green = expected signal, red = missing, "
                     "orange = signal where none should be</span>")
        self.wt_sum.setText("<br>".join(lines))
        self.log("Address-line test: " + re.sub("<[^>]+>", "", lines[0]), "ok" if "OK" in lines[0] else "err")

    # ------------------------------------------------------------------ charts
    def fit(self, ch, xs, ys):
        xs = [x for x in xs if math.isfinite(x)]
        ys = [y for y in ys if math.isfinite(y)]
        if not xs or not ys:
            return
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        if x1 == x0:
            x0, x1 = x0 - 1, x1 + 1
        pad = (y1 - y0) * 0.08 or abs(y0) * 0.05 or 1
        ch["ax"].setRange(x0, x1)
        ch["ay"].setRange(y0 - pad, y1 + pad)

    def fit_series(self, ch):
        xs, ys = [], []
        for s in ch["s"] + ([ch["th"]] if ch["th"].isVisible() else []):
            for p in s.points():
                xs.append(p.x())
                ys.append(p.y())
        self.fit(ch, xs, ys)

    def redraw_theory(self):
        if not hasattr(self, "ch_z"):
            return
        show = self.theory_cb.isChecked()
        for ch in (self.ch_z, self.ch_ph, self.ch_raw, self.ch_gf):
            ch["th"].clear()
            ch["th"].setVisible(False)
        if show:
            p = self.sweep_params
            if p is None:
                try:
                    p = dict(start=num(self.e_start.text()), delta=num(self.e_delta.text()),
                             points=self.sb_points.value())
                except ValueError:
                    p = None
            if p:
                try:
                    zs, ps = [], []
                    for k in range(p["points"] + 1):
                        f = p["start"] + k * p["delta"]
                        z = self.zcal(f)
                        zs.append(QPointF(f, abs(z)))
                        ps.append(QPointF(f, math.degrees(math.atan2(z.imag, z.real))))
                    self.ch_z["th"].replace(zs)
                    self.ch_ph["th"].replace(ps)
                    self.ch_z["th"].setVisible(True)
                    self.ch_ph["th"].setVisible(True)
                except (ValueError, ZeroDivisionError):
                    pass
        self.ch_raw["th"].setVisible(False)
        self.ch_gf["th"].setVisible(False)
        for ch in (self.ch_z, self.ch_ph):
            self.fit_series(ch)

    def redraw(self):
        self.redraw_theory()

    # ------------------------------------------------------------------ export
    def export_csv(self):
        if not self.points:
            QMessageBox.information(self, "Export", "No sweep data yet.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export impedance data",
                                              os.path.join(APP_DIR, time.strftime("sweep_%Y%m%d_%H%M%S.csv")),
                                              "CSV (*.csv)")
        if not path:
            return
        p = self.sweep_params or {}
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([f"# AD5933 sweep {time.strftime('%Y-%m-%d %H:%M:%S')}  kind={self.sweep_kind}"])
            w.writerow([f"# start={p.get('start')} delta={p.get('delta')} increments={p.get('points')} "
                        f"settle={p.get('settle')}x{p.get('settle_mult')} mclk={p.get('mclk')} "
                        f"range={p.get('range')} pga=x{p.get('pga')} ext_clock={p.get('ext_clock')}"])
            if self.cal:
                w.writerow([f"# calibration: {self.cal.get('type')} R1={self.cal.get('r1')} C1={self.cal.get('c1')} "
                            f"R2={self.cal.get('r2')} mode={'mid' if self.cal_mid.isChecked() else 'multi'} "
                            f"GF_mid={self.cal['gf_mid']:.10g}"])
            if self.tare:
                w.writerow([f"# zero (tare) applied at {self.tare['time']}: Impedance/Phase = Z - Z0; "
                            "untared values in the last two columns"])
            if self.sweep_kind == "measure" and self.sc_active():
                sh = self.short
                w.writerow([f"# ShortCal applied: Z = Z_meas - (Z0(E{self.sweep_elec[0]}) + Z0(E{self.sweep_elec[1]}))/2; "
                            f"table {sh['time']} hardware={sh['hardware']} N={sh['n']}"])
            w.writerow([f"# electrodes: MUX A = E{self.sweep_elec[0]}  MUX B = E{self.sweep_elec[1]} (0 = off)"])
            w.writerow(["Frequency (Hz)", "Impedance (Ohm)", "Phase (deg)", "Real", "Imaginary", "Magnitude",
                        "Raw phase (deg)", "Gain factor", "Impedance untared (Ohm)", "Phase untared (deg)",
                        "Impedance before ShortCal (Ohm)", "Phase before ShortCal (deg)"])
            for pt in self.points:
                w.writerow([pt["f"], pt.get("z", ""), pt.get("ph", ""), pt["re"], pt["im"], f"{pt['mag']:.4f}",
                            f"{pt['raw']:.4f}", pt.get("gf", ""), pt.get("z0", ""), pt.get("ph0", ""),
                            pt.get("zr", ""), pt.get("phr", "")])
        self.log(f"Exported {len(self.points)} points to {path}", "ok")

    # ------------------------------------------------------------------ defaults
    def settings_widgets(self):
        """name -> widget for every setting that 'Save as default' remembers."""
        return {
            "start": self.e_start, "delta": self.e_delta, "increments": self.sb_points,
            "settle": self.sb_settle, "settle_mult": self.settle_mult,
            "internal_clock": self.clk_int, "mclk": self.e_mclk, "range": self.range_cb, "pga": self.pga_cb,
            "cal_type": self.cal_type, "r1": self.e_r1, "c1": self.e_c1, "r2": self.e_r2,
            "multi_point": self.cal_multi, "theory": self.theory_cb, "invert_phase": self.invert_cb,
            "continuous": self.cont_cb, "simulation": self.sim_cb,
            "board": self.board_cb, "scan_delay": self.delay_sb,
            "electrodes": self.sb_elec, "rfb": self.e_rfb, "sc_sweeps": self.sb_sc_n, "sc_wait": self.sb_sc_wait,
            "sc_std_limit": self.e_sc_std, "sc_median_limit": self.e_sc_med, "sc_apply": self.sc_apply_cb,
            "sc_smooth": self.sc_smooth_cb,
            "verify_ohm": self.e_verify,
            "at_sweeps": self.at_reps, "at_wait": self.at_wait, "at_shortcal_first": self.at_sc_cb,
        }

    def get_settings(self):
        out = {}
        for k, wdg in self.settings_widgets().items():
            if isinstance(wdg, QLineEdit):
                out[k] = wdg.text()
            elif isinstance(wdg, QComboBox):
                out[k] = wdg.currentIndex()
            elif isinstance(wdg, QSpinBox):
                out[k] = wdg.value()
            else:
                out[k] = wdg.isChecked()
        out["hardware"] = self.sc_hw.currentText()
        out["port"] = self.port_name()
        out["tab"] = self.tabs.currentIndex()
        return out

    def apply_settings(self, d):
        for k, wdg in self.settings_widgets().items():
            if k not in d:
                continue
            v = d[k]
            try:
                if isinstance(wdg, QLineEdit):
                    wdg.setText(str(v))
                elif isinstance(wdg, QComboBox):
                    if 0 <= int(v) < wdg.count():
                        wdg.setCurrentIndex(int(v))
                elif isinstance(wdg, QSpinBox):
                    wdg.setValue(int(v))
                elif isinstance(wdg, QRadioButton):
                    (wdg if v else {self.clk_int: self.clk_ext, self.cal_multi: self.cal_mid}[wdg]).setChecked(True)
                else:
                    wdg.setChecked(bool(v))
            except (ValueError, TypeError, KeyError):
                pass
        port = d.get("port")
        if port:
            for i in range(self.port_cb.count()):
                if self.port_cb.itemText(i).split(" — ")[0] == port:
                    self.port_cb.setCurrentIndex(i)
        if d.get("hardware"):
            self.sc_hw.setCurrentText(str(d["hardware"]))
        if isinstance(d.get("tab"), int):
            self.tabs.setCurrentIndex(d["tab"])
        self.update_cal_fields()
        self.update_range_lbl()

    def save_defaults(self):
        d = self.get_settings()
        if self.cal:
            ans = QMessageBox.question(self, "Save as default",
                                       "Also save the current calibration (gain factor) as default?\n\n"
                                       "Only do this if the same calibration setup and settings will be used.",
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans == QMessageBox.Yes:
                d["calibration"] = self.cal
        else:
            try:
                if num(self.e_gf.text()) > 0:
                    d["manual_gf"] = self.e_gf.text()
            except ValueError:
                pass
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
                json.dump(d, fh, indent=1)
        except OSError as ex:
            QMessageBox.warning(self, "Save as default", f"Could not save:\n{ex}")
            return
        self.log(f"Settings saved as default ({os.path.basename(SETTINGS_FILE)}) — loaded automatically at start.", "ok")

    def load_defaults(self):
        if not os.path.isfile(SETTINGS_FILE):
            return
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError) as ex:
            self.log(f"Could not read default settings: {ex}", "err")
            return
        self.apply_settings(d)
        cal = d.get("calibration")
        if cal and cal.get("f") and len(cal["f"]) == len(cal["gf"]) == len(cal["sys"]):
            self.cal = cal
            self.e_gf.setText(f"{cal['gf_mid']:.10g}")
            self.cal_info.setText(f"Default calibration from {cal.get('time', '?')} · GF {cal['gf_mid']:.6g} · "
                                  f"{len(cal['f'])} points · {cal.get('type', '')}")
        elif d.get("manual_gf"):
            self.e_gf.setText(d["manual_gf"])
        self.log("Default settings loaded.", "sys")

    def restore_factory(self):
        if QMessageBox.question(self, "Restore factory settings",
                                "Reset all settings to the built-in values and delete the saved default?") \
                != QMessageBox.Yes:
            return
        self.apply_settings(self.factory)
        try:
            os.remove(SETTINGS_FILE)
        except OSError:
            pass
        self.log("Factory settings restored; saved default removed.", "sys")

    # ------------------------------------------------------------------
    def closeEvent(self, e):
        try:
            if self.ad_connected:
                self.bridge.call("disconnect")
                time.sleep(0.2)
        except RuntimeError:
            pass
        self.bridge.stop()
        self.link.close()
        e.accept()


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
