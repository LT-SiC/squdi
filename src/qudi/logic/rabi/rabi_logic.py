#Rabi-Logic for mcas-module from Javid which combines AWG and ps and uses AWG as master.

import inspect
import logging
import time
from threading import Timer

import numpy as np
from PySide6 import QtCore
from lmfit import Model

from qudi.core.connector import Connector
from qudi.core.module import LogicBase
import qudi.logic.mcas.elements as E
from qudi.logic.rabi.rabi_default_values_and_widget_functions import (
    rabi_default_values_and_widget_functions as rabi_default,
)

logger = logging.getLogger(__name__)


class RabiLogic(LogicBase, rabi_default):
    #declare connectors
    counter_device = Connector(name="counter_device", interface="TT")
    mcas_holder = Connector(name="mcas_holder", interface="McasDictHolderInterface")
    #transition_tracker = Connector(interface="TransitionTracker")

    CHANNEL_APD0 = 0
    CHANNEL_APD1 = 1
    CHANNEL_DETECT = 2
    CHANNEL_SEQUENCE = 3
    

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
    sigRabiPlotsUpdated = QtCore.Signal(object)
    SigClock= QtCore.Signal()
    SigCheckReady_Beacon = QtCore.Signal()
    sigFitPerformed = QtCore.Signal(float)
    sigUnits=QtCore.Signal(int)
    sigSaveRequested = QtCore.Signal()
    waveform="sine" #sinehermite
    starting_time=0

    def on_activate(self):
        #super().__init__() #maybe this will make it possible to reload the default val and widget functions
        self._time_tagger = self.counter_device()
        self._awg = self.mcas_holder()
        
        self.stop_awg = self._awg.mcas_dict.stop_awgs
        self.Timer = RepeatedTimer(1, self.clock)
        self.CheckReady_Beacon = RepeatedTimer(1, self.get_data)
        self.measurement_running=False
        #self.counter=self._time_tagger.counter()
        self.time_differences = self._time_tagger.time_differences()
        self.number_of_points_per_line = np.asarray(
            self.time_differences.getData()
        ).shape[0]
        self.scanmatrix=np.zeros(np.array(self.time_differences.getData(),dtype=object).shape)
        self.fit_data = np.zeros_like(self.scanmatrix)[0]
        self.interpolated_x_data = np.linspace(0,1,len(self.fit_data))
        self.Amplitude_Fit:str=''
        self.Frequency_Fit:str=''
        self.Phase_Fit:str=''
        self.tau_pulse:float=0 #ns
        self.syncing=False

        self.continuing=False
        return 

    def on_deactivate(self):
        if getattr(self, "Timer", None) is not None:
            self.Timer.stop()
        if getattr(self, "CheckReady_Beacon", None) is not None:
            self.CheckReady_Beacon.stop()
        if getattr(self, "stop_awg", None) is not None:
            self.stop_awg()
    
    def get_data(self):
        if time.time()-self.starting_time>self.rabi_Stoptime and self.rabi_Stoptime!=0:
            self.rabi_Stop_Button_Clicked(True)

        #print("checkready:",self.measurement_running)
        if not(self.measurement_running):
                return
            
        else:
            indexes=np.array(self.time_differences.getIndex()) #readout binwidth (ps)
            self.scanmatrix=np.array(self.time_differences.getData(),dtype=object) #readout data from timetagger
            self.measured_times_ns=indexes/1e3 #indexes is in ps
            mask=((self.measured_times_ns>=self.rabi_AOMDelay) & (self.measured_times_ns<=self.rabi_IntegrationTime+self.rabi_AOMDelay)) #create mask to filter counts depending on arrival time
            self.data=np.sum(self.scanmatrix[:,mask],axis=1) #sum up the readout-histogram after a single Tau
            self.data_detect=np.sum(self.scanmatrix,axis=0) #sum up the histograms to see the emission decay
            self.measured_times=indexes/1e12 #binwidth in seconds
            self.sigRabiPlotsUpdated.emit(self.get_plot_snapshot())

    def get_plot_snapshot(self):
        """Return a copy of the arrays needed by the GUI."""
        return {
            "tau_ns": np.asarray(self.tau_duration, dtype=float).copy() * 1e-9,
            "counts": np.asarray(self.data, dtype=float).copy(),
            "matrix": np.asarray(self.scanmatrix, dtype=float).copy(),
            "detection_time_s": np.asarray(self.measured_times, dtype=float).copy(),
            "detection_counts": np.asarray(self.data_detect, dtype=float).copy(),
        }

    def get_save_snapshot(self):
        """Return an immutable copy of the current Rabi measurement."""
        required = (
            "tau_duration",
            "data",
            "scanmatrix",
            "measured_times",
            "data_detect",
        )
        if any(not hasattr(self, name) for name in required):
            return None

        metadata = {
            "Runtime (s)": time.time() - self.starting_time,
            "Enable Microwave1 (bool)": self.rabi_MW1,
            "Enable Microwave2 (bool)": self.rabi_MW2,
            "Enable Microwave3 (bool)": self.rabi_MW3,
            "Microwave1 CW Frequency (MHz)": self.rabi_MW1_Freq,
            "Microwave2 CW Frequency (MHz)": self.rabi_MW2_Freq,
            "Microwave3 CW Frequency (MHz)": self.rabi_MW3_Freq,
            "Microwave1 CW Power": self.rabi_MW1_Power,
            "Microwave2 CW Power": self.rabi_MW2_Power,
            "Microwave3 CW Power": self.rabi_MW3_Power,
            "Microwave4 CW Frequency (MHz)": self.rabi_MW4_Freq,
            "Microwave5 CW Frequency (MHz)": self.rabi_MW5_Freq,
            "Microwave4 CW Power": self.rabi_MW4_Power,
            "Microwave5 CW Power": self.rabi_MW5_Power,
            "Tau min (ns)": self.rabi_Tau_Min,
            "Tau max (ns)": self.rabi_Tau_Max,
            "Tau step (ns)": self.rabi_Tau_Step,
            "Tau decay (ns)": self.rabi_Tau_Decay,
            "A1 (bool)": self.rabi_A1,
            "A2 (bool)": self.rabi_A2,
            "Pulsed repump (bool)": self.rabi_PulsedRepump,
            "Pulsed repump duration (us)": self.rabi_RepumpDuration,
            "Pulsed repump decay (us)": self.rabi_RepumpDecay,
            "CW repump (bool)": self.rabi_CWRepump,
            "Init time (us)": self.rabi_InitTime,
            "Init decay (us)": self.rabi_DecayInit,
            "Readout time (us)": self.rabi_ReadoutTime,
            "Readout decay (us)": self.rabi_ReadoutDecay,
            "Readout via A1 (bool)": self.rabi_A1Readout,
            "Readout via A2 (bool)": self.rabi_A2Readout,
            "AOM delay (ns)": self.rabi_AOMDelay,
            "Integration window (ns)": self.rabi_IntegrationTime,
            "Binning (ns)": self.rabi_Binning,
            "Amplitude fit": self.Amplitude_Fit,
            "Frequency fit (MHz)": self.Frequency_Fit,
            "Phase fit (deg)": self.Phase_Fit,
            "Pi pulse (us)": self.pi_pulse,
        }
        return {
            "tag": self.rabi_Filename,
            "tau_ns": np.asarray(self.tau_duration, dtype=float) * 1000,
            "counts": np.asarray(self.data, dtype=float).copy(),
            "matrix": np.asarray(self.scanmatrix, dtype=float).copy(),
            "detection_time_ns": np.asarray(self.measured_times, dtype=float)
            * 1e9,
            "detection_counts": np.asarray(self.data_detect, dtype=float).copy(),
            "fit_x": np.asarray(self.interpolated_x_data, dtype=float) * 1000,
            "fit_y": np.asarray(self.fit_data, dtype=float).copy(),
            "metadata": metadata,
        }


    def clock(self):
        self.SigClock.emit()

    def CheckReady(self):
        self.SigCheckReady_Beacon.emit()

    def setup_time_tagger(self,**kwargs):
        return self._time_tagger.time_differences(**kwargs)

    def power_to_amp(self, power_dBm, impedance=50):
        power_dBm = np.atleast_1d(power_dBm)
        P_watts = 10**(power_dBm / 10) * 1e-3
        V_rms = np.sqrt(P_watts * impedance)
        V_pp = V_rms * 2 * np.sqrt(2)
        return V_pp / self._awg.mcas_dict.awgs['2g'].ch[1].output_amplitude
        #return V_pp / float(self.awg_device.amp1) #awg_amplitude

    def amp_to_power(self, power_amp, impedance=50):
        power_amp = np.atleast_1d(power_amp)
        V_pp= power_amp* self._awg.mcas_dict.awgs['2g'].ch[1].output_amplitude
        V_rms=V_pp/(2 * np.sqrt(2))
        P_watts=V_rms**2/impedance
        power_dBm=np.log10(P_watts/1e-3)*10
        return power_dBm

    # ### THIS WAS USED TO MEASURE SSR TRACE ###
    # def setup_seq(
    #         self,
    #         rabi_Tau_Min=None,
    #         rabi_Tau_Max=None,
    #         rabi_Tau_Step=None,
    #         rabi_Tau_Decay=None,

    #         rabi_MW1=None,
    #         rabi_MW1_Freq=None,
    #         rabi_MW1_Power=None,
    #         rabi_MW2=None,
    #         rabi_MW2_Freq=None,
    #         rabi_MW2_Power=None,
    #         rabi_MW3=None,
    #         rabi_MW3_Freq=None,
    #         rabi_MW3_Power=None,
    #         rabi_MW4=None,
    #         rabi_MW4_Freq=None,
    #         rabi_MW4_Power=None,
    #         rabi_MW4_Duration=None,
    #         rabi_MW5=None,
    #         rabi_MW5_Freq=None,
    #         rabi_MW5_Power=None,
    #         rabi_MW5_Duration=None,

    #         rabi_A1=None,
    #         rabi_A2=None,
    #         rabi_A1Readout=None,
    #         rabi_A2Readout=None,
    #         rabi_InitTime=None,
    #         rabi_DecayInit=None,
    #         rabi_RepumpDecay=None,
    #         rabi_CWRepump=None,
    #         rabi_PulsedRepump=None,
    #         rabi_RepumpDuration=None,
    #         rabi_AOMDelay=None,
    #         rabi_IntegrationTime=None,
    #         rabi_Binning=None,
    #         rabi_Interval=None,
    #         rabi_PeriodicSaving=None,
    #         rabi_Stoptime=None,

    #         rabi_ReadoutTime=None,
    #         rabi_ReadoutDecay=None
    # ):
    #     gateMW_dur = 0.256
    #     self.round_to = 16
    #     round_to = self.round_to

    #     trans = {'L1': 3837.874445, 'L2': 3846.570445, 'C1': 3907.7906053279216, 'C2': 3916.438605327922,
    #              'R1': 3977.480326, 'R2': 3986.160326}

    #     ancient_self_variables = {}
    #     sig = inspect.signature(self.setup_seq)
    #     for parameter in sig.parameters.keys():
    #         # print(parameter)
    #         exec(f"ancient_self_variables['{parameter}']=self.{parameter}")
    #         if locals()[parameter] != None:
    #             exec(f"self.{parameter}={parameter}")

    #     # Setup list of all frequencies which the sequence should output.
    #     self.tau_duration = np.arange(self.rabi_Tau_Min, self.rabi_Tau_Max + self.rabi_Tau_Step, self.rabi_Tau_Step) / 1000
    #     self.time_differences.stop()
    #     QtTest.QTest.qSleep(200)

    #     self.time_differences = self.setup_time_tagger(n_histograms=len(self.tau_duration),
    #                                                    binwidth=int(self.rabi_Binning * 1000),
    #                                                    # rabi_Binning input is in ns.
    #                                                    n_bins=int(self.rabi_ReadoutTime / self.rabi_Binning)
    #                                                    )



    #     seq = self._awg.mcas(name="Rabi", ch_dict={"2g": [1, 2], "ps": [1]})
    #     # generate segment of repump which starts at each repetition of the sequence.
    #     seq.start_new_segment("Start")

    #     ### Start counting ###
    #     seq.asc(name='tt_sync1', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, round_to),
    #             memory=True)  # Set histogram index to 0
    #     seq.asc(name='wait', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, round_to))
    #     seq.asc(name='tt_sync2', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, round_to),
    #            gate=True)  # increment histogram index
    #     seq.asc(name='wait', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, round_to))
    #     seq.asc(name='tt_sync2', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, round_to),
    #            gate=True)  # increment histogram index
        
    #     ### Repump ###
    #     seq.asc(length_mus=5, repump=True, name='Repump')
    #     seq.asc(length_mus=5, repump=False, name='RepumpDecay')

    #     ### Init electron spin ###
    #     loops, correction_mus = shared.calculate_loop_count(50, 5)
    #     seq.start_new_segment(name='init', loop_count=loops)
    #     seq.asc(
    #         A2=True,
    #         gateMW=True,
    #         length_mus=E.round_length_mus_to_x_multiple_ps(10),
    #         name='resonant_init',
    #         pd2g1={'type': 'sine', 'phases': [0], 'amplitudes': [0.3,0.3], 'frequencies': [3837.874445, 3846.570445]},
    #     )
    #     seq.start_new_segment(name='sequence', loop_count=1)
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(1), name='Init Decay')

    #     ### CnNOTe ###
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(0.256), gateMW=True)
    #     sna.electron_rabi(
    #         seq,
    #         new_segment=False,
    #         gateMW=True,
    #         length_mus=E.round_length_mus_to_x_multiple_ps(0.512),
    #         amplitudes=[0.80586849],
    #         frequencies=[3846.570445],
    #         mixer_deg=[-90]
    #     )

    #     ### Flip Nuc spin ###
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(1), name='RFSafetyWait1')
    #     seq.asc(
    #         length_mus=E.round_length_mus_to_x_multiple_ps(28.5),
    #         name='nuc',
    #         pd2g2={"type": "sine", "frequencies": [5.512 + 0.0021], "amplitudes": [0.5], "phases": [0],
    #                 "phase_type_offset": 'absolute'}
    #     )
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(5), name='RFSafetyWait2')

    #     ### Init electron spin to bring AOM into steady state ###
    #     loops, correction_mus = shared.calculate_loop_count(500, 5)
    #     seq.start_new_segment(name='init', loop_count=loops)
    #     seq.asc(
    #         A2=True,
    #         gateMW=True,
    #         length_mus=E.round_length_mus_to_x_multiple_ps(10),
    #         name='resonant_init',
    #         pd2g1={'type': 'sine', 'phases': [0], 'amplitudes': [0.3,0.3], 'frequencies': [3837.874445, 3846.570445]},
    #     )
    #     seq.start_new_segment(name='sequence', loop_count=1)
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(1), name='Init Decay')

        
    #     ### Rep readout
    #     #number_reps = 1
    #     # seq.asc(name='readout_decay', length_mus=E.round_length_mus_to_x_multiple_ps(0.016), gate=True)
    #     #for reps in range(number_reps):
    #     seq.start_new_segment(name='init', loop_count=len(self.tau_duration))
    #     seq.asc(gateMW=True, name='gateMW', length_mus=0.256)
    #     pd2g1 = {'frequencies': [trans['L1']], 'type': 'sine',
    #             'amplitudes': [0.80586849], 'length_mus': 0.512}
    #     seq.asc(pd2g1=pd2g1, gateMW=True, name='MW')
    #     pd2g1 = {'frequencies': [trans['R1']], 'type': 'sine',
    #             'amplitudes': [0.7652966], 'length_mus': 0.512}
    #     seq.asc(pd2g1=pd2g1, gateMW=True, name='MW')
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(14.976), A2=True, name='Laser A2')
    #     seq.asc(length_mus=E.round_length_mus_to_x_multiple_ps(1.024), name='Count')


    #     seq.start_new_segment(name='decay', loop_count=1)
    #     seq.asc(name='decay', length_mus=E.round_length_mus_to_x_multiple_ps(0.016))
            
    #     # self.awg.mcas.status = 1
    #     self._awg.mcas_dict.stop_awgs()
    #     self._awg.mcas_dict['Rabi'] = seq
    #     self._awg.mcas_dict.print_info()
    #     self._awg.mcas_dict['Rabi'].run()
    #     for key, val in ancient_self_variables.items():  # restore the ancient variables
    #         exec(f"self.{key}={val}")
    def setup_seq(
            self,
            rabi_Tau_Min=None,
            rabi_Tau_Max=None,
            rabi_Tau_Step=None,
            rabi_Tau_Decay=None,
    
            rabi_MW1=None,
            rabi_MW1_Freq=None,
            rabi_MW1_Power=None,
            rabi_MW2=None,
            rabi_MW2_Freq=None,
            rabi_MW2_Power=None,
            rabi_MW3=None,
            rabi_MW3_Freq=None,
            rabi_MW3_Power=None,
            rabi_MW4=None,
            rabi_MW4_Freq=None,
            rabi_MW4_Power=None,
            rabi_MW4_Duration=None,
            rabi_MW5=None,
            rabi_MW5_Freq=None,
            rabi_MW5_Power=None,
            rabi_MW5_Duration=None,
    
            rabi_A1=None,
            rabi_A2=None,
            rabi_A1Readout=None,
            rabi_A2Readout=None,
            rabi_InitTime=None,
            rabi_DecayInit=None,
            rabi_RepumpDecay=None,
            rabi_CWRepump=None,
            rabi_PulsedRepump=None,
            rabi_RepumpDuration=None,
            rabi_AOMDelay=None,
            rabi_IntegrationTime=None,
            rabi_Binning=None,
            rabi_Interval=None,
            rabi_PeriodicSaving=None,
            rabi_Stoptime=None,
    
            rabi_ReadoutTime=None,
            rabi_ReadoutDecay=None
    ):
        gateMW_dur = 0.256
        self.round_to = 16
        round_to = self.round_to
    
        ancient_self_variables = {}
        sig = inspect.signature(self.setup_seq)
        for parameter in sig.parameters.keys():
            # print(parameter)
            exec(f"ancient_self_variables['{parameter}']=self.{parameter}")
            if locals()[parameter] != None:
                exec(f"self.{parameter}={parameter}")
                # print(parameter)
                # exec(f'print(self.{parameter})')
    
        # Setup list of all frequencies which the sequence should output.
        self.tau_duration = np.unique(E.round_length_mus_to_x_multiple_ps(
            np.arange(self.rabi_Tau_Min, self.rabi_Tau_Max + self.rabi_Tau_Step, self.rabi_Tau_Step) / 1000))
        self.number_of_points_per_line = len(self.tau_duration)
        self.time_differences.stop()
        time.sleep(0.02)  # maybe the timetagger would get too much commands at the same time
    
        self.time_differences = self.setup_time_tagger(
            n_histograms=len(self.tau_duration),
            binwidth=int(self.rabi_Binning * 1000), # rabi_Binning input is in ns.
            n_bins=int(self.rabi_ReadoutTime / self.rabi_Binning)
            )

        #probaly unused by now
        self.power = []
        if self.rabi_MW2:
            self.power += [self.rabi_MW2_Power]
        if self.rabi_MW3:
            self.power += [self.rabi_MW3_Power]
    
        self.power = np.asarray(self.power)
        self.power = self.power_to_amp(self.power)
        #until here

        Powers={}
        MWes=["MW1","MW2","MW3","MW4","MW5"]
        _powers=[self.rabi_MW1_Power,self.rabi_MW2_Power,self.rabi_MW3_Power,self.rabi_MW4_Power,self.rabi_MW5_Power]
        if not self.rabi_unit:
            _powers=self.power_to_amp(_powers)
        Powers.update(zip(MWes,_powers))


        if (np.sum(_powers[:1]) > 1) or (_powers[0]>1):
            logger.error(
                "Combined Microwavepower of all active channels too high! Need value below 1. Value of {} was given. Check MW 4 and 5.",
                np.sum(_powers))
            raise Exception
    
        seq = self._awg.mcas(name="Rabi", ch_dict={"2g": [1, 2], "ps": [1]})
        # generate segment of repump which starts at each repetition of the sequence.
        seq.start_new_segment("SYNCING")
        seq.asc(name='tt_sync1', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, self.round_to), memory=True)        
        seq.asc(name='tt_sync2', length_mus=E.round_length_mus_to_x_multiple_ps(0.016, self.round_to), gate=True)
        
        seq.start_new_segment("Start")
        if self.rabi_PulsedRepump:
            print("Rabi Pulsed Repump: ", self.rabi_PulsedRepump)
            seq.asc(name='repumpOn',
                    length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_RepumpDuration, round_to),
                    repump=True)
            seq.asc(name='repumpOff',
                    length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_RepumpDecay, round_to),
                    repump=False)
    
        freq_init = np.array([self.rabi_MW2_Freq, self.rabi_MW3_Freq])[[self.rabi_MW2, self.rabi_MW3]]

        power_init = np.array(_powers[1:3])[[self.rabi_MW2, self.rabi_MW3]]
    
        # Values for flip after tau pulse, for projection if central transition was measured
        freq_Cpi = np.asarray([self.rabi_MW4_Freq, self.rabi_MW5_Freq])[[self.rabi_MW4, self.rabi_MW5]]

        power_Cpi = np.array(_powers[3:])[[self.rabi_MW4, self.rabi_MW5]]
    
        # Values for flip after tau pulse if pi duration is different for MW4 and MW5
        freq_Cpi_2 = np.asarray([self.rabi_MW4_Freq, self.rabi_MW5_Freq])[
            [self.rabi_MW4 and self.rabi_MW4_Duration > self.rabi_MW5_Duration,
                self.rabi_MW5 and self.rabi_MW4_Duration < self.rabi_MW5_Duration]]
        power_Cpi_2 = np.array(_powers[3:])[[self.rabi_MW4 and self.rabi_MW4_Duration > self.rabi_MW5_Duration,
                self.rabi_MW5 and self.rabi_MW4_Duration < self.rabi_MW5_Duration]]
    
        if (self.rabi_DecayInit - gateMW_dur) > 0:
            rabi_DecayInit = self.rabi_DecayInit - gateMW_dur
        else:
            rabi_DecayInit = self.rabi_DecayInit
    
        for duration in self.tau_duration:
            seq.start_new_segment("Init")
    
            if (self.rabi_A1 or self.rabi_A2 or self.rabi_CWRepump) and (self.rabi_MW2 or self.rabi_MW3):
                seq.asc(name="init_sine" + str(duration),
                        pd2g1={"type": self.waveform, "frequencies": freq_init, "amplitudes": power_init},
                        A1=self.rabi_A1,
                        A2=self.rabi_A2,
                        laser = True,
                        repump = self.rabi_CWRepump,
                        gateMW=True,
                        length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_InitTime, 64)
                        )
                seq.asc(name='Init_decay' + str(duration), length_mus=rabi_DecayInit, A1=False, A2=False)
            elif self.rabi_A1 or self.rabi_A2 or self.rabi_CWRepump:
                seq.asc(name='init_no_sine',
                        A1=self.rabi_A1,
                        A2=self.rabi_A2,
                        laser = True,
                        repump = self.rabi_CWRepump,
                        length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_InitTime, 64)
                        )
                seq.asc(name='Init_decay' + str(duration),
                        length_mus=E.round_length_mus_to_x_multiple_ps(rabi_DecayInit, 64), A1=False, A2=False)
            else:
                logger.warning("No Laser assigned for Init Sequence.")
    
            seq.asc(name="gateMW", gateMW=True, length_mus=E.round_length_mus_to_x_multiple_ps(gateMW_dur, 64))
            seq.asc(name="Tau_pulse" + str(duration),
                    pd2g1={"type": self.waveform, "frequencies": [self.rabi_MW1_Freq],
                            "amplitudes":[_powers[0]]},
                    length_mus=duration,
                    gateMW=True)  # self.rabi_piPulseDuration is divided by 1000 to be in µs
    
            if self.rabi_MW4 or self.rabi_MW5:
                seq.start_new_segment("Projecting_Pulse")
                seq.asc(name="flip", pd2g1={"type": "sine", "frequencies": freq_Cpi, "amplitudes": power_Cpi},
                        length_mus=E.round_length_mus_to_x_multiple_ps(
                            min(self.rabi_MW4_Duration, self.rabi_MW5_Duration) / 1000, round_to), gateMW=True
                        )
                if self.rabi_MW4_Duration != self.rabi_MW5_Duration:
                    seq.asc(name="flip",
                            pd2g1={"type": "sine", "frequencies": freq_Cpi_2, "amplitudes": power_Cpi_2},
                            length_mus=E.round_length_mus_to_x_multiple_ps(
                                abs(self.rabi_MW4_Duration - self.rabi_MW5_Duration) / 1000, round_to),
                            gateMW=True
                            )
            seq.asc(name='Tau_pulse_decay',
                    length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_Tau_Decay / 1000, round_to),# self.rabi_Tau_Decay is divided by 1000 to be in µs 
                    A1=False,
                    A2=False)
                   
            seq.start_new_segment("Readout")
            seq.asc(name='readout',
                    length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_ReadoutTime / 1000, 64),
                    A1=self.rabi_A1Readout, A2=self.rabi_A2Readout, repump = self.rabi_CWRepump, gate=True,laser = True)
            seq.asc(name='readout_decay',
                    length_mus=E.round_length_mus_to_x_multiple_ps(self.rabi_ReadoutDecay / 1000, 64), A1=False,
                    A2=False, gate=True)
    
        # self.awg.mcas.status = 1
        self._awg.mcas_dict.stop_awgs()
        self._awg.mcas_dict['Rabi'] = seq
        self._awg.mcas_dict.print_info()
        self._awg.mcas_dict['Rabi'].run()
        for key, val in ancient_self_variables.items():  # restore the ancient variables
            exec(f"self.{key}={val}")

    def do_fit(self, x_data, y_data, tag):
        x_data = np.asarray(x_data, dtype=float)
        y_data = np.asarray(y_data, dtype=float)
        if x_data.size < 4 or y_data.size != x_data.size:
            raise ValueError("Rabi fitting requires at least four matching data points.")

        self.interpolated_x_data = np.linspace(
            x_data.min(), x_data.max(), x_data.size * 10
        )

        def sine(x, amplitude, frequency, phase, offset):
            return amplitude * np.sin(2 * np.pi * frequency * x + phase) + offset

        def sine_decay(x, amplitude, frequency, phase, offset, decay):
            return (
                amplitude
                * np.exp(-x / decay)
                * np.sin(2 * np.pi * frequency * x + phase)
                + offset
            )

        if tag in ("Cosinus", "Cosinus+Phase"):
            model = Model(sine)
        elif tag == "Cosinus+Decay":
            model = Model(sine_decay)
        else:
            raise ValueError(f'Unknown Rabi fit function "{tag}".')

        x_span = float(np.ptp(x_data))
        if x_span <= 0:
            raise ValueError("Rabi fitting requires a non-zero tau range.")

        y_range = float(np.ptp(y_data))
        spacing = float(np.median(np.diff(np.sort(x_data))))
        frequency_guess = 1 / x_span
        if spacing > 0 and x_data.size > 2:
            spectrum = np.abs(np.fft.rfft(y_data - np.mean(y_data)))
            frequencies = np.fft.rfftfreq(x_data.size, d=spacing)
            if spectrum.size > 1:
                frequency_guess = float(frequencies[np.argmax(spectrum[1:]) + 1])
        params = model.make_params(
            amplitude=max(y_range / 2, np.finfo(float).eps),
            frequency=max(frequency_guess, np.finfo(float).eps),
            phase=0.0,
            offset=float(np.mean(y_data)),
        )
        params["frequency"].min = 0
        params["amplitude"].min = 0
        if tag == "Cosinus+Decay":
            params.add("decay", value=max(x_span, np.finfo(float).eps), min=1e-12)

        result = model.fit(y_data, params, x=x_data)
        self.fit_data = np.asarray(
            result.eval(x=self.interpolated_x_data), dtype=float
        )
        self.Amplitude_Fit = str(round(result.params["amplitude"].value, 2))
        self.Frequency_Fit = str(round(result.params["frequency"].value, 2))
        self.Phase_Fit = str(round(result.params["phase"].value * 180 / np.pi, 2))
        self.pi_pulse = round(1 / result.params["frequency"].value / 2, 3)
        self.rabi_FitParams = (
            f"Amplitude: {self.Amplitude_Fit}\n"
            f"Frequency (MHz): {self.Frequency_Fit}\n"
            f"Pi pulse (µs): {self.pi_pulse}\n"
            f"Phase: {self.Phase_Fit}"
        )
        self.sigFitPerformed.emit(float(self.pi_pulse))
        return self.interpolated_x_data, self.fit_data, result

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