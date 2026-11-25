"""
Calibration / signal maths (no Qt): number parsing, interpolation, robust averaging,
polynomial fit and the ShortCal smoothing model.
"""

import math



def num(text):
    """Parse '200E3', '15e-12', '16 000 000', '30k'."""
    t = text.strip().replace(" ", "").replace(",", ".")
    mult = {"k": 1e3, "M": 1e6, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12}
    if t and t[-1] in mult and not t[-1].isdigit():
        return float(t[:-1]) * mult[t[-1]]
    return float(t)


def fmt_ohm(v):
    if v is None or not math.isfinite(v):
        return "—"
    for s, d in (("MΩ", 1e6), ("kΩ", 1e3)):
        if abs(v) >= d:
            return f"{v / d:.4g} {s}"
    return f"{v:.4g} Ω"


def wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


def interp(xs, ys, x):
    if not xs:
        return 0.0
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            t = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return ys[-1]


def median(v):
    s = sorted(v)
    h = len(s) // 2
    return s[h] if len(s) % 2 else (s[h - 1] + s[h]) / 2


def robust_mean(runs, reject=True):
    """runs: R sweeps x F complex values -> (mean, std, rejected sweep indices).
    Whole sweeps that deviate far from the median curve (contact glitch, mux settling) are dropped."""
    R, F = len(runs), len(runs[0])
    rejected = []
    if reject and R >= 3:
        med = [complex(median([r[i].real for r in runs]), median([r[i].imag for r in runs])) for i in range(F)]
        dev = [math.sqrt(sum(abs(r[i] - med[i]) ** 2 for i in range(F)) / F) for r in runs]
        thr = 4 * median(dev)
        order = sorted(range(R), key=lambda k: dev[k])
        keep = [k for k in order if dev[k] <= thr] if thr > 0 else order
        keep = keep if len(keep) >= R // 2 + 1 else order[:R // 2 + 1]
        rejected = sorted(set(range(R)) - set(keep))
        runs = [runs[k] for k in sorted(keep)]
    n = len(runs)
    mean = [sum(r[i] for r in runs) / n for i in range(F)]
    std = [math.sqrt(sum(abs(r[i] - mean[i]) ** 2 for r in runs) / (n - 1)) if n > 1 else 0.0 for i in range(F)]
    return mean, std, rejected


def polyfit(x, y, deg):
    """Least-squares polynomial (x should be scaled to about -1..1) -> coefficients c0..c_deg."""
    m = deg + 1
    a = [[sum(xi ** (r + c) for xi in x) for c in range(m)] + [sum(yi * xi ** r for xi, yi in zip(x, y))]
         for r in range(m)]
    for c in range(m):                                   # Gauss-Jordan with partial pivoting
        p = max(range(c, m), key=lambda r: abs(a[r][c]))
        a[c], a[p] = a[p], a[c]
        if abs(a[c][c]) < 1e-15:
            return [sum(y) / len(y)] + [0.0] * deg
        for r in range(m):
            if r != c:
                k = a[r][c] / a[c][c]
                a[r] = [u - k * v for u, v in zip(a[r], a[c])]
    return [a[r][m] / a[r][r] for r in range(m)]


def polyval(c, x):
    return sum(ci * x ** i for i, ci in enumerate(c))


def smooth_shortcal(fs, el, deg=2):
    """Noise reduction for a ShortCal table, in place.
    Z0_k(f) = P_k(f) + C(f): P_k = low-order polynomial per electrode (on-resistance + wiring change slowly
    with frequency), C(f) = the frequency pattern every electrode shares (system phase/gain ripple — it is
    repeatable and also present in every measurement, so it must stay in the table). An electrode whose own
    residual is clearly above its noise keeps its raw curve. -> estimated correction noise (before, after) in ohm."""
    F, keys = len(fs), list(el)
    for e in el.values():
        e["re_raw"], e["im_raw"], e["smoothed"] = list(e["re"]), list(e["im"]), False
    if F < 8 or not keys:
        return None
    mid, half = (fs[0] + fs[-1]) / 2, (fs[-1] - fs[0]) / 2 or 1.0
    x = [(f - mid) / half for f in fs]
    fit, res = {}, {}
    for k in keys:
        for c in ("re", "im"):
            p = polyfit(x, el[k][c + "_raw"], deg)
            fit[k, c] = [polyval(p, xi) for xi in x]
            res[k, c] = [y - v for y, v in zip(el[k][c + "_raw"], fit[k, c])]
    common = {c: [sum(res[k, c][i] for k in keys) / len(keys) for i in range(F)] for c in ("re", "im")}
    before, after = [], []
    for k in keys:
        e = el[k]
        n = max(1, e.get("n_used", 1))
        se = math.sqrt(sum(s * s for s in e["std"]) / F / n)            # noise of the raw mean (complex)
        sm = {c: [fit[k, c][i] + common[c][i] for i in range(F)] for c in ("re", "im")}
        own = math.sqrt(sum((e["re_raw"][i] - sm["re"][i]) ** 2 + (e["im_raw"][i] - sm["im"][i]) ** 2
                            for i in range(F)) / F)
        e["resid"] = own
        if n > 1 and own > 2 * se + 1e-4:                                  # real structure -> keep raw
            continue
        e["re"], e["im"], e["smoothed"] = sm["re"], sm["im"], True
        before.append(se)
        after.append(se * math.sqrt((deg + 1) / F + 1 / len(keys)))
    if not before:
        return None
    return sum(before) / len(before), sum(after) / len(after)
