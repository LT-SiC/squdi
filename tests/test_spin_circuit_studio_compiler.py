"""Tests for the TransitionTracker-backed Spin Circuit Studio compiler."""
from __future__ import annotations

import math
import json
from contextlib import ExitStack, redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import warnings
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import Request, urlopen

import numpy as np

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_ROOT))

from qudi.logic.compiler_mcas_qiskit.compiler_qiskit_mcas import (
    McasTranslator,
    construct_full_mcas_file,
)
from qudi.logic.compiler_mcas_qiskit.operation_definitions import operations
from qudi.logic.spin_circuit_studio.backend.circuit import normalize
from qudi.logic.spin_circuit_studio.http_server import create_server


class FakeTransitionTracker:
    spin_name_list = ['e', '29si5', 'si3', '13c2']
    si29_list = ['29si5']
    si_bath = 10.1
    c_bath = 8.2
    transitions = [SimpleNamespace(name='29si5 ms-1.5')]

    def __init__(self):
        self.nuclear_requests = []
        self.electron_requests = []

    def mfl(self, td, ms_trans='L'):
        base = {'L': 130.0, 'R': 140.0}[ms_trans]
        return [base, base + 1]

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
            'ddrf_rep_increment': 0.25,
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
    def test_ddrf_uses_shared_duration_and_separate_pi2_amplitude(self):
        with ExitStack() as patches:
            rabi = patches.enter_context(
                patch.object(operations.sna.sc, 'Rabi', return_value=object())
            )
            ddrf_sequence = patches.enter_context(
                patch.object(operations.sna.sc, 'DDRF', return_value=object())
            )
            concatenated = patches.enter_context(
                patch.object(
                    operations.sna.sc, 'Concatenated', return_value=object()
                )
            )
            waveform = patches.enter_context(
                patch.object(operations.sna, 'waveform_ddrf')
            )

            operations.sna.ddrf(
                object(),
                0.0,
                0.0,
                0.3,
                0.0,
                e_gate_dur=0.128,
                detuning=0.04,
                bath_freq=8.2,
                tau=22.0,
                n_rep_ddrf=2,
                ddrft='knillpi',
                mw_freq=130.0,
                mw_amp=0.7,
                mw_pi2_amp=0.35,
                rf_amp=0.5,
            )

        self.assertEqual(rabi.call_count, 2)
        self.assertTrue(all(
            call.kwargs['t_rabi'] == 0.128
            for call in rabi.call_args_list
        ))
        self.assertTrue(all(
            call.kwargs['omega'] == 4 / 0.128
            for call in rabi.call_args_list
        ))
        self.assertEqual(
            ddrf_sequence.call_args.kwargs['e_gate_dur'], 0.128
        )
        self.assertNotIn('pi2_dur', ddrf_sequence.call_args.kwargs)
        self.assertEqual(
            waveform.call_args.kwargs['mw_pi2_amp'], 0.35
        )
        self.assertEqual(concatenated.call_args.kwargs['controls'],
                         ['mw', 'rf', 'wait'])

    def test_waveform_applies_pi2_amplitude_only_to_edge_pulses(self):
        class FakeSequence:
            sequence_steps = [
                ['mw', '1'],
                ['rf', '1'],
                ['mw', '2'],
                ['wait', '1'],
                ['mw', '3'],
                ['rf', '2'],
                ['mw', '4'],
            ]

            def times_fields_aphi(self, name):
                if name == 'mw':
                    return np.array([
                        [0.128, 1.0, 0.0],
                        [0.128, 1.0, 0.0],
                        [0.128, 1.0, 0.0],
                        [0.128, 1.0, 0.0],
                    ])
                if name == 'rf':
                    return np.array([
                        [0.1, 1.0, 0.0],
                        [0.1, 1.0, 0.0],
                    ])
                return np.array([[0.1, 1.0, 0.0]])

        for pi2_1, pi2_2, expected in (
            (True, True, [0.35, 0.7, 0.7, 0.35]),
            (False, True, [0.7, 0.7, 0.7, 0.35]),
            (True, False, [0.35, 0.7, 0.7, 0.7]),
            (False, False, [0.7, 0.7, 0.7, 0.7]),
        ):
            amplitudes = []
            with patch.object(
                operations.sna,
                'electron_rabi',
                side_effect=lambda *args, **kwargs: amplitudes.append(
                    kwargs['amplitudes'][0]
                ),
            ):
                operations.sna.waveform_ddrf(
                    SimpleNamespace(asc=lambda **kwargs: None),
                    FakeSequence(),
                    global_mw_phase=0.0,
                    mw_freq=130.0,
                    rf_freq=8.2,
                    mw_amp=0.7,
                    mw_pi2_amp=0.35,
                    rf_amp=0.5,
                    MW_phase_increment=0.0,
                    real_tau=1.0,
                    padding=False,
                    measurements=[],
                    pi2_1=pi2_1,
                    pi2_2=pi2_2,
                )
            self.assertEqual(amplitudes, expected)

    def test_waveform_checks_edge_and_interior_rf_intervals_separately(self):
        class FakeSequence:
            sequence_steps = []

            def __init__(self, rf_durations):
                self.rf = np.array([
                    [duration, 1.0, 0.0] for duration in rf_durations
                ])

            def times_fields_aphi(self, name):
                if name == 'rf':
                    return self.rf
                return np.empty((0, 3))

        base_durations = [41.602] + [84.546] * 7 + [41.602]

        def render(rf_durations):
            with redirect_stdout(io.StringIO()):
                operations.sna.waveform_ddrf(
                    object(),
                    FakeSequence(rf_durations),
                    global_mw_phase=0.0,
                    mw_freq=130.0,
                    rf_freq=8.2,
                    mw_amp=0.7,
                    mw_pi2_amp=0.35,
                    rf_amp=0.5,
                    MW_phase_increment=0.0,
                    real_tau=42.6,
                    padding=False,
                    measurements=[],
                    pi2_1=True,
                    pi2_2=True,
                )

        render(base_durations)

        too_long_edge = list(base_durations)
        too_long_edge[0] = 42.601
        too_long_interior = list(base_durations)
        too_long_interior[1] = 85.201
        for durations in (too_long_edge, too_long_interior):
            with self.assertRaisesRegex(ValueError, 'available interval'):
                render(durations)

    def test_legacy_ddrf_calls_use_shared_duration_with_a_warning(self):
        with ExitStack() as patches:
            ddrf_sequence = patches.enter_context(
                patch.object(operations.sna.sc, 'DDRF', return_value=object())
            )
            patches.enter_context(
                patch.object(operations.sna.sc, 'Rabi', return_value=object())
            )
            patches.enter_context(
                patch.object(
                    operations.sna.sc, 'Concatenated', return_value=object()
                )
            )
            waveform = patches.enter_context(
                patch.object(operations.sna, 'waveform_ddrf')
            )
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter('always')
                operations.sna.ddrf(
                    object(),
                    0.0,
                    0.0,
                    0.3,
                    0.0,
                    0.128,
                    0.064,
                    0.04,
                    8.2,
                    22.0,
                    2,
                    'knillpi',
                    130.0,
                    0.7,
                    0.5,
                )

        self.assertTrue(any(
            issubclass(w.category, DeprecationWarning) for w in caught
        ))
        self.assertEqual(
            ddrf_sequence.call_args.kwargs['e_gate_dur'], 0.128
        )
        self.assertNotIn('pi2_dur', ddrf_sequence.call_args.kwargs)
        self.assertEqual(waveform.call_args.kwargs['mw_pi2_amp'], 0.7)

    def test_initialization_precedes_gates_and_reinitializes_after_each_spin(self):
        events = []

        class FakeMcas:
            def start_new_segment(self, *args, **kwargs):
                events.append('weak_segment')

            def asc(self, **kwargs):
                if kwargs.get('name') == 'Si1Init':
                    events.append('si1_pi')
                elif kwargs.get('green'):
                    events.append('weak_green')

        def record(name):
            return lambda *args, **kwargs: events.append(name)

        spin_parameters = {
            'ddrf_amp': 0.52,
            'ddrf_phase_inc': 0.3,
            'ddrf_tau': 22.0,
            'detuning': 0.04,
            'n_rep_ddrf': 2,
            'dd_method': 'knillpi',
            'electron_amp': 0.61,
            'increment_key': 'ddrf_rep_increment_si3_1',
            'bath_frequency': 10.1,
        }
        parameters = {
            'electron_state': '-3/2',
            'frequencies': {'L': (130.0, 131.0), 'R': (140.0, 141.0)},
            'electron_parameters': {
                '1': {
                    'amplitude': 0.65,
                    'pi2_amplitude': 0.42,
                    'e_gate_dur': 0.128,
                },
                '2': {
                    'amplitude': 0.65,
                    'pi2_amplitude': 0.42,
                    'e_gate_dur': 0.128,
                },
            },
            'readout_parameters': {
                '1': {
                    'left_amplitude': 0.4,
                    'right_amplitude': 0.3,
                    'pi_duration': 0.128,
                },
                '2': {
                    'left_amplitude': 0.4,
                    'right_amplitude': 0.3,
                    'pi_duration': 0.128,
                },
            },
            'si_bath': 10.1,
            'weak_spins': [
                {
                    'name': 'si3',
                    'parameters': {'1': spin_parameters},
                },
                {
                    'name': 'si4',
                    'parameters': {
                        '1': {
                            **spin_parameters,
                            'increment_key': 'ddrf_rep_increment_si4_1',
                        },
                    },
                },
            ],
        }
        iterator = {
            'state': '-3/2',
            'init_nuc_state': '1',
            'repump_time': 30,
            'init_time': 200,
            't_read': 4.096,
            'n_ssr1': 3000,
            'MW_pi2_2_added_phase': 0.0,
            'ddrf_rep_increment_si3_1': 0.0,
            'ddrf_rep_increment_si4_1': 0.0,
        }

        with ExitStack() as patches:
            patches.enter_context(
                patch.object(
                    operations.sna, 'repump', side_effect=record('repump')
                )
            )
            patches.enter_context(
                patch.object(
                    operations.sna, 'electron_init',
                    side_effect=record('electron_init'),
                )
            )
            patches.enter_context(
                patch.object(
                    operations.sna, 'electron_rabi',
                    side_effect=record('electron_pi'),
                )
            )
            patches.enter_context(
                patch.object(
                    operations.sna, 'get_hardcoded_si1_values',
                    return_value=(8.0, 0.9, 60.0, 30.0),
                )
            )
            patches.enter_context(
                patch.object(
                    operations.sna, 'ssr', side_effect=record('ssr')
                )
            )
            patches.enter_context(
                patch.object(
                    operations.sna, 'ddrf', side_effect=record('ddrf')
                )
            )
            operations.initialize_system(
                FakeMcas(), object(), iterator, parameters
            )

        self.assertEqual(
            events,
            [
                'repump',
                'electron_init',
                'electron_pi',
                'si1_pi',
                'ssr',
                'electron_init',
                'weak_segment',
                'weak_green',
                'ddrf',
                'ddrf',
                'electron_init',
                'weak_segment',
                'weak_green',
                'ddrf',
                'ddrf',
                'electron_init',
            ],
        )

    def test_readout_selects_one_spin_then_always_checks_charge(self):
        parameters = {
            'electron_state': '-3/2',
            'frequencies': {'L': (130.0, 131.0), 'R': (140.0, 141.0)},
            'electron_parameters': {
                '1': {
                    'pi2_amplitude': 0.42,
                    'e_gate_dur': 0.128,
                },
            },
            'readout_parameters': {
                '2': {
                    'left_amplitude': 0.4,
                    'right_amplitude': 0.3,
                    'pi_duration': 0.128,
                },
            },
            'si_bath': 10.1,
            'weak_spins': [{
                'name': 'si3',
                'parameters': {
                    '1': {
                        'electron_amp': 0.61,
                        'detuning': 0.04,
                        'bath_frequency': 10.1,
                        'ddrf_tau': 22.0,
                        'n_rep_ddrf': 2,
                        'dd_method': 'knillpi',
                        'ddrf_amp': 0.52,
                        'ddrf_phase_inc': 0.3,
                        'increment_key': 'ddrf_rep_increment_si3_1',
                    },
                },
            }],
        }
        iterator = {
            'state': '-3/2',
            'init_nuc_state': '1',
            'spin_to_read': 'e',
            't_read': 4.096,
            'n_ssr2': 3000,
            'MW_pi2_2_added_phase': 0.1,
            'ddrf_rep_increment_si3_1': 0.25,
        }

        class FakeMcas:
            def __init__(self, events):
                self.events = events

            def start_new_segment(self, *args, **kwargs):
                self.events.append('segment')

            def asc(self, **kwargs):
                if kwargs.get('name') == 'Si1Readout':
                    self.events.append('si1_transfer')

        for selected_spin, expected_events in (
            ('e', ['segment', 'si1_transfer', 'ssr_1', 'ssr_2']),
            (
                'si3',
                ['cddrf', 'segment', 'si1_transfer', 'ssr_1', 'ssr_2'],
            ),
        ):
            events = []
            iterator['spin_to_read'] = selected_spin
            mcas = FakeMcas(events)
            with ExitStack() as patches:
                cddrf = patches.enter_context(
                    patch.object(
                        operations, 'cddrf_gate',
                        side_effect=lambda *args, **kwargs: events.append(
                            'cddrf'
                        ),
                    )
                )
                patches.enter_context(
                    patch.object(
                        operations.sna,
                        'get_hardcoded_si1_values',
                        return_value=(8.5, 0.9, 60.0, 30.0),
                    )
                )

                def record_ssr(*args, **kwargs):
                    events.append('ssr_{}'.format(kwargs['step_idx']))

                ssr = patches.enter_context(
                    patch.object(operations.sna, 'ssr', side_effect=record_ssr)
                )
                operations.readout_system(
                    mcas, object(), iterator, parameters
                )
            self.assertEqual(events, expected_events)
            self.assertEqual(
                [call.kwargs['step_idx'] for call in ssr.call_args_list],
                [1, 2],
            )
            self.assertEqual(
                [call.kwargs['nuc'] for call in ssr.call_args_list],
                ['29si', 'charge_state'],
            )
            self.assertEqual(
                ssr.call_args_list[0].kwargs['repetitions'], 3000
            )
            self.assertEqual(cddrf.call_count, int(selected_spin != 'e'))
            if selected_spin == 'si3':
                self.assertEqual(cddrf.call_args.args[-1], 0.5)
                self.assertEqual(
                    cddrf.call_args.kwargs['mw_pi2_2_added_phase'], 0.1
                )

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
        self.assertIn(
            '0.65000000000000002, 0.41999999999999998, 0.128, '
            '0.040000000000000001, 8.25',
            compiler.mcas_sequence_list[0],
        )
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

        initialization_call = generated.index('op.initialize_system(')
        circuit_gate_call = generated.index('op.n_gate(')
        readout_call = generated.index('op.readout_system(')
        self.assertLess(initialization_call, circuit_gate_call)
        self.assertLess(circuit_gate_call, readout_call)
        self.assertIn("('init_time', [200]),", generated)
        self.assertIn("('t_read', [4.096]),", generated)
        self.assertIn("('n_ssr1', [1500]),", generated)
        self.assertIn("('n_ssr2', [1500]),", generated)
        self.assertIn(
            "('spin_to_read', ['e', 'si3', '13c2']),", generated
        )
        self.assertIn("('n_vals', [500]),", generated)
        self.assertIn("('ddrf_rep_increment_si3_1', [0.25]),", generated)
        self.assertIn('import qudi.logic.compiler_mcas_qiskit.operation_definitions.operations as op', generated)
        self.assertIn('op.n_gate(mcas, 8.25,', generated)
        self.assertNotIn('exec(', generated)
        compile(generated, name + '.py', 'exec')

    def test_uncalibrated_ddrf_rep_increment_is_exposed_as_zero_with_warning(self):
        tracker = FakeTransitionTracker()
        get_parameters = tracker.get_nuclear_pulse_parameters

        def without_increment(*args, **kwargs):
            parameters = get_parameters(*args, **kwargs)
            parameters.pop('ddrf_rep_increment')
            return parameters

        tracker.get_nuclear_pulse_parameters = without_increment
        with tempfile.TemporaryDirectory() as directory:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter('always')
                name = construct_full_mcas_file(
                    {'qubits': 1, 'gates': []},
                    'test',
                    directory,
                    tracker,
                )
            generated = (Path(directory) / (name + '.py')).read_text(
                encoding='utf-8'
            )

        self.assertEqual(len(caught), 4)
        self.assertTrue(
            all('No calibrated ddrf_rep_increment' in str(w.message)
                for w in caught)
        )
        self.assertIn("('ddrf_rep_increment_si3_1', [0]),", generated)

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
