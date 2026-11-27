"""
Wiring Test page: MCP23017 pin test and mux address-line test - mixed into the main window.
"""

import math
import re
import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from config import ADG_PINS, GREEN, GREY, MUX_PINS, ORANGE, RED, SIG_NAMES, S_PIN, mcp_dip, mcp_name, s_to_e
from calibration import num
from widgets import button, card, row


class WiringTestMixin:
    """Methods of the main window (self = Main)."""

    # ------------------------------------------------------------------ Wiring Test page
    @staticmethod
    def mcp_pin(port, bit):
        """GPA0..7 = DIP pins 21..28, GPB0..7 = DIP pins 1..8."""
        return (21 if port == "GPA" else 1) + bit

    def wiring_rows(self):
        """[(mux, signal, 'GPA4', mcp DIP pin, ADG1606 pin)] from the current pin map."""
        return [(m, sig, mcp_name(p), mcp_dip(p), ADG_PINS[sig])
                for m in "AB" for sig, p in zip(SIG_NAMES, MUX_PINS[m])]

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
        c, l = card("Wiring reference", "What every control line must be connected to (from the Pin settings). "
                                        "MCP23017 = DIP-28 pins, ADG1606 = package pins as set there.")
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
        self.wt_ref_table, self.wt_ref_extra = t, extra
        self.wt_fill_reference()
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

    def wt_fill_reference(self):
        """(Re)fill the wiring reference table from the pin map."""
        t = self.wt_ref_table
        rows = self.wiring_rows()
        for r, (m, sig, gp, dip, adg) in enumerate(rows):
            for col, v in enumerate([f"MUX {m} · {sig}", f"{gp} (pin {dip})", f"pin {adg}",
                                     "1 = switches on" if sig == "EN" else f"address bit {sig[1]}"]):
                t.setItem(r, col, QTableWidgetItem(v))
        for r, vals in enumerate(self.wt_ref_extra, len(rows)):
            if vals[0] == "ADG1606 D":
                vals = (vals[0], vals[1], f"pin {ADG_PINS['D']}", vals[3])
            for col, v in enumerate(vals):
                t.setItem(r, col, QTableWidgetItem(v))

    # ------------------------------------------------------------------ Wiring Test
    def lv_update(self):
        m = "AB"[self.lv_mux.currentIndex()]
        ch = self.lv_ch.currentData()
        code = ch - 1
        cells = []
        for sig, p in zip(SIG_NAMES, MUX_PINS[m]):
            hi = True if sig == "EN" else bool(code & (1 << int(sig[1])))
            col = GREEN if hi else GREY
            cells.append(f"<tr><td><b>{sig}</b></td><td>{mcp_name(p)} (MCP pin {mcp_dip(p)})</td>"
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
        for m in "AB":
            if p in MUX_PINS[m]:
                return f"MUX {m} {SIG_NAMES[MUX_PINS[m].index(p)]}"
        return "unused"

    def pt_start(self):
        if self.sc_run or self.at_run or self.wt_run or self.et_run:
            self.log("Wait for the running test to finish.", "err")
            return
        if not self.link.ser:
            QMessageBox.warning(self, "MCP pin test", "Connect the Arduino first (Multiplexer tab).")
            return
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.pt_sum.setText("Running…")
        self.pt_result = None                       # True / False once the Arduino answered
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
            self.pt_result = False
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
        self.pt_result = not bad_used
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
        if self.sc_run or self.at_run or self.sweep_rid or self.et_run:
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
        self.wt_result = None                       # True / False when the test ends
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
        self.wt_result = False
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
        self.wt_result = na == "OK" and nb == "OK" and miss == 0
        _pred = lambda i, j: ca[i - 1] is not None and ca[i - 1] == cb[j - 1]
        self.wt_detail = {"addr_ok": na == "OK" and nb == "OK", "mux_a": na, "mux_b": nb, "mag": dict(mag),
                          "nopath": [c for c in range(1, 17) if _pred(c, c) and not sig[(c, c)]],
                          "extra": [(i, j) for i in range(1, 17) for j in range(1, 17)
                                    if sig[(i, j)] and not _pred(i, j)]}
        if na == "OK" and nb == "OK" and miss == 0:
            lines.append(f"<span style='color:{GREEN}'><b>All address lines and switch paths OK</b></span> — "
                         "every Si connects only to Si.")
        else:
            for m, n in (("A", na), ("B", nb)):
                if n != "OK":
                    k = n[1] if n.startswith("A") else None
                    where = ""
                    if k is not None and k.isdigit():
                        pn = MUX_PINS[m][1 + int(k)]
                        where = (f" — check {mcp_name(pn)} (MCP pin {mcp_dip(pn)}) → ADG1606 "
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
