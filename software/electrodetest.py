"""
Electrode Test page: measure the saline tank through the electrodes - mixed into the main window.

  Ready check      Arduino, MCP23017, AD5933 and gain factor (the same connections as the other tabs)
  Setup            electrode count, single frequency (fast) or the AD5933-tab sweep, averaging
  Pattern          adjacent / opposite / skip-k / all pairs / all pairs both ways
  Run              measures, shows the active pair on the tank, saves data + an EIDORS export
  Position check   finds wiring mistakes: saline order (neighbours have the lowest impedance) and a
                   metal piece at marked spots (where E1 is, which way the numbers run). The result is a
                   position -> wire mapping that later measurements and exports use.
"""

import csv
import glob
import json
import math
import os
import re
import time

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMenu, QMessageBox, QProgressBar, QRadioButton, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from calibration import num
from config import APP_DIR, BLUE, GREEN, GREY, ORANGE, RED, SHORTCAL_DIR, e_to_s
from eidors_export import write_eidors
from electrodes import (
    PATTERNS, describe_mapping, fmt_duration, mapping_from, metal_electrode, pattern_pairs, position_angle,
    ring_order,
)
from imagetab import MEAS_DIR, REF_DIR, ImageView, compatible, difference_image, load_run, run_title
from widgets import Dot, GlassFrame, GLASS_PAD, button, card, row

ET_DIR = os.path.join(APP_DIR, "electrode_test")
MAP_FILE = os.path.join(APP_DIR, "electrode_map.json")


# ============================================================================ tank drawing
def wiring_reference(mapping):
    """Expected wire electrode at every position: E order (position p = E p) or mux-pin order
    (position p = S p, i.e. E9..E16 on S16..S9), whichever the found mapping is closer to."""
    n = len(mapping)
    e_ref = list(range(1, n + 1))
    s_ref = [e_to_s(p) for p in range(1, n + 1)] if n == 16 else e_ref
    de = sum(1 for p, w in enumerate(mapping, 1) if w != e_ref[p - 1])
    ds = sum(1 for p, w in enumerate(mapping, 1) if w != s_ref[p - 1])
    return (s_ref, "S1…S16") if ds < de else (e_ref, f"E1…E{n}")


class TankView(QWidget):
    """Round tank seen from above: positions 1..n clockwise, 1 at the top.
    Inside the ring: the position number. Outside: a tag with the wire electrode and mux pin there;
    orange when it is not the expected one."""

    def __init__(self):
        super().__init__()
        self.n = 16
        self.mapping = None            # position -> wire electrode (None = as wired)
        self.expected = None           # position -> expected wire electrode (None = mapping/identity)
        self.active = None             # (pos_a, pos_b) being measured
        self.marker = None             # position where the metal piece goes
        self.status = {}               # position -> colour
        self.center_text = ""
        self.setMinimumSize(300, 300)

    def update_view(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        n = max(2, self.n)
        tag_w, tag_h = 64, 18
        r = min(w - 2 * (tag_w + 24), h - 2 * (2 * tag_h + 30)) / 2
        r = max(60, r)
        c = QPointF(w / 2, h / 2)
        g = QRadialGradient(c, r)                                  # water
        g.setColorAt(0, QColor(236, 244, 255))
        g.setColorAt(1, QColor(214, 230, 250))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor(160, 185, 220), 2))
        p.drawEllipse(c, r, r)

        def pt(pos, k=1.0, extra=0.0):
            a = position_angle(pos, n)
            return QPointF(c.x() + (k * r + extra) * math.cos(a), c.y() + (k * r + extra) * math.sin(a))
        if self.active:                                            # current path
            a, b = self.active
            p.setPen(QPen(QColor(BLUE), 2.6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(pt(a), pt(b))
        if self.marker:                                            # metal piece
            m = pt(self.marker, 0.72)
            p.setPen(QPen(QColor(ORANGE), 2))
            p.setBrush(QColor(255, 149, 0, 70))
            p.drawEllipse(m, 13, 13)
            p.setPen(QColor(150, 80, 0))
            f = QFont(self.font())
            f.setPointSizeF(7.5)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(m.x() - 30, m.y() + 13, 60, 16), Qt.AlignCenter, "metal")
        f_num = QFont(self.font())
        f_num.setPointSizeF(8 if n <= 16 else 7)
        f_num.setBold(True)
        f_tag = QFont(self.font())
        f_tag.setPointSizeF(7.5 if n <= 16 else 6.5)
        for pos in range(1, n + 1):
            e = pt(pos)
            on = self.active and pos in self.active
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(QColor(BLUE) if on else QColor(self.status.get(pos, "#3a3a3c")))
            p.drawEllipse(e, 7.5 if on else 6.0, 7.5 if on else 6.0)
            # position number, just inside the ring
            q = pt(pos, 1.0, -18)
            p.setFont(f_num)
            p.setPen(QColor("#1d1d1f"))
            p.drawText(QRectF(q.x() - 12, q.y() - 9, 24, 18), Qt.AlignCenter, str(pos))
            # wire tag outside, pushed outwards so it never covers the ring
            wire = self.mapping[pos - 1] if self.mapping and len(self.mapping) >= pos else pos
            exp = self.expected[pos - 1] if self.expected and len(self.expected) >= pos else pos
            bad = wire != exp
            a = position_angle(pos, n)
            stagger = tag_h + 3 if pos % 2 == 0 and abs(math.sin(a)) > 0.55 else 0   # crowded top/bottom
            t = pt(pos, 1.0, 16 + stagger)
            cx = t.x() + math.cos(a) * tag_w / 2
            cy = t.y() + math.sin(a) * tag_h / 2
            rect = QRectF(cx - tag_w / 2, cy - tag_h / 2, tag_w, tag_h)
            p.setPen(QPen(QColor("#ffc27a") if bad else QColor("#dfe2e8"), 1))
            p.setBrush(QColor("#fff3e3") if bad else QColor("#f7f8fa"))
            p.drawRoundedRect(rect, tag_h / 2, tag_h / 2)
            f_tag.setBold(bad)
            p.setFont(f_tag)
            p.setPen(QColor("#b85c00") if bad else QColor("#48484a"))
            p.drawText(rect, Qt.AlignCenter, f"E{wire} · S{e_to_s(wire)}")
        if self.center_text:
            p.setPen(QColor("#6e6e73"))
            f3 = QFont(self.font())
            f3.setPointSizeF(8.5)
            p.setFont(f3)
            p.drawText(QRectF(c.x() - r * 0.6, c.y() - 30, r * 1.2, 60), Qt.AlignCenter | Qt.TextWordWrap,
                       self.center_text)
        p.end()


class WrapLabel(QLabel):
    """Word-wrapped label in a fixed-width column that keeps its full height when the text changes."""

    WIDTH = 372

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)

    def setText(self, text):
        super().setText(text)
        self.setMinimumHeight(self.heightForWidth(self.WIDTH) + 2 if text else 0)


class OptionFrame(GlassFrame):
    """Clickable pattern option (the whole card selects its radio button)."""

    def __init__(self, radio):
        super().__init__()
        self.radio = radio
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, ev):
        self.radio.setChecked(True)
        super().mousePressEvent(ev)


# ============================================================================ page
class ElectrodeTestMixin:
    """Methods of the main window (self = Main)."""

    ET_LABELS = ["Object", "Test"]

    def build_electrode_page(self):
        self.et_run = None
        self.et_map = self.et_load_map()
        self.et_t_point = 0.02                 # seconds per AD5933 point (learnt while measuring)
        self.et_t_over = 0.25                  # seconds per pair for mux switching and USB overhead
        self.et_last_dir = None
        self.et_p = {"ring": None, "base": None, "top": None, "quarter": None, "map": None, "stage": 0}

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

        # ready check
        c, l = card("Ready check", "Uses the same Arduino and AD5933 connections as the other tabs.")
        g = QGridLayout()
        g.setHorizontalSpacing(18)
        self.et_dots = {}
        for k, (key, name) in enumerate((("ard", "Arduino"), ("mcp", "MCP23017"), ("ad", "AD5933"),
                                         ("gf", "Gain factor"))):
            d = Dot()
            self.et_dots[key] = (name, d)
            g.addWidget(d, k // 2, k % 2)
        l.addLayout(g)
        self.et_check_btn = button("Check && connect", cb=self.et_check)
        l.addWidget(row(self.et_check_btn))
        lv.addWidget(c)

        # before measuring: optional ShortCal and wiring check
        c, l = card("Before measuring", "Optional. Run once after changing the setup.")
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(10)
        g.setColumnStretch(0, 1)

        def pre_row(r, title, sub, cb):
            t = QLabel(f"<b>{title}</b><br><span style='color:#6e6e73'>{sub}</span>")
            t.setTextFormat(Qt.RichText)
            t.setWordWrap(True)
            st = QLabel("")
            st.setTextFormat(Qt.RichText)
            st.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            st.setMinimumWidth(120)
            b = button("Run", cb=cb)
            b.setFixedWidth(72)
            g.addWidget(t, r, 0)
            g.addWidget(st, r, 1)
            g.addWidget(b, r, 2)
            return st, b
        self.et_sc_lbl, self.et_sc_btn = pre_row(0, "Internal resistance (ShortCal)",
                                                 "Mux and wiring resistance of each electrode.", self.et_pre_sc)
        self.et_apply_sc = QCheckBox("Use in measurement")
        self.et_apply_sc.setToolTip("Removes the internal resistance from every measurement. "
                                    "Available after a ShortCal that matches the current settings.")
        self.et_apply_sc.setChecked(self.sc_apply_cb.isChecked())
        self.et_apply_sc.toggled.connect(lambda v: self.et_apply_sc.isEnabled()
                                         and self.sc_apply_cb.isChecked() != v and self.sc_apply_cb.setChecked(v))
        self.sc_apply_cb.toggled.connect(lambda *_: self.et_pre_refresh())
        g.addWidget(self.et_apply_sc, 1, 0, 1, 2)
        self.et_sc_saved_btn = button("Use saved…", "flat", self.et_sc_saved_menu)
        self.et_sc_saved_btn.setToolTip("Use a ShortCal table measured earlier instead of running it again.")
        g.addWidget(self.et_sc_saved_btn, 1, 2)
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #e8eaef;")
        g.addWidget(sep, 2, 0, 1, 3)
        self.et_wt_lbl, self.et_wt_btn = pre_row(3, "Wiring check",
                                                 "Mux address lines and channel paths. Details in the "
                                                 "Wiring Test tab.",
                                                 self.et_pre_wiring)
        self.et_wt_lbl.linkActivated.connect(lambda *_: self.tabs.setCurrentIndex(3))
        l.addLayout(g)
        lv.addWidget(c)
        self.et_pre_timer = QTimer(page)
        self.et_pre_timer.setInterval(250)
        self.et_pre_timer.timeout.connect(self.et_pre_tick)
        self.et_wire_state = None            # None / "lines" / "diag" / "pass" / "fail"
        self.pt_result = self.wt_result = self.wt_detail = None

        # setup
        c, l = card("Setup")
        f = QFormLayout()
        f.setHorizontalSpacing(12)
        self.et_n = QSpinBox()
        self.et_n.setRange(2, 16)
        self.et_n.setValue(self.sb_elec.value())
        self.et_n.valueChanged.connect(lambda v: (self.sb_elec.value() != v and self.sb_elec.setValue(v),
                                                  self.et_layout_changed()))
        self.sb_elec.valueChanged.connect(lambda v: self.et_n.value() != v and self.et_n.setValue(v))
        self.et_single = QRadioButton("Single frequency")
        self.et_sweep_rb = QRadioButton("Sweep (AD5933 tab)")
        self.et_single.setChecked(True)
        fm = QButtonGroup(page)
        fm.addButton(self.et_single)
        fm.addButton(self.et_sweep_rb)
        self.et_freq = QLineEdit()
        self.et_freq.setPlaceholderText("middle of the AD5933 sweep")
        self.et_avg = QSpinBox()
        self.et_avg.setRange(1, 50)
        self.et_avg.setValue(5)
        self.et_reps = QSpinBox()
        self.et_reps.setRange(1, 20)
        self.et_reps.setValue(1)
        self.et_wait = QSpinBox()
        self.et_wait.setRange(0, 5000)
        self.et_wait.setSingleStep(10)
        self.et_wait.setValue(30)
        self.et_wait.setSuffix(" ms")
        for wdg in (self.et_n, self.et_freq, self.et_avg, self.et_reps, self.et_wait):
            wdg.setMaximumWidth(150)
        f.addRow("Electrodes", self.et_n)
        f.addRow("Frequency", row(self.et_single, self.et_sweep_rb))
        f.addRow("Frequency (Hz)", self.et_freq)
        f.addRow("Samples per pair", self.et_avg)
        f.addRow("Repeats", self.et_reps)
        f.addRow("Wait after switching", self.et_wait)
        l.addLayout(f)
        self.et_setup_hint = QLabel()
        self.et_setup_hint.setObjectName("hint")
        self.et_setup_hint.setWordWrap(True)
        l.addWidget(self.et_setup_hint)
        for wdg in (self.et_single, self.et_sweep_rb):
            wdg.toggled.connect(lambda *_: self.et_refresh())
        for wdg in (self.et_avg, self.et_reps, self.et_wait):
            wdg.valueChanged.connect(lambda *_: self.et_refresh())
        self.et_freq.textChanged.connect(lambda *_: self.et_refresh())
        lv.addWidget(c)

        # patterns
        c, l = card("Measurement pattern", "Current and voltage use the same two electrodes. "
                                          "More pairs = more information for the image, but slower.")
        self.et_ref_lbl = QLabel()
        self.et_ref_lbl.setTextFormat(Qt.RichText)
        self.et_ref_lbl.setWordWrap(True)
        self.et_ref_btn = button("Measure reference", cb=self.et_ref_start)
        self.et_ref_btn.setToolTip("Empty tank, saline only: measures the selected pattern once. Every later "
                                   "measurement of this pattern is compared with it (difference image).")
        self.et_ref_choose = button("Choose…", "flat", self.et_ref_menu)
        rt = QLabel("<b>Empty-tank reference</b>")
        rt.setTextFormat(Qt.RichText)
        l.addWidget(rt)
        l.addWidget(self.et_ref_lbl)
        l.addWidget(row(self.et_ref_btn, self.et_ref_choose))
        self.et_ref_sel = {}                     # pattern key -> chosen reference folder
        self.et_pat = QButtonGroup(page)
        self.et_opts = {}
        for key, (title, speed, qual, desc) in PATTERNS.items():
            rb = QRadioButton(title)
            rb.setStyleSheet("font-weight:600;")
            fr = OptionFrame(rb)
            v = QVBoxLayout(fr)
            v.setContentsMargins(12 + GLASS_PAD, 8 + GLASS_PAD, 12 + GLASS_PAD, 8 + GLASS_PAD)
            v.setSpacing(2)
            tags = QLabel()
            tags.setTextFormat(Qt.RichText)
            cnt = QLabel()
            cnt.setObjectName("hint")
            top = QHBoxLayout()
            top.addWidget(rb)
            top.addWidget(tags)
            top.addStretch(1)
            if key == "skip":
                self.et_k = QSpinBox()
                self.et_k.setRange(0, 7)
                self.et_k.setValue(1)
                self.et_k.setPrefix("k = ")
                self.et_k.setMaximumWidth(90)
                self.et_k.valueChanged.connect(lambda *_: self.et_refresh())
                top.addWidget(self.et_k)
            top.addWidget(cnt)
            v.addLayout(top)
            d = QLabel(desc)
            d.setObjectName("hint")
            d.setWordWrap(True)
            v.addWidget(d)
            tags.setText(f'<span style="color:#6e6e73; background:#eef0f4;">&nbsp;{speed}&nbsp;</span>&nbsp;'
                         f'<span style="color:#0062c4; background:#e8f1fd;">&nbsp;{qual}&nbsp;</span>')
            self.et_pat.addButton(rb)
            rb.toggled.connect(lambda *_: self.et_refresh())
            self.et_opts[key] = (rb, cnt)
            l.addWidget(fr)
        self.et_opts["all"][0].setChecked(True)
        lv.addWidget(c)

        # run
        c, l = card("Run")
        self.et_label = QComboBox()
        self.et_label.setEditable(True)
        self.et_label.addItems(self.ET_LABELS)
        self.et_label.setMaximumWidth(240)
        self.et_label.lineEdit().setPlaceholderText("e.g. plastic rod at 3 o'clock")
        self.et_label.setToolTip("A short description saved with the run, e.g. what is in the tank and where.")
        l.addWidget(row(QLabel("Description"), self.et_label))
        self.et_start_btn = button("Start measurement", "primary", self.et_start)
        self.et_stop_btn = button("Stop", "danger", lambda: self.et_abort("stopped by user"))
        self.et_stop_btn.setEnabled(False)
        self.et_open_btn = button("Open folder", "flat", lambda: self.et_last_dir and os.startfile(self.et_last_dir))
        self.et_open_btn.setEnabled(False)
        l.addWidget(row(self.et_start_btn, self.et_stop_btn, self.et_open_btn))
        self.et_prog = QProgressBar()
        self.et_prog.setRange(0, 1)
        self.et_prog_lbl = QLabel("")
        self.et_prog_lbl.setObjectName("hint")
        self.et_prog_lbl.setMinimumWidth(110)
        self.et_prog_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        l.addWidget(row(self.et_prog, self.et_prog_lbl, stretch=False))
        self.et_status = QLabel("Ready")
        self.et_status.setObjectName("hint")
        self.et_status.setWordWrap(True)
        self.et_status.setTextFormat(Qt.RichText)
        l.addWidget(self.et_status)
        lv.addWidget(c)
        lv.addStretch(1)

        # right side: tank / results / position check
        rc, rl = card()
        self.et_tabs = QTabWidget()
        self.et_tabs.setDocumentMode(True)
        tw = QWidget()
        tv = QVBoxLayout(tw)
        self.et_tank = TankView()
        tv.addWidget(self.et_tank, 1)
        self.et_map_lbl = QLabel()
        self.et_map_lbl.setObjectName("hint")
        self.et_map_lbl.setWordWrap(True)
        tv.addWidget(self.et_map_lbl)
        self.et_tabs.addTab(tw, "Tank")
        self.et_table = QTableWidget(0, 6)
        self.et_table.setHorizontalHeaderLabels(["#", "Positions", "Wire electrodes", "|Z| (Ω)", "Phase (°)",
                                                 "A→B vs B→A"])
        self.et_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.et_table.verticalHeader().setVisible(False)
        self.et_tabs.addTab(self.et_table, "Results")
        self.et_img = ImageView()
        self.et_img_page = QWidget()
        iv = QVBoxLayout(self.et_img_page)
        iv.setContentsMargins(0, 0, 0, 0)
        iv.addWidget(self.et_img, 1)
        self.et_interp_btn = button("Interpret", cb=self.et_interpret)
        self.et_interp_btn.setToolTip("Estimated type, position, size and shape of the object "
                                      "(tank diameter from the Image tab).")
        self.et_interp = QLabel()
        self.et_interp.setWordWrap(True)
        self.et_interp.setTextFormat(Qt.RichText)
        iv.addWidget(row(self.et_interp_btn))
        iv.addWidget(self.et_interp)
        self.et_tabs.addTab(self.et_img_page, "Image")
        self.et_tabs.addTab(self.build_position_tab(), "Position check")
        rl.addWidget(self.et_tabs)

        h.addWidget(self.scroll(left), 5)
        h.addWidget(rc, 6)
        QTimer.singleShot(0, self.et_layout_changed)
        return page

    def build_position_tab(self):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setSpacing(14)
        self.et_ptank = TankView()
        h.addWidget(self.et_ptank, 5)
        v = QVBoxLayout()
        v.setSpacing(8)
        t = QLabel("Find wiring mistakes")
        t.setObjectName("cardTitle")
        v.addWidget(t)
        hint = QLabel("Positions are numbered clockwise from the top, seen from above. Put electrode E1 at the "
                      "top. Step 1 alone finds the order; step 2 is an optional check of where E1 sits and "
                      "which way the numbers run.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.et_pprog = QProgressBar()
        self.et_pprog.setRange(0, 1)
        self.et_pprog_lbl = QLabel("")
        self.et_pprog_lbl.setObjectName("hint")
        self.et_pprog_lbl.setMinimumWidth(110)
        self.et_pprog_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        v.addWidget(row(self.et_pprog, self.et_pprog_lbl, stretch=False))

        def step(title, text):
            lab = QLabel(f"<b>{title}</b><br><span style='color:#6e6e73'>{text}</span>")
            lab.setWordWrap(True)
            lab.setTextFormat(Qt.RichText)
            v.addWidget(lab)
        step("1 · Saline order", "Nothing in the tank. Every pair is measured; neighbours have the lowest "
                                 "impedance, which gives the order around the tank.")
        self.et_p1_btn = button("Run saline check", cb=self.et_order_start)
        v.addWidget(row(self.et_p1_btn))
        self.et_p1 = WrapLabel()
        self.et_p1.setWordWrap(True)
        self.et_p1.setTextFormat(Qt.RichText)
        v.addWidget(self.et_p1)
        step("2 · Metal piece (optional)", "Checks where E1 is and which way the numbers run. Use an aluminium "
                                           "piece about the size of an electrode, against the wall at the orange "
                                           "mark.")
        self.et_p2_btn = button("Measure without metal", cb=self.et_metal_step)
        self.et_p2_reset = button("Restart", "flat", self.et_metal_reset)
        v.addWidget(row(self.et_p2_btn, self.et_p2_reset))
        self.et_p2 = WrapLabel()
        self.et_p2.setWordWrap(True)
        self.et_p2.setTextFormat(Qt.RichText)
        v.addWidget(self.et_p2)
        v.addSpacing(6)
        self.et_pres = WrapLabel()
        self.et_pres.setWordWrap(True)
        self.et_pres.setTextFormat(Qt.RichText)
        v.addWidget(self.et_pres)
        v.addStretch(1)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #e3e5ea;")
        v.addWidget(line)
        t2 = QLabel("Electrode order")
        t2.setObjectName("cardTitle")
        v.addWidget(t2)
        self.et_saved_lbl = WrapLabel()
        self.et_saved_lbl.setWordWrap(True)
        self.et_saved_lbl.setTextFormat(Qt.RichText)
        v.addWidget(self.et_saved_lbl)
        self.et_apply_map_btn = button("Save electrode order", "primary", self.et_apply_mapping)
        self.et_apply_map_btn.setEnabled(False)
        v.addWidget(row(self.et_apply_map_btn, button("Reset to 1…n", "flat", self.et_reset_mapping)))
        holder = QWidget()
        holder.setObjectName("page")
        holder.setStyleSheet("#page { background: transparent; }")
        holder.setLayout(v)
        holder.setFixedWidth(400)          # fixed width: word-wrapped labels get their real height
        sa = self.scroll(holder)
        sa.setFixedWidth(420)
        h.addWidget(sa)
        return w

    # ------------------------------------------------------------------ state / display
    def et_load_map(self):
        try:
            with open(MAP_FILE, encoding="utf-8") as fh:
                d = json.load(fh)
            m = [int(x) for x in d["mapping"]]
            self.et_map_info = {"source": d.get("source", "saved"), "time": d.get("time", "")}
            return m if sorted(m) == list(range(1, len(m) + 1)) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def et_mapping(self, n=None):
        n = n or self.et_n.value()
        return self.et_map if self.et_map and len(self.et_map) == n else list(range(1, n + 1))

    def et_pattern(self):
        return next((k for k, (rb, _) in self.et_opts.items() if rb.isChecked()), "all")

    def et_set_pattern(self, key):
        if key in self.et_opts:
            self.et_opts[key][0].setChecked(True)

    def et_layout_changed(self):
        n = self.et_n.value()
        custom = self.et_map and len(self.et_map) == n and self.et_map != list(range(1, n + 1))
        exp = wiring_reference(self.et_mapping())[0] if custom else None
        self.et_tank.update_view(n=n, mapping=self.et_mapping() if custom else None, expected=exp, active=None,
                                 center_text=f"{n} electrodes\nclockwise from the top")
        self.et_ptank.update_view(n=n, mapping=self.et_mapping() if custom else None, expected=exp)
        if self.et_map and len(self.et_map) != n:
            self.et_map_lbl.setText(f"Saved mapping is for {len(self.et_map)} electrodes — not used for {n}.")
        elif custom:
            moved = sum(1 for p, w in enumerate(self.et_map, 1) if w != p)
            self.et_map_lbl.setText(f"Mapping from the position check in use ({moved} of {n} positions differ "
                                    "from the wiring; orange labels show the wire electrode). "
                                    "Measurements and exports follow the tank positions.")
        else:
            self.et_map_lbl.setText("Electrodes as wired: position p = E p.")
        if hasattr(self, "et_saved_lbl"):
            info = getattr(self, "et_map_info", None) or {}
            if self.et_map and len(self.et_map) == n:
                self.et_saved_lbl.setText(
                    "Saved: " + " → ".join(f"E{w}" for w in self.et_map) + f" → E{self.et_map[0]}<br>"
                    f"<span style='color:#6e6e73'>Position 1 (top) … {n}, clockwise · "
                    f"{info.get('source', 'saved')} · {info.get('time', '')}. The Electrode Test uses this order."
                    "</span>")
            else:
                self.et_saved_lbl.setText("<span style='color:#6e6e73'>No saved order — the Electrode Test uses "
                                          f"the wiring as it is (position p = E p, 1…{n}).</span>")
        self.et_refresh()

    def et_freq_value(self):
        """Single-frequency mode: entered value, or the middle of the AD5933-tab sweep."""
        try:
            if self.et_freq.text().strip():
                return num(self.et_freq.text())
            return num(self.e_start.text()) + self.sb_points.value() * num(self.e_delta.text()) / 2
        except ValueError:
            return None

    def et_sweep_points(self):
        return self.et_avg.value() if self.et_single.isChecked() else self.sb_points.value() + 1

    def et_refresh(self):
        if not hasattr(self, "et_ptank"):                    # page still being built
            return
        n = self.et_n.value()
        pts = self.et_sweep_points()
        per = self.et_t_over + self.et_wait.value() / 1000 + pts * self.et_t_point
        for key, (rb, cnt) in self.et_opts.items():
            m = len(pattern_pairs(key, n, self.et_k.value()))
            cnt.setText(f"{m} meas · ≈ {fmt_duration(m * self.et_reps.value() * per)}")
        busy = self.et_run is not None or self.et_pre_busy()
        for wdg in (self.et_start_btn, self.et_check_btn, self.et_p1_btn, self.et_p2_btn, self.et_n):
            wdg.setEnabled(not busy)
        self.et_stop_btn.setEnabled(self.et_run is not None)
        self.et_pre_refresh()
        self.et_ref_refresh()
        self.et_freq.setEnabled(self.et_single.isChecked())
        self.et_avg.setEnabled(self.et_single.isChecked())
        f = self.et_freq_value()
        if self.et_single.isChecked():
            self.et_setup_hint.setText(
                f"{pts} samples at {f:,.6g} Hz are averaged per pair." if f else "Enter a valid frequency.")
        else:
            self.et_setup_hint.setText(f"Full sweep from the AD5933 tab ({pts} points) for every pair — slow, "
                                       "but gives a spectrum per pair.")
        # passive status
        if not busy:
            self.et_dot("ard", "ok" if self.link.ser else "", "connected" if self.link.ser else "offline")
            self.et_dot("ad", "ok" if self.ad_connected else "", "connected" if self.ad_connected else "offline")
            gf = self.current_gf()
            self.et_dot("gf", "ok" if gf > 0 else "fail", f"{gf:.4g}" if gf > 0 else "none — calibrate first")
            if not self.link.ser:
                self.et_dot("mcp", "", "needs the Arduino")
            elif self.et_dots["mcp"][1].property("state") is None:
                self.et_dot("mcp", "", "press Check")

    def et_set_progress(self, done, total):
        pct = int(round(100 * done / total)) if total else 0
        for bar, lab in ((self.et_prog, self.et_prog_lbl), (self.et_pprog, self.et_pprog_lbl)):
            bar.setRange(0, max(1, total))
            bar.setValue(done)
            lab.setText(f"{pct}% · {done}/{total}" if total else "")

    # ------------------------------------------------------------------ before measuring
    def et_pre_busy(self):
        return bool((self.sc_run and self.sc_run.get("mode") == "cal") or self.wt_run
                    or self.et_wire_state in ("lines", "diag"))

    def et_pre_refresh(self):
        if not hasattr(self, "et_sc_lbl"):
            return
        ok_html = lambda t: f"<span style='color:{GREEN}'>{t} ✓</span>"
        # ShortCal row
        r = self.sc_run
        if r and r.get("mode") == "cal":
            done = r["idx"] * r["N"] + r["rep"]
            self.et_sc_lbl.setText(f"<span style='color:{BLUE}'>{int(100 * done / (len(r['list']) * r['N']))}%</span>")
        elif self.short and self.sc_valid()[0]:
            self.et_sc_lbl.setText(ok_html("Completed"))
            self.et_sc_lbl.setToolTip(f"ShortCal table {self.short['time']}")
        elif self.short:
            self.et_sc_lbl.setText(f"<span style='color:{ORANGE}'>Out of date</span>")
            self.et_sc_lbl.setToolTip("The settings changed since the ShortCal - run it again.")
        else:
            self.et_sc_lbl.setText("<span style='color:#8e8e93'>Not run</span>")
        valid = bool(self.short and self.sc_valid()[0])
        self.et_apply_sc.blockSignals(True)
        self.et_apply_sc.setEnabled(valid and not self.sc_run)
        self.et_apply_sc.setChecked(valid and self.sc_apply_cb.isChecked())
        self.et_apply_sc.blockSignals(False)
        busy = self.et_run is not None or self.et_pre_busy()
        self.et_sc_btn.setEnabled(not busy or bool(r and r.get("mode") == "cal"))
        self.et_sc_btn.setText("Stop" if r and r.get("mode") == "cal" else "Run")
        # wiring row
        st = self.et_wire_state
        why = getattr(self, "et_wire_why", "")
        if st == "lines":
            k = (self.wt_run["i"] - 1) * 16 + self.wt_run["j"] - 1 if self.wt_run else 0
            self.et_wt_lbl.setText(f"<span style='color:{BLUE}'>{int(100 * k / 256)}%</span>")
        elif st == "diag":
            self.et_wt_lbl.setText(f"<span style='color:{BLUE}'>checking pins…</span>")
        elif st == "pass":
            self.et_wt_lbl.setText(ok_html("Passed"))
            self.et_wt_lbl.setToolTip(why)
        elif st == "fail":
            self.et_wt_lbl.setText(f"<span style='color:{RED}'>Failed</span> "
                                   "<a href='#' style='color:#0071e3; text-decoration:none'>details</a>")
            self.et_wt_lbl.setToolTip(why)
        else:
            self.et_wt_lbl.setText("<span style='color:#8e8e93'>Not run</span>")
        self.et_wt_btn.setEnabled(not busy)

    def et_wire_bad(self, mag):
        """-> list of problems (empty = OK) for the channels in use. Works with the electrodes in saline:
        the direct link between the two muxes (same channel) is always much stronger than a path through the
        water, so for every selection the strongest partner shows where the mux really lands."""
        used = sorted({e_to_s(w) for w in self.et_mapping()})
        if not used:
            return []
        g = lambda i, j: mag.get((i, j), 0.0)
        med = sorted(g(c, c) for c in used)[len(used) // 2]
        strong = 0.5 * med
        land_a, land_b, out = {}, {}, []
        for c in used:
            if g(c, c) >= strong:
                continue
            bj = max(range(1, 17), key=lambda j: g(c, j))          # MUX A at Sc meets MUX B at Sbj
            bi = max(range(1, 17), key=lambda i: g(i, c))          # MUX B at Sc meets MUX A at Sbi
            if g(c, bj) >= strong and bj != c:
                land_a[c] = bj
                out.append(f"MUX A S{c} lands on S{bj}")
            if g(bi, c) >= strong and bi != c:
                land_b[c] = bi
                out.append(f"MUX B S{c} lands on S{bi}")
            if c not in land_a and c not in land_b:
                out.append(f"S{c}: no path (open S pin or link between the muxes)")
        for c in used:                                            # extra strong partners not explained above
            if g(c, c) < strong:
                continue
            for j in range(1, 17):
                if j != c and g(c, j) > g(c, c) / 1.5 and land_b.get(j) != c and land_a.get(c) != j:
                    out.append(f"S{c} and S{j} look connected together")
        return list(dict.fromkeys(out))

    def et_sc_saved_menu(self):
        """Menu of saved ShortCal tables (newest first); a table that matches the current settings is marked."""
        menu = QMenu(self)
        cur = self.sc_signature() or {}
        files = sorted(glob.glob(os.path.join(SHORTCAL_DIR, "*.json")), key=os.path.getmtime, reverse=True)[:12]
        for fn in files:
            try:
                with open(fn, encoding="utf-8") as fh:
                    sh = json.load(fh)
                n = len(sh["electrodes"])
                st = dict(sh.get("settings", {}))
                st.setdefault("electrodes", n)
                same = (all(st.get(k) == v for k, v in cur.items() if k != "electrodes")
                        and st.get("electrodes") == cur.get("electrodes"))
            except (OSError, ValueError, KeyError, TypeError):
                continue
            extra = " · re-zeroed" if sh.get("drift") else ""
            act = menu.addAction(f"{'✓  ' if same else '     '}{sh.get('time', '?')} · {sh.get('hardware', '')} · "
                                 f"E1–E{n}{extra}" + ("" if same else "  (other settings)"))
            act.triggered.connect(lambda _=False, f=fn: self.et_sc_use(f))
        if not files:
            a = menu.addAction("No saved ShortCal tables yet")
            a.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Browse…", self.sc_load)
        menu.exec(self.et_sc_saved_btn.mapToGlobal(self.et_sc_saved_btn.rect().bottomLeft()))

    def et_sc_use(self, path):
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
        self.log(f"ShortCal table {os.path.basename(path)} in use ({sh['time']}).", "ok" if ok else "err")
        if ok:
            self.sc_apply_cb.setChecked(True)
        else:
            QMessageBox.warning(self, "ShortCal", f"This table was measured with other settings ({why}).\n\n"
                                "It is loaded but not applied — run ShortCal, or set the same settings.")
        self.recompute_all()
        self.et_refresh()

    def et_pre_sc(self):
        if self.sc_run and self.sc_run.get("mode") == "cal":
            self.sc_abort("stopped by user")
        else:
            self.sc_start()
            if self.sc_run:
                self.et_pre_timer.start()
        self.et_refresh()

    def et_pre_wiring(self):
        if not self.link.ser or not self.ad_connected:
            QMessageBox.warning(self, "Wiring check", "Connect the Arduino and the AD5933 first "
                                                     "(press 'Check & connect').")
            return
        self.et_wire_state = "lines"
        self.et_wire_why = ""
        self.wt_result, self.wt_detail = None, None
        self.wt_start()
        if not self.wt_run:
            self.et_wire_state, self.et_wire_why = "fail", "the address-line test could not start"
        self.et_pre_timer.start()
        self.et_refresh()

    def et_pre_tick(self):
        st = self.et_wire_state
        if st == "lines" and not self.wt_run:
            d = getattr(self, "wt_detail", None)
            if not d:
                self.et_wire_state, self.et_wire_why = "fail", "the address-line test was stopped"
            elif not (bad := self.et_wire_bad(d["mag"])):
                self.et_wire_state = "pass"
                self.et_wire_why = ("Every channel used reaches its partner on the other mux, and that path is "
                                    "clearly stronger than any path through the saline.")
            else:
                self.et_wire_why = ("; ".join(bad[:6]) + (" …" if len(bad) > 6 else ".")
                                    + (f" Wiring Test model: MUX A {d['mux_a']}, MUX B {d['mux_b']} (exact with the "
                                       "electrodes out of the water)." if not d["addr_ok"] else ""))
                self.et_wire_state = "diag"                     # MCP pin test for the details tab
                self.et_wire_t0 = time.time()
                self.pt_result = None
                self.pt_start()
        elif st == "diag" and (getattr(self, "pt_result", None) is not None or time.time() - self.et_wire_t0 > 8):
            if self.pt_result is False:
                self.et_wire_why += "; MCP pin test also reports a problem"
            self.et_wire_state = "fail"
        if st != self.et_wire_state and self.et_wire_state in ("pass", "fail"):
            self.log("Wiring check " + ("passed. " if self.et_wire_state == "pass" else "failed: ")
                     + self.et_wire_why + ("" if self.et_wire_state == "pass" else
                                           " — details in the Wiring Test tab."),
                     "ok" if self.et_wire_state == "pass" else "err")
        running = self.et_wire_state in ("lines", "diag") or (self.sc_run and self.sc_run.get("mode") == "cal")
        if not running:
            self.et_pre_timer.stop()
            if self.short and self.sc_valid()[0] and not self.sc_apply_cb.isChecked() and \
                    getattr(self, "_et_sc_started", False):
                self.sc_apply_cb.setChecked(True)          # a fresh ShortCal is used by default
            self._et_sc_started = False
        elif self.sc_run:
            self._et_sc_started = True
        self.et_refresh()

    def et_dot(self, key, state, text):
        name, d = self.et_dots[key]
        d.setProperty("state", state or None)
        d.set(f"{name}: {text}", {"ok": GREEN, "fail": RED, "run": BLUE, "warn": ORANGE}.get(state, GREY))

    # ------------------------------------------------------------------ ready check
    def et_wait_for(self, cond, ok, fail, timeout, msg):
        t0 = time.time()

        def tick():
            r = cond()
            if r:
                ok()
            elif r is None or time.time() - t0 > timeout:
                fail(msg)
            else:
                QTimer.singleShot(50, tick)
        tick()

    def et_check(self, then=None):
        """Arduino -> MCP23017 status read-back -> AD5933 -> gain factor. then(ok) is called at the end."""
        done = then or (lambda ok: None)
        if self.et_run or self.sc_run or self.at_run or self.wt_run or self.sweep_rid:
            self.log("Something else is running — wait for it first.", "err")
            return done(False)
        self.et_check_btn.setEnabled(False)

        def finish(ok):
            self.et_check_btn.setEnabled(True)
            done(ok)

        def mcp():
            self.et_dot("mcp", "run", "reading back…")
            self.status_flag = None
            if not self.send("status"):
                self.et_dot("mcp", "fail", "could not send")
                return finish(False)

            def ok():
                if self.status_flag == "ok":
                    self.et_dot("mcp", "ok", "answers")
                    ad()
                else:
                    self.et_dot("mcp", "fail", {"fail": "not answering (SDA/SCL, power, RESET)",
                                                "mismatch": "pins do not match"}[self.status_flag])
                    finish(False)
            self.et_wait_for(lambda: self.status_flag is not None, ok,
                             lambda m: (self.et_dot("mcp", "fail", m), finish(False)), 3, "no answer")

        def ad():
            if self.ad_connected:
                return gf()
            self.et_dot("ad", "run", "connecting…")
            self.ad_toggle()
            if not self.bridge.running():
                self.et_dot("ad", "fail", "32-bit helper missing")
                return finish(False)
            self.et_wait_for(lambda: True if self.ad_connected else (None if self.ad_btn.isEnabled() else False),
                             gf, lambda m: (self.et_dot("ad", "fail", m), finish(False)), 25,
                             "failed (ADI software open? USB?)")

        def gf():
            self.et_dot("ad", "ok", "connected")
            g = self.current_gf()
            self.et_dot("gf", "ok" if g > 0 else "fail", f"{g:.4g}" if g > 0 else "none — calibrate first")
            finish(g > 0)

        if self.link.ser:
            self.et_dot("ard", "ok", "connected")
            mcp()
        else:
            self.et_dot("ard", "run", "opening…")
            if not self.serial_open():
                self.et_dot("ard", "fail", "could not open the port")
                return finish(False)
            self.et_dot("ard", "ok", "connected")
            QTimer.singleShot(2500, mcp)                     # opening the port resets the Arduino

    # ------------------------------------------------------------------ measurement engine
    def et_begin(self, mode, pairs, wire, label=""):
        """pairs: list of (a, b) to measure; wire(a) -> wire electrode for a."""
        if self.et_run or self.sc_run or self.at_run or self.wt_run or self.sweep_rid:
            self.log("Something else is running — wait for it first.", "err")
            return False
        if not self.link.ser or not self.ad_connected:
            QMessageBox.warning(self, "Electrode Test", "Connect the Arduino and the AD5933 first "
                                                        "(press 'Check & connect').")
            return False
        if self.current_gf() <= 0:
            QMessageBox.warning(self, "Electrode Test", "No gain factor — calibrate on the AD5933 tab first.")
            return False
        p = self.sweep_settings()
        if not p:
            return False
        override = None
        if self.et_single.isChecked():
            f = self.et_freq_value()
            if not f or f <= 0 or f >= p["mclk"] / 4 * 0.999:
                QMessageBox.warning(self, "Electrode Test", "Enter a valid single frequency.")
                return False
            override = {"start": f, "delta": 0.0, "points": self.et_avg.value() - 1}
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.cont_cb.setChecked(False)
        self.et_run = {"mode": mode, "pairs": pairs, "wire": wire, "idx": 0, "rep": 0, "R": self.et_reps.value(),
                       "res": {}, "f": None, "t0": time.time(), "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "override": override, "label": label, "n": self.et_n.value(), "ts": None}
        self.et_run["done"], self.et_run["total"] = 0, len(pairs) * self.et_run["R"]
        self.et_set_progress(0, self.et_run["total"])
        self.et_refresh()
        QTimer.singleShot(100, self.et_next)
        return True

    def et_next(self):
        r = self.et_run
        if not r:
            return
        if r["idx"] >= len(r["pairs"]):
            return self.et_finish()
        a, b = r["pairs"][r["idx"]]
        wa, wb = r["wire"](a), r["wire"](b)
        sa, sb = e_to_s(wa), e_to_s(wb)
        view = self.et_ptank if r["mode"] != "measure" else self.et_tank
        if r["mode"] == "measure":
            view.update_view(active=(a, b))
        self.et_status.setText(f"{r['idx'] + 1}/{len(r['pairs'])} · " +
                               (f"position {a} → {b} (E{wa} → E{wb})" if r["mode"] == "measure" else
                                f"E{wa} → E{wb}"))
        err0 = self.mux_err
        self.ch["A"] = self.ch["B"] = -1
        if not (self.send(f"a{sa}") and self.send(f"b{sb}")):
            return self.et_abort("could not send to the Arduino")
        run = r

        def ok():
            if self.et_run is not run:
                return
            if self.mux_err > err0:
                return self.et_abort(f"mux write failed at E{wa} → E{wb}")
            QTimer.singleShot(self.et_wait.value(), lambda: self.et_sweep(run, err0))
        self.et_wait_for(lambda: (self.et_run is run) and (None if self.mux_err > err0 else
                                                           (self.ch["A"] == sa and self.ch["B"] == sb)),
                         ok, lambda m: self.et_run is run and self.et_abort(m), 3,
                         f"no mux confirmation for E{wa} → E{wb}")

    def et_sweep(self, run, err0):
        if self.et_run is not run:
            return
        if self.mux_err > err0:
            return self.et_abort("mux write failed")
        run["ts"] = time.time()
        self.start_sweep("elec")
        if not self.sweep_rid and self.et_run:
            self.et_abort("the sweep could not be started")

    def et_sweep_done(self, pts, stopped):
        r = self.et_run
        if not r:
            return
        if stopped:
            return self.et_abort("sweep stopped")
        good = [p for p in pts if math.isfinite(p.get("z0", float("nan")))]
        if not pts or len(good) != len(pts):
            return self.et_abort("no valid impedance (open path or zero magnitude)")
        if r["ts"]:                                          # learn the timing for the estimates
            dt = time.time() - r["ts"]
            self.et_t_point = 0.7 * self.et_t_point + 0.3 * max(0.002, dt / len(pts))
        fs = [p["f"] for p in pts]
        cpx = [complex(p["z0"] * math.cos(math.radians(p["ph0"])), p["z0"] * math.sin(math.radians(p["ph0"])))
               for p in pts]
        if r["override"]:                                    # single frequency: average the samples
            fs, cpx = [fs[0]], [sum(cpx) / len(cpx)]
        if r["f"] is None:
            r["f"] = fs
        pair = r["pairs"][r["idx"]]
        r["res"].setdefault(pair, []).append(cpx)
        r["rep"] += 1
        r["done"] += 1
        self.et_set_progress(r["done"], r["total"])
        if r["rep"] < r["R"]:
            return QTimer.singleShot(20, lambda: self.et_sweep(r, self.mux_err))
        runs = r["res"][pair]
        r["res"][pair] = [sum(x[k] for x in runs) / len(runs) for k in range(len(fs))]
        if r["mode"] == "measure":
            self.et_add_row(r, pair)
        r["idx"] += 1
        r["rep"] = 0
        self.et_next()

    def et_add_row(self, r, pair):
        z = r["res"][pair][len(r["f"]) // 2]
        a, b = pair
        recip = ""
        if (b, a) in r["res"]:
            z2 = r["res"][(b, a)][len(r["f"]) // 2]
            recip = f"{abs(z - z2):.3g} Ω ({abs(z - z2) / ((abs(z) + abs(z2)) / 2) * 100:.2f}%)"
        k = self.et_table.rowCount()
        self.et_table.insertRow(k)
        for c, v in enumerate([k + 1, f"{a} → {b}", f"E{r['wire'](a)} → E{r['wire'](b)}", f"{abs(z):.5g}",
                               f"{math.degrees(math.atan2(z.imag, z.real)):.3f}", recip]):
            self.et_table.setItem(k, c, QTableWidgetItem(str(v)))
        self.et_table.scrollToBottom()

    def et_abort(self, why):
        r = self.et_run
        if not r:
            return
        self.et_run = None
        if self.sweep_rid:
            try:
                self.bridge.call("stop")
            except RuntimeError:
                self.sweep_finished()
        self.send("off")
        self.et_tank.update_view(active=None)
        self.et_status.setText(f"<span style='color:{RED}'>Stopped: {why}</span>")
        self.log(f"Electrode Test stopped: {why}", "err")
        if r["mode"] == "measure" and r.get("kind") != "reference" and r["res"] and QMessageBox.question(
                self, "Electrode Test", f"Stopped after {len(r['res'])} of {len(r['pairs'])} pairs. "
                                        "Save the partial result?") == QMessageBox.Yes:
            self.et_save(r, partial=True, why=why)
        self.et_refresh()

    def et_finish(self):
        r, self.et_run = self.et_run, None
        self.send("off")
        self.et_tank.update_view(active=None)
        dur = time.time() - r["t0"]
        if r["mode"] == "measure":
            self.et_save(r)
        elif r["mode"] == "order":
            self.et_order_done(r)
        elif r["mode"] == "metal":
            self.et_metal_done(r)
        self.log(f"Electrode Test ({r['mode']}) finished in {dur:.0f} s.", "ok")
        self.et_refresh()

    # ------------------------------------------------------------------ measure + save
    def et_start(self, kind="measurement"):
        n = self.et_n.value()
        key = self.et_pattern()
        pairs = pattern_pairs(key, n, self.et_k.value())
        if not pairs:
            QMessageBox.warning(self, "Electrode Test", "This pattern gives no pairs for the electrode count.")
            return
        if self.short and self.sc_apply_cb.isChecked():
            ok, why = self.sc_valid()
            if not ok:
                self.log(f"ShortCal table invalid ({why}) — measuring without it.", "err")
            elif max(self.et_mapping()) > len(self.short["electrodes"]):
                self.log(f"ShortCal covers only E1..E{len(self.short['electrodes'])}.", "err")
        mapping = self.et_mapping(n)
        self.et_table.setRowCount(0)
        self.et_tabs.setCurrentIndex(0)
        label = "Empty tank" if kind == "reference" else (self.et_label.currentText().strip() or "measurement")
        if kind != "reference" and not self.et_ref_current():
            self.log("No empty-tank reference for this pattern yet — the run is saved, but no difference image "
                     "can be made until a reference exists.", "sys")
        if self.et_begin("measure", pairs, lambda p: mapping[p - 1], label):
            self.et_run["pattern"] = key
            self.et_run["mapping"] = mapping
            self.et_run["kind"] = kind
            self.log(f"Electrode Test: {n} electrodes, {PATTERNS[key][0]}, {len(pairs)} pairs.", "ad")

    # ------------------------------------------------------------------ empty-tank reference
    def et_ref_key(self):
        key = self.et_pattern()
        k = f"_k{self.et_k.value()}" if key == "skip" else ""
        mode = f"_{self.et_freq_value():.0f}Hz" if self.et_single.isChecked() and self.et_freq_value() else "_sweep"
        return f"{key}{k}_n{self.et_n.value()}{mode}"

    def et_ref_settings_now(self):
        """What a reference must match - same fields as imagetab.compatible."""
        n = self.et_n.value()
        key = self.et_pattern()
        return {"electrodes": n, "pattern": key, "skip_k": self.et_k.value() if key == "skip" else None,
                "frequency_mode": "single" if self.et_single.isChecked() else "sweep",
                "mapping_position_to_wire": self.et_mapping(n)}

    def et_ref_ok(self, folder):
        run = load_run(folder)
        if not run:
            return False, "unreadable"
        now = self.et_ref_settings_now()
        for k, v in now.items():
            if run["settings"].get(k) != v:
                return False, {"mapping_position_to_wire": "electrode order changed since"}.get(k, f"{k} differs")
        if self.et_single.isChecked():
            f = self.et_freq_value() or 0
            if abs(run["f"] - f) > 1e-3 * max(f, 1):
                return False, "frequency differs"
        return True, ""

    def et_ref_current(self):
        """Chosen reference for the current pattern, or the newest matching one."""
        key = self.et_ref_key()
        sel = self.et_ref_sel.get(key)
        if sel and self.et_ref_ok(sel)[0]:
            return sel
        for fd in sorted(glob.glob(os.path.join(REF_DIR, key, "*", "settings.json")), reverse=True):
            fd = os.path.dirname(fd)
            if self.et_ref_ok(fd)[0]:
                return fd
        return None

    def et_ref_refresh(self):
        if not hasattr(self, "et_ref_lbl"):
            return
        cur = self.et_ref_current()
        name = PATTERNS[self.et_pattern()][0]
        if cur:
            st = load_run(cur)["settings"]
            self.et_ref_lbl.setText(f"<span style='color:{GREEN}'>✓</span> {st.get('time', '')[:16]} · {name}"
                                    f"<span style='color:#6e6e73'> — used for the difference image</span>")
        else:
            self.et_ref_lbl.setText(f"<span style='color:#8e8e93'>None for {name} with these settings yet. "
                                    "Fill the tank with saline only and press Measure reference.</span>")
        running = self.et_ref_running()
        self.et_ref_btn.setText("Stop" if running else "Measure reference")
        self.et_ref_btn.setObjectName("danger" if running else "")
        self.et_ref_btn.style().unpolish(self.et_ref_btn)
        self.et_ref_btn.style().polish(self.et_ref_btn)
        self.et_ref_btn.setEnabled(running or (self.et_run is None and not self.et_pre_busy()))

    def et_ref_menu(self):
        menu = QMenu(self)
        key = self.et_ref_key()
        mine = sorted(glob.glob(os.path.join(REF_DIR, key, "*", "settings.json")), reverse=True)
        cur = self.et_ref_current()
        for sj in mine[:15]:
            fd = os.path.dirname(sj)
            ok, why = self.et_ref_ok(fd)
            act = menu.addAction(("●  " if fd == cur else "     ") + run_title(fd) + ("" if ok else f"  ({why})"))
            act.setEnabled(ok)
            act.triggered.connect(lambda _=False, f=fd: (self.et_ref_sel.__setitem__(key, f), self.et_ref_refresh()))
        if not mine:
            a = menu.addAction("No references for this pattern and these settings yet")
            a.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Open references folder",
                       lambda: os.makedirs(REF_DIR, exist_ok=True) or os.startfile(REF_DIR))
        menu.exec(self.et_ref_choose.mapToGlobal(self.et_ref_choose.rect().bottomLeft()))

    def et_ref_running(self):
        return bool(self.et_run and self.et_run.get("kind") == "reference")

    def et_ref_start(self):
        if self.et_ref_running():
            self.et_abort("stopped by user")
            return
        if QMessageBox.question(self, "Empty-tank reference",
                                "Is the tank filled with saline only, with nothing inside?\n\n"
                                f"The {PATTERNS[self.et_pattern()][0]} pattern is measured once and saved as the "
                                "reference for this pattern.") != QMessageBox.Yes:
            return
        self.et_start(kind="reference")

    def et_show_image(self, folder, ref_folder):
        """Difference image of a finished run against its reference, on the Image sub-tab."""
        if not ref_folder:
            self.et_img.set_image(None, self.et_n.value())
            return
        try:
            meas, ref = load_run(folder), load_run(ref_folder)
            ok, why = compatible(ref, meas)
            if not ok:
                raise ValueError(why)
            img = difference_image(ref, meas)
        except Exception as ex:
            self.log(f"No difference image: {ex}", "err")
            return
        rv = dict(zip(ref["pairs"], ref["z"]))
        dv = max(abs(b - rv[p]) / rv[p] for p, b in zip(meas["pairs"], meas["z"]))
        self.et_img.set_image(img, meas["settings"]["electrodes"],
                              f"{meas['settings'].get('label', '')} vs empty tank · largest change {dv * 100:.2f}%", scale=1.0)
        self.et_tabs.setCurrentWidget(self.et_img_page)
        self.et_interp.setText("")
        try:
            self.et_img.grab().save(os.path.join(folder, "image.png"))
        except Exception:
            pass

    def et_interpret(self):
        from imagetab import interpret, interpret_text
        if not self.et_img.img:
            self.et_interp.setText("No image yet — measure an empty-tank reference, then an object.")
            return
        tank = self.im_tank.value() if hasattr(self, "im_tank") else 10.0
        r = interpret(self.et_img.img, self.et_img.n, tank)
        self.et_img.set_overlay(r)
        self.et_interp.setText(interpret_text(r, self.et_img.n) + f"<br><span style='color:#8e8e93'>Tank "
                               f"diameter {tank:g} cm (set it on the Image tab).</span>")

    def et_save(self, r, partial=False, why=""):
        done = [p for p in r["pairs"] if p in r["res"] and not isinstance(r["res"][p][0], list)]
        if not done:
            return
        n, fs = r["n"], r["f"]
        is_ref = r.get("kind") == "reference"
        stamp = time.strftime("%Y%m%d_%H%M%S")
        if is_ref:
            folder = os.path.join(REF_DIR, self.et_ref_key(), stamp)
        else:
            folder = os.path.join(MEAS_DIR, stamp + "_" + (re.sub(r"[^A-Za-z0-9_-]+", "_", r["label"]).strip("_")
                                                           or "run") + f"_n{n}_{r['pattern']}")
        ref_folder = None if is_ref else self.et_ref_current()
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "data.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["index", "pos_a", "pos_b", "wire_a", "wire_b", "frequency_Hz", "Z_abs_ohm",
                            "phase_deg", "R_ohm", "X_ohm"])
                for idx, (a, b) in enumerate(done, 1):
                    for k, f in enumerate(fs):
                        z = r["res"][(a, b)][k]
                        w.writerow([idx, a, b, r["wire"](a), r["wire"](b), f"{f:.6g}", f"{abs(z):.9g}",
                                    f"{math.degrees(math.atan2(z.imag, z.real)):.5f}", f"{z.real:.9g}",
                                    f"{z.imag:.9g}"])
            meta = {"test": "Electrode Test", "kind": "reference" if is_ref else "measurement",
                    "reference": ref_folder, "label": r["label"], "time": r["time"],
                    "duration_s": round(time.time() - r["t0"], 1), "complete": not partial, "abort_reason": why,
                    "electrodes": n, "pattern": r["pattern"], "pattern_name": PATTERNS[r["pattern"]][0],
                    "skip_k": self.et_k.value() if r["pattern"] == "skip" else None,
                    "pairs_planned": len(r["pairs"]), "pairs_measured": len(done), "repeats": r["R"],
                    "frequency_mode": "single" if r["override"] else "sweep", "frequency_Hz": fs,
                    "samples_per_pair": self.et_avg.value() if r["override"] else len(fs),
                    "positions": "1..n clockwise from the top (seen from above)",
                    "mapping_position_to_wire": r["mapping"], "hardware": self.sc_hw.currentText(),
                    "sweep_settings": self.sweep_settings(), "gain_factor": self.current_gf(),
                    "shortcal": {"applied": bool(self.sc_active()),
                                 "table_time": self.short["time"] if self.short else None}}
            with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as fh:
                json.dump(meta, fh, indent=1)
            out = write_eidors(folder, n, fs, [{p: r["res"][p] for p in done}],
                               {"test": "Electrode Test", "label": r["label"], "pattern": r["pattern"],
                                "time": r["time"]})
            if ref_folder and os.path.isdir(os.path.join(ref_folder, "eidors")):
                import shutil                       # the reference travels with the run for EIDORS
                shutil.copytree(os.path.join(ref_folder, "eidors"), os.path.join(out, "reference"),
                                dirs_exist_ok=True)
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, "Electrode Test", f"Could not save the results:\n{ex}")
            return
        self.et_last_dir = folder
        self.et_open_btn.setEnabled(True)
        if is_ref:
            self.et_ref_sel[self.et_ref_key()] = folder
            self.et_status.setText(f"<span style='color:{GREEN}'>Empty-tank reference saved</span> — "
                                   "measurements of this pattern are now compared with it.")
            self.log(f"Empty-tank reference saved to {folder}", "ok")
            self.et_ref_refresh()
            if hasattr(self, "im_refresh"):
                self.im_refresh()
            return
        self.et_show_image(folder, ref_folder)
        if hasattr(self, "im_refresh"):
            self.im_refresh()
        zs = [abs(r["res"][p][len(fs) // 2]) for p in done]
        self.et_status.setText(f"{'Partial · ' if partial else ''}{len(done)} pairs · |Z| {min(zs):.4g} … "
                               f"{max(zs):.4g} Ω · saved with EIDORS export — <b>Open folder</b>")
        self.et_status.setToolTip(folder)
        self.log(f"Electrode Test saved to {folder}", "ok")

    # ------------------------------------------------------------------ position check
    def et_zabs(self, r):
        return {p: abs(v[len(r["f"]) // 2]) for p, v in r["res"].items()}

    def et_order_start(self):
        n = self.et_n.value()
        pairs = [(i, j) for i in range(1, n + 1) for j in range(i + 1, n + 1)]
        self.et_p1.setText("Measuring every pair…")
        self.et_ptank.update_view(marker=None, status={})
        self.et_begin("order", pairs, lambda e: e)            # raw wire electrodes, no mapping

    def et_order_done(self, r):
        n = r["n"]
        res = ring_order(self.et_zabs(r), list(range(1, n + 1)))
        order, score, bad = res["order"], res["score"], res["bad"]
        self.et_p["ring"] = order
        ref, ref_name = wiring_reference(order)
        ndiff = sum(1 for p, w in enumerate(order, 1) if w != ref[p - 1])
        ok = ndiff == 0
        conf = "clear" if score >= 0.85 else "fair" if score >= 0.6 else "weak"
        txt = (f"<span style='color:{GREEN if ok else ORANGE}'><b>"
               + (f"Order matches the {ref_name} wiring." if ok else
                  f"{ndiff} of {n} positions differ from the {ref_name} wiring.") + "</b></span><br>"
               f"Around the tank: {' → '.join(f'E{e}' for e in order)} → E{order[0]}<br>"
               f"<span style='color:#6e6e73'>Mux channels: {' → '.join(f'S{e_to_s(e)}' for e in order)}</span><br>"
               + self.et_order_hint(order) +
               f"<span style='color:#6e6e73'>Signal {conf} ({score * 100:.0f}% of neighbours are the lowest "
               "impedances). The direction (clockwise or not) and where E1 sits come from step 2.</span>")
        if bad:
            txt += (f"<br><span style='color:{RED}'>Suspect contact: {', '.join(f'E{e}' for e in bad)} — every "
                    "impedance to it is high (not in the water, bad wire, or wrong channel).</span>")
        unc = [e for e in res.get("uncertain", []) if e not in bad]
        if unc and score < 0.85:
            txt += (f"<br><span style='color:{ORANGE}'>Less certain around: {', '.join(f'E{e}' for e in unc)}. "
                    "Repeat with more samples per pair, or confirm with step 2.</span>")
        path = self.et_save_position_data(r, res)
        if path:
            txt += f"<br><span style='color:#6e6e73'>Raw data saved: electrode_test/{os.path.basename(path)}</span>"
        self.et_p1.setText(txt)
        status = {p: RED for p in bad if p <= n}
        status.update({p: ORANGE for p in unc if p <= n and score < 0.85})
        prev = self.et_map if self.et_map and len(self.et_map) == n else None
        if prev and self.et_same_ring(order, prev):
            # same ring as the saved order: keep it (it may carry the direction found in step 2)
            self.et_p["map"] = prev
            self.et_ptank.update_view(mapping=prev, expected=wiring_reference(prev)[0], status=status)
            self.et_pres.setText(f"<span style='color:{GREEN}'><b>Same order as the saved electrode order ✓</b>"
                                 "</span> — nothing changed in the wiring.")
            self.et_apply_map_btn.setEnabled(False)
            return
        self.et_p["map"] = order
        self.et_p["source"] = "saline order (latest test)"
        self.et_ptank.update_view(mapping=order, expected=ref, status=status)
        if score >= 0.85 and not bad:
            self.et_apply_mapping()                     # the latest clear result becomes the order in use
            self.et_pres.setText(f"<span style='color:{GREEN}'><b>Saved as the electrode order</b></span> — the "
                                 "Electrode Test now measures in this order"
                                 + (" (the previous order was replaced)" if prev else "")
                                 + ". E1 is assumed at the top, numbers clockwise; step 2 can confirm that.")
        else:
            self.et_pres.setText(f"<span style='color:{ORANGE}'>Not saved automatically: the result is not clear "
                                 "enough.</span> Repeat with more samples per pair, or press 'Save electrode order' "
                                 "if it looks right.")
            self.et_apply_map_btn.setEnabled(True)

    @staticmethod
    def et_same_ring(a, b):
        """Same electrodes around the tank, ignoring where the ring starts and its direction."""
        if len(a) != len(b):
            return False

        def canon(seq):
            i0 = seq.index(min(seq))
            seq = list(seq[i0:]) + list(seq[:i0])
            return [seq[0]] + seq[1:][::-1] if seq[1] > seq[-1] else seq
        return canon(list(a)) == canon(list(b))

    def et_save_position_data(self, r, res):
        """Saline-order raw data, so it can be checked or sent for analysis."""
        try:
            os.makedirs(ET_DIR, exist_ok=True)
            path = os.path.join(ET_DIR, time.strftime("position_check_%Y%m%d_%H%M%S") + f"_n{r['n']}.csv")
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["wire_a", "wire_b", "frequency_Hz", "Z_abs_ohm", "R_ohm", "X_ohm"])
                k = len(r["f"]) // 2
                for (a, b), v in sorted(r["res"].items()):
                    z = v[k]
                    w.writerow([a, b, f"{r['f'][k]:.6g}", f"{abs(z):.9g}", f"{z.real:.9g}", f"{z.imag:.9g}"])
                w.writerow([])
                w.writerow(["found_order"] + res["order"])
                w.writerow(["score", f"{res['score']:.3f}"])
                w.writerow(["contact_estimate_ohm"] + [f"E{e}={c:+.3f}" for e, c in sorted(res["contact"].items())])
            return path
        except OSError as ex:
            self.log(f"Could not save the position-check data: {ex}", "err")
            return None

    @staticmethod
    def et_order_hint(order):
        """Plain-language reading of the found order, in E numbers or mux-channel (S) numbers,
        whichever describes it with fewer breaks."""
        n = len(order)

        def canon(seq):
            i0 = seq.index(min(seq))
            seq = seq[i0:] + seq[:i0]
            return [seq[0]] + seq[1:][::-1] if seq[1] > seq[-1] else seq

        def breaks(seq):
            return sum(1 for k in range(n) if abs(seq[(k + 1) % n] - seq[k]) not in (1, n - 1))
        es, ss = canon(list(order)), canon([e_to_s(e) for e in order])
        if breaks(es) == 0:
            return ""
        if breaks(ss) == 0:
            return ("<span style='color:#6e6e73'>The wall electrodes are wired to S1 … S%d in order "
                    "(E9…E16 sit on S16…S9, that is why the E numbers jump).</span><br>" % n)
        tag, seq = ("S", ss) if breaks(ss) < breaks(es) else ("E", es)
        runs, k = [], 0
        while k < n:                                       # descending runs inside an ascending ring
            j = k
            while j + 1 < n and seq[j + 1] == seq[j] - 1:
                j += 1
            if j > k:
                runs.append((seq[j], seq[k]))
            k = j + 1
        if not runs:
            return ""
        parts = [f"{tag}{a} and {tag}{b} swapped" if b - a == 1 else f"{tag}{a}…{tag}{b} in reverse order"
                 for a, b in runs]
        return (f"<span style='color:{ORANGE}'>Likely: {', '.join(parts)}. Swap those wires, or save this "
                "order.</span><br>")

    def et_metal_reset(self):
        self.et_p.update(base=None, top=None, quarter=None, stage=0)
        self.et_p2_btn.setText("Measure without metal")
        self.et_p2.setText("")
        self.et_ptank.update_view(marker=None)

    def et_metal_ring(self):
        n = self.et_n.value()
        ring = self.et_p["ring"]
        return ring if ring and len(ring) == n else list(range(1, n + 1))

    def et_metal_step(self):
        n = self.et_n.value()
        if n < 4:
            QMessageBox.information(self, "Position check", "The metal test needs at least 4 electrodes.")
            return
        ring = self.et_metal_ring()
        pairs = [(ring[i], ring[(i + 1) % n]) for i in range(n)]
        stage = self.et_p["stage"]
        if self.et_begin("metal", pairs, lambda e: e):
            self.et_run["stage"] = stage
            self.et_run["ring"] = ring
            self.et_p2.setText(["Measuring without metal…", "Measuring with the metal at the top mark…",
                                "Measuring with the metal at the right mark…"][stage])

    def et_metal_done(self, r):
        n, stage, ring = r["n"], r["stage"], r["ring"]
        z = self.et_zabs(r)
        q = 1 + n // 4
        if stage == 0:
            self.et_p["base"] = z
            self.et_p["stage"] = 1
            self.et_ptank.update_view(marker=1)
            self.et_p2.setText(f"Now put the metal against the wall at the <b style='color:{ORANGE}'>orange mark "
                               "(position 1, top)</b> and press Measure.")
            self.et_p2_btn.setText("Metal at the mark → Measure")
            return
        e, contrast, _ = metal_electrode(self.et_p["base"], z, ring)
        weak = contrast < 0.25
        if stage == 1:
            self.et_p["top"] = e
            self.et_p["stage"] = 2
            self.et_ptank.update_view(marker=q)
            self.et_p2.setText(f"Top: <b>E{e}</b>" + (" (weak signal — move the metal closer)" if weak else "")
                               + f"<br>Now move the metal to the <b style='color:{ORANGE}'>orange mark "
                               f"(position {q}, right)</b> and press Measure.")
            return
        self.et_p["quarter"] = e
        self.et_p["stage"] = 0
        self.et_p2_btn.setText("Measure without metal")
        self.et_ptank.update_view(marker=None)
        top = self.et_p["top"]
        mapping, _ = mapping_from(ring, top, e, n)
        self.et_p["map"] = mapping
        self.et_p["source"] = "saline order + metal check" if self.et_p["ring"] else "metal check"
        ok = mapping == list(range(1, n + 1))
        if self.et_map and len(self.et_map) == n and self.et_map == mapping:
            self.et_pres.setText(f"<span style='color:{GREEN}'><b>The saved electrode order is confirmed.</b>"
                                 "</span>")
            self.et_ptank.update_view(mapping=mapping, expected=wiring_reference(mapping)[0])
            self.et_apply_map_btn.setEnabled(False)
            self.et_p2.setText(f"Top: <b>E{top}</b> · right (position {q}): <b>E{e}</b>")
            return
        self.et_p2.setText(f"Top: <b>E{top}</b> · right (position {q}): <b>E{e}</b>"
                           + (" · weak signal, repeat with the metal closer" if weak else ""))
        diffs = describe_mapping(mapping)
        self.et_pres.setText(
            f"<span style='color:{GREEN}'><b>Wiring is correct: position p = E p.</b></span>" if ok else
            f"<span style='color:{ORANGE}'><b>Wiring differs from 1…n.</b></span><br>" + ", ".join(diffs[:8])
            + (" …" if len(diffs) > 8 else "") + "<br>Fix the wires, or press 'Save electrode order' and the "
            "app measures and exports in the right order.")
        self.et_ptank.update_view(mapping=mapping, expected=wiring_reference(mapping)[0])
        self.et_apply_map_btn.setEnabled(True)

    def et_apply_mapping(self):
        m = self.et_p.get("map")
        if not m:
            return
        self.et_map = list(m)
        self.et_map_info = {"source": self.et_p.get("source", "position check"),
                            "time": time.strftime("%Y-%m-%d %H:%M")}
        try:
            with open(MAP_FILE, "w", encoding="utf-8") as fh:
                json.dump({"mapping": self.et_map, "time": self.et_map_info["time"],
                           "source": self.et_map_info["source"],
                           "note": "mapping[p-1] = wire electrode at position p (clockwise from the top)"}, fh)
        except OSError as ex:
            self.log(f"Could not save the electrode order: {ex}", "err")
        diffs = describe_mapping(self.et_map)
        self.log("Electrode order saved: " + (", ".join(diffs) if diffs else "same as the wiring (1…n)"), "ok")
        self.et_apply_map_btn.setEnabled(False)
        self.et_layout_changed()

    def et_reset_mapping(self):
        self.et_map = None
        try:
            os.remove(MAP_FILE)
        except OSError:
            pass
        self.et_ptank.update_view(mapping=None, expected=None, status={})
        self.et_pres.setText("")
        self.log("Electrode mapping reset to 1…n (as wired).", "sys")
        self.et_layout_changed()
