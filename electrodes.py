"""
Electrode ring logic (no Qt): measurement patterns, ring-order detection from a saline-only
measurement, metal-piece localisation and the position <-> wire mapping.

Conventions
  Positions 1..n go clockwise around the round tank seen from above, position 1 at the top.
  "Wire electrode" = the electrode number the muxes select (E1..E16 on S1..S8, S16..S9).
  mapping[p - 1] = wire electrode that sits at position p (identity when wired correctly).
"""

import math

# --------------------------------------------------------------------------- patterns
# key: (title, speed tag, quality tag, short description)
PATTERNS = {
    "adjacent": ("Adjacent", "Fastest", "Basic",
                 "Neighbours only: 1–2, 2–3 … n–1. Good for checking every contact; sees mostly the edge."),
    "opposite": ("Opposite", "Fastest", "Deep, few",
                 "Across the tank: 1–9, 2–10 … Current crosses the centre, but there are few measurements."),
    "skip": ("Skip-k", "Fast", "Tunable",
             "Pairs k electrodes apart (k = 0 is adjacent). Larger k reaches deeper into the tank."),
    "all": ("All pairs", "Slower", "Best for images",
            "Every pair once: n(n−1)/2 measurements. The most information our hardware can give EIDORS."),
    "all_both": ("All pairs, both ways", "Slowest", "Best + quality check",
                 "Every pair in both directions (A→B and B→A). The two should match; the difference "
                 "shows measurement quality. Exported as the average."),
}


def pattern_pairs(kind, n, k=1):
    """-> list of (pos_a, pos_b) to measure (MUX A at pos_a, MUX B at pos_b)."""
    if n < 2:
        return []
    if kind == "adjacent":
        kind, k = "skip", 0
    if kind == "skip":
        step = max(1, min(int(k) + 1, n - 1))
        out, seen = [], set()
        for i in range(1, n + 1):
            j = (i - 1 + step) % n + 1
            key = frozenset((i, j))
            if j != i and key not in seen:
                seen.add(key)
                out.append((i, j))
        return out
    if kind == "opposite":
        h = n // 2
        return [(i, i + h) for i in range(1, h + 1)] if h else []
    if kind == "all":
        return [(i, j) for i in range(1, n + 1) for j in range(i + 1, n + 1)]
    if kind == "all_both":
        return [(i, j) for i in range(1, n + 1) for j in range(1, n + 1) if i != j]
    raise ValueError(kind)


def fmt_duration(s):
    if s < 60:
        return f"{max(1, round(s))} s"
    if s < 3600:
        return f"{s / 60:.1f} min" if s < 600 else f"{round(s / 60)} min"
    return f"{s / 3600:.1f} h"


# --------------------------------------------------------------------------- geometry
def position_angle(p, n):
    """Angle in radians of position p (1 = top, clockwise), screen coordinates (y down)."""
    return -math.pi / 2 + 2 * math.pi * (p - 1) / n


def ring_distance(a, b, n):
    d = abs(a - b) % n
    return min(d, n - d)


# --------------------------------------------------------------------------- saline ring order
def _tour_cost(order, Z):
    return sum(Z[order[i]][order[(i + 1) % len(order)]] for i in range(len(order)))


def _two_opt(order, Z):
    n = len(order)
    best = order[:]
    improved = True
    while improved:
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                a, b = best[i - 1], best[i]
                c, d = best[j], best[(j + 1) % n]
                delta = Z[a][c] + Z[b][d] - Z[a][b] - Z[c][d]
                if delta < -1e-12:
                    best[i:j + 1] = reversed(best[i:j + 1])
                    improved = True
    return best


def ring_order(Z, electrodes):
    """Z: dict {(a, b): |Z|} for wire electrodes (either direction), electrodes: list of wire numbers.
    In a uniform saline tank the impedance grows with distance, so the electrodes in ring order make
    the cyclic tour with the smallest sum of neighbour impedances.
    -> dict(order=[wire electrodes around the ring, starting with the lowest number],
            score=0..1 (how clearly neighbours are lower than the rest), bad=[suspect electrodes])"""
    els = list(electrodes)
    n = len(els)
    M = {a: {b: 0.0 for b in els} for a in els}
    for a in els:
        for b in els:
            if a != b:
                v = [Z[p] for p in ((a, b), (b, a)) if p in Z]
                M[a][b] = sum(v) / len(v) if v else float("inf")
    # electrodes whose impedances are all far above the others: not in the water / bad contact
    med_row = {a: sorted(M[a][b] for b in els if b != a)[(n - 1) // 2] for a in els}
    overall = sorted(med_row.values())[n // 2]
    bad = [a for a in els if med_row[a] > 2.0 * overall]
    if n <= 3:
        return {"order": sorted(els), "score": 0.0, "bad": bad, "uncertain": [], "contact": {}}
    # Every measurement contains both electrodes' own contact impedance: Z_ab = c_a + c_b + g(distance).
    # On a ring the sum of g over a row is the same for every electrode, so the row mean gives c_a up to
    # a constant: c_a = alpha * mean_a + K. Removing it leaves the distance part only.
    # (The tour cost itself is not affected - every closed tour contains each c twice - but the
    #  neighbour check and the per-electrode confidence are.)
    mean = {a: sum(M[a][b] for b in els if b != a) / (n - 1) for a in els}
    alpha = (n - 1) / (n - 2)
    mbar = sum(mean.values()) / n
    contact = {a: alpha * (mean[a] - mbar) for a in els}            # relative contact impedance
    C = {a: {b: M[a][b] - contact[a] - contact[b] for b in els} for a in els}
    M = C
    best = None
    for s in els:                                        # nearest-neighbour start from every electrode
        tour, left = [s], set(els) - {s}
        while left:
            nxt = min(left, key=lambda b: M[tour[-1]][b])
            tour.append(nxt)
            left.remove(nxt)
        tour = _two_opt(tour, M)
        c = _tour_cost(tour, M)
        if best is None or c < best[0]:
            best = (c, tour)
    order = best[1]
    i0 = order.index(min(order))
    order = order[i0:] + order[:i0]
    if order[1] > order[-1]:                             # canonical direction: lower neighbour second
        order = [order[0]] + order[1:][::-1]
    # score: for each electrode, its two ring neighbours should be its two lowest impedances
    hits, uncertain = 0, []
    for idx, a in enumerate(order):
        nb = {order[idx - 1], order[(idx + 1) % n]}
        two = sorted((b for b in els if b != a), key=lambda b: M[a][b])[:2]
        h = len(nb & set(two))
        hits += h
        if h < 2:
            uncertain.append(a)
    return {"order": order, "score": hits / (2 * n), "bad": bad, "uncertain": uncertain, "contact": contact}


# --------------------------------------------------------------------------- metal piece
def metal_electrode(base, metal, ring):
    """base/metal: {(a, b): |Z|} for neighbour pairs along `ring` (list of wire electrodes in order).
    A conductive piece near the wall lowers the impedance of the pairs around it most. The electrode
    whose two neighbour pairs change the most is the one next to the metal.
    -> (wire electrode, contrast 0..1)"""
    n = len(ring)

    def rel(a, b):
        for p in ((a, b), (b, a)):
            if p in base and p in metal and base[p]:
                return abs(metal[p] - base[p]) / base[p]
        return 0.0
    score = {}
    for i, e in enumerate(ring):
        score[e] = rel(ring[i - 1], e) + rel(e, ring[(i + 1) % n])
    ranked = sorted(score, key=score.get, reverse=True)
    top = score[ranked[0]]
    second = score[ranked[1]] if len(ranked) > 1 else 0.0
    # neighbours of the winner naturally score high too; compare with the best non-neighbour
    i0 = ring.index(ranked[0])
    far = [score[e] for k, e in enumerate(ring) if ring_distance(k, i0, n) > 1]
    contrast = (top - max(far)) / top if top > 0 and far else 0.0
    return ranked[0], max(0.0, min(1.0, contrast)), second


def mapping_from(ring, top_wire, quarter_wire, n):
    """ring: wire electrodes in ring order (either direction); top_wire: the electrode next to the metal
    at position 1; quarter_wire: next to the metal at the clockwise quarter position (or None).
    -> mapping list (position p -> wire electrode), direction_known bool"""
    i0 = ring.index(top_wire)
    cw = ring[i0:] + ring[:i0]
    ccw = [cw[0]] + cw[1:][::-1]
    if quarter_wire is None:
        return cw, False
    q = n // 4                                           # position 1 + n/4 (3 o'clock)
    d_cw = ring_distance(cw.index(quarter_wire), q, n)
    d_ccw = ring_distance(ccw.index(quarter_wire), q, n)
    return (cw if d_cw <= d_ccw else ccw), True


def describe_mapping(mapping):
    """Human-readable list of positions whose wire electrode is not the expected one."""
    return [f"position {p} has E{w}" for p, w in enumerate(mapping, 1) if w != p]
