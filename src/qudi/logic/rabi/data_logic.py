# -*- coding: utf-8 -*-

"""Persistence for Rabi measurements."""

import datetime

import matplotlib.pyplot as plt
import numpy as np
from PySide6 import QtCore

from qudi.core.connector import Connector
from qudi.core.module import LogicBase
from qudi.util.datastorage import TextDataStorage
from qudi.util.mutex import RecursiveMutex
from qudi.util.plot_style import plot_style


class RabiDataLogic(LogicBase):
    """Store Rabi measurement data and figures."""

    _rabi_logic = Connector(name="rabi_logic", interface="RabiLogic")

    sigSaveStateChanged = QtCore.Signal(bool)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._thread_lock = RecursiveMutex()
        self.last_saved_files_paths = {}

    def on_activate(self):
        """Initialize the data module."""
        self.last_saved_files_paths = {}

    def on_deactivate(self):
        """Release data-module state."""
        self.last_saved_files_paths = {}

    def save_rabi_data(
        self,
        tag="",
        colorscale_range=None,
        percentile_range=None,
        root_dir=None,
    ):
        """Save the current Rabi data and summary figure."""
        with self._thread_lock:
            if self.module_state() != "idle":
                self.log.error("Unable to save Rabi data while another save is in progress.")
                return None

            snapshot = self._rabi_logic().get_save_snapshot()
            if snapshot is None:
                self.log.error("Unable to save Rabi data. No data is available.")
                return None

            self.sigSaveStateChanged.emit(True)
            self.module_state.lock()
            try:
                storage = TextDataStorage(
                    root_dir=self.module_default_data_dir if root_dir is None else root_dir
                )
                timestamp = datetime.datetime.now()
                tag = str(tag or snapshot["tag"] or "").strip()
                suffix = f"_{tag}" if tag else ""

                raw_data = np.column_stack(
                    (snapshot["tau_ns"], snapshot["counts"])
                )
                detection_data = np.column_stack(
                    (
                        snapshot["detection_time_ns"],
                        snapshot["detection_counts"],
                    )
                )

                metadata = snapshot["metadata"]
                file_paths = {}
                file_paths["raw"], _, _ = storage.save_data(
                    raw_data,
                    timestamp=timestamp,
                    metadata=metadata,
                    nametag=f"Rabi_raw{suffix}",
                    column_headers=["Tau (ns)", "Count data (counts)"],
                )
                file_paths["detection"], _, _ = storage.save_data(
                    detection_data,
                    timestamp=timestamp,
                    metadata=metadata,
                    nametag=f"Rabi_detection{suffix}",
                    column_headers=["Detection time (ns)", "Detection counts (counts)"],
                )
                file_paths["matrix"], _, _ = storage.save_data(
                    snapshot["matrix"],
                    timestamp=timestamp,
                    metadata=metadata,
                    nametag=f"Rabi_matrix{suffix}",
                    column_headers="Image (columns is detection time, rows is tau)",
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
                plt.close(figure)

                self.last_saved_files_paths = file_paths
                self.log.info("Rabi data saved to:\n%s", storage.root_dir)
                return file_paths
            finally:
                self.module_state.unlock()
                self.sigSaveStateChanged.emit(False)

    @staticmethod
    def draw_figure(snapshot, colorscale_range=None, percentile_range=None):
        """Create the Rabi summary figure."""
        tau_ns = np.asarray(snapshot["tau_ns"], dtype=float)
        counts = np.asarray(snapshot["counts"], dtype=float)
        matrix = np.asarray(snapshot["matrix"], dtype=float)
        detection_time_ns = np.asarray(
            snapshot["detection_time_ns"], dtype=float
        )
        detection_counts = np.asarray(
            snapshot["detection_counts"], dtype=float
        )
        fit_x = np.asarray(snapshot["fit_x"], dtype=float)
        fit_y = np.asarray(snapshot["fit_y"], dtype=float)

        if colorscale_range is None:
            colorscale_range = (
                float(np.nanmin(matrix)),
                float(np.nanmax(matrix)),
            )
        else:
            colorscale_range = tuple(float(value) for value in colorscale_range)

        plt.style.use(plot_style)
        figure, (axis_mean, axis_matrix, axis_detection) = plt.subplots(
            nrows=3,
            ncols=1,
        )

        axis_mean.plot(tau_ns, counts, linestyle=":", linewidth=0.5)
        if fit_y.size and np.nanmax(fit_y) > 0:
            axis_mean.plot(fit_x, fit_y, marker="None")
        axis_mean.set_xlabel("Tau (ns)")
        axis_mean.set_ylabel("Fluorescence (counts)")

        matrix_plot = axis_matrix.imshow(
            matrix,
            cmap=plt.get_cmap("inferno"),
            origin="lower",
            vmin=colorscale_range[0],
            vmax=colorscale_range[1],
            extent=[
                float(np.nanmin(detection_time_ns)),
                float(np.nanmax(detection_time_ns)),
                float(np.nanmin(tau_ns)),
                float(np.nanmax(tau_ns)),
            ],
            aspect="auto",
            interpolation="nearest",
        )
        axis_matrix.set_xlabel("Detection time (ns)")
        axis_matrix.set_ylabel("Tau (ns)")

        axis_detection.plot(
            detection_time_ns,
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
