import copy
import importlib
import json
import math
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from scipy.linalg import expm_frechet

from qudi.logic.mcas import elements

single = importlib.import_module("qudi.logic.ddrf_grape.6_ddrf-GRAPE.single_qubit")
export = importlib.import_module("qudi.logic.ddrf_grape.6_ddrf-GRAPE.wave_export")
server_module = importlib.import_module("qudi.logic.ddrf_grape.6_ddrf-GRAPE.server")


def settings():
    return {
        "preset": "nv", "B": 20, "D": 2870, "ms": "0,-1",
        "spins": [{"name": "C", "iso": "13C", "Apar": 250, "Aperp": 50}],
        "target": "electron", "branch": 0, "condition": "none", "conditionState": 0,
        "theta": 90, "M": 2, "dt": 100, "Omax": 2000, "ampPct": 2, "detK": 1,
        "duration": 0.1, "zeroArea": False, "minDuration": 0.1,
        "maxDuration": 0.12, "durationSteps": 2, "iters": 2, "lr": 0.02,
        "method": "lbfgs", "focus": "fidelity", "fidelityTarget": 0.999,
    }


class Job:
    def __init__(self):
        self.updates = []

    def stopped(self):
        return False

    def update(self, **kwargs):
        self.updates.append(kwargs)


class LinearCalibration:
    def amplitude(self, tni=None, omega=None):
        return np.asarray(omega) * 100


class SingleQubitTests(unittest.TestCase):
    def test_exact_step_derivative_at_degeneracy(self):
        h = np.diag([1.0, 1.0, 3.0]).astype(complex)
        control = np.array([[0, 1j, 0.2], [-1j, 0, 0.3], [0.2, 0.3, 0]], dtype=complex)
        p, (dp,) = single._step(h, 0.37, (control,))
        expected, expected_dp = expm_frechet(-0.37j * h, -0.37j * control)
        np.testing.assert_allclose(p, expected, atol=1e-12)
        np.testing.assert_allclose(dp, expected_dp, atol=1e-12)

    def test_isolated_electron_rectangular_pi_gate(self):
        s = settings()
        s.update(spins=[], theta=180, Omax=1000, duration=0.5, ampPct=0, detK=0)
        model = single.Model(s)
        u, v = model.rectangular(s["duration"])
        self.assertGreater(model.evaluate(s["duration"], u, v), 0.99999)
        self.assertEqual(model.dimension, 3)

    def test_nuclear_spectator_branch_is_not_ignored(self):
        s = settings()
        s.update(spins=[dict(name="C", iso="13C", Apar=0, Aperp=0)],
                 target=0, theta=90, Omax=5, duration=50, dt=200, ampPct=0, detK=0)
        model = single.Model(s)
        u, v = model.rectangular(s["duration"])
        # With identical nuclear transitions in every electron state, a
        # branch-selective pulse necessarily also drives the other branches.
        self.assertLess(model.evaluate(s["duration"], u, v), 0.7)

    def test_conditioned_si1_transition_targets_only_selected_state(self):
        s = settings()
        s.update(preset="kuna", ms="-0.5,-1.5", D=35,
                 spins=[dict(name="Si1", iso="29Si", Apar=-4811.8, Aperp=260)],
                 condition=0, conditionState=0)
        up = single.Model(s)
        s["conditionState"] = 1
        down = single.Model(s)
        self.assertGreater(abs(up.carrier_khz - down.carrier_khz), 4000)
        self.assertFalse(np.allclose(up.target_gate, down.target_gate))
        self.assertEqual(up.dimension, 8)

    def test_ensemble_gradients_match_finite_difference(self):
        for target in ("electron", 0):
            with self.subTest(target=target):
                s = settings()
                s["target"] = target
                if target == 0:
                    s.update(B=2, Omax=100, duration=1, dt=50)
                model = single.Model(s)
                u, v = np.array([0.03, 0.04]), np.array([0.01, -0.02])
                for lam in (0, 0.7):
                    model.lam = lam
                    _, _, gu, gv = model.ensemble(s["duration"], u, v, gradient=True)
                    epsilon = 1e-6
                    for values, expected in ((u, gu), (v, gv)):
                        original = values[0]
                        values[0] = original + epsilon
                        plus = model.ensemble(s["duration"], u, v, gradient=True)[1]
                        values[0] = original - epsilon
                        minus = model.ensemble(s["duration"], u, v, gradient=True)[1]
                        values[0] = original
                        self.assertAlmostEqual(expected[0], (plus - minus) / (2 * epsilon), places=6)

    def test_zero_area_each_slice_and_amplitude_limit(self):
        s = settings()
        s.update(spins=[], zeroArea=True, duration=0.100001)
        model = single.Model(s)
        duration, _, _ = model.timing(s["duration"])
        periods = duration / s["M"] * abs(model.carrier) / (2 * math.pi)
        self.assertAlmostEqual(periods, round(periods), places=8)
        u, v = model.rectangular(0.0001)
        self.assertTrue(np.all(np.hypot(u, v) <= model.omega_max))
        with self.assertRaisesRegex(ValueError, "exceeds maximum"):
            model.evaluate(s["duration"], np.full(s["M"], 2 * model.omega_max), v)

    def test_nuclear_integration_resolves_carrier(self):
        s = settings()
        s.update(target=0, dt=10000)
        model = single.Model(s)
        _, dt, _ = model.timing(10)
        self.assertLessEqual(dt, 2 * math.pi / (16 * model.carrier))

    def test_selected_register_size_and_condition_validation(self):
        s = settings()
        s["spins"] *= 4
        with self.assertRaisesRegex(ValueError, "limit is 32"):
            single.Model(s)
        s = settings()
        s.update(target=0, condition=0)
        with self.assertRaisesRegex(ValueError, "cannot also"):
            single.Model(s)

    def test_optimization_keeps_baseline_and_reports_search(self):
        for method in ("lbfgs", "adam"):
            with self.subTest(method=method):
                s = settings()
                s.update(spins=[], ampPct=0, detK=0, method=method)
                job = Job()
                result = single.optimize(s, job)
                self.assertGreaterEqual(result["optimized"]["ensemble"], result["plain"]["ensemble"])
                self.assertLessEqual(result["optimized"]["peak_khz"], s["Omax"] * (1 + 1e-10))
                self.assertEqual(result["tested"], 2)
                self.assertEqual(result["dimension"], 3)
                self.assertTrue(job.updates)

    def test_optimization_improves_sampled_amplitude_and_detuning_robustness(self):
        s = settings()
        s.update(spins=[], theta=180, Omax=1000, M=4, ampPct=10, detK=250,
                 minDuration=3, maxDuration=3, durationSteps=1, iters=50, focus="fidelity")
        result = single.optimize(s, Job())
        self.assertGreater(result["optimized"]["ensemble"], result["plain"]["ensemble"] + 0.05)
        self.assertGreater(result["optimized"]["worst"], result["plain"]["worst"] + 0.05)

    def test_bystander_gradient_with_two_nuclei(self):
        s = settings()
        s["spins"].append(dict(name="C2", iso="13C", Apar=-50, Aperp=10))
        s["lam"] = 0.7
        s.update(ampPct=0, detK=0)
        model = single.Model(s)
        u, v = np.array([0.03, 0.04]), np.array([0.01, -0.02])
        _, _, gu, _ = model.ensemble(s["duration"], u, v, gradient=True)
        epsilon = 1e-6
        u[0] += epsilon
        plus = model.ensemble(s["duration"], u, v, gradient=True)[1]
        u[0] -= 2 * epsilon
        minus = model.ensemble(s["duration"], u, v, gradient=True)[1]
        self.assertAlmostEqual(gu[0], (plus - minus) / (2 * epsilon), places=6)

    def test_preset_is_independent_copy(self):
        a = single.preset("kuna")
        b = copy.deepcopy(a)
        a["spins"][0]["Apar"] = 0
        self.assertEqual(single.preset("kuna")["spins"][0]["Apar"], b["spins"][0]["Apar"])

    def test_stop_during_propagation(self):
        class CancelledJob(Job):
            def __init__(self):
                super().__init__()
                self.calls = 0

            def stopped(self):
                self.calls += 1
                return self.calls > 3

        s = settings()
        s.update(target=0, duration=1, minDuration=1, maxDuration=1, dt=50)
        result = single.optimize(s, CancelledJob())
        self.assertEqual(result, {"stopped": True, "cancelled": True})

    def test_wavefile_reconstructs_rf_and_signed_mw_quadratures(self):
        for target, ms in ((0, "0,-1"), ("electron", "0,-1"), ("electron", "0,1")):
            with self.subTest(target=target, ms=ms), tempfile.TemporaryDirectory() as directory:
                s = settings()
                s.update(target=target, ms=ms, branch=1, duration=0.1, ampPct=0, detK=0)
                s["spins"][0]["Aperp"] = 1000
                model = single.Model(s)
                pulse = {"duration": 0.1, "u": [0.01, 0.006], "v": [0.005, -0.008]}
                path = export.save_single_wave_file(directory, "gate", s, pulse)
                wf = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
                step = elements.WaveStep(type="robust", wave_file=wf,
                                         frequencies=[model.carrier_khz / 1000],
                                         phase_offset_type="absolute")
                samples = step.samples_waveform(0).astype(float) / 16 / 2047
                times = np.arange(len(samples)) / export.SAMPLES_PER_US
                expected = np.zeros_like(times)
                carrier = model.carrier if target == "electron" else abs(model.carrier)
                for j, (u, v) in enumerate(zip(pulse["u"], pulse["v"])):
                    mask = (times >= j * 0.05) & (times < (j + 1) * 0.05)
                    amp = round((math.hypot(u, v) * model.reference_coupling / (2 * math.pi) * 100)
                                / (1 / 2048)) * (1 / 2048)
                    expected[mask] = amp * (u * np.cos(carrier * times[mask])
                                            - v * np.sin(carrier * times[mask])) / math.hypot(u, v)
                np.testing.assert_allclose(samples, expected, atol=1 / 2047)
                with path.open(encoding="utf-8") as file:
                    file.readline()
                    metadata = json.loads(file.readline()[len("# metadata "):])
                self.assertEqual(metadata["drive"], "mw" if target == "electron" else "rf")
                self.assertAlmostEqual(metadata["target_drive_projection"], model.reference_coupling)
                self.assertAlmostEqual(metadata["gate_duration_us"], wf.length_mus)
                self.assertTrue(np.all(wf.detunings == 0))

    def test_single_slice_wavefile_loads_with_mcas(self):
        s = settings()
        s.update(spins=[], M=1, ampPct=0, detK=0)
        pulse = {"duration": 0.1, "u": [0.01], "v": [0.005]}
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_single_wave_file(directory, "one", s, pulse)
            wf = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
            self.assertEqual(wf.number_of_steps, 1)
            self.assertAlmostEqual(wf.length_mus, pulse["duration"])

    def test_exported_mw_rotating_frame_matches_control_hamiltonian(self):
        for ms in ("0,-1", "0,1"):
            with self.subTest(ms=ms), tempfile.TemporaryDirectory() as directory:
                s = settings()
                s.update(spins=[], M=1, ms=ms, ampPct=0, detK=0)
                pulse = {"duration": 0.1, "u": [0.01], "v": [0.005]}
                model = single.Model(s)
                path = export.save_single_wave_file(directory, "mw", s, pulse)
                wf = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
                step = elements.WaveStep(type="robust", wave_file=wf,
                                         frequencies=[model.carrier_khz / 1000],
                                         phase_offset_type="absolute")
                samples = step.samples_waveform(0).astype(float) / (16 * 2047 * wf.amplitudes[0, 0])
                times = np.arange(len(samples)) / export.SAMPLES_PER_US
                angles = model.carrier * times
                amplitude = math.hypot(pulse["u"][0], pulse["v"][0])
                x = 2 * amplitude * np.mean(samples * np.cos(angles))
                y = -2 * amplitude * np.mean(samples * np.sin(angles))
                actual = x * model.Hu + y * model.Hv
                expected = pulse["u"][0] * model.Hu + pulse["v"][0] * model.Hv
                np.testing.assert_allclose(actual, expected, atol=3e-5)

    def test_wavefile_rejects_bad_timings_controls_and_overwrite(self):
        s = settings()
        s.update(spins=[], ampPct=0, detK=0)
        pulse = {"duration": 0.1, "u": [0.01, 0.01], "v": [0, 0]}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "sample grid"):
                export.save_single_wave_file(directory, "bad", s, dict(pulse, duration=0.10001))
            with self.assertRaisesRegex(ValueError, "controls"):
                export.save_single_wave_file(directory, "bad", s, dict(pulse, u=[float("nan"), 0]))
            with self.assertRaisesRegex(ValueError, "maximum Rabi"):
                export.save_single_wave_file(directory, "bad", s, dict(pulse, u=[100, 100]))
            with self.assertRaises(ValueError):
                export.save_single_wave_file(directory, "../outside", s, pulse)
            path = export.save_single_wave_file(directory, "gate", s, pulse)
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):
                export.save_single_wave_file(directory, "gate", s, pulse)
            self.assertEqual(path.read_bytes(), original)
            s["zeroArea"] = True
            with self.assertRaisesRegex(ValueError, "zero-area timing"):
                export.save_single_wave_file(directory, "bad", s, pulse)

    def test_wavefile_export_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            server = server_module.create_server(0, export_directory=directory)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                s = settings()
                s.update(spins=[], M=1, ampPct=0, detK=0)
                body = {"S": s, "filename": "electron", "grape": {"duration": 0.1, "u": [0.01], "v": [0]}}
                request = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}/api/single_export_wave",
                    data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(request, timeout=10) as response:
                    path = Path(json.load(response)["path"])
                self.assertEqual(path.parent, Path(directory))
                self.assertEqual(elements.WaveFile(filepath=str(path), rp=LinearCalibration()).number_of_steps, 1)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request, timeout=10)
                self.assertEqual(error.exception.code, 500)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_server_preview_and_background_optimization(self):
        server = server_module.create_server(0)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            def post(path, body):
                request = urllib.request.Request(
                    url + path, data=json.dumps(body).encode(),
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(request, timeout=10) as response:
                    return json.load(response)

            s = settings()
            s.update(spins=[], theta=180, Omax=1000, duration=0.5, minDuration=0.5,
                     maxDuration=0.5, durationSteps=1, ampPct=0, detK=0)
            preview = post("/api/single_preview", {"S": s})
            self.assertGreater(preview["plain"]["nominal"], 0.99999)
            job_id = post("/api/job_start", {"kind": "single_qubit", "S": s})["id"]
            deadline = time.monotonic() + 10
            while True:
                with urllib.request.urlopen(url + "/api/job/" + job_id, timeout=10) as response:
                    state = json.load(response)
                if state["done"]:
                    break
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.02)
            self.assertIsNone(state["error"])
            self.assertTrue(state["result"]["target_met"])
        finally:
            server.stop_jobs()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
