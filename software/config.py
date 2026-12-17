"""
Constants shared by the whole app: paths, mux bit tables, electrode map, AD5933 register names, colours.
"""

import os
import re



APP_DIR = os.path.dirname(os.path.abspath(__file__))


SKETCH_DIR = os.path.join(os.path.dirname(APP_DIR), "firmware", "mux_test")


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


SIG_NAMES = ["EN", "A0", "A1", "A2", "A3"]

# MCP23017 pin of every multiplexer control input, as a number 0..15 (GPA0..GPA7 = 0..7, GPB0..GPB7 = 8..15),
# in the order EN, A0, A1, A2, A3. Defaults = breadboard test wiring (same as the sketch defaults).
# Changed on the Pin settings dialog; the Arduino keeps its own copy in EEPROM (command "pins").
MUX_PINS_DEFAULT = {"A": [7, 6, 5, 4, 3],          # GPA7 = EN, GPA6..GPA3 = A0..A3
                    "B": [8, 9, 10, 12, 13]}       # GPB0 = EN, GPB1, GPB2, GPB4, GPB5 = A0..A3 (rewired)
MUX_PINS = {m: list(v) for m, v in MUX_PINS_DEFAULT.items()}

# ADG1606 package pins of the control inputs and D (TSSOP-28; check the datasheet for other packages)
ADG_PINS_DEFAULT = {"EN": 18, "A0": 17, "A1": 16, "A2": 15, "A3": 14, "D": 28}
ADG_PINS = dict(ADG_PINS_DEFAULT)

PIN_FILE = os.path.join(APP_DIR, "pin_map.json")


def mcp_name(p):
    """0..15 -> 'GPA0'..'GPB7'"""
    return f"GPA{p}" if p < 8 else f"GPB{p - 8}"


def mcp_dip(p):
    """MCP23017 DIP-28 pin number: GPB0..7 = 1..8, GPA0..7 = 21..28."""
    return 21 + p if p < 8 else p - 7


def mux_word(m, ch):
    """16-bit MCP23017 output word (GPB7..GPA0) for MUX m on channel ch (0 = off, EN low)."""
    if ch < 1 or ch > 16:
        return 0
    pins = MUX_PINS[m]
    w = 1 << pins[0]
    for i in range(4):
        if (ch - 1) & (1 << i):
            w |= 1 << pins[i + 1]
    return w


def pin_map_problem(mux_pins):
    """None if valid, else a reason. Every control input needs its own MCP23017 pin."""
    used = [p for m in "AB" for p in mux_pins[m]]
    if any(not (0 <= p <= 15) for p in used):
        return "pins must be GPA0..GPB7"
    dup = sorted({mcp_name(p) for p in used if used.count(p) > 1})
    return ("used twice: " + ", ".join(dup)) if dup else None


def load_pin_map():
    """Read pin_map.json (if present) into MUX_PINS / ADG_PINS, in place."""
    import json
    try:
        with open(PIN_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
        mp = {m: [int(x) for x in d["mux"][m]] for m in "AB"}
        if all(len(mp[m]) == 5 for m in "AB") and not pin_map_problem(mp):
            for m in "AB":
                MUX_PINS[m][:] = mp[m]
        for k, v in (d.get("adg") or {}).items():
            if k in ADG_PINS and 1 <= int(v) <= 64:
                ADG_PINS[k] = int(v)
    except (OSError, ValueError, KeyError, TypeError):
        pass


def save_pin_map():
    import json
    with open(PIN_FILE, "w", encoding="utf-8") as fh:
        json.dump({"mux": MUX_PINS, "adg": ADG_PINS,
                   "note": "MCP23017 pin per control input, 0..15 = GPA0..GPB7, order EN, A0, A1, A2, A3"},
                  fh, indent=1)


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
