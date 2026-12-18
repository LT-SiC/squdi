# coding=utf-8
import numpy as np
import os
from importlib import reload

from qudi.logic.mcas.sequence import MultiChSeq as MultiChSeq
#from qudi.logic.qudip_enhanced import *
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


class IndependentRabiCalibrations:
    def __init__(self, calibrations):
        self.calibrations = calibrations

    def amplitude(self, *, tni, omega):
        if omega.ndim != 2 or omega.shape[1] != len(tni):
            raise ValueError("One transition index is required per waveform frequency")
        return np.column_stack([
            self.calibrations[i].amplitude(
                tni=[0], omega=omega[:, j:j + 1]
            ).ravel()
            for j, i in enumerate(tni)
        ])


def ret_ret_mcas(pdc):
    def ret_mcas(self, current_iterator_df, sequence_name = None):        
        sequence_name = 'NuclearOps' if sequence_name is None else sequence_name
        mcas = MultiChSeq(name=sequence_name, ch_dict={'2g': [1, 2], 'ps': [1]})
        tt = self.queue._tt
        trans = {}
        for t in ['L', 'C', 'R']:
            for i in [1, 2]:
                trans[t + str(i)] = tt.mfl(td={tt.si29_list[0]: [-0.5, 0.5]}, ms_trans=t)[i - 1]
        for idx, _I_ in current_iterator_df.iterrows():
            mcas.start_new_segment(name='Start')
            trans_idx = _I_['trans_idx']
            ampL = tt.rp('e_rabi_ou350deg-90-L'+trans_idx, omega=.5).amp
            # ampC = tt.rp('e_rabi_ou350deg-90-C'+trans_idx, period=_I_['period']).amp
            # ampR = tt.rp('e_rabi_ou350deg-90-R'+trans_idx, period=_I_['period']).amp
            

            mcas.asc(length_mus=E.round_length_mus_to_16_multiple_ps(1.024), repump = True)
            wf = E.WaveFile(
                filepath = _I_['wavefile'],
                rp=IndependentRabiCalibrations([
                    tt.rabi_parameters[f"e_rabi_ou350deg-90-{t}{trans_idx}"]
                    for t in ("L", "C", "R")
                ]),
                #tni=[0],
                tni=[0, 1, 2],
                scaling_factor=1,
                frequency_scaling_factor=1
            )

            mcas.asc(
                name='MWGate',
                lengthmus=0.256,
                gateMW=True
            )

            mcas.asc(
                name='chrestenson',
                pd2g1={"type": "robust",
                    "frequencies": [567,560,553],
                    #frequencies": [trans["L"+trans_idx], trans["C"+trans_idx], trans["R"+trans_idx]],
                    "wave_file": wf,
                    "phases": [0,0,0] 
                },
                gateMW = True
            )
            
            sna.ssr(mcas = mcas, queue=self.queue, frequencies=[3000], wait_dur=0.0, robust=False,
                nuc='offres', mixer_deg=-90, eom_ampl=0.0, step_idx=0, laser_dur=E.round_length_mus_to_16_multiple_ps(_I_['t_read']))
            
        self.queue._gated_counter.set_n_values(mcas, self.number_of_simultaneous_measurements)

        return mcas
    return ret_mcas

def settings(pdc={}):
    ana_seq=[
        ['result', '>', 1, 1, 0, 1],
    ]
        # In difference mode, the raw count totals from these two result steps are subtracted (step 0 - step 1).
    sch.settings(
        nuclear=nuclear,
        ret_mcas=ret_ret_mcas(pdc),
        analyze_sequence=ana_seq,
        pdc=pdc,
        meas_code=meas_code
    )

    nuclear.analyze_type = 'average'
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
            ('sweeps', range(100)),
            ('t_read',[0.256]),
            ('trans_idx',["2"]),
            #('wavefile',[r"C:\src\squdi\src\qudi\logic\ddrf_grape\test_WaveFile.txt"]),
            ('wavefile',[r"C:\src\squdi\src\qudi\logic\ddrf_grape\Chrestenson_WaveFile.txt"]),
            #('wavefile',[r"C:\src\squdi\src\qudi\logic\ddrf_grape\single_transitions\test_WaveFile23.txt"]),

        )
    )
    nuclear.number_of_simultaneous_measurements = 1#len(nuclear.parameters['freq'])

def run_fun(abort, **kwargs):
    print(1,' Nuclear started!!!')
    nuclear.queue = kwargs['queue']
    nuclear.queue._gated_counter.readout_duration = 10*1e6
    nuclear.pld.fit_function='lorentz'
    nuclear.hashed = False
    nuclear.debug_mode = False
    settings()

    print('run_fun started')
    nuclear.run(abort)