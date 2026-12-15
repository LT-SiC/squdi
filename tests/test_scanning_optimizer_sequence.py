import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qudi.logic.scanning.optimize_logic import ScanningOptimizeLogic


class ScanningOptimizerSequenceTests(unittest.TestCase):
    def setUp(self):
        self.logic = ScanningOptimizeLogic(None, 'scanning_optimize_logic')
        self.logic._avail_axes = tuple(SimpleNamespace(name=name) for name in ('x', 'y', 'z'))
        self.logic._scan_logic = lambda: SimpleNamespace(
            scanner_axes={axis.name: axis for axis in self.logic._avail_axes},
            scanner_channels={'signal': object()},
        )

    def test_default_and_saved_sequence_match_available_default(self):
        expected = [('x', 'y'), 'z']
        for sequence in (expected, [('x', 'y'), ('z',)], [['x', 'y'], ['z']]):
            with self.subTest(sequence=sequence):
                self.logic._scan_sequence = sequence
                settings = {'scan_sequence': self.logic.scan_sequence}
                self.assertEqual(settings['scan_sequence'], expected)
                self.assertEqual(self.logic.check_sanity_optimizer_settings(settings), settings)

    def test_selected_sequence_round_trips_without_defaulting(self):
        expected = ['x', 'y', 'z']
        self.logic.scan_sequence = expected
        settings = {'scan_sequence': self.logic.scan_sequence}
        self.assertEqual(settings['scan_sequence'], expected)
        self.assertEqual(self.logic.check_sanity_optimizer_settings(settings), settings)

    def test_activation_normalizes_saved_sequence(self):
        self.logic._scan_sequence = [['x', 'y'], ['z']]
        scanner = self.logic._scan_logic()
        scanner.scanner_channels = {'signal': SimpleNamespace(name='signal')}
        scanner._scanner = lambda: SimpleNamespace(get_max_move_velocity=lambda: 1)
        scanner.sigScanStateChanged = Mock()
        self.logic._scan_logic = lambda: scanner
        with patch.object(self.logic, 'check_sanity_optimizer_settings',
                          side_effect=lambda settings: settings):
            self.logic.on_activate()
        self.assertEqual(self.logic._scan_sequence, [('x', 'y'), 'z'])


if __name__ == '__main__':
    unittest.main()
