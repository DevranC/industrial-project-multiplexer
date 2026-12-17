"""
All Test page: connection checks and all-pairs electrode measurement - mixed into the main window.
"""

import csv
import json
import math
import os
import re
import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from config import APP_DIR, BLUE, GREEN, GREY, ORANGE, RED, e_to_s
from eidors_export import write_eidors
from calibration import num
from widgets import Dot, button, card, row


class AllTestMixin:
    """Methods of the main window (self = Main)."""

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
        if self.at_run or self.sc_run or self.sweep_rid or self.wt_run or self.et_run:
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
            try:                                       # EIDORS-ready copy (see eidors_tools/README.txt)
                write_eidors(folder, n, fs, [{p: stats[p][0][0] for p in done}],
                             {"test": "All Test", "time": r["time"], "hardware": meta["hardware"],
                              "shortcal_applied": meta["shortcal"]["applied"]})
            except (OSError, ValueError) as ex:
                self.log(f"EIDORS export failed: {ex}", "err")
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
