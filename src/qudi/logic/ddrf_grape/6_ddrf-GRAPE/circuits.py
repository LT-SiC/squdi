"""
circuits.py -- entangle two nuclear spins n1, n2 through the electron.

Circuit (theta = pi/2 in every CeROT):
    sequential:  (pi/2)_e  ->  CeROT(n1)  ->  CeROT(n2)          ->  C1ROTe
    joint:       (pi/2)_e  ->  dual-tone CeROT(n1) CeROT(n2)     ->  C1ROTe
    C1ROTe = L^dag . CeROT(n1) . L,   L = Ry(pi/2) on e  (x)  virtual Rz(pi/2) on n1
This leaves the electron unentangled and n1 n2 maximally entangled.

How the whole register is simulated
-----------------------------------
System = electron (x) n1 (x) n2, index e*4 + s1*2 + s2. Every DDRF gate is block
diagonal in the electron state it starts in, so the state splits into a sum over
electron "paths" (one bit per gate: 8 paths for 3 gates, 4 for 2).
Every path p carries
    psi_p   the 8-dim state of (e, n1, n2)
    B_p^m   the 2x2 propagator accumulated by bystander m along that path
    bits_p  the electron branch taken in every gate
Bystanders start maximally mixed and are traced out exactly:
    rho = sum_{p,q} w_pq |psi_p><psi_q|
    w_pq = prod_m tr(B_q^m^dag B_p^m)/2  *  prod_{gates g where bits differ} lambda_g
lambda_g = (1 - eps)^N exp(-T/T2) is the electron coherence kept through gate g.

Sections
--------
 1. Small matrix helpers
 2. Gate blocks from a DDRF/GRAPE pulse
 3. Path-sum circuit simulation (final state)
 4. Ideal state and state metrics (fidelity, Bell fidelity, negativity, purity)
 5. Time-resolved circuit (Bloch evolution) and crosstalk budget
 6. Gate preparation: choose tau', analytic DDRF, GRAPE
"""

import math
import numpy as np

if __package__:
    from . import physics as ph, grape
else:
    import physics as ph
    import grape

I2 = np.eye(2, dtype=complex)


# =============================================================================
# 1. Small matrix helpers
# =============================================================================

def rx(t):
    return ph.su2_matrix(ph.su2_rx(t))


def ry(t):
    return ph.su2_matrix(ph.su2_ry(t))


def rz(t):
    return ph.su2_matrix(ph.su2_rz(t))


def kron3(A, B, C):
    return np.kron(A, np.kron(B, C))


def apply_nuclei(psi, e, A1, A2):
    """(|e><e| (x) A1 (x) A2) psi for a batch of states psi (..., 8)."""
    t = psi.reshape(psi.shape[:-1] + (2, 2, 2))
    out = np.zeros_like(t)
    out[..., e, :, :] = np.einsum("ab,...bc,dc->...ad", A1, t[..., e, :, :], A2)
    return out.reshape(psi.shape)


def wrap_pi(a):
    return a - ph.TWO_PI * round(a / ph.TWO_PI)


# =============================================================================
# 2. Gate blocks from a pulse
# =============================================================================

def gate_blocks(m, u, v, sys_idx):
    """
    For every spin and electron branch the 2x2 block sign(t_e) * U_e. System nuclei
    (n1, n2) also get their virtual-Z frame Rz(-alpha) (ideal RF phase tracking).
    Returns a list per spin: {'bl': [block_0, block_1], 'sg': [sign_0, sign_1]}.
    """
    r = ph.evaluate(m, u, v)
    out = []
    for n in range(len(m.spins)):
        bl, sg = [], []
        for e in (0, 1):
            s = 1.0 if r["t"][n, e] >= 0 else -1.0
            A = (r["Ua"][n, e], r["Ub"][n, e])
            if n in sys_idx:
                A = ph.su2_mul(ph.su2_rz(-r["alpha"][n]), A)
            bl.append(ph.su2_matrix(A, s))
            sg.append(s)
        out.append({"bl": bl, "sg": sg})
    return out


def ideal_blocks(n_spins, targets, theta):
    return [{"bl": [rx(theta), rx(-theta)] if n in targets else [I2, I2], "sg": [1.0, 1.0]}
            for n in range(n_spins)]


# =============================================================================
# 3. Path-sum circuit simulation
# =============================================================================

def prep_unitary(prep, f=1.0):
    """Native electron pulse (pi/2)_x or (pi/2)_y, a fraction f of it."""
    return ry(f * math.pi / 2) if prep == "y" else rx(f * math.pi / 2)


def local_L(f=1.0):
    """L = Ry(pi/2) on e (x) Rz(pi/2) on n1 (x) 1 on n2, a fraction f of it."""
    return kron3(ry(f * math.pi / 2), rz(f * math.pi / 2), I2)


def circuit_ops(mode, g, prep="x"):
    """g = {'G1': {...}, 'G2': {...}, 'G12': {...}}, each {'blocks': ..., 'lam': ...}."""
    L = local_L()
    ops = [{"kind": "loc", "M": kron3(prep_unitary(prep), I2, I2)}]
    if mode == "joint":
        ops.append({"kind": "gate", **g["G12"]})
    else:
        ops += [{"kind": "gate", **g["G1"]}, {"kind": "gate", **g["G2"]}]
    ops += [{"kind": "loc", "M": L}, {"kind": "gate", **g["G1"]}, {"kind": "loc", "M": L.conj().T}]
    return ops


def new_paths(n_byst):
    psi = np.zeros((1, 8), complex)
    psi[0, 0] = 1.0
    B = np.tile(I2, (1, n_byst, 1, 1))
    return {"psi": psi, "B": B, "bits": np.zeros((1, 0), int)}


def density_matrix(paths, lams):
    """rho = sum_pq w_pq |psi_p><psi_q| with the bystander overlaps and electron dephasing weights."""
    B = paths["B"]
    if B.shape[1]:
        ov = np.einsum("qiab,piab->pqi", np.conj(B), B) / 2.0  # tr(B_q^dag B_p)/2 per bystander
        w = np.prod(ov, axis=2)
    else:
        w = np.ones((len(B), len(B)), complex)
    bits = paths["bits"]
    for g, lam in enumerate(lams):
        differ = bits[:, g][:, None] != bits[:, g][None, :]
        w = w * np.where(differ, lam, 1.0)
    psi = paths["psi"]
    return psi.T @ w @ np.conj(psi)


def circuit_rho(ops, n_spins, n1, n2):
    byst = [m for m in range(n_spins) if m not in (n1, n2)]
    paths = new_paths(len(byst))
    lams = []
    for op in ops:
        if op["kind"] == "loc":
            paths["psi"] = paths["psi"] @ op["M"].T
            continue
        lams.append(op["lam"])
        blocks = op["blocks"]
        psi_l, B_l, bits_l = [], [], []
        for e in (0, 1):
            psi_l.append(apply_nuclei(paths["psi"], e, blocks[n1]["bl"][e], blocks[n2]["bl"][e]))
            Bm = np.stack([blocks[m]["bl"][e] for m in byst]) if byst else np.zeros((0, 2, 2), complex)
            B_l.append(np.einsum("iab,pibc->piac", Bm, paths["B"]))
            bits_l.append(np.concatenate([paths["bits"], np.full((len(paths["psi"]), 1), e)], axis=1))
        # order of paths: for every old path, branch 0 then branch 1
        P = len(paths["psi"])
        order = np.arange(2 * P).reshape(2, P).T.reshape(-1)
        paths = {"psi": np.concatenate(psi_l)[order], "B": np.concatenate(B_l)[order],
                 "bits": np.concatenate(bits_l)[order]}
    return density_matrix(paths, lams)


# =============================================================================
# 4. Ideal state and state metrics
# =============================================================================

def ideal_state(n1, n2, theta=math.pi / 2, prep="x"):
    nS = max(n1, n2) + 1
    g = {"G1": {"blocks": ideal_blocks(nS, [n1], theta), "lam": 1.0},
         "G2": {"blocks": ideal_blocks(nS, [n2], theta), "lam": 1.0},
         "G12": {"blocks": ideal_blocks(nS, [n1, n2], theta), "lam": 1.0}}
    rho = circuit_rho(circuit_ops("seq", g, prep), nS, n1, n2)
    k = int(np.argmax(np.real(np.diag(rho))))
    return rho[:, k] / math.sqrt(rho[k, k].real)


BITS = np.array([[(i >> (2 - q)) & 1 for q in range(3)] for i in range(8)])  # bits of (e, n1, n2)


def frame_fidelity(rho, psi, phases):
    """<psi| Z(ph) rho Z(ph)^dag |psi> with virtual Z rotations by `phases` on e, n1, n2."""
    z = np.exp(1j * BITS @ phases)
    return float(np.real((np.conj(psi) * z) @ rho @ (np.conj(z) * psi)))


def state_metrics(rho, psiI):
    # best virtual-Z frames on e, n1, n2: coordinate ascent (grid of 90 angles + 12 refinements)
    phs = np.zeros(3)
    for _ in range(4):
        for q in range(3):
            best, bp = -1.0, 0.0
            for k in range(90):
                phs[q] = k * ph.TWO_PI / 90
                f = frame_fidelity(rho, psiI, phs)
                if f > best:
                    best, bp = f, phs[q]
            step = ph.TWO_PI / 90
            phs[q] = bp
            for _ in range(12):
                step /= 2
                for x in (phs[q] - step, phs[q] + step):
                    old = phs[q]
                    phs[q] = x
                    f = frame_fidelity(rho, psiI, phs)
                    if f > best:
                        best = f
                    else:
                        phs[q] = old
    z = np.exp(1j * BITS @ phs)
    R = rho * np.outer(z, np.conj(z))
    F = frame_fidelity(rho, psiI, phs)
    r12 = R[:4, :4] + R[4:, 4:]                     # trace out the electron
    re00 = np.trace(R[:4, :4]).real
    e01 = np.sum(np.diag(R[:4, 4:]))
    purE = re00 ** 2 + (1 - re00) ** 2 + 2 * abs(e01) ** 2
    i12 = np.outer(psiI[:4], np.conj(psiI[:4])) + np.outer(psiI[4:], np.conj(psiI[4:]))
    F12 = float(np.real(np.trace(i12 @ r12)))
    pt = r12.reshape(2, 2, 2, 2).transpose(0, 3, 2, 1).reshape(4, 4)  # partial transpose on n2
    neg = float(-np.sum(np.minimum(np.linalg.eigvalsh(pt), 0.0)))
    return {"F": F, "F12": F12, "neg": neg, "purE": float(purE), "R": R, "r12": r12, "frames": phs}


def paulis2(r12):
    """<P_a (x) P_b> on n1 n2 for the 15 non-trivial Pauli pairs."""
    if __package__:
        from .benchmark import PAULI, PAULI_LABELS
    else:
        from benchmark import PAULI, PAULI_LABELS
    out = []
    for a in range(4):
        for b in range(4):
            if a or b:
                out.append([PAULI_LABELS[a] + PAULI_LABELS[b], float(np.real(np.trace(np.kron(PAULI[a], PAULI[b]) @ r12)))])
    return out


def reduce3(rho):
    """Bloch vectors of e, n1, n2 and purity of rho(e, n1, n2)."""
    t = rho.reshape(2, 2, 2, 2, 2, 2)
    reds = [np.einsum("abcdbc->ad", t), np.einsum("abcadc->bd", t), np.einsum("abcabd->cd", t)]
    bl = [[2 * r[0, 1].real, -2 * r[0, 1].imag, (r[0, 0] - r[1, 1]).real] for r in reds]
    return {"e": bl[0], "n1": bl[1], "n2": bl[2], "purity": float(np.sum(np.abs(rho) ** 2))}


# =============================================================================
# 5. Time-resolved circuit and crosstalk budget
# =============================================================================

def gate_trajectory(m, u, v):
    """
    Propagators of every spin and branch sampled at the DD echo points (middle of
    each inner window), where the static hyperfine phase of every bystander is
    refocused. Between echoes the electron is briefly entangled with the register.
    """
    r = ph.evaluate(m, u, v)
    end_t = m.tm + m.dt / 2
    sample = set()
    for k in range(1, len(m.wins) - 1):
        tmid = m.wins[k]["t0"] + m.wins[k]["d"] / 2
        idx = np.where(m.win == k)[0]
        if len(idx):
            sample.add(int(idx[np.argmin(np.abs(end_t[idx] - tmid))]))
    sample.add(m.L - 1)
    sample = np.array(sorted(sample))
    a, b, _ = ph.step_propagators(m, u, v)
    Fa, Fb = ph.cumulative_products(a, b)
    Ua = np.concatenate([np.ones(Fa.shape[:2] + (1,), complex), Fa[..., sample]], axis=-1)
    Ub = np.concatenate([np.zeros(Fb.shape[:2] + (1,), complex), Fb[..., sample]], axis=-1)
    return {"ts": np.concatenate([[0.0], end_t[sample]]), "Ua": Ua, "Ub": Ub,
            "alpha": r["alpha"], "s": np.where(r["t"] >= 0, 1.0, -1.0),
            "wref": np.array([fr[m.eStar]["w"] for fr in m.freqs]), "T": m.T}


def circuit_steps(mode, gt, prep, loc_dur, ideal):
    """Steps of the timeline, in the same order as circuit_ops."""
    st = [{"kind": "loc", "label": "(π/2)" + ("y" if prep == "y" else "x"), "dur": loc_dur,
           "gen": lambda f: kron3(prep_unitary(prep, f), I2, I2)}]

    def gate(k, label=None):
        g = gt[k]
        if ideal:
            return {"kind": "gate", "label": label or k, "T": g["T"], "lam": 1.0, "ideal": g["ideal"]}
        return {"kind": "gate", "label": label or k, "T": g["tr"]["T"], "lam": g["lam"], "tr": g["tr"]}

    if mode == "joint":
        st.append(gate("G12"))
    else:
        st += [gate("G1"), gate("G2")]
    st += [{"kind": "loc", "label": "L", "dur": loc_dur, "gen": lambda f: local_L(f)},
           gate("G1", "G1c"),
           {"kind": "loc", "label": "L†", "dur": loc_dur, "gen": lambda f: local_L(f).conj().T}]
    return st


def circuit_timeline(steps, n_spins, n1, n2, byst_keep, noise):
    """Reduced Bloch vectors and purity of (e, n1, n2) along the circuit."""
    byst = [m for m in range(n_spins) if m not in (n1, n2) and m in byst_keep]
    excl = [m for m in range(n_spins) if m not in (n1, n2) and m not in byst_keep]
    paths = new_paths(len(byst))
    lams, out = [], []
    t0 = 0.0

    def rho_of(ps, lam_now):
        return density_matrix(ps, lams + [lam_now] * (ps["bits"].shape[1] - len(lams)))

    def block_at(st, n, e, k, frac):
        if "ideal" in st:
            return rx((-1 if e else 1) * st["ideal"]["theta"] * frac) if n in st["ideal"]["targets"] else I2
        tr = st["tr"]
        t = tr["ts"][k]
        U = (tr["Ua"][n, e, k], tr["Ub"][n, e, k])
        sg = np.exp(1j * math.pi * frac * (tr["s"][n, e] < 0))
        if n in (n1, n2):  # move the system nucleus smoothly into its virtual-Z frame
            w = tr["wref"][n]
            phi = w * t + wrap_pi(tr["alpha"][n] - w * tr["T"]) * t / tr["T"]
            return sg * ph.su2_matrix(ph.su2_mul(ph.su2_rz(-phi), U))
        return sg * ph.su2_matrix(U)

    for si, st in enumerate(steps):
        if st["kind"] == "loc":
            K = 12
            for k in range(K + 1):
                if k == 0 and si > 0:
                    continue
                M = st["gen"](k / K)
                ps = dict(paths, psi=paths["psi"] @ M.T)
                out.append({"t": t0 + st["dur"] * k / K, "step": si, **reduce3(rho_of(ps, 1.0))})
            paths = dict(paths, psi=paths["psi"] @ st["gen"](1.0).T)
            t0 += st["dur"]
            continue

        K = 60 if "ideal" in st else len(st["tr"]["ts"]) - 1
        lam_g = st["lam"] if noise else 1.0

        def build(k, frac):
            psi_l, B_l, bits_l = [], [], []
            for e in (0, 1):
                psi = apply_nuclei(paths["psi"], e, block_at(st, n1, e, k, frac), block_at(st, n2, e, k, frac))
                if "ideal" not in st and excl:  # excluded bystanders still contribute their branch sign
                    neg = sum(1 for m in excl if st["tr"]["s"][m, e] < 0)
                    psi = psi * np.exp(1j * math.pi * frac * neg)
                psi_l.append(psi)
                Bm = np.stack([block_at(st, m, e, k, frac) for m in byst]) if byst else np.zeros((0, 2, 2), complex)
                B_l.append(np.einsum("iab,pibc->piac", Bm, paths["B"]))
                bits_l.append(np.concatenate([paths["bits"], np.full((len(paths["psi"]), 1), e)], axis=1))
            return {"psi": np.concatenate(psi_l), "B": np.concatenate(B_l), "bits": np.concatenate(bits_l)}

        for k in range(1, K + 1):
            t = st["T"] * k / K if "ideal" in st else st["tr"]["ts"][k]
            frac = t / st["T"]
            out.append({"t": t0 + t, "step": si, **reduce3(rho_of(build(k, frac), lam_g ** frac))})
        paths = build(K, 1.0)
        lams.append(lam_g)
        t0 += st["T"]
    return out


def circuit_rho_masked(mode, g, prep, n_spins, n1, n2, keep):
    """Final state with only the bystanders in `keep`; the others are replaced by sign * identity."""
    gm = {}
    for k, gate in g.items():
        blocks = [b if (m in (n1, n2) or m in keep) else {"bl": [b["sg"][0] * I2, b["sg"][1] * I2], "sg": b["sg"]}
                  for m, b in enumerate(gate["blocks"])]
        gm[k] = {**gate, "blocks": blocks}
    return circuit_rho(circuit_ops(mode, gm, prep), n_spins, n1, n2)


# =============================================================================
# 6. Gate preparation
# =============================================================================

def coherence_kept(T, N, eps_pct, T2_ms):
    """lambda = (1 - eps)^N * exp(-T/T2): electron coherence kept through one gate."""
    eps = max(0.0, eps_pct) / 100.0
    T2 = max(0.0, T2_ms) * 1000.0
    return (1 - eps) ** N * (math.exp(-T / T2) if T2 > 0 else 1.0)


def circuit_spins(spins, targets):
    return [dict(s, role="target" if i in targets else "bystander") for i, s in enumerate(spins)]


def circuit_seq(S, tauA, M=None):
    tpi = (S.get("tpi") or 0) / 1000.0
    return {"N": S["N"], "tau": tauA + tpi / 2, "M": M or int(S["M"]), "theta": math.pi / 2,
            "resBranch": int(S["resBranch"]), "tpi": tpi, "zeroArea": bool(S.get("zeroArea"))}


def gate_model(B, ms, spins, S, targets, tauA, dt=None, M=None):
    return ph.build_model(B, ms, circuit_spins(spins, targets), circuit_seq(S, tauA, M),
                          dt_max=dt if dt else S["dt"] / 1000.0, multi_tone=True)


def pick_tau(B, ms, spins, S, targets, tau_near, progress=None, stop=lambda: False):
    """Scan tau' around tau_near (and the target's sweet spots); keep the best analytic-DDRF fidelity."""
    t0 = max(2.0, tau_near)
    cands = []
    x = 0.8 * t0
    while x <= 1.2 * t0:
        cands.append(x)
        x += 0.15
    if len(targets) == 1:
        fr = ph.spin_frequencies(B, ms, spins[targets[0]])
        d = abs(fr[0]["w"] - fr[1]["w"]) / ph.TWO_PI
        t1 = 1 / (2 * d)
        n = max(1, math.floor(0.8 * t0 / t1))
        while n * t1 <= 1.2 * t0:
            cands += [n * t1 + o for o in (-0.3, -0.15, 0, 0.15, 0.3)]
            n += 1
    best, bt = -1.0, t0
    for i, c in enumerate(cands):
        if stop():
            break
        m = gate_model(B, ms, spins, S, targets, c, dt=0.1, M=1)
        d = ph.ddrf_controls(m)
        F = ph.evaluate(m, d["u"], d["v"])["F"]
        if F > best:
            best, bt = F, c
        if progress and i % 3 == 0:
            progress(i, len(cands))
    return bt
