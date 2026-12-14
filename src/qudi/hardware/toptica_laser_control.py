# -*- coding: utf-8 -*-
"""
Hardware module for controlling a Toptica iBeam Smart laser.

Copyright (c) 2021, the qudi developers. See the AUTHORS.md file at the top-level directory of this
distribution and on <https://github.com/Ulm-IQO/qudi-iqo-modules/>

This file is part of qudi.

Qudi is free software: you can redistribute it and/or modify it under the terms of
the GNU Lesser General Public License as published by the Free Software Foundation,
either version 3 of the License, or (at your option) any later version.

Qudi is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU Lesser General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with qudi.
If not, see <https://www.gnu.org/licenses/>.
"""

from pylablib.devices import Toptica

from qudi.core.configoption import ConfigOption
from qudi.interface.toptica_laser_control_interface import TopticaLaserControlInterface


class TopticaLaserControl(TopticaLaserControlInterface):
    """Control a Toptica iBeam Smart laser.

    Example config:

    toptica_laser:
        module.Class: 'toptica_laser_control.TopticaLaserControl'
        options:
            laser_com_port: 'COM1'
    """

    _laser_com_port = ConfigOption(name='laser_com_port', default='COM1', missing='warn')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._laser = None

    def on_activate(self):
        self.log.info('Connecting to Toptica laser on %s', self._laser_com_port)
        self._laser = Toptica.TopticaIBeam((self._laser_com_port, 115200))

    def on_deactivate(self):
        self._laser.close()

    def on(self):
        self.log.info('Turning laser on')
        self._laser.enable()

    def off(self):
        self.log.info('Turning laser off')
        self._laser.enable(enabled=False)

    def is_enabled(self):
        return self._laser.is_enabled()

    def set_power(self, p, ch=2):
        """Set output power p in watts on channel ch."""
        self.log.info('Setting channel %s output to %s W', ch, p)
        self._laser.set_channel_power(ch, p)

    def get_power(self):
        return self._laser.get_output_power()

    def get_channel_power(self):
        return self._laser.get_channel_power(channel='all')

    def get_full_data(self):
        return self._laser.get_full_data()

    def get_full_info(self):
        return self._laser.get_full_info()

    def get_full_status(self):
        return self._laser.get_full_status()

    def get_settings(self):
        return self._laser.get_settings()

    def set_device_variable(self, key, value):
        self.log.info('Setting device variable %s to %s', key, value)
        self._laser.set_device_variable(key, value)

    def reboot(self):
        self._laser.reboot()
