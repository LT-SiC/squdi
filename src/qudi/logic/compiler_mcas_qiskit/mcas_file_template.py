# coding=utf-8 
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

def ret_ret_mcas(pdc):
	def ret_mcas(self, current_iterator_df, sequence_name = None):
		sequence_name = 'NuclearOps' if sequence_name is None else sequence_name
		mcas = MultiChSeq(name=sequence_name, ch_dict={'2g': [1, 2], 'ps': [1]})
		for idx, _I_ in current_iterator_df.iterrows():

			# TODO: init system
			print('init system')
			# TODO: perform meaurement
			print('perform measurement')
			# TODO: perform readout
			print('perform readout')
			
			self.queue._gated_counter.set_n_values(mcas, self.number_of_simultaneous_measurements, n_vals = _I_['n_vals'])
		return mcas
	return ret_mcas
 
def settings(pdc={}):
	ana_seq = [ # TODO: adapt if no SSR is used
		['init', '<', 9, 0, 0, 1],
		['result', '>',9, 0, 0, 1], # Put "int(_I_['n_ssr']" as nlp_per_point?
		['init', '>', 6, 1, 0, 1],
		]
		

	sch.settings(
		nuclear=nuclear,
		ret_mcas=ret_ret_mcas(pdc),
		analyze_sequence=ana_seq,
		pdc=pdc,
		meas_code=meas_code)

	# nuclear.x_axis_title = 'X-axis title'
	nuclear.analyze_type = 'average'
	
	nuclear.do_ple_refocusA2 = True
	nuclear.do_confocal_A1A2_refocus = True

	nuclear.ple_refocus_interval = 200
	nuclear.confocal_refocus_interval = 200  # seconds

	nuclear.queue._gated_counter.trace.consecutive_valid_result_numbers = [0]
	nuclear.queue._gated_counter.trace.average_results = False
	

	nuclear.parameters = OrderedDict(
		(
			('sweeps', range(30)),
			('n_vals', [1000]),
		)
	)
	nuclear.number_of_simultaneous_measurements = 1

def run_fun(abort, **kwargs):
	print(1,' Nuclear started!!!')
	nuclear.queue = kwargs['queue']
    nuclear.queue._gated_counter.readout_duration = 40*1e6
    nuclear.debug_mode = False
    settings()

    print('run_fun started')
    nuclear.run(abort)