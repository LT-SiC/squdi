import datetime
import os
import sys
from types import SimpleNamespace

import pytest

from qudi.logic.queue.queue_logic import QueueLogic
from qudi.logic.qudip_enhanced.data_generation import DataGeneration
from qudi.notebooks.UserScripts.helpers import sequence_creation_helpers as helpers


class FakeNuclear(DataGeneration):
    __TITLE_DATE_FORMAT__ = '%Y%m%d'

    def __init__(self):
        super().__init__()
        self.ana_trace = SimpleNamespace()

    def reset_settings(self):
        pass


@pytest.fixture
def fake_nuclear(monkeypatch):
    monkeypatch.setattr(helpers, 'reload', lambda module: module)
    monkeypatch.setattr(helpers.qudi.logic.NuclearOPs, 'NuclearOPs', FakeNuclear)
    monkeypatch.setattr(helpers.data_handling, 'PlotData', lambda **kwargs: SimpleNamespace())


@pytest.mark.parametrize('load_in_gui_thread', [False, True])
@pytest.mark.parametrize('copied_script', [False, True])
def test_queue_applies_configured_folder_and_preserves_settings(
        tmp_path, fake_nuclear, load_in_gui_thread, copied_script):
    original = tmp_path / 'UserScripts' / 'experiment' / 'measurement.py'
    original.parent.mkdir(parents=True)
    script = ("from qudi.notebooks.UserScripts.helpers import sequence_creation_helpers as sch\n"
              "nuclear = sch.create_nuclear(__file__)\n")
    original.write_text(script, encoding='utf-8')
    if copied_script:
        source = tmp_path / 'queued' / 'copy.py'
        source.parent.mkdir()
        source.write_text('# Original file path: {}\n# queued copy\n{}'.format(original, script), encoding='utf-8')
    else:
        source = original

    data_folder = str(tmp_path / 'measurement_data')
    logic = QueueLogic(config={'measurement_data_folder': data_folder},
                       qudi_main_weakref=None, name='queue_test')
    logic._main_thread_caller.call = lambda function: function()
    module_name = logic.init_task(source.stem, str(source.parent), load_in_gui_thread)
    try:
        nuclear = sys.modules[module_name].nuclear
        expected = os.path.join(data_folder, 'experiment', 'measurement')
        assert os.path.normpath(nuclear.file_path) == expected
        assert nuclear.file_name == 'measurement'

        helpers.nuclear_settings(nuclear, None, [], '')
        assert os.path.normpath(nuclear.file_path) == expected
        helpers.nuclear_settings(nuclear, None, [], '', script_path=str(original), pdc={'x': 2})
        assert os.path.normpath(nuclear.file_path) == expected
        assert nuclear.file_name == 'measurement_x2'
        nuclear.start_time = datetime.datetime(2026, 1, 2, 3, 4, 5)
        nuclear.make_save_dir()
        assert os.path.isdir(os.path.join(expected, '20260102-h03m04s05_measurement_x2'))
    finally:
        sys.modules.pop(module_name, None)


def test_no_option_keeps_legacy_save_location(tmp_path, fake_nuclear):
    source = tmp_path / 'UserScripts' / 'experiment' / 'measurement.py'
    source.parent.mkdir(parents=True)
    source.write_text(
        "from qudi.notebooks.UserScripts.helpers import sequence_creation_helpers as sch\n"
        "nuclear = sch.create_nuclear(__file__)\n",
        encoding='utf-8')
    logic = QueueLogic(config={}, qudi_main_weakref=None, name='queue_test')
    module_name = logic.init_task(source.stem, str(source.parent))
    try:
        nuclear = sys.modules[module_name].nuclear
        expected = os.path.join(helpers.DEFAULT_MEASUREMENT_DATA_FOLDER, 'experiment', 'measurement')
        assert os.path.normpath(nuclear.file_path) == os.path.normpath(expected)
        helpers.nuclear_settings(nuclear, None, [], '', script_path=str(source))
        assert os.path.normpath(nuclear.file_path) == os.path.normpath(expected)
    finally:
        sys.modules.pop(module_name, None)


@pytest.mark.parametrize('invalid_folder', ['', '  ', 123])
def test_invalid_configured_folder_is_rejected(invalid_folder):
    logic = QueueLogic(config={'measurement_data_folder': invalid_folder},
                       qudi_main_weakref=None, name='queue_test')
    with pytest.raises(ValueError, match='measurement_data_folder'):
        logic.on_activate()


def test_queue_accepts_script_without_nuclear(tmp_path):
    source = tmp_path / 'script.py'
    source.write_text('value = 1\n', encoding='utf-8')
    logic = QueueLogic(config={'measurement_data_folder': str(tmp_path)},
                       qudi_main_weakref=None, name='queue_test')
    module_name = logic.init_task(source.stem, str(source.parent))
    try:
        assert sys.modules[module_name].value == 1
    finally:
        sys.modules.pop(module_name, None)
