"""
EIDORS export (no Qt): writes electrode-pair impedances in a form the MATLAB/Octave tools in
eidors_tools/ turn into an EIDORS forward-model stimulation structure and a data object.

Our system measures 2-terminal impedances: current is injected and the voltage is measured on the
same two electrodes i, j. In EIDORS terms every pair is one stimulation pattern
    stim_pattern = +I at electrode i, -I at electrode j      (n_elec x 1, units 'Amps')
    meas_pattern = +1 at electrode i, -1 at electrode j      (1 x n_elec)
and the measurement is the voltage V = Z_ij * I. With I = 1 A the stored value is Z_ij itself.
Z(i->j) and Z(j->i) are the same physical pair, so both directions are averaged into one
measurement (i < j); n electrodes give n(n-1)/2 measurements.

Files written to <folder>/eidors/:
  eidors_meas.csv   frame, meas_index, inj_plus, inj_minus, meas_plus, meas_minus, frequency_Hz,
                    Z_real_ohm, Z_imag_ohm, Z_abs_ohm, n_directions, recip_diff_ohm
  eidors_info.json  electrode count, frequencies, pattern description, electrode order notes
  load_eidors.m, example_difference.m   copied from eidors_tools/
"""

import csv
import json
import os
import shutil
import time

TOOLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eidors_tools")
TOOLS = ("load_eidors.m", "example_difference.m", "README.txt")


def pair_measurements(z_by_pair):
    """{(i, j): [complex per frequency]} (ordered, both directions allowed)
    -> sorted list of (i, j, [mean complex], n_directions, [|Z(i->j) - Z(j->i)|])"""
    out = []
    for i, j in sorted({tuple(sorted(p)) for p in z_by_pair if p[0] != p[1]}):
        runs = [z_by_pair[p] for p in ((i, j), (j, i)) if p in z_by_pair]
        mean = [sum(r[k] for r in runs) / len(runs) for k in range(len(runs[0]))]
        diff = ([abs(a - b) for a, b in zip(runs[0], runs[1])] if len(runs) == 2 else [0.0] * len(mean))
        out.append((i, j, mean, len(runs), diff))
    return out


def write_eidors(folder, n_elec, freqs, frames, meta=None):
    """frames: list of {(i, j): [complex per frequency]} - one entry per time frame
    (All Test gives a single frame). Returns the eidors sub-folder path."""
    out = os.path.join(folder, "eidors")
    os.makedirs(out, exist_ok=True)
    first = None
    with open(os.path.join(out, "eidors_meas.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["frame", "meas_index", "inj_plus", "inj_minus", "meas_plus", "meas_minus", "frequency_Hz",
                    "Z_real_ohm", "Z_imag_ohm", "Z_abs_ohm", "n_directions", "recip_diff_ohm"])
        for fr, zp in enumerate(frames, 1):
            meas = pair_measurements(zp)
            if first is None:
                first = [(i, j) for i, j, *_ in meas]
            elif [(i, j) for i, j, *_ in meas] != first:
                raise ValueError(f"frame {fr} has a different set of electrode pairs than frame 1")
            for k, f in enumerate(freqs):
                for idx, (i, j, mean, nd, diff) in enumerate(meas, 1):
                    z = mean[k]
                    w.writerow([fr, idx, i, j, i, j, f"{f:.6g}", f"{z.real:.9g}", f"{z.imag:.9g}",
                                f"{abs(z):.9g}", nd, f"{diff[k]:.6g}"])
    info = {
        "format": "Impedance Test Panel EIDORS export v1",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n_elec": n_elec,
        "n_meas": len(first or []),
        "n_frames": len(frames),
        "frequency_Hz": list(freqs),
        "current_A": 1.0,
        "measurement": "2-terminal: current injected and voltage measured on the same electrode pair; "
                       "value = Z_ij (= voltage for 1 A); Z(i->j) and Z(j->i) averaged",
        "stimulation": "stim(k).stim_pattern = +current_A at inj_plus, -current_A at inj_minus; "
                       "stim(k).meas_pattern = +1 at meas_plus, -1 at meas_minus; stimulation = 'Amps'",
        "electrode_order": "E1..En in order around the tank, same direction as the EIDORS model electrodes",
        "electrode_map": "S1..S8 = E1..E8, S9 = E16 ... S16 = E9 (both muxes)",
        "source": meta or {},
    }
    with open(os.path.join(out, "eidors_info.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=1)
    for t in TOOLS:
        src = os.path.join(TOOLS_DIR, t)
        if os.path.isfile(src):
            shutil.copy2(src, out)
    return out
