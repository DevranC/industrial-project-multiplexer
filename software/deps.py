"""
Dependency checks shared by the start-up checker (start.py) and the main app.
Standard library only, so it also works before PySide6 is installed.
"""

import glob
import importlib.util
import os
import shutil
import struct
import subprocess
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

ADI_URL = ("https://www.analog.com/en/resources/evaluation-hardware-and-software/"
           "evaluation-boards-kits/eval-ad5933.html")
PYTHON_URL = "https://www.python.org/downloads/windows/"
PY32_SPEC = "cpython-3.12-windows-x86-none"

# same lists the AD5933 bridge searches (kept in ad5933_bridge.py)
try:
    sys.path.insert(0, APP_DIR)
    from ad5933_bridge import DLL_PATHS, FW_PATHS
except Exception:                                   # pragma: no cover - bridge file missing
    DLL_PATHS, FW_PATHS = [], []


def run(args, timeout=20):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as ex:
        return -1, str(ex)


def find_arduino_cli():
    p = shutil.which("arduino-cli")
    if p:
        return p
    la = os.environ.get("LOCALAPPDATA", "")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    for c in [os.path.join(APP_DIR, "tools", "arduino-cli.exe"),
              os.path.join(la, "Microsoft", "WinGet", "Links", "arduino-cli.exe"),
              os.path.join(pf, "Arduino CLI", "arduino-cli.exe"),
              os.path.join(la, "Programs", "Arduino IDE", "resources", "app", "lib", "backend", "resources",
                           "arduino-cli.exe")]:
        if os.path.isfile(c):
            return c
    return None


def find_python32():
    appdata = os.environ.get("APPDATA", "")
    hits = sorted(glob.glob(os.path.join(appdata, "uv", "python", "cpython-3.*-windows-x86-none", "python.exe")))
    if hits:
        return hits[-1]
    for c in [r"C:\Program Files (x86)\Python312-32\python.exe", r"C:\Program Files (x86)\Python311-32\python.exe"]:
        if os.path.isfile(c):
            return c
    if shutil.which("py"):
        rc, out = run(["py", "-3-32", "-c", "import sys;print(sys.executable)"], 5)
        if rc == 0 and out.strip() and os.path.isfile(out.strip().splitlines()[-1]):
            return out.strip().splitlines()[-1]
    return None


def find_uv():
    p = shutil.which("uv")
    if p:
        return p
    scripts = os.path.join(os.path.dirname(sys.executable), "Scripts", "uv.exe")
    if os.path.isfile(scripts):
        return scripts
    user = glob.glob(os.path.join(os.environ.get("APPDATA", ""), "Python", "Python3*", "Scripts", "uv.exe"))
    if user:
        return user[0]
    hits = glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                                  "astral-sh.uv*", "uv.exe"))
    return hits[0] if hits else None


def has_module(name):
    importlib.invalidate_caches()
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


# ----------------------------------------------------------------------------- checks
# Every check returns (ok, detail). "fix" says how the checker can repair it:
#   ("pip", [...]) / ("py32",) / ("cli",) / ("core",) / ("url", URL, hint)
def check_python():
    bits = struct.calcsize("P") * 8
    v = sys.version_info
    ok = bits == 64 and v >= (3, 9)
    return ok, f"Python {v.major}.{v.minor}.{v.micro} {bits}-bit" + ("" if ok else " — need 64-bit Python 3.9 or newer")


def check_pyside():
    ok = has_module("PySide6") and has_module("PySide6.QtCharts")
    return ok, "PySide6 (Qt user interface)" if ok else "PySide6 is not installed"


def check_numpy():
    ok = has_module("numpy")
    return ok, "numpy (difference image)" if ok else "numpy is not installed"


def check_serial():
    ok = has_module("serial")
    return ok, "pyserial (Arduino serial link)" if ok else "pyserial is not installed"


def check_py32():
    p = find_python32()
    return bool(p), p or "not found — the ADI USB driver is 32-bit, so a 32-bit Python helper is needed"


def check_adi_driver():
    p = next((x for x in DLL_PATHS if os.path.isfile(x)), None)
    return bool(p), p or "ADI USB driver (ADI_CYUSB_USB4.dll) not found"


def check_firmware():
    p = next((x for x in FW_PATHS if os.path.isfile(x)), None)
    return bool(p), p or "AD5933_34FW.hex not found (installed with the ADI evaluation software)"


def check_cli():
    p = find_arduino_cli()
    return bool(p), p or "arduino-cli not found"


def check_core():
    cli = find_arduino_cli()
    if not cli:
        return False, "needs arduino-cli first"
    rc, out = run([cli, "core", "list"], 30)
    ok = rc == 0 and "arduino:avr" in out
    return ok, "arduino:avr core installed" if ok else "Arduino AVR core (arduino:avr) is not installed"


# (key, title, required, check, fix, what it is for)
CHECKS = [
    ("python", "Python 3 (64-bit)", True, check_python, ("url", PYTHON_URL,
     "Install the 64-bit Python from python.org (tick 'Add python.exe to PATH'), then start again."),
     "runs the app"),
    ("pyside", "PySide6", True, check_pyside, ("pip", ["PySide6"]), "user interface and charts"),
    ("serial", "pyserial", True, check_serial, ("pip", ["pyserial"]), "serial link to the Arduino"),
    ("numpy", "numpy", True, check_numpy, ("pip", ["numpy"]), "difference image on the Image tab"),
    ("py32", "32-bit Python helper", True, check_py32, ("py32",), "talks to the AD5933 board (ADI driver is 32-bit)"),
    ("adi", "ADI AD5933 evaluation software / USB driver", True, check_adi_driver, ("url", ADI_URL,
     "Download and install the EVAL-AD5933EBZ evaluation software from analog.com (it installs the USB driver "
     "and the board firmware), then press 'Check again'."), "USB driver for the EVAL-AD5933EBZ"),
    ("fw", "AD5933 board firmware", True, check_firmware, ("url", ADI_URL,
     "Comes with the ADI evaluation software. You can also copy AD5933_34FW.hex next to mux_app.py."),
     "downloaded to the board on connect"),
    ("cli", "arduino-cli", False, check_cli, ("cli",), "Verify / Upload of the Arduino sketch"),
    ("core", "Arduino AVR core", False, check_core, ("core",), "compiling for Arduino Uno / Nano"),
]


def check_all():
    out = []
    for key, title, required, fn, fix, use in CHECKS:
        try:
            ok, detail = fn()
        except Exception as ex:
            ok, detail = False, f"check failed: {ex}"
        out.append({"key": key, "title": title, "required": required, "ok": ok, "detail": detail,
                    "fix": fix, "use": use})
    return out


# ----------------------------------------------------------------------------- fixes
def fix_commands(item):
    """-> list of (description, argv) that install the missing item, or [] if it needs the user."""
    kind = item["fix"][0]
    py = sys.executable
    if kind == "pip":
        return [(f"pip install {' '.join(item['fix'][1])}",
                 [py, "-m", "pip", "install", "--upgrade", *item["fix"][1]])]
    if kind == "py32":
        uv = find_uv()
        cmds = [] if uv else [("pip install uv", [py, "-m", "pip", "install", "--upgrade", "uv"])]
        return cmds + [(f"uv python install {PY32_SPEC}", ["<uv>", "python", "install", PY32_SPEC])]
    if kind == "cli":
        if not shutil.which("winget"):
            return []
        return [("winget install arduino-cli", ["winget", "install", "-e", "--id", "ArduinoSA.CLI",
                                                "--accept-source-agreements", "--accept-package-agreements"])]
    if kind == "core":
        return [("arduino-cli core update-index", ["<cli>", "core", "update-index"]),
                ("arduino-cli core install arduino:avr", ["<cli>", "core", "install", "arduino:avr"])]
    return []


def resolve(argv):
    """Fill in tools that may only exist after an earlier step installed them."""
    if argv and argv[0] == "<uv>":
        uv = find_uv()
        return [uv] + argv[1:] if uv else [sys.executable, "-m", "uv"] + argv[1:]
    if argv and argv[0] == "<cli>":
        cli = find_arduino_cli()
        return [cli] + argv[1:] if cli else None
    return argv
