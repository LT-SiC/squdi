import time
from typing import Optional

import numpy as np
from PySide6 import QtCore

from qudi.core.connector import Connector
from qudi.core.module import LogicBase
from qudi.core.statusvariable import StatusVar


#PulseStreamer is tured on in "pulsed_measurement_logic.pulse_generator_on"
#In order to be able to stream anything, a sequence has to be uploaded beforehand.


class SetupControlLogic(LogicBase):
    """ Logic module agreggating multiple hardware switches.

    Example config:

    setup_control_logic:
        module.Class: 'setup_control_logic.SetupControlLogic'
        connect:
            mcas_holder: 'mcas_dict_holder'
    """

    sigUpdate = QtCore.Signal()

    mcas_holder = Connector(interface='McasDictHolderInterface')

    MW1_freq = StatusVar(name='MW1_freq', default=70)
    MW2_freq = StatusVar(name='MW2_freq', default=140)
    MW3_freq = StatusVar(name='MW3_freq', default=210)
    MW1_power = StatusVar(name='MW1_Power', default=-21)
    MW2_power = StatusVar(name='MW2_Power', default=-21)
    MW3_power = StatusVar(name='MW3_Power', default=-21)
    Repump_power = StatusVar(name='Repump_power', default=0.0002)

    SigReadPower= QtCore.Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._AOM_volt = 1.0
        self.read_power = '-'
        self.enable_MW1 = False
        self.enable_MW2 = False
        self.enable_MW3 = False
        self.enable_A1 = False
        self.enable_A2 = False
        self.enable_Repump = False
        self.enable_Green = False
        self.laser = False
        self.active_channels = []
        self.flip_mirror = False
    
    def on_activate(self):
        """ Prepare logic module for work.
        """

        self._awg = self.mcas_holder()
        self.flipmirror_sequence_created = False
        self.ps=self._awg.mcas_dict.awgs["ps"]

        self.actual_repump_power=self.Repump_power

    def on_deactivate(self):
        """ Deactivate module.
        """
        self.enable_MW1:bool=False
        self.enable_MW2:bool=False
        self.enable_MW3:bool=False
        self.enable_A1:bool=False
        self.enable_A2:bool=False
        self.enable_Repump:bool=False
        self.enable_Green:bool=False
        self.laser:bool=False
        self.AOM_volt=0
        self._awg.mcas_dict.stop_awgs()
        self.write_to_pulsestreamer()

    @property
    def AOM_volt(self):
        #print("getting AOM Volt")
        return self._AOM_volt

    @AOM_volt.setter
    def AOM_volt(self,val):
        #print("setting AOM Volt", val)
        if val>1:
            val=1
            print("Correcting AOM analog Amplitude to 1")
        elif val<0:
            val=0
            print("Correcting AOM analog Amplitude to 0")
        self._AOM_volt=val
        self.ps.analog_volt=self._AOM_volt
        #self.write_to_pulsestreamer()

    @AOM_volt.deleter
    def AOM_volt(self):
        #print("deleting OAM Volt")
        del self._AOM_volt

    def power_to_amp(self, power_dBm, impedance=50):
        power_dBm = np.atleast_1d(power_dBm)
        P_watts = 10**(power_dBm / 10) * 1e-3
        V_rms = np.sqrt(P_watts * impedance)
        V_pp = V_rms * 2 * np.sqrt(2)
        return V_pp / 0.35 #awg_amplitude
        #return V_pp / float(self.awg_device.amp1) #awg_amplitude

    def setup_seq(
        self,
        enable_A1: Optional[bool] = None,
        enable_A2: Optional[bool] = None,
        enable_Repump: Optional[bool] = None,
        enable_Green: Optional[bool] = None,
        enable_MW1: Optional[bool] = None,
        MW1_power: Optional[float] = None,
        MW1_freq: Optional[float] = None,
        enable_MW2: Optional[bool] = None,
        MW2_power: Optional[float] = None,
        MW2_freq: Optional[float] = None,
        enable_MW3: Optional[bool] = None,
        MW3_freq: Optional[float] = None,
        MW3_power: Optional[float] = None,
        ):
        settings = (
            ('enable_A1', enable_A1),
            ('enable_A2', enable_A2),
            ('enable_Repump', enable_Repump),
            ('enable_Green', enable_Green),
            ('enable_MW1', enable_MW1),
            ('MW1_power', MW1_power),
            ('MW1_freq', MW1_freq),
            ('enable_MW2', enable_MW2),
            ('MW2_power', MW2_power),
            ('MW2_freq', MW2_freq),
            ('enable_MW3', enable_MW3),
            ('MW3_power', MW3_power),
            ('MW3_freq', MW3_freq),
        )
        for attribute, value in settings:
            if value is not None:
                setattr(self, attribute, value)

        self.laser = self.enable_A1 or self.enable_A2
        self.power = []
        if self.enable_MW1:
            self.power += [self.MW1_power]
        if self.enable_MW2:
            self.power += [self.MW2_power]
        if self.enable_MW3:
            self.power += [self.MW3_power]

        self._awg.mcas_dict.stop_awgs()

        
        if not self.power and not (
            self.enable_A1 or self.enable_A2 or self.enable_Repump or self.enable_Green
        ):
            self.log.debug("SetupControlLogic: stopping AWGs")
            return
        
        # if len(self.power)==0 and (self.enable_A1 == False and self.enable_A2 == False and self.enable_Repump == True and self.enable_Green == False):
        #     self._awg.mcas_dict['repump'].run()
        #     return
        # if len(self.power)==0 and (self.enable_A1 == True and self.enable_A2 == False and self.enable_Repump == False and self.enable_Green == False):
        #     self._awg.mcas_dict['A1'].run()
        #     return
        # if len(self.power)==0 and (self.enable_A1 == False and self.enable_A2 == True and self.enable_Repump == False and self.enable_Green == False):
        #     self._awg.mcas_dict['A2'].run()
        #     return
        # if len(self.power)==0 and (self.enable_A1 == False and self.enable_A2 == False and self.enable_Repump == False and self.enable_Green == True):
        #     self._awg.mcas_dict['green'].run()
        #     return
        # if len(self.power)==0 and (self.enable_A1 == True and self.enable_A2 == True and self.enable_Repump == True and self.enable_Green == False):
        #     self._awg.mcas_dict['RepumpAndA1AndA2'].run()
        #     return
        

        self.power = np.asarray(self.power)
        self.power=self.power_to_amp(self.power)
        if np.sum(self.power)>1:
            self.log.error(
                "Combined microwave power of all active channels is too high "
                "(amplitude sum must be below 1; received %s).",
                np.sum(self.power),
            )
            raise ValueError("Combined microwave power of all active channels is too high")
            
        # generate a single MW sequence with the needed mw frequencies and play is continuously until the measurement is stopped,
        # either by the stop button, the runtime, or number of sequence repetitions.
        seq = self._awg.mcas(name="setupcontrol", ch_dict={"2g": [1, 2], "ps": [1]})
        frequencies = np.array([self.MW1_freq, self.MW2_freq, self.MW3_freq])[[self.enable_MW1, self.enable_MW2, self.enable_MW3]]
        seq.start_new_segment("Microwaves"+str(frequencies), loop_count=200)
        if len(self.power) == 0:
            # seq.asc(name="without MW",
            #         A1=self.enable_A1,
            #         A2=self.enable_A2,
            #         laser=True,
            #         repump=self.enable_Repump,
            #         green=self.enable_Green,
            #         length_mus=50
            #         )
            
            #### experimental
            self.log.debug("Running laser-only setup control")
            channels = []
            for name, used in zip(
                ['A2', 'A1', 'repump', 'green'],
                [self.enable_A2, self.enable_A1, self.enable_Repump, self.enable_Green],
            ):
                if used:
                    channels.append(name)

            if "A1" in channels or "A2" in channels:
                channels.append("laser")

            self._awg.mcas_dict.awgs["ps"].constant(
                pulse=(0, channels, self._awg.mcas_dict.awgs["ps"].analog_volt, 0)
            )
            return

            
        else:
            self.log.debug("Running setup control with microwaves")
            seq.asc(name="with MW", pd2g1={"type": "sine", "frequencies": frequencies, "amplitudes": self.power},
                    A1=self.enable_A1,
                    A2=self.enable_A2,
                    laser=True,
                    gateMW=True,
                    repump=self.enable_Repump,
                    green=self.enable_Green,
                    length_mus=50
                    )

        self._awg.mcas_dict["setupcontrol"] = seq
        #self._awg.mcas_dict.print_info()
        self._awg.mcas_dict["setupcontrol"].run()
        return
    
    def write_to_pulsestreamer(self):
        self.active_channels=list(filter(("").__ne__, ["A1"*self.enable_A1,"A2"*self.enable_A2,"laser"*self.laser,"green"*self.enable_Green,"repump"*self.enable_Repump,'FlipMirror'*self.flip_mirror]))
        #self.active_channels=list(filter(("").__ne__, [])) #This turns off all lasers when adjusting the AOM power
        self.ps.constant(pulse=(0,self.active_channels,self.AOM_volt,0)) #Ok this is actually not the power we set but the analog input on the A2 AOM

    def MW_on(self):
        return self.enable_MW1 or self.enable_MW2 or self.enable_MW3

    def run(self):
        # if self.MW_on():
        #     self.setup_seq()
        # else:
        #     self._awg.mcas_dict.stop_awgs()
        #     self.write_to_pulsestreamer()
        self.setup_seq()
        
    def A1_Button_Clicked(self,on):
        #print('done something with A1_Button')
        self.enable_A1=on
        self.run()

    def A2_Button_Clicked(self,on):
        #print('done something with A2_Button')
        self.enable_A2=on
        self.run()

    def Repump_Button_Clicked(self,on):
        #print('done something with Repump_Button')
        self.enable_Repump=on
        self.run()

    def Green_Button_Clicked(self,on):
        #print('done something with Green_Button')
        self.enable_Green=on
        self.run()

    def MW1_on_Button_Clicked(self,on):
        #print('done something with MW1_on_Button')
        self.enable_MW1=on
        self.run()

    def MW2_on_Button_Clicked(self,on):
        #print('done something with MW2_on_Button')
        self.enable_MW2=on
        self.run()

    def MW3_on_Button_Clicked(self,on):
        #print('done something with MW3_on_Button')
        self.enable_MW3=on
        self.run()
        
    def MW1_power_DoubleSpinBox_Edited(self,value):
        #print('done something with MW1_power_DoubleSpinBox. Value=',value)
        self.MW1_power=value

    def MW2_power_DoubleSpinBox_Edited(self,value):
        #print('done something with MW2_power_DoubleSpinBox. Value=',value)
        self.MW2_power=value

    def MW3_power_DoubleSpinBox_Edited(self,value):
        #print('done something with MW3_power_DoubleSpinBox. Value=',value)
        self.MW3_power=value

    def MW1_freq_DoubleSpinBox_Edited(self,value):
        #print('done something with MW1_freq_DoubleSpinBox. Value=',value)
        self.MW1_freq=value

    def MW2_freq_DoubleSpinBox_Edited(self,value):
        #print('done something with MW2_freq_DoubleSpinBox. Value=',value)
        self.MW2_freq=value

    def MW3_freq_DoubleSpinBox_Edited(self,value):
        #print('done something with MW3_freq_DoubleSpinBox. Value=',value)
        self.MW3_freq=value

    def Flipmirror_Button_Clicked(self,on):
        awg_running_seq="" #TODO get the active running sequence
        self._awg.mcas_dict.stop_awgs()
        self.flip_mirror=True
        self.write_to_pulsestreamer()
        time.sleep(0.01)
        self.flip_mirror=False
        self._awg.mcas_dict.stop_awgs()
        # if self.MW_on():
        #     self._awg.mcas_dict["setupcontrol"].run()
        # else:
        #     self.write_to_pulsestreamer()

    def create_flipmirror_sequence(self):
        seq = self._awg.mcas(name="FlippyFloppy", ch_dict={"2g": [1,2],"ps": [1]})
        seq.start_new_segment("Start", loop_count=100)
        seq.asc(name='Flip', length_mus=500, FlipMirror=True)
        self._awg.mcas_dict.stop_awgs()
        self._awg.mcas_dict['FlippyFloppy'] = seq
        self._awg.mcas_dict.print_info()
        self.flipmirror_sequence_created = True
    
    def Autofocus_Button_Clicked(self,on):
        print('done something with Autofocus_Button')

    def Read_Power_Button_Clicked(self,on):
        #self.read_power = str(self._powercontrol._laser_power._Read_Power_button_fired()) + " nW"
        self.SigReadPower.emit()

    def Set_Power_Button_Clicked(self,on):
        #self._powercontrol._laser_power.power_target = self.set_power
        #self._powercontrol._laser_power._run()
        #self.read_power = str(self._powercontrol._laser_power._Read_Power_button_fired()) + " nW"
        #print('Set power to: ', self.read_power)
        self.SigReadPower.emit()
        self.write_to_pulsestreamer()

    


    def Set_Power_DoubleSpinBox_Edited(self,value):
        #print('done something with set_power_DoubleSpinBox. Value=',value)
        self.AOM_volt=value

    def Repump_power_doubleSpinBox_Edited(self,value): 
        self.Repump_power=value
        self.actual_repump_power=value

        #self._topticalaser.set_power(self.actual_repump_power)
        


    def StartAutoMeas_Button_Clicked(self,on):
        # save current POIs
        print("nothing happens")
        #self._save_logic.save_array_as_text(data = self._automized_measurement_logic._scanner_logic.pois, filename = 'POIs.txt', filepath = self._automized_measurement_logic.save_folder)

        # start automized measurement
        #self._automized_measurement_logic.start()

    def StopAutoMeas_Button_Clicked(self,on):
        print('nothing happend')
        #self._automized_measurement_logic.stop()

    def SavePOIs_Button_Clicked(self,on):
        print("Nothing happend")  