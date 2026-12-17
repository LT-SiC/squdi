# coding=utf-8
import numpy as np
import os
from importlib import reload

from qudi.logic.mcas.sequence import MultiChSeq as MultiChSeq
from qudi.logic.ddrf_grape.mcas import append_ddrf_grape
import qudi.logic.mcas.elements as E
import qudi.notebooks.UserScripts.helpers.sequence_creation_helpers as sch; reload(sch)
import qudi.notebooks.UserScripts.helpers.shared as shared; reload(shared)
import qudi.notebooks.UserScripts.helpers.snippets_awg as sna; reload(sna)
import qudi.notebooks.UserScripts.helpers.shared as ush; reload(ush)

from collections import OrderedDict

seq_name = os.path.basename(__file__).split('.')[0]
nuclear = sch.create_nuclear(__file__)
with open(os.path.abspath(__file__).split('.')[0] + ".py", 'r') as f:
    meas_code = f.read()

__TAU_HALF__ = 2*192/12e3
__SAMPLE_FREQUENCY__ = 12e3#e.__SAMPLE_FREQUENCY__

def ret_ret_mcas(pdc):
    def ret_mcas(self, current_iterator_df, sequence_name = None):        
        sequence_name = 'NuclearOps' if sequence_name is None else sequence_name
        mcas = MultiChSeq(name=sequence_name, ch_dict={'2g': [1, 2], 'ps': [1]})
        tt = self.queue._tt
        trans = {}
        for idx, _I_ in current_iterator_df.iterrows():
            for t in ['L','C','R']:
                for i in [1,2]:
                    trans[t+str(i)] = self.queue._tt.mfl(td={self.queue._tt.si29_list[0]:[-0.5,0.5]}, ms_trans=t)[i-1]
            if _I_['state'] == '-3/2':
                state = 'm12'
                transition = 'L' + _I_['init_nuc_state']
            else:
                state = 'p12'
                transition = 'R' + _I_['init_nuc_state']
            sna.repump(mcas, 10)
            sna.electron_init(mcas, state, _I_['init_time'], [trans['L1'],trans['L2']], [trans['R1'],trans['R2']], segment_length = 10, max_amp = 0.15)
            mcas.start_new_segment(name='sequence', loop_count = 1)
            mcas.asc(length_mus=E.round_length_mus_to_x_multiple_ps(1))
            
            amp, pi_dur, pi2_dur = sna.get_hardcoded_e_values_for_control(transition)

            #phases = sch.sc.__PHASES_DD__[_I_['dd_type']]*2
            phases = [0, 90] * 10#phases[:20] # just to get 20 pulses for now
            rf_rp = tt.rp('si5 ms-1.5', source='file')

            append_ddrf_grape(
                mcas = mcas,
                filepath = _I_['wavefile'],
                rf_rp = rf_rp, 
                # mw duration is already fixed by the waveform file
                # number of pi pulses is also fixed by waveform
                mw_frequency = trans[transition],
                mw_amplitude = amp,
                mw_phases_deg = phases,
                rf_phase_deg = 0.0, # global phase offset to rf drive
                tni = None
            )

            sna.ssr(mcas = mcas, queue=self.queue, frequencies=[3000], wait_dur=0.0, robust=False,
                nuc='ple_A2', mixer_deg=-90, eom_ampl=0.0, step_idx=0, laser_dur=E.round_length_mus_to_x_multiple_ps(_I_['t_read']))
        
        self.queue._gated_counter.set_n_values(mcas, self.number_of_simultaneous_measurements)

        return mcas
    return ret_mcas

def settings(pdc={}):
    ana_seq=[
        ['result', '>', 1, 1, 0, 1],
    ]
    sch.settings(
        nuclear=nuclear,
        ret_mcas=ret_ret_mcas(pdc),
        analyze_sequence=ana_seq,
        pdc=pdc,
        meas_code=meas_code
    )

    nuclear.x_axis_title = 'Freq [MHz]'
    #nuclear.analyze_type = 'consecutive'
    nuclear.analyze_type = 'average' #experimental feature for the fast 
    nuclear.save_smartly = False
    #PLE refocus
    nuclear.do_ple_refocusA1 = False #not used 
    nuclear.do_ple_refocusA2 = False

    # ODMR refocus
    nuclear.refocus_cw_odmr = False
    nuclear.refocus_pulsed_odmr = False

    #confocal refocus
    nuclear.do_confocal_repump_refocus = False
    nuclear.do_confocal_A1A2_refocus = False
    nuclear.do_confocal_A2MW_refocus = False
    nuclear.check_A2_power = False
    nuclear.do_repump = False

    nuclear.ple_refocus_interval = 200
    nuclear.confocal_refocus_interval = 1200  # seconds
    nuclear.odmr_refocus_interval= 1800

    #rabi refocus ?

    nuclear.queue._gated_counter.trace.consecutive_valid_result_numbers = [0]
    nuclear.queue._gated_counter.trace.average_results = False

    nuclear.parameters = OrderedDict( 
        (
            ('sweeps', range(10)),

            ('init_time', [100]),
            ('state', ['-3/2']),
            ('init_nuc_state', ['2']),
            ('dd_type', ['xy16']),

            ('t_read', [1.024 * 3]),
            ('wavefile',['C:\\Users\\ehess\\OneDrive\\Dokumente\\Data\\WaveFiles\\ddrf_grape.dat']),
        )
    )
    nuclear.number_of_simultaneous_measurements = 40 # len(nuclear.parameters['mw_freq']//4)

def run_fun(abort, **kwargs):
    print(1,' Nuclear started!!!')
    nuclear.queue = kwargs['queue']
    nuclear.queue._gated_counter.readout_duration = 40*1e6
    nuclear.pld.fit_function='lorentz'
    nuclear.hashed = False
    nuclear.debug_mode = False
    settings()

    print('run_fun started')
    nuclear.run(abort)