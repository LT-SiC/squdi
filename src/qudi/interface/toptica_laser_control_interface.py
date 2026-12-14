# -*- coding: utf-8 -*-
"""
Interface for controlling Toptica lasers.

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

from abc import abstractmethod

from qudi.core.module import Base


class TopticaLaserControlInterface(Base):
    """Define the operations supported by Toptica laser hardware."""

    @abstractmethod
    def on(self):
        pass

    @abstractmethod
    def off(self):
        pass

    @abstractmethod
    def is_enabled(self):
        pass

    @abstractmethod
    def set_power(self, p, ch=2):
        pass

    @abstractmethod
    def get_power(self):
        pass

    @abstractmethod
    def get_channel_power(self):
        pass

    @abstractmethod
    def get_full_data(self):
        pass

    @abstractmethod
    def get_full_info(self):
        pass

    @abstractmethod
    def get_full_status(self):
        pass

    @abstractmethod
    def get_settings(self):
        pass

    @abstractmethod
    def set_device_variable(self, key, value):
        pass

    @abstractmethod
    def reboot(self):
        pass
