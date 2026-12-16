"""Focused tests for the generalized central-spin Hamiltonian."""
from __future__ import annotations

import unittest
import warnings
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_ROOT))

from qutip import jmat
from qudi.logic.qudip_enhanced.nv_hamilton import NVHam, SpinHam, gamma
from qudi.logic.qudip_enhanced.analyze import get_transition_frequency
from qudi.logic.transition_tracker import (
    GateParameters,
    RegisterRabiParameters,
    RabiParametersStatic,
    Transition,
    TransitionTracker,
)
from qudi.logic.mcas.elements import WaveFile


class SpinHamTests(unittest.TestCase):
    def test_spin_dependent_zfs_and_half_integer_state_selection(self):
        nv = SpinHam(electron_spin=1)
        v2 = SpinHam(
            electron_spin=1.5,
            electron_levels=[0.5, -1.5],
        )
        siv = SpinHam(electron_spin=0.5, electron_levels=[-0.5])

        self.assertEqual(nv.D, 2870)
        self.assertEqual(v2.D, 35)
        self.assertEqual(siv.D, 0)
        self.assertEqual(v2.h_nv.shape, (2, 2))
        np.testing.assert_allclose(
            np.diag(v2.h_nv.full()).real,
            [35 * 0.5 ** 2, 35 * 1.5 ** 2],
        )

    def test_species_aliases_and_measured_si1_hyperfine_couplings(self):
        ham = SpinHam(
            magnet_field={'z': 0},
            electron_spin=1.5,
            n_type='Si1',
            nuclear_levels=[0, 1],
        )

        self.assertEqual(ham.h_nv.dims[0], [4, 2])
        np.testing.assert_allclose(
            np.diag(ham.hft_nuclear()),
            [4.25, 4.25, -4.8118],
        )
        self.assertAlmostEqual(ham.h_nv[0, 0].real, 35 * 1.5 ** 2 - 4.8118 * 1.5 * 0.5)

        n14 = SpinHam(n_type='n14')
        n15 = SpinHam(n_type='n15')
        self.assertEqual(n14._nuclear_species, '14n')
        self.assertEqual(n14.nuclear_levels, [0, 1, 2])
        self.assertEqual(n15._nuclear_species, '15n')
        self.assertEqual(n15.nuclear_levels, [0, 1])

    def test_y_and_z_magnetic_field_components_contribute_to_zeeman_term(self):
        field_y = 0.0001
        field_z = 0.5
        ham = SpinHam(
            magnet_field={'z': field_z, 'y': field_y},
            electron_spin=0.5,
        )
        expected = gamma['e'] * (
            field_y * jmat(0.5, 'y') + field_z * jmat(0.5, 'z')
        )

        np.testing.assert_allclose(ham.h_nv.full(), expected.full())

    def test_explicit_zfs_override_and_legacy_nvham_remain_unchanged(self):
        ham = SpinHam(electron_spin=1.5, D=34.9)
        legacy = NVHam(
            magnet_field={'z': 0},
            n_type=None,
            electron_levels=[0, 1, 2, 3],
        )

        self.assertEqual(ham.D, 34.9)
        self.assertEqual(legacy.D, 34.95)
        self.assertEqual(legacy.h_nv.shape, (4, 4))

    def test_unknown_spin_requires_explicit_zfs(self):
        with self.assertRaisesRegex(ValueError, 'D must be specified'):
            SpinHam(electron_spin=2)

    def test_transition_tracker_spin_hamiltonian_preserves_nv_and_si1_settings(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.g_factors = dict(gamma)
        tracker.c13_list = []
        tracker.si29_list = []

        with patch(
            'qudi.logic.transition_tracker.get_last_values_from_file',
            side_effect=lambda filename, **kwargs: {
                'gamma_14n.dat': [3.0766],
                'qp_14n.dat': [-4.945745],
                'hf_14n.dat': [-2.165],
                'hf_perp_14n.dat': [-2.7],
            }[filename],
        ):
            tracker.reload_nuclear_parameters()

        self.assertEqual(tracker.qp['29si'], 0.0)
        ham = tracker._create_spin_hamiltonian(
            magnet_field={'z': 0.01},
            spin_number=1.5,
            zero_field_splitting=34.95,
            gamma_factors=tracker.g_factors,
            quadrupole_couplings=tracker.qp,
        )
        legacy = NVHam(
            magnet_field={'z': 0.01},
            n_type=None,
            electron_levels=[0, 1, 2, 3],
            gamma=tracker.g_factors,
            qp=tracker.qp,
        )

        self.assertIsInstance(ham, SpinHam)
        self.assertEqual(ham.qp['29si'], 0.0)
        np.testing.assert_allclose(ham.h_nv.full(), legacy.h_nv.full())
        ham.add_spin(
            np.diag([0.0, 0.0, 0.0]),
            ham.h_29si(),
            [0, 1],
        )
        self.assertEqual(ham.dims, [4, 2])

    def test_tracker_transition_sign_tracks_increasing_spin_projection(self):
        field = 0.1
        transition_states = ((0, 0), (0, 1))
        for isotope, gamma_key, hamiltonian_method in (
            ('13c', '13c', 'h_13c'),
            ('29si', '29si', 'h_29si'),
        ):
            ham = SpinHam(
                magnet_field={'z': field},
                electron_spin=1.5,
                D=34.95,
            )
            ham.add_spin(
                np.zeros((3, 3)),
                getattr(ham, hamiltonian_method)(),
                [0, 1],
            )
            raw_difference = get_transition_frequency(
                h_diag=np.real(np.diag(ham.h_nv.full())),
                dims=ham.dims,
                transition=transition_states,
            )

            self.assertAlmostEqual(raw_difference, -gamma[gamma_key] * field)
            self.assertAlmostEqual(-raw_difference, gamma[gamma_key] * field)

        si_transition = Transition(
            name='29si8 ms+0.5',
            parent=SimpleNamespace(_spin_number=1.5),
        )
        self.assertEqual(si_transition.spin_type, '29si')

    def test_tracker_labels_transitions_in_hamiltonian_electron_basis_order(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transition_name_list = [
            tracker._electron_transition_names(1.5),
            ['+0.5', '-0.5'],
        ]
        tracker.spin_name_list = ['e', '29si5']

        self.assertEqual(
            tracker.nuclear_transition_name(((0, 0), (0, 1))),
            '29si5 ms+1.5',
        )
        self.assertEqual(
            tracker.nuclear_transition_name(((3, 0), (3, 1))),
            '29si5 ms-1.5',
        )

    def test_tracker_uses_azx_for_weak_spins_and_axx_for_strong_29si(self):
        weak_si = TransitionTracker._spin_hyperfine_tensor(
            spin_name='si3',
            hf_zz=-0.16285,
            hf_transverse=0.023,
        )
        weak_carbon = TransitionTracker._spin_hyperfine_tensor(
            spin_name='13c5',
            hf_zz=-0.003,
            hf_transverse=0.01,
        )
        strong_si = TransitionTracker._spin_hyperfine_tensor(
            spin_name='29si',
            hf_zz=4.81,
            hf_transverse=4.25,
        )

        np.testing.assert_allclose(
            weak_si,
            [[0, 0, 0], [0, 0, 0], [0.023, 0, -0.16285]],
        )
        np.testing.assert_allclose(
            weak_carbon,
            [[0, 0, 0], [0, 0, 0], [0.01, 0, -0.003]],
        )
        np.testing.assert_allclose(
            strong_si,
            [[4.25, 0, 0], [0, 4.25, 0], [0, 0, 4.81]],
        )

    def test_tracker_loads_weak_spin_hyperfine_values_from_register(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.g_factors = dict(gamma)
        tracker.c13_list = []
        tracker.si29_list = ['si3', '29si']
        tracker.register = SimpleNamespace(
            df=pd.DataFrame(
                [
                    {'spin_name': 'Si3', 'Azz': -0.16285, 'Aperp': 0.023},
                    {'spin_name': 'Si3', 'Azz': -0.16285, 'Aperp': 0.023},
                ]
            )
        )
        file_values = {
            'gamma_14n.dat': [3.0766],
            'qp_14n.dat': [-4.945745],
            'hf_14n.dat': [-2.165],
            'hf_perp_14n.dat': [-2.7],
            'hf_29si.dat': [4.81],
            'hf_perp_29si.dat': [4.25],
        }

        with patch(
            'qudi.logic.transition_tracker.get_last_values_from_file',
            side_effect=lambda filename, **kwargs: file_values[filename],
        ) as load_file:
            tracker.reload_nuclear_parameters()

        self.assertEqual(tracker.hf_para_n['si3'], -0.16285)
        self.assertEqual(tracker.hf_perp_n['si3'], 0.023)
        self.assertEqual(tracker.hf_para_n['29si'], 4.81)
        self.assertEqual(tracker.hf_perp_n['29si'], 4.25)
        loaded_files = [call.kwargs['filename'] for call in load_file.call_args_list]
        self.assertNotIn('hf_si3.dat', loaded_files)
        self.assertNotIn('hf_perp_si3.dat', loaded_files)

    def test_tracker_raises_when_register_hyperfine_value_is_missing(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.register = SimpleNamespace(
            df=pd.DataFrame([{'spin_name': 'Si3', 'Azz': -0.16285}])
        )

        with self.assertRaisesRegex(ValueError, "missing 'Aperp'.*si3"):
            tracker._registered_hyperfine_parameters('si3')

    def test_tracker_uses_register_for_nuclear_pulse_parameters(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(
                name='si3 ms-1.5',
                parent=SimpleNamespace(_spin_number=1.5),
            )
        ]
        tracker.register = SimpleNamespace(
            df=pd.DataFrame(
                [
                    {
                        'spin_name': 'Si3',
                        'subspace': '-3/2',
                        'pi2_amp': 0.8,
                        'pi2_dur': 150.0,
                    }
                ]
            )
        )

        static_rabi = tracker.rp('si3 ms-1.5')
        self.assertIsInstance(static_rabi, RegisterRabiParameters)
        self.assertAlmostEqual(
            float(static_rabi.amplitude(omega=0.25 / 150.0)),
            0.8,
        )
        self.assertAlmostEqual(static_rabi.pi2(amplitude=0.8), 150.0)

        scaled_rabi = tracker.rp('si3 ms-1.5', amp=0.4)
        self.assertAlmostEqual(scaled_rabi.amp, 0.4)
        self.assertAlmostEqual(scaled_rabi.pi2, 300.0)
        self.assertAlmostEqual(scaled_rabi.pi, 600.0)

    def test_tracker_selects_nuclear_rabi_file_without_changing_register(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(name='si5 ms-1.5', parent=SimpleNamespace(_spin_number=1.5))
        ]
        tracker.register = SimpleNamespace(df=pd.DataFrame([{
            'spin_name': 'Si5', 'subspace': '-3/2',
            'pi2_amp': 0.8, 'pi2_dur': 150.0,
        }]))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'si5 ms-1.5_rabi.dat'
            path.write_text(
                'amp0\ttransition\tomega\tdate\n'
                '0\t-1.5\t0\t2025-01-01\n'
                '0.5\t-1.5\t0.01\t2025-01-01\n'
                '1\t-1.5\t0.02\t2025-01-01\n',
                encoding='utf-8',
            )
            with patch('qudi.logic.transition_tracker.TT_LOG_DIR', directory):
                rabi = tracker.rp('29si5 ms-1.5', source='file')
                self.assertIsInstance(rabi, RabiParametersStatic)
                wave = WaveFile(rp=rabi, filedata=np.array([
                    [1.0, 0.0, 0.0, 0.0],
                    [1.0, 0.005, 0.0, 0.0],
                ]))
                np.testing.assert_allclose(wave.amplitudes[:, 0], [0.0, 0.25])
                self.assertAlmostEqual(tracker.rp('si5 ms-1.5', source='file', amp=0.5).omega, 0.01)
                self.assertIsInstance(tracker.rp('si5 ms-1.5'), RegisterRabiParameters)
                self.assertIsInstance(tracker.rp('si5 ms-1.5', source='register'), RegisterRabiParameters)
                with self.assertRaisesRegex(Exception, 'no valid amplitude'):
                    rabi.amplitude(omega=np.array([0.03]))
                path.unlink()
                with self.assertRaises(FileNotFoundError):
                    tracker.rp('si5 ms-1.5', source='file')
                with self.assertRaisesRegex(ValueError, 'No active nuclear transition'):
                    tracker.rp('si9 ms-1.5', source='file')
                with self.assertRaisesRegex(ValueError, 'source'):
                    tracker.rp('si5 ms-1.5', source='unknown')

    def test_tracker_raises_when_register_pulse_data_is_missing(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(
                name='si3 ms-1.5',
                parent=SimpleNamespace(_spin_number=1.5),
            )
        ]
        tracker.register = SimpleNamespace(
            df=pd.DataFrame(
                [
                    {
                        'spin_name': 'Si3',
                        'subspace': '-3/2',
                        'pi2_amp': np.nan,
                        'pi2_dur': 150.0,
                    }
                ]
            )
        )

        with self.assertRaisesRegex(ValueError, "no numeric 'pi2_amp'"):
            tracker.rp('si3 ms-1.5')

    def test_tracker_returns_parameters_for_supported_nuclear_gates(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(
                name='29si5 ms-1.5',
                parent=SimpleNamespace(_spin_number=1.5),
                current_frequency=8.125,
            )
        ]
        tracker.register = SimpleNamespace(
            df=pd.DataFrame(
                [
                    {
                        'spin_name': 'Si5',
                        'subspace': '-3/2',
                        'pi2_amp': 0.8,
                        'pi2_dur': 150.0,
                    }
                ]
            )
        )

        expected = {
            'X(pi2)': (0.0, 150.0),
            'X(pi)': (0.0, 300.0),
            'Y(pi2)': (90.0, 150.0),
            'Y(pi)': (90.0, 300.0),
        }
        for gate, (phase, duration) in expected.items():
            with self.subTest(gate=gate):
                parameters = tracker.get_nuclear_pulse_parameters(
                    'Si5', gateType=gate, electron_state='ms-3/2'
                )
                self.assertEqual(
                    parameters,
                    {
                        'frequency': 8.125,
                        'amplitude': 0.8,
                        'phase': phase,
                        'duration': duration,
                    },
                )
                self.assertTrue(
                    all(isinstance(value, float) for value in parameters.values())
                )

    def test_nuclear_gate_rejects_unsupported_inputs(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(
                name='29si5 ms-1.5',
                parent=SimpleNamespace(_spin_number=1.5),
                current_frequency=8.125,
            )
        ]
        tracker.register = SimpleNamespace(
            df=pd.DataFrame(
                [
                    {
                        'spin_name': 'Si5',
                        'subspace': '-3/2',
                        'pi2_amp': 0.8,
                        'pi2_dur': 150.0,
                    }
                ]
            )
        )

        parameters = tracker.get_nuclear_pulse_parameters(
            'Si5', gateType='X(pi)', electron_state='-1.5'
        )
        self.assertEqual(parameters['duration'], 300.0)
        with self.assertRaisesRegex(ValueError, 'Unsupported nuclear gate'):
            tracker.get_nuclear_pulse_parameters(
                'Si5', gateType='Z(pi)', electron_state='-1.5'
            )
        with self.assertRaisesRegex(ValueError, 'No calculated transition'):
            tracker.get_nuclear_pulse_parameters(
                'Si6', gateType='X(pi)', electron_state='-1.5'
            )

    def test_ddrf_gate_uses_calibrated_register_row(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(
                name='29si5 ms-1.5',
                parent=SimpleNamespace(_spin_number=1.5),
                current_frequency=8.125,
            )
        ]
        tracker.register = SimpleNamespace(
            df=pd.DataFrame(
                [
                    {
                        'spin_name': 'Si5',
                        'subspace': '-3/2',
                        'dd_method': 'xy8',
                        'comment': 'test candidate',
                        'ddrf_amp': 0.3,
                        'ddrf_phase_inc': 0.4,
                        'ddrf_tau': 10.0,
                        'detuning': 0.05,
                        'n_rep_ddrf': 1.0,
                    },
                    {
                        'spin_name': 'Si5',
                        'subspace': '-3/2',
                        'dd_method': 'knillpi',
                        'comment': 'tau from tau finder, calibrated_gate',
                        'ddrf_amp': 0.58,
                        'ddrf_phase_inc': 1.14,
                        'ddrf_tau': 22.0,
                        'detuning': 0.04,
                        'n_rep_ddrf': 2.0,
                    },
                ]
            )
        )

        tracker._e_gate_dur = 0.128
        with tempfile.TemporaryDirectory() as temp_dir:
            gate_parameters = GateParameters(
                str(Path(temp_dir) / 'e_gate_ou350deg-L2.dat'), create=True
            )
            gate_parameters.save_calibration(
                gate_time=0.128, pi_amp=0.64, pi2_amp=0.42, date='2026-12-04'
            )
            tracker.gate_parameters = {'L2': gate_parameters}
            parameters = tracker.get_nuclear_pulse_parameters(
                'Si5',
                gateType='DDRFY(pi2)',
                electron_state='ms-3/2',
                electron_transition_index='2',
            )
        self.assertEqual(
            parameters,
            {
                'frequency': 8.125,
                'ddrf_amp': 0.58,
                'ddrf_phase_inc': 1.14,
                'ddrf_tau': 22.0,
                'detuning': 0.04,
                'n_rep_ddrf': 2,
                'dd_method': 'knillpi',
                'electron_transition': 'L2',
                'electron_amp': 0.64,
                'electron_duration': 0.128,
            },
        )

    def test_cddrf_pi_gates_warn_that_only_pi2_is_calibrated(self):
        for gate_type in ('CDDRFX(PI)', 'CDDRFY(PI)'):
            tracker = TransitionTracker.__new__(TransitionTracker)
            tracker.transitions = [
                Transition(
                    name='si3 ms-1.5',
                    parent=SimpleNamespace(_spin_number=1.5),
                    current_frequency=8.125,
                )
            ]
            with (
                patch.object(
                    tracker,
                    '_registered_ddrf_parameters',
                    return_value={'ddrf_amp': 0.5},
                ),
                patch.object(
                    tracker,
                    '_electron_gate_parameters',
                    return_value={
                        'electron_transition': 'L2',
                        'electron_amp': 0.4,
                        'electron_duration': 0.128,
                    },
                ),
                warnings.catch_warnings(record=True) as caught,
            ):
                warnings.simplefilter('always')
                tracker.get_nuclear_pulse_parameters(
                    'si3',
                    gateType=gate_type,
                    electron_state='-1.5',
                    electron_transition_index='2',
                )

            self.assertTrue(
                any('only the pi/2 gate is properly calibrated' in str(w.message)
                    for w in caught),
                gate_type,
            )

    def test_available_gates_excludes_29si_and_reports_calibrated_ddrf(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.spin_name_list = ['e', '29si', 'si3', 'si4']
        tracker.transitions = [
            Transition(
                name='{} ms-1.5'.format(spin),
                parent=SimpleNamespace(_spin_number=1.5),
                current_frequency=8.125,
            )
            for spin in ('si3', 'si4')
        ]
        register_rows = []
        for spin, comments in (
            ('Si3', ['calibrated gate']),
            ('Si4', ['candidate one', 'candidate two']),
        ):
            for comment in comments:
                register_rows.append({
                    'spin_name': spin,
                    'subspace': '-3/2',
                    'comment': comment,
                    'dd_method': 'knillpi',
                    'pi2_amp': 0.4,
                    'pi2_dur': 150.0,
                    'ddrf_amp': 0.5,
                    'ddrf_phase_inc': 0.7,
                    'ddrf_tau': 20.0,
                    'detuning': 0.02,
                    'n_rep_ddrf': 2.0,
                })
        tracker.register = SimpleNamespace(df=pd.DataFrame(register_rows))

        with (
            patch.object(tracker, 'get_electron_pulse_parameters', return_value={}),
            patch.object(
                tracker,
                '_electron_gate_parameters',
                return_value={
                    'electron_transition': 'L2',
                    'electron_amp': 0.5,
                    'electron_duration': 0.128,
                },
            ),
            warnings.catch_warnings(),
        ):
            warnings.simplefilter('ignore')
            available = tracker.get_available_gates()

        single_gates = ['X(PI2)', 'X(PI)', 'Y(PI2)', 'Y(PI)']
        self.assertEqual(
            available,
            {
                'e': {'single_qubit': single_gates, 'two_qubit': []},
                'si3': {
                    'single_qubit': single_gates,
                    'two_qubit': [
                        'CDDRFX(PI2)',
                        'CDDRFY(PI2)',
                        'CDDRFX(PI)',
                        'CDDRFY(PI)',
                    ],
                },
                'si4': {'single_qubit': single_gates, 'two_qubit': []},
            },
        )
        self.assertNotIn('29si', available)

    def test_ddrf_gate_rejects_ambiguous_register_rows(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker.transitions = [
            Transition(
                name='29si5 ms-1.5',
                parent=SimpleNamespace(_spin_number=1.5),
                current_frequency=8.125,
            )
        ]
        row = {
            'spin_name': 'Si5',
            'subspace': '-3/2',
            'dd_method': 'knillpi',
            'comment': 'test candidate',
            'ddrf_amp': 0.58,
            'ddrf_phase_inc': 1.14,
            'ddrf_tau': 22.0,
            'detuning': 0.04,
            'n_rep_ddrf': 2.0,
        }
        tracker.register = SimpleNamespace(df=pd.DataFrame([row, row]))

        with self.assertRaisesRegex(ValueError, 'expected exactly one'):
            tracker.get_nuclear_pulse_parameters(
                'Si5', gateType='DDRFX(pi)', electron_state='-3/2'
            )

    def test_gate_parameters_log_history_and_require_matching_gate_time(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            filepath = str(Path(temp_dir) / 'e_gate_ou350deg-C1.dat')
            parameters = GateParameters(filepath, create=True)
            parameters.save_calibration(
                gate_time=0.128,
                pi_amp=0.65,
                pi2_amp=0.43,
                date='2026-12-03',
            )
            parameters.save_calibration(
                gate_time=0.256,
                pi_amp=0.82,
                pi2_amp=0.56,
                date='2026-12-04',
            )

            loaded = GateParameters(filepath)
            self.assertEqual(
                loaded.parameters_for_gate('DDRFX(pi)', 0.128),
                (0.65, 0.128),
            )
            self.assertEqual(
                loaded.parameters_for_gate('CDDRFY(pi2)', 0.256),
                (0.56, 0.256),
            )
            with self.assertRaisesRegex(ValueError, 'No electron gate calibration'):
                loaded.parameters_for_gate('DDRFX(pi)', 0.2)

    def test_tracker_saves_and_loads_named_electron_gate_calibration(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker._awg = SimpleNamespace(
            mcas_dict=SimpleNamespace(
                awgs={
                    '2g': SimpleNamespace(
                        ch={1: SimpleNamespace(output_amplitude=0.35)}
                    )
                }
            )
        )
        tracker._e_gate_dur = 0.128
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch('qudi.logic.transition_tracker.TT_LOG_DIR', temp_dir):
                tracker.save_gate_calibration(
                    'C1', pi_amp=0.7, pi2_amp=0.45
                )
                expected_file = Path(temp_dir) / 'e_gate_ou350deg-C1.dat'
                self.assertTrue(expected_file.is_file())

                tracker.load_gate_parameters()
                self.assertEqual(
                    tracker.gate_parameters['C1'].parameters_for_gate(
                        'DDRFY(pi2)', 0.128
                    ),
                    (0.45, 0.128),
                )

    def test_electron_transition_selection_uses_side_and_index(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker._e_gate_dur = 0.128

        class Calibration:
            def parameters_for_gate(self, gate_type, gate_time):
                return 0.5, gate_time

        tracker.gate_parameters = {
            'L1': Calibration(),
            'R2': Calibration(),
        }
        self.assertEqual(
            tracker._electron_gate_parameters(-0.5, '1', 'DDRFX(pi)'),
            {
                'electron_transition': 'L1',
                'electron_amp': 0.5,
                'electron_duration': 0.128,
            },
        )
        self.assertEqual(
            tracker._electron_gate_parameters(0.5, '2', 'CDDRFY(pi2)'),
            {
                'electron_transition': 'R2',
                'electron_amp': 0.5,
                'electron_duration': 0.128,
            },
        )

    def test_electron_pulse_parameters_include_transition_tracker_frequency(self):
        tracker = TransitionTracker.__new__(TransitionTracker)
        tracker._e_gate_dur = 0.128
        tracker.c13_list = []
        tracker.si29_list = ['29si5']

        class Calibration:
            def parameters_for_gate(self, gate_type, gate_time):
                amplitude = 0.42 if gate_type.endswith('(PI2)') else 0.64
                return amplitude, gate_time

        tracker.gate_parameters = {'L2': Calibration()}
        tracker.mfl = lambda nuclear_state, ms_trans: np.array([130.25])

        self.assertEqual(
            tracker.get_electron_pulse_parameters(
                '-1.5', 'X(PI2)', '2'
            ),
            {
                'frequency': 130.25,
                'electron_transition': 'L2',
                'electron_amp': 0.42,
                'electron_duration': 0.128,
            },
        )


if __name__ == '__main__':
    unittest.main()
