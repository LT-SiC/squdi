"""
workbench.py -- glue between the web page and the physics.

Every function takes the settings of the page (a dict `S`, the same fields as the
controls on the left of the page) and returns plain lists/numbers that the page
plots. No physics is defined here: it only calls physics.py, grape.py,
benchmark.py and circuits.py.

Sections
--------
 1. Settings -> physics objects
 2. Presets
 3. Single-gate workbench   (KPIs, pulse, spectrum, crosstalk, per-spin table)
 4. Trajectory and benchmark panels
 5. tau scan, snap to sweet spot, GRAPE run
 6. Circuits
"""

import math
import time
import copy
import numpy as np

if __package__:
    from . import physics as ph, grape, benchmark as bm, circuits as cc
    from .presets import ISOTOPES, PRESETS, PRESET_NOTES
else:
    import physics as ph
    import grape
    import benchmark as bm
    import circuits as cc
    from presets import ISOTOPES, PRESETS, PRESET_NOTES


# =============================================================================
# 1. Settings -> physics objects
# =============================================================================

def ms_pair(S):
    return [float(x) for x in S["ms"].split(",")]


def spins_obj(S):
    return [{"name": s["name"], "gamma": ISOTOPES[s["iso"]], "Apar": float(s["Apar"]),
             "Aperp": float(s["Aperp"]), "role": s["role"]} for s in S["spins"]]


def seq_obj(S, **override):
    seq = {"N": int(S["N"]), "tau": float(S["tau"]), "M": int(S["M"]), "theta": float(S["theta"]) * math.pi / 180,
           "resBranch": int(S["resBranch"]), "tpi": float(S.get("tpi") or 0) / 1000.0, "zeroArea": bool(S.get("zeroArea"))}
    seq.update(override)
    return seq


def build(S, dt=None, **override):
    return ph.build_model(float(S["B"]), ms_pair(S), spins_obj(S), seq_obj(S, **override),
                          dt_max=dt if dt else float(S["dt"]) / 1000.0)


def target_split_khz(S):
    sp = [s for s in spins_obj(S) if s["role"] == "target"][0]
    fr = ph.spin_frequencies(float(S["B"]), ms_pair(S), sp)
    return abs(float(ph.rad_to_khz(fr[0]["w"])) - float(ph.rad_to_khz(fr[1]["w"])))


def sweet_tau(S, n):
    """Sweet spot: the RF-active part of each window spans whole beat periods, 2 tau' |f0 - f1| = n."""
    return n / (2 * target_split_khz(S) / 1000) + float(S.get("tpi") or 0) / 2000


def arr(x):
    return np.asarray(x, dtype=float)


def cplx(M):
    """complex array -> nested lists of [re, im]."""
    M = np.asarray(M)
    return np.stack([M.real, M.imag], axis=-1).tolist()


def robust_scens(S):
    return ph.scenarios(float(S.get("ampPct") or 0), float(S.get("detK") or 0))


# =============================================================================
# 2. Presets
# =============================================================================

def load_preset(key, prev):
    p = PRESETS[key]
    S = copy.deepcopy(p)
    S["preset"] = key
    S["tpi"] = prev.get("tpi") or 0
    S["zeroArea"] = bool(prev.get("zeroArea"))
    S["kappa"] = prev["kappa"] if prev.get("kappa") is not None else 0.01
    n = p.get("sweetN") or max(1, ph.js_round(p["tauNear"] / sweet_tau(S, 1)))
    S["tau"] = round(sweet_tau(S, n), 3)
    return {"S": S, "note": PRESET_NOTES[key]}


# =============================================================================
# 3. Single-gate workbench
# =============================================================================

def model_info(m):
    return {"wins": [[w["t0"], w["d"]] for w in m.wins],
            "slices": [{"k": s["k"], "t0": s["t0"], "d": s["d"]} for s in m.slices],
            "T": m.T, "tau": m.tau, "tauA": m.tauA, "Trf": m.Trf, "kPer": m.kPer, "wrf": m.wrf, "sgn": m.sgn,
            "tIdx": m.tIdx, "freqs": [[{"w": f["w"]} for f in fr] for fr in m.freqs]}


def spectrum(m, S, ddrf, g):
    """RF power spectrum of the envelope, on a frequency window around the nuclear lines near the carrier."""
    frf = float(ph.rad_to_khz(m.wrf))
    WIN = 150
    fs = [abs(float(ph.rad_to_khz(f["w"]))) for fr in m.freqs for f in fr]
    fs = [f for f in fs if abs(f - frf) <= WIN]
    margin = max(12.0, 4 * float(ph.rad_to_khz(ddrf["Om"])))
    lo, hi = min(fs + [frf]) - margin, max(fs + [frf]) + margin
    grid = np.linspace(lo, hi, 700)
    pD = ph.envelope_spectrum(m, ddrf["u"], ddrf["v"], m.sgn * (grid - frf))
    pG = ph.envelope_spectrum(m, g["u"], g["v"], m.sgn * (grid - frf)) if g else None
    return {"grid": grid.tolist(), "lo": lo, "hi": hi, "pD": pD.tolist(), "pG": pG.tolist() if pG is not None else None}


def workbench(S, g=None):
    """Everything the single-gate panels need. g = current GRAPE pulse {u, v} or None."""
    m = build(S)
    d = ph.ddrf_controls(m)
    if g:
        g = {"u": arr(g["u"]), "v": arr(g["v"])}
        if len(g["u"]) != m.J:
            g = None
    resD = ph.evaluate(m, d["u"], d["v"])
    zero = np.zeros(m.J)
    resZ = ph.evaluate(m, zero, zero)  # skeleton only: pi pulses, no RF
    resG = ph.evaluate(m, g["u"], g["v"]) if g else None
    scens = robust_scens(S)
    robD = float(np.mean([ph.evaluate(m, d["u"], d["v"], s)["F"] for s in scens]))
    ratio = bm.gamma_ratio(m, S["spins"], ms_pair(S))
    kappa = float(S["kappa"]) if S.get("kappa") is not None else 1.0
    P = g if g else d
    return {
        "model": model_info(m),
        "tau": m.tau,
        "ddrf": {"u": d["u"].tolist(), "v": d["v"].tolist(), "Om": d["Om"]},
        "resD": {"F": resD["F"], "spinF": resD["spinF"].tolist()},
        "resZ": {"F": resZ["F"], "spinF": resZ["spinF"].tolist()},
        "resG": {"F": resG["F"], "spinF": resG["spinF"].tolist()} if resG else None,
        "robD": robD,
        "split": target_split_khz(S),
        "sweet1": sweet_tau(S, 1),
        "spec": spectrum(m, S, d, g),
        "xtalk": {"d": bm.xtalk_stats(m, d["u"], d["v"], ratio, kappa),
                  "g": bm.xtalk_stats(m, g["u"], g["v"], ratio, kappa) if g else None},
        "csv": bm.pulse_csv(m, P["u"], P["v"], "GRAPE" if g else "DDRF", S["spins"][m.tIdx]["name"], S, ratio),
    }


# =============================================================================
# 4. Trajectory and benchmark panels
# =============================================================================

def trajectory(S, g, n):
    m = build(S)
    d = ph.ddrf_controls(m)
    out = {"tD": ph.trajectory(m, n, d["u"], d["v"], 700), "tG": None}
    if g and len(g["u"]) == m.J:
        out["tG"] = ph.trajectory(m, n, arr(g["u"]), arr(g["v"]), 700)
    return out


def bench(S, g, n, mode, pulse):
    m = build(S)
    d = ph.ddrf_controls(m)
    has_g = bool(g) and len(g["u"]) == m.J
    use_g = pulse == "grape" and has_g
    P = {"u": arr(g["u"]), "v": arr(g["v"])} if use_g else d
    rep = bm.gate_report(m, P["u"], P["v"])
    is_target = m.roles[n] == "target"
    pb = bm.pair_bench(rep, n, mode if is_target else "id")
    aD = bm.amplification(bm.gate_report(m, d["u"], d["v"]), 40)
    aG = bm.amplification(bm.gate_report(m, arr(g["u"]), arr(g["v"])), 40) if has_g else None
    return {"useG": use_g, "U": cplx(pb["U"]), "V": cplx(pb["V"]), "R": pb["R"].tolist(), "Rv": pb["Rv"].tolist(),
            "Fpro": pb["Fpro"], "Favg": pb["Favg"], "c": pb["c"], "Ffull": rep["F"], "labels": bm.P2_LABELS,
            "aD": aD, "aG": aG}


# =============================================================================
# 5. tau scan, snap, GRAPE
# =============================================================================

def scan_taus(S, a, b):
    """tau values of the landscape scan (whole RF periods in zero-area mode)."""
    if S.get("zeroArea"):
        Trf = build(S).Trf
        tp = float(S.get("tpi") or 0) / 1000
        k = max(1, math.ceil((a - tp / 2) / Trf))
        out = []
        while k * Trf + tp / 2 <= b:
            out.append(k * Trf + tp / 2)
            k += 1
        return out
    n = 180 if len(S["spins"]) > 8 else 360
    return list(np.linspace(a, b, n))


def scan(S, a, b, job):
    """Analytic DDRF fidelity vs tau (fixed N, Omega rescaled so theta stays constant)."""
    taus = scan_taus(S, a, b)
    res = {"taus": [], "gate": [], "tgt": [], "a": a, "b": b, "aligned": bool(S.get("zeroArea"))}
    for i, tau in enumerate(taus):
        if job.stopped():
            break
        m = build(S, dt=0.1, tau=tau, M=1)
        d = ph.ddrf_controls(m)
        r = ph.evaluate(m, d["u"], d["v"])
        res["taus"].append(tau)
        res["gate"].append(r["F"])
        res["tgt"].append(float(r["spinF"][m.tIdx]))
        if i % 10 == 0 or i == len(taus) - 1:
            job.update(progress=(i + 1) / len(taus), partial=dict(res))
    return res


def snap(S):
    """Move tau to the nearest sweet spot (zero-area: best whole-period tau' near it)."""
    tp = float(S.get("tpi") or 0) / 1000
    t1 = sweet_tau(S, 1) - tp / 2
    n = max(1, ph.js_round((float(S["tau"]) - tp / 2) / t1))
    if not S.get("zeroArea"):
        return round(n * t1 + tp / 2, 3)
    Trf = build(S).Trf
    k0 = ph.js_round(n * t1 / Trf)
    best, bt = -1.0, float(S["tau"])
    for k in range(max(1, k0 - 6), k0 + 7):
        tau = k * Trf + tp / 2
        m = build(S, dt=0.1, tau=tau, M=1)
        d = ph.ddrf_controls(m)
        F = ph.evaluate(m, d["u"], d["v"])["F"]
        if F > best:
            best, bt = F, tau
    return round(bt, 4)


def run_grape(S, g, job):
    """GRAPE from the current pulse (GRAPE if given, else the analytic DDRF pulse)."""
    m = build(S)
    d = ph.ddrf_controls(m)
    u0, v0 = (arr(g["u"]), arr(g["v"])) if g and len(g["u"]) == m.J else (d["u"], d["v"])
    opts = {"method": S["method"], "OmMax": float(ph.khz_to_rad(float(S["Omax"]))), "lam": float(S.get("lam") or 0),
            "lr": float(S["lr"]), "iters": int(S["iters"]), "scens": robust_scens(S)}
    hist = []
    t0 = time.time()

    def on_iter(F, u, v, evals):
        hist.append(float(F))
        job.update(progress=len(hist) / opts["iters"],
                   partial={"hist": list(hist), "u": u.tolist(), "v": v.tolist(), "evals": int(evals),
                            "elapsed": time.time() - t0})
        return job.stopped()

    u, v = grape.run_grape(m, u0, v0, opts, on_iter)
    return {"hist": hist, "u": np.asarray(u).tolist(), "v": np.asarray(v).tolist(), "stopped": job.stopped()}


# =============================================================================
# 6. Circuits
# =============================================================================
# The page keeps the prepared gates: {key, targets, tauA, T, Fd, Fg, d: {u, v, Oms}, g: {u, v} | None, tones}.
# Here they are rebuilt from (targets, tauA) whenever they are needed.

def gate_from_dict(S, G):
    return cc.gate_model(float(S["B"]), ms_pair(S), spins_obj(S), S, G["targets"], G["tauA"])


def gate_to_dict(key, targets, tauA, m, d, Fd, g=None, Fg=None):
    return {"key": key, "targets": targets, "tauA": tauA, "T": m.T, "Fd": Fd, "Fg": Fg,
            "d": {"u": d["u"].tolist(), "v": d["v"].tolist(), "Oms": d["Oms"]},
            "g": {"u": np.asarray(g["u"]).tolist(), "v": np.asarray(g["v"]).tolist()} if g else None,
            "tones": [{"n": t["n"], "wrf": t["wrf"], "off": t["off"],
                       "slices": [[s["t0"], s["d"]] for s in t["slices"]]} for t in m.tones]}


def circuit_run(S, C, gates, which, job):
    """Prepare (choose tau', analytic DDRF) and GRAPE-optimise the gates of one circuit."""
    B, ms, spins = float(S["B"]), ms_pair(S), spins_obj(S)
    n1, n2 = int(C["n1"]), int(C["n2"])
    names = [s["name"] for s in S["spins"]]
    gates = dict(gates or {})

    def prep(key, targets):
        if key in gates and gates[key]:
            return
        label = "Dual drive" if key == "G12" else f"CeROT on {names[targets[0]]}"
        tauA = cc.pick_tau(B, ms, spins, S, targets, float(C["tau"]),
                           progress=lambda i, n: job.update(message=f"{label}: choosing τ′ ({i + 1}/{n})…", progress=i / n),
                           stop=job.stopped)
        m = cc.gate_model(B, ms, spins, S, targets, tauA)
        d = ph.ddrf_controls(m)
        gates[key] = gate_to_dict(key, targets, tauA, m, d, ph.evaluate(m, d["u"], d["v"])["F"])
        job.update(partial={"gates": gates})

    def optimise(key, label):
        G = gates[key]
        m = gate_from_dict(S, G)
        P = G["g"] or G["d"]
        iters = max(1, int(C["iters"]))
        opts = {"method": "lbfgs", "OmMax": float(ph.khz_to_rad(float(S["Omax"]))), "lam": float(S.get("lam") or 0),
                "iters": iters, "scens": [dict(ph.NOMINAL)]}
        t0 = time.time()
        count = {"i": 0}

        def on_iter(F, u, v, evals):
            count["i"] += 1
            job.update(message=f"{label}: iteration {count['i']}/{iters} · F = {F:.5f} · {time.time() - t0:.0f} s",
                       progress=count["i"] / iters)
            return job.stopped()

        u, v = grape.run_grape(m, arr(P["u"]), arr(P["v"]), opts, on_iter)
        d = ph.ddrf_controls(m)
        gates[key] = gate_to_dict(key, G["targets"], G["tauA"], m, d, G["Fd"], {"u": u, "v": v},
                                  ph.evaluate(m, np.asarray(u), np.asarray(v))["F"])
        job.update(partial={"gates": gates})

    prep("G1", [n1])
    if which == "ind":
        prep("G2", [n2])
        if not job.stopped():
            optimise("G1", f"CeROT on {names[n1]}")
        if not job.stopped():
            optimise("G2", f"CeROT on {names[n2]}")
    else:
        prep("G12", [n1, n2])
        if not job.stopped() and not gates["G1"]["g"]:
            optimise("G1", f"CeROT on {names[n1]} (needed for C₁ROTₑ)")
        if not job.stopped():
            optimise("G12", "Dual drive")
    return {"gates": gates, "stopped": job.stopped()}


RUNS = [("seqD", "Sequential · DDRF"), ("seqG", "Sequential · GRAPE"), ("jntD", "Joint · DDRF"), ("jntG", "Joint · GRAPE")]


def gate_lambda(S, C, T):
    return cc.coherence_kept(T, int(S["N"]), float(C.get("eps") or 0), float(C.get("T2") or 0))


def blocks_of(S, G, grape_pulse, n1, n2):
    P = G["g"] if grape_pulse else G["d"]
    m = gate_from_dict(S, G)
    return cc.gate_blocks(m, arr(P["u"]), arr(P["v"]), [n1, n2])


def metrics_json(mt):
    return {"F": mt["F"], "F12": mt["F12"], "neg": mt["neg"], "purE": mt["purE"],
            "R": cplx(mt["R"]), "paulis": cc.paulis2(mt["r12"])}


def circuit_results(S, C, gates):
    """Final-state fidelity, Bell fidelity, negativity and electron purity of the four circuits."""
    n1, n2, prep = int(C["n1"]), int(C["n2"]), C["prep"]
    gates = gates or {}
    out = {"lams": {k: gate_lambda(S, C, G["T"]) for k, G in gates.items() if G}, "runs": {}}
    if n1 == n2:
        return out
    psiI = cc.ideal_state(n1, n2, math.pi / 2, prep)
    rhoI = np.outer(psiI, np.conj(psiI))
    r12I = rhoI[:4, :4] + rhoI[4:, 4:]
    out.update({"psiI": cplx(psiI), "Ri": cplx(rhoI), "pauliI": cc.paulis2(r12I)})
    cache = {}
    for rid, _ in RUNS:
        joint, gr = rid.startswith("jnt"), rid.endswith("G")
        keys = ["G12", "G1"] if joint else ["G1", "G2"]
        if any(not gates.get(k) or (gr and not gates[k]["g"]) for k in keys):
            continue
        res = {}
        for noise in (True, False):
            g = {}
            for k in keys:
                if (k, gr) not in cache:
                    cache[(k, gr)] = blocks_of(S, gates[k], gr, n1, n2)
                g[k] = {"blocks": cache[(k, gr)], "lam": gate_lambda(S, C, gates[k]["T"]) if noise else 1.0}
            rho = cc.circuit_rho(cc.circuit_ops("joint" if joint else "seq", g, prep), len(S["spins"]), n1, n2)
            res["noisy" if noise else "clean"] = metrics_json(cc.state_metrics(rho, psiI))
        T = gates["G12"]["T"] + gates["G1"]["T"] if joint else 2 * gates["G1"]["T"] + gates["G2"]["T"]
        res.update({"T": T, "nPi": (2 if joint else 3) * int(S["N"])})
        out["runs"][rid] = res
    return out


def circuit_bloch(S, C, gates, mode, want_grape):
    """Bloch evolution through the circuit, purity curves and the crosstalk budget."""
    n1, n2, prep = int(C["n1"]), int(C["n2"]), C["prep"]
    keys = ["G12", "G1"] if mode == "joint" else ["G1", "G2"]
    gates = gates or {}
    if any(not gates.get(k) for k in keys) or n1 == n2:
        return None
    use_g = want_grape and all(gates[k]["g"] for k in keys)
    NS = len(S["spins"])
    every = list(range(NS))
    gd = {}
    for k in keys:
        G = gates[k]
        m = gate_from_dict(S, G)
        P = G["g"] if use_g else G["d"]
        u, v = arr(P["u"]), arr(P["v"])
        gd[k] = {"tr": cc.gate_trajectory(m, u, v), "blocks": cc.gate_blocks(m, u, v, [n1, n2]),
                 "lam": gate_lambda(S, C, m.T), "T": m.T}
    loc_dur = 0.03 * (2 * gd["G1"]["T"] + gd["G2"]["T"] if mode == "seq" else gd["G12"]["T"] + gd["G1"]["T"])
    steps = cc.circuit_steps(mode, {k: {"tr": gd[k]["tr"], "lam": gd[k]["lam"]} for k in keys}, prep, loc_dur, False)
    tl_all = cc.circuit_timeline(steps, NS, n1, n2, every, True)   # all effects
    tl_x = cc.circuit_timeline(steps, NS, n1, n2, every, False)    # bystander crosstalk only
    tl_n = cc.circuit_timeline(steps, NS, n1, n2, [], True)        # electron noise only
    gi = {k: {"T": gd[k]["T"], "ideal": {"targets": [n1, n2] if k == "G12" else [n1 if k == "G1" else n2],
                                        "theta": math.pi / 2}} for k in keys}
    tl_i = cc.circuit_timeline(cc.circuit_steps(mode, gi, prep, loc_dur, True), NS, n1, n2, [], False)
    # crosstalk budget (no electron noise): fidelity lost when a single bystander is added to the bare system
    gc = {k: {"blocks": gd[k]["blocks"], "lam": 1.0} for k in keys}
    psiI = cc.ideal_state(n1, n2, math.pi / 2, prep)
    F_of = lambda keep: cc.state_metrics(cc.circuit_rho_masked(mode, gc, prep, NS, n1, n2, keep), psiI)["F"]
    F0, Fall = F_of([]), F_of(every)
    bud = sorted([[S["spins"][mm]["name"], max(0.0, F0 - F_of([mm]))] for mm in every if mm not in (n1, n2)],
                 key=lambda x: -x[1])
    segs = []
    for i, st in enumerate(steps):
        pts = [p for p in tl_all if p["step"] == i]
        segs.append({"label": st["label"], "t0": segs[-1]["t1"] if segs else 0.0, "t1": pts[-1]["t"], "kind": st["kind"]})
    slim = lambda tl: [{"t": p["t"], "step": p["step"], "e": p["e"], "n1": p["n1"], "n2": p["n2"], "purity": p["purity"]} for p in tl]
    return {"tlAll": slim(tl_all), "tlX": slim(tl_x), "tlN": slim(tl_n), "tlI": slim(tl_i), "bud": bud,
            "F0": F0, "Fall": Fall, "segs": segs, "grape": use_g, "n1": n1, "n2": n2}


def gate_view(S, C, gates, key, want_grape):
    """Conditional trajectories of n1 and n2 during one circuit gate, each in the frame of its own resonance."""
    G = (gates or {}).get(key)
    if not G:
        return None
    m = gate_from_dict(S, G)
    use_g = want_grape and G["g"]
    P = G["g"] if use_g else G["d"]
    u, v = arr(P["u"]), arr(P["v"])
    out = {"T": m.T}
    for name, n in (("T1", int(C["n1"])), ("T2", int(C["n2"]))):
        w = m.freqs[n][m.eStar]["w"]
        out[name] = ph.trajectory(m, n, u, v, 500, {"wrf": abs(w), "sgn": 1.0 if w >= 0 else -1.0})
    return out
