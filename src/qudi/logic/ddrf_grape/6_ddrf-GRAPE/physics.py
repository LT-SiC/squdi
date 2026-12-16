"""
physics.py -- the DDRF physics behind the GRAPE-DDRF Workbench.

What is simulated
-----------------
* An electron qubit {|0>, |1>} = two m_s levels of an NV centre or a V2 centre.
  It is only flipped by ideal, instantaneous pi pulses (CPMG-type train).
* N nuclear spins-1/2. Each one couples to the electron through a secular
  hyperfine interaction. With the electron in state e (m_s = c_e) the nuclear
  Hamiltonian is (lab frame, see section 3)

        H_e = (omega_L + c_e A_par) I_z + c_e A_perp I_x ,   omega_L = gamma B

* A linearly polarised RF field along x (no rotating-wave approximation):

        H_rf(t) = 2 [u_j cos(w_rf t) - v_j sin(w_rf t)] I_x     in RF slice j

  (u_j, v_j) are the two quadratures of slice j. They are the GRAPE controls.
* Nuclei do not interact with each other. The electron is only flipped by the
  pi pulses. So for each electron starting state b the propagator factorises
  into one 2x2 SU(2) matrix per nucleus:

        U = sum_b |b><b| (x) U_b^(1) (x) U_b^(2) (x) ...

  That is why the simulation cost grows only linearly with the number of spins.

Units
-----
time in microseconds (us), angular frequency in rad/us.
User inputs are in kHz and mT and are converted with khz_to_rad().

Sections
--------
 1. Units
 2. SU(2) algebra             (U = [[a, -b*], [b, a*]] stored as the pair (a, b))
 3. Nuclear spin frequencies  (hyperfine Hamiltonian per electron state)
 4. DD sequence timing        (windows, RF slices, zero-area option)
 5. The model                 (everything the propagation needs, one object)
 6. Propagation               (piecewise-constant steps, products of SU(2) matrices)
 7. Target gate and fidelity  (CROT(+-theta) on the target, identity on bystanders)
 8. Analytic DDRF pulse       (the starting point of GRAPE)
 9. Diagnostics               (Bloch trajectories, RF spectrum, RF area per window)
"""

import math
import numpy as np

TWO_PI = 2.0 * np.pi


# =============================================================================
# 1. Units
# =============================================================================

def khz_to_rad(f_khz):
    """kHz -> rad/us."""
    return TWO_PI * np.asarray(f_khz) / 1000.0


def rad_to_khz(w):
    """rad/us -> kHz."""
    return np.asarray(w) / TWO_PI * 1000.0


def js_round(x):
    """Round half up (as JavaScript Math.round), so every number matches the original page."""
    return math.floor(x + 0.5)


# =============================================================================
# 2. SU(2) algebra
# =============================================================================
# Every nuclear propagator is an SU(2) matrix
#        U = [[a, -conj(b)],
#             [b,  conj(a)]]      with |a|^2 + |b|^2 = 1.
# We store only the pair (a, b). a and b can be numpy arrays, so one call
# works on many matrices at once (all spins, both branches, all time steps).

def su2_mul(A, B):
    """Product A.B of two SU(2) matrices given as (a, b) pairs."""
    a2, b2 = A
    a1, b1 = B
    return (a2 * a1 - np.conj(b2) * b1,
            b2 * a1 + np.conj(a2) * b1)


def su2_dag(A):
    """Hermitian conjugate: (a, b) -> (a*, -b)."""
    a, b = A
    return (np.conj(a), -b)


def su2_rz(alpha):
    """Rz(alpha) = exp(-i alpha sigma_z / 2)."""
    alpha = np.asarray(alpha, dtype=float)
    return (np.exp(-0.5j * alpha), np.zeros_like(alpha, dtype=complex))


def su2_rx(theta):
    """Rx(theta) = exp(-i theta sigma_x / 2)."""
    theta = np.asarray(theta, dtype=float)
    return (np.cos(theta / 2) + 0j, -1j * np.sin(theta / 2))


def su2_ry(theta):
    """Ry(theta) = exp(-i theta sigma_y / 2)."""
    theta = np.asarray(theta, dtype=float)
    return (np.cos(theta / 2) + 0j, np.sin(theta / 2) + 0j)


def su2_matrix(A, scale=1.0):
    """(a, b) -> explicit 2x2 complex matrix (optionally times a real or complex scale)."""
    a, b = A
    return scale * np.array([[a, -np.conj(b)], [b, np.conj(a)]], dtype=complex)


def cumulative_products(a, b):
    """
    Prefix products along the last axis (time):  F_i = P_i P_{i-1} ... P_0.

    A plain loop over ~10^4 time steps is slow in Python. Instead we use the
    parallel prefix scan (Hillis-Steele): after the pass with shift s, entry i
    holds the product of the 2s most recent steps. log2(L) passes, all vectorised.
    """
    a = a.copy()
    b = b.copy()
    L = a.shape[-1]
    shift = 1
    while shift < L:
        later = (a[..., shift:], b[..., shift:])
        earlier = (a[..., :-shift], b[..., :-shift])
        na, nb = su2_mul(later, earlier)  # right-hand side is evaluated before assignment
        a[..., shift:] = na
        b[..., shift:] = nb
        shift *= 2
    return a, b


def total_product(a, b):
    """Only the full product P_{L-1} ... P_1 P_0 (pairwise tree reduction, faster than the scan)."""
    while a.shape[-1] > 1:
        if a.shape[-1] % 2 == 1:  # pad with an identity at the end (latest time)
            pad_shape = a.shape[:-1] + (1,)
            a = np.concatenate([a, np.ones(pad_shape, complex)], axis=-1)
            b = np.concatenate([b, np.zeros(pad_shape, complex)], axis=-1)
        a, b = su2_mul((a[..., 1::2], b[..., 1::2]), (a[..., 0::2], b[..., 0::2]))
    return a[..., 0], b[..., 0]


# =============================================================================
# 3. Nuclear spin frequencies
# =============================================================================

def spin_frequencies(B_mT, ms_pair, spin):
    """
    Hyperfine Hamiltonian of one nucleus for the electron in |0> and in |1>.

        H_e = hz_e I_z + hx_e I_x
        hz_e = omega_L + c_e A_par        omega_L = gamma B  (NMR sign: gamma(13C) < 0)
        hx_e = c_e A_perp                 c_e = m_s of electron state e

    The nucleus precesses about the tilted axis (hx, 0, hz) at the signed
    frequency w = sign(hz) |h|. The tilt angle matters for the Rabi frequency:
    only the RF component perpendicular to the axis drives the nucleus.
    """
    out = []
    for e in (0, 1):
        c = ms_pair[e]
        hz = float(khz_to_rad(spin["gamma"] * B_mT + c * spin["Apar"]))
        hx = float(khz_to_rad(c * spin["Aperp"]))
        sign = 1.0 if hz >= 0 else -1.0
        if hz == 0:
            sign = 1.0
        w = sign * math.hypot(hz, hx)
        out.append({"hz": hz, "hx": hx, "w": w, "tilt": math.atan2(hx, abs(hz))})
    return out


# =============================================================================
# 4. DD sequence timing
# =============================================================================
# N electron pi pulses (N even). Windows run centre-to-centre between pulses:
#
#     | tau | 2tau | 2tau | ... | 2tau | tau |        (N + 1 windows)
#           pi     pi     pi     pi    pi
#
# The electron state alternates between windows: in window k the branch that
# started in b is in e = b XOR (k mod 2).
#
# A finite pi pulse of length t_pi: the RF is switched off for t_pi/2 on each
# side of every pulse, so the RF-active part of a half window is
# tau' = tau - t_pi/2.
#
# Each window holds M RF slices (the GRAPE degrees of freedom).
#
# Zero-area RF: every slice spans a whole number of RF carrier periods, so the
# RF area (integral of B_rf dt) is exactly zero in every slice, whatever u and v
# are. For one RF tone tau' is quantised to k*T_rf. For several tones (dual
# drive) each tone plays the largest whole number of its own periods that
# fits in the window, so tau is not quantised.

def build_windows(N, tau, tpi):
    """List of DD windows with start t0, length d and RF-active part [a0, a1]."""
    wins = []
    t = 0.0
    for k in range(N + 1):
        d = tau if k in (0, N) else 2 * tau
        gap_start = 0.0 if k == 0 else tpi / 2
        gap_end = 0.0 if k == N else tpi / 2
        wins.append({"t0": t, "d": d, "a0": t + gap_start, "a1": t + d - gap_end})
        t += d
    return wins, t


def split_window(win, k, M, Trf, zero_area, multi_tone):
    """RF slices of one window: M equal slices, or whole carrier periods in zero-area mode."""
    La = win["a1"] - win["a0"]
    slices = []
    if zero_area:
        nP = math.floor(La / Trf + 1e-9) if multi_tone else js_round(La / Trf)
        Me = min(M, nP)
        c = 0
        for m in range(Me):
            n_per = nP // Me + (1 if m < nP % Me else 0)
            slices.append({"k": k, "t0": win["a0"] + c * Trf, "d": n_per * Trf, "nPer": n_per})
            c += n_per
    else:
        for m in range(M):
            slices.append({"k": k, "t0": win["a0"] + m * La / M, "d": La / M, "nPer": La / M / Trf})
    return slices


# =============================================================================
# 5. The model
# =============================================================================

class Model:
    """All fixed data of one simulation: spins, timing, RF tones and fine time grid."""
    pass


def build_model(B, ms, spins, seq, dt_max=0.05, multi_tone=False):
    """
    B      field in mT
    ms     (m_s of electron |0>, m_s of electron |1>)
    spins  list of dicts {name, gamma [kHz/mT], Apar [kHz], Aperp [kHz], role: 'target' | 'bystander'}
    seq    dict {N, tau [us], M, theta [rad], resBranch (0/1), tpi [us], zeroArea (bool)}
    dt_max longest fine time step in us (the RF carrier is integrated exactly on this grid)
    multi_tone  one RF tone per target spin (dual drive in the circuit section)
    """
    m = Model()
    m.B, m.ms, m.spins, m.seq = B, ms, spins, seq
    m.multi_tone = multi_tone
    m.theta = seq["theta"]
    m.eStar = seq["resBranch"]  # electron state in which the RF is resonant with the target
    m.roles = [s["role"] for s in spins]
    m.freqs = [spin_frequencies(B, ms, s) for s in spins]
    m.hz = np.array([[f[0]["hz"], f[1]["hz"]] for f in m.freqs])  # shape (n_spins, 2)
    m.hx = np.array([[f[0]["hx"], f[1]["hx"]] for f in m.freqs])
    targets = [i for i, s in enumerate(spins) if s["role"] == "target"]
    if not targets:
        targets = [0]
    m.tIdxs = targets
    m.tIdx = targets[0]

    # --- RF tones: carrier resonant with each target in electron state eStar ---
    tone_spins = targets if multi_tone else [m.tIdx]
    m.tones = []
    for n in tone_spins:
        w = m.freqs[n][m.eStar]["w"]
        m.tones.append({"n": n, "sgn": 1.0 if w >= 0 else -1.0, "wrf": abs(w), "Trf": TWO_PI / abs(w)})
    m.wrf, m.sgn, m.Trf = m.tones[0]["wrf"], m.tones[0]["sgn"], m.tones[0]["Trf"]

    # --- timing ---
    N, M, tpi = seq["N"], seq["M"], max(0.0, seq.get("tpi", 0.0))
    tauA = max(1e-3, seq["tau"] - tpi / 2)  # RF-active half window tau'
    m.kPer = None
    if seq["zeroArea"] and not multi_tone:
        m.kPer = max(1, js_round(tauA / m.Trf))
        tauA = m.kPer * m.Trf
    m.tauA, m.tau, m.tpi = tauA, tauA + tpi / 2, tpi
    m.wins, m.T = build_windows(N, m.tau, tpi)

    # --- RF slices: one flat list over all tones; tone c owns indices [off, off + count) ---
    m.slices = []
    for c, tone in enumerate(m.tones):
        tone["off"] = len(m.slices)
        tone["slices"] = []
        for k, w in enumerate(m.wins):
            for s in split_window(w, k, M, tone["Trf"], seq["zeroArea"], multi_tone):
                s["tone"] = c
                tone["slices"].append(s)
                m.slices.append(s)
    m.J = len(m.slices)

    build_grid(m, dt_max)
    return m


def build_grid(m, dt_max):
    """
    Fine time grid shared by all spins. Every window is cut at its own edges
    and at every slice edge. Each piece is split into steps of at most dt_max.
    For every step we store: window index, length dt, midpoint tm, and for
    every tone the slice index (-1 = RF off) and cos/sin of the carrier.
    """
    win_l, dt_l, tm_l, sl_l = [], [], [], []
    for k, w in enumerate(m.wins):
        edges = [w["t0"], w["a0"], w["a1"], w["t0"] + w["d"]]
        in_window = [(j, s) for j, s in enumerate(m.slices) if s["k"] == k]
        for _, s in in_window:
            edges += [s["t0"], s["t0"] + s["d"]]
        edges.sort()
        for x, y in zip(edges[:-1], edges[1:]):
            if y - x < 1e-9:
                continue
            mid = 0.5 * (x + y)
            which = []
            for c in range(len(m.tones)):
                idx = -1
                for j, s in in_window:
                    if s["tone"] == c and s["t0"] < mid < s["t0"] + s["d"]:
                        idx = j
                        break
                which.append(idx)
            n = max(1, math.ceil((y - x) / dt_max))
            h = (y - x) / n
            win_l.append(np.full(n, k))
            dt_l.append(np.full(n, h))
            tm_l.append(x + (np.arange(n) + 0.5) * h)
            sl_l.append(np.tile(np.array(which)[:, None], (1, n)))
    m.win = np.concatenate(win_l)
    m.dt = np.concatenate(dt_l)
    m.tm = np.concatenate(tm_l)
    m.sl = np.concatenate(sl_l, axis=1)  # shape (n_tones, L)
    m.L = len(m.dt)
    wrf = np.array([t["wrf"] for t in m.tones])[:, None]
    on = m.sl >= 0
    m.cs = np.where(on, np.cos(wrf * m.tm), 0.0)
    m.sn = np.where(on, np.sin(wrf * m.tm), 0.0)
    # electron state of branch b in every step: e = b XOR (window parity)
    parity = m.win & 1
    m.e_of_branch = np.stack([parity, 1 - parity])  # shape (2, L)


# =============================================================================
# 6. Propagation
# =============================================================================
# On each fine step the Hamiltonian of nucleus n in branch b is constant:
#
#     H = hx I_x + hz I_z ,   hx = hx_e + A * h_rf(t),   hz = hz_e + dz
#
# (A = RF amplitude error factor, dz = field detuning; both used for robustness.)
# Its propagator is the rotation by angle phi = h dt about the axis n = (hx, 0, hz)/h:
#
#     P = cos(phi/2) 1 - i sin(phi/2) (n . sigma)   ->   a = cos - i s hz,  b = -i s hx
#
# with s = sin(phi/2)/h. The full propagator is U = P_{L-1} ... P_1 P_0.

NOMINAL = {"amp": 1.0, "dz": 0.0}


def rf_field(m, u, v):
    """h_rf(t_i) = 2 sum_tones [u_j cos(w t_i) - v_j sin(w t_i)] at every fine step (rad/us)."""
    rf = np.zeros(m.L)
    for c in range(len(m.tones)):
        j = m.sl[c]
        on = j >= 0
        jj = np.where(on, j, 0)
        rf += np.where(on, 2.0 * (u[jj] * m.cs[c] - v[jj] * m.sn[c]), 0.0)
    return rf


def step_propagators(m, u, v, scen=NOMINAL, spin_idx=None):
    """SU(2) step propagators for every spin, branch and time step: arrays of shape (n_spins, 2, L)."""
    idx = np.arange(len(m.spins)) if spin_idx is None else np.atleast_1d(spin_idx)
    rf = rf_field(m, u, v)
    hz = m.hz[idx][:, m.e_of_branch] + scen["dz"]      # (n, 2, L)
    hx = m.hx[idx][:, m.e_of_branch] + scen["amp"] * rf
    h = np.hypot(hx, hz)
    ang = 0.5 * m.dt * h
    s = np.where(h > 0, np.sin(ang) / np.where(h > 0, h, 1.0), 0.0)
    a = np.cos(ang) - 1j * s * hz
    b = -1j * s * hx
    return a, b, {"hx": hx, "hz": hz, "h": h, "ang": ang}


# =============================================================================
# 7. Target gate and fidelity
# =============================================================================
# Ideal gate W_e per spin and electron state e:
#     target:     W_0 = Rx(+theta),  W_1 = Rx(-theta)       (CROT(+-theta))
#     bystander:  W_0 = W_1 = identity
#
# Per spin and branch:   f_e = |tr(W_e^dag U_e)| / 2
# Gate fidelity:         F = ( [prod_n f_0^(n) + prod_n f_1^(n)] / 2 )^2
# Spin fidelity:         F_n = ((f_0 + f_1)/2)^2
#
# Free parameters that cost nothing in an experiment:
#   * a virtual-Z frame Rz(alpha) per nucleus (RF phase tracking), chosen to maximise |t_0| + |t_1|,
#   * the electron phase between the two branches (that is why |.| is used).

def target_unitaries(m):
    """(a, b) arrays of shape (n_spins, 2) with the ideal gate of every spin and electron state."""
    a = np.ones((len(m.spins), 2), complex)
    b = np.zeros((len(m.spins), 2), complex)
    for n, role in enumerate(m.roles):
        if role == "target":
            for e, sgn in ((0, 1.0), (1, -1.0)):
                ra, rb = su2_rx(sgn * m.theta)
                a[n, e], b[n, e] = ra, rb
    return a, b


def best_frame_angle(q0, q1):
    """
    alpha maximising |t_0| + |t_1| with t_e = 2 Re(e^{i alpha/2} q_e), q_e = (U_e W_e^dag).a.
    Coarse grid of 180 angles, then 30 bisection refinements (vectorised over spins).
    """
    def score(al):
        c, s = np.cos(al / 2), np.sin(al / 2)
        return np.abs(c * q0.real - s * q0.imag) + np.abs(c * q1.real - s * q1.imag)

    grid = np.arange(180) * TWO_PI / 180
    c, s = np.cos(grid / 2)[None, :], np.sin(grid / 2)[None, :]
    vals = (np.abs(c * q0.real[:, None] - s * q0.imag[:, None]) +
            np.abs(c * q1.real[:, None] - s * q1.imag[:, None]))
    k = np.argmax(vals, axis=1)
    best_al = grid[k]
    best = vals[np.arange(len(q0)), k]
    step = TWO_PI / 180
    for _ in range(30):
        step /= 2
        left, right = score(best_al - step), score(best_al + step)
        go_left = left > best
        go_right = (~go_left) & (right > best)
        best_al = np.where(go_left, best_al - step, np.where(go_right, best_al + step, best_al))
        best = np.where(go_left, left, np.where(go_right, right, best))
    return best_al


def evaluate(m, u, v, scen=NOMINAL, lam=0.0, keep_prefix=False):
    """
    Simulate the gate for every spin and both electron branches.

    Returns a dict with
      F      gate fidelity of the whole register
      J      GRAPE objective  log F + lam * sum_bystanders log F_n
      spinF  fidelity of every spin
      f, t   per spin and branch: f_e and t_e = tr(W_e^dag U_e) (shape (n_spins, 2))
      P, S   P_b = prod_n f_b^(n) and S = P_0 + P_1
      alpha  virtual-Z frame of every spin
      Ua,Ub  final propagators;  W0a,W0b  ideal gates;  Ma,Mb  W^dag U
      prefix, parts   (only with keep_prefix) intermediate propagators, used by the gradient in grape.py
    """
    a, b, parts = step_propagators(m, u, v, scen)
    if keep_prefix:
        Fa, Fb = cumulative_products(a, b)  # F_i = P_i ... P_0 is needed for the gradient
        Ua, Ub = Fa[..., -1], Fb[..., -1]
    else:
        Ua, Ub = total_product(a, b)

    W0a, W0b = target_unitaries(m)
    qa, _ = su2_mul((Ua, Ub), su2_dag((W0a, W0b)))  # U W0^dag
    alpha = best_frame_angle(qa[:, 0], qa[:, 1])
    Wa, Wb = su2_mul(su2_rz(alpha[:, None] * np.ones((1, 2))), (W0a, W0b))  # W = Rz(alpha) W0
    Ma, Mb = su2_mul(su2_dag((Wa, Wb)), (Ua, Ub))                          # W^dag U
    t = 2.0 * Ma.real                                                      # tr(W^dag U), real for SU(2)
    f = np.abs(t) / 2

    P = np.prod(f, axis=0)                   # P_b = prod_n f_b^(n)
    S = P[0] + P[1]
    F = (S / 2) ** 2
    spinF = ((f[:, 0] + f[:, 1]) / 2) ** 2
    byst = np.array([r != "target" for r in m.roles])
    J = math.log(max(F, 1e-300)) + lam * np.sum(np.log(np.maximum(spinF[byst], 1e-300)))

    out = {"F": float(F), "J": float(J), "spinF": spinF, "f": f, "t": t, "P": P, "S": float(S),
           "alpha": alpha, "Ua": Ua, "Ub": Ub, "W0a": W0a, "W0b": W0b, "Ma": Ma, "Mb": Mb, "byst": byst}
    if keep_prefix:
        out["prefix"] = (Fa, Fb)
        out["parts"] = parts
    return out


# =============================================================================
# 8. Analytic DDRF pulse
# =============================================================================
# RF resonant with the target in electron state eStar is applied in every window.
# Because the electron alternates, the branch that starts in eStar is resonant in
# even windows and the other branch in odd windows. While a branch is off
# resonance its nucleus precesses at the detuning (w_off - w_rf). The RF phase of
# window k compensates the phase that the resonant branch picked up so far:
#
#     phi_k = sgn * ( psi_b + sum_{j<k} delta_b(j) * d_j )
#     psi_b = 0 for branch |0>, pi for branch |1>
#
# so the two branches rotate about +x and -x: CROT(+-theta).
# Rabi frequency: each branch sees N * tau' of resonant RF, and only the
# component perpendicular to the tilted axis drives, hence the cos(tilt):
#
#     Omega = theta / (N tau' cos(tilt))

def ddrf_controls(m):
    """Analytic DDRF (u, v) for every slice of every tone. Returns u, v and the Rabi frequency of each tone."""
    u = np.zeros(m.J)
    v = np.zeros(m.J)
    Oms = []
    K = len(m.wins)
    for tone in m.tones:
        ft = m.freqs[tone["n"]]
        cos_tilt = math.cos(ft[m.eStar]["tilt"])
        d_off = ft[1 - m.eStar]["w"] - tone["sgn"] * tone["wrf"]  # detuning of the off-resonant branch
        d_on = ft[m.eStar]["w"] - tone["sgn"] * tone["wrf"]
        if m.multi_tone:  # zero-area slices may not fill the window: use the real RF-on time
            on = [0.0, 0.0]  # resonant RF-on time per starting branch
            for s in tone["slices"]:
                on[m.eStar ^ (s["k"] & 1)] += s["d"]
            Om = m.theta / (((on[0] + on[1]) / 2) * cos_tilt)
        else:
            Om = m.theta / (m.seq["N"] * m.tauA * cos_tilt)
        Oms.append(Om)
        phi = np.zeros(K)
        Z = [0.0, 0.0]  # accumulated off-resonance phase per starting branch
        for k in range(K):
            b_res = m.eStar ^ (k & 1)  # branch that is resonant in window k
            psi = 0.0 if b_res == 0 else math.pi
            phi[k] = tone["sgn"] * (psi + Z[b_res])
            for b in (0, 1):
                e = b ^ (k & 1)
                Z[b] += (d_on if e == m.eStar else d_off) * m.wins[k]["d"]
        for j, s in enumerate(tone["slices"]):
            u[tone["off"] + j] = Om * math.cos(phi[s["k"]])
            v[tone["off"] + j] = Om * math.sin(phi[s["k"]])
    return {"u": u, "v": v, "Om": Oms[0], "Oms": Oms}


# =============================================================================
# 9. Diagnostics
# =============================================================================

def scenarios(amp_pct=0.0, det_khz=0.0):
    """Robustness ensemble: nominal, RF amplitude +-amp_pct %, field detuning +-det_khz kHz."""
    out = [dict(NOMINAL)]
    if amp_pct > 0:
        out += [{"amp": 1 + amp_pct / 100, "dz": 0.0}, {"amp": 1 - amp_pct / 100, "dz": 0.0}]
    if det_khz > 0:
        dz = float(khz_to_rad(det_khz))
        out += [{"amp": 1.0, "dz": dz}, {"amp": 1.0, "dz": -dz}]
    return out


def trajectory(m, n, u, v, max_pts=500, frame=None):
    """
    Bloch vector of nucleus n (starting in |up>) for both electron branches,
    in the frame rotating with the RF carrier (or with `frame` = {wrf, sgn}).
    Returns two lists of [t, x, y, z].
    """
    a, b, _ = step_propagators(m, u, v, NOMINAL, spin_idx=n)
    Fa, Fb = cumulative_products(a[0], b[0])  # (2, L)
    every = max(1, m.L // max_pts)
    keep = np.zeros(m.L, bool)
    keep[::every] = True
    keep[-1] = True
    t = m.tm[keep] + m.dt[keep] / 2
    wrf = frame["wrf"] if frame else m.wrf
    sgn = frame["sgn"] if frame else m.sgn
    ph = -sgn * wrf * t
    out = []
    for br in (0, 1):
        A, Bc = Fa[br, keep], Fb[br, keep]  # state U|up> = (a, b)
        x = 2 * (np.conj(A) * Bc).real
        y = 2 * (np.conj(A) * Bc).imag
        z = np.abs(A) ** 2 - np.abs(Bc) ** 2
        xr = np.cos(ph) * x - np.sin(ph) * y
        yr = np.sin(ph) * x + np.cos(ph) * y
        out.append(np.stack([t, xr, yr, z], axis=1).tolist())
    return out


def envelope_spectrum(m, u, v, f_khz):
    """Power spectrum |E(Delta)|^2 of the piecewise-constant RF envelope E = u + i v around the carrier."""
    D = khz_to_rad(np.asarray(f_khz))[:, None]
    t0 = np.array([s["t0"] for s in m.slices])[None, :]
    d = np.array([s["d"] for s in m.slices])[None, :]
    small = np.abs(D) < 1e-12
    Ds = np.where(small, 1.0, D)
    # integral of e^{-i Delta t} over the slice = ir + i*ii
    ir = np.where(small, d, (np.sin(Ds * (t0 + d)) - np.sin(Ds * t0)) / Ds)
    ii = np.where(small, 0.0, (np.cos(Ds * (t0 + d)) - np.cos(Ds * t0)) / Ds)
    re = (u[None, :] * ir - v[None, :] * ii).sum(axis=1)
    im = (u[None, :] * ii + v[None, :] * ir).sum(axis=1)
    return re ** 2 + im ** 2


def window_areas(m, u, v, phi0=0.0):
    """Exact RF area per DD window, A_k = integral of 2[u cos(wt+phi0) - v sin(wt+phi0)] dt (rad)."""
    A = np.zeros(len(m.wins))
    for j, s in enumerate(m.slices):
        w = m.tones[s["tone"]]["wrf"]
        a = w * s["t0"] + phi0
        b = w * (s["t0"] + s["d"]) + phi0
        A[s["k"]] += 2 * (u[j] * (math.sin(b) - math.sin(a)) + v[j] * (math.cos(b) - math.cos(a))) / w
    return A
