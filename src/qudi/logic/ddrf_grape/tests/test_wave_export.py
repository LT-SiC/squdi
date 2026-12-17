import copy
import importlib
import json
import math
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from qudi.logic.mcas import elements
from qudi.logic.mcas.sequence import make_mcas_class
from qudi.logic.mcas.settings import McasSettings
from qudi.logic.ddrf_grape.mcas import append_ddrf_grape, append_ddrf_grape_opt_pi_pulses
from qudi.logic.transition_tracker import RegisterRabiParameters


PACKAGE = "qudi.logic.ddrf_grape.6_ddrf-GRAPE"
wb = importlib.import_module(PACKAGE + ".workbench")
export = importlib.import_module(PACKAGE + ".wave_export")
server_module = importlib.import_module(PACKAGE + ".server")
presets = importlib.import_module(PACKAGE + ".presets")
circuits = importlib.import_module(PACKAGE + ".circuits")


def settings():
    result = copy.deepcopy(presets.PRESETS["nv"])
    result.update(N=2, tau=0.2, M=2, tpi=100, zeroArea=False, dt=50)
    return result


class LinearCalibration:
    def amplitude(self, tni=None, omega=None):
        return np.asarray(omega) * 100


class WaveExportTests(unittest.TestCase):
    def setUp(self):
        self.settings = settings()
        self.model = wb.build(self.settings)
        self.pulse = {
            "u": [0.002] * self.model.J,
            "v": [0.001] * self.model.J,
        }

    def test_wavefile_reconstructs_rf_and_contains_pulse_gaps(self):
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", self.settings, self.pulse)
            wf = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
            self.assertAlmostEqual(wf.length_mus, self.model.T)
            self.assertEqual(len(wf.detunings), self.model.J + self.settings["N"])
            self.assertTrue(np.all(wf.detunings == 0))
            step = elements.WaveStep(
                type="robust", wave_file=wf,
                frequencies=[self.model.wrf / (2 * math.pi)],
                phase_offset_type="absolute",
            )
            samples = step.samples_waveform(0).astype(float) / 16 / 2047
            time = np.arange(len(samples)) / export.SAMPLES_PER_US
            projection = abs(math.cos(self.model.freqs[self.model.tIdx][self.model.eStar]["tilt"]))
            amplitude = round((math.hypot(0.002, 0.001) * projection / (2 * math.pi) * 100)
                              / (1 / 2048)) * (1 / 2048)
            expected = np.zeros_like(time)
            for slice_ in self.model.slices:
                mask = (time >= slice_["t0"] - 1e-12) & (time < slice_["t0"] + slice_["d"] - 1e-12)
                expected[mask] = amplitude * (
                    0.002 * np.cos(self.model.wrf * time[mask])
                    - 0.001 * np.sin(self.model.wrf * time[mask])
                ) / math.hypot(0.002, 0.001)
            np.testing.assert_allclose(samples, expected, atol=1 / 2047)

    def test_rabi_matches_calibration_on_tilted_target_transition(self):
        self.settings["spins"][0]["Aperp"] = 10000
        model = wb.build(self.settings)
        rows, metadata = export.wave_data(self.settings, self.pulse)
        projection = abs(math.cos(model.freqs[model.tIdx][model.eStar]["tilt"]))
        self.assertLess(projection, 0.1)
        self.assertAlmostEqual(metadata["target_rf_projection"], projection)
        self.assertAlmostEqual(rows[0, 1], math.hypot(0.002, 0.001) * projection / (2 * math.pi))

    def test_rejects_bad_controls_timing_and_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                export.save_wave_file(directory, "../outside", self.settings, self.pulse)
            with self.assertRaises(ValueError):
                export.save_wave_file(directory, "bad", self.settings, {"u": [], "v": []})
            off_grid = dict(self.settings, tau=0.20001)
            with self.assertRaisesRegex(ValueError, "sample grid"):
                export.save_wave_file(directory, "bad", off_grid, self.pulse)
            path = export.save_wave_file(directory, "gate", self.settings, self.pulse)
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):
                export.save_wave_file(directory, "gate", self.settings, self.pulse)
            self.assertEqual(path.read_bytes(), original)

    def test_wavefile_accepts_rf_off_steps_with_register_calibration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", self.settings, self.pulse)
            rp = RegisterRabiParameters(pi2_amp=0.1, pi2_dur=25)
            wf = elements.WaveFile(filepath=str(path), rp=rp)
            self.assertEqual(np.count_nonzero(wf.amplitudes == 0), self.settings["N"])
            with self.assertRaises(ValueError):
                rp.amplitude(omega=-0.001)
            with self.assertRaises(ValueError):
                rp.amplitude(pi=0)

    def test_wavefile_rejects_nonfinite_calibration(self):
        class InvalidCalibration:
            def amplitude(self, tni=None, omega=None):
                return np.full_like(omega, np.nan)

        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", self.settings, self.pulse)
            with self.assertRaisesRegex(ValueError, "non-finite"):
                elements.WaveFile(filepath=str(path), rp=InvalidCalibration())

    def test_ddrf_mcas_sequence_synchronizes_rf_and_mw(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = dict(self.settings, tau=0.6)
            model = wb.build(settings)
            pulse = {"u": np.linspace(0.001, 0.003, model.J).tolist(),
                     "v": np.linspace(-0.002, 0.002, model.J).tolist()}
            path = export.save_wave_file(directory, "gate", settings, pulse)
            mcas = make_mcas_class(McasSettings())(name="test", ch_dict={"2g": [1, 2], "ps": [1]})
            mcas.start_new_segment("test")
            append_ddrf_grape(mcas, path, rf_rp=LinearCalibration(), mw_frequency=30.0,
                              mw_amplitude=0.1, mw_phases_deg=[0, 90])
            rf = [step for step in mcas.sequences["2g"][2].data_list[0].data_list if step.length_mus]
            mw = [step for step in mcas.sequences["2g"][1].data_list[0].data_list if step.length_mus]
            self.assertEqual([step.type for step in rf],
                             ["robust", "robust", "wait", "robust", "robust", "wait", "robust"])
            self.assertEqual([step.type for step in mw],
                             ["wait", "wait", "sinehermite", "wait", "wait", "sinehermite", "wait"])
            self.assertAlmostEqual(sum(step.length_mus for step in rf), model.T)
            self.assertEqual([step.smpl_marker for step in rf],
                             [False, True, True, False, True, True, False])
            self.assertTrue(np.any(rf[1].samples_dac(0) != 0))
            for i, step in enumerate(mw):
                if step.type == "sinehermite":
                    self.assertAlmostEqual(rf[i - 1].length_mus, 0.256)
            for step in rf:
                if step.type == "robust":
                    self.assertEqual(step.phase_offset_type, "absolute")
            full = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
            expected = elements.WaveStep(
                type="robust", wave_file=full, frequencies=[model.wrf / (2 * math.pi)],
                phase_offset_type="absolute",
            ).samples_waveform(0)
            actual = np.concatenate([step.samples_waveform(0) for step in rf])
            np.testing.assert_array_equal(actual >> 4, expected >> 4)
            with self.assertRaisesRegex(ValueError, "one phase per"):
                append_ddrf_grape(mcas, path, LinearCalibration(), mw_frequency=30.0,
                                  mw_amplitude=0.1, mw_phases_deg=[0])

    def test_ddrf_rejects_insufficient_gate_lead_without_changing_sequence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", self.settings, self.pulse)
            mcas = make_mcas_class(McasSettings())(name="test", ch_dict={"2g": [1, 2], "ps": [1]})
            mcas.start_new_segment("test")
            original_length = mcas.length_mus
            with self.assertRaisesRegex(ValueError, "at least 0.256 us"):
                append_ddrf_grape(mcas, path, LinearCalibration(), mw_frequency=30.0,
                                  mw_amplitude=0.1, mw_phases_deg=[0, 90])
            self.assertEqual(mcas.length_mus, original_length)

    def test_ddrf_optimal_mw_pulses_preserve_rf_and_phases(self):
        settings = dict(self.settings, tau=0.6)
        model = wb.build(settings)
        pulse = {"u": [0.002] * model.J, "v": [0.001] * model.J}
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", settings, pulse)
            mw_path = Path(directory) / "mw.dat"
            np.savetxt(mw_path, [[0.05, 0.001, 0.0, 0.0],
                                 [0.05, 0.002, math.pi / 2, 0.0]])
            mcas = make_mcas_class(McasSettings())(name="test", ch_dict={"2g": [1, 2], "ps": [1]})
            mcas.start_new_segment("test")
            append_ddrf_grape_opt_pi_pulses(
                mcas, path, rf_rp=LinearCalibration(), mw_filepath=mw_path,
                mw_rp=LinearCalibration(), mw_frequency=30.0, mw_phases_deg=[0, 90])
            rf = [step for step in mcas.sequences["2g"][2].data_list[0].data_list if step.length_mus]
            mw = [step for step in mcas.sequences["2g"][1].data_list[0].data_list if step.length_mus]
            pi_steps = [step for step in mw if step.type == "robust"]
            self.assertEqual(len(pi_steps), 2)
            self.assertEqual([step.smpl_marker for step in rf],
                             [False, True, True, False, True, True, False])
            self.assertAlmostEqual(sum(step.length_mus for step in rf), model.T)
            self.assertEqual([float(step.phases[0]) for step in pi_steps], [0, 90])
            for step in pi_steps:
                self.assertAlmostEqual(step.length_mus, 0.1)
                self.assertEqual(step.phase_offset_type, "coherent")
                np.testing.assert_allclose(step.wave_file.amplitudes[:, 0], [0.1, 0.2],
                                           atol=1 / 2048)
                np.testing.assert_allclose(step.wave_file.phases[:, 0], [0, math.pi / 2])
            for step, phase in zip(pi_steps, [0, 90]):
                t = np.arange(step.length_smpl) / elements.__SAMPLE_FREQUENCY__
                amplitudes = np.repeat(step.wave_file.amplitudes[:, 0], 600)
                phases = np.repeat([0, math.pi / 2], 600)
                expected_mw = amplitudes * np.sin(2 * math.pi * 30 * t + phases + math.radians(phase))
                np.testing.assert_allclose(step.samples_dac(0) / 16 / 2047, expected_mw,
                                           atol=1 / 2047)
            for i, step in enumerate(mw):
                if step.type == "robust":
                    self.assertAlmostEqual(rf[i - 1].length_mus, 0.256)
            full = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
            expected = elements.WaveStep(
                type="robust", wave_file=full, frequencies=[model.wrf / (2 * math.pi)],
                phase_offset_type="absolute",
            ).samples_waveform(0)
            np.testing.assert_array_equal(
                np.concatenate([step.samples_waveform(0) for step in rf]) >> 4, expected >> 4)

    def test_ddrf_optimal_mw_rejects_invalid_pulse_before_sequence_changes(self):
        settings = dict(self.settings, tau=0.6)
        model = wb.build(settings)
        pulse = {"u": [0.002] * model.J, "v": [0.001] * model.J}
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", settings, pulse)
            mw_path = Path(directory) / "mw.dat"
            mcas = make_mcas_class(McasSettings())(name="test", ch_dict={"2g": [1, 2], "ps": [1]})
            mcas.start_new_segment("test")
            initial_length = mcas.length_mus
            for rows, message in (
                    ([[0.2, 0.001, 0, 0]], "duration must match"),
                    ([[0.1, 0.001, 0, 0.01]], "zero-detuning"),
                    ([[0.10001, 0.001, 0, 0]], "sample grid"),
                    ([[0.1, 0.02, 0, 0]], "larger than 1")):
                np.savetxt(mw_path, rows)
                with self.subTest(message=message), self.assertRaisesRegex(Exception, message):
                    append_ddrf_grape_opt_pi_pulses(
                        mcas, path, LinearCalibration(), mw_filepath=mw_path,
                        mw_rp=LinearCalibration(), mw_frequency=30.0, mw_phases_deg=[0, 90])
                self.assertEqual(mcas.length_mus, initial_length)

    def test_ddrf_gate_can_open_at_start_of_block(self):
        settings = dict(self.settings, tau=0.306, M=1)
        model = wb.build(settings)
        pulse = {"u": [0.002] * model.J, "v": [0.001] * model.J}
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", settings, pulse)
            mcas = make_mcas_class(McasSettings())(name="test", ch_dict={"2g": [1, 2], "ps": [1]})
            mcas.start_new_segment("test")
            append_ddrf_grape(mcas, path, LinearCalibration(), mw_frequency=30.0,
                              mw_amplitude=0.1, mw_phases_deg=[0, 90])
            rf = [step for step in mcas.sequences["2g"][2].data_list[0].data_list if step.length_mus]
            self.assertTrue(rf[0].smpl_marker)
            self.assertAlmostEqual(rf[0].length_mus, 0.256)

    def test_ddrf_gate_can_open_on_existing_rf_slice_boundary(self):
        settings = dict(self.settings, tau=0.562)
        model = wb.build(settings)
        pulse = {"u": [0.002] * model.J, "v": [0.001] * model.J}
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "gate", settings, pulse)
            mcas = make_mcas_class(McasSettings())(name="test", ch_dict={"2g": [1, 2], "ps": [1]})
            mcas.start_new_segment("test")
            append_ddrf_grape(mcas, path, LinearCalibration(), mw_frequency=30.0,
                              mw_amplitude=0.1, mw_phases_deg=[0, 90])
            rf = [step for step in mcas.sequences["2g"][2].data_list[0].data_list if step.length_mus]
            self.assertEqual([step.smpl_marker for step in rf[:3]], [False, True, True])
            self.assertAlmostEqual(rf[0].length_mus, 0.256)
            self.assertAlmostEqual(rf[1].length_mus, 0.256)

    def test_http_export_and_origin_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            server = server_module.create_server(0, directory)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = "http://127.0.0.1:{}/api/export_wave".format(server.server_port)
                body = json.dumps({"filename": "gate", "S": self.settings, "grape": self.pulse}).encode()
                request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as response:
                    path = Path(json.load(response)["path"])
                self.assertTrue(path.is_file())
                request.add_header("Origin", "http://example.com")
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request)
                self.assertEqual(error.exception.code, 403)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_optimization_to_wavefile_and_circuit_import(self):
        class Job:
            def update(self, **kwargs):
                pass

            def stopped(self):
                return False

        self.settings["iters"] = 2
        result = wb.run_grape(self.settings, None, Job())
        with tempfile.TemporaryDirectory() as directory:
            path = export.save_wave_file(directory, "optimized", self.settings, result)
            wf = elements.WaveFile(filepath=str(path), rp=LinearCalibration())
            self.assertAlmostEqual(wf.length_mus, self.model.T)
        self.assertEqual(len(circuits.paulis2(np.eye(4) / 4)), 15)


if __name__ == "__main__":
    unittest.main()
