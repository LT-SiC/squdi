"""Transition-selective single-qubit pulses for a small, explicit spin register.

Frequencies supplied by the UI are in kHz, times are in microseconds, and
Hamiltonians use angular frequency in rad/us. The secular hyperfine model is
shared with the DDRF workbench; electron driving uses a rotating-wave
approximation. Nuclear driving is integrated in the laboratory frame.
"""

import copy
import itertools
import math

import numpy as np
from scipy.linalg import expm
from scipy.optimize import minimize

if __package__:
    from . import physics, presets
else:
    import physics
    import presets


MAX_DIMENSION = 32
MAX_STEPS = 3000
TWOPI = 2 * math.pi


class OptimizationStopped(Exception):
    pass


def _finite(value, name, minimum=None):
    value = float(value)
    if not math.isfinite(value) or (minimum is not None and value < minimum):
        raise ValueError(f"{name} must be finite and at least {minimum}.")
    return value


def _integer(value, name, minimum, maximum):
    number = _finite(value, name, minimum)
    if not number.is_integer() or number > maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}.")
    return int(number)


def _kron(operators):
    result = np.array([[1.0]], dtype=complex)
    for operator in operators:
        result = np.kron(result, operator)
    return result


def _spin_operators(spin):
    levels = np.arange(spin, -spin - 1, -1)
    z = np.diag(levels).astype(complex)
    plus = np.zeros((len(levels), len(levels)), complex)
    for i, m in enumerate(levels[1:], 1):
        plus[i - 1, i] = math.sqrt(spin * (spin + 1) - m * (m + 1))
    return levels, (plus + plus.conj().T) / 2, (plus - plus.conj().T) / (2j), z


def _nuclear_basis(h):
    """Order eigenstates by their overlap with the z-up and z-down states."""
    _, vectors = np.linalg.eigh(h)
    if abs(vectors[0, 0]) < abs(vectors[0, 1]):
        vectors = vectors[:, ::-1]
    for i in range(2):
        pivot = np.argmax(abs(vectors[:, i]))
        vectors[:, i] *= np.exp(-1j * np.angle(vectors[pivot, i]))
    return vectors


def _step(h, dt, controls=None):
    values, vectors = np.linalg.eigh(h)
    phases = np.exp(-1j * dt * values)
    inverse = vectors.conj().T
    propagator = (vectors * phases) @ inverse
    if controls is None:
        return propagator
    left, right = values[:, None], values[None, :]
    divided = (-1j * dt * np.exp(-0.5j * dt * (left + right)) *
               np.sinc(dt * (left - right) / (2 * math.pi)))
    derivatives = [vectors @ (divided * (inverse @ control @ vectors)) @ inverse for control in controls]
    return propagator, derivatives


def preset(key):
    if key not in presets.PRESETS:
        raise ValueError("Unknown platform preset.")
    value = copy.deepcopy(presets.PRESETS[key])
    value["preset"] = key
    return value


class Model:
    def __init__(self, settings):
        self.settings = settings
        self.cancel = None
        key = settings["preset"]
        if key not in presets.PRESETS:
            raise ValueError("Unknown platform preset.")
        self.spin = 1.0 if key in ("nv", "nvc") else 1.5
        self.levels, sx, sy, sz = _spin_operators(self.spin)
        self.B = _finite(settings["B"], "Magnetic field", 0)
        self.D = _finite(settings["D"], "Zero-field splitting")
        try:
            ms = [float(x) for x in settings["ms"].split(",")]
            self.e0, self.e1 = [list(self.levels).index(x) for x in ms]
        except (ValueError, AttributeError):
            raise ValueError("Select two electron levels belonging to this platform.")
        if abs(ms[0] - ms[1]) != 1:
            raise ValueError("The electron transition must connect adjacent levels.")
        self.ms = ms
        self.spins = settings["spins"]
        if not isinstance(self.spins, list):
            raise ValueError("Spins must be a list.")
        self.dimension = len(self.levels) * 2 ** len(self.spins)
        if self.dimension > MAX_DIMENSION:
            raise ValueError(f"Selected register has dimension {self.dimension}; the limit is {MAX_DIMENSION}.")
        for s in self.spins:
            if s["iso"] not in presets.ISOTOPES:
                raise ValueError("Unknown nuclear isotope.")
            _finite(s["Apar"], "A parallel")
            _finite(s["Aperp"], "A perpendicular")

        self.target = settings["target"]
        if self.target != "electron":
            self.target = _integer(self.target, "Target spin", 0, len(self.spins) - 1)
        self.branch = _integer(settings["branch"], "Electron branch", 0, 1)
        self.condition = settings.get("condition", "none")
        self.condition_index = None
        if self.condition != "none":
            self.condition_index = _integer(self.condition, "Condition spin", 0, len(self.spins) - 1)
            if self.target == self.condition_index:
                raise ValueError("The target spin cannot also be the conditioning spin.")
        self.condition_state = _integer(settings.get("conditionState", 0), "Condition state", 0, 1)
        self.theta = math.radians(_finite(settings["theta"], "Rotation angle", 0.001))
        if self.theta > math.pi + 1e-12:
            raise ValueError("Rotation angle cannot exceed 180 degrees.")
        self.M = _integer(settings["M"], "Slices", 1, 64)
        self.dt = _finite(settings["dt"], "Fine step", 0.001) / 1000
        self.omega_max = float(physics.khz_to_rad(_finite(settings["Omax"], "Maximum Rabi frequency", 0.001)))
        self.amp_pct = _finite(settings["ampPct"], "Amplitude uncertainty", 0)
        if self.amp_pct >= 100:
            raise ValueError("Amplitude uncertainty must be below 100%.")
        self.detuning = float(physics.khz_to_rad(_finite(settings["detK"], "Detuning uncertainty", 0)))
        self.lam = _finite(settings.get("lam", 0), "Bystander priority", 0)

        identity = np.eye(2, dtype=complex)
        ix = np.array([[0, 1], [1, 0]], dtype=complex) / 2
        iz = np.diag([0.5, -0.5]).astype(complex)
        unit = np.eye(len(self.levels), dtype=complex)
        self.Sz = _kron([sz] + [identity] * len(self.spins))
        self.Sx = _kron([sx] + [identity] * len(self.spins))
        self.Sy = _kron([sy] + [identity] * len(self.spins))
        nuclear_x, nuclear_z = [], []
        for i in range(len(self.spins)):
            nuclear_x.append(_kron([unit] + [ix if j == i else identity for j in range(len(self.spins))]))
            nuclear_z.append(_kron([unit] + [iz if j == i else identity for j in range(len(self.spins))]))
        convert = lambda x: float(physics.khz_to_rad(x))
        # D is in MHz; the platform electron Zeeman coefficient is in kHz/mT.
        electron = convert(self.D * 1000) * (self.Sz @ self.Sz) + convert(presets.GAMMA_E * self.B) * self.Sz
        nuclear = np.zeros_like(electron)
        for i, s in enumerate(self.spins):
            nuclear += convert(presets.ISOTOPES[s["iso"]] * self.B) * nuclear_z[i]
            nuclear += convert(float(s["Apar"])) * (self.Sz @ nuclear_z[i])
            nuclear += convert(float(s["Aperp"])) * (self.Sz @ nuclear_x[i])

        # These product eigenvectors are exact for the workbench's secular,
        # noninteracting-nuclei drift Hamiltonian.
        self.bases = []
        for m in self.levels:
            basis = []
            for s in self.spins:
                h = ((presets.ISOTOPES[s["iso"]] * self.B + m * float(s["Apar"])) * iz
                     + m * float(s["Aperp"]) * ix)
                basis.append(_nuclear_basis(h))
            self.bases.append(basis)

        def ket(e, states):
            evec = np.eye(len(self.levels), dtype=complex)[:, e]
            return _kron([evec.reshape(-1, 1)] +
                         [self.bases[e][j][:, state].reshape(-1, 1)
                          for j, state in enumerate(states)]).ravel()

        pairs = []
        chosen_e = (self.e0, self.e1)[self.branch]
        for states in itertools.product((0, 1), repeat=len(self.spins)):
            if self.condition_index is not None and states[self.condition_index] != self.condition_state:
                continue
            if self.target == "electron":
                pairs.append((ket(self.e0, states), ket(self.e1, states)))
            elif states[self.target] == 0:
                other = list(states)
                other[self.target] = 1
                pairs.append((ket(chosen_e, states), ket(chosen_e, other)))
        if not pairs:
            raise ValueError("No transition matches the selected target and conditioning state.")

        bare = electron + nuclear
        differences = [float(np.real(np.vdot(b, bare @ b) - np.vdot(a, bare @ a))) for a, b in pairs]
        if self.target == "electron":
            dm = ms[1] - ms[0]
            self.carrier = float(np.mean(differences)) / dm
            self.H0 = bare - self.carrier * self.Sz
            matrix_element = abs(sx[self.e0, self.e1])
            self.Hu = self.Sx / (2 * matrix_element)
            self.Hv = self.Sy / (2 * matrix_element)
            self.det_operator = self.Sz
            self.carrier_khz = float(physics.rad_to_khz(abs(self.carrier)))
            self.reference_coupling = float(np.mean([abs(np.vdot(a, 2 * self.Hu @ b)) for a, b in pairs]))
        else:
            self.carrier = abs(float(np.mean(differences)))
            # Electron energies commute with nuclear drives and are removed exactly.
            self.H0 = nuclear
            self.Hu = 2 * sum(nuclear_x)
            self.Hv = None
            self.det_operator = sum(nuclear_z)
            self.carrier_khz = float(physics.rad_to_khz(self.carrier))
            self.reference_coupling = float(np.mean([abs(np.vdot(a, self.Hu @ b)) for a, b in pairs]))
        if abs(self.carrier) < 1e-12:
            raise ValueError("The selected transition has a zero carrier frequency.")
        if self.reference_coupling < 1e-9:
            raise ValueError("The selected transition has no usable drive coupling.")
        generator = np.zeros_like(self.H0)
        for a, b in pairs:
            generator += np.outer(a, b.conj()) + np.outer(b, a.conj())
        self.target_gate = expm(-0.5j * self.theta * generator)
        self.dimensions = [len(self.levels)] + [2] * len(self.spins)
        target_axis = 0 if self.target == "electron" else self.target + 1
        self.bystanders = [i for i in range(len(self.dimensions)) if i != target_axis]

    def timing(self, requested):
        duration = _finite(requested, "Duration", 1e-9)
        if self.settings.get("zeroArea"):
            period = TWOPI / abs(self.carrier)
            periods = max(1, math.ceil(duration / (self.M * period) - 1e-12))
            duration = periods * self.M * period
        per_slice = duration / self.M
        # A midpoint-integrated RF carrier must not alias, even if the user
        # specifies a fine step longer than one carrier period.
        max_step = min(self.dt, TWOPI / (16 * abs(self.carrier)))
        steps = 1 if self.target == "electron" else max(1, math.ceil(per_slice / max_step))
        if self.M * steps > MAX_STEPS:
            raise ValueError(f"Pulse requires more than {MAX_STEPS} integration steps; reduce duration or slices, "
                             "or increase the maximum fine step.")
        return duration, per_slice / steps, steps

    def scenarios(self):
        amps = [1.0] if not self.amp_pct else [1.0, 1 - self.amp_pct / 100, 1 + self.amp_pct / 100]
        dets = [0.0] if not self.detuning else [0.0, -self.detuning, self.detuning]
        return list(itertools.product(amps, dets))

    def evaluate(self, duration, u, v, amp=1.0, detuning=0.0, gradient=False):
        duration, dt, steps = self.timing(duration)
        u, v = np.asarray(u, dtype=float), np.asarray(v, dtype=float)
        if u.shape != (self.M,) or v.shape != (self.M,) or not np.isfinite(u).all() or not np.isfinite(v).all():
            raise ValueError("Pulse controls do not match the selected slices.")
        if np.any(np.hypot(u, v) > self.omega_max * (1 + 1e-10)):
            raise ValueError("Pulse exceeds maximum Rabi frequency.")
        reference = expm(-1j * self.H0 * duration) @ self.target_gate
        forwards = [np.eye(self.dimension, dtype=complex)]
        derivatives = []
        for j in range(self.M):
            for step in range(steps):
                if self.cancel is not None and self.cancel():
                    raise OptimizationStopped()
                t = (j * steps + step + 0.5) * dt
                if self.target == "electron":
                    hu, hv = self.Hu, self.Hv
                else:
                    hu = self.Hu * math.cos(self.carrier * t)
                    hv = -self.Hu * math.sin(self.carrier * t)
                h = self.H0 + detuning * self.det_operator + amp * (u[j] * hu + v[j] * hv)
                if gradient:
                    p, (du, dv) = _step(h, dt, (amp * hu, amp * hv))
                    derivatives.append((j, p, du, dv))
                else:
                    p = _step(h, dt)
                forwards.append(p @ forwards[-1])
        overlap = np.trace(reference.conj().T @ forwards[-1])
        fidelity = float(abs(overlap / self.dimension) ** 2)
        if not gradient:
            return fidelity
        residual = reference.conj().T @ forwards[-1]
        objective = math.log(max(fidelity, 1e-300))
        costate = overlap * np.eye(self.dimension) / (max(fidelity, 1e-300) * self.dimension ** 2)
        if self.lam:
            n = len(self.dimensions)
            for axis in self.bystanders:
                # Trace the bystander out of the residual gate to obtain the
                # entanglement fidelity of its reduced channel.
                rest = [i for i in range(n) if i != axis]
                order = [axis] + rest + [axis + n] + [i + n for i in rest]
                inverse = np.argsort(order)
                size = self.dimensions[axis]
                other = self.dimension // size
                block = residual.reshape(self.dimensions * 2).transpose(order).reshape(size, other, size, other)
                partial = np.trace(block, axis1=0, axis2=2)
                denom = size * size * other
                bystander_f = float(np.sum(abs(partial) ** 2) / denom)
                objective += self.lam * math.log(max(bystander_f, 1e-300))
                adjoint = np.einsum("ab,cd->acbd", np.eye(size), partial)
                adjoint = adjoint.reshape([size] + [self.dimensions[i] for i in rest] +
                                          [size] + [self.dimensions[i] for i in rest])
                costate += self.lam * adjoint.transpose(inverse).reshape(residual.shape) / (
                    denom * max(bystander_f, 1e-300))
        gu = np.zeros(self.M)
        gv = np.zeros(self.M)
        suffix = costate.conj().T @ reference.conj().T
        for index in range(len(derivatives) - 1, -1, -1):
            j, p, du, dv = derivatives[index]
            gu[j] += 2 * np.real(np.trace(suffix @ du @ forwards[index]))
            gv[j] += 2 * np.real(np.trace(suffix @ dv @ forwards[index]))
            suffix = suffix @ p
        return fidelity, objective, gu, gv

    def ensemble(self, duration, u, v, gradient=False):
        results = [self.evaluate(duration, u, v, a, d, gradient) for a, d in self.scenarios()]
        if gradient:
            return (float(np.mean([r[0] for r in results])),
                    float(np.mean([r[1] for r in results])),
                    np.mean([r[2] for r in results], axis=0),
                    np.mean([r[3] for r in results], axis=0))
        return float(np.mean(results)), float(np.min(results))

    def rectangular(self, duration):
        duration, _, _ = self.timing(duration)
        amplitude = self.theta / (duration * self.reference_coupling)
        return np.full(self.M, min(amplitude, self.omega_max)), np.zeros(self.M)


def report(model, duration, u, v):
    duration, _, _ = model.timing(duration)
    mean, worst = model.ensemble(duration, u, v)
    return {"duration": duration, "u": np.asarray(u).tolist(), "v": np.asarray(v).tolist(),
            "nominal": model.evaluate(duration, u, v), "ensemble": mean, "worst": worst,
            "peak_khz": float(physics.rad_to_khz(np.max(np.hypot(u, v))))}


def preview(settings):
    model = Model(settings)
    duration = _finite(settings["duration"], "Duration", 1e-9)
    u, v = model.rectangular(duration)
    return {"plain": report(model, duration, u, v), "carrier_khz": model.carrier_khz,
            "dimension": model.dimension, "coupling": model.reference_coupling}


def optimize(settings, job):
    try:
        return _optimize(settings, job)
    except OptimizationStopped:
        return {"stopped": True, "cancelled": True}


def _optimize(settings, job):
    model = Model(settings)
    model.cancel = job.stopped
    minimum = _finite(settings["minDuration"], "Minimum duration", 1e-9)
    maximum = _finite(settings["maxDuration"], "Maximum duration", minimum)
    count = _integer(settings["durationSteps"], "Duration candidates", 1, 30)
    iterations = _integer(settings["iters"], "Iterations", 1, 1000)
    target_fidelity = _finite(settings["fidelityTarget"], "Fidelity target", 0)
    if target_fidelity > 1:
        raise ValueError("Fidelity target cannot exceed one.")
    method = settings["method"]
    if method not in ("lbfgs", "adam"):
        raise ValueError("Unknown optimizer.")
    focus = settings["focus"]
    if focus not in ("shortest", "fidelity"):
        raise ValueError("Unknown duration objective.")
    lr = _finite(settings["lr"], "Adam step size", 0.000001)
    candidates = []
    seen = set()
    for requested in np.linspace(minimum, maximum, count):
        duration, _, _ = model.timing(requested)
        if duration > maximum + 1e-12 or duration in seen:
            continue
        seen.add(duration)
        u0, v0 = model.rectangular(duration)
        candidates.append((duration, u0, v0))
    if not candidates:
        raise ValueError("No feasible duration in the search range; increase the maximum duration.")
    best = None
    history = []
    for index, (duration, u0, v0) in enumerate(candidates):
        if job.stopped():
            break
        # An unconstrained disk map matches the DDRF L-BFGS amplitude constraint.
        ratio = np.minimum(np.hypot(u0, v0) / model.omega_max, 0.995)
        x = np.empty(2 * model.M)
        x[0::2] = ratio / np.sqrt(1 - ratio * ratio)
        x[1::2] = 0

        def unpack(x):
            a, b = x[0::2], x[1::2]
            q = np.sqrt(1 + a * a + b * b)
            return model.omega_max * a / q, model.omega_max * b / q

        def objective(x):
            u, v = unpack(x)
            _, objective_value, gu, gv = model.ensemble(duration, u, v, gradient=True)
            a, b = x[0::2], x[1::2]
            q3 = (1 + a * a + b * b) ** 1.5
            g = np.empty_like(x)
            g[0::2] = model.omega_max * (gu * (1 + b * b) - gv * a * b) / q3
            g[1::2] = model.omega_max * (gv * (1 + a * a) - gu * a * b) / q3
            return -objective_value, -g

        iteration = [0]
        def update(x):
            iteration[0] += 1
            u, v = unpack(x)
            f, _ = model.ensemble(duration, u, v)
            history.append(f)
            job.update(progress=(index + iteration[0] / iterations) / len(candidates),
                       message=f"Duration {index + 1}/{len(candidates)}, iteration {iteration[0]}",
                       partial={"history": list(history)})
            return job.stopped()

        if method == "lbfgs":
            def callback(x):
                if update(x):
                    raise StopIteration
            result = minimize(objective, x, jac=True, method="L-BFGS-B", callback=callback,
                              options={"maxiter": iterations, "maxfun": 50 * iterations + 50})
            if not result.success and result.status not in (1, 99):
                raise RuntimeError(f"GRAPE optimization failed: {result.message}")
            x = result.x
        else:
            first = np.zeros_like(x)
            second = np.zeros_like(x)
            for it in range(1, iterations + 1):
                _, g = objective(x)
                first = 0.9 * first + 0.1 * g
                second = 0.999 * second + 0.001 * g * g
                x -= lr * (first / (1 - 0.9 ** it)) / (np.sqrt(second / (1 - 0.999 ** it)) + 1e-8)
                if update(x):
                    break
        u, v = unpack(x)
        optimized = report(model, duration, u, v)
        plain = report(model, duration, u0, v0)
        # Compare the same objective used by the optimiser, not just its
        # displayed unweighted fidelity.
        _, plain_objective, _, _ = model.ensemble(duration, u0, v0, gradient=True)
        _, optimized_objective, _, _ = model.ensemble(duration, u, v, gradient=True)
        if plain_objective > optimized_objective:
            optimized = copy.deepcopy(plain)
        entry = {"plain": plain, "optimized": optimized}
        if best is None or optimized["ensemble"] > best["optimized"]["ensemble"]:
            best = entry
        if focus == "shortest" and optimized["ensemble"] >= target_fidelity:
            best = entry
            break
    if best is None:
        raise OptimizationStopped()
    best.update({"history": history, "carrier_khz": model.carrier_khz, "dimension": model.dimension,
                 "target_met": best["optimized"]["ensemble"] >= target_fidelity,
                 "stopped": job.stopped(), "tested": index + 1})
    return best
