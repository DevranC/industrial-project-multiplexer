"""
Quick difference-image reconstruction for the round saline tank (numpy, no Qt).

A preview in the app, not a replacement for EIDORS:
  - 2D disk, linear-triangle FEM, electrodes as boundary nodes (positions 1..n clockwise from the top)
  - measurements are our 2-terminal pairs (current in and voltage out on the same two electrodes)
  - one-step Gauss-Newton on normalised differences (v_obj - v_ref) / v_ref with a NOSER prior,
    the same method EIDORS uses for its default difference solver
Contact impedance is in both frames and largely cancels in the difference.
Result: relative conductivity change per triangle (negative = less conductive, e.g. plastic;
positive = more conductive, e.g. metal).
"""

import math

import numpy as np

_CACHE = {}


def position_xy(p, n, r=1.0):
    a = -math.pi / 2 + 2 * math.pi * (p - 1) / n          # screen coordinates: y down, clockwise
    return r * math.cos(a), r * math.sin(a)


def disk_mesh(n_elec, rings=10):
    """Concentric-ring mesh. Returns (nodes Nx2, tris Mx3, electrode node index per position)."""
    nb = n_elec * max(1, round(64 / n_elec))               # boundary nodes: a multiple of n_elec
    nodes = [(0.0, 0.0)]
    ring_idx = [[0]]
    for k in range(1, rings + 1):
        m = max(6, round(nb * k / rings)) if k < rings else nb
        idx = []
        for t in range(m):
            a = -math.pi / 2 + 2 * math.pi * t / m
            idx.append(len(nodes))
            nodes.append((k / rings * math.cos(a), k / rings * math.sin(a)))
        ring_idx.append(idx)
    tris = []
    first = ring_idx[1]
    for t in range(len(first)):                           # centre fan
        tris.append((0, first[t], first[(t + 1) % len(first)]))
    for k in range(1, rings):                             # zip ring k to ring k+1 by angle
        A, B = ring_idx[k], ring_idx[k + 1]
        na, nb_ = len(A), len(B)
        i = j = 0
        while i < na or j < nb_:
            ai = (i + 1) / na if i < na else 9.0
            bj = (j + 1) / nb_ if j < nb_ else 9.0
            if ai <= bj:
                tris.append((A[i % na], A[(i + 1) % na], B[j % nb_]))
                i += 1
            else:
                tris.append((A[i % na], B[(j + 1) % nb_], B[j % nb_]))
                j += 1
    boundary = ring_idx[-1]
    elec = [boundary[(p - 1) * (nb // n_elec)] for p in range(1, n_elec + 1)]
    return np.array(nodes), np.array(tris), elec


def _element_geometry(nodes, tris):
    p = nodes[tris]                                       # M x 3 x 2
    x, y = p[:, :, 0], p[:, :, 1]
    b = np.stack([y[:, 1] - y[:, 2], y[:, 2] - y[:, 0], y[:, 0] - y[:, 1]], axis=1)
    c = np.stack([x[:, 2] - x[:, 1], x[:, 0] - x[:, 2], x[:, 1] - x[:, 0]], axis=1)
    area = 0.5 * np.abs(b[:, 0] * c[:, 1] - b[:, 1] * c[:, 0])
    return b, c, area


def _stiffness(nodes, tris, b, c, area, sigma):
    n = len(nodes)
    K = np.zeros((n, n))
    ke = (b[:, :, None] * b[:, None, :] + c[:, :, None] * c[:, None, :]) / (4 * area)[:, None, None]
    ke *= sigma[:, None, None]
    for a in range(3):
        for d in range(3):
            np.add.at(K, (tris[:, a], tris[:, d]), ke[:, a, d])
    return K


def _solve_pairs(K, elec, pairs):
    """Unit current in at a, out at b for every pair; node 0 (centre) grounded."""
    n = K.shape[0]
    B = np.zeros((n, len(pairs)))
    for m, (a, b) in enumerate(pairs):
        B[elec[a - 1], m] += 1.0
        B[elec[b - 1], m] -= 1.0
    U = np.zeros_like(B)
    U[1:] = np.linalg.solve(K[1:, 1:], B[1:])
    V = np.array([U[elec[a - 1], m] - U[elec[b - 1], m] for m, (a, b) in enumerate(pairs)])
    return U, V


def model(n_elec, pairs):
    """Mesh, homogeneous voltages and normalised Jacobian for a pair list (cached)."""
    key = (n_elec, tuple(pairs))
    if key in _CACHE:
        return _CACHE[key]
    nodes, tris, elec = disk_mesh(n_elec)
    b, c, area = _element_geometry(nodes, tris)
    K = _stiffness(nodes, tris, b, c, area, np.ones(len(tris)))
    U, V0 = _solve_pairs(K, elec, pairs)
    # dV_m/dsigma_e = -grad(u_m) . grad(u_m) * area   (drive and measure pattern are the same)
    gx = np.einsum("ek,ekm->em", b, U[tris]) / (2 * area)[:, None]
    gy = np.einsum("ek,ekm->em", c, U[tris]) / (2 * area)[:, None]
    J = -((gx ** 2 + gy ** 2) * area[:, None]).T          # M_meas x M_elem
    Jn = J / V0[:, None]                                  # normalised: d(dV/V)/d(dsigma/sigma)
    out = {"nodes": nodes, "tris": tris, "elec": elec, "area": area, "V0": V0, "Jn": Jn, "b": b, "c": c}
    _CACHE[key] = out
    return out


def forward(n_elec, pairs, sigma):
    """Voltages for a conductivity per triangle (for tests / simulation)."""
    m = model(n_elec, pairs)
    K = _stiffness(m["nodes"], m["tris"], m["b"], m["c"], m["area"], sigma)
    return _solve_pairs(K, m["elec"], pairs)[1]


def reconstruct(n_elec, pairs, v_ref, v_obj, hyper=0.3):
    """One-step Gauss-Newton difference image. v_ref/v_obj: measured values (e.g. |Z|) per pair.
    -> dict(nodes, tris, value per triangle (relative conductivity change), elec node indices)"""
    m = model(n_elec, pairs)
    v_ref, v_obj = np.asarray(v_ref, float), np.asarray(v_obj, float)
    dv = (v_obj - v_ref) / v_ref
    Jn = m["Jn"]
    H = Jn.T @ Jn
    R = np.diag(np.diag(H) + 1e-12 * np.trace(H) / len(H))        # NOSER prior
    x = np.linalg.solve(H + hyper ** 2 * R, Jn.T @ dv)
    return {"nodes": m["nodes"], "tris": m["tris"], "value": x, "elec": m["elec"],
            "residual": float(np.linalg.norm(Jn @ x - dv) / max(1e-12, np.linalg.norm(dv)))}


def blob_sigma(n_elec, pairs, cx, cy, radius, factor):
    """Homogeneous tank with a round object (conductivity x factor) - for tests."""
    m = model(n_elec, pairs)
    cen = m["nodes"][m["tris"]].mean(axis=1)
    s = np.ones(len(m["tris"]))
    s[np.hypot(cen[:, 0] - cx, cen[:, 1] - cy) < radius] = factor
    return s


def node_values(nodes, tris, value):
    """Area-weighted average of the triangles around each node (for smooth drawing)."""
    p = nodes[tris]
    area = 0.5 * np.abs((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1])
                        - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]))
    acc = np.zeros(len(nodes))
    wsum = np.zeros(len(nodes))
    for k in range(3):
        np.add.at(acc, tris[:, k], value * area)
        np.add.at(wsum, tris[:, k], area)
    return acc / np.maximum(wsum, 1e-12)
