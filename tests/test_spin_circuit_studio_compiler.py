"""Tests for the TransitionTracker-backed Spin Circuit Studio compiler."""
from __future__ import annotations

import math
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import warnings
from types import SimpleNamespace
from urllib.request import Request, urlopen

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_ROOT))

from qudi.logic.compiler_mcas_qiskit.compiler_qiskit_mcas import (
    McasTranslator,
    construct_full_mcas_file,
)
from qudi.logic.spin_circuit_studio.backend.circuit import normalize
from qudi.logic.spin_circuit_studio.http_server import create_server


class FakeTransitionTracker:
    spin_name_list = ['e', '29si5', 'si3', '13c2']
    transitions = [SimpleNamespace(name='29si5 ms-1.5')]

    def __init__(self):
        self.nuclear_requests = []
        self.electron_requests = []

    def get_nuclear_pulse_parameters(
        self, qubit1, gateType=None, electron_state=None,
        protect_electron_coherence=False, electron_transition_index=None,
    ):
        self.nuclear_requests.append(
            (qubit1, gateType, electron_state, electron_transition_index)
        )
        return {
            'frequency': 8.25,
            'amplitude': 0.4,
            'phase': 90.0 if 'Y' in gateType else 0.0,
            'duration': 0.128,
            'ddrf_amp': 0.52,
            'ddrf_phase_inc': 0.3,
            'ddrf_tau': 22.0,
            'detuning': 0.04,
            'n_rep_ddrf': 2,
            'dd_method': 'knillpi',
            'electron_transition': 'L2',
            'electron_amp': 0.61,
            'electron_duration': 0.128,
        }

    def get_electron_pulse_parameters(
        self, electron_state, gate_type, electron_transition_index
    ):
        self.electron_requests.append(
            (electron_state, gate_type, electron_transition_index)
        )
        return {
            'frequency': 130.0,
            'electron_amp': 0.65 if gate_type.endswith('(PI)') else 0.42,
            'electron_duration': 0.128,
            'electron_transition': 'L2',
        }


class McasCompilerTests(unittest.TestCase):
    def test_single_qubit_gates_use_electron_and_dynamic_nuclear_mapping(self):
        tracker = FakeTransitionTracker()
        compiler = McasTranslator(tracker)
        self.assertEqual(compiler.nuclear_spins, ('si3', '13c2'))

        compiler.interprete_circuit({
            'qubits': 3,
            'gates': [
                {'type': 'x', 'row': 0, 'col': 0},
                {'type': 'rx', 'row': 1, 'col': 1, 'angle': math.pi / 2},
                {'type': 'ry', 'row': 2, 'col': 2, 'angle': math.pi},
            ],
        })

        self.assertIn(
            'e_gate(mcas, 130, 0.65000000000000002, 0.128, 0)',
            compiler.mcas_sequence_list[0],
        )
        self.assertIn('n_gate(mcas, 8.25, 0.40000000000000002, 0.128, 0)', compiler.mcas_sequence_list[1])
        self.assertIn('n_gate(mcas, 8.25, 0.40000000000000002, 0.128,', compiler.mcas_sequence_list[2])
        self.assertEqual(tracker.nuclear_requests[0][0:2], ('si3', 'X(PI2)'))
        self.assertEqual(tracker.nuclear_requests[1][0:2], ('13c2', 'Y(PI)'))
        self.assertEqual(tracker.electron_requests[0], ('-1.5', 'X(PI)', '2'))

    def test_electron_y_gate_uses_ninety_degree_phase(self):
        compiler = McasTranslator(FakeTransitionTracker())
        compiler.interprete_circuit({
            'qubits': 1,
            'gates': [{
                'type': 'ry',
                'row': 0,
                'col': 0,
                'angle': math.pi / 2,
            }],
        })

        self.assertEqual(
            compiler.mcas_sequence_list[0],
            'e_gate(mcas, 130, 0.41999999999999998, 0.128, '
            '1.5707963267948966)',
        )

    def test_ddrf_uses_controlled_gate_parameters_and_warns_about_unconditional_ddrf(self):
        tracker = FakeTransitionTracker()
        compiler = McasTranslator(tracker)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            compiler.interprete_circuit({
                'qubits': 2,
                'gates': [{
                    'type': 'ddrf',
                    'row': 0,
                    'target': 1,
                    'col': 0,
                    'axis': 'y',
                    'angle': math.pi / 2,
                    'sign': -1,
                }],
            })

        self.assertEqual(
            tracker.nuclear_requests[0],
            ('si3', 'CDDRFY(PI2)', '-1.5', '2'),
        )
        self.assertIn('cddrf_gate(mcas,', compiler.mcas_sequence_list[0])
        self.assertIn('0.128, 0.128, 0.040000000000000001, 8.25', compiler.mcas_sequence_list[0])
        self.assertEqual(len(caught), 1)
        self.assertIn('Unconditional DDRF', str(caught[0].message))

    def test_nuclear_control_and_unrequested_gates_are_rejected(self):
        compiler = McasTranslator(FakeTransitionTracker())
        with self.assertRaisesRegex(ValueError, 'control must be on electron wire 0'):
            compiler.interprete_circuit({
                'qubits': 2,
                'gates': [{
                    'type': 'ddrf',
                    'row': 1,
                    'target': 0,
                    'col': 0,
                    'axis': 'x',
                    'angle': math.pi / 2,
                    'sign': 1,
                }],
            })

        with self.assertRaisesRegex(ValueError, 'control must be on electron wire 0'):
            McasTranslator(FakeTransitionTracker()).interprete_circuit({
                'qubits': 2,
                'gates': [{
                    'type': 'cx',
                    'row': 1,
                    'target': 0,
                    'col': 0,
                }],
            })

    def test_qiskit_cx_and_cy_become_controlled_ddrf_pi_gates(self):
        tracker = FakeTransitionTracker()
        compiler = McasTranslator(tracker)

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            compiler.interprete_circuit({
                'qubits': 3,
                'gates': [
                    {'type': 'cx', 'row': 0, 'target': 1, 'col': 0},
                    {'type': 'cy', 'row': 0, 'target': 2, 'col': 1},
                ],
            })

        self.assertEqual(
            tracker.nuclear_requests,
            [
                ('si3', 'CDDRFX(PI)', '-1.5', '2'),
                ('13c2', 'CDDRFY(PI)', '-1.5', '2'),
            ],
        )

    def test_script_is_written_from_structured_circuit_data(self):
        tracker = FakeTransitionTracker()
        self.assertEqual(normalize({'qubits': 2, 'gates': []})['qubits'], 2)
        with tempfile.TemporaryDirectory() as directory:
            name = construct_full_mcas_file(
                {
                    'qubits': 2,
                    'gates': [{
                        'type': 'rx',
                        'row': 1,
                        'col': 0,
                        'angle': math.pi / 2,
                    }],
                },
                'test',
                directory,
                tracker,
            )
            generated = (Path(directory) / (name + '.py')).read_text(
                encoding='utf-8'
            )

        self.assertIn('import qudi.logic.compiler_mcas_qiskit.operation_definitions.operations as op', generated)
        self.assertIn('op.n_gate(mcas, 8.25,', generated)
        self.assertNotIn('exec(', generated)
        compile(generated, name + '.py', 'exec')

    def test_setup_export_passes_normalized_circuit_to_compiler_callback(self):
        received = {}

        def on_setup_export(circuit, code, code_format):
            received.update(
                circuit=circuit,
                code=code,
                code_format=code_format,
            )
            return 'mcas_file.py'

        server = create_server(port=0, on_setup_export=on_setup_export)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = Request(
                'http://127.0.0.1:{}/api/export'.format(
                    server.server_address[1]
                ),
                data=json.dumps({
                    'circuit': {
                        'qubits': 1,
                        'gates': [],
                    },
                    'format': 'qiskit',
                    'action': 'setup',
                }).encode('utf-8'),
                headers={'Content-Type': 'application/json'},
            )
            with urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode('utf-8'))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(received['circuit']['qubits'], 1)
        self.assertEqual(received['code_format'], 'qiskit')
        self.assertEqual(payload['setup_file'], 'mcas_file.py')

    def test_updated_frontend_preserves_qudi_setup_export(self):
        frontend = (
            Path(__file__).resolve().parents[1]
            / 'src'
            / 'qudi'
            / 'logic'
            / 'spin_circuit_studio'
            / 'frontend'
        )
        index_html = (frontend / 'index.html').read_text(encoding='utf-8')
        app_js = (frontend / 'app.js').read_text(encoding='utf-8')

        self.assertIn('id="gate-ribbon-palette"', index_html)
        self.assertIn('id="page-expert"', index_html)
        self.assertIn('id="download-qasm"', index_html)
        self.assertIn('id="send-to-setup"', index_html)
        self.assertIn("$('send-to-setup').onclick=()=>compile('setup')", app_js)
        self.assertIn('if(action)exportRequest.action=action', app_js)
        self.assertIn('SpinStudioIdentity.payload()', app_js)
        self.assertIn('id="studio-username"', index_html)
        self.assertIn('id="studio-jobs"', index_html)


if __name__ == '__main__':
    unittest.main()
