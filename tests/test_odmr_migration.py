import os
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np

from qudi.logic.odmr.data_logic import ODMRDataLogic
from qudi.gui.odmr.odmrgui import ODMRGUI
from qudi.logic.odmr.odmr_logic import (
    ODMRLogic,
    ODMRLogic_holder,
    pulsedODMRLogic,
)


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


class _PlotItem:
    def __init__(self):
        self.data = None

    def setData(self, *args, **kwargs):
        self.data = (args, kwargs)

    def setRect(self, rect):
        self.rect = rect


class ODMRMigrationTests(unittest.TestCase):
    def test_gui_module_imports_with_current_qudi_base(self):
        self.assertIsNotNone(ODMRGUI)

    def test_plot_snapshots_copy_measurement_arrays(self):
        cw = SimpleNamespace(
            mw1_freq=np.array([2700.0, 2701.0]),
            data=np.array([10.0, 11.0]),
            scanmatrix=np.array([[10.0, 11.0], [12.0, 13.0]]),
            x_fit=np.array([2700.0, 2701.0]),
            y_fit=np.array([10.0, 11.0]),
            measurement_running=True,
            cw_update_after_stop=False,
        )
        pulsed = SimpleNamespace(
            mw1_freq=np.array([2700.0, 2701.0]),
            data=np.array([20.0, 21.0]),
            scanmatrix=np.array([[20.0, 21.0], [22.0, 23.0]]),
            indexes=np.array([0.0, 1e12]),
            data_detect=np.array([3.0, 4.0]),
            x_fit=np.array([]),
            y_fit=np.array([]),
            measurement_running=True,
            pulsed_update_after_stop=False,
        )

        cw_snapshot = ODMRLogic.get_plot_snapshot(cw)
        pulsed_snapshot = pulsedODMRLogic.get_plot_snapshot(pulsed)
        cw.data[:] = -1
        pulsed.scanmatrix[:] = -1

        np.testing.assert_array_equal(cw_snapshot["counts"], [10.0, 11.0])
        np.testing.assert_array_equal(
            cw_snapshot["matrix"], [[10.0, 11.0], [12.0, 13.0]]
        )
        np.testing.assert_array_equal(
            pulsed_snapshot["matrix"], [[20.0, 21.0], [22.0, 23.0]]
        )
        np.testing.assert_array_equal(
            pulsed_snapshot["detection_time_s"], [0.0, 1.0]
        )

    def test_gui_updates_cw_and_pulsed_plots_from_snapshots(self):
        cw_logic = SimpleNamespace(
            measurement_running=True,
            cw_update_after_stop=False,
            cw_PerformFit=False,
        )
        pulsed_logic = SimpleNamespace(
            measurement_running=True,
            pulsed_update_after_stop=False,
            pulsed_PerformFit=False,
        )
        cw_plot = _PlotItem()
        pulsed_plot = _PlotItem()
        detection_plot = _PlotItem()
        gui = SimpleNamespace(
            _mw=SimpleNamespace(
                cw_odmr_PlotWidget=SimpleNamespace(
                    removeItem=lambda item: None
                ),
                pulsed_odmr_data_PlotWidget=SimpleNamespace(
                    removeItem=lambda item: None
                ),
            ),
            _odmr_logic=SimpleNamespace(
                ODMRLogic=cw_logic,
                pulsedODMRLogic=pulsed_logic,
            ),
            _cw_snapshot=None,
            _pulsed_snapshot=None,
            cw_odmr_image=cw_plot,
            cw_odmr_image_fit=_PlotItem(),
            cw_odmr_matrix_image=_PlotItem(),
            pulsed_odmr_data_image=pulsed_plot,
            pulsed_odmr_data_image_fit=_PlotItem(),
            pulsed_odmr_matrix_image=_PlotItem(),
            pulsed_odmr_detect_image=detection_plot,
            update_cw_colorbar=lambda: None,
            update_pulsed_colorbar=lambda: None,
        )
        cw_snapshot = {
            "mode": "cw",
            "frequency_mhz": np.array([2700.0, 2701.0]),
            "counts": np.array([10.0, 11.0]),
            "matrix": np.array([[10.0, 11.0], [12.0, 13.0]]),
            "measurement_running": True,
            "update_after_stop": False,
        }
        pulsed_snapshot = {
            "mode": "pulsed",
            "frequency_mhz": np.array([2700.0, 2701.0]),
            "counts": np.array([20.0, 21.0]),
            "matrix": np.array([[20.0, 21.0], [22.0, 23.0]]),
            "detection_time_s": np.array([0.0, 1e-9]),
            "detection_counts": np.array([3.0, 4.0]),
            "measurement_running": True,
            "update_after_stop": False,
        }

        ODMRGUI.update_plots(gui, cw_snapshot)
        ODMRGUI.update_plots(gui, pulsed_snapshot)

        self.assertIs(gui._cw_snapshot, cw_snapshot)
        self.assertIs(gui._pulsed_snapshot, pulsed_snapshot)
        self.assertEqual(cw_plot.data[0][0].tolist(), [2.7e9, 2.701e9])
        self.assertEqual(pulsed_plot.data[0][1].tolist(), [20.0, 21.0])
        self.assertEqual(detection_plot.data[0][0].tolist(), [0.0, 1e-9])
        self.assertFalse(cw_logic.cw_update_after_stop)
        self.assertFalse(pulsed_logic.pulsed_update_after_stop)

    def test_pulsed_save_writes_measurement_and_detection_data(self):
        snapshot = {
            "mode": "pulsed",
            "tag": "snapshot",
            "frequency_mhz": np.array([2700.0, 2701.0, 2702.0]),
            "counts": np.array([10.0, 11.0, 12.0]),
            "matrix": np.arange(9, dtype=float).reshape(3, 3),
            "detection_time_s": np.array([0.0, 1e-9, 2e-9]),
            "detection_counts": np.array([3.0, 4.0, 5.0]),
            "fit_x": np.array([]),
            "fit_y": np.array([]),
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
            draw_figure=ODMRDataLogic.draw_figure,
            _odmr_logic=lambda: SimpleNamespace(
                get_save_snapshot=lambda mode: snapshot
            ),
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            paths = ODMRDataLogic.save_odmr_data(
                fake, "pulsed", root_dir=temp_dir
            )
            self.assertEqual(set(paths), {"raw", "matrix", "detection"})
            self.assertTrue(all(os.path.isfile(path) for path in paths.values()))
            self.assertTrue(
                os.path.isfile(paths["raw"].rsplit(".", 1)[0] + ".png")
            )

        self.assertEqual(save_state.values, [True, False])

    def test_gaussian_fit_returns_dense_fit_and_peak_parameters(self):
        x_data = np.linspace(2700.0, 2710.0, 101)
        y_data = 100.0 - 20.0 * np.exp(
            -0.5 * ((x_data - 2705.0) / 0.6) ** 2
        )
        fake = SimpleNamespace(
            pulsedODMRLogic=SimpleNamespace(measurement_running=False),
            NumberOfPeaks=1,
            SelectGaussianFit=True,
            SelectLorentzianFit=False,
            update_TT=False,
        )

        fit_x, fit_y, result = ODMRLogic_holder.do_fit(fake, x_data, y_data)

        self.assertEqual(fit_x.size, x_data.size * 5)
        self.assertEqual(fit_y.size, fit_x.size)
        self.assertAlmostEqual(
            result.params["peak0_center"].value, 2705.0, places=2
        )


if __name__ == "__main__":
    unittest.main()
