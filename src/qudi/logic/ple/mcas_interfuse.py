# -*- coding: utf-8 -*-
"""Optional MCAS output control for PLE.

MCAS is shared with other modules. Those modules must not use it while PLE
controls are active; the holder does not provide an exclusive ownership API.
"""

import copy
import math

from PySide6 import QtCore

from qudi.core.configoption import ConfigOption
from qudi.core.connector import Connector
from qudi.core.module import LogicBase


class McasInterfuseLogic(LogicBase):
    """Translate PLE controls into continuous MCAS outputs."""

    _holder = Connector(name='mcas_dict_holder', interface='McasDictHolderInterface')
    _microwave_channel = ConfigOption('microwave_channel', default=1, missing='nothing')

    sigControlsApplied = QtCore.Signal(dict)
    sigControlError = QtCore.Signal(str, dict)

    def on_activate(self):
        self._mcas_holder = self._holder()
        self._owns_outputs = False
        self._controls = None

    def on_deactivate(self):
        self.stop_outputs()

    @QtCore.Slot()
    def stop_outputs(self):
        if self._owns_outputs:
            try:
                self._stop_owned_outputs()
            except Exception:
                self.log.exception('Could not turn off PLE MCAS outputs')
                raise
        if self._controls is not None:
            for key in ('a1', 'a2', 'repump', 'microwave_enabled'):
                self._controls[key] = False

    def _stop_owned_outputs(self):
        holder = self._mcas_holder
        try:
            holder.mcas_dict.stop_awgs()
        finally:
            for device, channels in holder.settings.ch_dict_awgs.items():
                for channel in channels:
                    holder.mcas_dict.awgs[device].ch[channel].output = False
        self._owns_outputs = False

    @QtCore.Slot(dict)
    def apply_controls(self, controls):
        """Validate and apply a complete set of controls."""
        try:
            self._apply_controls(controls)
        except Exception as error:
            self.log.exception('Could not apply PLE MCAS controls')
            self.sigControlError.emit(str(error), copy.deepcopy(self._controls or {}))
            return
        self._controls = copy.deepcopy(controls)
        self.sigControlsApplied.emit(copy.deepcopy(self._controls))

    def _apply_controls(self, controls):
        microwaves = controls.get('microwaves', [])
        if controls.get('microwave_enabled') and not microwaves:
            raise ValueError('Add at least one microwave frequency before enabling output.')
        frequencies = [float(row['frequency_mhz']) for row in microwaves]
        amplitudes = [float(row['amplitude']) for row in microwaves]
        if any(not math.isfinite(value) or value < 0 for value in frequencies + amplitudes):
            raise ValueError('Microwave frequencies and amplitudes must be finite and non-negative.')
        if math.fsum(amplitudes) > 1:
            raise ValueError('The sum of microwave amplitudes must not exceed 1.')
        duration = float(controls.get('repump_duration_us', 0))
        if not math.isfinite(duration) or duration < 0:
            raise ValueError('Repump duration must be finite and non-negative.')

        keys = ('a1', 'a2', 'repump', 'microwave_enabled')
        if self._controls is not None:
            same_outputs = all(bool(controls.get(key)) == bool(self._controls.get(key)) for key in keys)
            same_microwaves = not controls.get('microwave_enabled') or microwaves == self._controls.get('microwaves')
            if same_outputs and same_microwaves:
                return

        enabled = any(controls.get(key, False) for key in keys)
        if not enabled:
            if self._owns_outputs:
                self._stop_owned_outputs()
            return

        holder = self._mcas_holder
        settings = holder.settings
        awg_name = settings.master_awg
        if self._microwave_channel not in settings.ch_dict_full[awg_name]:
            raise ValueError('Microwave channel is not configured in the MCAS master AWG.')
        if not self._owns_outputs and not holder.mcas_dict.debug_mode:
            if any(awg.run for name, awg in holder.mcas_dict.awgs.items() if name in settings.ch_dict_awgs):
                raise RuntimeError('MCAS AWG is already running; stop the other MCAS user first.')

        laser_aliases = []
        if controls.get('a1'):
            laser_aliases.extend(('A1', 'laser'))
        if controls.get('a2'):
            laser_aliases.extend(('A2', 'laser'))
        if controls.get('repump'):
            laser_aliases.append('repump')
        laser_markers = []
        ps_name = None
        for alias in dict.fromkeys(laser_aliases):
            device, _, marker, _ = settings.marker_alias[alias]
            if device not in holder.mcas_dict.awgs or 'ps' not in device:
                raise ValueError('Laser marker {} is not mapped to a pulse streamer.'.format(alias))
            if ps_name is not None and ps_name != device:
                raise ValueError('PLE laser markers must be on the same pulse streamer.')
            ps_name = device
            laser_markers.append(marker)
        if ps_name is None:
            ps_name = settings.marker_alias['repump'][0]
        pulse_streamer = holder.mcas_dict.awgs[ps_name]

        seq = None
        if controls.get('microwave_enabled'):
            seq = holder.mcas(name='PLE_controls', ch_dict=settings.ch_dict_awgs)
            seq.start_new_segment('PLE_controls')
            seq.asc(**{
                'name': 'PLE_controls',
                'length_mus': 50,
                'gateMW': True,
                'pd{}{}'.format(awg_name, self._microwave_channel): {
                    'type': 'sine', 'frequencies': frequencies, 'amplitudes': amplitudes
                },
            })
        if self._owns_outputs:
            self._stop_owned_outputs()
        try:
            if not holder.mcas_dict.debug_mode:
                self._owns_outputs = True
            if seq is not None:
                holder.mcas_dict[seq.name] = seq
                if not holder.mcas_dict.debug_mode:
                    seq.initialize()
                    for device, channels in settings.ch_dict_awgs.items():
                        for channel in channels:
                            holder.mcas_dict.awgs[device].ch[channel].trigger_mode = 'continuous'
                    seq.start_awgs(trigger=False)
            if not holder.mcas_dict.debug_mode:
                pulse_streamer.constant((0, laser_markers, pulse_streamer.analog_volt, 0))
        except Exception:
            if self._owns_outputs:
                self._stop_owned_outputs()
            if self._controls is not None:
                for key in keys:
                    self._controls[key] = False
            raise

    def initialize_charge(self, duration_us):
        """Placeholder: per-line scanner synchronization is not implemented."""
        raise NotImplementedError('Charge initialization is not synchronized with scan lines yet.')
