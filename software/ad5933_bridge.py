"""
AD5933 USB bridge  (runs in 32-bit Python - ADI_CYUSB_USB4.dll is 32-bit)

Talks to the EVAL-AD5933EBZ through Analog Devices' own USB driver/DLL
(the same one the ADI evaluation software uses - no driver change needed).
The main app (64-bit, PySide6) starts this script and talks to it with
one JSON object per line on stdin/stdout.

USB protocol (from ADI firmware AD5933_34FW.hex):
  Board  VID 0x0456  PID 0xB203, firmware must be downloaded after power-up
  0xDE OUT  wValue = I2C addr, wIndex = reg | data << 8   -> write register
  0xDF IN   wValue = I2C addr, 1 byte                     -> read byte at pointer
  (AD5933: set pointer with 0xB0 <reg> first, see datasheet)

Run with --sim to simulate a board (no hardware needed).
"""

import ctypes as C
import json
import math
import os
import random
import sys
import threading
import time

VID = 0x0456
PIDS = (0xB203, 0xB004)
ADDR = 0x0D
DLL_PATHS = [
    r"C:\Program Files\Analog Devices\USB Drivers\ADI_CYUSB_USB4.dll",
    r"C:\Program Files (x86)\Analog Devices\USB Drivers\ADI_CYUSB_USB4.dll",
]
FW_PATHS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "AD5933_34FW.hex"),
    r"C:\Program Files (x86)\Analog Devices Inc\AD5933 Evaluation Software Rev 1.0\AD5933_34FW.hex",
    r"C:\Program Files\Analog Devices Inc\AD5933 Evaluation Software Rev 1.0\AD5933_34FW.hex",
]

out_lock = threading.Lock()


def emit(**kw):
    with out_lock:
        sys.stdout.write(json.dumps(kw) + "\n")
        sys.stdout.flush()


# ---------------------------------------------------------------- transports
class UsbBoard:
    def __init__(self):
        path = next((p for p in DLL_PATHS if os.path.isfile(p)), None)
        if not path:
            raise RuntimeError("ADI_CYUSB_USB4.dll not found - install the AD5933 evaluation software / ADI USB drivers")
        self.dll = C.WinDLL(path)
        self.h = None
        self.buf = (C.c_ubyte * 64)()
        self.lock = threading.Lock()

    def _search(self, pid):
        n = C.c_uint(0)
        idx = (C.c_ubyte * 8)()
        self.dll.Search_For_Boards(VID, pid, C.byref(n), idx)
        return n.value, idx[0]

    def _connect(self, pid, idx):
        h = C.c_uint(0)
        r = self.dll.Connect(VID, pid, C.c_char(idx), C.byref(h))
        if r != 0:
            raise RuntimeError(f"Connect failed (code {r}) - is the ADI evaluation software still open?")
        return h.value

    def connect(self):
        found = None
        for pid in PIDS:
            n, idx = self._search(pid)
            if n:
                found = (pid, idx)
                break
        if not found:
            raise RuntimeError("EVAL-AD5933EBZ not found on USB (VID 0456, PID B203). Check the cable.")
        fw = next((p for p in FW_PATHS if os.path.isfile(p)), None)
        if not fw:
            raise RuntimeError("Firmware AD5933_34FW.hex not found (install the ADI AD5933 evaluation software)")
        h = self._connect(*found)
        r = self.dll.Download_Firmware(h, fw.encode("mbcs"))
        self.dll.Disconnect(h)
        if r != 0:
            raise RuntimeError(f"Firmware download failed (code {r}) - check USB connection")
        # board re-enumerates after the firmware download
        deadline = time.time() + 6
        while time.time() < deadline:
            time.sleep(0.25)
            for pid in PIDS:
                n, idx = self._search(pid)
                if n:
                    self.h = self._connect(pid, idx)
                    self.pid = pid
                    return f"USB 0456:{pid:04X}, firmware loaded"
        raise RuntimeError("Board did not come back after firmware download")

    def disconnect(self):
        if self.h is not None:
            try:
                self.dll.Disconnect(self.h)
            finally:
                self.h = None

    def write(self, reg, val):
        with self.lock:
            r = self.dll.Vendor_Request(self.h, 0xDE, ADDR, (reg & 0xFF) | ((val & 0xFF) << 8), 0, 0, self.buf)
        if r != 0:
            raise RuntimeError(f"USB write failed (reg 0x{reg:02X}, code {r})")

    def read(self, reg):
        with self.lock:
            r1 = self.dll.Vendor_Request(self.h, 0xDE, ADDR, 0xB0 | (reg << 8), 0, 0, self.buf)
            r2 = self.dll.Vendor_Request(self.h, 0xDF, ADDR, 0, 1, 1, self.buf)
            v = self.buf[0]
        if r1 or r2:
            raise RuntimeError(f"USB read failed (reg 0x{reg:02X})")
        return v


class SimBoard:
    """Fake AD5933: 10 kOhm || 10 nF + 1 kOhm, plus a little noise."""

    def __init__(self):
        self.reg = {r: 0 for r in range(0x80, 0x98)}
        self.reg[0x80] = 0xA0
        self.f = 0.0
        self.k = 0

    def connect(self):
        time.sleep(0.3)
        return "SIMULATED board"

    def disconnect(self):
        pass

    def _params(self):
        r = self.reg
        mclk = 16e6
        start = ((r[0x82] << 16) | (r[0x83] << 8) | r[0x84]) * (mclk / 4) / (16777215 * 8)
        inc = ((r[0x85] << 16) | (r[0x86] << 8) | r[0x87]) * (mclk / 4) / (16777215 * 8)
        return start, inc

    def write(self, reg, val):
        self.reg[reg] = val
        if reg == 0x80:
            cmd = val >> 4
            start, inc = self._params()
            if cmd in (0x1, 0x2):
                self.k = 0
            elif cmd == 0x3:
                self.k += 1
            elif cmd == 0x9:
                t = int((25 + random.uniform(-0.3, 0.3)) * 32)
                self.reg[0x92], self.reg[0x93] = (t >> 8) & 0x3F, t & 0xFF
                self.reg[0x8F] = 0x01
                return
            if cmd in (0x2, 0x3, 0x4):
                f = max(start + self.k * inc, 1.0)
                w = 2 * math.pi * f
                z = 1 / (1 / 10e3 + 1j * w * 10e-9) + 1e3
                gain = 2e7 / abs(z)                     # ~ 10k counts at 2 kOhm
                ph = -math.atan2(z.imag, z.real) + 0.3  # admittance phase + system phase
                re = int(gain * math.cos(ph) * random.uniform(0.995, 1.005))
                im = int(gain * math.sin(ph) * random.uniform(0.995, 1.005))
                re, im = max(-32768, min(32767, re)), max(-32768, min(32767, im))
                self.reg[0x94], self.reg[0x95] = (re >> 8) & 0xFF, re & 0xFF
                self.reg[0x96], self.reg[0x97] = (im >> 8) & 0xFF, im & 0xFF
                n = (self.reg[0x88] << 8) | self.reg[0x89]
                self.reg[0x8F] = 0x02 | (0x04 if self.k >= n else 0)
                self.ready = time.time() + 0.002

    def read(self, reg):
        time.sleep(0.0005)
        if reg == 0x8F and time.time() < getattr(self, "ready", 0):
            return self.reg[0x8F] & ~0x02 & 0xFF
        return self.reg.get(reg, 0)


# ---------------------------------------------------------------- AD5933 logic
def s16(hi, lo):
    v = (hi << 8) | lo
    return v - 0x10000 if v & 0x8000 else v


class Bridge:
    def __init__(self, sim):
        self.sim = sim
        self.board = None
        self.stop = threading.Event()
        self.worker = None

    def need(self):
        if not self.board:
            raise RuntimeError("Not connected")
        return self.board

    def ctrl_hi(self, cmd, p):
        rng = {1: 0b00, 2: 0b11, 3: 0b10, 4: 0b01}[int(p.get("range", 1))]
        pga = 1 if int(p.get("pga", 1)) == 1 else 0       # D8: 1 = x1, 0 = x5
        return (cmd << 4) | (rng << 1) | pga

    # The sequence below follows the ADI evaluation software (AD5933 Rev 1.0, analysed from its executable):
    #   standby (0x80 = 0xB0, written raw) -> start freq -> increment -> number of increments -> settling
    #   -> clock (0x81) -> init with start freq (0x10 | range | PGA) -> ~2 ms -> start sweep (0x20 | ...)
    #   every point: status; if data is not valid yet -> REPEAT (0x40) and wait for valid; read 0x94..0x97;
    #   status (remember "sweep complete"); INCREMENT (0x30) always; stop when complete was seen.
    #   No power-down at the end: the part keeps exciting at the last frequency, exactly like the ADI software.
    def program(self, p):
        b = self.need()
        mclk = float(p["mclk"])
        # ADI: Int(f / (MCLK / 4) * 16777215 * 8)
        code = lambda f: int(f / (mclk / 4) * 16777215 * 8) & 0xFFFFFF
        start, inc = code(float(p["start"])), code(float(p["delta"]))
        n = max(0, min(511, int(p["points"])))
        cyc = max(0, min(511, int(p["settle"])))
        mult = {1: 0b00, 2: 0b01, 4: 0b11}[int(p.get("settle_mult", 1))]
        regs = [
            (0x82, start >> 16), (0x83, (start >> 8) & 0xFF), (0x84, start & 0xFF),
            (0x85, inc >> 16), (0x86, (inc >> 8) & 0xFF), (0x87, inc & 0xFF),
            (0x88, n >> 8), (0x89, n & 0xFF),
            (0x8A, (mult << 1) | (cyc >> 8)), (0x8B, cyc & 0xFF),
        ]
        b.write(0x80, 0xB0)                                   # standby (raw, as the ADI software does)
        for r, v in regs:
            b.write(r, v)
        b.write(0x81, 0x08 if p.get("ext_clock", True) else 0x00)
        bad = [f"0x{r:02X}" for r, v in regs if b.read(r) != v]
        if bad:
            raise RuntimeError("Write/readback mismatch at " + ", ".join(bad) + " - check board power")
        return n

    def wait_status(self, mask, timeout=2.0):
        b = self.board
        t0 = time.time()
        s = 0
        while time.time() - t0 < timeout:
            s = b.read(0x8F)
            if s & mask:
                return s
            if self.stop.is_set():
                return None
            time.sleep(0.001)
        raise RuntimeError("Timeout waiting for AD5933 (status 0x%02X) - is MCLK present?" % s)

    def sweep(self, rid, p):
        try:
            b = self.need()
            n = self.program(p)
            f0, df = float(p["start"]), float(p["delta"])
            b.write(0x80, self.ctrl_hi(0x1, p))              # init with start frequency
            time.sleep(float(p.get("init_delay_ms", 2)) / 1000)
            b.write(0x80, self.ctrl_hi(0x2, p))              # start sweep
            k = 0
            while True:
                if self.stop.is_set():
                    emit(id=rid, ok=True, done=True, stopped=True)
                    break
                if not (b.read(0x8F) & 0x02):                # not ready -> repeat this frequency (ADI)
                    b.write(0x80, self.ctrl_hi(0x4, p))
                    if self.wait_status(0x02) is None:
                        emit(id=rid, ok=True, done=True, stopped=True)
                        break
                v = [b.read(r) for r in (0x94, 0x95, 0x96, 0x97)]
                for _ in range(3):                           # exactly 0 + 0j = stale/unconverted data -> repeat
                    if any(v) or self.stop.is_set():
                        break
                    b.write(0x80, self.ctrl_hi(0x4, p))
                    if self.wait_status(0x02) is None:
                        break
                    v = [b.read(r) for r in (0x94, 0x95, 0x96, 0x97)]
                emit(id=rid, point=[k, f0 + k * df, s16(v[0], v[1]), s16(v[2], v[3])])
                complete = b.read(0x8F) & 0x04
                b.write(0x80, self.ctrl_hi(0x3, p))          # increment (ADI increments even after the last)
                if complete or k >= n:
                    emit(id=rid, ok=True, done=True)
                    break
                k += 1
        except Exception as ex:
            emit(id=rid, ok=False, error=str(ex), done=True)

    def temperature(self):
        b = self.need()
        b.write(0x80, 0x90)                                   # measure temperature (raw, as ADI)
        time.sleep(0.005)
        self.wait_status(0x01, 1.0)
        v = ((b.read(0x92) << 8) | b.read(0x93)) & 0x3FFF
        if v & 0x2000:
            v -= 0x4000
        return v / 32.0

    def handle(self, msg):
        rid, cmd = msg.get("id"), msg.get("cmd")
        if cmd == "sweep":
            if self.worker and self.worker.is_alive():
                raise RuntimeError("A sweep is already running")
            self.stop.clear()
            self.worker = threading.Thread(target=self.sweep, args=(rid, msg), daemon=True)
            self.worker.start()
            return None
        if cmd == "stop":
            self.stop.set()
            return {}
        if self.worker and self.worker.is_alive() and cmd not in ("disconnect",):
            raise RuntimeError("Busy: sweep running")
        if cmd == "connect":
            if self.board:
                self.board.disconnect()
            board = SimBoard() if (self.sim or msg.get("sim")) else UsbBoard()
            info = board.connect()
            self.board = board
            return {"info": info}
        if cmd == "disconnect":
            self.stop.set()
            if self.board:
                self.board.disconnect()
            self.board = None
            return {}
        if cmd == "program":
            return {"points": self.program(msg)}
        if cmd == "temp":
            return {"temp": self.temperature()}
        if cmd == "read":
            b = self.need()
            return {"values": {f"{r:02X}": b.read(r) for r in msg["regs"]}}
        if cmd == "write":
            self.need().write(int(msg["reg"]), int(msg["val"]))
            return {}
        if cmd == "power":
            b = self.need()
            hi = {"standby": 0xB0, "powerdown": 0xA0}[msg["mode"]]
            b.write(0x80, (b.read(0x80) & 0x0F) | hi)
            return {}
        if cmd == "reset":
            b = self.need()
            b.write(0x81, b.read(0x81) | 0x10)
            return {}
        if cmd == "ping":
            return {"pong": True, "bits": C.sizeof(C.c_void_p) * 8}
        raise RuntimeError(f"Unknown command {cmd}")


def main():
    sim = "--sim" in sys.argv
    br = Bridge(sim)
    emit(event="ready", bits=C.sizeof(C.c_void_p) * 8)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        try:
            res = br.handle(msg)
            if res is not None:
                emit(id=msg.get("id"), ok=True, **res)
        except Exception as ex:
            emit(id=msg.get("id"), ok=False, error=str(ex))
    if br.board:
        br.board.disconnect()


if __name__ == "__main__":
    main()
