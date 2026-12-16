"""Build a DDRF skeleton around an exported single-tone GRAPE WaveFile."""

import json
import math
from pathlib import Path

import numpy as np

from qudi.logic.mcas import elements as E


MW_GATE_LEAD_US = 0.256


def append_ddrf_grape(mcas, filepath, rp, *, mw_frequency, mw_amplitude,
                      mw_phases_deg, rf_phase_deg=0.0, tni=None, mw_gate_lead_us=MW_GATE_LEAD_US):
    """Append RF and electron-pi steps; all frequencies are in MHz.

    The caller must supply the measured RF calibration and the MW pulse phases.
    gateMW opens 0.256 us before each pi pulse without interrupting RF.
    The workbench assumes ideal instantaneous electron flips at the centres of
    the finite RF-off gaps; it does not simulate the actual MW pulse shape.
    """
    path = Path(filepath)
    with path.open(encoding="utf-8") as file:
        header = [file.readline(), file.readline()]
    if not header[1].startswith("# metadata "):
        raise ValueError("WaveFile has no DDRF GRAPE timing metadata.")
    metadata = json.loads(header[1][len("# metadata "):])
    if metadata.get("format") != "ddrf-grape-mcas-v1":
        raise ValueError("Unsupported DDRF GRAPE WaveFile format.")
    rows = np.loadtxt(path, ndmin=2)
    if (rows.ndim != 2 or rows.shape[1] != 4 or len(rows) == 0
            or not np.isfinite(rows).all() or np.any(rows[:, 0] <= 0)
            or np.any(rows[:, 1] < 0) or np.any(rows[:, 3] != 0)):
        raise ValueError("Invalid WaveFile data; only single-tone zero-detuning pulses are supported.")
    carrier = float(metadata["carrier_mhz"])
    duration = float(metadata["electron_pi_duration_us"])
    centres = np.asarray(metadata["electron_pi_centres_us"], dtype=float)
    phases = np.asarray(mw_phases_deg, dtype=float)
    if (not math.isfinite(carrier) or carrier <= 0 or not math.isfinite(duration) or duration <= 0
            or centres.ndim != 1 or len(centres) == 0 or not np.isfinite(centres).all()
            or phases.shape != centres.shape or not np.isfinite(phases).all()
            or not math.isfinite(mw_frequency) or not math.isfinite(mw_amplitude)
            or not 0 < mw_amplitude <= 1 or not math.isfinite(rf_phase_deg)):
        raise ValueError("Finite calibrated MW parameters, one phase per pi pulse and a positive pi duration are required.")

    boundaries = np.r_[0.0, np.cumsum(rows[:, 0])]
    if not math.isclose(boundaries[-1], float(metadata["gate_duration_us"]), abs_tol=1e-9, rel_tol=0):
        raise ValueError("WaveFile duration does not match its metadata.")
    starts = centres - duration / 2
    gate_starts = starts - mw_gate_lead_us
    if np.any(gate_starts < -1e-9):
        raise ValueError(f"The first electron pulse must start at least {mw_gate_lead_us} us after the DDRF block begins.")

    # Split rows at marker transitions without moving any RF or MW boundaries.
    sample_rate = E.__SAMPLE_FREQUENCY__
    split_rows = []
    for row, left, right in zip(rows, boundaries[:-1], boundaries[1:]):
        cuts = sorted(t for t in gate_starts if left + 1e-9 < t < right - 1e-9)
        edges = [left, *cuts, right]
        for start, end in zip(edges[:-1], edges[1:]):
            samples = (end - start) * sample_rate
            if not math.isclose(samples, round(samples), abs_tol=1e-6, rel_tol=0):
                raise ValueError("MW gate opening must align with the AWG sample grid.")
            split = row.copy()
            split[0] = round(samples) / sample_rate
            split_rows.append(split)
    rows = np.asarray(split_rows)
    boundaries = np.r_[0.0, np.cumsum(rows[:, 0])]
    operations = []

    def append_rf(start, end):
        cuts = [start]
        cuts.extend(
            i for i in range(start + 1, end)
            if np.any(np.isclose(boundaries[i], gate_starts, atol=1e-9, rtol=0))
        )
        cuts.append(end)
        for a, b in zip(cuts[:-1], cuts[1:]):
            gate_open = np.any((boundaries[a] >= gate_starts - 1e-9)
                               & (boundaries[a] < starts - 1e-9))
            operations.append(("rf", a, b, bool(gate_open)))

    start_index = 0
    for centre, phase in zip(centres, phases):
        pulse_start, pulse_end = centre - duration / 2, centre + duration / 2
        indices = []
        for time in (pulse_start, pulse_end):
            if not math.isclose(time * 1000, round(time * 1000), abs_tol=1e-6, rel_tol=0):
                raise ValueError("Electron pulse boundaries must be aligned to the 1 ns pulse-streamer grid.")
            matches = np.flatnonzero(np.isclose(boundaries, time, atol=1e-9, rtol=0))
            if len(matches) != 1:
                raise ValueError("Electron pulse does not align with WaveFile steps.")
            indices.append(int(matches[0]))
        left, right = indices
        if left <= start_index or right <= left or np.any(rows[left:right, 1] != 0):
            raise ValueError("Electron pulses overlap or RF is nonzero during a pi pulse.")
        append_rf(start_index, left)
        operations.append(("mw", float(phase), duration, True))
        start_index = right
    if start_index >= len(rows):
        raise ValueError("The WaveFile must contain RF after the last pi pulse.")
    append_rf(start_index, len(rows))

    prepared = []
    for kind, a, b, gate_open in operations:
        if kind == "rf":
            wf = E.WaveFile(filedata=rows[a:b], rp=rp, tni=tni)
            if not np.isfinite(wf.amplitudes).all():
                raise ValueError("RF calibration produced non-finite AWG amplitudes.")
            phase = (rf_phase_deg + 360 * carrier * boundaries[a]) % 360
            prepared.append(("rf", wf, phase, gate_open))
        else:
            prepared.append((kind, a, b, gate_open))
    for kind, a, b, gate_open in prepared:
        if kind == "rf":
            mcas.asc(name="ddrf_grape_rf", gateRF=True, gateMW=gate_open, pd2g2={
                "type": "robust", "wave_file": a, "frequencies": [carrier],
                "phases": [b], "phase_offset_type": "absolute",
            })
        else:
            mcas.asc(name="ddrf_grape_pi", length_mus=b, gateRF=True, gateMW=True, pd2g1={
                "type": "sinehermite", "frequencies": [mw_frequency],
                "amplitudes": [mw_amplitude], "phases": [a],
                "phase_offset_type": "coherent",
            })
