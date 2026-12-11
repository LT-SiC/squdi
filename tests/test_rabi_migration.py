import os
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np
from PySide6 import QtWidgets

from qudi.logic.rabi.data_logic import RabiDataLogic
from qudi.logic.rabi.rabi_logic import RabiLogic
from qudi.gui.rabi.rabigui import RabiGUI, RabiWindow


class _ContextLock:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _ModuleState:
    def __call__(self):
        return "idle"

    def lock(self):
        pass

    def unlock(self):
        pass


class _Signal:
    def __init__(self):
        self.values = []

    def emit(self, value=None):
        self.values.append(value)


class _Log:
    def info(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


class RabiMigrationTests(unittest.TestCase):
    def test_gui_show_raises_and_focuses_window(self):
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        window = RabiWindow()
        fake = SimpleNamespace(_mw=window)

        RabiGUI.show(fake)

        self.assertTrue(window.isVisible())
        window.close()

    def test_data_logic_has_activation_lifecycle(self):
        fake = SimpleNamespace(last_saved_files_paths={"stale": "path"})

        RabiDataLogic.on_activate(fake)
        self.assertEqual(fake.last_saved_files_paths, {})

        fake.last_saved_files_paths = {"stale": "path"}
        RabiDataLogic.on_deactivate(fake)
        self.assertEqual(fake.last_saved_files_paths, {})

    def test_data_logic_saves_three_datasets_and_thumbnail(self):
        snapshot = {
            "tag": "test",
            "tau_ns": np.array([0.0, 10.0, 20.0]),
            "counts": np.array([1.0, 2.0, 3.0]),
            "matrix": np.arange(12, dtype=float).reshape(3, 4),
            "detection_time_ns": np.array([0.0, 10.0, 20.0, 30.0]),
            "detection_counts": np.array([4.0, 5.0, 6.0, 7.0]),
            "fit_x": np.array([0.0, 5.0, 10.0]),
            "fit_y": np.array([1.0, 2.0, 1.0]),
            "metadata": {"Runtime (s)": 1.0},
        }
        save_state = _Signal()
        fake = SimpleNamespace(
            _thread_lock=_ContextLock(),
            module_state=_ModuleState(),
            sigSaveStateChanged=save_state,
            log=_Log(),
            module_default_data_dir=None,
            last_saved_files_paths={},
            draw_figure=RabiDataLogic.draw_figure,
            _rabi_logic=lambda: SimpleNamespace(
                get_save_snapshot=lambda: snapshot
            ),
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            paths = RabiDataLogic.save_rabi_data(fake, root_dir=temp_dir)
            self.assertEqual(set(paths), {"raw", "detection", "matrix"})
            self.assertTrue(all(os.path.isfile(path) for path in paths.values()))
            self.assertTrue(
                os.path.isfile(paths["raw"].rsplit(".", 1)[0] + ".png")
            )

        self.assertEqual(save_state.values, [True, False])

    def test_save_snapshot_copies_mutable_arrays(self):
        fake = SimpleNamespace(
            starting_time=0.0,
            tau_duration=np.array([0.0, 10.0]),
            data=np.array([1.0, 2.0]),
            scanmatrix=np.array([[1.0, 2.0], [3.0, 4.0]]),
            measured_times=np.array([0.0, 1.0]),
            data_detect=np.array([5.0, 6.0]),
            interpolated_x_data=np.array([0.0, 5.0]),
            fit_data=np.array([1.0, 2.0]),
            rabi_Filename="snapshot",
            rabi_MW1=True,
            rabi_MW2=False,
            rabi_MW3=False,
            rabi_MW1_Freq=1.0,
            rabi_MW2_Freq=2.0,
            rabi_MW3_Freq=3.0,
            rabi_MW1_Power=-10.0,
            rabi_MW2_Power=-20.0,
            rabi_MW3_Power=-30.0,
            rabi_MW4_Freq=4.0,
            rabi_MW5_Freq=5.0,
            rabi_MW4_Power=-40.0,
            rabi_MW5_Power=-50.0,
            rabi_Tau_Min=0.0,
            rabi_Tau_Max=10.0,
            rabi_Tau_Step=10.0,
            rabi_Tau_Decay=1.0,
            rabi_A1=False,
            rabi_A2=True,
            rabi_PulsedRepump=True,
            rabi_RepumpDuration=5.0,
            rabi_RepumpDecay=1.0,
            rabi_CWRepump=False,
            rabi_InitTime=30.0,
            rabi_DecayInit=1.0,
            rabi_ReadoutTime=1300.0,
            rabi_ReadoutDecay=500.0,
            rabi_A1Readout=False,
            rabi_A2Readout=True,
            rabi_AOMDelay=450.0,
            rabi_IntegrationTime=500.0,
            rabi_Binning=10.0,
            Amplitude_Fit="1",
            Frequency_Fit="2",
            Phase_Fit="3",
            pi_pulse=0.25,
        )

        snapshot = RabiLogic.get_save_snapshot(fake)
        fake.data[:] = 99
        fake.scanmatrix[:] = 99
        np.testing.assert_array_equal(snapshot["counts"], [1.0, 2.0])
        np.testing.assert_array_equal(
            snapshot["matrix"], [[1.0, 2.0], [3.0, 4.0]]
        )

    def test_plot_snapshot_copies_mutable_arrays(self):
        fake = SimpleNamespace(
            tau_duration=np.array([0.0, 10.0]),
            data=np.array([1.0, 2.0]),
            scanmatrix=np.array([[1.0, 2.0], [3.0, 4.0]]),
            measured_times=np.array([0.0, 1.0]),
            data_detect=np.array([5.0, 6.0]),
        )

        snapshot = RabiLogic.get_plot_snapshot(fake)
        fake.data[:] = 99
        fake.scanmatrix[:] = 99

        np.testing.assert_array_equal(snapshot["counts"], [1.0, 2.0])
        np.testing.assert_array_equal(
            snapshot["matrix"], [[1.0, 2.0], [3.0, 4.0]]
        )

    def test_plot_signal_payload_is_accepted_by_gui(self):
        snapshot = {
            "tau_ns": np.array([0.0, 1e-9]),
            "counts": np.array([1.0, 2.0]),
            "matrix": np.array([[1.0, 2.0], [3.0, 4.0]]),
            "detection_time_s": np.array([0.0, 1e-9]),
            "detection_counts": np.array([5.0, 6.0]),
        }
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        window = RabiWindow()
        fake = SimpleNamespace(
            _mw=window,
            _rabi_logic=SimpleNamespace(
                measurement_running=True,
                update_after_stop=False,
                rabi_PerformFit=False,
            ),
            rabi_data_image=__import__("pyqtgraph").PlotDataItem(),
            rabi_data_image_fit=__import__("pyqtgraph").PlotDataItem(),
            rabi_detect_image=__import__("pyqtgraph").PlotDataItem(),
            rabi_matrix_image=__import__("pyqtgraph").ImageItem(),
            scan_cb=__import__("pyqtgraph").ColorBarItem(),
            cb_min=0.0,
            cb_max=4.0,
        )
        window.rabi_data_PlotWidget.addItem(fake.rabi_data_image)
        window.rabi_data_PlotWidget.addItem(fake.rabi_data_image_fit)
        window.rabi_detect_PlotWidget.addItem(fake.rabi_detect_image)
        window.rabi_matrix_PlotWidget.addItem(fake.rabi_matrix_image)

        RabiGUI.update_plots(fake, snapshot)

        self.assertFalse(fake._rabi_logic.update_after_stop)
        window.close()

    def test_do_fit_returns_current_lmfit_result(self):
        x_data = np.linspace(0, 4, 81)
        y_data = 2 * np.sin(2 * np.pi * 0.5 * x_data + 0.25) + 3
        fake = SimpleNamespace(sigFitPerformed=_Signal())

        interpolated_x, fitted_y, result = RabiLogic.do_fit(
            fake, x_data, y_data, "Cosinus"
        )

        self.assertEqual(interpolated_x.size, x_data.size * 10)
        self.assertEqual(fitted_y.size, interpolated_x.size)
        self.assertAlmostEqual(result.params["frequency"].value, 0.5, places=3)
        self.assertAlmostEqual(fake.pi_pulse, 1.0, places=3)
        self.assertEqual(len(fake.sigFitPerformed.values), 1)


if __name__ == "__main__":
    unittest.main()
