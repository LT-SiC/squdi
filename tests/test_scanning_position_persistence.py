import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6 import QtCore

from qudi.interface.scanning_probe_interface import ScannerAxis
from qudi.logic.scanning.probe_logic import ScanningProbeLogic


class _Scanner:
    def __init__(self, offset=0):
        axes = {
            name: ScannerAxis(name=name, unit='m', value_range=(-10, 10),
                              step_range=(0, 20), resolution_range=(2, 100),
                              frequency_range=(1, 100))
            for name in ('x', 'y', 'z')
        }
        self.constraints = SimpleNamespace(axes=axes)
        self.target = dict.fromkeys(axes, 0.0)
        self.offset = offset
        self.moves = []
        self.stop_target = None

    def get_constraints(self):
        return self.constraints

    def coordinate_transform(self, values, inverse=False):
        sign = -1 if inverse else 1
        return {axis: value + sign * self.offset for axis, value in values.items()}

    def get_target(self):
        return self.coordinate_transform(self.target, inverse=True)

    def move_absolute(self, position, velocity=None, blocking=False):
        self.moves.append((position.copy(), blocking))
        self.target = self.coordinate_transform(position)
        return position.copy()

    def stop_scan(self):
        if self.stop_target is not None:
            self.target = self.stop_target.copy()
        return 0


class ScanningPositionPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        status_path = os.path.join(self.directory.name, 'status.yaml')
        path_patch = patch('qudi.core.module.get_module_app_data_path', return_value=status_path)
        path_patch.start()
        self.addCleanup(path_patch.stop)

    def make_logic(self, scanner):
        logic = ScanningProbeLogic(None, 'scanning_probe_logic')
        logic._scanner = lambda: scanner
        return logic

    def test_round_trip_restores_physical_target_after_scan_and_transform(self):
        scanner = _Scanner(offset=1)
        logic = self.make_logic(scanner)
        logic.module_state.activate()
        self.assertEqual(scanner.moves, [])
        scanner.target = {'x': 2.0, 'y': 3.0, 'z': 4.0}
        scanner.stop_target = {'x': 5.0, 'y': 6.0, 'z': 7.0}
        logic.module_state.lock()
        logic.module_state.deactivate()

        restarted_scanner = _Scanner()
        restarted_logic = self.make_logic(restarted_scanner)
        restarted_logic.module_state.activate()
        self.assertEqual(restarted_scanner.target, scanner.stop_target)
        self.assertEqual(restarted_scanner.moves, [(scanner.stop_target, True)])
        restarted_logic.module_state.deactivate()

    def test_invalid_saved_target_is_not_moved_to(self):
        scanner = _Scanner()
        logic = self.make_logic(scanner)
        logic.module_state.activate()
        scanner.target = {'x': 20.0, 'y': 0.0, 'z': 0.0}
        logic.module_state.deactivate()

        restarted_scanner = _Scanner()
        restarted_logic = self.make_logic(restarted_scanner)
        with self.assertLogs(level='WARNING') as logs:
            restarted_logic.module_state.activate()
        self.assertEqual(restarted_scanner.moves, [])
        self.assertTrue(any('not restoring' in message for message in logs.output))
        restarted_logic.module_state.deactivate()

    def test_restores_physical_target_with_active_transform(self):
        scanner = _Scanner()
        logic = self.make_logic(scanner)
        logic.module_state.activate()
        scanner.target = {'x': 2.0, 'y': 3.0, 'z': 4.0}
        logic.module_state.deactivate()

        restarted_scanner = _Scanner(offset=1)
        restarted_logic = self.make_logic(restarted_scanner)
        restarted_logic.module_state.activate()
        self.assertEqual(restarted_scanner.target, scanner.target)
        self.assertEqual(restarted_scanner.moves,
                         [({'x': 1.0, 'y': 2.0, 'z': 3.0}, True)])
        restarted_logic.module_state.deactivate()


if __name__ == '__main__':
    unittest.main()
