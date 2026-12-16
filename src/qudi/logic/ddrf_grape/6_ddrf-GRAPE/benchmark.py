"""
benchmark.py -- how good is the gate, seen as an experiment would see it.

Sections
--------
 1. Corrected gate blocks       sign(t_e) Rz(-alpha) U_e per spin (frame + branch sign)
 2. Two-qubit benchmark         electron + one nucleus: 4x4 unitary, Pauli transfer matrix, process fidelity
 3. Coherent-error amplification   gate applied k times
 4. Electron crosstalk from RF area
 5. Pulse table (CSV for an AWG)
"""

import math
import numpy as np

if __package__:
    from . import physics as ph
    from .presets import ISOTOPES, GAMMA_E
else:
    import physics as ph
    from presets import ISOTOPES, GAMMA_E


# =============================================================================
# 1. Corrected gate blocks
# =============================================================================
# The fidelity in physics.evaluate allows a free virtual-Z frame alpha per nucleus
# and a free electron phase between branches. Apply them to get the gate the
# experiment actually realises (after RF phase tracking):
#     U~_e = sign(t_e) * Rz(-alpha) U_e

def gate_report(m, u, v):
    r = ph.evaluate(m, u, v)
    per = []
    for n in range(len(m.spins)):
        Ut, W0 = [], []
        for e in (0, 1):
            s = 1.0 if r["t"][n, e] >= 0 else -1.0
            A = ph.su2_mul(ph.su2_rz(-r["alpha"][n]), (r["Ua"][n, e], r["Ub"][n, e]))
            Ut.append(ph.su2_matrix(A, s))
            W0.append(ph.su2_matrix((r["W0a"][n, e], r["W0b"][n, e])))
        per.append({"Ut": Ut, "W0": W0})
    return {"F": r["F"], "spinF": r["spinF"], "per": per, "roles": m.roles}


# =============================================================================
# 2. Two-qubit benchmark (electron + nucleus n)
# =============================================================================
# The other nuclei start maximally mixed and are traced out. Each of them leaves
# the electron coherence multiplied by
#     c_m = Re tr(D_0 D_1^dag)/2,   D_e = W_e^dag U~_e (deviation from its own ideal)
# so the channel is rho -> w o (U rho U^dag), with weight c on electron X and Y.
#
# Pauli transfer matrix:  R_ij = tr(P_i E(P_j)) / 4
# Process fidelity:       F_pro = tr(R R_ideal^T) / 16;   average gate fidelity (4 F_pro + 1)/5

PAULI = [np.eye(2, dtype=complex),
         np.array([[0, 1], [1, 0]], complex),
         np.array([[0, -1j], [1j, 0]], complex),
         np.array([[1, 0], [0, -1]], complex)]
PAULI_LABELS = ["I", "X", "Y", "Z"]
P2 = [np.kron(PAULI[a], PAULI[b]) for a in range(4) for b in range(4)]
P2_LABELS = [PAULI_LABELS[a] + PAULI_LABELS[b] for a in range(4) for b in range(4)]


def block_diag(A0, A1, phase=0.0):
    """|0><0| (x) A0 + e^{i phase} |1><1| (x) A1."""
    U = np.zeros((4, 4), complex)
    U[:2, :2] = A0
    U[2:, 2:] = np.exp(1j * phase) * A1
    return U


def ptm(U, c=1.0):
    Ud = U.conj().T
    R = np.zeros((16, 16))
    for j, Pj in enumerate(P2):
        w = c if (j // 4) in (1, 2) else 1.0
        out = U @ Pj @ Ud
        for i, Pi in enumerate(P2):
            R[i, j] = w * np.trace(Pi @ out).real / 4
    return R


def ptm_fidelity(R, Ri):
    return float(np.sum(R * Ri) / 16)


def pair_bench(rep, n, mode):
    """mode: 'cnot' | 'crot' (target) or 'id' (bystander)."""
    p = rep["per"][n]
    A0, A1 = p["Ut"]
    c = 1.0
    for k, q in enumerate(rep["per"]):
        if k != n:
            D0 = q["W0"][0].conj().T @ q["Ut"][0]
            D1 = q["W0"][1].conj().T @ q["Ut"][1]
            c *= np.trace(D0 @ D1.conj().T).real / 2
    is_target = rep["roles"][n] == "target"
    Vi = block_diag(p["W0"][0], p["W0"][1]) if is_target else np.eye(4, dtype=complex)
    Ri = ptm(Vi)
    # electron phase beta (virtual Z on the electron): F_pro(beta) = A + B cos(beta) + C sin(beta)
    Fb = lambda b: ptm_fidelity(ptm(block_diag(A0, A1, b), c), Ri)
    f0, fpi, fh = Fb(0.0), Fb(math.pi), Fb(math.pi / 2)
    beta = math.atan2(fh - (f0 + fpi) / 2, (f0 - fpi) / 2)
    U, V = block_diag(A0, A1, beta), Vi
    if is_target and mode == "cnot":
        # L = S_e^dag (x) Rx(-pi/2) maps CROT(+-pi/2) to CNOT (electron control)
        L = np.kron(np.diag([1, -1j]), ph.su2_matrix(ph.su2_rx(-math.pi / 2)))
        U, V = L @ U, L @ V
    R, Rv = ptm(U, c), ptm(V)
    Fp = ptm_fidelity(R, Rv)
    # global phase of U aligned to V, for display only
    ov = np.sum(np.conj(V) * U)
    U_disp = U * np.exp(-1j * np.angle(ov))
    return {"U": U_disp, "V": V, "R": R, "Rv": Rv, "Fpro": Fp, "Favg": (4 * Fp + 1) / 5, "c": c, "beta": beta}


# =============================================================================
# 3. Coherent-error amplification
# =============================================================================
# Full-register fidelity of G^k against W^k, frames fixed at k = 1 (as in an
# experiment). Coherent errors add up in amplitude, so 1 - F grows ~ k^2.

def amplification(rep, kmax=40):
    out = []
    A = [[p["Ut"][0], p["Ut"][1]] for p in rep["per"]]
    W = [[p["W0"][0], p["W0"][1]] for p in rep["per"]]
    for k in range(1, kmax + 1):
        if k > 1:
            A = [[p["Ut"][e] @ A[n][e] for e in (0, 1)] for n, p in enumerate(rep["per"])]
            W = [[p["W0"][e] @ W[n][e] for e in (0, 1)] for n, p in enumerate(rep["per"])]
        T = [np.prod([(W[n][e].conj().T @ A[n][e])[0, 0].real for n in range(len(A))]) for e in (0, 1)]
        out.append([k, float(((T[0] + T[1]) / 2) ** 2)])
    return out


# =============================================================================
# 4. Electron crosstalk from RF area
# =============================================================================
# An RF component along the electron axis (fraction kappa) adds electron phase
#     phi_k = kappa * (gamma_e / gamma_n) * Delta m_s * integral_window_k h_rf dt
# The electron flips at every pi pulse, so window phases add with sign s_k = (-1)^k.

def gamma_ratio(m, spins_ui, ms):
    g = abs(ISOTOPES[spins_ui[m.tIdx]["iso"]])
    return GAMMA_E / g * abs(ms[0] - ms[1])


def xtalk_stats(m, u, v, ratio, kappa):
    r = ratio * kappa
    A = ph.window_areas(m, u, v) * r
    signs = np.where(np.arange(len(A)) % 2 == 1, -1.0, 1.0)
    running = np.cumsum(signs * A)
    net = float(running[-1])
    max_run = float(np.max(np.abs(running[:-1]))) if len(A) > 1 else 0.0
    sweep = []
    for i in range(73):
        p0 = i * ph.TWO_PI / 72
        Ap = ph.window_areas(m, u, v, p0)
        sweep.append([p0, float(np.sum(signs * Ap) * r)])
    return {"A": A.tolist(), "maxWin": float(np.max(np.abs(A))), "net": net, "maxRun": max_run, "sweep": sweep}


# =============================================================================
# 5. Pulse table (CSV)
# =============================================================================

def pulse_csv(m, u, v, which, target_name, S, ratio):
    w = m.wrf
    A = ph.window_areas(m, u, v)
    f = float(ph.rad_to_khz(w))
    za = bool(S.get("zeroArea"))
    lines = [
        f"# {which} pulse for DDRF · target {target_name} · f_rf = {f:.6f} kHz · T_rf = {m.Trf * 1000:.4f} ns",
        f"# N = {S['N']} pi pulses · tau (centre-to-centre half spacing) = {m.tau:.6f} us · tau' (RF-on per half window) = {m.tauA:.6f} us · t_pi = {S.get('tpi', 0)} ns · total = {m.T:.4f} us",
        "# zero-area timing: " + (f"ON (tau' = {m.kPer} RF periods; every slice spans whole periods)" if za else "OFF"),
        "#   keep durations and f_rf together: if you play a different carrier, rescale every slice to n_rf_periods/f_rf. A 0.1 kHz mismatch or 1 ns edge rounding leaves ~0.1 rad·κ; 1 kHz leaves ~1 rad·κ.",
        "# pi-pulse centres (us): " + " ".join(f"{x['t0']:.4f}" for x in m.wins[1:]),
        "# RF in slice j, for t_start <= t < t_start + duration:  B_rf(t) ∝ amp_j · cos(2π f_rf (t − t_start) + phase_at_start_j)",
        "#   amp in kHz of nuclear Rabi frequency (rotating-wave amplitude; calibrate volts per kHz with a nuclear Rabi measurement)",
        "#   phase_at_start = (2π f_rf t_start + φ_j) mod 2π, i.e. phase-continuous with a carrier started at t = 0; RF is off between slices",
        "#   electron_state = state of the branch that starts in |0> (qubit pair " + S["ms"].replace(",", " / ") + "); window_area_elec_rad_per_kappa = electron phase from that window per unit κ",
        "slice,window,electron_state,t_start_us,duration_us,n_rf_periods,amp_kHz,phase_at_start_rad,u_kHz,v_kHz,window_area_elec_rad_per_kappa",
    ]
    for j, s in enumerate(m.slices):
        amp = float(ph.rad_to_khz(math.hypot(u[j], v[j])))
        phase = math.atan2(v[j], u[j])
        ps = (w * s["t0"] + phase) % ph.TWO_PI
        n_per = f"{s['nPer']:.0f}" if za else f"{s['nPer']:.3f}"
        lines.append(",".join([str(j), str(s["k"]), str(s["k"] & 1), f"{s['t0']:.6f}", f"{s['d']:.6f}", n_per,
                               f"{amp:.6f}", f"{ps:.6f}", f"{float(ph.rad_to_khz(u[j])):.6f}",
                               f"{float(ph.rad_to_khz(v[j])):.6f}", f"{A[s['k']] * ratio:.3e}"]))
    return "\n".join(lines)
