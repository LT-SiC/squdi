# -*- coding: utf-8 -*-

"""
This file contains a gui for the ODMR.

Qudi is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

Qudi is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with Qudi. If not, see <http://www.gnu.org/licenses/>.

Copyright (c) the Qudi Developers. See the COPYRIGHT.txt file at the
top-level directory of this distribution and at <https://github.com/Ulm-IQO/qudi/>
"""

import os
import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from qudi.core.connector import Connector
from qudi.core.module import GuiBase
import qudi.util.uic as uic
from qudi.gui.odmr.connectors_and_setdefault import (
    initialize_connections_and_defaultvalues,
)


class ODMRWindow(QtWidgets.QMainWindow):
    """ Create the Main Window based on the *.ui file. """

    def __init__(self):
        # Get the path to the *.ui file
        this_dir = os.path.dirname(__file__)
        ui_file = os.path.join(this_dir, 'ui_ODMR_gui.ui')

        # Load it
        super().__init__()
        uic.loadUi(ui_file, self)

class OdmrGui(GuiBase):

    odmr_logic = Connector(name="odmr_logic", interface="ODMRLogic_holder")
    data_logic = Connector(
        name="data_logic", interface="ODMRDataLogic", optional=True
    )
    initialize_connections_and_defaultvalues = (
        initialize_connections_and_defaultvalues
    )

    # sigA1 = QtCore.Signal(bool)
    # sigA2 = QtCore.Signal(bool)
    # sigRepump = QtCore.Signal(bool)
    # sigGreen = QtCore.Signal(bool)
    # sigMW1ON = QtCore.Signal(bool)
    # sigMW2ON = QtCore.Signal(bool)
    # sigMW3ON = QtCore.Signal(bool)
    # sigSetPower = QtCore.Signal(bool)
    # sigPDzero = QtCore.Signal(bool)
    # sigAutofocus = QtCore.Signal(bool)
    # sigFlipMirror = QtCore.Signal(bool)


    def on_activate(self):
        """ Definition and initialisation of the GUI plus staring the measurement.
        """

        #self._setupcontrol_logic = self.setupcontrollogic() 
        #####################
        # Configuring the dock widgets
        # Use the inherited class 'CounterMainWindow' to create the GUI window
        self._mw = ODMRWindow()
        self._odmr_logic= self.odmr_logic()
        self._data_logic = self.data_logic()
        self.initialize_connections_and_defaultvalues()

        #connect the signals:
        self._odmr_logic.sigOdmrPlotsUpdated.connect(
            self.update_plots, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self._odmr_logic.SigClock.connect(
            self.Update_Runtime, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self._odmr_logic.sigSaveRequested.connect(
            self.save_odmr_data, QtCore.Qt.ConnectionType.QueuedConnection
        )
        if self._data_logic is not None:
            self._data_logic.sigSaveStateChanged.connect(self._set_save_enabled)
        else:
            self._mw.cw_Save_Button.setEnabled(False)
            self._mw.pulsed_Save_Button.setEnabled(False)
            self.log.warning(
                "ODMR saving is disabled because no ODMRDataLogic is connected."
            )
        
        # Get the colorscales at set LUT
        color_map = pg.colormap.get("inferno")
        if color_map is None:
            raise RuntimeError("Unable to load the inferno pyqtgraph colormap.")

        #################### setup graphics for cw ODMR
        self.cw_odmr_matrix_image = pg.ImageItem(
            #self._odmr_logic.odmr_plot_xy[:, self.display_channel],
            np.random.rand(40, 20),
            axisOrder='row-major')

        self.cw_odmr_matrix_image.setRect(QtCore.QRectF(
            70,
            0,
            40,
            20
        ))

        self.cw_odmr_image = pg.PlotDataItem(
                                          np.arange(20),
                                          np.arange(20),
                                          pen=pg.mkPen(
                                              pg.mkColor(255, 255, 255),
                                              style=QtCore.Qt.PenStyle.DotLine,
                                          ),
                                          symbol='o',
                                          symbolPen=pg.mkColor(255, 255, 255),
                                          symbolBrush=pg.mkColor(255, 255, 255),
                                          symbolSize=7)

        self.cw_odmr_image_fit = pg.PlotDataItem(
                                            np.arange(20),
                                            np.arange(20),
                                            pen=pg.mkPen(pg.mkColor(255, 0, 0), style=QtCore.Qt.SolidLine)
                                            )

        # Add the display item to the xy and xz ViewWidget, which was defined in the UI file.
        self._mw.cw_odmr_PlotWidget.addItem(self.cw_odmr_image)
        self._mw.cw_odmr_PlotWidget.addItem(self.cw_odmr_image_fit)
        self._mw.cw_odmr_PlotWidget.setLabel(axis='left', text='Counts', units='Counts')
        self._mw.cw_odmr_PlotWidget.setLabel(axis='bottom', text='Frequency', units='Hz')
        self._mw.cw_odmr_PlotWidget.showGrid(x=True, y=True, alpha=0.8)



        self._mw.cw_odmr_matrix_PlotWidget.addItem(self.cw_odmr_matrix_image)
        self._mw.cw_odmr_matrix_PlotWidget.setLabel(axis='left', text='Matrix Lines', units='#')
        self._mw.cw_odmr_matrix_PlotWidget.setLabel(axis='bottom', text='Frequency', units='Hz')

        self.cw_odmr_matrix_image.setColorMap(color_map)

        # Configuration of the Colorbar
        self.cw_odmr_scan_cb = pg.ColorBarItem(
            values=(0, 100000), colorMap=color_map, label="Counts"
        )
        self.cw_odmr_scan_cb.setImageItem(self.cw_odmr_matrix_image)

        #adding colorbar to ViewWidget
        self._mw.cw_odmr_cb_PlotWidget.addItem(self.cw_odmr_scan_cb)
        self._mw.cw_odmr_cb_PlotWidget.hideAxis('bottom')
        self._mw.cw_odmr_cb_PlotWidget.hideAxis('left')
        self._mw.cw_odmr_cb_PlotWidget.setLabel('right', 'Counts', units='c')

        # Connect the buttons and inputs for colorbar
        self._mw.cw_odmr_cb_manual_RadioButton.clicked.connect(self.update_cw_colorbar)
        self._mw.cw_odmr_cb_centiles_RadioButton.clicked.connect(self.update_cw_colorbar)
        self._mw.cw_odmr_cb_low_percentile_DoubleSpinBox.valueChanged.connect(self.update_cw_colorbar)
        self._mw.cw_odmr_cb_high_percentile_DoubleSpinBox.valueChanged.connect(self.update_cw_colorbar)
        self._mw.cw_odmr_cb_min_DoubleSpinBox.valueChanged.connect(self.update_cw_colorbar)
        self._mw.cw_odmr_cb_max_DoubleSpinBox.valueChanged.connect(self.update_cw_colorbar)
        self.cw_cb_min = self._odmr_logic.ODMRLogic.cw_odmr_cb_low_percentile
        self.cw_cb_max = self._odmr_logic.ODMRLogic.cw_odmr_cb_high_percentile


        #################### setup graphics for pulsed ODMR  ####################
        self.pulsed_odmr_matrix_image = pg.ImageItem(
                    np.random.rand(40, 20),
                    axisOrder='row-major')

        self.pulsed_odmr_matrix_image.setRect(QtCore.QRectF(
            70,
            0,
            40,
            20
        ))
        self.pulsed_odmr_data_image = pg.PlotDataItem(
                                        np.arange(20),
                                        np.arange(20),
                                        pen=pg.mkPen(
                                            pg.mkColor(255, 255, 255),
                                            style=QtCore.Qt.PenStyle.DotLine,
                                        ),
                                        symbol='o',
                                        symbolPen=pg.mkColor(255, 255, 255),
                                        symbolBrush=pg.mkColor(255, 255, 255),
                                        symbolSize=7)

        self.pulsed_odmr_data_image_fit = pg.PlotDataItem(
                                            #self._odmr_logic.odmr_fit_x,
                                            np.arange(20),
                                            #self._odmr_logic.odmr_fit_y,
                                            np.arange(20),
                                            pen=pg.mkPen(
                                                pg.mkColor(255, 0, 0)
                                            ))

        self.pulsed_odmr_detect_image = pg.PlotDataItem(
                                        #self._odmr_logic.odmr_plot_x,
                                        np.arange(20),
                                        #self._odmr_logic.odmr_plot_y[self.display_channel],
                                        np.arange(20),
                                        pen=pg.mkPen(
                                            pg.mkColor(255, 255, 255),
                                            style=QtCore.Qt.PenStyle.DotLine,
                                        ),
                                        symbol='o',
                                        symbolPen=pg.mkColor(255, 255, 255),
                                        symbolBrush=pg.mkColor(255, 255, 255),
                                        symbolSize=7)

        self.odmr_detect_fit_image = pg.PlotDataItem(
                                            #self._odmr_logic.odmr_fit_x,
                                            np.arange(20),
                                            #self._odmr_logic.odmr_fit_y,
                                            np.arange(20),
                                            pen=pg.mkPen(
                                                pg.mkColor(255, 0, 0)
                                            ))

        # Add the display item to the xy and xz ViewWidget, which was defined in the UI file.
        self._mw.pulsed_odmr_data_PlotWidget.addItem(self.pulsed_odmr_data_image)
        self._mw.pulsed_odmr_data_PlotWidget.addItem(self.pulsed_odmr_data_image_fit)
        self._mw.pulsed_odmr_data_PlotWidget.setLabel(axis='left', text='Counts', units='Counts')
        self._mw.pulsed_odmr_data_PlotWidget.setLabel(axis='bottom', text='Frequency', units='Hz')
        self._mw.pulsed_odmr_data_PlotWidget.showGrid(x=True, y=True, alpha=0.8)

        self._mw.pulsed_odmr_detect_PlotWidget.addItem(self.pulsed_odmr_detect_image)
        self._mw.pulsed_odmr_detect_PlotWidget.setLabel(axis='left', text='Counts', units='Counts')
        self._mw.pulsed_odmr_detect_PlotWidget.setLabel(axis='bottom', text='time', units='s')
        self._mw.pulsed_odmr_detect_PlotWidget.showGrid(x=True, y=True, alpha=0.8)

        self._mw.pulsed_odmr_matrix_PlotWidget.addItem(self.pulsed_odmr_matrix_image)
        self._mw.pulsed_odmr_matrix_PlotWidget.setLabel(axis='left', text='Matrix Lines', units='#')
        self._mw.pulsed_odmr_matrix_PlotWidget.setLabel(axis='bottom', text='Frequency', units='Hz')

        self.pulsed_odmr_matrix_image.setColorMap(color_map)

        self.pulsed_odmr_scan_cb = pg.ColorBarItem(
            values=(0, 100000), colorMap=color_map, label="Counts"
        )
        self.pulsed_odmr_scan_cb.setImageItem(self.pulsed_odmr_matrix_image)

        #adding colorbar to ViewWidget
        self._mw.pulsed_odmr_cb_PlotWidget.addItem(self.pulsed_odmr_scan_cb)
        self._mw.pulsed_odmr_cb_PlotWidget.hideAxis('bottom')
        self._mw.pulsed_odmr_cb_PlotWidget.hideAxis('left')
        self._mw.pulsed_odmr_cb_PlotWidget.setLabel('right', 'Counts', units='c')

        # Connect the buttons and inputs for colorbar
        self._mw.pulsed_odmr_cb_manual_RadioButton.clicked.connect(self.update_pulsed_colorbar)
        self._mw.pulsed_odmr_cb_centiles_RadioButton.clicked.connect(self.update_pulsed_colorbar)
        self._mw.pulsed_odmr_cb_low_percentile_DoubleSpinBox.valueChanged.connect(self.update_pulsed_colorbar)
        self._mw.pulsed_odmr_cb_high_percentile_DoubleSpinBox.valueChanged.connect(self.update_pulsed_colorbar)
        self._mw.pulsed_odmr_cb_min_DoubleSpinBox.valueChanged.connect(self.update_pulsed_colorbar)
        self._mw.pulsed_odmr_cb_max_DoubleSpinBox.valueChanged.connect(self.update_pulsed_colorbar)
        self.pulsed_cb_min = self._odmr_logic.pulsedODMRLogic.pulsed_odmr_cb_low_percentile
        self.pulsed_cb_max = self._odmr_logic.pulsedODMRLogic.pulsed_odmr_cb_high_percentile
        self._cw_snapshot = None
        self._pulsed_snapshot = None
        self.show()



    def on_deactivate(self):
        """ Deactivate the module properly.
        """
        self.disconnect_all()
        self._odmr_logic.sigOdmrPlotsUpdated.disconnect(self.update_plots)
        self._odmr_logic.SigClock.disconnect(self.Update_Runtime)
        self._odmr_logic.sigSaveRequested.disconnect(self.save_odmr_data)
        if self._data_logic is not None:
            self._data_logic.sigSaveStateChanged.disconnect(
                self._set_save_enabled
            )
        self._mw.close()

    def show(self):
        """Make window visible and put it above all other windows.
        """
        QtWidgets.QMainWindow.show(self._mw)
        self._mw.activateWindow()
        self._mw.raise_()
    
    def restoreDefaultView(self):
        """ Restore the arrangement of DockWidgets to the default
        """
        # Show any hidden dock widgets
        self._mw.adjustDockWidget.show()
        self._mw.plotDockWidget.show()

        # re-dock any floating dock widgets
        self._mw.adjustDockWidget.setFloating(False)
        self._mw.plotDockWidget.setFloating(False)

        # Arrange docks widgets
        self._mw.addDockWidget(
            QtCore.Qt.DockWidgetArea.LeftDockWidgetArea, self._mw.adjustDockWidget
        )
        self._mw.addDockWidget(
            QtCore.Qt.DockWidgetArea.RightDockWidgetArea, self._mw.plotDockWidget
        )


    def update_cw_colorbar(self):
        if self._cw_snapshot is None:
            return
        matrix = np.asarray(self._cw_snapshot["matrix"], dtype=float)
        if self._mw.cw_odmr_cb_centiles_RadioButton.isChecked():
            low_centile = self._mw.cw_odmr_cb_low_percentile_DoubleSpinBox.value()
            high_centile = self._mw.cw_odmr_cb_high_percentile_DoubleSpinBox.value()
            finite_matrix = matrix[np.isfinite(matrix)]
            if finite_matrix.size == 0:
                return
            self.cw_cb_min = float(np.percentile(finite_matrix, low_centile))
            self.cw_cb_max = float(np.percentile(finite_matrix, high_centile))
        else:
            self.cw_cb_min = self._mw.cw_odmr_cb_min_DoubleSpinBox.value()
            self.cw_cb_max = self._mw.cw_odmr_cb_max_DoubleSpinBox.value()

        self.cw_odmr_scan_cb.setLevels(low=self.cw_cb_min, high=self.cw_cb_max)
        self._mw.cw_odmr_cb_PlotWidget.update()
        self.cw_odmr_matrix_image.setImage(
            image=matrix,
            axisOrder="row-major",
            levels=(self.cw_cb_min, self.cw_cb_max),
        )

    def update_pulsed_colorbar(self):
        if self._pulsed_snapshot is None:
            return
        matrix = np.asarray(self._pulsed_snapshot["matrix"], dtype=float)
        if self._mw.pulsed_odmr_cb_centiles_RadioButton.isChecked():
            low_centile = self._mw.pulsed_odmr_cb_low_percentile_DoubleSpinBox.value()
            high_centile = self._mw.pulsed_odmr_cb_high_percentile_DoubleSpinBox.value()
            finite_matrix = matrix[np.isfinite(matrix)]
            if finite_matrix.size == 0:
                return
            self.pulsed_cb_min = float(np.percentile(finite_matrix, low_centile))
            self.pulsed_cb_max = float(np.percentile(finite_matrix, high_centile))
        else:
            self.pulsed_cb_min = self._mw.pulsed_odmr_cb_min_DoubleSpinBox.value()
            self.pulsed_cb_max = self._mw.pulsed_odmr_cb_max_DoubleSpinBox.value()

        self.pulsed_odmr_scan_cb.setLevels(
            low=self.pulsed_cb_min, high=self.pulsed_cb_max
        )
        self._mw.pulsed_odmr_cb_PlotWidget.update()
        self.pulsed_odmr_matrix_image.setImage(
            image=matrix,
            axisOrder="row-major",
            levels=(self.pulsed_cb_min, self.pulsed_cb_max),
        )

    def update_plots(self, snapshot):
        if not isinstance(snapshot, dict):
            return
        mode = snapshot.get("mode")
        frequency = np.asarray(snapshot.get("frequency_mhz", []), dtype=float)
        counts = np.asarray(snapshot.get("counts", []), dtype=float)
        matrix = np.asarray(snapshot.get("matrix", []), dtype=float)
        if (
            matrix.ndim != 2
            or matrix.size == 0
            or frequency.size != counts.size
            or frequency.size == 0
        ):
            return

        if mode == "cw":
            self._cw_snapshot = snapshot
            logic = self._odmr_logic.ODMRLogic
            if not (
                snapshot["measurement_running"]
                or snapshot["update_after_stop"]
                or logic.cw_PerformFit
            ):
                return
            self.cw_odmr_image.setData(frequency * 1e6, counts)
            self._mw.cw_odmr_PlotWidget.removeItem(self.cw_odmr_image_fit)
            if logic.cw_PerformFit:
                fit_x, fit_y, fit_result = self._odmr_logic.do_fit(
                    frequency, counts
                )
                logic.x_fit = fit_x.copy()
                logic.y_fit = fit_y.copy()
                logic.fit_result = fit_result
                self._mw.cw_odmr_PlotWidget.addItem(self.cw_odmr_image_fit)
                self.cw_odmr_image_fit.setData(fit_x * 1e6, fit_y)
                self._mw.cw_Contrast_Fit_Label.setText(
                    self._odmr_logic.Contrast_Fit
                )
                self._mw.cw_Linewidths_Fit_Label.setText(
                    self._odmr_logic.Linewidths_Fit
                )
                self._mw.cw_Frequencies_Fit_Label.setText(
                    self._odmr_logic.Frequencies_Fit
                )
            if frequency.size > 1:
                self.cw_odmr_matrix_image.setRect(
                    QtCore.QRectF(
                        float(frequency[0] * 1e6),
                        0,
                        float((frequency[-1] - frequency[0]) * 1e6),
                        matrix.shape[0],
                    )
                )
            self.update_cw_colorbar()
            logic.cw_update_after_stop = False
        elif mode == "pulsed":
            self._pulsed_snapshot = snapshot
            logic = self._odmr_logic.pulsedODMRLogic
            if not (
                snapshot["measurement_running"]
                or snapshot["update_after_stop"]
                or logic.pulsed_PerformFit
            ):
                return
            self.pulsed_odmr_data_image.setData(frequency * 1e6, counts)
            self._mw.pulsed_odmr_data_PlotWidget.removeItem(
                self.pulsed_odmr_data_image_fit
            )
            detection_x = np.asarray(
                snapshot["detection_time_s"], dtype=float
            )
            detection_y = np.asarray(
                snapshot["detection_counts"], dtype=float
            )
            if detection_x.size == detection_y.size:
                self.pulsed_odmr_detect_image.setData(detection_x, detection_y)
            if logic.pulsed_PerformFit:
                fit_x, fit_y, fit_result = self._odmr_logic.do_fit(
                    frequency, counts
                )
                logic.x_fit = fit_x.copy()
                logic.y_fit = fit_y.copy()
                logic.fit_result = fit_result
                self._mw.pulsed_odmr_data_PlotWidget.addItem(
                    self.pulsed_odmr_data_image_fit
                )
                self.pulsed_odmr_data_image_fit.setData(fit_x * 1e6, fit_y)
                self._mw.pulsed_Contrast_Fit_Label.setText(
                    self._odmr_logic.Contrast_Fit
                )
                self._mw.pulsed_Linewidths_Fit_Label.setText(
                    self._odmr_logic.Linewidths_Fit
                )
                self._mw.pulsed_Frequencies_Fit_Label.setText(
                    self._odmr_logic.Frequencies_Fit
                )
            if frequency.size > 1:
                self.pulsed_odmr_matrix_image.setRect(
                    QtCore.QRectF(
                        float(frequency[0] * 1e6),
                        0,
                        float((frequency[-1] - frequency[0]) * 1e6),
                        matrix.shape[0],
                    )
                )
            self.update_pulsed_colorbar()
            logic.pulsed_update_after_stop = False

    def save_odmr_data(self, mode, tag):
        data_logic = self._data_logic
        if data_logic is None:
            raise RuntimeError(
                "ODMR saving requires an ODMRDataLogic module connection."
            )
        if mode == "cw":
            percentile_range = None
            colorscale_range = None
            if self._mw.cw_odmr_cb_centiles_RadioButton.isChecked():
                percentile_range = (
                    self._mw.cw_odmr_cb_low_percentile_DoubleSpinBox.value(),
                    self._mw.cw_odmr_cb_high_percentile_DoubleSpinBox.value(),
                )
            else:
                colorscale_range = (
                    self._mw.cw_odmr_cb_min_DoubleSpinBox.value(),
                    self._mw.cw_odmr_cb_max_DoubleSpinBox.value(),
                )
        elif mode == "pulsed":
            percentile_range = None
            colorscale_range = None
            if self._mw.pulsed_odmr_cb_centiles_RadioButton.isChecked():
                percentile_range = (
                    self._mw.pulsed_odmr_cb_low_percentile_DoubleSpinBox.value(),
                    self._mw.pulsed_odmr_cb_high_percentile_DoubleSpinBox.value(),
                )
            else:
                colorscale_range = (
                    self._mw.pulsed_odmr_cb_min_DoubleSpinBox.value(),
                    self._mw.pulsed_odmr_cb_max_DoubleSpinBox.value(),
                )
        else:
            raise ValueError(f'Unknown ODMR mode "{mode}".')
        data_logic.save_odmr_data(
            mode,
            tag=tag,
            colorscale_range=colorscale_range,
            percentile_range=percentile_range,
        )

    def _set_save_enabled(self, saving):
        self._mw.cw_Save_Button.setEnabled(not saving)
        self._mw.pulsed_Save_Button.setEnabled(not saving)
    
    def pulsed_Toggle_units_CheckBox_StateChanged(self,on):
        if on==2:#Amp
            self._mw.label_121.setText("Power (Amp)")
            self._mw.label_124.setText("Power (Amp)")
            self._mw.label_132.setText("Power (Amp)")
            self._mw.label_65.setText("Powers (Amp)")
        else:
            self._mw.label_121.setText("Power (dBm)")
            self._mw.label_124.setText("Power (dBm)")
            self._mw.label_132.setText("Power (dBm)")
            self._mw.label_65.setText("Powers (dBm)") 

        
        self._mw.pulsed_MW1_Power_LineEdit.setText(str(self._odmr_logic.pulsedODMRLogic.pulsed_MW1_Power))
        self._mw.pulsed_MW2_Power_LineEdit.setText(str(self._odmr_logic.pulsedODMRLogic.pulsed_MW2_Power))
        self._mw.pulsed_MW3_Power_LineEdit.setText(str(self._odmr_logic.pulsedODMRLogic.pulsed_MW3_Power))
        self._mw.pulsed_MW4_Power_LineEdit.setText(str(self._odmr_logic.pulsedODMRLogic.pulsed_MW4_Power))
        self._mw.pulsed_MW5_Power_LineEdit.setText(str(self._odmr_logic.pulsedODMRLogic.pulsed_MW5_Power))
            

    def Update_Runtime(self):
        if self._odmr_logic.ODMRLogic.measurement_running:
            runtime=time.time()-self._odmr_logic.ODMRLogic.starting_time
            hours=int(runtime//3600)
            minutes=int((runtime//60)%60)
            secs=int(runtime%60)
            #time_str=str(runtime).split(".")
            self._mw.cw_Runtime_Label.setText(f"{hours} h {minutes} m {secs} s")

        elif self._odmr_logic.pulsedODMRLogic.measurement_running:
            runtime=time.time()-self._odmr_logic.pulsedODMRLogic.starting_time
            hours=int(runtime//3600)
            minutes=int((runtime//60)%60)
            secs=int(runtime%60)
            #time_str=str(runtime).split(".")
            self._mw.pulsed_Runtime_Label.setText(f"{hours} h {minutes} m {secs} s") 