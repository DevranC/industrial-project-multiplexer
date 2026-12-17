"""Builds docs/report.pdf (A4, numbered pages) from HTML with Qt's text engine.
Run: python docs/tools/make_report.py  (needs PySide6, Pillow, numpy)"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tempfile
SCR = os.path.join(tempfile.gettempdir(), 'report_build')
os.makedirs(SCR, exist_ok=True)
from PIL import Image, ImageDraw, ImageFont, ImageOps
from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter,
                           QPen, QTextDocument)

from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)

# ---------------------------------------------------------------- figures
def font(sz, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", sz)
    except OSError:
        return ImageFont.load_default()


def block_diagram(path):
    W, H = 1800, 760
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    def box(x, y, w, h, title, sub=""):
        d.rounded_rectangle([x, y, x + w, y + h], 18, outline=(60, 70, 90), width=4, fill=(244, 247, 252))
        d.text((x + w / 2, y + h / 2 - (16 if sub else 0)), title, fill=(20, 25, 35), font=font(34, True), anchor="mm")
        if sub:
            d.text((x + w / 2, y + h / 2 + 26), sub, fill=(90, 95, 110), font=font(26), anchor="mm")
    def arrow(x1, y1, x2, y2, label="", two=False):
        d.line([x1, y1, x2, y2], fill=(60, 70, 90), width=4)
        import math
        a = math.atan2(y2 - y1, x2 - x1)
        for (px, py, aa) in ([(x2, y2, a)] + ([(x1, y1, a + math.pi)] if two else [])):
            d.polygon([(px, py), (px - 22 * math.cos(aa - 0.4), py - 22 * math.sin(aa - 0.4)),
                       (px - 22 * math.cos(aa + 0.4), py - 22 * math.sin(aa + 0.4))], fill=(60, 70, 90))
        if label:
            d.text(((x1 + x2) / 2, (y1 + y2) / 2 - 22), label, fill=(70, 75, 90), font=font(24), anchor="mm")
    box(40, 300, 230, 150, "PC", "control software")
    box(400, 120, 300, 150, "Arduino Uno", "serial commands")
    box(820, 120, 300, 150, "MCP23017", "I/O expander, 0x20")
    box(1260, 40, 300, 140, "ADG1606 A", "16:1 mux")
    box(1260, 470, 300, 140, "ADG1606 B", "16:1 mux")
    box(400, 470, 300, 150, "EVAL-AD5933EBZ", "impedance converter")
    d.ellipse([1600, 250, 1770, 420], outline=(60, 110, 200), width=5, fill=(230, 240, 255))
    d.text((1685, 335), "tank", fill=(30, 60, 120), font=font(30, True), anchor="mm")
    d.text((1685, 440), "16 electrodes", fill=(90, 95, 110), font=font(24), anchor="mm")
    arrow(270, 340, 400, 210, "USB", True)
    arrow(270, 410, 400, 540, "USB", True)
    arrow(700, 195, 820, 195, "I2C")
    arrow(1120, 170, 1260, 120, "port A")
    arrow(1120, 230, 1260, 520, "port B")
    arrow(700, 520, 1260, 120, "VOUT → D")
    arrow(1260, 560, 700, 580, "D → VIN")
    arrow(1560, 110, 1640, 270, "S1–S16")
    arrow(1560, 540, 1640, 400, "S1–S16")
    im.save(path)


def results_grid(path):
    sys.path.insert(0, os.path.join(ROOT, "software"))
    from PySide6.QtWidgets import QApplication
    import imagetab as IT
    base = os.path.join(ROOT, "software", "electrode_test", "measurements")
    names = [("emptytank1", "(a) empty tank vs. reference"), ("aluobject", "(b) aluminium block"),
             ("plastic_object", "(c) plastic object"), ("plaasticpos2", "(d) plastic object at electrode 5")]
    tiles = []
    for key, lab in names:
        fd = next(os.path.join(base, d) for d in sorted(os.listdir(base)) if key in d)
        m = IT.load_run(fd); ref = IT.load_run(m["settings"]["reference"])
        v = IT.ImageView(); v.resize(600, 680)
        v.set_image(IT.difference_image(ref, m, "z", 0.5), 16, "", 1.0)
        tmp = os.path.join(SCR, "tile_" + key + ".png"); v.grab().save(tmp)
        im = Image.open(tmp).convert("RGB")
        im = im.crop((0, 0, im.width, im.height - 40))
        im.thumbnail((700, 700))
        t = Image.new("RGB", (720, im.height + 60), "white")
        t.paste(im, ((720 - im.width) // 2, 0))
        ImageDraw.Draw(t).text((360, im.height + 28), lab, fill=(30, 30, 30), font=font(30), anchor="mm")
        tiles.append(t)
    h = max(t.height for t in tiles)
    out = Image.new("RGB", (1440, 2 * h), "white")
    for i, t in enumerate(tiles):
        out.paste(t, ((i % 2) * 720, (i // 2) * h))
    out.save(path)


def side_by_side(paths, path, h=900):
    ims = [ImageOps.exif_transpose(Image.open(p)).convert("RGB") for p in paths]
    ims = [im.resize((round(im.width * h / im.height), h)) for im in ims]
    out = Image.new("RGB", (sum(i.width for i in ims) + 30 * (len(ims) - 1), h), "white")
    x = 0
    for im in ims:
        out.paste(im, (x, 0)); x += im.width + 30
    out.save(path, quality=90)


figs = {}
figs["block"] = os.path.join(ROOT, "docs", "figures", "block_diagram.png")
figs["arch"] = os.path.join(ROOT, "docs", "figures", "software_architecture.png")
for k, f in (("mux", "01_multiplexer.png"), ("shortcal", "03_ad5933_calibration_shortcal.png"),
             ("checks", "06_electrode_test_ready_checks.png"), ("patterns", "07_electrode_test_patterns.png")):
    figs[k] = os.path.join(ROOT, "docs", "screenshots", f)
figs["position"] = os.path.join(ROOT, "docs", "screenshots", "12_position_check.png")
figs["interp"] = os.path.join(ROOT, "docs", "screenshots", "14_image_interpretation.png")
figs["wiring"] = os.path.join(ROOT, "docs", "screenshots", "05_wiring_test.png")
for k in ("mux", "shortcal", "checks", "patterns", "position", "interp", "wiring"):
    im = Image.open(figs[k]).convert("RGB")                  # drop the console strip at the bottom
    im = im.crop((0, 0, im.width, int(im.height * 0.79)))
    figs[k] = os.path.join(SCR, "crop_" + k + ".png"); im.save(figs[k])
figs["results"] = os.path.join(SCR, "fig_results.png"); results_grid(figs["results"])
figs["assembly"] = os.path.join(SCR, "fig_assembly.jpg")
side_by_side([os.path.join(ROOT, "docs", "photos", "soldering_adg1606_rework_station.jpg"),
              os.path.join(ROOT, "docs", "photos", "adg1606_adapter_inspection.jpg")], figs["assembly"])
figs["setup"] = os.path.join(ROOT, "docs", "photos", "test_setup_overview.jpg")
figs["tank"] = os.path.join(ROOT, "docs", "photos", "saline_tank_16_electrodes.jpg")

# ---------------------------------------------------------------- text
CSS = """
body { font-family: 'Times New Roman'; font-size: 11pt; }
h1 { font-size: 15pt; margin-top: 18px; }
h2 { font-size: 12.5pt; margin-top: 12px; }
p { margin-top: 4px; margin-bottom: 6px; text-align: justify; }
td, th { font-size: 9.5pt; padding: 3px 6px; }
th { background-color: #e8ebf0; }
.cap { font-size: 9.5pt; text-align: center; color: #333333; }
.eq { text-align: center; font-style: italic; }
"""


def fig(key, width_frac, n, caption):
    return (f'<p align="center"><img src="{key}" width="{{W{int(width_frac * 100)}}}"></p>'
            f'<p class="cap"><b>Figure {n}.</b> {caption}</p>')


def table(n, caption, head, rows):
    h = "".join(f"<th>{c}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (f'<p class="cap"><b>Table {n}.</b> {caption}</p>'
            f'<table border="1" cellspacing="0" cellpadding="3" align="center" width="100%" '
            f'style="border-collapse: collapse; border-color: #9aa3b0;"><tr>{h}</tr>{b}</table><br>')


HTML = f"""<html><head><style>{CSS}</style></head><body>
<br><br><h1 align="center" style="font-size:22pt;">A 16-Electrode Impedance Test Bench<br>for Saline-Tank Electrical Impedance Tomography</h1>
<p align="center" style="font-size:12pt;">Hardware bring-up, control software and first difference images</p>
<p align="center" style="font-size:11pt; margin-top:18px;">Industrial Project · Faculty of Electrical Engineering, THWS<br>Supervisor: Prof. Dr. Mark Eberspächer</p>
<p align="center" style="font-size:11pt;">November 2026</p>
<br>
<p><b>Abstract.</b> We describe a breadboard test bench that measures the impedance between any two of 16
electrodes on the wall of a 10 cm saline tank. An Arduino Uno controls two ADG1606 16:1 analog multiplexers
through an MCP23017 I/O expander; the selected electrode pair is connected to an EVAL-AD5933EBZ impedance
converter. A Python control application calibrates the signal chain (gain factor and multiplexer
on-resistance), detects the electrode order from a saline-only measurement, measures all 120 electrode pairs
at 30 kHz and reconstructs difference images with a one-step Gauss–Newton solver on a 2D finite-element
model. With an empty tank the data change by at most 0.27 % between two measurements one minute apart, while
plastic and aluminium objects change the data by 5–15 % and appear 15–28 times above the image noise. A plastic
object placed at electrode 5 is reconstructed at position 5.1. All runs are exported in a format that loads
directly into EIDORS.</p>

<h1>1. Introduction</h1>
<p>Electrical impedance tomography (EIT) estimates the conductivity distribution inside an object from
impedance measurements on its boundary [1]. Before building the final PCB we needed a test bench on which the
complete signal chain – electrode selection, impedance measurement, calibration and image reconstruction –
could be brought up and checked step by step. The bench described here is built on a breadboard and uses the
evaluation board of the AD5933 [4]. The aim was not image quality for its own sake but a setup in which every
fault can be located: wiring errors of the multiplexer control lines, soldering defects of the fine-pitch
multiplexers, contact problems and drift.</p>
<p>Section 2 gives an overview of the system, Sections 3 and 4 describe the hardware and the software,
Section 5 the measurement procedure and Section 6 the first results. Limitations are discussed in Section 7.</p>

<h1>2. System overview</h1>
<p>Figure 1 shows the signal path. The PC sends text commands to the Arduino over USB; the Arduino writes the
channel codes of both multiplexers to the two ports of the MCP23017 over I2C. MUX A connects the AD5933 output
(VOUT) to one electrode, MUX B connects a second electrode to the AD5933 input (VIN). Every source pin Sk of
MUX A is wired to the same Sk of MUX B and to one electrode, so the AD5933 measures the impedance between the
two selected electrodes (2-terminal measurement). The AD5933 is read by the PC through its own USB
interface.</p>
{fig("block", 0.95, 1, "Block diagram of the test bench.")}
{fig("setup", 0.62, 2, "Breadboard test setup: Arduino Uno, MCP23017, the two multiplexers on adapter boards, the EVAL-AD5933EBZ and the tank.")}

<h1>3. Hardware</h1>
<h2>3.1 Components</h2>
{table(1, "Main components of the test bench.", ["Component", "Function"], [
 ["Arduino Uno", "USB serial command interface (115200 baud), I2C master"],
 ["MCP23017 (DIP-28)", "16-bit I/O expander at address 0x20, 3.3 V supply, I2C via level shifter"],
 ["2 × ADG1606 (TSSOP-28)", "16:1 analog multiplexers on TSSOP-to-DIP adapters"],
 ["EVAL-AD5933EBZ", "impedance converter, 16 MHz clock, USB to the PC"],
 ["Saline tank", "3D-printed, inner Ø 10 cm, 16 electrodes, 25 mm high"]])}
<h2>3.2 Multiplexer control and electrode map</h2>
<p>A channel is selected by writing its number minus one to the address inputs A3…A0 and setting EN high;
with EN low all switches are open. Table 2 lists the control wiring. The electrode map is the same for both
multiplexers and follows the PCB routing: S1–S8 are electrodes E1–E8 and S9–S16 are E16–E9.</p>
{table(2, "MCP23017 to ADG1606 control wiring (MCP23017 DIP pin numbers in brackets).", ["Signal", "MUX A", "MUX B", "ADG1606 pin"], [
 ["EN", "GPA7 (28)", "GPB0 (1)", "18"], ["A0", "GPA6 (27)", "GPB1 (2)", "17"], ["A1", "GPA5 (26)", "GPB2 (3)", "16"],
 ["A2", "GPA4 (25)", "GPB4 (5)", "15"], ["A3", "GPA3 (24)", "GPB5 (6)", "14"]])}
<h2>3.3 Assembly</h2>
<p>The ADG1606 multiplexers in TSSOP-28 packages were soldered onto adapter boards with a rework station and
inspected under a microscope (Figure 3). Each adapter was then checked with a multimeter for shorts between
neighbouring pins and from every source pin to the supply. The control side (Arduino, level shifter,
MCP23017) was built and tested first; the multiplexers and the electrode links were added afterwards and
checked with the wiring tests of the software before the tank was connected.</p>
{fig("assembly", 0.80, 3, "Soldering of the ADG1606 on its adapter with a rework station (left) and microscope inspection (right).")}
<h2>3.4 Faults found during bring-up</h2>
{table(3, "Faults found during bring-up and how they were located.", ["Symptom", "Cause", "Detected by"], [
 ["S5–S8 behave like S1–S4", "address line A2 not connected", "address-line test"],
 ["S9–S16 behave like S1–S8", "address line A3 not connected", "address-line test, continuity"],
 ["two address lines change together", "short between two MCP23017 outputs", "MCP pin test"],
 ["one channel without signal", "solder bridge between S8 and the supply pin", "address-line test, continuity"],
 ["one channel noisy", "loose breadboard contact", "ShortCal statistics"],
 ["common shift of about 1.5 Ω", "contact in the AD5933–multiplexer path", "ShortCal drift check"]])}

<h1>4. Software</h1>
<h2>4.1 Structure</h2>
<p>The control application is written in Python with PySide6. It is organised in three layers (Figure 4): the
user interface with one tab per task, the measurement logic (calibration, patterns, electrode order, image
reconstruction, export) and the hardware access. Because the Analog Devices USB driver is a 32-bit library, a
small helper process in a 32-bit Python talks to the AD5933 and exchanges JSON messages with the application;
its register sequence follows the evaluation software of the manufacturer. The Arduino receives plain text
commands over the serial port and confirms every channel selection after reading the MCP23017 outputs back.
A start-up check verifies all dependencies and installs the missing Python packages before the application
opens.</p>
{fig("arch", 0.92, 4, "Software architecture.")}
<h2>4.2 Functions</h2>
<p>Table 4 summarises what the application does. The individual tabs are shown in Figures 5–10.</p>
{table(4, "Functions of the control software.", ["Area", "Functions"], [
 ["Multiplexers", "manual channel selection, live view of EN/A0–A3, channel scan, sketch upload, command console"],
 ["AD5933", "sweep settings, register access, temperature, |Z| / phase / raw plots, CSV export"],
 ["Calibration", "gain factor; ShortCal per electrode with outlier rejection, smoothing and flags; drift check; saved tables checked against the settings"],
 ["Wiring checks", "MCP23017 pin test; address-line test over 16 × 16 combinations with automatic fault diagnosis"],
 ["Electrode Test", "ready check, five measurement patterns with time estimates, live tank view, results table, automatic saving"],
 ["Electrode order", "order around the tank from a saline-only measurement; optional orientation check with a metal piece"],
 ["Imaging", "empty-tank reference per pattern, difference image, fixed or automatic colour scale, object interpretation"],
 ["Data", "raw data and all settings per run, EIDORS export with MATLAB/Octave loader"]])}
<h2>4.3 User interface</h2>
<p>The <b>Multiplexer</b> tab (Figure 5) selects channels by hand and shows the control lines as they are written
to the MCP23017. The <b>AD5933 Impedance</b> tab holds the sweep settings, the gain-factor calibration and the
ShortCal card with its per-electrode result table (Figure 6). The <b>Wiring Test</b> tab contains the reference
table of all control wires, the MCP pin test and the address-line test (Figure 7). The <b>Electrode Test</b> tab is
arranged in the order of a measurement: connection check, optional calibration and wiring check (Figure 8),
pattern and frequency selection with the empty-tank reference (Figure 9), and the run itself with a live view
of the pair being measured.</p>
{fig("mux", 0.92, 5, "Multiplexer tab: channel selection and state of the control lines of both multiplexers.")}
{fig("shortcal", 0.92, 6, "AD5933 tab with the ShortCal card and the per-electrode table of the series impedance Z<sub>0</sub>.")}
{fig("wiring", 0.92, 7, "Wiring Test tab: reference table of the control wiring, MCP pin test and address-line test.")}
{fig("checks", 0.92, 8, "Electrode Test: connection check, internal-resistance calibration and wiring check before a measurement.")}
{fig("patterns", 0.92, 9, "Electrode Test: measurement patterns with the number of pairs and the estimated duration.")}
<h2>4.4 Calibration</h2>
<p>The magnitude of the AD5933 DFT result is converted into an impedance with a gain factor obtained from a
known resistor Z<sub>cal</sub> = 50 Ω:</p>
<p class="eq">GF = 1 / (Z<sub>cal</sub> · |DFT|),&nbsp;&nbsp;&nbsp;&nbsp;|Z| = 1 / (GF · |DFT|).</p>
<p>The on-resistance of the two multiplexer switches and the wiring are removed with a short calibration
(ShortCal). Both multiplexers select the same electrode k, so the measured impedance Z<sub>0</sub>(k) contains
only these series parts. A measurement between electrodes i and j is corrected in the complex domain:</p>
<p class="eq">Z<sub>ij</sub> = Z<sub>meas</sub> − ( Z<sub>0</sub>(i) + Z<sub>0</sub>(j) ) / 2.</p>
<p>N sweeps are averaged per electrode, sweeps that deviate strongly from the median are discarded, and the
table is smoothed over frequency. The measured Z<sub>0</sub> was about 9.7–10.2 Ω per electrode with a
sweep-to-sweep standard deviation of about 0.03–0.1 Ω. A table is stored together with all AD5933 settings and
is only applied when they match. A drift check re-measures two electrodes and removes a common shift without a
full calibration.</p>
<h2>4.5 Measurement patterns</h2>
{table(5, "Measurement patterns for 16 electrodes.", ["Pattern", "Pairs", "Purpose"], [
 ["Adjacent", "16", "contact check"], ["Opposite", "8", "current through the centre"],
 ["Skip-k", "16", "pairs k electrodes apart"], ["All pairs", "120", "imaging (used for the results)"],
 ["All pairs, both directions", "240", "imaging and reciprocity check"]])}
<h2>4.6 Electrode order from a saline measurement</h2>
<p>In a homogeneous tank the impedance between two electrodes increases with their distance. Each measurement
also contains the contact impedances of both electrodes, Z<sub>ab</sub> = c<sub>a</sub> + c<sub>b</sub> + g(d<sub>ab</sub>).
On a ring the sum of g over a row is the same for every electrode, so c<sub>a</sub> follows from the row mean up
to a constant and can be removed. The order of the electrodes around the tank is then the closed tour with the
smallest sum of neighbour impedances (solved by nearest-neighbour construction and 2-opt). For the test tank
the neighbour impedance was 82 Ω and the opposite-electrode impedance 106 Ω after removing the contact terms,
and the order was found unambiguously (Figure 10). An optional step with a metal piece at two marked positions
determines the rotation and the direction of the numbering.</p>
{fig("position", 0.92, 10, "Position check: found order in electrode and mux-channel numbers, and the drawing of the tank with the wire electrode at each position.")}
<h2>4.7 Difference imaging and interpretation</h2>
<p>For each pattern an empty-tank reference v<sub>ref</sub> is recorded. Images are reconstructed from the
normalised difference Δv = (v<sub>obj</sub> − v<sub>ref</sub>) / v<sub>ref</sub>, which largely cancels the contact
impedances. The forward model is a 2D disk discretised with 640 linear triangles; electrodes are boundary nodes
and the drive and measurement pattern of each pair is the pair itself. With the Jacobian J normalised to the
homogeneous solution, one Gauss–Newton step with the NOSER prior [2] gives the relative conductivity change</p>
<p class="eq">Δσ = ( J<sup>T</sup>J + λ<sup>2</sup> diag(J<sup>T</sup>J) )<sup>−1</sup> J<sup>T</sup> Δv,&nbsp;&nbsp;&nbsp;λ = 0.5.</p>
<p>This is the default difference solver of EIDORS [3]. For a quick interpretation the connected region above
half of the image peak is taken as the object; its area, centroid and second moments give an equivalent size,
the position and the elongation (Figure 12).</p>
<h2>4.8 Data and EIDORS export</h2>
<p>Every run is stored with its raw data, all settings, the reference used and an EIDORS export. The export
contains a MATLAB/Octave loader that builds the stimulation structure (one pattern per electrode pair) and the
data object, and an example script for difference reconstruction.</p>

<h1>5. Measurement procedure</h1>
<p>The tank was filled with saline to cover the electrodes. After the gain-factor calibration with a 50 Ω
resistor, ShortCal was run for all 16 electrodes and the wiring check was repeated with the tank connected.
The electrode order was determined from a saline-only measurement. An empty-tank reference was then recorded
with the all-pairs pattern at 30 kHz (5 samples averaged per pair, output range 0.2 V p-p, PGA ×1), followed by
measurements with a plastic object and an aluminium block at different positions. One complete set of 120
pairs took about 30 s.</p>

<h1 style="page-break-before: always;">6. Results</h1>
{table(6, "Results of the first test session. Image peak: largest relative conductivity change in the image.", ["Measurement", "Largest data change", "Image peak", "Reconstructed object"], [
 ["Empty tank, 1 min after the reference", "0.27 %", "0.09", "noise only"],
 ["Aluminium block", "15.5 %", "1.51", "conductive, elongated, near electrodes 12–13"],
 ["Empty tank after removing the aluminium", "1.7 %", "0.17", "drift"],
 ["Plastic object", "4.7 %", "1.47", "insulating, near electrode 12"],
 ["Plastic object at electrode 5", "15.5 %", "2.49", "insulating, centre at position 5.1"]])}
<p>Figure 11 shows the reconstructions on a common colour scale. The empty-tank measurement is almost
uniform, while both objects stand out clearly; aluminium is reconstructed as more conductive and plastic as
less conductive than the saline. The plastic object placed at electrode 5 appears at position 5.1, which
confirms the electrode order, the direction of the numbering and the reconstruction together. The rectangular
aluminium block is reported as elongated (Figure 12 shows the interpretation of the plastic object). All 120
measurements of a session agree with a homogeneous tank model within about 1 % RMS.</p>
{fig("results", 0.62, 11, "Difference images on a common colour scale (±1): blue less conductive, red more conductive than the reference. Electrode 1 is at the top, numbering clockwise.")}
{fig("interp", 0.92, 12, "Image tab with the interpretation of the plastic object at electrode 5 (dashed outline: estimated object).")}

<h1>7. Discussion</h1>
<p><b>2-terminal measurement.</b> Current and voltage use the same two electrodes, so every measurement
contains the electrode contact impedance. Difference imaging removes most of it, but absolute images are not
possible and the sensitivity in the centre of the tank is low. A 4-terminal front end (separate current
injection and voltage sensing) would remove this limitation.</p>
<p><b>Drift.</b> An empty-tank measurement four minutes after the reference, with an object having been in
the water in between, differed by 1.7 %. Temperature and water movement change the saline conductivity, so a
fresh reference before every object gives cleaner images.</p>
<p><b>Model.</b> The reconstruction uses a 2D model with point electrodes, while the electrodes are about
25 mm high and the objects are three-dimensional. Sizes from the interpretation are therefore rough (we
estimate ±30–50 %); small objects appear larger and corners are rounded. A 3D model with the real electrode
geometry in EIDORS is the next step.</p>
<p><b>Breadboard.</b> Most faults found during bring-up were contact and soldering problems typical for a
breadboard build. The software checks (MCP pin test, address-line test, ShortCal statistics and drift check)
located each of them; they will be used again for the PCB.</p>

<h1>8. Conclusion</h1>
<p>The test bench measures all 120 electrode pairs of a 16-electrode tank in about 30 s with a noise level of
about 0.3 % and detects plastic and metal objects of a few centimetres well above this level. The software
covers the complete chain from wiring checks and calibration to images and an EIDORS export, and it located
every hardware fault met during bring-up. The next steps are the transfer to the PCB, a 4-terminal
measurement and 3D reconstruction in EIDORS.</p>

<h1>References</h1>
<p>[1] D. S. Holder (ed.), <i>Electrical Impedance Tomography: Methods, History and Applications</i>. Bristol: IOP Publishing, 2005.</p>
<p>[2] M. Cheney, D. Isaacson, J. C. Newell, S. Simske and J. Goble, "NOSER: An algorithm for solving the inverse conductivity problem," <i>Int. J. Imaging Syst. Technol.</i>, vol. 2, pp. 66–75, 1990.</p>
<p>[3] A. Adler and W. R. B. Lionheart, "Uses and abuses of EIDORS: an extensible software base for EIT," <i>Physiol. Meas.</i>, vol. 27, no. 5, pp. S25–S42, 2006.</p>
<p>[4] Analog Devices, <i>AD5933: 1 MSPS, 12-Bit Impedance Converter, Network Analyzer</i>, data sheet.</p>
<p>[5] Analog Devices, <i>ADG1606/ADG1607: 16-Channel / Differential 8-Channel Multiplexers</i>, data sheet.</p>
<p>[6] Microchip Technology, <i>MCP23017/MCP23S17: 16-Bit I/O Expander with Serial Interface</i>, data sheet.</p>
</body></html>"""

# ---------------------------------------------------------------- render
out = os.path.join(ROOT, 'docs', 'report.pdf')
wr = QPdfWriter(out)
wr.setPageSize(QPageSize(QPageSize.A4))
wr.setPageMargins(QMarginsF(22, 20, 22, 22), QPageLayout.Millimeter)
wr.setResolution(96)
wr.setTitle("A 16-Electrode Impedance Test Bench for Saline-Tank EIT")
rect = wr.pageLayout().paintRectPixels(wr.resolution())
W, H = rect.width(), rect.height()
foot = 30
html = HTML
for pct in (95, 92, 90, 80, 62):
    html = html.replace("{W%d}" % pct, str(int(W * pct / 100)))
doc = QTextDocument()
doc.documentLayout().setPaintDevice(wr)
for k, p in figs.items():
    doc.addResource(QTextDocument.ImageResource, QUrl(k), QImage(p))
doc.setDefaultFont(QFont("Times New Roman", 11))
doc.setHtml(html)
doc.setPageSize(QSizeF(W, H - foot))
painter = QPainter(wr)
n = doc.pageCount()
for i in range(n):
    if i:
        wr.newPage()
    painter.save()
    painter.translate(0, -i * (H - foot))
    doc.drawContents(painter, QRectF(0, i * (H - foot), W, H - foot))
    painter.restore()
    if i:
        painter.setFont(QFont("Times New Roman", 9))
        painter.setPen(QColor(90, 90, 90))
        painter.drawText(QRectF(0, H - foot + 6, W, foot - 6), Qt.AlignHCenter | Qt.AlignVCenter, str(i + 1))
painter.end()
print("pages", n, out, os.path.getsize(out) // 1024, "KB")
