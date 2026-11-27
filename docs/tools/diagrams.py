"""Clean block diagram and software architecture figure (PIL, drawn at 2x and scaled down)."""
import os
from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'figures')
os.makedirs(OUT, exist_ok=True)
S = 2                                       # supersampling
INK, SUB, LINE = (28, 32, 42), (96, 102, 118), (70, 78, 96)
CTRL, SIG = (0, 113, 227), (230, 120, 20)
FILL, EDGE = (246, 248, 252), (176, 186, 204)


def F(sz, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", sz * S)
    except OSError:
        return ImageFont.load_default()


class Canvas:
    def __init__(self, w, h):
        self.im = Image.new("RGB", (w * S, h * S), "white")
        self.d = ImageDraw.Draw(self.im)

    def box(self, x, y, w, h, title, sub="", fill=FILL, edge=EDGE, tsize=19):
        self.d.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], 14 * S, fill=fill, outline=edge, width=2 * S)
        cy = y + h / 2
        self.d.text(((x + w / 2) * S, (cy - (10 if sub else 0)) * S), title, fill=INK, font=F(tsize, True), anchor="mm")
        if sub:
            self.d.text(((x + w / 2) * S, (cy + 14) * S), sub, fill=SUB, font=F(13), anchor="mm")

    def path(self, pts, color, head=True, start_head=False, width=3, dash=False):
        P = [(x * S, y * S) for x, y in pts]
        if dash:
            for (x1, y1), (x2, y2) in zip(P, P[1:]):
                import math
                L = math.hypot(x2 - x1, y2 - y1)
                n = max(1, int(L / (14 * S)))
                for k in range(0, n, 2):
                    a, b = k / n, min(1, (k + 1) / n)
                    self.d.line([(x1 + (x2 - x1) * a, y1 + (y2 - y1) * a), (x1 + (x2 - x1) * b, y1 + (y2 - y1) * b)],
                                fill=color, width=width * S)
        else:
            self.d.line(P, fill=color, width=width * S, joint="curve")
        if head:
            self._head(P[-2], P[-1], color)
        if start_head:
            self._head(P[1], P[0], color)

    def _head(self, a, b, color):
        import math
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        L, wdt = 13 * S, 0.45
        self.d.polygon([b, (b[0] - L * math.cos(ang - wdt), b[1] - L * math.sin(ang - wdt)),
                        (b[0] - L * math.cos(ang + wdt), b[1] - L * math.sin(ang + wdt))], fill=color)

    def label(self, x, y, text, color=SUB, size=13, anchor="mm", bold=False):
        self.d.text((x * S, y * S), text, fill=color, font=F(size, bold), anchor=anchor)

    def save(self, name):
        w, h = self.im.size
        self.im.resize((w // S, h // S), Image.LANCZOS).save(os.path.join(OUT, name))
        print("saved", name)


# ------------------------------------------------------------------ block diagram
c = Canvas(1000, 520)
c.d.rounded_rectangle([20 * S, 18 * S, 980 * S, 128 * S], 16 * S, fill=(240, 246, 255))
c.label(34, 30, "CONTROL PATH", CTRL, 12, "lm", True)
c.d.rounded_rectangle([20 * S, 150 * S, 980 * S, 505 * S], 16 * S, fill=(255, 247, 238))
c.label(34, 162, "MEASUREMENT PATH", SIG, 12, "lm", True)
c.box(40, 45, 130, 70, "PC", "control software")
c.box(225, 45, 150, 70, "Arduino Uno", "serial commands")
c.box(425, 45, 140, 70, "Level shifter", "5 V ↔ 3.3 V")
c.box(615, 45, 170, 70, "MCP23017", "I/O expander · 0x20")
c.box(560, 205, 150, 70, "ADG1606 A", "16:1 multiplexer")
c.box(800, 205, 150, 70, "ADG1606 B", "16:1 multiplexer")
c.box(60, 300, 230, 80, "EVAL-AD5933EBZ", "impedance converter · 16 MHz")
# tank
cx, cy, r = 755, 400, 62
c.d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], fill=(232, 241, 255), outline=(90, 130, 200), width=3 * S)
import math
for k in range(16):
    a = -math.pi / 2 + 2 * math.pi * k / 16
    ex, ey = cx + r * math.cos(a), cy + r * math.sin(a)
    c.d.ellipse([(ex - 4) * S, (ey - 4) * S, (ex + 4) * S, (ey + 4) * S], fill=(40, 45, 60))
c.label(cx, cy - 6, "saline tank", (40, 70, 130), 14, bold=True)
c.label(cx, cy + 14, "16 electrodes", SUB, 12)
# control connections
c.path([(170, 80), (225, 80)], CTRL, True, True); c.label(197, 70, "USB")
c.path([(375, 80), (425, 80)], CTRL); c.label(400, 70, "I2C")
c.path([(565, 80), (615, 80)], CTRL); c.label(590, 70, "I2C")
c.path([(670, 115), (670, 160), (635, 160), (635, 205)], CTRL); c.label(600, 178, "port A", CTRL, 12)
c.path([(730, 115), (730, 160), (875, 160), (875, 205)], CTRL); c.label(910, 178, "port B", CTRL, 12)
c.label(742, 140, "EN, A0–A3", CTRL, 11, "lm")
# measurement connections
c.path([(105, 115), (105, 300)], CTRL, True, True); c.label(80, 205, "USB", SUB, 13)
c.path([(290, 320), (500, 320), (500, 240), (560, 240)], SIG); c.label(395, 308, "VOUT → D (MUX A)", SIG, 12)
c.path([(950, 240), (968, 240), (968, 490), (175, 490), (175, 380)], SIG); c.label(560, 480, "D (MUX B) → VIN", SIG, 12)
c.path([(635, 275), (715, 346)], LINE, width=2); c.label(668, 316, "S1–S16", SUB, 12, "rm")
c.path([(875, 275), (795, 346)], LINE, width=2); c.label(842, 316, "S1–S16", SUB, 12, "lm")
c.path([(710, 240), (800, 240)], LINE, head=False, width=2, dash=True)
c.label(755, 256, "Sk(A) = Sk(B) = Ek", SUB, 11)
c.save("block_diagram.png")

# ------------------------------------------------------------------ software architecture
c = Canvas(1000, 560)
rows = [
    ("User interface (PySide6)", (240, 246, 255), CTRL,
     ["Multiplexer", "AD5933\nImpedance", "All Test", "Wiring Test", "Electrode\nTest", "Image"]),
    ("Measurement logic", (243, 250, 244), (40, 150, 70),
     ["ShortCal ·\ndrift check", "patterns ·\nring order", "difference\nimage (FEM)", "interpretation", "EIDORS\nexport", "data files ·\nsettings"]),
    ("Hardware access", (255, 247, 238), SIG,
     ["serial link\n(115200 baud)", "arduino-cli\n(compile, upload)", "AD5933 bridge\n(32-bit, JSON)", "start-up\ndependency check"]),
]
y = 20
for title, bg, col, items in rows:
    c.d.rounded_rectangle([20 * S, y * S, 980 * S, (y + 128) * S], 16 * S, fill=bg)
    c.label(34, y + 14, title.upper(), col, 12, "lm", True)
    n = len(items)
    bw = (930 - (n - 1) * 14) / n
    for k, it in enumerate(items):
        x = 35 + k * (bw + 14)
        c.d.rounded_rectangle([x * S, (y + 34) * S, (x + bw) * S, (y + 112) * S], 12 * S, fill="white", outline=EDGE, width=2 * S)
        lines = it.split("\n")
        for j, ln in enumerate(lines):
            c.label(x + bw / 2, y + 73 + (j - (len(lines) - 1) / 2) * 20, ln, INK, 14, bold=(j == 0))
    y += 140
for k, (x, t) in enumerate(((180, "Arduino Uno  →  MCP23017  →  2 × ADG1606"), (690, "ADI USB driver  →  EVAL-AD5933EBZ"))):
    c.d.rounded_rectangle([(x - 160) * S, (y + 6) * S, (x + 160 + (90 if k else 0)) * S, (y + 56) * S], 12 * S,
                          fill=(248, 248, 250), outline=EDGE, width=2 * S)
    c.label(x + (45 if k else 0), y + 31, t, INK, 14, bold=True)
c.path([(180, y - 14), (180, y + 6)], LINE); c.path([(735, y - 14), (735, y + 6)], LINE)
c.save("software_architecture.png")
