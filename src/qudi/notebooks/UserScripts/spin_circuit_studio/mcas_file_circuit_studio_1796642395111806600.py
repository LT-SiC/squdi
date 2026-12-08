# coding=utf-8 
# Initializes the system, runs circuit gates, and iteratively reads one spin. 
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

			op.initialize_system(mcas, self.queue, _I_, {'electron_state': '-3/2', 'frequencies': {'L': (5671.658273982316, 5676.468273982316), 'R': (5810.061928148052, 5814.871928148052)}, 'electron_parameters': {'1': {'amplitude': 0.9, 'pi2_amplitude': 0.5, 'e_gate_dur': 0.128}, '2': {'amplitude': 0.9, 'pi2_amplitude': 0.5, 'e_gate_dur': 0.128}}, 'readout_parameters': {'1': {'left_amplitude': 0.9, 'right_amplitude': 0.9, 'pi_duration': 0.128}, '2': {'left_amplitude': 0.9, 'right_amplitude': 0.9, 'pi_duration': 0.128}}, 'si_bath': 1.7343498441427734, 'weak_spins': [{'name': 'si3', 'parameters': {'1': {'ddrf_amp': 0.8220000000000001, 'ddrf_phase_inc': 2.97, 'ddrf_tau': 42.6, 'detuning': -0.243327, 'n_rep_ddrf': 2, 'dd_method': 'xy4', 'electron_amp': 0.9, 'increment_key': 'ddrf_rep_increment_si3_1', 'bath_frequency': 1.7343498441427734}, '2': {'ddrf_amp': 0.8220000000000001, 'ddrf_phase_inc': 2.97, 'ddrf_tau': 42.6, 'detuning': -0.243327, 'n_rep_ddrf': 2, 'dd_method': 'xy4', 'electron_amp': 0.9, 'increment_key': 'ddrf_rep_increment_si3_2', 'bath_frequency': 1.7343498441427734}}}]})
			op.e_gate(mcas, 5674.0632739823159, 0.90000000000000002, 0.128, 0)
			op.n_gate(mcas, -1.4903469942964875, 0.80000000000000004, 300, 1.5707963267948966)
			op.readout_system(mcas, self.queue, _I_, {'electron_state': '-3/2', 'frequencies': {'L': (5671.658273982316, 5676.468273982316), 'R': (5810.061928148052, 5814.871928148052)}, 'electron_parameters': {'1': {'amplitude': 0.9, 'pi2_amplitude': 0.5, 'e_gate_dur': 0.128}, '2': {'amplitude': 0.9, 'pi2_amplitude': 0.5, 'e_gate_dur': 0.128}}, 'readout_parameters': {'1': {'left_amplitude': 0.9, 'right_amplitude': 0.9, 'pi_duration': 0.128}, '2': {'left_amplitude': 0.9, 'right_amplitude': 0.9, 'pi_duration': 0.128}}, 'si_bath': 1.7343498441427734, 'weak_spins': [{'name': 'si3', 'parameters': {'1': {'ddrf_amp': 0.8220000000000001, 'ddrf_phase_inc': 2.97, 'ddrf_tau': 42.6, 'detuning': -0.243327, 'n_rep_ddrf': 2, 'dd_method': 'xy4', 'electron_amp': 0.9, 'increment_key': 'ddrf_rep_increment_si3_1', 'bath_frequency': 1.7343498441427734}, '2': {'ddrf_amp': 0.8220000000000001, 'ddrf_phase_inc': 2.97, 'ddrf_tau': 42.6, 'detuning': -0.243327, 'n_rep_ddrf': 2, 'dd_method': 'xy4', 'electron_amp': 0.9, 'increment_key': 'ddrf_rep_increment_si3_2', 'bath_frequency': 1.7343498441427734}}}]})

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
			('sweeps', range(30)),
			('state', ['-3/2']),
			('repump_time', [30]),
			('init_time', [200]),
			('t_read', [4.096]),
			('n_ssr1', [1500]),
			('n_ssr2', [1500]),
			('n_vals', [500]),
			('init_nuc_state', ['1']),
			('spin_to_read', ['e', 'si3']),
			('MW_pi2_2_added_phase', [0.0]),
			('ddrf_rep_increment_si3_1', [0]),
			('ddrf_rep_increment_si3_2', [0]),
		)
	)
def run_fun(abort, **kwargs):
	nuclear.queue = kwargs['queue']
	nuclear.debug_mode = False
	settings()
	print('Script from Circuit Studio started')
	nuclear.run(abort)