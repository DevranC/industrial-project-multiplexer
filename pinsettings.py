"""
Pin settings: which MCP23017 pin drives each ADG1606 control input (EN, A0-A3) of both multiplexers - mixed into
the main window. The map lives in config.MUX_PINS (saved to pin_map.json with 'Save as default') and the Arduino
keeps its own copy in EEPROM; the app checks it after every connection and sends the map when it differs.
With the default map everything behaves exactly as with the fixed tables before.
"""

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QSpinBox, QVBoxLayout,
)

import config
from config import ADG_PINS, ADG_PINS_DEFAULT, MUX_PINS, MUX_PINS_DEFAULT, SIG_NAMES, mcp_dip, mcp_name, pin_map_problem
from widgets import GLASS_PAD, GlassFrame, button

GREEN, RED = "#34c759", "#ff3b30"


class PinDialog(QDialog):
    """Assign an MCP23017 pin to every control input of MUX A and MUX B."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Pin settings")
        self.setObjectName("page")
        self.setStyleSheet("QDialog#page { background: #e9ebf0; }")
        self.setMinimumWidth(820)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(10)
        t = QLabel("Pin settings")
        t.setObjectName("bigTitle")
        v.addWidget(t)
        sub = QLabel("Which MCP23017 pin drives each control input of the two ADG1606 multiplexers. Any pin of "
                     "port A or B can be used, each pin only once. The Arduino stores the map in its EEPROM; "
                     "the Multiplexer cards, the Wiring Test and all measurements follow it.")
        sub.setObjectName("cardSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.combos = {}
        for m in "AB":
            c = GlassFrame()
            g = QGridLayout(c)
            g.setContentsMargins(18 + GLASS_PAD, 14 + GLASS_PAD, 18 + GLASS_PAD, 14 + GLASS_PAD)
            g.setHorizontalSpacing(12)
            g.setVerticalSpacing(8)
            head = QLabel(f"Multiplexer {m}")
            head.setObjectName("cardTitle")
            g.addWidget(head, 0, 0, 1, 3)
            for col, txt in enumerate(("Input", "MCP23017 pin", "ADG1606 pin")):
                h = QLabel(txt)
                h.setObjectName("hint")
                g.addWidget(h, 1, col)
            for k, sig in enumerate(SIG_NAMES):
                name = QLabel(f"<b>{sig}</b>")
                cb = QComboBox()
                for p in range(16):
                    cb.addItem(f"{mcp_name(p)}  ·  pin {mcp_dip(p)}", p)
                cb.setCurrentIndex(MUX_PINS[m][k])
                cb.currentIndexChanged.connect(lambda *_: self.validate())
                self.combos[(m, k)] = cb
                adg = QLabel()
                adg.setObjectName("hint")
                self.combos[(m, k, "adg")] = adg
                g.addWidget(name, 2 + k, 0)
                g.addWidget(cb, 2 + k, 1)
                g.addWidget(adg, 2 + k, 2)
            cards.addWidget(c, 1)

        # ADG1606 package pins (same for both chips)
        c = GlassFrame()
        g = QGridLayout(c)
        g.setContentsMargins(18 + GLASS_PAD, 14 + GLASS_PAD, 18 + GLASS_PAD, 14 + GLASS_PAD)
        g.setVerticalSpacing(8)
        head = QLabel("ADG1606 package")
        head.setObjectName("cardTitle")
        g.addWidget(head, 0, 0, 1, 2)
        note = QLabel("Pin numbers for the wiring tables\n(TSSOP-28 by default)")
        note.setObjectName("hint")
        g.addWidget(note, 1, 0, 1, 2)
        self.adg = {}
        for k, sig in enumerate(SIG_NAMES + ["D"]):
            sb = QSpinBox()
            sb.setRange(1, 64)
            sb.setValue(ADG_PINS[sig])
            sb.setMaximumWidth(90)
            sb.valueChanged.connect(lambda *_: self.validate())
            self.adg[sig] = sb
            g.addWidget(QLabel(f"<b>{sig}</b>"), 2 + k, 0)
            g.addWidget(sb, 2 + k, 1)
        cards.addWidget(c, 0)
        v.addLayout(cards)

        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setTextFormat(Qt.RichText)
        v.addWidget(self.msg)

        bar = QHBoxLayout()
        bar.addWidget(button("Restore defaults", "flat", self.restore))
        bar.addStretch(1)
        bar.addWidget(button("Cancel", cb=self.reject))
        self.apply_btn = button("Apply", cb=lambda: self.commit(save=False))
        self.save_btn = button("Save as default", "primary", lambda: self.commit(save=True))
        bar.addWidget(self.apply_btn)
        bar.addWidget(self.save_btn)
        v.addLayout(bar)
        self.validate()

    def current(self):
        return ({m: [self.combos[(m, k)].currentData() for k in range(5)] for m in "AB"},
                {s: sb.value() for s, sb in self.adg.items()})

    def validate(self):
        mp, adg = self.current()
        prob = pin_map_problem(mp)
        used = [p for m in "AB" for p in mp[m]]
        for m in "AB":
            for k, sig in enumerate(SIG_NAMES):
                cb = self.combos[(m, k)]
                dup = used.count(mp[m][k]) > 1
                cb.setStyleSheet("QComboBox { border: 1px solid #ff3b30; }" if dup else "")
                self.combos[(m, k, "adg")].setText(f"pin {adg[sig]}")
        changed = mp != MUX_PINS_DEFAULT
        if prob:
            self.msg.setText(f"<span style='color:{RED}'>Not possible: {prob}. Every control input needs its own "
                             "MCP23017 pin.</span>")
        elif changed:
            self.msg.setText("<span style='color:#6e6e73'>Different from the breadboard defaults. After saving, the "
                             "app sends the map to the Arduino (sketch with pin settings needed) and both "
                             "multiplexers are switched off once.</span>")
        else:
            self.msg.setText(f"<span style='color:{GREEN}'>Breadboard defaults.</span>")
        self.apply_btn.setEnabled(not prob)
        self.save_btn.setEnabled(not prob)

    def restore(self):
        for m in "AB":
            for k in range(5):
                self.combos[(m, k)].setCurrentIndex(MUX_PINS_DEFAULT[m][k])
        for s, sb in self.adg.items():
            sb.setValue(ADG_PINS_DEFAULT[s])

    def commit(self, save):
        mp, adg = self.current()
        if pin_map_problem(mp):
            return
        if self.win.sc_run or self.win.at_run or self.win.wt_run or getattr(self.win, "et_run", None):
            QMessageBox.warning(self, "Pin settings", "Wait for the running test to finish.")
            return
        for m in "AB":
            MUX_PINS[m][:] = mp[m]
        ADG_PINS.update(adg)
        if save:
            try:
                config.save_pin_map()
            except OSError as ex:
                QMessageBox.warning(self, "Pin settings", f"Could not save:\n{ex}")
                return
        self.win.pins_refresh_ui()
        self.win.log("Pin map " + ("saved: " if save else "applied: ") + self.win.pins_text(), "ok")
        self.win.pins_sync()
        self.accept()


class PinSettingsMixin:
    """Methods of the main window (self = Main)."""

    def open_pin_settings(self):
        PinDialog(self).exec()

    @staticmethod
    def pins_text(mp=None):
        mp = mp or MUX_PINS
        return " · ".join(f"MUX {m}: " + ", ".join(f"{s}={mcp_name(p)}" for s, p in zip(SIG_NAMES, mp[m]))
                          for m in "AB")

    def pins_refresh_ui(self):
        for m in "AB":
            self.mux_cards[m].refresh_pins()
        if hasattr(self, "wt_fill_reference"):
            self.wt_fill_reference()
        if hasattr(self, "lv_lbl"):
            self.lv_update()

    def pins_sync(self):
        """Ask the Arduino for its pin map; the reply is handled in pins_on_reply."""
        if not self.link.ser:
            return
        self.pins_state = "query"
        self.send("pins")

    def pins_on_reply(self, line):
        """'PINS A en a0 a1 a2 a3 B en a0 a1 a2 a3' from the sketch."""
        f = line.split()
        try:
            fw = {"A": [int(x) for x in f[2:7]], "B": [int(x) for x in f[8:13]]}
        except (ValueError, IndexError):
            return
        state = getattr(self, "pins_state", None)
        self.pins_state = None
        if fw == {m: list(MUX_PINS[m]) for m in "AB"}:
            if state == "set":
                self.log("Arduino pin map updated and stored in its EEPROM.", "ok")
            return
        if state == "query":
            self.pins_state = "set"
            self.send("pins a " + " ".join(map(str, MUX_PINS["A"])) + " b " + " ".join(map(str, MUX_PINS["B"])))
        else:
            self.log("The Arduino reports a different pin map: " + self.pins_text(fw), "err")

    def pins_old_sketch(self):
        """The sketch does not know 'pins' (uploaded before this feature)."""
        self.pins_state = None
        if {m: list(MUX_PINS[m]) for m in "AB"} == MUX_PINS_DEFAULT:
            self.log("The Arduino runs an older sketch with fixed pins. They are the defaults, so everything works as "
                     "before; upload the new sketch (Multiplexer tab → Upload) to be able to change the pins.", "sys")
            return
        self.log("The Arduino sketch does not support pin settings - it keeps using the default pins until the new "
                 "sketch is uploaded.", "err")

        def ask():
            if QMessageBox.question(
                    self, "Pin settings", "The Arduino runs an older sketch with fixed pins, so the new pin settings "
                                          "are not used yet.\n\nUpload the new sketch now? (The serial connection is "
                                          "closed for the upload and reopened afterwards.)") == QMessageBox.Yes:
                self.build(upload=True)
        QTimer.singleShot(0, ask)
