"""
grape.py -- GRAPE (GRadient Ascent Pulse Engineering) inside the DDRF skeleton.

Idea
----
Keep the electron pi-pulse times of DDRF fixed, so the electron stays decoupled.
Let the optimiser shape the RF inside every DD window: the controls are the two
RF quadratures (u_j, v_j) of every slice j (M slices per window). The carrier
frequency stays at f_rf; shaped I/Q moves spectral weight away from bystanders.

Sections
--------
 1. Objective        J = log F + lam * sum_bystanders log F_n
 2. Exact gradient   one forward pass with the prefix propagators F_i
 3. Robustness       average J over an ensemble (RF amplitude +-%, detuning +-kHz)
 4. Amplitude limit  smooth map that keeps every slice inside the Omega_max disk
 5. L-BFGS           quasi-Newton optimiser (scipy), the default
 6. Adam             first-order optimiser, kept for comparison
 7. run_grape        drives either optimiser and reports every iteration
"""

import math
import numpy as np
from scipy.optimize import minimize

if __package__:
    from . import physics as ph
else:
    import physics as ph


# =============================================================================
# 1. Objective
# =============================================================================
# From physics.evaluate():
#     t_b^n = tr(W_b^dag U_b^(n))     f_b^n = |t_b^n| / 2
#     P_b = prod_n f_b^n,   S = P_0 + P_1,   F = (S/2)^2,   F_n = ((f_0^n + f_1^n)/2)^2
#
#     J = log F + lam * sum_{n in bystanders} log F_n
#
# lam = 0 is the plain gate fidelity. lam > 0 moves error from bystanders to the
# target ("bystander priority"). Chain rule for the derivatives:
#
#     dJ = sum_{n,b} c_b^n * df_b^n ,    df_b^n = sign(t_b^n)/2 * dt_b^n
#     c_b^n = (2/S) P_b / f_b^n  +  [n bystander] * lam * 2 / (f_0^n + f_1^n)
#
# so everything reduces to dt_b^n / du_j, computed in section 2.

def chain_rule_weights(r, lam):
    """w_b^n = c_b^n * sign(t_b^n) / 2, so that dJ = sum_{n,b} w_b^n dt_b^n."""
    f, P, S, t, byst = r["f"], r["P"], r["S"], r["t"], r["byst"]
    c = (2.0 / max(S, 1e-300)) * P[None, :] / np.maximum(f, 1e-12)
    if lam:
        c = c + np.where(byst[:, None], lam * 2.0 / np.maximum(f[:, :1] + f[:, 1:], 1e-12), 0.0)
    return c * np.sign(t) / 2.0


# =============================================================================
# 2. Exact gradient
# =============================================================================
# U = P_{L-1} ... P_i ... P_0. Only step i depends on h_x(t_i). With
#     F_i = P_i ... P_0          (prefix product, physics.cumulative_products)
#     M   = W^dag U
# we get
#     dt/dh_i = tr( W^dag  (U F_i^dag)  dP_i P_i^-1  F_i )
#             = tr( X_i  dP_i P_i^-1 ),        X_i = F_i M F_i^dag .
#
# The step is a rotation by phi = h dt about n = (hx, 0, hz)/h. Its exact derivative
# with respect to h_x is
#     dP_i/dh_x = -i (dt/2) (k . sigma) P_i
#     k = ( nx^2 + sinc(phi) (1 - nx^2),   (1 - cos phi)/phi * nz,   nx nz (1 - sinc(phi)) )
# (k is x-hat averaged over the rotation during the step; for small steps k -> x-hat
#  and this becomes the usual first-order GRAPE formula -i dt/2 sigma_x).
#
# Writing X = [[xa, -xb*], [xb, xa*]] the trace gives the real number
#     dt/dh_i = dt_i * ( kx Im(xb) - ky Re(xb) + kz Im(xa) ).
#
# Finally h_x(t) = hx_e + A * 2 (u_j cos(w t) - v_j sin(w t)) in slice j, so
#     dh_i/du_j = 2 A cos(w t_i),   dh_i/dv_j = -2 A sin(w t_i)
# and the gradient of slice j is the sum over its fine steps.
#
# The virtual-Z frame alpha is treated as fixed: it maximises |t_0| + |t_1|, so to
# first order its own change does not change the objective.

def gradient_from_prefix(m, r, w, scen):
    """dJ/du_j and dJ/dv_j given the evaluation r (with prefix) and chain-rule weights w (n_spins, 2)."""
    Fa, Fb = r["prefix"]                    # (n_spins, 2, L)
    Ma, Mb = r["Ma"][..., None], r["Mb"][..., None]
    Xa, Xb = ph.su2_mul(ph.su2_mul((Fa, Fb), (Ma, Mb)), ph.su2_dag((Fa, Fb)))

    p = r["parts"]
    h, phi = p["h"], 2.0 * p["ang"]
    hpos = h > 0
    hsafe = np.where(hpos, h, 1.0)
    nx = np.where(hpos, p["hx"] / hsafe, 1.0)
    nz = np.where(hpos, p["hz"] / hsafe, 0.0)
    big = phi > 1e-9
    psafe = np.where(big, phi, 1.0)
    sinc = np.where(big, np.sin(psafe) / psafe, 1.0)
    cq = np.where(big, (1.0 - np.cos(psafe)) / psafe, 0.0)
    kx = nx * nx + sinc * (1.0 - nx * nx)
    ky = cq * nz
    kz = nx * nz * (1.0 - sinc)

    dt_dh = m.dt * (kx * Xb.imag - ky * Xb.real + kz * Xa.imag)     # (n_spins, 2, L)
    g = scen["amp"] * np.einsum("nb,nbl->l", w, dt_dh)              # dJ/dh_x(t_i), summed over spins and branches

    gu = np.zeros(m.J)
    gv = np.zeros(m.J)
    for c in range(len(m.tones)):
        j = m.sl[c]
        on = j >= 0
        gu += np.bincount(j[on], weights=(2.0 * g * m.cs[c])[on], minlength=m.J)
        gv += np.bincount(j[on], weights=(-2.0 * g * m.sn[c])[on], minlength=m.J)
    return gu, gv


# =============================================================================
# 3. Robustness ensemble
# =============================================================================

def ensemble_objective(m, u, v, scens, lam=0.0, want_grad=True):
    """Average F, J and gradient over the scenarios (physics.scenarios)."""
    wgt = 1.0 / len(scens)
    F = J = 0.0
    gu = np.zeros(m.J)
    gv = np.zeros(m.J)
    for scen in scens:
        r = ph.evaluate(m, u, v, scen, lam=lam, keep_prefix=want_grad)
        F += wgt * r["F"]
        J += wgt * r["J"]
        if want_grad:
            a, b = gradient_from_prefix(m, r, chain_rule_weights(r, lam), scen)
            gu += wgt * a
            gv += wgt * b
    return F, J, gu, gv


# =============================================================================
# 4. Amplitude limit
# =============================================================================
# The optimiser works on unconstrained variables (x, y) per slice, mapped into
# the disk of radius Omega_max:
#
#     (u, v) = Omega_max * (x, y) / sqrt(1 + x^2 + y^2)
#
# so every slice always respects |RF| < Omega_max and L-BFGS needs no constraints.

def disk_to_uv(x, Om):
    a, b = x[0::2], x[1::2]
    q = np.sqrt(1.0 + a * a + b * b)
    return Om * a / q, Om * b / q


def uv_to_disk(u, v, Om):
    a, b = u / Om, v / Om
    r = np.hypot(a, b)
    scale = np.where(r > 0.995, 0.995 / np.maximum(r, 1e-300), 1.0)
    a, b = a * scale, b * scale
    s = 1.0 / np.sqrt(1.0 - (a * a + b * b))
    x = np.empty(2 * len(u))
    x[0::2], x[1::2] = a * s, b * s
    return x


def disk_gradient(x, gu, gv, Om):
    """Chain rule from d/d(u, v) to d/d(x, y)."""
    a, b = x[0::2], x[1::2]
    q = np.sqrt(1.0 + a * a + b * b)
    q3 = q ** 3
    du_da, du_db = Om * (1 + b * b) / q3, -Om * a * b / q3
    dv_da, dv_db = du_db, Om * (1 + a * a) / q3
    g = np.empty_like(x)
    g[0::2] = gu * du_da + gv * dv_da
    g[1::2] = gu * du_db + gv * dv_db
    return g


# =============================================================================
# 5. L-BFGS
# =============================================================================

class Stop(Exception):
    pass


def run_lbfgs(m, u0, v0, opts, on_iter):
    """Minimise -J with scipy's L-BFGS-B (memory 12) on the disk variables."""
    Om, lam = opts["OmMax"], opts.get("lam", 0.0)
    scens = opts["scens"]
    x0 = uv_to_disk(np.asarray(u0, float), np.asarray(v0, float), Om)
    seen = {}  # F of every evaluated point, to report the ensemble F of each iterate
    counter = {"evals": 0}

    def fun(x):
        u, v = disk_to_uv(x, Om)
        F, J, gu, gv = ensemble_objective(m, u, v, scens, lam)
        counter["evals"] += 1
        seen[x.tobytes()] = F
        return -J, -disk_gradient(x, gu, gv, Om)

    def callback(intermediate_result):
        x = intermediate_result.x
        F = seen.get(x.tobytes())
        if F is None:
            F = ensemble_objective(m, *disk_to_uv(x, Om), scens, lam, want_grad=False)[0]
        u, v = disk_to_uv(x, Om)
        if on_iter(F, u, v, counter["evals"]):
            raise StopIteration

    res = minimize(fun, x0, jac=True, method="L-BFGS-B", callback=callback,
                   options={"maxiter": opts["iters"], "maxcor": 12, "maxfun": 50 * opts["iters"] + 50,
                            "ftol": 1e-15, "gtol": 1e-12})
    if not res.success and res.status not in (1, 99):
        raise RuntimeError(f"GRAPE optimization failed: {res.message}")
    return disk_to_uv(res.x, Om)


# =============================================================================
# 6. Adam
# =============================================================================

def run_adam(m, u0, v0, opts, on_iter):
    """Adam ascent on J with a fixed step size; slices are clipped back into the Omega_max disk."""
    Om, lam, lr = opts["OmMax"], opts.get("lam", 0.0), opts["lr"]
    scens = opts["scens"]
    u = np.array(u0, float)
    v = np.array(v0, float)
    b1, b2 = 0.9, 0.999
    mu, mv, su, sv = (np.zeros(m.J) for _ in range(4))

    def clip():
        r = np.hypot(u, v)
        scale = np.where(r > Om, Om / np.maximum(r, 1e-300), 1.0)
        u[:] *= scale
        v[:] *= scale

    clip()
    for it in range(1, opts["iters"] + 1):
        F, J, gu, gv = ensemble_objective(m, u, v, scens, lam)
        gx, gy = gu * Om, gv * Om  # gradient w.r.t. normalised controls u/Om
        mu[:] = b1 * mu + (1 - b1) * gx
        su[:] = b2 * su + (1 - b2) * gx * gx
        mv[:] = b1 * mv + (1 - b1) * gy
        sv[:] = b2 * sv + (1 - b2) * gy * gy
        c1, c2 = 1 - b1 ** it, 1 - b2 ** it
        u += Om * lr * (mu / c1) / (np.sqrt(su / c2) + 1e-12)
        v += Om * lr * (mv / c1) / (np.sqrt(sv / c2) + 1e-12)  # same as the original page
        clip()
        if on_iter(F, u.copy(), v.copy(), it):
            break
    return u, v


# =============================================================================
# 7. run_grape
# =============================================================================

def run_grape(m, u0, v0, opts, on_iter=lambda F, u, v, evals: False):
    """
    opts: {method: 'lbfgs' | 'adam', OmMax [rad/us], lam, lr, iters, scens}
    on_iter(F_ensemble, u, v, evaluations) is called after every iteration; return True to stop.
    Returns the final (u, v).
    """
    if opts.get("method") == "adam":
        return run_adam(m, u0, v0, opts, on_iter)
    return run_lbfgs(m, u0, v0, opts, on_iter)


def check_gradient(m, u, v, lam=0.0, eps=1e-6, n_checks=5, seed=0):
    """Compare the analytic gradient with central finite differences (for testing)."""
    scens = [dict(ph.NOMINAL)]
    _, _, gu, _ = ensemble_objective(m, u, v, scens, lam)
    rng = np.random.default_rng(seed)
    rows = []
    for j in rng.choice(m.J, size=min(n_checks, m.J), replace=False):
        up, um = u.copy(), u.copy()
        up[j] += eps
        um[j] -= eps
        Jp = ensemble_objective(m, up, v, scens, lam, want_grad=False)[1]
        Jm = ensemble_objective(m, um, v, scens, lam, want_grad=False)[1]
        rows.append((int(j), gu[j], (Jp - Jm) / (2 * eps)))
    return rows
