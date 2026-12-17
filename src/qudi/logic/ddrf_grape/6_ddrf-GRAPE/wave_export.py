"""Export single-tone GRAPE controls in the MCAS WaveFile format."""

import json
import math
import re
from pathlib import Path

import numpy as np

if __package__:
    from . import workbench as wb
    from . import single_qubit
else:
    import workbench as wb
    import single_qubit


SAMPLES_PER_US = 12000


def _sample_index(time_us):
    samples = time_us * SAMPLES_PER_US
    rounded = round(samples)
    if not math.isclose(samples, rounded, rel_tol=0, abs_tol=1e-6):
        raise ValueError(
            "A pulse boundary is not aligned to the 12 GHz AWG sample grid. "
            "Adjust pulse timing or slices; zero-area timing may not "
            "be exactly representable."
        )
    return rounded


def wave_data(settings, pulse):
    """Return duration [us], Rabi [MHz], phase [rad], detuning [MHz]."""
    if not isinstance(pulse, dict) or "u" not in pulse or "v" not in pulse:
        raise ValueError("Run GRAPE before exporting a pulse.")
    if sum(s.get("role") == "target" for s in settings["spins"]) != 1:
        raise ValueError("Exactly one target spin is required.")
    n = int(settings["N"])
    tau = float(settings["tau"])
    tpi = float(settings.get("tpi", 0)) / 1000
    if (n < 2 or n % 2 or n != float(settings["N"]) or int(settings["M"]) < 1
            or int(settings["M"]) != float(settings["M"])
            or not math.isfinite(tau) or not math.isfinite(tpi) or tpi < 0 or tau <= tpi / 2):
        raise ValueError("Use an even N, positive slice count, and tau greater than half the pi-pulse duration.")
    model = wb.build(settings)
    u = np.asarray(pulse["u"], dtype=float)
    v = np.asarray(pulse["v"], dtype=float)
    if u.shape != (model.J,) or v.shape != (model.J,):
        raise ValueError("Pulse controls do not match the current DDRF settings.")
    if not np.isfinite(u).all() or not np.isfinite(v).all():
        raise ValueError("Pulse controls must be finite.")
    projection = abs(math.cos(model.freqs[model.tIdx][model.eStar]["tilt"]))
    if not math.isfinite(projection) or projection <= 1e-12:
        raise ValueError("The target transition has no usable transverse RF coupling.")
    rows = []
    current = 0
    for j, slice_ in enumerate(model.slices):
        start = _sample_index(slice_["t0"])
        end = _sample_index(slice_["t0"] + slice_["d"])
        if start < current or end <= start:
            raise ValueError("RF slices overlap or have invalid duration.")
        if start > current:
            rows.append([(start - current) / SAMPLES_PER_US, 0.0, 0.0, 0.0])
        # MCAS synthesizes sin(wt+phase), while the model uses cos(wt+phi).
        phase = math.atan2(v[j], u[j]) + math.pi / 2
        rows.append([(end - start) / SAMPLES_PER_US,
                     math.hypot(u[j], v[j]) * projection / (2 * math.pi), phase, 0.0])
        current = end
    end = _sample_index(model.T)
    if current > end:
        raise ValueError("RF pulse extends beyond the DDRF gate.")
    if current < end:
        rows.append([(end - current) / SAMPLES_PER_US, 0.0, 0.0, 0.0])
    result = wb.ph.evaluate(model, u, v)
    metadata = {
        "format": "ddrf-grape-mcas-v1",
        "carrier_mhz": model.wrf / (2 * math.pi),
        "target_rf_projection": projection,
        "calibration_reference": "target resonant electron branch",
        "electron_pi_centres_us": [w["t0"] for w in model.wins[1:]],
        "electron_pi_duration_us": model.tpi,
        "gate_duration_us": model.T,
        "nominal_fidelity": result["F"],
        "virtual_z_frame_rad": result["alpha"].tolist(),
        "settings": settings,
    }
    return np.asarray(rows, dtype=float), metadata


def single_wave_data(settings, pulse):
    """Return one calibrated-transition WaveFile row per single-qubit slice."""
    if not isinstance(pulse, dict) or not all(k in pulse for k in ("duration", "u", "v")):
        raise ValueError("Run GRAPE before exporting a pulse.")
    model = single_qubit.Model(settings)
    requested = single_qubit._finite(pulse["duration"], "Optimized duration", 1e-9)
    duration, _, _ = model.timing(requested)
    if not math.isclose(requested, duration, rel_tol=0, abs_tol=1e-12):
        raise ValueError("Optimized duration does not match the current zero-area timing.")
    u = np.asarray(pulse["u"], dtype=float)
    v = np.asarray(pulse["v"], dtype=float)
    if u.shape != (model.M,) or v.shape != (model.M,) or not np.isfinite(u).all() or not np.isfinite(v).all():
        raise ValueError("Pulse controls do not match the current single-qubit settings.")
    if np.any(np.hypot(u, v) > model.omega_max * (1 + 1e-10)):
        raise ValueError("Pulse exceeds maximum Rabi frequency.")

    projection = model.reference_coupling
    # Nuclear RF is cos(wt + phi). Electron quadratures are defined in the
    # signed rotating frame, so a negative carrier reverses the phase.
    phase_sign = math.copysign(1.0, model.carrier) if model.target == "electron" else 1.0
    rows = []
    current = 0
    for j in range(model.M):
        end = _sample_index(duration * (j + 1) / model.M)
        if end <= current:
            raise ValueError("Each pulse slice must contain at least one AWG sample.")
        rows.append([(end - current) / SAMPLES_PER_US,
                     math.hypot(u[j], v[j]) * projection / (2 * math.pi),
                     math.pi / 2 + phase_sign * math.atan2(v[j], u[j]), 0.0])
        current = end
    metadata = {
        "format": "single-qubit-grape-mcas-v1",
        "carrier_mhz": model.carrier_khz / 1000,
        "signed_model_carrier_mhz": model.carrier / (2 * math.pi),
        "drive": "mw" if model.target == "electron" else "rf",
        "target_drive_projection": projection,
        "calibration_reference": "selected target transition",
        "phase_reference": "absolute at pulse start",
        "fidelity_frame": "nominal drift interaction frame",
        "gate_duration_us": duration,
        "nominal_fidelity": model.evaluate(duration, u, v),
        "settings": settings,
    }
    return np.asarray(rows, dtype=float), metadata


def _validated_filename(filename):
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}(?:\.dat)?", filename):
        raise ValueError("Use a filename containing only letters, numbers, underscores or hyphens.")
    if not filename.lower().endswith(".dat"):
        filename += ".dat"
    if filename.split(".")[0].upper() in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
    }:
        raise ValueError("This filename is reserved by Windows.")
    return filename


def _write_wave_file(directory, filename, rows, metadata):
    directory = Path(directory).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    created = False
    try:
        with path.open("x", encoding="utf-8", newline="\n") as out:
            created = True
            out.write("# duration_us rabi_MHz phase_rad detuning_MHz\n")
            out.write("# metadata " + json.dumps(metadata, allow_nan=False, separators=(",", ":")) + "\n")
            np.savetxt(out, rows, fmt="%.17g")
    except (OSError, ValueError, TypeError):
        if created:
            path.unlink()
        raise
    return path


def save_wave_file(directory, filename, settings, pulse):
    filename = _validated_filename(filename)
    rows, metadata = wave_data(settings, pulse)
    return _write_wave_file(directory, filename, rows, metadata)


def save_single_wave_file(directory, filename, settings, pulse):
    filename = _validated_filename(filename)
    rows, metadata = single_wave_data(settings, pulse)
    return _write_wave_file(directory, filename, rows, metadata)
