"""
ShortCal (electrode short / zero calibration) and the drift check - mixed into the main window.
"""

import glob
import json
import math
import os
import re
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFileDialog, QMessageBox, QTableWidgetItem

from config import APP_DIR, BLUE, GREEN, GREY, ORANGE, RED, SHORTCAL_DIR, e_to_s, s_to_e
from calibration import fmt_ohm, interp, median, num, robust_mean, smooth_shortcal


class ShortCalMixin:
    """Methods of the main window (self = Main)."""

    # ------------------------------------------------------------------ ShortCal (electrode short / zero)
    def current_gf(self):
        try:
            return num(self.e_gf.text())
        except ValueError:
            return 0.0

    def sc_signature(self):
        """Everything a zero table depends on: AD5933 settings + hardware + RFB + RCAL + gain factor."""
        try:
            sig = dict(start=num(self.e_start.text()), delta=num(self.e_delta.text()), points=self.sb_points.value(),
                       settle=self.sb_settle.value(), settle_mult=[1, 2, 4][self.settle_mult.currentIndex()],
                       mclk=num(self.e_mclk.text()), ext_clock=self.clk_ext.isChecked(),
                       range=self.range_cb.currentIndex() + 1, pga=1 if self.pga_cb.currentIndex() == 0 else 5)
        except ValueError:
            return None
        sig.update(hardware=self.sc_hw.currentText().strip(), electrodes=self.sb_elec.value(), rfb=self.e_rfb.text().strip(),
                   rcal=f"{self.cal_type.currentText()} R1={self.e_r1.text()} C1={self.e_c1.text()} R2={self.e_r2.text()}"
                   if not self.cal else f"{self.cal.get('type')} R1={self.cal.get('r1')} C1={self.cal.get('c1')} "
                                        f"R2={self.cal.get('r2')}",
                   gain_factor=self.current_gf(), gf_mode="mid" if self.cal_mid.isChecked() else "multi")
        return sig

    def sc_valid(self):
        """-> (ok, reason). The table is only valid for exactly the settings it was measured with."""
        if not self.short:
            return False, "no table"
        cur, old = self.sc_signature(), dict(self.short.get("settings", {}))
        old.setdefault("electrodes", len(self.short["electrodes"]))     # tables saved before the count existed
        if cur is None:
            return False, "invalid sweep settings"
        names = dict(start="start frequency", delta="delta frequency", points="increments", settle="settling cycles",
                     settle_mult="settling multiplier", mclk="MCLK", ext_clock="clock source", range="output range",
                     pga="PGA", hardware="hardware tag", electrodes="electrode count", rfb="RFB", rcal="RCAL / calibration impedance",
                     gain_factor="gain factor", gf_mode="gain factor mode")
        diff = []
        for k, label in names.items():
            a, b = cur.get(k), old.get(k)
            if isinstance(a, float) and isinstance(b, (int, float)):
                if abs(a - b) > 1e-9 * max(abs(a), abs(b), 1e-30):
                    diff.append(label)
            elif a != b:
                diff.append(label)
        return (not diff), ("changed: " + ", ".join(diff)) if diff else ""

    def sc_active(self):
        return bool(self.short and self.sc_apply_cb.isChecked() and self.sc_valid()[0])

    def sc_corr(self, f):
        """Complex correction (Z0(i) + Z0(j)) / 2 at frequency f for the current sweep, or None."""
        i, j = self.sweep_elec
        if not (i and j and self.sc_active()):
            return None
        tab, fs = self.short["electrodes"], self.short["f"]
        if str(i) not in tab or str(j) not in tab:
            return None
        z = [complex(interp(fs, tab[str(e)]["re"], f), interp(fs, tab[str(e)]["im"], f)) for e in (i, j)]
        return (z[0] + z[1]) / 2

    def update_sc_ui(self):
        if not hasattr(self, "sc_table"):
            return
        r = self.sc_run
        drift = bool(r and r.get("mode") == "drift")
        self.sc_btn.setText("Stop ShortCal" if r and not drift else f"Run ShortCal (E1 → E{self.sb_elec.value()})")
        self.sc_btn.setObjectName("danger" if r and not drift else "primary")
        self.sc_btn.setEnabled(not drift)
        self.dc_btn.setText("Stop drift check" if drift else "Drift check")
        self.dc_btn.setEnabled(not r or drift)
        for b in (self.sc_btn, self.dc_btn):
            b.style().unpolish(b)
            b.style().polish(b)
        if r:
            self.sc_dot.set(f"{'Drift check' if drift else 'Running'} · E{r['k']} (S{e_to_s(r['k'])} on both muxes) · "
                            f"sweep {min(r['rep'] + 1, r['N'])}/{r['N']} · electrode {r['idx'] + 1}/{len(r['list'])}",
                            BLUE)
        elif not self.short:
            self.sc_dot.set("No ShortCal table — measurements are not short-corrected", GREY)
        else:
            ok, why = self.sc_valid()
            sh = self.short
            nflag = sum(1 for e in sh["electrodes"].values() if e["flags"])
            base = (f"ShortCal {sh['time']} · {sh['hardware']} · E1..E{len(sh['electrodes'])} · N={sh['n']} · "
                    f"{nflag} flagged" + (" · smoothed" if sh.get("smoothing") else "")
                    + (f" · re-zeroed {sh['drift'][-1]['time'][11:16]}" if sh.get("drift") else ""))
            if not ok:
                self.sc_dot.set(f"INVALID — {why}. Run a new ShortCal.", RED)
            elif not self.sc_apply_cb.isChecked():
                self.sc_dot.set(base + " · not applied", GREY)
            else:
                self.sc_dot.set(base + " · applied", ORANGE if nflag else GREEN)
        # result table
        sh = self.short
        for k in range(1, 17):
            e = sh["electrodes"].get(str(k)) if sh else None
            vals = [f"E{k}", f"S{e_to_s(k)}"]
            if e:
                m = len(sh["f"]) // 2
                vals += [f"{e['zmean']:.3f}", f"{e['re'][m]:.3f}", f"{e['im'][m]:.3f}", f"{e['std_max']:.3f}",
                         f"{e['dmed']:+.3f}",
                         (", ".join(e["flags"]) or "OK")
                         + (f" · {e['rejected']} sweep(s) dropped" if e.get("rejected") else "")
                         + (" · smoothed" if e.get("smoothed") else "")]
            else:
                vals += ["—"] * 5 + ["not used" if k > self.sb_elec.value() else "—"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 7 and e:
                    it.setForeground(QColor(RED if e["flags"] else GREEN))
                self.sc_table.setItem(k - 1, c, it)

    def sc_precheck(self, title):
        """Common checks for ShortCal and the drift check -> (sig, limits) or None."""
        if self.sweep_rid or self.wt_run or self.et_run:
            self.log("Wait for the current sweep / test to finish.", "err")
            return None
        if not self.link.ser:
            QMessageBox.warning(self, title, "Connect the Arduino first (Multiplexer tab).")
            return None
        if not self.ad_connected:
            QMessageBox.warning(self, title, "Connect the AD5933 first.")
            return None
        if self.current_gf() <= 0:
            QMessageBox.warning(self, title, "ShortCal needs a gain factor: calibrate (or enter the gain "
                                             "factor from the AD5933 software) first.")
            return None
        try:
            lim = (num(self.e_sc_std.text()), num(self.e_sc_med.text()))
        except ValueError:
            QMessageBox.warning(self, title, "The flag limits must be numbers.")
            return None
        p, sig = self.sweep_settings(), self.sc_signature()
        if not p or not sig:
            return None
        if not sig["hardware"]:
            QMessageBox.warning(self, title, "Enter a hardware tag (e.g. breadboard or pcb_v1).")
            return None
        if self.scanning:
            self.send("x")
            self.scanning = False
        self.cont_cb.setChecked(False)
        return sig, lim

    def sc_start(self):
        if self.sc_run:
            self.sc_abort("stopped by user")
            return
        chk = self.sc_precheck("ShortCal")
        if not chk:
            return
        sig, lim = chk
        n = self.sb_elec.value()
        self.sc_run = {"mode": "cal", "list": list(range(1, n + 1)), "idx": 0, "k": 1, "rep": 0, "N": self.sb_sc_n.value(),
                       "n": n, "sig": sig, "lim": lim, "f": None, "data": {}}
        self.log(f"ShortCal started: E1..E{n}, {self.sc_run['N']} sweeps each, hardware '{sig['hardware']}'.", "ad")
        self.update_sc_ui()
        QTimer.singleShot(300, self.sc_select)       # give a stopped scan time to finish

    def dc_start(self):
        """Drift check: re-measure E1 (and the last electrode, other mux half) and compare with the table."""
        if self.sc_run:
            if self.sc_run.get("mode") == "drift":
                self.sc_abort("stopped by user")
            return
        if self.at_run:
            self.log("All Test is running.", "err")
            return
        ok, why = self.sc_valid()
        if not ok:
            QMessageBox.warning(self, "Drift check", "Needs a valid ShortCal table for the current settings"
                                + (f" ({why})" if why else "") + ".")
            return
        chk = self.sc_precheck("Drift check")
        if not chk:
            return
        sig, lim = chk
        n = min(len(self.short["electrodes"]), self.sb_elec.value())
        refs = [1] + ([n] if n > 1 else [])
        N = max(1, min(self.sb_sc_n.value(), 5))
        self.sc_run = {"mode": "drift", "list": refs, "idx": 0, "k": refs[0], "rep": 0, "N": N, "n": len(refs),
                       "sig": sig, "lim": lim, "f": None, "data": {}}
        self.log(f"Drift check started: {', '.join(f'E{e}' for e in refs)}, {N} sweeps each.", "ad")
        self.update_sc_ui()
        QTimer.singleShot(300, self.sc_select)

    def dc_finish(self):
        r, self.sc_run = self.sc_run, None
        self.send("off")
        sh, fs = self.short, r["f"]
        rows, deltas, noise = [], [], []
        for k in r["list"]:
            runs = r["data"][k]
            mean, std, rej = robust_mean(runs)
            e = sh["electrodes"][str(k)]
            d = [mean[i] - complex(interp(sh["f"], e["re"], f), interp(sh["f"], e["im"], f)) for i, f in enumerate(fs)]
            dm = sum(d) / len(d)
            # noise of the mean shift: sweep-to-sweep scatter of the per-sweep average
            per = [sum(run) / len(run) for run in runs]
            pm = sum(per) / len(per)
            noise.append(math.sqrt(sum(abs(x - pm) ** 2 for x in per) / max(1, len(per) - 1) / len(per))
                         if len(per) > 1 else 0.0)
            deltas.append(dm)
            rows.append(f"E{k}: Δ = {dm.real:+.3f} {dm.imag:+.3f}j Ω")
        dbar = sum(deltas) / len(deltas)
        spread = max(abs(a - b) for a in deltas for b in deltas)
        thr = max(0.05, 4 * max(noise))
        self.sweep_lbl.setText("Drift check complete")
        self.update_sc_ui()
        msg = (f"Drift check against the table of {sh['time']}:\n  " + "\n  ".join(rows)
               + f"\n  mean shift {dbar.real:+.3f} {dbar.imag:+.3f}j Ω (limit ±{thr:.3f} Ω)")
        if abs(dbar) <= thr and spread <= 2 * thr:
            self.log(msg + "\n  → no drift, the table is still good.", "ok")
            QMessageBox.information(self, "Drift check", msg + "\n\nNo drift — the table is still good.")
            return
        self.log(msg, "err")
        if spread > max(0.2, 0.25 * abs(dbar)):
            QMessageBox.warning(self, "Drift check", msg + f"\n\nThe reference electrodes moved differently "
                                f"(spread {spread:.3f} Ω): the change is not common to all paths. Check the "
                                "electrode wiring and run a full ShortCal.")
            return
        if QMessageBox.question(self, "Drift check", msg + "\n\nAll reference paths moved together, which points "
                                "to the common path (AD5933 VOUT/VIN ↔ mux D wiring, breadboard contacts).\n\n"
                                f"Shift the whole table by {dbar.real:+.3f} {dbar.imag:+.3f}j Ω and save it?") \
                != QMessageBox.Yes:
            return
        for e in sh["electrodes"].values():
            for c, v in (("re", dbar.real), ("im", dbar.imag)):
                e[c] = [x + v for x in e[c]]
                if c + "_raw" in e:
                    e[c + "_raw"] = [x + v for x in e[c + "_raw"]]
            e["zmean"] = sum(abs(complex(a, b)) for a, b in zip(e["re"], e["im"])) / len(e["re"])
        sh["median"] = median([e["zmean"] for e in sh["electrodes"].values()])
        for e in sh["electrodes"].values():
            e["dmed"] = e["zmean"] - sh["median"]
        sh.setdefault("drift", []).append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "refs": r["list"],
                                           "re": dbar.real, "im": dbar.imag})
        path = self.sc_write(os.path.join(SHORTCAL_DIR, time.strftime(
            f"shortcal_{re.sub(r'[^A-Za-z0-9_-]', '_', sh['hardware'])}_%Y%m%d_%H%M%S_rezero.json")))
        self.log(f"ShortCal table shifted by {dbar.real:+.3f} {dbar.imag:+.3f}j Ω"
                 + (f", saved to {path}" if path else "") + ".", "ok")
        self.update_sc_ui()
        self.recompute_all()

    def sc_compare_previous(self, path):
        """Compare the new table with the newest earlier one of the same hardware and settings."""
        sh = self.short
        best = None
        for fn in sorted(glob.glob(os.path.join(SHORTCAL_DIR, "*.json")), reverse=True):
            if path and os.path.abspath(fn) == os.path.abspath(path):
                continue
            try:
                with open(fn, encoding="utf-8") as fh:
                    old = json.load(fh)
            except (OSError, ValueError):
                continue
            if old.get("name") == "ShortCal" and old.get("settings") == sh["settings"] and old.get("f") == sh["f"]:
                best = old
                break
        if not best:
            return
        d = {k: e["zmean"] - best["electrodes"][k]["zmean"] for k, e in sh["electrodes"].items()
             if k in best["electrodes"]}
        if not d:
            return
        dm = median(list(d.values()))
        own = {k: v - dm for k, v in d.items() if abs(v - dm) > 0.3}
        txt = f"  compared with the table of {best['time']}: common shift {dm:+.3f} Ω"
        if abs(dm) > 0.2:
            txt += (" — all paths moved together: the common AD5933 ↔ mux D wiring changed (breadboard contact?). "
                    "Use 'Drift check' before measurements to catch this")
        self.log(txt + ".", "err" if abs(dm) > 0.2 or own else "sys")
        for k, v in own.items():
            self.log(f"  E{k} moved {v:+.3f} Ω on its own (electrode wiring / contact)", "err")

    def sc_select(self):
        r = self.sc_run
        if not r:
            return
        s = e_to_s(r["k"])
        r["s"], r["err0"], r["t0"] = s, self.mux_err, time.time()
        self.ch["A"] = self.ch["B"] = -1               # wait for fresh confirmations
        if not (self.send(f"a{s}") and self.send(f"b{s}")):
            self.sc_abort("could not send to the Arduino")
            return
        self.update_sc_ui()
        QTimer.singleShot(50, self.sc_wait_mux)

    def sc_wait_mux(self):
        r = self.sc_run
        if not r:
            return
        if self.mux_err > r["err0"]:
            self.sc_abort(f"mux write failed while selecting E{r['k']} (S{r['s']})")
        elif self.ch["A"] == r["s"] and self.ch["B"] == r["s"]:
            QTimer.singleShot(self.sb_sc_wait.value(), self.sc_sweep)
        elif time.time() - r["t0"] > 3:
            self.sc_abort(f"no confirmation from the Arduino for E{r['k']} (S{r['s']})")
        else:
            QTimer.singleShot(50, self.sc_wait_mux)

    def sc_sweep(self):
        r = self.sc_run
        if not r:
            return
        if self.mux_err > r["err0"]:
            self.sc_abort(f"mux write failed while selecting E{r['k']} (S{r['s']})")
            return
        if self.sc_signature() != r["sig"]:
            self.sc_abort("settings were changed during the calibration")
            return
        self.update_sc_ui()
        self.start_sweep("short")
        if not self.sweep_rid and self.sc_run:
            self.sc_abort("the sweep could not be started")

    def sc_sweep_done(self, pts, stopped):
        r = self.sc_run
        if not r:
            return
        if stopped:
            self.sc_abort("sweep stopped")
            return
        good = [p for p in pts if math.isfinite(p.get("zr", float("nan")))]
        if len(good) != len(pts) or not pts:
            mags = sorted(p["mag"] for p in pts) or [0]
            self.sc_abort(f"no valid impedance for E{r['k']}: {len(pts) - len(good)} of {len(pts)} points have "
                          f"zero DFT magnitude (raw magnitude min {mags[0]:.0f}, median {mags[len(mags) // 2]:.0f}, "
                          f"max {mags[-1]:.0f}; full scale ≈ 46000). Near 0 = no signal reaches VIN (open path, "
                          "missing common GND); near full scale = saturated (load far below the calibration range)")
            return
        fs = [p["f"] for p in pts]
        if r["f"] is None:
            r["f"] = fs
        elif len(fs) != len(r["f"]):
            self.sc_abort("sweep length changed")
            return
        r["data"].setdefault(r["k"], []).append(
            [complex(p["zr"] * math.cos(math.radians(p["phr"])), p["zr"] * math.sin(math.radians(p["phr"])))
             for p in pts])
        r["rep"] += 1
        if r["rep"] < r["N"]:
            QTimer.singleShot(30, self.sc_sweep)
            return
        r["idx"], r["rep"] = r["idx"] + 1, 0
        if r["idx"] >= len(r["list"]):
            self.dc_finish() if r["mode"] == "drift" else self.sc_finish()
        else:
            r["k"] = r["list"][r["idx"]]
            self.sc_select()

    def sc_finish(self):
        r, self.sc_run = self.sc_run, None
        fs, n = r["f"], r["N"]
        robust = self.sc_smooth_cb.isChecked()
        el = {}
        for k in r["list"]:
            runs = r["data"][k]
            mean, std, rej = robust_mean(runs, reject=robust)
            el[str(k)] = {"s": e_to_s(k), "re": [z.real for z in mean], "im": [z.imag for z in mean], "std": std,
                          "std_max": max(std), "n_used": n - len(rej), "rejected": len(rej)}
        noise = smooth_shortcal(fs, el) if robust else None
        if not robust:
            for e in el.values():
                e["re_raw"], e["im_raw"], e["smoothed"] = list(e["re"]), list(e["im"]), False
        for e in el.values():
            e["zmean"] = sum(abs(complex(a, b)) for a, b in zip(e["re"], e["im"])) / len(fs)
        med = median([e["zmean"] for e in el.values()])
        lim_std, lim_med = r["lim"]
        for e in el.values():
            e["dmed"] = e["zmean"] - med
            e["flags"] = []
            if e["std_max"] > lim_std:
                e["flags"].append("noisy (bad contact?)")
            if abs(e["dmed"]) > lim_med:
                e["flags"].append("off median")
            if n >= 4 and e["rejected"] > n // 4:
                e["flags"].append(f"unstable ({e['rejected']} of {n} sweeps rejected)")
        self.short = {"name": "ShortCal", "version": 2, "hardware": r["sig"]["hardware"],
                      "time": time.strftime("%Y-%m-%d %H:%M:%S"), "n": n, "median": med,
                      "limits": {"std": lim_std, "median": lim_med}, "smoothing": robust,
                      "map": "S1..S8 = E1..E8, S9 = E16 ... S16 = E9 (both muxes)",
                      "settings": r["sig"], "f": fs, "electrodes": el, "drift": []}
        self.send("off")
        bad = [f"E{k}: {', '.join(e['flags'])}" for k, e in el.items() if e["flags"]]
        path = self.sc_write(os.path.join(SHORTCAL_DIR, time.strftime(
            f"shortcal_{re.sub(r'[^A-Za-z0-9_-]', '_', self.short['hardware'])}_%Y%m%d_%H%M%S.json")))
        self.log(f"ShortCal done: median |Z₀| = {med:.3f} Ω, {len(bad)} flagged"
                 + (f", saved to {path}" if path else "") + ".", "ok" if not bad else "err")
        nrej = sum(e["rejected"] for e in el.values())
        if robust:
            self.log(f"  robust average: {nrej} glitch sweep(s) dropped"
                     + (f"; smoothing: {sum(e['smoothed'] for e in el.values())}/{len(el)} electrodes, "
                        f"correction noise ≈ {noise[0] * 1000:.1f} → {noise[1] * 1000:.1f} mΩ" if noise else
                        "; smoothing not used (too few points or real structure)"), "sys")
        self.sc_compare_previous(path)
        for b in bad:
            self.log("  " + b, "err")
        self.sweep_lbl.setText("ShortCal complete")
        self.update_sc_ui()
        self.charts.setCurrentWidget(self.sc_table)
        if bad:
            QMessageBox.warning(self, "ShortCal", "ShortCal finished, but these electrodes are flagged:\n\n"
                                + "\n".join(bad) + "\n\nCheck their contacts and run ShortCal again.")

    def sc_abort(self, why):
        if not self.sc_run:
            return
        name = "Drift check" if self.sc_run.get("mode") == "drift" else "ShortCal"
        self.sc_run = None
        if self.sweep_rid:
            try:
                self.bridge.call("stop")
            except RuntimeError:
                self.sweep_finished()
        self.send("off")
        self.log(f"{name} aborted: {why}. The table is unchanged.", "err")
        self.sweep_lbl.setText(f"{name} aborted")
        self.update_sc_ui()

    def sc_write(self, path):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self.short, fh, indent=1)
            return path
        except OSError as ex:
            self.log(f"Could not save the ShortCal table: {ex}", "err")
            return None

    def sc_save(self):
        if not self.short:
            QMessageBox.information(self, "ShortCal", "No ShortCal table yet.")
            return
        os.makedirs(SHORTCAL_DIR, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save ShortCal table", SHORTCAL_DIR, "ShortCal (*.json)")
        if path and self.sc_write(path):
            self.log(f"ShortCal table saved to {path}", "sys")

    def sc_load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load ShortCal table",
                                              SHORTCAL_DIR if os.path.isdir(SHORTCAL_DIR) else APP_DIR,
                                              "ShortCal (*.json)")
        if not path:
            return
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
        self.log(f"ShortCal table loaded ({sh['hardware']}, {sh['time']}).", "sys")
        if not ok:
            QMessageBox.warning(self, "ShortCal", f"This table does not match the current setup ({why}).\n\n"
                                "It will not be applied — run a new ShortCal with the current settings.")
        self.recompute_all()

    def sc_clear(self):
        self.short = None
        self.update_sc_ui()
        self.log("ShortCal table cleared.", "sys")
        self.recompute_all()

    def sc_verify(self):
        try:
            expect = num(self.e_verify.text())
            if expect <= 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Verify", "Enter the known resistor value (e.g. 50 or 100).")
            return
        if self.ch["A"] <= 0 or self.ch["B"] <= 0:
            QMessageBox.warning(self, "Verify", "Select electrode i on MUX A and electrode j on MUX B first "
                                                "(the resistor goes between those two electrode terminals).")
            return
        ei, ej = s_to_e(self.ch["A"]), s_to_e(self.ch["B"])
        if not self.sc_active() or any(str(e) not in self.short["electrodes"] for e in (ei, ej)):
            if QMessageBox.question(self, "Verify", f"No valid ShortCal correction for E{ei} / E{ej}. "
                                                    "Measure anyway?") \
                    != QMessageBox.Yes:
                return
        self.verify_pending = expect
        self.start_sweep("measure")
        if not self.sweep_rid:
            self.verify_pending = None

    def sc_verify_report(self, expect, pts):
        zs = [p["z0"] for p in pts if math.isfinite(p.get("z0", float("nan")))]
        if not zs:
            self.log("Verify: no impedance values (gain factor missing?).", "err")
            return
        zr = [p["zr"] for p in pts if math.isfinite(p.get("zr", float("nan")))]
        rs = [p["z0"] * math.cos(math.radians(p["ph0"])) for p in pts if math.isfinite(p.get("z0", float("nan")))]
        zm, rm, zrm = sum(zs) / len(zs), sum(rs) / len(rs), sum(zr) / len(zr)
        err = zm - expect
        tol = max(0.5, 0.01 * expect)
        ok = abs(err) <= tol
        i, j = self.sweep_elec
        msg = (f"Verify E{i} (MUX A) – E{j} (MUX B), known {fmt_ohm(expect)}:\n"
               f"  corrected |Z| = {zm:.3f} Ω (real part {rm:.3f} Ω), error {err:+.3f} Ω ({err / expect * 100:+.2f}%)\n"
               f"  before ShortCal |Z| = {zrm:.3f} Ω\n"
               f"  {'PASS' if ok else 'FAIL'} (tolerance ±{tol:.2f} Ω)"
               + ("" if self.sc_corr(pts[0]["f"]) is not None else "\n  (no ShortCal applied)"))
        self.log(msg, "ok" if ok else "err")
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Verify", msg)
