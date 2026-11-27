"""
Image tab: pick an empty-tank reference and a measurement, make a quick difference image in the app,
and hand the same data to EIDORS - mixed into the main window.
"""

import csv
import glob
import json
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget,
)

from config import APP_DIR, GREEN, ORANGE, RED
from widgets import button, card, row

ET_DIR = os.path.join(APP_DIR, "electrode_test")
REF_DIR = os.path.join(ET_DIR, "references")
MEAS_DIR = os.path.join(ET_DIR, "measurements")


# ============================================================================ data
def load_run(folder):
    """-> dict(folder, settings, pairs [(a, b)], z [|Z|], r [R]) at the middle frequency, or None."""
    try:
        with open(os.path.join(folder, "settings.json"), encoding="utf-8") as fh:
            st = json.load(fh)
        rows = list(csv.DictReader(open(os.path.join(folder, "data.csv"), encoding="utf-8")))
    except (OSError, ValueError):
        return None
    if not rows:
        return None
    freqs = sorted({float(r["frequency_Hz"]) for r in rows})
    fm = freqs[len(freqs) // 2]
    pairs, z, rr = [], [], []
    for r in rows:
        if abs(float(r["frequency_Hz"]) - fm) < 1e-6:
            pairs.append((int(r["pos_a"]), int(r["pos_b"])))
            z.append(float(r["Z_abs_ohm"]))
            rr.append(float(r["R_ohm"]))
    return {"folder": folder, "settings": st, "pairs": pairs, "z": z, "r": rr, "f": fm}


def list_runs(kind):
    """kind 'ref' or 'meas' -> folders, newest first."""
    if kind == "ref":
        pats = [os.path.join(REF_DIR, "*", "*", "settings.json")]
    else:
        pats = [os.path.join(MEAS_DIR, "*", "settings.json"), os.path.join(ET_DIR, "2*", "settings.json")]
    out = [os.path.dirname(p) for pat in pats for p in glob.glob(pat)]
    return sorted(set(out), key=lambda f: os.path.basename(f), reverse=True)


def run_title(folder):
    try:
        with open(os.path.join(folder, "settings.json"), encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        return os.path.basename(folder)
    f = st.get("frequency_Hz") or [0]
    return (f"{st.get('time', '')[5:16]} · {st.get('label', '')} · {st.get('pattern_name', st.get('pattern', ''))}"
            f" · n{st.get('electrodes', '?')} · {f[len(f) // 2]:,.0f} Hz")


def compatible(ref, meas):
    """Can these two runs be compared? -> (ok, reason)."""
    a, b = ref["settings"], meas["settings"]
    for k, name in (("electrodes", "electrode count"), ("pattern", "pattern"), ("skip_k", "skip k"),
                    ("frequency_mode", "frequency mode"), ("mapping_position_to_wire", "electrode order")):
        if a.get(k) != b.get(k):
            return False, f"different {name}"
    if abs(ref["f"] - meas["f"]) > 1e-3 * max(ref["f"], 1):
        return False, "different frequency"
    if not set(meas["pairs"]) <= set(ref["pairs"]):
        return False, "the reference lacks some pairs"
    if bool(a.get("shortcal", {}).get("applied")) != bool(b.get("shortcal", {}).get("applied")):
        return True, "ShortCal used in only one of them (the difference is still fine)"
    return True, ""


def difference_image(ref, meas, quantity="z", hyper=0.5):
    import reconstruct
    rv = dict(zip(ref["pairs"], ref[quantity]))
    pairs = list(meas["pairs"])
    return reconstruct.reconstruct(meas["settings"]["electrodes"], pairs, [rv[p] for p in pairs],
                                   meas[quantity], hyper)


def interpret(img, n, tank_cm):
    """Estimate the object from a difference image: type, position, size and shape.
    The object is the connected region around the strongest value that is above half of it (half maximum).
    EIT images are blurred, so the numbers are rough."""
    import math
    import numpy as np
    nodes, tris, val = img["nodes"], img["tris"], np.asarray(img["value"], float)
    P = nodes[tris]
    area = 0.5 * np.abs((P[:, 1, 0] - P[:, 0, 0]) * (P[:, 2, 1] - P[:, 0, 1])
                        - (P[:, 2, 0] - P[:, 0, 0]) * (P[:, 1, 1] - P[:, 0, 1]))
    cen = P.mean(axis=1)
    k0 = int(np.argmax(np.abs(val)))
    sgn = 1.0 if val[k0] > 0 else -1.0
    peak = abs(val[k0])
    mask = val * sgn >= 0.5 * peak
    by_node = {}
    for t, tri in enumerate(tris):
        for v in tri:
            by_node.setdefault(int(v), []).append(t)
    comp, todo, seen = [], [k0], {k0}
    while todo:                                          # connected region around the peak
        t = todo.pop()
        comp.append(t)
        for v in tris[t]:
            for u in by_node[int(v)]:
                if u not in seen and mask[u]:
                    seen.add(u)
                    todo.append(u)
    comp = np.array(comp)
    a = area[comp]
    A = a.sum()
    cx, cy = (cen[comp] * a[:, None]).sum(axis=0) / A
    d = cen[comp] - [cx, cy]
    cov = (d.T * a) @ d / A
    ev, evec = np.linalg.eigh(cov)
    major, minor = 4 * math.sqrt(max(ev[1], 1e-12)), 4 * math.sqrt(max(ev[0], 1e-12))
    theta = math.atan2(evec[1, 1], evec[0, 1])
    R = tank_cm / 2
    rc = math.hypot(cx, cy)
    ang = (math.degrees(math.atan2(cy, cx)) + 90) % 360
    pos = ang / (360 / n) + 1
    pos = pos - n if pos >= n + 0.5 else pos
    others = np.ones(len(val), bool)
    others[comp] = False
    noise = float(np.sqrt(np.mean(val[others] ** 2))) if others.any() else 0.0
    contrast = peak / noise if noise > 0 else float("inf")
    ratio = major / max(minor, 1e-9)
    # direction of the long side as tank positions
    ax_pos = ((math.degrees(theta) + 90) % 180) / (360 / n) + 1
    return {"type": "conductive (like metal)" if sgn > 0 else "insulating (like plastic or glass)",
            "sign": sgn, "peak": peak, "cx": float(cx), "cy": float(cy), "major": major, "minor": minor,
            "theta": theta, "ratio": ratio, "shape": "roughly round" if ratio < 1.35 else "elongated",
            "size_cm": (major * R, minor * R), "deq_cm": 2 * math.sqrt(A / math.pi) * R,
            "area_pct": A / math.pi * 100, "pos": pos, "from_centre_cm": rc * R, "from_wall_cm": (1 - rc) * R,
            "contrast": contrast, "axis_pos": (ax_pos, ax_pos + n / 2 if ax_pos + n / 2 <= n else ax_pos - n / 2)}


def interpret_text(r, n):
    conf = "clear" if r["contrast"] >= 6 else "fair" if r["contrast"] >= 3 else "weak — may be noise"
    w, h = r["size_cm"]
    p = round(r["pos"]) if round(r["pos"]) >= 1 else n
    txt = (f"<b>{r['type'][0].upper() + r['type'][1:]}</b> object, <b>{r['shape']}</b>.<br>"
           f"Size ≈ <b>{w:.1f} × {h:.1f} cm</b> (equivalent diameter {r['deq_cm']:.1f} cm, "
           f"{r['area_pct']:.0f}% of the tank).<br>"
           f"Centre near <b>position {p}</b> ({r['pos']:.1f}), {r['from_wall_cm']:.1f} cm from the wall, "
           f"{r['from_centre_cm']:.1f} cm from the centre.")
    if r["shape"] == "elongated":
        a, b = r["axis_pos"]
        txt += f"<br>Long side points towards positions {round(a) or n} – {round(b) or n}."
    txt += (f"<br>Signal: {conf} (object {r['contrast']:.0f}× stronger than the rest of the image)."
            "<br><span style='color:#8e8e93'>EIT images are blurred: sizes are rough (about ±30–50 %), small "
            "objects look larger and corners come out rounded.</span>")
    return txt


# ============================================================================ drawing
def _cmap(t):
    """-1 (less conductive) blue - 0 white - +1 (more conductive) red."""
    t = max(-1.0, min(1.0, t))
    lo, mid, hi = (47, 111, 223), (247, 248, 250), (229, 72, 77)
    a, b = (mid, lo) if t < 0 else (mid, hi)
    k = abs(t)
    return QColor(*[round(a[i] + (b[i] - a[i]) * k) for i in range(3)])


_RASTER = {}


def _raster_map(nodes, tris, size):
    """For every pixel of a size x size square over the unit disk: triangle index and barycentric weights."""
    import numpy as np
    key = (id(tris), len(tris), size)
    if key in _RASTER:
        return _RASTER[key]
    px = (np.arange(size) + 0.5) / size * 2 - 1
    X, Y = np.meshgrid(px, px)
    idx = -np.ones((size, size), int)
    W = np.zeros((size, size, 3))
    P = nodes[tris]
    for t in range(len(tris)):
        (x1, y1), (x2, y2), (x3, y3) = P[t]
        i0 = max(0, int((min(x1, x2, x3) + 1) / 2 * size) - 1)
        i1 = min(size, int((max(x1, x2, x3) + 1) / 2 * size) + 2)
        j0 = max(0, int((min(y1, y2, y3) + 1) / 2 * size) - 1)
        j1 = min(size, int((max(y1, y2, y3) + 1) / 2 * size) + 2)
        xs, ys = X[j0:j1, i0:i1], Y[j0:j1, i0:i1]
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        if abs(det) < 1e-15:
            continue
        l1 = ((y2 - y3) * (xs - x3) + (x3 - x2) * (ys - y3)) / det
        l2 = ((y3 - y1) * (xs - x3) + (x1 - x3) * (ys - y3)) / det
        l3 = 1 - l1 - l2
        inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9) & (idx[j0:j1, i0:i1] < 0)
        sub = idx[j0:j1, i0:i1]
        sub[inside] = t
        Ws = W[j0:j1, i0:i1]
        Ws[inside] = np.stack([l1[inside], l2[inside], l3[inside]], axis=1)
    _RASTER[key] = (idx, W)
    return idx, W


def _smooth_image(img, size, vmax):
    """QImage of the image, colours blended between the mesh nodes."""
    import numpy as np
    from PySide6.QtGui import QImage
    from reconstruct import node_values
    nodes, tris = img["nodes"], img["tris"]
    idx, W = _raster_map(nodes, tris, size)
    nv = node_values(nodes, tris, img["value"])
    inside = idx >= 0
    vals = np.zeros(idx.shape)
    vals[inside] = (W[inside] * nv[tris[idx[inside]]]).sum(axis=1)
    t = np.clip(vals / vmax, -1, 1)
    lo, mid, hi = np.array([47, 111, 223.]), np.array([247, 248, 250.]), np.array([229, 72, 77.])
    k = np.abs(t)[..., None]
    rgb = np.where((t < 0)[..., None], mid + (lo - mid) * k, mid + (hi - mid) * k)
    rgba = np.zeros(idx.shape + (4,), np.uint8)
    rgba[..., :3] = np.round(rgb).astype(np.uint8)
    rgba[..., 3] = np.where(inside, 255, 0)
    q = QImage(rgba.data, size, size, 4 * size, QImage.Format_RGBA8888).copy()
    return q


class ImageView(QWidget):
    """Difference image on the tank: triangles coloured by the conductivity change."""

    def __init__(self):
        super().__init__()
        self.img = None
        self.n = 16
        self.title = ""
        self.scale = None              # None = auto (largest value), else fixed +/- scale
        self.overlay = None            # interpretation ellipse in unit-disk coordinates
        self.empty_text = "No image yet.\nMeasure an empty-tank reference, then a measurement with an object."
        self.setMinimumSize(320, 340)

    def set_image(self, img, n, title="", scale=None):
        self.img, self.n, self.title, self.scale = img, n, title, scale
        self.overlay = None
        self.update()

    def set_overlay(self, ov):
        self.overlay = ov
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        bar_h = 62
        r = max(40, min(w - 70, h - bar_h - 60) / 2)
        c = QPointF(w / 2, 20 + r + 18)
        if not self.img:
            p.setPen(QColor(205, 215, 230))
            p.setBrush(QColor(246, 248, 252))
            p.drawEllipse(c, r, r)
            p.setPen(QColor("#8e8e93"))
            p.drawText(QRectF(c.x() - r * 0.8, c.y() - 40, r * 1.6, 80), Qt.AlignCenter | Qt.TextWordWrap,
                       self.empty_text)
            p.end()
            return
        nodes, tris, val = self.img["nodes"], self.img["tris"], self.img["value"]
        peak = float(abs(val).max())
        vmax = self.scale if self.scale else max(1e-12, peak)
        try:
            size = max(64, min(420, int(2 * r)))
            p.drawImage(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), _smooth_image(self.img, size, vmax))
        except Exception:                                   # fall back to flat triangles
            for t, v in zip(tris, val):
                col = _cmap(v / vmax)
                poly = QPolygonF([QPointF(c.x() + nodes[k][0] * r, c.y() + nodes[k][1] * r) for k in t])
                p.setPen(QPen(col, 0.6))
                p.setBrush(col)
                p.drawPolygon(poly)
        p.setPen(QPen(QColor(150, 165, 190), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, r, r)
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        f.setBold(True)
        p.setFont(f)
        import math
        for pos in range(1, self.n + 1):
            a = -math.pi / 2 + 2 * math.pi * (pos - 1) / self.n
            e = QPointF(c.x() + r * math.cos(a), c.y() + r * math.sin(a))
            p.setPen(QPen(QColor("white"), 1.2))
            p.setBrush(QColor("#3a3a3c"))
            p.drawEllipse(e, 4.5, 4.5)
            q = QPointF(c.x() + (r + 13) * math.cos(a), c.y() + (r + 13) * math.sin(a))
            p.setPen(QColor("#1d1d1f"))
            p.drawText(QRectF(q.x() - 10, q.y() - 8, 20, 16), Qt.AlignCenter, str(pos))
        # colour bar
        y0 = c.y() + r + 26
        bw = min(260, w - 40)
        rect = QRectF(w / 2 - bw / 2, y0, bw, 9)
        g = QLinearGradient(rect.topLeft(), rect.topRight())
        for k in range(11):
            g.setColorAt(k / 10, _cmap(-1 + k / 5))
        p.setPen(QPen(QColor("#d0d4dc"), 1))
        p.setBrush(g)
        p.drawRoundedRect(rect, 4, 4)
        f2 = QFont(self.font())
        f2.setPointSizeF(7.5)
        p.setFont(f2)
        p.setPen(QColor("#6e6e73"))
        p.drawText(QRectF(rect.left() - 4, y0 + 11, bw / 2, 16), Qt.AlignLeft, f"−{vmax:.2g}  less conductive")
        p.drawText(QRectF(rect.center().x(), y0 + 11, bw / 2 + 4, 16), Qt.AlignRight, f"more conductive  +{vmax:.2g}")
        p.drawText(QRectF(rect.left(), y0 + 26, bw, 16), Qt.AlignCenter,
                   f"peak {peak:.2g}" + ("" if self.scale else " · auto scale")
                   + ("  (above the fixed scale)" if self.scale and peak > self.scale else ""))
        if self.overlay:                                   # estimated object outline
            import math
            o = self.overlay
            p.save()
            p.translate(c.x() + o["cx"] * r, c.y() + o["cy"] * r)
            p.rotate(math.degrees(o["theta"]))
            p.setPen(QPen(QColor("#1d1d1f"), 1.6, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), o["major"] / 2 * r, o["minor"] / 2 * r)
            p.restore()
        if self.title:
            p.drawText(QRectF(0, 0, w, 18), Qt.AlignCenter, self.title)
        p.end()


# ============================================================================ page
class ImageTabMixin:
    """Methods of the main window (self = Main)."""

    def build_image_page(self):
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

        c, l = card("Difference image", "Compares a measurement with an empty-tank reference of the same "
                                       "pattern. A quick preview in the app; EIDORS gets the same data.")
        f = QFormLayout()
        f.setHorizontalSpacing(12)
        self.im_meas = QComboBox()
        self.im_ref = QComboBox()
        self.im_qty = QComboBox()
        self.im_qty.addItems(["|Z| (magnitude)", "R (real part)"])
        self.im_hyper = QSlider(Qt.Horizontal)
        self.im_hyper.setRange(5, 100)
        self.im_hyper.setValue(50)
        self.im_hyper_lbl = QLabel("0.50")
        self.im_hyper.valueChanged.connect(lambda v: (self.im_hyper_lbl.setText(f"{v / 100:.2f}"),
                                                      self.im_draw()))
        for wdg in (self.im_meas, self.im_ref):
            wdg.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            wdg.setMinimumContentsLength(18)
        f.addRow("Measurement", self.im_meas)
        f.addRow("Empty-tank reference", self.im_ref)
        f.addRow("Value", self.im_qty)
        f.addRow("Smoothing", row(self.im_hyper, self.im_hyper_lbl, stretch=False))
        self.im_scale = QComboBox()
        self.im_scale.addItems(["Auto (largest value)", "Fixed ±0.25", "Fixed ±0.5", "Fixed ±1", "Fixed ±2"])
        self.im_scale.setToolTip("Auto stretches every image to full colour - even pure noise looks busy. "
                                 "A fixed scale makes images comparable: noise stays pale, objects stand out.")
        self.im_scale.setCurrentIndex(3)                   # fixed +/-1: images comparable, noise stays pale
        self.im_scale.currentIndexChanged.connect(lambda *_: self.im_draw())
        f.addRow("Colour scale", self.im_scale)
        l.addLayout(f)
        self.im_meas.currentIndexChanged.connect(lambda *_: self.im_pick_ref())
        self.im_ref.currentIndexChanged.connect(lambda *_: self.im_draw())
        self.im_qty.currentIndexChanged.connect(lambda *_: self.im_draw())
        self.im_ref_btn = button("Measure empty tank", cb=self.im_measure_ref)
        self.im_ref_btn.setToolTip("Saline only, nothing in the tank: measures a new reference with the pattern and "
                                   "settings of the Electrode Test tab.")
        l.addWidget(row(self.im_ref_btn, button("Refresh lists", "flat", self.im_refresh)))
        self.im_info = QLabel()
        self.im_info.setObjectName("hint")
        self.im_info.setWordWrap(True)
        self.im_info.setTextFormat(Qt.RichText)
        l.addWidget(self.im_info)
        lv.addWidget(c)

        c, l = card("Interpretation", "Estimated object from the image: type, position, size and shape.")
        self.im_tank = QDoubleSpinBox()
        self.im_tank.setRange(1, 500)
        self.im_tank.setValue(10.0)
        self.im_tank.setSuffix(" cm")
        self.im_tank.setMaximumWidth(120)
        self.im_interp_btn = button("Interpret", "primary", self.im_interpret)
        l.addWidget(row(QLabel("Tank inner diameter"), self.im_tank, self.im_interp_btn))
        self.im_interp = QLabel()
        self.im_interp.setWordWrap(True)
        self.im_interp.setTextFormat(Qt.RichText)
        l.addWidget(self.im_interp)
        lv.addWidget(c)

        c, l = card("EIDORS", "Every measurement folder has an eidors sub-folder; when a reference was used "
                              "it contains it too, so example_difference.m runs without changes.")
        l.addWidget(row(button("Open EIDORS folder", cb=self.im_open), button("Copy MATLAB commands", "flat",
                                                                              self.im_copy)))
        self.im_cmd = QLabel()
        self.im_cmd.setObjectName("hint")
        self.im_cmd.setWordWrap(True)
        self.im_cmd.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.im_cmd)
        lv.addWidget(c)

        c, l = card("Reading the image")
        t = QLabel("Blue: less conductive than the reference (plastic, air, glass). Red: more conductive "
                   "(metal, saltier water). Positions are the tank positions, 1 at the top, clockwise. "
                   "Smoothing: higher = calmer but blurrier image. Use the 'All pairs' pattern for images; "
                   "adjacent and opposite give too few measurements to locate an object.")
        t.setObjectName("hint")
        t.setWordWrap(True)
        l.addWidget(t)
        lv.addWidget(c)
        lv.addStretch(1)

        rc, rl = card()
        self.im_view = ImageView()
        rl.addWidget(self.im_view, 1)
        h.addWidget(self.scroll(left), 5)
        h.addWidget(rc, 6)
        self.im_runs = {}
        self.im_refresh()
        return page

    def im_refresh(self):
        keep = self.im_meas.currentData()
        self.im_meas.blockSignals(True)
        self.im_meas.clear()
        for fd in list_runs("meas"):
            self.im_meas.addItem(run_title(fd), fd)
        self.im_meas.blockSignals(False)
        if keep:
            i = self.im_meas.findData(keep)
            if i >= 0:
                self.im_meas.setCurrentIndex(i)
        self.im_pick_ref()

    def im_load(self, folder):
        if folder and folder not in self.im_runs:
            self.im_runs[folder] = load_run(folder)
        return self.im_runs.get(folder) if folder else None

    def im_pick_ref(self):
        """Fill the reference list; matching references first, the reference saved with the run preferred."""
        meas = self.im_load(self.im_meas.currentData())
        self.im_ref.blockSignals(True)
        self.im_ref.clear()
        refs = list_runs("ref") + [fd for fd in list_runs("meas") if fd != self.im_meas.currentData()]
        pref = (meas or {}).get("settings", {}).get("reference") if meas else None
        ok_refs, other = [], []
        for fd in refs:
            rd = self.im_load(fd)
            if not rd:
                continue
            good = bool(meas) and compatible(rd, meas)[0]
            (ok_refs if good else other).append(fd)
        is_ref = lambda fd: os.path.abspath(fd).startswith(os.path.abspath(REF_DIR))
        for fd in sorted(ok_refs, key=lambda f: not is_ref(f)):
            self.im_ref.addItem("✓  " + run_title(fd) + ("" if is_ref(fd) else "  · measurement"), fd)
        for fd in other:
            self.im_ref.addItem("     " + run_title(fd) + "  (does not match)", fd)
        if pref:
            i = self.im_ref.findData(pref)
            if i >= 0:
                self.im_ref.setCurrentIndex(i)
        self.im_ref.blockSignals(False)
        self.im_draw()

    def im_draw(self):
        meas = self.im_load(self.im_meas.currentData())
        ref = self.im_load(self.im_ref.currentData())
        if not meas:
            self.im_view.set_image(None, 16)
            self.im_info.setText("No measurements yet — run one on the Electrode Test tab.")
            self.im_cmd.setText("")
            return
        n = meas["settings"].get("electrodes", 16)
        full = self.im_matlab(meas["folder"])
        self.im_cmd.setProperty("full", full)
        short = os.path.join("…", os.path.basename(meas["folder"]), "eidors")
        self.im_cmd.setText(full.replace(os.path.join(meas["folder"], "eidors"), short))
        if not ref:
            self.im_view.set_image(None, n)
            self.im_info.setText(f"<span style='color:{ORANGE}'>No empty-tank reference for this pattern yet "
                                 "— press 'Measure reference' on the Electrode Test tab.</span>")
            return
        ok, why = compatible(ref, meas)
        if not ok:
            self.im_view.set_image(None, n)
            self.im_info.setText(f"<span style='color:{RED}'>Cannot compare: {why}.</span>")
            return
        qty = "z" if self.im_qty.currentIndex() == 0 else "r"
        try:
            img = difference_image(ref, meas, qty, self.im_hyper.value() / 100)
        except Exception as ex:                                     # numpy missing / singular system
            self.im_view.set_image(None, n)
            self.im_info.setText(f"<span style='color:{RED}'>Reconstruction failed: {ex}</span>")
            return
        dv = max(abs(b - a) / a for a, b in zip([dict(zip(ref["pairs"], ref[qty]))[p] for p in meas["pairs"]],
                                                meas[qty]))
        ref_name = ref["settings"].get("label", "reference")
        scale = [None, 0.25, 0.5, 1.0, 2.0][self.im_scale.currentIndex()]
        self.im_view.set_image(img, n, f"{meas['settings'].get('label', '')} vs {ref_name}", scale)
        self.im_last = (img, n)
        self.im_interp.setText("")
        self.im_info.setText(f"<span style='color:{GREEN}'>{len(meas['pairs'])} pairs compared</span> · largest "
                             f"change {dv * 100:.2f}% · fit residual {img['residual'] * 100:.0f}%"
                             + (f"<br><span style='color:{ORANGE}'>{why}</span>" if why else "")
                             + ("<br><span style='color:#6e6e73'>Very small changes (< 0.2%) are close to the "
                                "noise: the object may be too small or too far from the electrodes.</span>"
                                if dv < 0.002 else ""))

    def im_interpret(self):
        img = getattr(self, "im_last", None)
        if not img or not self.im_view.img:
            self.im_interp.setText("Make an image first.")
            return
        r = interpret(img[0], img[1], self.im_tank.value())
        self.im_view.set_overlay(r)
        self.im_interp.setText(interpret_text(r, img[1]))

    def im_measure_ref(self):
        if not hasattr(self, "et_ref_start"):
            return
        if self.et_ref_running():
            self.et_abort("stopped by user")
            return
        self.et_ref_start()
        if self.et_ref_running():
            self.im_ref_btn.setText("Stop")
            from PySide6.QtCore import QTimer

            def wait():
                r = self.et_run
                if r and r.get("kind") == "reference":
                    pct = int(100 * r.get("done", 0) / max(1, r.get("total", 1)))
                    self.im_info.setText(f"Measuring the empty tank… {pct}%")
                    QTimer.singleShot(300, wait)
                else:
                    self.im_ref_btn.setText("Measure empty tank")
                    self.im_refresh()
            QTimer.singleShot(300, wait)

    def im_matlab(self, folder):
        e = os.path.join(folder, "eidors")
        return (f"run('<path to eidors>\\startup.m')\ncd('{e}')\nexample_difference")

    def im_copy(self):
        if self.im_cmd.property("full"):
            QApplication.clipboard().setText(self.im_cmd.property("full"))
            self.log("MATLAB commands copied to the clipboard.", "sys")

    def im_open(self):
        fd = self.im_meas.currentData()
        if fd and os.path.isdir(os.path.join(fd, "eidors")):
            os.startfile(os.path.join(fd, "eidors"))
