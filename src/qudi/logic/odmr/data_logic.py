"""Persistence for CW and pulsed ODMR measurements."""

import datetime

import matplotlib.pyplot as plt
import numpy as np
from PySide6 import QtCore

from qudi.core.connector import Connector
from qudi.core.module import LogicBase
from qudi.util.datastorage import TextDataStorage
from qudi.util.mutex import RecursiveMutex
from qudi.util.plot_style import plot_style


class ODMRDataLogic(LogicBase):
    """Store ODMR measurement data and summary figures."""

    _odmr_logic = Connector(name="odmr_logic", interface="ODMRLogic_holder")

    sigSaveStateChanged = QtCore.Signal(bool)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._thread_lock = RecursiveMutex()
        self.last_saved_files_paths = {}

    def on_activate(self):
        self.last_saved_files_paths = {}

    def on_deactivate(self):
        self.last_saved_files_paths = {}

    def save_odmr_data(
        self,
        mode,
        tag="",
        colorscale_range=None,
        percentile_range=None,
        root_dir=None,
    ):
        """Save a copied measurement snapshot and its plot thumbnail."""
        if mode not in ("cw", "pulsed"):
            raise ValueError(f'Unknown ODMR mode "{mode}".')

        with self._thread_lock:
            if self.module_state() != "idle":
                self.log.error("Unable to save ODMR data while another save is in progress.")
                return None

            snapshot = self._odmr_logic().get_save_snapshot(mode)
            if snapshot is None:
                self.log.error("Unable to save ODMR data. No data is available.")
                return None

            self.sigSaveStateChanged.emit(True)
            self.module_state.lock()
            figure = None
            try:
                storage = TextDataStorage(
                    root_dir=(
                        self.module_default_data_dir if root_dir is None else root_dir
                    )
                )
                timestamp = datetime.datetime.now()
                tag = str(tag or snapshot["tag"] or "").strip()
                suffix = f"_{tag}" if tag else ""
                frequency = np.asarray(snapshot["frequency_mhz"], dtype=float)
                counts = np.asarray(snapshot["counts"], dtype=float)
                matrix = np.asarray(snapshot["matrix"], dtype=float)
                metadata = snapshot["metadata"]
                file_paths = {}

                file_paths["raw"], _, _ = storage.save_data(
                    np.column_stack((frequency, counts)),
                    timestamp=timestamp,
                    metadata=metadata,
                    nametag=f"ODMR_{mode}_raw{suffix}",
                    column_headers=["Frequency (MHz)", "Count data (counts)"],
                )
                file_paths["matrix"], _, _ = storage.save_data(
                    matrix,
                    timestamp=timestamp,
                    metadata=metadata,
                    nametag=f"ODMR_{mode}_matrix{suffix}",
                    column_headers="Rows are scan lines; columns are frequency points",
                )

                if mode == "pulsed":
                    detection_time_ns = (
                        np.asarray(snapshot["detection_time_s"], dtype=float) * 1e9
                    )
                    detection_counts = np.asarray(
                        snapshot["detection_counts"], dtype=float
                    )
                    file_paths["detection"], _, _ = storage.save_data(
                        np.column_stack((detection_time_ns, detection_counts)),
                        timestamp=timestamp,
                        metadata=metadata,
                        nametag=f"ODMR_pulsed_detection{suffix}",
                        column_headers=[
                            "Detection time (ns)",
                            "Detection counts (counts)",
                        ],
                    )

                figure = self.draw_figure(
                    snapshot,
                    colorscale_range=colorscale_range,
                    percentile_range=percentile_range,
                )
                storage.save_thumbnail(
                    figure,
                    file_path=file_paths["raw"].rsplit(".", 1)[0],
                )
                self.last_saved_files_paths = file_paths
                self.log.info("ODMR data saved to:\n%s", storage.root_dir)
                return file_paths
            finally:
                if figure is not None:
                    plt.close(figure)
                self.module_state.unlock()
                self.sigSaveStateChanged.emit(False)

    @staticmethod
    def draw_figure(snapshot, colorscale_range=None, percentile_range=None):
        """Create a CW or pulsed ODMR summary figure."""
        frequency = np.asarray(snapshot["frequency_mhz"], dtype=float)
        counts = np.asarray(snapshot["counts"], dtype=float)
        matrix = np.asarray(snapshot["matrix"], dtype=float)
        fit_x = np.asarray(snapshot["fit_x"], dtype=float)
        fit_y = np.asarray(snapshot["fit_y"], dtype=float)
        if colorscale_range is None:
            low = float(np.nanmin(matrix))
            high = float(np.nanmax(matrix))
        else:
            low, high = (float(value) for value in colorscale_range)

        plt.style.use(plot_style)
        if snapshot["mode"] == "pulsed":
            figure, (axis_mean, axis_matrix, axis_detection) = plt.subplots(
                nrows=3, ncols=1
            )
        else:
            figure, (axis_mean, axis_matrix) = plt.subplots(nrows=2, ncols=1)

        axis_mean.plot(frequency, counts, linestyle=":", linewidth=0.5)
        if fit_x.size and fit_y.size and np.nanmax(fit_y) > 0:
            axis_mean.plot(fit_x, fit_y, marker="None")
        axis_mean.set_ylabel("Fluorescence (counts)")
        axis_mean.set_xlabel("Frequency (MHz)")

        matrix_plot = axis_matrix.imshow(
            matrix,
            cmap=plt.get_cmap("inferno"),
            origin="lower",
            vmin=low,
            vmax=high,
            extent=[
                float(np.nanmin(frequency)),
                float(np.nanmax(frequency)),
                0,
                matrix.shape[0],
            ],
            aspect="auto",
            interpolation="nearest",
        )
        axis_matrix.set_xlabel("Frequency (MHz)")
        axis_matrix.set_ylabel("Scan #")

        if snapshot["mode"] == "pulsed":
            detection_time = (
                np.asarray(snapshot["detection_time_s"], dtype=float) * 1e9
            )
            detection_counts = np.asarray(
                snapshot["detection_counts"], dtype=float
            )
            axis_detection.plot(
                detection_time,
                detection_counts,
                linestyle=":",
                linewidth=0.5,
            )
            axis_detection.set_xlabel("Detection time (ns)")
            axis_detection.set_ylabel("Fluorescence (counts)")

        figure.subplots_adjust(right=0.8)
        colorbar_axis = figure.add_axes((0.85, 0.15, 0.02, 0.7))
        colorbar = figure.colorbar(matrix_plot, cax=colorbar_axis)
        colorbar.set_label("Fluorescence (counts)")
        colorbar.ax.tick_params(which="both", length=0)
        if percentile_range is not None:
            colorbar.ax.annotate(
                str(percentile_range[0]),
                xy=(-0.3, 0.0),
                xycoords="axes fraction",
                horizontalalignment="right",
                verticalalignment="center",
                rotation=90,
            )
            colorbar.ax.annotate(
                str(percentile_range[1]),
                xy=(-0.3, 1.0),
                xycoords="axes fraction",
                horizontalalignment="right",
                verticalalignment="center",
                rotation=90,
            )
        return figure
