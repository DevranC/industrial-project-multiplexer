"""
UI building blocks: style sheet, glass cards, buttons, status dots, the multiplexer card.
"""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSpinBox, QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QTabBar, QVBoxLayout, QWidget,
)

from config import GREEN, GREY, MUX_PINS, SIG_NAMES, S_PIN, mcp_name, mux_word, s_to_e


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


class MuxCard(GlassFrame):
    def __init__(self, name, win):
        super().__init__()
        self.name, self.win = name, win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16 + GLASS_PAD, 14 + GLASS_PAD, 16 + GLASS_PAD, 14 + GLASS_PAD)
        lay.setSpacing(10)

        head = QLabel(f"Multiplexer {name}")
        head.setObjectName("cardTitle")
        sub = QLabel()
        sub.setObjectName("cardSub")
        self.sub = sub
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
            p = Pill(s, mcp_name(MUX_PINS[name][i]))
            g.addWidget(p)
            self.pills.append(p)
        lay.addWidget(pills)
        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.info)
        self.refresh_pins()

    def refresh_pins(self):
        """Labels follow the pin map (Pin settings)."""
        pins = MUX_PINS[self.name]
        ports = sorted({"A" if p < 8 else "B" for p in pins})
        self.sub.setText(f"ADG1606 · MCP23017 port{'s' if len(ports) > 1 else ''} {' + '.join(ports)}")
        for p, pin in zip(self.pills, pins):
            p.setText(f"{p.text().split(chr(10))[0]}\n{mcp_name(pin)}")
        self.show_state(self.combo.currentData() or 0)

    def port_text(self, val):
        """The port byte(s) this mux uses, as written to the MCP23017."""
        pins = MUX_PINS[self.name]
        out = []
        for port, shift in (("GPA", 0), ("GPB", 8)):
            if any((p >= 8) == (shift == 8) for p in pins):
                b = (val >> shift) & 0xFF
                out.append(f"{port} = <span style='font-family:Consolas'>{b:08b}</span> (0x{b:02X})")
        return " · ".join(out)

    def show_state(self, ch):
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(ch)
        self.combo.blockSignals(False)
        pins = MUX_PINS[self.name]
        val = mux_word(self.name, ch)
        for i, p in enumerate(self.pills):
            p.set(bool(val & (1 << pins[i])))
        if ch == 0:
            self.state.setText(f'<span style="color:{GREY}">●</span> <b>Off</b>')
            self.info.setText(f"{self.port_text(val)} · all switches open (OL)")
        else:
            self.state.setText(f'<span style="color:{GREEN}">●</span> <b>S{ch}</b> · E{s_to_e(ch)}')
            self.info.setText(f"A3..A0 = <span style='font-family:Consolas'>{ch - 1:04b}</span> · {self.port_text(val)}<br>"
                              f"Measure D (pin 28) ↔ S{ch} (pin {S_PIN[ch]}): ≈ 5–15 Ω, other S = OL")
