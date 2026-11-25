"""
Constants shared by the whole app: paths, mux bit tables, electrode map, AD5933 register names, colours.
"""

import os
import re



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
