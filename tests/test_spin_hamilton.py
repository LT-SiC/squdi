"""Focused tests for the generalized central-spin Hamiltonian."""
from __future__ import annotations

import unittest
from pathlib import Path
import sys

import numpy as np

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_ROOT))

from qutip import jmat
from qudi.logic.qudip_enhanced.nv_hamilton import NVHam, SpinHam, gamma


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


if __name__ == '__main__':
    unittest.main()
