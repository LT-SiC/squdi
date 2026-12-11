# -*- coding: utf-8 -*-

"""
This file contains a gui for the Rabi.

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

import numpy as np
import os
import pyqtgraph as pg
import time

from PySide6 import QtCore, QtWidgets

from qudi.core.connector import Connector
from qudi.core.module import GuiBase
import qudi.util.uic as uic

from qudi.gui.rabi.connectors_and_set_default import (
    initialize_connections_and_defaultvalue as rabi_default_functions,
)


class RabiWindow(QtWidgets.QMainWindow):
    """ Create the Main Window based on the *.ui file. """

    def __init__(self):
        # Get the path to the *.ui file
        this_dir = os.path.dirname(__file__)
        ui_file = os.path.join(this_dir, 'ui_rabi_gui.ui')

        # Load it
        super().__init__()
        uic.loadUi(ui_file, self)

class RabiGUI(GuiBase, rabi_default_functions):

    ## declare connectors
    rabilogic = Connector(name="rabi_logic", interface="RabiLogic")
    data_logic = Connector(name="data_logic", interface="RabiDataLogic")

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


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
    
    def on_activate(self):
        """ Definition and initialisation of the GUI plus staring the measurement.
        """

        #self._setupcontrol_logic = self.setupcontrollogic() 
        #####################
        # Configuring the dock widgets
        # Use the inherited class 'CounterMainWindow' to create the GUI window
        self._mw = RabiWindow()
        self._rabi_logic = self.rabilogic()
        self._data_logic = self.data_logic()
        self.initialize_connections_and_defaultvalues()
        #outsource all the connectors into a second file, to keep the GUI file clean


        #connect the signals:
        self._rabi_logic.sigRabiPlotsUpdated.connect(
            self.update_plots, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self._rabi_logic.SigClock.connect(
            self.Update_Runtime, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self._rabi_logic.sigSaveRequested.connect(
            self.save_rabi_data, QtCore.Qt.ConnectionType.QueuedConnection
        )
        
        #################### setup graphics for rabi
        self.rabi_matrix_image = pg.ImageItem(
                    np.random.rand(40, 20),
                    axisOrder='row-major')

        self.rabi_matrix_image.setRect(QtCore.QRectF(
            #self._rabi_logic.mw_starts[0],
            70,
            0,
            #self._rabi_logic.mw_stops[0] - self._rabi_logic.mw_starts[0],
            40,
            #self._rabi_logic.number_of_lines
            20
        ))
        self.rabi_data_image = pg.PlotDataItem(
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

        self.rabi_data_image_fit = pg.PlotDataItem(
                                            np.arange(20),
                                            np.arange(20),
                                            pen=pg.mkPen("c"))

        self.rabi_detect_image = pg.PlotDataItem(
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

        self.rabi_detect_fit_image = pg.PlotDataItem(
                                            np.arange(20),
                                            np.arange(20),
                                            pen=pg.mkPen("c"))

        # Add the display item to the xy and xz ViewWidget, which was defined in the UI file.
        self._mw.rabi_data_PlotWidget.addItem(self.rabi_data_image)
        self._mw.rabi_data_PlotWidget.addItem(self.rabi_data_image_fit)
        self._mw.rabi_data_PlotWidget.setLabel(axis='left', text='Counts', units='Counts')
        self._mw.rabi_data_PlotWidget.setLabel(axis='bottom', text='Tau', units='s')
        self._mw.rabi_data_PlotWidget.showGrid(x=True, y=True, alpha=0.8)

        self._mw.rabi_detect_PlotWidget.addItem(self.rabi_detect_image)
        self._mw.rabi_detect_PlotWidget.setLabel(axis='left', text='Counts', units='Counts')
        self._mw.rabi_detect_PlotWidget.setLabel(axis='bottom', text='Time', units='s')
        self._mw.rabi_detect_PlotWidget.showGrid(x=True, y=True, alpha=0.8)

        self._mw.rabi_matrix_PlotWidget.addItem(self.rabi_matrix_image)
        self._mw.rabi_matrix_PlotWidget.setLabel(axis='left', text='Tau', units='s')
        self._mw.rabi_matrix_PlotWidget.setLabel(axis='bottom', text='Time', units='s')

        # Get the colorscales at set LUT
        color_map = pg.colormap.get("inferno")
        if color_map is None:
            raise RuntimeError("Unable to load the inferno pyqtgraph colormap.")
        self.rabi_matrix_image.setColorMap(color_map)

        # Configuration of the Colorbar
        self.scan_cb = pg.ColorBarItem(
            values=(0, 100000),
            colorMap=color_map,
            label="Counts",
        )
        self.scan_cb.setImageItem(self.rabi_matrix_image)

        #adding colorbar to ViewWidget
        self._mw.rabi_cb_PlotWidget.addItem(self.scan_cb)
        self._mw.rabi_cb_PlotWidget.hideAxis('bottom')
        self._mw.rabi_cb_PlotWidget.hideAxis('left')
        self._mw.rabi_cb_PlotWidget.setLabel('right', 'Counts', units='c')

        # Connect the buttons and inputs for colorbar
        self._mw.rabi_cb_manual_RadioButton.clicked.connect(self.update_colorbar)
        self._mw.rabi_cb_centiles_RadioButton.clicked.connect(self.update_colorbar)
        self._mw.rabi_cb_low_percentile_DoubleSpinBox.valueChanged.connect(self.update_colorbar)
        self._mw.rabi_cb_high_percentile_DoubleSpinBox.valueChanged.connect(self.update_colorbar)
        self._mw.rabi_cb_min_DoubleSpinBox.valueChanged.connect(self.update_colorbar)
        self._mw.rabi_cb_max_DoubleSpinBox.valueChanged.connect(self.update_colorbar)
        self.cb_min = self._rabi_logic.rabi_cb_low_percentile
        self.cb_max = self._rabi_logic.rabi_cb_high_percentile
        self.show()

    def on_deactivate(self):
        """ Deactivate the module properly.
        """
        self.disconnect_all()
        
        self._rabi_logic.sigRabiPlotsUpdated.disconnect(self.update_plots)
        self._rabi_logic.SigClock.disconnect(self.Update_Runtime)
        self._rabi_logic.sigSaveRequested.disconnect(self.save_rabi_data)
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
            QtCore.Qt.DockWidgetArea.LeftDockWidgetArea,
            self._mw.adjustDockWidget,
        )
        self._mw.addDockWidget(
            QtCore.Qt.DockWidgetArea.RightDockWidgetArea,
            self._mw.plotDockWidget,
        )

    def update_colorbar(self, source=None):
        snapshot = source if isinstance(source, dict) else None
        if self._mw.rabi_cb_centiles_RadioButton.isChecked():
            low_centile = self._mw.rabi_cb_low_percentile_DoubleSpinBox.value()
            high_centile = self._mw.rabi_cb_high_percentile_DoubleSpinBox.value()

            matrix = (
                np.asarray(snapshot["matrix"], dtype=float)
                if snapshot is not None
                else np.asarray(self._rabi_logic.scanmatrix, dtype=float)
            )
            if matrix.size == 0 or not np.isfinite(matrix).any():
                return
            finite_matrix = matrix[np.isfinite(matrix)]
            self.cb_min = float(np.percentile(finite_matrix, low_centile))
            self.cb_max = float(np.percentile(finite_matrix, high_centile))
        else:
            self.cb_min = self._mw.rabi_cb_min_DoubleSpinBox.value()
            self.cb_max = self._mw.rabi_cb_max_DoubleSpinBox.value()

        self.scan_cb.setLevels(low=self.cb_min, high=self.cb_max)
        self._mw.rabi_cb_PlotWidget.update()
        matrix = (
            snapshot["matrix"]
            if snapshot is not None
            else np.asarray(self._rabi_logic.scanmatrix, dtype=float)
        )
        self.rabi_matrix_image.setImage(
            image=matrix,
            axisOrder="row-major",
            levels=(self.cb_min, self.cb_max),
        )

    def update_plots(self, snapshot):
        if self._rabi_logic.measurement_running or self._rabi_logic.update_after_stop:
            rabi_data_x = snapshot["tau_ns"]
            rabi_data_y = snapshot["counts"]
            rabi_matrix = snapshot["matrix"]
            rabi_detect_x = snapshot["detection_time_s"]
            rabi_detect_y = snapshot["detection_counts"]
            if (
                rabi_matrix.ndim != 2
                or rabi_matrix.size == 0
                or rabi_data_x.size != rabi_data_y.size
                or rabi_detect_x.size != rabi_detect_y.size
            ):
                return

            self.rabi_data_image.setData(rabi_data_x, rabi_data_y)
            self.rabi_detect_image.setData(rabi_detect_x, rabi_detect_y)
            self._mw.rabi_data_PlotWidget.removeItem(self.rabi_data_image_fit)
            self._rabi_logic.update_after_stop=False

            if self._rabi_logic.rabi_PerformFit:
                self._rabi_logic.do_fit(self._rabi_logic.tau_duration,self._rabi_logic.data,self._rabi_logic.rabi_FitFunction)
                self._mw.rabi_FitResults_TextBrowser.setText(self._rabi_logic.rabi_FitParams)
                self._mw.rabi_data_PlotWidget.addItem(self.rabi_data_image_fit)
                self.rabi_data_image_fit.setData(np.array(self._rabi_logic.interpolated_x_data/1e9, dtype=float),np.array(self._rabi_logic.fit_data, dtype=float))

            if rabi_detect_x.size > 1 and rabi_data_x.size > 1:
                self.rabi_matrix_image.setRect(
                    QtCore.QRectF(
                        float(rabi_detect_x[0]),
                        float(rabi_data_x[0]),
                        float(rabi_detect_x[-1] - rabi_detect_x[0]),
                        float(rabi_data_x[-1] - rabi_data_x[0]),
                    )
                )
            self.rabi_matrix_image.setImage(
                image=rabi_matrix,
                axisOrder='row-major',
                levels=(self.cb_min, self.cb_max)
            )

    def save_rabi_data(self):
        """Save the current Rabi measurement through the data logic."""
        percentile_range = None
        colorscale_range = None
        if self._mw.rabi_cb_centiles_RadioButton.isChecked():
            percentile_range = (
                self._mw.rabi_cb_low_percentile_DoubleSpinBox.value(),
                self._mw.rabi_cb_high_percentile_DoubleSpinBox.value(),
            )
        else:
            colorscale_range = (
                self._mw.rabi_cb_min_DoubleSpinBox.value(),
                self._mw.rabi_cb_max_DoubleSpinBox.value(),
            )
        self._data_logic().save_rabi_data(
            tag=self._rabi_logic.rabi_Filename,
            colorscale_range=colorscale_range,
            percentile_range=percentile_range,
        )

    def Toggle_units_CheckBox_StateChanged(self,on):
        if on==2:#Amp
            self._mw.label_121.setText("Power (Amp)")
            self._mw.label_124.setText("Power (Amp)")
            self._mw.label_132.setText("Power (Amp)")
            self._mw.label.setText("Powers (Amp)")
        else:
            self._mw.label_121.setText("Power (dBm)")
            self._mw.label_124.setText("Power (dBm)")
            self._mw.label_132.setText("Power (dBm)")
            self._mw.label.setText("Powers (dBm)") 

        
        self._mw.rabi_MW1_Power_LineEdit.setText(str(self._rabi_logic.rabi_MW1_Power))
        self._mw.rabi_MW2_Power_LineEdit.setText(str(self._rabi_logic.rabi_MW2_Power))
        self._mw.rabi_MW3_Power_LineEdit.setText(str(self._rabi_logic.rabi_MW3_Power))
        self._mw.rabi_MW4_Power_LineEdit.setText(str(self._rabi_logic.rabi_MW4_Power))
        self._mw.rabi_MW5_Power_LineEdit.setText(str(self._rabi_logic.rabi_MW5_Power))

    def Update_Runtime(self):
        if self._rabi_logic.measurement_running:
            runtime=time.time()-self._rabi_logic.starting_time
            hours=int(runtime//3600)
            minutes=int((runtime//60)%60)
            secs=int(runtime%60)
            #time_str=str(runtime).split(".")
            self._mw.rabi_Runtime_Label.setText(f"{hours} h {minutes} m {secs} s")
