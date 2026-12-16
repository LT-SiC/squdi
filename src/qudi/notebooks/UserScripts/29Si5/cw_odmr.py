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

def ret_ret_mcas(pdc):
    def ret_mcas(self, current_iterator_df, sequence_name = None):        
        sequence_name = 'NuclearOps' if sequence_name is None else sequence_name
        mcas = MultiChSeq(name=sequence_name, ch_dict={'2g': [1, 2], 'ps': [1]})
        trans = {}
        for idx, _I_ in current_iterator_df.iterrows():
            mcas.start_new_segment(name='ODMR')
            mcas.asc(length_mus=20) # to reduce heat
            sna.ssr(mcas = mcas,
                    queue=self.queue,
                    nuc='cw_odmr',
                    frequencies=[_I_['freq']+_I_['add_freq']],
                    amplitudes=[_I_['amps']],
                    wait_dur=0.0,
                    robust=False,
                    mixer_deg=-90,
                    eom_ampl=0.0,
                    step_idx=0,
                    laser_dur=E.round_length_mus_to_x_multiple_ps(_I_['t_read']))
            # mcas.asc(length_mus=1) # to reduce heat
            # sna.ssr(mcas = mcas,
            #         queue=self.queue,
            #         nuc='cw_odmr',
            #         frequencies=[_I_['freq']+_I_['add_freq']],
            #         amplitudes=[0.],
            #         wait_dur=0.0,
            #         robust=False,
            #         mixer_deg=-90,
            #         eom_ampl=0.0,
            #         step_idx=0,
            #         laser_dur=E.round_length_mus_to_x_multiple_ps(_I_['t_read']))

        self.queue._gated_counter.set_n_values(mcas, self.number_of_simultaneous_measurements)

        return mcas
    return ret_mcas

def settings(pdc={}):
    ana_seq=[
        ['result', '>', 1, 1, 0, 1],
        #['result', '>', 1, 1, 0, 1],
        # ['init', '>', 1, 1, 0, 1],
        # ['init', '>', 5, 1, 0, 1],
    ]
        #what does each entry do?
        # ana_seq[0]: ? 'result' or 'init', init - for postselection
        # ana_seq[1]: ? > or <
        # ana_seq[2]: "threshold"
        # ana_seq[3]: "nlp_per_point", number of laser pulses per point. N of repetitions. 
        # ana_seq[4]: set to 100 --> no counts measured; set to 7 --> counts can be measured; --> delta - exclusion zone. n > threshold +delta, or n< threhold - delta. 
        # ana_seq[5]: "number of results" --> ssr = cnot1 + laser1 + cnot2 + laser2, -> n=2, etc.. laser2-laser1,  histograms are centered around 0, 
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
    nuclear.do_confocal_A1A2_refocus = True
    nuclear.do_confocal_A2MW_refocus = False
    nuclear.check_A2_power = False
    nuclear.do_repump = False

    nuclear.ple_refocus_interval = 200
    nuclear.confocal_refocus_interval = 200  # seconds
    nuclear.odmr_refocus_interval= 1800

    #rabi refocus ?

    nuclear.queue._gated_counter.trace.consecutive_valid_result_numbers = [0]
    nuclear.queue._gated_counter.trace.average_results = False

    nuclear.parameters = OrderedDict( 
        (
            ('sweeps', range(500)),
            ('t_read',[5]),
            ('amps',[0.6,0.4]),
            ('add_freq',[0.,-140]),
            ('freq', np.arange(5800,5825,0.5)),
        )
    )
    nuclear.number_of_simultaneous_measurements =  len(nuclear.parameters['freq'])

def run_fun(abort, **kwargs):
    print(1,' Nuclear started!!!')
    nuclear.queue = kwargs['queue']
    nuclear.queue._gated_counter.readout_duration = 60*1e6
    nuclear.pld.fit_function='lorentz'
    nuclear.hashed = False
    nuclear.debug_mode = False
    settings()

    print('run_fun started')
    nuclear.run(abort)