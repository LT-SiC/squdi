#ODMR-Logic for mcas-module from Javid which combines AWG and ps and uses AWG as master.

import inspect
import logging
import time
import datetime

import matplotlib.pyplot as plt
import numpy as np
from PySide6 import QtCore, QtTest
from lmfit.models import ConstantModel, GaussianModel, LorentzianModel

from qudi.core.connector import Connector
from qudi.core.module import LogicBase
from qudi.logic.odmr.cw_ODMR_default_values_and_widget_functions import (
    cw_ODMR_default_values_and_widget_functions as cw_default,
)
from qudi.logic.odmr.pulsed_ODMR_default_values_and_widget_functions import (
    pulsed_ODMR_default_values_and_widget_functions as pulsed_default,
)
import qudi.logic.mcas.elements as E
import qudi.notebooks.UserScripts.helpers.snippets_awg as sna
from qudi.util.plot_style import plot_style

logger = logging.getLogger(__name__)

class ODMRLogic_holder(LogicBase):
    counter_device = Connector(name="counter_device", interface="TT")
    mcas_holder = Connector(name="mcas_holder", interface="McasDictHolderInterface")
    PLE_logic = Connector(
        name="ple_logic", interface="LaserScannerLogic", optional=True
    )

    # CHANNEL_APD0 = 1
    # CHANNEL_APD1 = 2
    # CHANNEL_DETECT = 2
    # CHANNEL_SEQUENCE = 3
    

    # time_tagger = counter_device().createTimeTagger()

    # print('time_tagger created')
    # print(time_tagger)
    # time_tagger.setTriggerLevel(0, 1)  #Supra
    # time_tagger.setTriggerLevel(1, 1)  #Supra
    # time_tagger.setTriggerLevel(2, 1)
    # time_tagger.setTriggerLevel(3, 1)
    # time_tagger.setTriggerLevel(4, 1)
    # time_tagger.setTriggerLevel(5, 1)
    # time_tagger.setTriggerLevel(6, 1)
    # time_tagger.setTriggerLevel(7, 1)

    #create the signals:
    sigOdmrPlotsUpdated = QtCore.Signal(object)
    sigSaveRequested = QtCore.Signal(str, str)
    SigClock = QtCore.Signal()
    SigCheckReady_Beacon = QtCore.Signal()
    sigFitPerformed = QtCore.Signal(str, str)

    SelectLorentzianFit:bool=False
    SelectGaussianFit:bool=True
    align_mode=False # set to true if we want to align the B field

    def on_activate(self):
        """
        Initialisation performed during activation of the module.
        """
        self._time_tagger = self.counter_device()
        self._awg = self.mcas_holder()
        self._PLE_logic = self.PLE_logic()
        self.stop_awg = self._awg.mcas_dict.stop_awgs
        self.pulsedODMRLogic = pulsedODMRLogic(self)
        self.ODMRLogic = ODMRLogic(self)
        self.SigCheckReady_Beacon.connect(
            self._readout, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self.Timer = RepeatedTimer(1, self.clock)
        self.CheckReady_Beacon = RepeatedTimer(1, self.CheckReady)

        self.Contrast_Fit: str = ""
        self.Frequencies_Fit: str = ""
        self.Linewidths_Fit: str = ""
        self.NumberOfPeaks: int = 1
        self.update_TT: bool = False
        self.x_fit = np.array([], dtype=float)
        self.y_fit = np.array([], dtype=float)
        return


    def on_deactivate(self):
        """
        Deinitialisation performed during deactivation of the module.
        """
        for timer_name in ("Timer", "CheckReady_Beacon"):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
        refocus_timer = getattr(
            getattr(self, "pulsedODMRLogic", None), "_refocus_timer", None
        )
        if refocus_timer is not None:
            refocus_timer.stop()
        stop_awg = getattr(self, "stop_awg", None)
        if stop_awg is not None:
            stop_awg()
        for logic, measurement_name in (
            (getattr(self, "ODMRLogic", None), "time_differences_cw"),
            (getattr(self, "pulsedODMRLogic", None), "time_differences"),
        ):
            measurement = getattr(logic, measurement_name, None)
            if measurement is not None:
                measurement.stop()
        self.SigCheckReady_Beacon.disconnect(self._readout)
        return

    def _readout(self):
        if self.ODMRLogic.measurement_running or self.ODMRLogic.syncing:
            self.ODMRLogic.data_readout()
        elif (
            self.pulsedODMRLogic.measurement_running
            or self.pulsedODMRLogic.syncing
        ):
            self.pulsedODMRLogic.data_readout()
    
    def clock(self):
        self.SigClock.emit()

    def CheckReady(self):
        self.SigCheckReady_Beacon.emit()

    def setup_time_tagger(self, **kwargs):
        return self._time_tagger.time_differences(**kwargs)

    def save_cw_odmr_data(self, tag=None, **_kwargs):
        self.sigSaveRequested.emit("cw", str(tag or ""))

    def save_pulsed_odmr_data(self, tag=None, **_kwargs):
        self.sigSaveRequested.emit("pulsed", str(tag or ""))

    def get_save_snapshot(self, mode):
        if mode == "cw":
            logic = self.ODMRLogic
        elif mode == "pulsed":
            logic = self.pulsedODMRLogic
        else:
            raise ValueError(f'Unknown ODMR mode "{mode}".')
        return logic.get_save_snapshot()

    def draw_cw_figure(self, count_data, freq_data, matrix_data, fit_freq_vals, fit_count_vals,cbar_range=None, percentile_range=None):
        """ Draw the summary figure to save with the data.

        @param: list cbar_range: (optional) [color_scale_min, color_scale_max].
                                 If not supplied then a default of data_min to data_max
                                 will be used.

        @param: list percentile_range: (optional) Percentile range of the chosen cbar_range.

        @return: fig fig: a matplotlib figure object to be saved to file.
        """
        fit_freq_vals = fit_freq_vals/1e6
        # If no colorbar range was given, take full range of data
        if cbar_range is None:
            cbar_range = np.array([np.min(matrix_data), np.max(matrix_data)])
        else:
            cbar_range = np.array(cbar_range)

        prefix = ['', 'k', 'M', 'G', 'T']
        prefix_index = 0

        # Rescale counts data with SI prefix
        while np.max(count_data) > 1000:
            count_data = count_data / 1000
            fit_count_vals = fit_count_vals / 1000
            prefix_index = prefix_index + 1

        counts_prefix = prefix[prefix_index]

        # Rescale frequency data with SI prefix
        prefix_index = 0

        while np.max(freq_data) > 1000:
            freq_data = freq_data / 1000
            fit_freq_vals = fit_freq_vals / 1000
            prefix_index = prefix_index + 1

        mw_prefix = prefix[prefix_index]

        # Rescale matrix counts data with SI prefix
        prefix_index = 0

        while np.max(matrix_data) > 1000:
            matrix_data = matrix_data / 1000
            cbar_range = cbar_range / 1000
            prefix_index = prefix_index + 1

        cbar_prefix = prefix[prefix_index]

        # Use qudi style
        plt.style.use(plot_style)

        # Create figure
        self.fig, (self.ax_mean, ax_matrix) = plt.subplots(nrows=2, ncols=1)
        self.ax_mean.plot(freq_data, count_data, linestyle=':', linewidth=0.5)

        # # Do not include fit curve if there is no fit calculated.
        if max(fit_count_vals) > 0:
            self.ax_mean.plot(fit_freq_vals, fit_count_vals, marker='None')
            # self.ax_mean.plot(fit_freq_vals/10**(3*prefix_index), fit_count_vals, marker='None')
            
    
        self.ax_mean.set_ylabel('Fluorescence (' + counts_prefix + 'counts)')
        self.ax_mean.set_xlim(np.min(freq_data), np.max(freq_data))

        matrixplot = ax_matrix.imshow(
            matrix_data,
            cmap=plt.get_cmap('inferno'),  # reference the right place in qd
            origin='lower',
            vmin=cbar_range[0],
            vmax=cbar_range[1],
            extent=[np.min(freq_data),
                    np.max(freq_data),
                    0,
                    np.shape(matrix_data)[0]
                    ],
            aspect='auto',
            interpolation='nearest')

        ax_matrix.set_xlabel('Frequency (' + mw_prefix + 'Hz)')
        ax_matrix.set_ylabel('Scan #')

        # Adjust subplots to make room for colorbar
        self.fig.subplots_adjust(right=0.8)

        # Add colorbar axis to figure
        cbar_ax = self.fig.add_axes([0.85, 0.15, 0.02, 0.7])

        # Draw colorbar
        cbar = self.fig.colorbar(matrixplot, cax=cbar_ax)
        cbar.set_label('Fluorescence (' + cbar_prefix + 'counts)')

        # remove ticks from colorbar for cleaner image
        cbar.ax.tick_params(which=u'both', length=0)

        # If we have percentile information, draw that to the figure
        if percentile_range is not None:
            cbar.ax.annotate(str(percentile_range[0]),
                             xy=(-0.3, 0.0),
                             xycoords='axes fraction',
                             horizontalalignment='right',
                             verticalalignment='center',
                             rotation=90
                             )
            cbar.ax.annotate(str(percentile_range[1]),
                             xy=(-0.3, 1.0),
                             xycoords='axes fraction',
                             horizontalalignment='right',
                             verticalalignment='center',
                             rotation=90
                             )
            cbar.ax.annotate('(percentile)',
                             xy=(-0.3, 0.5),
                             xycoords='axes fraction',
                             horizontalalignment='right',
                             verticalalignment='center',
                             rotation=90
                             )

        return self.fig

    def draw_pulsed_figure(self, freq_data, count_data, matrix_data, detection_time, detection_counts, fit_freq_vals, fit_count_vals, cbar_range=None, percentile_range=None):
        """ Draw the summary figure to save with the data.

        @param: list cbar_range: (optional) [color_scale_min, color_scale_max].
                                 If not supplied then a default of data_min to data_max
                                 will be used.

        @param: list percentile_range: (optional) Percentile range of the chosen cbar_range.

        @return: fig fig: a matplotlib figure object to be saved to file.
        """
        fit_freq_vals = fit_freq_vals/1e6
        # If no colorbar range was given, take full range of data
        if cbar_range is None:
            cbar_range = np.array([np.min(matrix_data), np.max(matrix_data)])
        else:
            cbar_range = np.array(cbar_range)

        prefix = ['', 'k', 'M', 'G', 'T']
        prefix_index = 0

        # Rescale counts data with SI prefix
        while np.max(count_data) > 1000:
            count_data = count_data / 1000
            fit_count_vals = fit_count_vals / 1000
            prefix_index = prefix_index + 1

        counts_prefix = prefix[prefix_index]

        # Rescale frequency data with SI prefix
        prefix_index = 0

        while np.max(freq_data) > 1000:
            freq_data = freq_data / 1000
            fit_freq_vals = fit_freq_vals / 1000
            prefix_index = prefix_index + 1

        mw_prefix = prefix[prefix_index]

        # Rescale matrix counts data with SI prefix
        prefix_index = 0

        while np.max(matrix_data) > 1000:
            matrix_data = matrix_data / 1000
            cbar_range = cbar_range / 1000
            prefix_index = prefix_index + 1

        cbar_prefix = prefix[prefix_index]

        # Use qudi style
        plt.style.use(plot_style)

        # Create figure
        fig, (ax_mean, ax_matrix, ax_detection) = plt.subplots(nrows=3, ncols=1)

        ax_mean.plot(freq_data, count_data, linestyle=':', linewidth=0.5)

        # Do not include fit curve if there is no fit calculated.
        if max(fit_count_vals) > 0:
            #ax_mean.plot(fit_freq_vals/10**(3*prefix_index), fit_count_vals, marker='None')
            ax_mean.plot(fit_freq_vals, fit_count_vals, marker='None')
        ax_mean.set_ylabel('Fluorescence (' + counts_prefix + 'counts)')
        ax_mean.set_xlim(np.min(freq_data), np.max(freq_data))
        matrixplot = ax_matrix.imshow(
            matrix_data,
            cmap=plt.get_cmap('inferno'),  # reference the right place in qd
            origin='lower',
            vmin=cbar_range[0],
            vmax=cbar_range[1],
            extent=[np.min(freq_data),
                    np.max(freq_data),
                    0,
                    np.shape(matrix_data)[0]
                    ],
            aspect='auto',
            interpolation='nearest')

        ax_matrix.set_xlabel('Frequency (' + mw_prefix + 'Hz)')
        ax_matrix.set_ylabel('Scan #')

        ax_detection.plot(detection_time, detection_counts, linestyle=':', linewidth=0.5)
        ax_detection.set_ylabel('Fluorescence (' + counts_prefix + 'counts)')
        ax_detection.set_xlim(np.min(detection_time), np.max(detection_time))

        # Adjust subplots to make room for colorbar
        fig.subplots_adjust(right=0.8)

        # Add colorbar axis to figure
        cbar_ax = fig.add_axes([0.85, 0.15, 0.02, 0.7])

        # Draw colorbar
        cbar = fig.colorbar(matrixplot, cax=cbar_ax)
        cbar.set_label('Fluorescence (' + cbar_prefix + 'counts)')

        # remove ticks from colorbar for cleaner image
        cbar.ax.tick_params(which=u'both', length=0)

        # If we have percentile information, draw that to the figure
        if percentile_range is not None:
            cbar.ax.annotate(str(percentile_range[0]),
                             xy=(-0.3, 0.0),
                             xycoords='axes fraction',
                             horizontalalignment='right',
                             verticalalignment='center',
                             rotation=90
                             )
            cbar.ax.annotate(str(percentile_range[1]),
                             xy=(-0.3, 1.0),
                             xycoords='axes fraction',
                             horizontalalignment='right',
                             verticalalignment='center',
                             rotation=90
                             )
            cbar.ax.annotate('(percentile)',
                             xy=(-0.3, 0.5),
                             xycoords='axes fraction',
                             horizontalalignment='right',
                             verticalalignment='center',
                             rotation=90
                             )

        return fig


    def do_fit(self, x_data, y_data):
        x_data = np.asarray(x_data, dtype=float)
        y_data = np.asarray(y_data, dtype=float)
        if x_data.size < 4 or y_data.size != x_data.size:
            raise ValueError("ODMR fitting requires at least four matching data points.")
        if np.ptp(x_data) <= 0:
            raise ValueError("ODMR fitting requires a non-zero frequency range.")
        if self.pulsedODMRLogic.measurement_running and self.NumberOfPeaks > 2:
            self.NumberOfPeaks = 2
            raise ValueError(
                "At most two peaks can be fitted during a pulsed ODMR measurement."
            )

        model_type = (
            GaussianModel
            if self.SelectGaussianFit
            else LorentzianModel
            if self.SelectLorentzianFit
            else None
        )
        if model_type is None:
            raise ValueError("Select a Gaussian or Lorentzian fit before fitting.")

        peak_count = max(int(self.NumberOfPeaks), 1)
        model = ConstantModel(prefix="background_")
        for index in range(peak_count):
            model += model_type(prefix=f"peak{index}_")
        params = model.make_params()
        span = float(np.ptp(x_data))
        sigma = span / max(peak_count * 6, 6)
        centers = np.linspace(
            float(x_data.min()) + span / (peak_count + 1),
            float(x_data.max()) - span / (peak_count + 1),
            peak_count,
        )
        contrast = float(np.min(y_data) - np.mean(y_data))
        params["background_c"].set(value=float(np.mean(y_data)))
        for index, center in enumerate(centers):
            prefix = f"peak{index}_"
            params[f"{prefix}center"].set(value=float(center))
            params[f"{prefix}sigma"].set(value=sigma, min=np.finfo(float).eps)
            area_scale = np.sqrt(2 * np.pi) if model_type is GaussianModel else np.pi
            params[f"{prefix}amplitude"].set(value=contrast * sigma * area_scale)

        self.interplolated_x_data = np.linspace(
            float(x_data.min()), float(x_data.max()), x_data.size * 5
        )
        self.fit_result = model.fit(y_data, params, x=x_data)
        self.fit_data = np.asarray(
            self.fit_result.eval(x=self.interplolated_x_data), dtype=float
        )

        contrasts = []
        frequencies = []
        linewidths = []
        fwhm_factor = (
            2 * np.sqrt(2 * np.log(2))
            if model_type is GaussianModel
            else 2.0
        )
        for index in range(peak_count):
            prefix = f"peak{index}_"
            contrasts.append(
                str(round(self.fit_result.params[f"{prefix}amplitude"].value, 2))
            )
            frequencies.append(
                str(round(self.fit_result.params[f"{prefix}center"].value, 2))
            )
            linewidths.append(
                str(
                    round(
                        self.fit_result.params[f"{prefix}sigma"].value
                        * fwhm_factor
                        * 1000,
                        3,
                    )
                )
            )
        self.Contrast_Fit = "; ".join(contrasts)
        self.Frequencies_Fit = "; ".join(frequencies)
        self.Linewidths_Fit = "; ".join(linewidths)
        self.x_fit = self.interplolated_x_data.copy()
        self.y_fit = self.fit_data.copy()
        if self.update_TT:
            self.sigFitPerformed.emit(
                self.Frequencies_Fit, self.pulsedODMRLogic.CallerTag
            )
        return self.interplolated_x_data, self.fit_data, self.fit_result
  

class ODMRLogic(cw_default, pulsed_default):
    def __init__(self,holder):
        self.now = time.time()
        self.measurement_running=False
        self.holder=holder
        self.time_differences_cw = self.holder._time_tagger.time_differences()
        initial_data = np.asarray(self.time_differences_cw.getData())
        self.number_of_points_per_line = initial_data.shape[0]
        self.scanmatrix=np.zeros((self.cw_NumberOfLines,self.number_of_points_per_line))
        self.data=0
        self.ancient_data=np.array(self.time_differences_cw.getData(),dtype=object)
        self.syncing=False
        self.cw_odmr_refocus_running=False

        self.continuing=False

        self.x_fit = np.array([], dtype=float)
        self.y_fit = np.array([], dtype=float)

        self.starting_time=0

        # Counter that counts how often the histogram indef of the Time Differences measurement was reset to 0. It should correlate with the number of scanned lines 
        # and is reset at the beginning of a scan
        self.histogram_rollover = 0

    def get_plot_snapshot(self):
        return {
            "mode": "cw",
            "frequency_mhz": np.asarray(
                getattr(self, "mw1_freq", []), dtype=float
            ).copy(),
            "counts": np.atleast_1d(np.asarray(self.data, dtype=float)).copy(),
            "matrix": np.asarray(self.scanmatrix, dtype=float).copy(),
            "fit_x": np.asarray(self.x_fit, dtype=float).copy(),
            "fit_y": np.asarray(self.y_fit, dtype=float).copy(),
            "measurement_running": self.measurement_running,
            "update_after_stop": self.cw_update_after_stop,
        }

    def get_save_snapshot(self):
        frequency = np.asarray(getattr(self, "mw1_freq", []), dtype=float)
        counts = np.atleast_1d(np.asarray(self.data, dtype=float))
        if frequency.size == 0 or counts.size != frequency.size:
            return None
        snapshot = self.get_plot_snapshot()
        snapshot["tag"] = self.cw_Filename
        snapshot["metadata"] = {
            "Mode": "CW ODMR",
            "Runtime (s)": float(getattr(self, "current_runtime", 0.0)),
            "Microwave 1 enabled": self.cw_MW1,
            "Microwave 2 enabled": self.cw_MW2,
            "Microwave 3 enabled": self.cw_MW3,
            "Microwave 1 power (dBm)": self.cw_MW1_Power,
            "Microwave 2 power (dBm)": self.cw_MW2_Power,
            "Microwave 3 power (dBm)": self.cw_MW3_Power,
            "Start frequency (MHz)": self.cw_StartFreq,
            "Stop frequency (MHz)": self.cw_StopFreq,
            "Frequency step (MHz)": self.cw_Stepsize,
            "Seconds per point (s)": self.cw_SecondsPerPoint,
            "A1 enabled": self.cw_A1,
            "A2 enabled": self.cw_A2,
            "Pulsed repump enabled": self.cw_PulsedRepump,
            "CW repump enabled": self.cw_CWRepump,
            "Contrast fit": self.holder.Contrast_Fit,
            "Fit frequencies (MHz)": self.holder.Frequencies_Fit,
            "Fit linewidths (kHz)": self.holder.Linewidths_Fit,
        }
        return snapshot

    def data_readout(self):
        self.current_runtime = time.time()-self.starting_time
        if (self.current_runtime>self.cw_Stoptime and self.cw_Stoptime!=0) and self.measurement_running:
            self.cw_Stop_Button_Clicked(True)
        if not(self.measurement_running or self.syncing):
            return

        if self.continuing:
            self.ancient_data=self.time_differences_cw.getData()
            self.continuing=False
            
        # else:
        #     data=self.time_differences.getData().flatten()
        #     self.ancient_data=data+self.ancient_data

        #     self.scanmatrix = np.vstack(
        #         (data, self.scanmatrix[:-1, :])
        #     )
        #     self.data += data

        #     self.holder.sigOdmrPlotsUpdated.emit()

        else:
            ## Checks if the histogram index was reset (i.e. if a full ODMR line was measured in the time tagger)
            rollover_recent = self.time_differences_cw.getCounts()
            if rollover_recent == self.histogram_rollover:
                return
            
            #print(self.time_differences.getCounts())  ## Test print of the read out rollover number: If printed it should go up in steps of one
            
            self.histogram_rollover +=1
            data=self.time_differences_cw.getData()-self.ancient_data
            data=np.array(data,dtype=object)           
            self.ancient_data += data          # update already recorded data
            data=np.sum(data,axis=1)           # because data initially is a list of lists. something like [[432],[444],[123],[432],[542]]
            
            try:
                if self.scanmatrix.shape[0]< self.cw_NumberOfLines:
                    add=np.zeros((int(self.cw_NumberOfLines-self.scanmatrix.shape[0]),self.scanmatrix.shape[1]))
                    self.scanmatrix=np.vstack((self.scanmatrix,add))
                elif self.scanmatrix.shape[0]> self.cw_NumberOfLines and self.cw_NumberOfLines!=0:
                    self.scanmatrix=self.scanmatrix[:int(self.cw_NumberOfLines)]
            except:
                print("Wrong input :(, try again.")

            self.scanmatrix[1:]=self.scanmatrix[0:-1]
            self.scanmatrix[0]=data
            self.data=self.data+data
            self.holder.sigOdmrPlotsUpdated.emit(self.get_plot_snapshot())
           
                
            


    def power_to_amp(self, power_dBm, impedance=50):
        power_dBm = np.atleast_1d(power_dBm)
        P_watts = 10**(power_dBm / 10) * 1e-3
        V_rms = np.sqrt(P_watts * impedance)
        V_pp = V_rms * 2 * np.sqrt(2)
        return V_pp / self.holder._awg.mcas_dict.awgs['2g'].ch[1].output_amplitude
    
    def setup_seq(
        self,
        cw_MW1=None,
        cw_MW2=None,
        cw_MW3=None,
        cw_StartFreq=None,
        cw_StopFreq=None,
        cw_Stepsize=None,
        cw_MW2_Freq=None,
        cw_MW3_Freq=None,
        cw_MW1_Power=None,
        cw_MW2_Power=None,
        cw_MW3_Power=None,

        cw_A1=None,
        cw_A2=None,
        cw_PulsedRepump=None,
        cw_RepumpDuration = None, 
        cw_RepumpDecay = None, 
        cw_CWRepump=None,
        enable_green=False,
        cw_SecondsPerPoint=None,
        cw_segment_length = None
        ):
        print("ODMR CW SETUP SEQ STARTED")

        sig=inspect.signature(self.setup_seq)
        for parameter in sig.parameters.keys():
            #print(parameter)
            if locals()[parameter]!=None:
                exec(f"self.{parameter}={parameter}")
                #print(parameter)
                #exec(f'print(self.{parameter})')

        #calculate the number of repetitions such that the sequence remains on one frequence for "secondsperpoint". One Segment is 1µs by default (this can be changed).
        #self.loop_count = int(self.cw_SecondsPerPoint/(50e-6))

        # Rollover index has to be reset to 1 at beginnign of the scan
        self.histogram_rollover = 0

        self.loop_count = int((self.cw_SecondsPerPoint*1e6)/self.cw_segment_length) #great numbers (~8000) will probably result in too long writing time.
        #print("loop_count= ",self.loop_count)   
        if self.loop_count > 2000:
            error_text=f"Too many loop counts in sequence (N={self.loop_count}). Choose shorter seconds per point, or increase segment_length."
            logger.error(error_text)
            raise Exception(error_text)
        #sequence length can be increased by longer segment duration
        
        # Setup list of all frequencies which the sequence should output.
        self.mw1_freq = np.arange(self.cw_StartFreq,self.cw_StopFreq+self.cw_Stepsize,self.cw_Stepsize)

        if len(self.mw1_freq)>400:
            error_text=f"More than 400 freqs to upload, if you want to continue please uncomment me in ODMR_logic. Otherwise MCAS will be killed because the sequence is too long."
            logger.error(error_text)
            raise Warning(error_text)
            
        #setting up the measurement data
        self.number_of_points_per_line=len(self.mw1_freq)


        self.time_differences_cw = self.holder.setup_time_tagger(
            click_channel=1,
            start_channel=12, #negative slope of channel 4
            next_channel=4, 
            sync_channel=7,
            #binwidth=int(self.cw_SecondsPerPoint*1e12),
            n_histograms=self.number_of_points_per_line,
            binwidth=int(self.cw_SecondsPerPoint*1e12),
            n_bins=1,
        )

        # Setup list which contains the mw-powers of all the active microwaves
        self.power = []
        if self.cw_MW1:
            self.power += [self.cw_MW1_Power]
        if self.cw_MW2:
            self.power += [self.cw_MW2_Power]
        if self.cw_MW3:
            self.power += [self.cw_MW3_Power]

        self.power = np.asarray(self.power)
        self.power=self.power_to_amp(self.power)
        print(self.power)
        if np.sum(self.power)>1:
            logger.error("Combined Microwavepower of all active channels too high! Need value below 1. Value of {} was given.", np.sum(self.power))
            raise Exception
            
        # generate a single MW sequence with the needed mw frequencies and play is continuously until the measurement is stopped,
        # either by the stop button, the runtime, or number of sequence repetitions. 

        seq = self.holder._awg.mcas(name="cwODMR", ch_dict={"2g": [1,2],"ps": [1]})

        # generate segment of repump which starts at each repetition of the sequence.
        seq.start_new_segment("Start")
        if self.cw_PulsedRepump:
            seq.asc(name='repump1', length_mus=E.round_length_mus_to_x_multiple_ps(self.cw_RepumpDuration), repump=True)
            seq.asc(name='repump2', length_mus=E.round_length_mus_to_x_multiple_ps(self.cw_RepumpDecay), repump=False)


        # short pulses to SYNC and TRIGGER the timedifferences module of TimeTagger.
        #seq.asc(name='tt_sync1', length_mus=E.round_length_mus_to_x_multiple_ps(0.064), memory=True)        
        #seq.asc(name='tt_sync3', length_mus=E.round_length_mus_to_x_multiple_ps(0.064)) 
        #seq.asc(name='tt_sync2', length_mus=E.round_length_mus_to_x_multiple_ps(0.064), gate=True)        
        #seq.asc(name='tt_sync3', length_mus=E.round_length_mus_to_x_multiple_ps(0.064), gate=False) 
        # generate multiple segments, each containing one of the microwave frequencies. Length of each segment is determined by the loop-count.      
        #seq.start_new_segment("Microwaves")


        for freq, self.cw_MW2_Frequency,self.cw_MW3_Frequency  in zip(self.mw1_freq, [self.cw_MW2_Freq]*len(self.mw1_freq), [self.cw_MW3_Freq]*len(self.mw1_freq)):
            frequencies=np.array([freq, self.cw_MW2_Frequency,self.cw_MW3_Frequency])[[self.cw_MW1,self.cw_MW2,self.cw_MW3]]
            #print([freq, self.cw_MW2_Frequency,self.cw_MW3_Frequency])
            #print([self.cw_MW1,self.cw_MW2,self.cw_MW3])
            #seq.start_new_segment("Microwaves"+str(frequencies))
            #turn off tt_trigger to increment the histogram-index of TimeTagger
            #seq.start_new_segment("MW_readout"+str(frequencies))
            seq.start_new_segment("Next click"+str(frequencies),loop_count=1)
            seq.asc(name="MW_readout"+str(frequencies)[:32],pd2g1 = {"type":"sinehermite", "frequencies":frequencies, "amplitudes":self.power},
                gate = True,
                length_mus=E.round_length_mus_to_x_multiple_ps(0.064)
                ) 
            seq.start_new_segment("Start Click"+str(frequencies),loop_count=int(self.cw_SecondsPerPoint*1e6/50))
            seq.asc(name="MW_readout"+str(frequencies)[:32],pd2g1 = {"type":"sinehermite", "frequencies":frequencies, "amplitudes":self.power},
                A1=self.cw_A1,
                A2=self.cw_A2,
                laser = True,
                gateMW=True,
                repump=self.cw_CWRepump,
                green=enable_green,
                gate = False,
                length_mus=E.round_length_mus_to_x_multiple_ps(50)
                )  
            seq.asc(name='gate decay', length_mus=E.round_length_mus_to_x_multiple_ps(0.016))  
            

        seq.start_new_segment("Sequence call",loop_count=1)
        seq.asc(name='tt_sync1', length_mus=E.round_length_mus_to_x_multiple_ps(0.064), 
                A1=self.cw_A1,
                A2=self.cw_A2,
                laser = True,
                gateMW=True,
                repump=self.cw_CWRepump,
                green=enable_green,
                gate = False,
                memory=True,
                )  

        seq.start_new_segment("Waiting for Readout, rollover",loop_count=int(self.cw_SecondsPerPoint*1e6*(self.number_of_points_per_line/2)/50))
        seq.asc(name="MW_readout"+str(frequencies)[:32],pd2g1 = {"type":"sinehermite", "frequencies":frequencies, "amplitudes":self.power},
            A1=self.cw_A1,
            A2=self.cw_A2,
            laser = True,
            gateMW=True,
            repump=self.cw_CWRepump,
            green=enable_green,
            gate = False,
            memory = False,
            length_mus=E.round_length_mus_to_x_multiple_ps(50)
            ) 

          

        #self.holder._awg.mcas.status = 1
        self.holder._awg.mcas_dict.stop_awgs()
        self.holder._awg.mcas_dict['cwODMR'] = seq
        #self.holder._awg.mcas_dict.print_info()
        self.holder._awg.mcas_dict['cwODMR'].run()        
        print("running sequence cwODMR")

        self.holder.CheckReady_Beacon.stop()
        self.holder.CheckReady_Beacon = RepeatedTimer(0.1, self.holder.CheckReady)
                

class pulsedODMRLogic(pulsed_default):
    def __init__(self,holder):
        self.measurement_running=False
        self.holder=holder
        self.time_differences = self.holder._time_tagger.time_differences()
        initial_data = np.asarray(self.time_differences.getData())
        self.number_of_points_per_line = initial_data.shape[0]
        self.scanmatrix=np.zeros((self.pulsed_NumberOfLines,self.number_of_points_per_line))
        self.full_scanmatrix=[]
        self.data=0
        self.data_detect=0
        self.ancient_data=np.array(self.time_differences.getData(),dtype=object)
        self.syncing=False

        self.repet_list1=[]
        self.cter1=1
        self.c1=0
        self.ancient_index=0
        self.continuing=False # variable to discard first getdata after pressing continue.
        self.pulsed_odmr_refocus_running=False


        self.x_fit = np.array([], dtype=float)
        self.y_fit = np.array([], dtype=float)
        self.starting_time=0
        self.pulsed_update_after_stop = False
        self.refocusing=False
        self.do_refocus_ple=False


        self._refocus_timer = RepeatedTimer(60 * 6, self.refocus_ple)

    def get_plot_snapshot(self):
        return {
            "mode": "pulsed",
            "frequency_mhz": np.asarray(
                getattr(self, "mw1_freq", []), dtype=float
            ).copy(),
            "counts": np.atleast_1d(np.asarray(self.data, dtype=float)).copy(),
            "matrix": np.asarray(self.scanmatrix, dtype=float).copy(),
            "detection_time_s": np.asarray(
                getattr(self, "indexes", []), dtype=float
            ).copy() / 1e12,
            "detection_counts": np.atleast_1d(
                np.asarray(self.data_detect, dtype=float)
            ).copy(),
            "fit_x": np.asarray(self.x_fit, dtype=float).copy(),
            "fit_y": np.asarray(self.y_fit, dtype=float).copy(),
            "measurement_running": self.measurement_running,
            "update_after_stop":             getattr(self, "pulsed_update_after_stop", False),
        }

    def get_save_snapshot(self):
        frequency = np.asarray(getattr(self, "mw1_freq", []), dtype=float)
        counts = np.atleast_1d(np.asarray(self.data, dtype=float))
        if frequency.size == 0 or counts.size != frequency.size:
            return None
        snapshot = self.get_plot_snapshot()
        snapshot["tag"] = self.pulsed_Filename
        snapshot["metadata"] = {
            "Mode": "Pulsed ODMR",
            "Runtime (s)": float(getattr(self, "current_runtime", 0.0)),
            "Microwave 1 enabled": self.pulsed_MW1,
            "Microwave 2 enabled": self.pulsed_MW2,
            "Microwave 3 enabled": self.pulsed_MW3,
            "Microwave 1 power": self.pulsed_MW1_Power,
            "Microwave 2 power": self.pulsed_MW2_Power,
            "Microwave 3 power": self.pulsed_MW3_Power,
            "Start frequency (MHz)": self.pulsed_StartFreq,
            "Stop frequency (MHz)": self.pulsed_StopFreq,
            "Frequency step (MHz)": self.pulsed_Stepsize,
            "Pi pulse duration (ns)": self.pulsed_piPulseDuration,
            "Pi pulse decay (ns)": self.pulsed_PiDecay,
            "Readout time (us)": self.pulsed_ReadoutTime,
            "Readout decay (us)": self.pulsed_ReadoutDecay,
            "A1 enabled": self.pulsed_A1,
            "A2 enabled": self.pulsed_A2,
            "A1 readout enabled": self.pulsed_A1Readout,
            "A2 readout enabled": self.pulsed_A2Readout,
            "Pulsed repump enabled": self.pulsed_PulsedRepump,
            "CW repump enabled": self.pulsed_CWRepump,
            "Binning (ns)": self.pulsed_Binning,
            "Contrast fit": self.holder.Contrast_Fit,
            "Fit frequencies (MHz)": self.holder.Frequencies_Fit,
            "Fit linewidths (kHz)": self.holder.Linewidths_Fit,
        }
        return snapshot

    def fit_transitions(self,data):
        x=self.mw1_freq
        g1 = GaussianModel(prefix='g1_')
        g2 = GaussianModel(prefix='g2_')

        model = g1 + g2

        refocus_index=self.refocus_index

        tt=self.queue.tt
        f=[tt.mw_mixing_frequency_L,tt.mw_mixing_frequency_R][refocus_index] 


        params = model.make_params()
        # Peak 1 guesses
        params['g1_amplitude'].set(value=max(data))
        params['g1_center'].set(value=f-2.5)
        params['g1_sigma'].set(value=1.0, min=0)

        # Peak 2 guesses
        params['g2_amplitude'].set(value=max(data))
        params['g2_center'].set(value=f+2.5)
        params['g2_sigma'].set(value=1.0, min=0)
        result = model.fit(data, params, x=x)

        center1 = result.params['g1_center'].value
        center2 = result.params['g2_center'].value

        if refocus_index==1:
            tt.mw_mixing_frequency_R=(center1+center2)/2
        else:
            tt.mw_mixing_frequency_L=(center1+center2)/2




    def data_readout(self):
        self.current_runtime = time.time()-self.starting_time
        if (self.current_runtime>self.pulsed_Stoptime and self.pulsed_Stoptime!=0) and self.measurement_running:
            self.holder.update_TT = True
            self.holder.sigOdmrPlotsUpdated.emit(self.get_plot_snapshot())
            self.pulsed_Stop_Button_Clicked(True)
            self.fit_transitions(self.ancient_data)
            if self.refocusing:
                self.refocus(self.queue,index=1)
            

        if not(self.measurement_running or self.syncing):
            return


        if self.continuing:
            self.ancient_data=self.time_differences.getData()
            self.continuing=False
            
        else:
            data=self.time_differences.getData()-self.ancient_data
            self.indexes=np.array(self.time_differences.getIndex())
            #print(data)
            data=np.array(data,dtype=object)
            self.ancient_data=data+self.ancient_data
            data_detect=np.sum(data,axis=0)
            data=np.sum(data,axis=1)
            # if the number of lines has changed
            try:
                if self.scanmatrix.shape[0]< self.pulsed_NumberOfLines:
                    add=np.zeros((int(self.pulsed_NumberOfLines-self.scanmatrix.shape[0]),self.scanmatrix.shape[1]))
                    self.scanmatrix=np.vstack((self.scanmatrix,add))
                elif self.scanmatrix.shape[0]> self.pulsed_NumberOfLines and self.pulsed_NumberOfLines!=0:
                    self.scanmatrix=self.scanmatrix[:int(self.pulsed_NumberOfLines)]
            except:
                print("Wrong input :(, try again.")

            self.scanmatrix[1:]=self.scanmatrix[0:-1]
            self.scanmatrix[0]=data
            self.full_scanmatrix.append(data)
            self.data=self.data+data
            self.data_detect=self.data_detect+data_detect
            
        
        self.holder.sigOdmrPlotsUpdated.emit(self.get_plot_snapshot())
            
       
    def power_to_amp(self, power_dBm, impedance=50):
        power_dBm = np.atleast_1d(power_dBm)
        P_watts = 10**(power_dBm / 10) * 1e-3
        V_rms = np.sqrt(P_watts * impedance)
        V_pp = V_rms * 2 * np.sqrt(2)
        return V_pp / self.holder._awg.mcas_dict.awgs['2g'].ch[1].output_amplitude
        
    def amp_to_power(self, power_amp, impedance=50):
        power_amp = np.atleast_1d(power_amp)
        V_pp= power_amp* self.holder._awg.mcas_dict.awgs['2g'].ch[1].output_amplitude
        V_rms=V_pp/(2 * np.sqrt(2))
        P_watts=V_rms**2/impedance
        power_dBm=np.log10(P_watts/1e-3)*10
        return power_dBm


    def setup_seq(
        self,
        pulsed_MW1=None,
        pulsed_MW2=None,
        pulsed_MW3=None,
        pulsed_StartFreq=None,
        pulsed_StopFreq=None,
        pulsed_Stepsize=None,
        pulsed_MW2_Freq=None,
        pulsed_MW3_Freq=None,
        pulsed_MW1_Power=None,
        pulsed_MW2_Power=None,
        pulsed_MW3_Power=None,
        pulsed_piPulseDuration=None,
        pulsed_PiDecay=None,
        pulsed_A1=None,
        pulsed_A2=None,
        pulsed_PulsedRepump=None,
        pulsed_RepumpDuration = None, 
        pulsed_RepumpDecay = None, 
        pulsed_CWRepump=None,
        enable_green=False,
        pulsed_AOMDelay = None,
        pulsed_InitTime = None,
        pulsed_DecayInit = None,
        pulsed_ReadoutTime = None,
        pulsed_ReadoutDecay = None,
        pulsed_A1Readout = None,
        pulsed_A2Readout = None,
        pulsed_Binning = None
        ):
        gateMW_dur = 0.256
        self.round_to = 16
        sig=inspect.signature(self.setup_seq)
        for parameter in sig.parameters.keys():
            #print(parameter)
            if locals()[parameter]!=None:
                exec(f"self.{parameter}={parameter}")
                #print(parameter)
                #exec(f'print(self.{parameter})')

        # Setup list of all frequencies which the sequence should output.
        self.mw1_freq = np.arange(self.pulsed_StartFreq,self.pulsed_StopFreq+self.pulsed_Stepsize,self.pulsed_Stepsize)
        if len(self.mw1_freq)>400:
            error_text=f"More than 400 freqs to upload, if you want to continue please uncomment me in ODMR_logic. Otherwise MCAS will be killed because the sequence is too long."
            logger.error(error_text)
            raise Warning(error_text)
        #setting up the measurement data
        self.number_of_points_per_line=len(self.mw1_freq)

        self.time_differences.stop()
        time.sleep(0.02) #maybe the timetagger would get too much commands at the same time

        self.time_differences=self.holder.setup_time_tagger(
            n_histograms=self.number_of_points_per_line,
            binwidth=int(self.pulsed_Binning*1000), #pulsed_Binning input is in ns.
            n_bins=int(self.pulsed_ReadoutTime*1e6/(self.pulsed_Binning*1000))
        )

        #might not be usefull anymore
        self.power = []
        if self.pulsed_MW2:
            self.power += [self.pulsed_MW2_Power]
        if self.pulsed_MW3:
            self.power += [self.pulsed_MW3_Power]
        
        self.power = np.asarray(self.power)
        if not self.pulsed_unit:
            self.power=self.power_to_amp(self.power)
        #until here

        Powers={}
        MWes=["MW1","MW2","MW3","MW4","MW5"]
        _powers=[self.pulsed_MW1_Power,self.pulsed_MW2_Power,self.pulsed_MW3_Power,self.pulsed_MW4_Power,self.pulsed_MW5_Power]
        if not self.pulsed_unit:
            _powers=self.power_to_amp(_powers)
        Powers.update(zip(MWes,_powers))

        if np.sum(_powers[1:3])>1:
            logger.error("Combined Microwavepower of all active channels too high! Need value below 1. Value of {} was given.", np.sum(_powers))
            raise Exception
        
        seq = self.holder._awg.mcas(name="pulsedODMR", ch_dict={"2g": [1,2],"ps": [1]})
        # generate segment of repump which starts at each repetition of the sequence.
        # if self.pulsed_PulsedRepump:
        #     seq.start_new_segment("Repump")
        #     seq.asc(name='repump1', length_mus=self.pulsed_RepumpDuration, repump=True)
        #     seq.asc(name='repump2', length_mus=self.pulsed_RepumpDecay, repump=False)

        
        # short pulses to SYNC and TRIGGER the timedifferences module of TimeTagger.
        seq.start_new_segment("SYNCING")
        seq.asc(name='tt_sync1', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, self.round_to), memory=True)        
        seq.asc(name='tt_sync2', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, self.round_to), gate=True)

        freq_init = np.array([self.pulsed_MW2_Freq, self.pulsed_MW3_Freq])[[self.pulsed_MW2, self.pulsed_MW3]]

        power_init=np.array(_powers[1:3])[[self.pulsed_MW2, self.pulsed_MW3]]
        
        for freq in self.mw1_freq:
            if self.pulsed_PulsedRepump:
                seq.start_new_segment("Repump")
                seq.asc(name='repump1', length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_RepumpDuration, self.round_to), repump=True)
                seq.start_new_segment("Repump_decay")
                if (self.pulsed_RepumpDecay - gateMW_dur)> 0: pulsed_RepumpDecay = self.pulsed_RepumpDecay - gateMW_dur
                else: pulsed_RepumpDecay = self.pulsed_RepumpDecay
                seq.asc(name='repump2', length_mus=E.round_length_mus_to_x_multiple_ps(pulsed_RepumpDecay, self.round_to), repump=False)
            
            seq.start_new_segment("Init")
            if (self.pulsed_DecayInit - gateMW_dur)> 0: pulsed_DecayInit = self.pulsed_DecayInit - gateMW_dur
            else: pulsed_DecayInit = self.pulsed_DecayInit
                
            if self.pulsed_CWRepump and (self.pulsed_MW2 or self.pulsed_MW3) and not (self.pulsed_A1 or self.pulsed_A2):
                seq.asc(name='gateMW', length_mus=gateMW_dur, gateMW=True)
                seq.asc(name="init_sine"+str(freq),pd2g1 = {"type":"sinehermite", "frequencies":freq_init, "amplitudes":power_init},
                        gateMW = True,
                        repump = self.pulsed_CWRepump,
                        A1=self.pulsed_A1,
                        A2=self.pulsed_A2,
                        laser = True,
                        length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_InitTime, self.round_to)
                        )  
                seq.asc(name='Init_decay'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(pulsed_DecayInit,self.round_to), A1=False, A2=False)
            
            elif self.pulsed_CWRepump and not (self.pulsed_A1 or self.pulsed_A2):
                seq.asc(name='init_no_sine',
                        repump = self.pulsed_CWRepump,
                        A1=self.pulsed_A1,
                        A2=self.pulsed_A2,
                        laser = True,
                        length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_InitTime, self.round_to)
                        )  
                seq.asc(name='Init_decay'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(pulsed_DecayInit,self.round_to), A1=False, A2=False)
            
            elif (self.pulsed_A1 or self.pulsed_A2) and (self.pulsed_MW2 or self.pulsed_MW3):
                seq.asc(name='gateMW', length_mus=E.round_length_mus_to_x_multiple_ps(gateMW_dur, self.round_to), gateMW=True)
                seq.asc(name="init_sine"+str(freq),pd2g1 = {"type":"sinehermite", "frequencies":freq_init, "amplitudes":power_init},
                        gateMW = True,
                        repump = self.pulsed_CWRepump,
                        A1=self.pulsed_A1,
                        A2=self.pulsed_A2,
                        laser = True,
                        length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_InitTime, self.round_to)
                        )  
                seq.asc(name='Init_decay'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(pulsed_DecayInit, self.round_to), A1=False, A2=False)
            elif self.pulsed_A1 or self.pulsed_A2:
                seq.asc(name='init_no_sine',
                        repump = self.pulsed_CWRepump,
                        A1=self.pulsed_A1,
                        A2=self.pulsed_A2,
                        laser = True,
                        length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_InitTime, self.round_to)
                        )  
                seq.asc(name='Init_decay'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(pulsed_DecayInit, self.round_to), A1=False, A2=False)
            else:
                logger.warning("No Laser assigned for Init Sequence.")
            seq.start_new_segment("Pi_pulse")
            seq.asc(name='gateMW', length_mus=E.round_length_mus_to_x_multiple_ps(gateMW_dur,self.round_to), gateMW=True)


            seq.asc(name="Pi_pulse"+str(freq),pd2g1 = {"type":"sinehermite", "frequencies":[freq], "amplitudes":[Powers["MW1"]]},gateMW = True,
                length_mus = E.round_length_mus_to_x_multiple_ps(self.pulsed_piPulseDuration/1000, self.round_to), #self.pulsed_piPulseDuration is divided by 1000 to be in µs
                )
            
            if self.pulsed_MW4 or self.pulsed_MW5:
                freqs=np.asarray([self.pulsed_MW4_Freq,self.pulsed_MW5_Freq])[[self.pulsed_MW4 , self.pulsed_MW5]]
                powers=np.array(_powers[3:])[[self.pulsed_MW4 , self.pulsed_MW5]]

                seq.asc(name="flip",pd2g1 = {"type":"sinehermite", "frequencies":freqs, "amplitudes":powers}, gateMW=True,
                        length_mus=E.round_length_mus_to_x_multiple_ps(min(self.pulsed_MW4_piPulseDuration,self.pulsed_MW5_piPulseDuration)/1000, self.round_to)
                        )
                if self.pulsed_MW4_piPulseDuration!=self.pulsed_MW5_piPulseDuration:
                    freqs=np.asarray([self.pulsed_MW4_Freq,self.pulsed_MW5_Freq])[[self.pulsed_MW4 and self.pulsed_MW4_piPulseDuration>self.pulsed_MW5_piPulseDuration, self.pulsed_MW5 and self.pulsed_MW4_piPulseDuration<self.pulsed_MW5_piPulseDuration]]
                    powers=powers=np.array(_powers[3:])[[self.pulsed_MW4 and self.pulsed_MW4_piPulseDuration>self.pulsed_MW5_piPulseDuration, self.pulsed_MW5 and self.pulsed_MW4_piPulseDuration<self.pulsed_MW5_piPulseDuration]]

                    seq.asc(name="flip",pd2g1 = {"type":"sinehermite", "frequencies":freqs,"amplitudes":powers}, gateMW=True,
                            length_mus=E.round_length_mus_to_x_multiple_ps(abs(self.pulsed_MW4_piPulseDuration-self.pulsed_MW5_piPulseDuration)/1000, self.round_to)
                            ) 
                    
            seq.asc(name='pi_pulse_decay'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_PiDecay/1000, self.round_to), A1=False, A2=False) #self.pulsed_PiDecay is divided by 1000 to be in µs

            seq.start_new_segment("Readout")
            seq.asc(name='readout'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_ReadoutTime, self.round_to), A1=self.pulsed_A1Readout, A2=self.pulsed_A2Readout, repump = self.pulsed_CWRepump, gate=True,laser = True)
            seq.asc(name='readout_decay'+str(freq), length_mus=E.round_length_mus_to_x_multiple_ps(self.pulsed_ReadoutDecay, self.round_to), A1=False, A2=False, gate=True)
            seq.asc(name='gate decay', length_mus=E.round_length_mus_to_x_multiple_ps(0.016))

        #self.holder.awg.mcas.status = 1
        self.holder._awg.mcas_dict.stop_awgs()
        self.holder._awg.mcas_dict['pulsedODMR'] = seq
        self.holder._awg.mcas_dict.print_info()
        self.holder._awg.mcas_dict['pulsedODMR'].run()
        print("running sequence pulsedODMR")

    def refocus(self,queue,index): #index 0=L, index 1=R
        tt=queue.tt
        self.queue=queue
        self.trans={}
        for t in ['L', 'C', 'R']:
            for i in [1, 2]:
                self.trans[t + str(i)] = tt.mfl(td={tt.si29_list[0]: [-0.5, 0.5]}, ms_trans=t)[i - 1]

        f=[tt.mw_mixing_frequency_L,tt.mw_mixing_frequency_R][index] 


        si1_freq, si1_amp, si1_pi, si1_pi2 = sna.get_hardcoded_si1_values(state, tt.si_bath)
        R_amp_read, L_amp_read, pi_dur_read, pi2_dur_read = sna.get_hardcoded_e_values_for_readout(trans_idx,weak=True)
        amp, pi_dur, pi2_dur = sna.get_hardcoded_e_values_for_control(transition,fast=True)

        self.pulsed_Stoptime=120
        self.refocusing=True
        self.refocus_index=index
        self.setup_seq(pulsed_MW1_Power=amp,pulsed_StartFreq=f-7,pulsed_StopFreq=f+7,pulsed_Stepsize=0.2,pulsed_piPulseDuration=pi_dur)

    def refocus_ple(self):
        t=datetime.datetime.now()
        current_time = int(t.hour)+int(t.minute)/60
        ple_logic = self.holder._PLE_logic
        if self.measurement_running and self.do_refocus_ple and ple_logic is not None:
            print("doing ple refocus")
            self.pulsed_Stop_Button_Clicked(True)
            if (current_time<2.5 or current_time>6):
                ple_logic.start_scanning()
                print("scanning")
                while not ple_logic.happy:
                    QtTest.QTest.qSleep(1000)
                print("continue")
                QtTest.QTest.qSleep(10000)
                self.pulsed_Continue_Button_Clicked(True)
        
        







from threading import Timer
class RepeatedTimer(object):
    def __init__(self, interval, function, *args, **kwargs):
        self._timer     = None
        self.interval   = interval
        self.function   = function
        self.args       = args
        self.kwargs     = kwargs
        self.is_running = False
        self.start()

    def _run(self):
        self.is_running = False
        self.start()
        self.function(*self.args, **self.kwargs)

    def start(self):
        if not self.is_running:
            self._timer = Timer(self.interval, self._run)
            self._timer.start()
            self.is_running = True

    def stop(self):
        if self._timer is not None:
            self._timer.cancel()
        self.is_running = False


OdmrLogic = ODMRLogic_holder