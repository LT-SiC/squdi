"""Focused tests for the generalized central-spin Hamiltonian."""
from __future__ import annotations

import unittest
from pathlib import Path
import sys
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
    RegisterRabiParameters,
    Transition,
    TransitionTracker,
)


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


if __name__ == '__main__':
    unittest.main()
