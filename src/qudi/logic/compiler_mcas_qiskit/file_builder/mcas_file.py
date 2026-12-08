import os 
import textwrap

# TODO: make this compatible with the latest version of the queuelogic.
# Transition_calibration can be used as blanko
operations_file_name = "operations"
indent_level = "\t\t\t"
alias_for_operations = "op"

class Mcas_file: 

    def __init__(self, sequences, parameters=None):
        self.__content = ""
        self.add_header()
        self.add_sequence_part(sequences)
        self.add_settings()
        self.add_nuclear_params(parameters)
        self.add_run_fun()
    
    def get_content(self): 
        return self.__content

    def add_header(self): 
        self.__content += mcas_header

    def add_nuclear_params(self, parameters): 
        self.__content += ("\tnuclear.parameters = OrderedDict(\n"
        "\t\t(\n")
        if isinstance(parameters, list):
            for param in parameters: 
                self.__content += "\t\t\t{}\n".format(param)
        self.__content += "\t\t)\n\t)\n"
    
    def add_sequence_part(self, sequences): 
        if isinstance(sequences, list):
            for line in sequences:
                line = ".".join((alias_for_operations, line))
                indented_line = textwrap.indent(text=line, prefix=indent_level) 
                self.__content += indented_line + '\n'
        else:
            raise TypeError("The sequences must be in a list!")

    def add_settings(self): 
        self.__content += mcas_settings
    
    def add_run_fun(self): 
        self.__content += run_fun


mcas_header = ("# coding=utf-8 \n"
"# Initializes the system, runs circuit gates, and iteratively reads one spin. \n"
"import os \n" 
"from importlib import reload \n"
"from qudi.logic.mcas.sequence import MultiChSeq as MultiChSeq \n"
"import qudi.logic.mcas.elements as E \n"
"import qudi.notebooks.UserScripts.helpers.sequence_creation_helpers as sch; reload(sch) \n"
"import qudi.notebooks.UserScripts.helpers.shared as shared; reload(shared) \n"
"import qudi.notebooks.UserScripts.helpers.snippets_awg as sna; reload(sna) \n"
"import qudi.notebooks.UserScripts.helpers.shared as ush; reload(ush) \n"
"import qudi.logic.compiler_mcas_qiskit.operation_definitions.operations as op; reload(op) \n"
"from collections import OrderedDict \n \n"
"seq_name = os.path.basename(__file__).split('.')[0] \n"
"nuclear = sch.create_nuclear(__file__) \n"
"with open(os.path.abspath(__file__).split('.')[0] + '.py', 'r') as f: \n"
"\tmeas_code = f.read() \n \n"
"def ret_ret_mcas(pdc):\n"
"\tdef ret_mcas(self, current_iterator_df, sequence_name = None):\n"
"\t\tsequence_name = 'NuclearOps' if sequence_name is None else sequence_name\n"
"\t\tmcas = MultiChSeq(name=sequence_name, ch_dict={'2g': [1, 2], 'ps': [1]})\n"
"\t\tfor idx, _I_ in current_iterator_df.iterrows():\n\n")



mcas_settings = ("\n\t\t\tself.queue._gated_counter.set_n_values(mcas, self.number_of_simultaneous_measurements, n_vals = _I_['n_vals'])\n"
"\t\treturn mcas\n"
"\treturn ret_mcas\n \n"
"def settings(pdc={}):\n"
"\tana_seq=[\n"
"\t['init', '<', 9, 0, 0, 1],\n"
"\t['init', '>', 9, 0, 0, 1],\n"
"\t['result', '>', 6, 1, 0, 1],\n"
"\t]\n\n"
"\tsch.settings(\n"
"\t\tnuclear=nuclear,\n"
"\t\tret_mcas=ret_ret_mcas(pdc),\n"
"\t\tanalyze_sequence=ana_seq,\n"
"\t\tpdc=pdc,\n"
"\t\tmeas_code=meas_code)\n\n"
"\tnuclear.x_axis_title = 'tau_half [mus]'\n"
"\tnuclear.analyze_type = 'average'\n\n"
"\tnuclear.queue._gated_counter.trace.consecutive_valid_result_numbers = [0]\n"
"\tnuclear.queue._gated_counter.trace.average_results = False\n\n"
"\tnuclear.number_of_simultaneous_measurements = 1\n\n")


run_fun = ("def run_fun(abort, **kwargs):\n"
"\tnuclear.queue = kwargs['queue']\n"
"\tnuclear.debug_mode = False\n"
"\tsettings()\n"
"\tprint('Script from Circuit Studio started')\n"
"\tnuclear.run(abort)")

