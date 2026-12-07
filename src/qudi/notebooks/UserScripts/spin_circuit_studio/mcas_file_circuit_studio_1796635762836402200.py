# coding=utf-8 
# Logical input state is all-zero ('0'); state preparation/readout pulses are not synthesized. 
import os 
from importlib import reload 
from qudi.logic.mcas.sequence import MultiChSeq as MultiChSeq 
import qudi.logic.mcas.elements as E 
import qudi.notebooks.UserScripts.helpers.sequence_creation_helpers as sch; reload(sch) 
import qudi.notebooks.UserScripts.helpers.shared as shared; reload(shared) 
import qudi.notebooks.UserScripts.helpers.snippets_awg as sna; reload(sna) 
import qudi.notebooks.UserScripts.helpers.shared as ush; reload(ush) 
import qudi.logic.compiler_mcas_qiskit.operation_definitions.operations as op; reload(op) 
from collections import OrderedDict 
 
seq_name = os.path.basename(__file__).split('.')[0] 
nuclear = sch.create_nuclear(__file__) 
with open(os.path.abspath(__file__).split('.')[0] + '.py', 'r') as f: 
	meas_code = f.read() 
 
def ret_ret_mcas(pdc):
	def ret_mcas(self, current_iterator_df, sequence_name = None):
		sequence_name = 'NuclearOps' if sequence_name is None else sequence_name
		mcas = MultiChSeq(name=sequence_name, ch_dict={'2g': [1, 2], 'ps': [1]})
		for idx, _I_ in current_iterator_df.iterrows():

			op.e_gate(mcas, 5674.0632739823159, 0.90000000000000002, 0.128, 0)
			op.n_gate(mcas, -1.4903469942964875, 0.80000000000000004, 300, 1.5707963267948966)
			op.cddrf_gate(mcas, 5674.0632739823159, 0.90000000000000002, 0.128, 0.128, -0.24332699999999999, -1.4903469942964875, 42.600000000000001, 2, 'xy4', 0.82200000000000006, 2.9700000000000002, 0)

			self.queue._gated_counter.set_n_values(mcas, self.number_of_simultaneous_measurements, n_vals = _I_['n_vals'])
		return mcas
	return ret_mcas
 
def settings(pdc={}):
	ana_seq=[
	['init', '<', 9, 0, 0, 1],
	['init', '>', 9, 0, 0, 1],
	['result', '>', 6, 1, 0, 1],
	]

	sch.settings(
		nuclear=nuclear,
		ret_mcas=ret_ret_mcas(pdc),
		analyze_sequence=ana_seq,
		pdc=pdc,
		meas_code=meas_code)

	nuclear.x_axis_title = 'tau_half [mus]'
	nuclear.analyze_type = 'average'

	nuclear.queue._gated_counter.trace.consecutive_valid_result_numbers = [0]
	nuclear.queue._gated_counter.trace.average_results = False

	nuclear.number_of_simultaneous_measurements = 1

	nuclear.parameters = OrderedDict(
		(
			('sweeps', range(10)),
		)
	)
def run_fun(abort, **kwargs):
	nuclear.queue = kwargs['queue']
	nuclear.debug_mode = False
	settings()
	print('Script from Circuit Studio started')
	nuclear.run(abort)