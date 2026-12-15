import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6 import QtWidgets

from qudi.gui.ple.mcas_widget import MCASWidget
from qudi.gui.ple.ple_gui import PLEScanGui
from qudi.hardware.keysight.m8190a_dummy import DummyAWG
from qudi.hardware.swabian.pulse_streamer_mcas_dummy import PulseStreamerMcasDummy
from qudi.logic.mcas.sequence import MultiChSeqDict, make_mcas_class
from qudi.logic.mcas.settings import McasSettings
from qudi.logic.ple.mcas_interfuse import McasInterfuseLogic
from qudi.logic.ple.ple_scanner_logic import PLEScannerLogic


@pytest.fixture(scope='module')
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeSequence:
    def __init__(self, holder, name, ch_dict):
        self.holder = holder
        self.name = name
        self.ch_dict = ch_dict
        self.step = None

    def start_new_segment(self, name):
        self.segment = name

    def asc(self, **kwargs):
        self.step = kwargs

    def initialize(self):
        pass

    def start_awgs(self, trigger):
        assert trigger is False
        self.holder.mcas_dict.awgs['2g'].run = True
        self.holder.events.append(('run', self.step))


class FakeDict(dict):
    def __init__(self):
        super().__init__()
        self.events = []
        self.debug_mode = False
        self.awgs = {'2g': SimpleNamespace(run=False, ch={1: SimpleNamespace(), 2: SimpleNamespace()}),
                     'ps': FakePulseStreamer(self.events)}

    def stop_awgs(self):
        self.events.append(('stop',))
        self.awgs['2g'].run = False


class FakePulseStreamer:
    analog_volt = 1.0

    def __init__(self, events):
        self.events = events

    def constant(self, pulse):
        self.events.append(('constant', pulse))


class FakeHolder:
    def __init__(self):
        self.settings = McasSettings()
        self.mcas_dict = FakeDict()
        self.events = self.mcas_dict.events

    def mcas(self, name, ch_dict):
        return FakeSequence(self, name, ch_dict)


@pytest.fixture
def logic(app):
    instance = McasInterfuseLogic(None, 'ple_mcas_test')
    instance._mcas_holder = FakeHolder()
    instance._owns_outputs = False
    instance._controls = None
    return instance


def controls(**updates):
    result = PLEScannerLogic._default_ple_controls()
    result.update(updates)
    return result


def test_outputs_and_multitone_microwave(logic):
    selected = controls(a1=True, a2=True, repump=True, microwave_enabled=True,
                        microwaves=[{'frequency_mhz': 33.6, 'amplitude': 0.3},
                                    {'frequency_mhz': 173.6, 'amplitude': 0.4}])
    logic.apply_controls(selected)
    step = logic._mcas_holder.events[-2][1]
    assert step['gateMW'] is True
    assert logic._mcas_holder.events[-1] == ('constant', (0, ['A1', 'laser', 'A2', 'repump'], 1.0, 0))
    assert step['pd2g1'] == {'type': 'sine', 'frequencies': [33.6, 173.6], 'amplitudes': [0.3, 0.4]}
    assert logic._controls == selected

    logic.apply_controls(controls(repump=True))
    assert logic._mcas_holder.events[-2][0] == 'stop'
    assert logic._mcas_holder.events[-1] == ('constant', (0, ['repump'], 1.0, 0))
    logic.stop_outputs()
    assert logic._mcas_holder.events[-1] == ('stop',)


def test_rejects_busy_awg_and_invalid_microwaves(logic):
    errors = []
    logic.sigControlError.connect(lambda message, previous: errors.append(message))
    logic._mcas_holder.mcas_dict.awgs['2g'].run = True
    logic.apply_controls(controls(a1=True))
    assert 'already running' in errors[-1]
    assert not logic._mcas_holder.events
    logic._mcas_holder.mcas_dict.awgs['2g'].run = False
    logic.apply_controls(controls(microwave_enabled=True))
    assert 'at least one' in errors[-1]
    logic.apply_controls(controls(microwave_enabled=True, microwaves=[
        {'frequency_mhz': 10, 'amplitude': 0.6}, {'frequency_mhz': 20, 'amplitude': 0.6}]))
    assert 'must not exceed 1' in errors[-1]
    assert not logic._mcas_holder.events


def test_initialization_settings_do_not_restart_outputs(logic):
    logic.apply_controls(controls(a1=True))
    logic.apply_controls(controls(a1=True, init_charge=True, repump_duration_us=2.5))
    assert len(logic._mcas_holder.events) == 1
    with pytest.raises(NotImplementedError):
        logic.initialize_charge(2.5)


def test_hardware_error_stops_outputs_and_reports_off_state(logic, monkeypatch):
    logic.apply_controls(controls(a1=True))
    errors = []
    logic.sigControlError.connect(lambda message, previous: errors.append((message, previous)))

    def fail(_pulse):
        raise RuntimeError('pulse streamer unavailable')

    monkeypatch.setattr(logic._mcas_holder.mcas_dict.awgs['ps'], 'constant', fail)
    logic.apply_controls(controls(a2=True))
    assert 'pulse streamer unavailable' in errors[-1][0]
    assert not errors[-1][1]['a1']
    assert not errors[-1][1]['a2']
    assert not logic._owns_outputs
    assert logic._mcas_holder.events[-1] == ('stop',)


def test_widget_and_legacy_settings_round_trip(app):
    legacy = {'frequency': 100000000.0, 'amplitude': -20.0}
    saved = PLEScannerLogic._normalize_ple_controls({'a1': True, 'microwaves': [legacy]})
    assert saved['microwaves'] == []
    assert saved['legacy_microwaves'] == [legacy]
    widget = MCASWidget()
    widget.set_controls(saved)
    widget.microwaveCheckBox.setChecked(True)
    widget.repumpDurationSpinBox.setValue(2.5)
    widget._add_microwave_row(100, 0.25)
    result = PLEScannerLogic._normalize_ple_controls(widget.controls)
    assert result['microwave_enabled'] is True
    assert result['repump_duration_us'] == 2.5
    assert result['microwaves'] == [{'frequency_mhz': 100, 'amplitude': 0.25}]
    assert result['legacy_microwaves'] == [legacy]
    widget.close()


def test_gui_waits_for_controls_to_be_applied(app):
    widget = MCASWidget()
    requests = []
    saved = []
    gui = SimpleNamespace(
        _mw=SimpleNamespace(MCAS_widget=widget),
        sigMcasControlsChanged=SimpleNamespace(emit=requests.append),
        sigScanSettingsChanged=SimpleNamespace(emit=saved.append),
    )
    selected = controls(a1=True)
    PLEScanGui._ple_controls_changed(gui, selected)
    assert not widget.isEnabled()
    assert requests == [selected]
    PLEScanGui._mcas_controls_applied(gui, selected)
    assert widget.isEnabled()
    assert widget.controls['a1']
    assert saved == [{'ple_controls': selected}]
    widget.close()


def test_real_mcas_sequence_with_dummy_hardware(logic):
    settings = McasSettings(restore_awg_settings=False)
    awg = DummyAWG(address='dummy', name='2g', channel_numbers=[1, 2], generate_samples=True)
    ps = PulseStreamerMcasDummy(None, 'ple_ps_dummy')
    ps.on_activate()
    ps.set_channel_map(settings.ps_channel_map())
    seq_class = make_mcas_class(settings)
    holder = SimpleNamespace(settings=settings, mcas=seq_class)
    holder.mcas_dict = MultiChSeqDict({'2g': awg, 'ps': ps}, settings, mcas_class=seq_class)
    logic._mcas_holder = holder
    logic.apply_controls(controls(a1=True, microwave_enabled=True, microwaves=[
        {'frequency_mhz': 100, 'amplitude': 0.25}]))
    assert logic._owns_outputs
    assert awg.run
    assert all(awg.ch[channel].trigger_mode == 'continuous' for channel in (1, 2))
    assert ps.last_constant[1] == [3, 5]
    assert holder.mcas_dict['PLE_controls'].ch_dict == {'2g': [1, 2]}
    logic.stop_outputs()
    assert not awg.run
    assert not awg.ch[1].output
    assert not awg.ch[2].output
    assert ps.last_constant[1] == []
