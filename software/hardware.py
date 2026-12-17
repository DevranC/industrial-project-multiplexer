"""
Hardware I/O: Arduino serial link, arduino-cli runner, AD5933 bridge client, MCP23017 port values.
"""

import json
import subprocess
import threading

import serial.tools.list_ports
from PySide6.QtCore import QObject, Signal

from config import BAUD, BRIDGE, NO_WINDOW


def port_value(bits, ch):
    if ch < 1 or ch > 16:
        return 0
    v = 1 << bits[0]
    for i in range(4):
        if (ch - 1) & (1 << i):
            v |= 1 << bits[i + 1]
    return v


from deps import find_arduino_cli, find_python32, find_uv  # noqa: F401 - re-exported, shared with start.py


class SerialLink(QObject):
    line = Signal(str)
    lost = Signal(str)

    def __init__(self):
        super().__init__()
        self.ser = None

    def open(self, port):
        self.ser = serial.Serial(port, BAUD, timeout=0.1)
        threading.Thread(target=self._loop, args=(self.ser,), daemon=True).start()

    def close(self):
        s, self.ser = self.ser, None
        if s:
            try:
                s.close()
            except Exception:
                pass

    def write(self, text):
        self.ser.write((text + "\n").encode())

    def _loop(self, s):
        buf = b""
        while self.ser is s:
            try:
                data = s.read(256)
            except Exception as ex:
                if self.ser is s:
                    self.lost.emit(str(ex))
                return
            buf += data
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                ln = ln.decode("utf-8", "replace").strip("\r")
                if ln.strip():
                    self.line.emit(ln)


class Runner(QObject):
    """Runs a command in a thread and streams its output."""
    out = Signal(str)
    done = Signal(int, object)

    def run(self, args, tag=None):
        def work():
            self.out.emit("$ " + " ".join(f'"{a}"' if " " in a else a for a in args))
            try:
                p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                for raw in p.stdout:
                    s = raw.decode("utf-8", "replace").rstrip()
                    if s:
                        self.out.emit(s)
                rc = p.wait()
            except Exception as ex:
                self.out.emit(f"Could not run: {ex}")
                rc = -1
            self.done.emit(rc, tag)
        threading.Thread(target=work, daemon=True).start()


class BridgeClient(QObject):
    """Starts ad5933_bridge.py in 32-bit Python and exchanges JSON lines with it."""
    message = Signal(dict)
    died = Signal(str)

    def __init__(self):
        super().__init__()
        self.p = None
        self.next_id = 1
        self.cbs = {}
        self.message.connect(self._dispatch)

    def running(self):
        return self.p is not None and self.p.poll() is None

    def start(self, python32):
        self.p = subprocess.Popen([python32, "-u", BRIDGE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=NO_WINDOW, text=True,
                                  encoding="utf-8", bufsize=1)
        threading.Thread(target=self._read, args=(self.p,), daemon=True).start()

    def stop(self):
        if self.p:
            try:
                self.p.stdin.close()
                self.p.wait(2)
            except Exception:
                self.p.kill()
            self.p = None

    def call(self, cmd, cb=None, stream=False, **kw):
        if not self.running():
            raise RuntimeError("AD5933 bridge is not running")
        rid = self.next_id
        self.next_id += 1
        self.cbs[rid] = (cb, stream)
        self.p.stdin.write(json.dumps(dict(kw, id=rid, cmd=cmd)) + "\n")
        self.p.stdin.flush()
        return rid

    def _read(self, p):
        for ln in p.stdout:
            try:
                self.message.emit(json.loads(ln))
            except ValueError:
                pass
        err = ""
        try:
            err = p.stderr.read()[-800:]
        except Exception:
            pass
        if self.p is p:
            self.died.emit(err.strip())

    def _dispatch(self, msg):
        rid = msg.get("id")
        if rid not in self.cbs:
            return
        cb, stream = self.cbs[rid]
        finished = (not stream and "ok" in msg) or msg.get("done") or msg.get("ok") is False
        if finished:
            del self.cbs[rid]
        if cb:
            cb(msg)
