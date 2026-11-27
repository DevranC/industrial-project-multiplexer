"""
Main window: page layout, Arduino / mux control, AD5933 sweeps, gain-factor calibration,
charts, export and default settings. ShortCal, All Test and Wiring Test are mixed in.
"""

import csv
import json
import math
import os
import re
import shutil
import time

import serial.tools.list_ports
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtCore import QMargins, QPointF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QDoubleSpinBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QRadioButton, QScrollArea,
    QSizePolicy, QSpinBox, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from config import (
    AD_REGS, APP_DIR, BAUD, BLUE, BOARDS, CAL_TYPES, GREEN, GREY, HW_TAGS, MUX_RE, ORANGE, RANGES, RED,
    SETTINGS_FILE, SKETCH_DIR, SKETCH_FILE, s_to_e,
)
from calibration import fmt_ohm, interp, num, wrap180
from hardware import BridgeClient, Runner, SerialLink, find_arduino_cli, find_python32, find_uv
from widgets import Dot, MuxCard, button, card, row
from shortcal import ShortCalMixin
from alltest import AllTestMixin
from wiringtest import WiringTestMixin
from electrodetest import ElectrodeTestMixin
from imagetab import ImageTabMixin
from pinsettings import PinSettingsMixin
import config


class Main(ShortCalMixin, AllTestMixin, WiringTestMixin, ElectrodeTestMixin, ImageTabMixin, PinSettingsMixin,
           QMainWindow):
    def __init__(self):
        super().__init__()
        config.load_pin_map()                       # pin_map.json, if saved (defaults otherwise)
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
        self.et_run = None        # Electrode Test run in progress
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
        top.addWidget(button("Pin settings", cb=self.open_pin_settings))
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
        self.tabs.addTab(self.build_electrode_page(), "Electrode Test")
        self.tabs.addTab(self.build_image_page(), "Image")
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
        if hasattr(self, "et_opts"):
            self.et_refresh()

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
        QTimer.singleShot(2600, self.pins_sync)        # check the pin map once the Arduino is up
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
        if line.startswith("PINS ") and not line.startswith("PINS ERROR"):
            self.log(line, "sys")
            self.pins_on_reply(line)
            return
        if line.lower().startswith("unknown command: pins"):
            self.pins_old_sketch()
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
        if self.sc_run or self.at_run or self.wt_run or self.et_run:
            self.log("ShortCal / All Test / Wiring Test / Electrode Test is running — the muxes are under its control.", "err")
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
        if getattr(self, "et_run", None) and self.et_run.get("override"):
            p.update(self.et_run["override"])           # Electrode Test single-frequency mode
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
        if ((self.sc_run and kind != "short") or (self.at_run and kind not in ("short", "pair")) or self.wt_run
                or (self.et_run and kind != "elec")):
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
        if kind == "elec":
            self.sweep_lbl.setText(f"Electrode Test E{self.sweep_elec[0]} → E{self.sweep_elec[1]}")
            return
        self.sweep_lbl.setText("Calibrating…" if kind == "cal" else "Measuring…")
        self.log(("Calibration" if kind == "cal" else "Measurement") + " sweep started.", "ad")

    def on_point(self, k, f, re_, im):
        mag = math.hypot(re_, im)
        raw = math.degrees(math.atan2(im, re_))
        pt = {"f": f, "re": re_, "im": im, "mag": mag, "raw": raw}
        self.points.append(pt)
        self.progress.setValue(k + 1)
        pre = f"{'Drift check' if self.sc_run.get('mode') == 'drift' else 'ShortCal'} E{self.sc_run['k']} · {self.sc_run['rep'] + 1}/{self.sc_run['N']} · " if self.sc_run else             f"All Test E{self.sweep_elec[0]} → E{self.sweep_elec[1]} · " if self.sweep_kind == "pair" else             f"Electrode Test E{self.sweep_elec[0]} → E{self.sweep_elec[1]} · " if self.sweep_kind == "elec" else ""
        self.sweep_lbl.setText(f"{pre}{k + 1} / {self.sweep_params['points'] + 1} · {f:,.6g} Hz")
        if self.sweep_kind in ("measure", "short", "pair", "elec"):
            self.add_point_views(pt)
        else:
            self.ch_raw["s"][0].append(f, re_)
            self.ch_raw["s"][1].append(f, im)
            self.ch_raw["s"][2].append(f, mag)
            self.fit_series(self.ch_raw)

    def add_point_views(self, pt):
        gf, z, ph = self.apply_cal(pt["f"], pt["mag"], pt["raw"])
        pt.update(gf=gf, zr=z, phr=ph)                 # zr/phr = gain factor only (before ShortCal and tare)
        corr = self.sc_corr(pt["f"]) if self.sweep_kind in ("measure", "pair", "elec") else None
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
        if kind == "elec":
            self.et_sweep_done(pts, stopped)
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
        if self.et_run:
            self.et_abort("stopped by user")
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
            "et_freq": self.et_freq, "et_samples": self.et_avg, "et_repeats": self.et_reps, "et_wait": self.et_wait,
            "et_skip_k": self.et_k, "et_single": self.et_single, "tank_cm": self.im_tank,
        }

    def get_settings(self):
        out = {}
        for k, wdg in self.settings_widgets().items():
            if isinstance(wdg, QLineEdit):
                out[k] = wdg.text()
            elif isinstance(wdg, QComboBox):
                out[k] = wdg.currentIndex()
            elif isinstance(wdg, (QSpinBox, QDoubleSpinBox)):
                out[k] = wdg.value()
            else:
                out[k] = wdg.isChecked()
        out["hardware"] = self.sc_hw.currentText()
        out["port"] = self.port_name()
        out["tab"] = self.tabs.currentIndex()
        out["et_pattern"] = self.et_pattern()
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
                elif isinstance(wdg, QDoubleSpinBox):
                    wdg.setValue(float(v))
                elif isinstance(wdg, QRadioButton):
                    (wdg if v else {self.clk_int: self.clk_ext, self.cal_multi: self.cal_mid,
                             self.et_single: self.et_sweep_rb}[wdg]).setChecked(True)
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
        if d.get("et_pattern"):
            self.et_set_pattern(d["et_pattern"])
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
