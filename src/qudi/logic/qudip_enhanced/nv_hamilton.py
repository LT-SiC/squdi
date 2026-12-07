# coding=utf-8
from __future__ import print_function, absolute_import, division

__metaclass__ = type

import numpy as np
import qutip
from scipy.constants import mu_0, hbar
import sys
np.set_printoptions(suppress=True, linewidth=500, threshold=sys.maxsize)#np.nan)
from qudi.logic.qudip_enhanced.qutip_enhanced import *

gamma = {'e': -2.0028 * 1.6021766208e-19 / (4 * np.pi * 9.10938356e-31) * 1e-6,
         '13c': 10.705, '29si':-8.465,
         '14n': +3.0766,
         '15n': -4.3156}


def extract_states(q, states_inds, normalize=False):
    """
    Replacement for the Qobj method extract_states, which was removed in QuTiP 5.
    Keeps only the basis states in states_inds (rows and columns for an operator). The result has the plain
    dimensions [[n], [n]] (operator) as with the old method. Works for QuTiP 4 and 5.
    """
    inds = np.asarray(list(states_inds), dtype=int)
    arr = q.full()
    if q.isoper:
        out = qutip.Qobj(arr[np.ix_(inds, inds)])
    elif q.isket:
        out = qutip.Qobj(arr[inds, :])
    elif q.isbra:
        out = qutip.Qobj(arr[:, inds])
    else:
        raise TypeError('extract_states: unsupported Qobj type {}'.format(q.type))
    return out.unit() if normalize else out


def hft_13c_dd(location, gamman=None):
    """
    Calculates 13C hyperfine tensor for pure dipolar coupling at position location.
    location must be inserted according to module coordinates.
    For very close nuclei this gets wrong as contact interaction then plays a role.

    :param location: dic
    example: {'rho': 1e-9, 'elev': np.pi / 2, 'azim': 0}
    :return: hyperfine tensor in amtrix notation
    """
    gamman = gamma['13c'] if gamman is None else gamman
    loc_cart = coordinates.Coord().coord_unit(location, 'cart')
    rho = coordinates.Coord().coord(location, 'sph')['rho']
    x, y, z = [loc_cart[i] for i in ['x', 'y', 'z']]
    prefactor = mu_0 / (2.0) * hbar * gamma['e'] * 1e6 * gamman * 1e6 / rho ** 3  # given in Hertz
    prefactor_mhz = prefactor * 1e-6  # given in MHz
    mat = np.matrix([[1 - 3 * x * x, -3 * x * y, -3 * x * z],
                     [-3 * x * y, 1 - 3 * y * y, -3 * y * z],
                     [-3 * x * z, -3 * y * z, 1 - 3 * z * z]])
    return prefactor_mhz * mat


class NVHam:
    """
    Hamiltonian describing a single NV + nuclear spins.

    ALWAYS USE NUMPY ARRAYS, DONT USE LISTS.
    
    All frequencies are in [MHz]. Magnetic field in [Tesla].

    Example: NV with N14, one 13C at location x = 1e-9 meters; Magnetic field is 0.5 Tesla in z, 1 gauss in y, only electron spin states ms = 0 and ms = -1 are considered
        ham = NVHam(magnet_field = {'z':0.5, 'y':0.0001}, n_type = 'n14', electron_levels = [0,1]) #create base nv hamiltonian
        ham.add_spin(ham.hft_13c_dd(location = {'x': 1e-9}), ham.h_13c()) #add 13C nuclear spin with pure dipolar coupling
        evals, evecs = ham.h_nv.eigenstates() #calculate eigenvalues and eigenstates
    """

    def __init__(self, magnet_field=None, n_type=None, electron_levels=None, nitrogen_levels=None, **kwargs):
        """

        :param magnet_field: dict
            The applied external magnetic field in [Tesla] must be given as dictionary like described in module coordinates. Cartesian and Spherical coordinates possible.
            example: magnet_field={'z': 0.1}
        :param n_type: str
            The type of nitrogen atom : '14n', '15n', None
        :param electron_levels: list
            Order of states is ms = +1, 0, -1
            The sublevels of the electron spins are chosen with electron_levels, which can be e.g. [1,2], [0,1,2]
            but not [0], [1] or [2].
        :param nitrogen_levels: list
            Order of states is mn = +1, 0, -1
            Same as electron_levels but for the nitrogen spin.
        :param D: float
            Zero field splitting, default 2870 MHz.
        """
        self.j = {'14n': 1, '15n': .5, 'e': 1.5, '13c': .5, '29si':0.5}
        self._gamma = gamma  # gyromagnetic ratios given in 1/2pi MHz/T, i.e. f = gamma*B
        self._qp = {'14n': -4.945745, '15n': 0.0, '13c': 0, '29si':0}
        self._hf_para_n = {'14n': -2.165, '15n': +3.03}
        self._hf_perp_n = {'14n': -2.7, '15n': +3.65}
        self.D = 34.95
        self.dims = [4]# 3 for NV was
        self.magnet_field_cart = coordinates.Coord().coord(magnet_field, 'cart')  # magnet field in cartesian coordinates
        self.n_type = n_type #'14n', '15n', None
        self.nitrogen_levels = nitrogen_levels
        self.electron_levels = [0,1,2,3] if electron_levels is None else electron_levels
        for key in kwargs:
            setattr(self, key, kwargs[key])
        self.set_h_nv()

    @property
    def n_type(self):
        return self._n_type

    @n_type.setter
    def n_type(self, val):
        if val in ['14n', '15n', None]:
            self._n_type = val
        else:
            raise Exception("Chosen 'n_type' is not allowed.")

    @property
    def nitrogen_dim(self):
        if self.n_type == '14n':
            return 3
        elif self.n_type == '15n':
            return 2

    @property
    def gamma(self):
        return self._gamma

    @gamma.setter
    def gamma(self, val):
        if type(val) is dict:
            self._gamma.update(val)
        else:
            raise Exception('Error: {}'.format(val))

    @property
    def qp(self):
        return self._qp

    @qp.setter
    def qp(self, val):
        if type(val) is dict:
            self._qp.update(val)
        else:
            raise Exception('Error: {}'.format(val))

    @property
    def hf_para_n(self):
        return self._hf_para_n

    @hf_para_n.setter
    def hf_para_n(self, val):
        if type(val) is dict:
            self._hf_para_n.update(val)
        else:
            raise Exception('Error: {}'.format(val))

    @property
    def hf_perp_n(self):
        return self._hf_perp_n

    @hf_perp_n.setter
    def hf_perp_n(self, val):
        if type(val) is dict:
            self._hf_perp_n.update(val)
        else:
            raise Exception('Error: {}'.format(val))

    @property
    def nitrogen_levels(self):
        return self._nitrogen_levels

    @nitrogen_levels.setter
    def nitrogen_levels(self, val):
        if self.n_type is not None:
            fl = range(int(2 * self.j[self.n_type] + 1))
            if val is None:
                self._nitrogen_levels = fl
            elif set(fl).issuperset(set(val)):
                self._nitrogen_levels = val
            else:
                raise Exception("Chosen 'nitrogen_levels must be a list, e.g. nitrogen_levels = [1,2] for n_type='14n'.")

    def calc_zeeman(self, gamma, j):
        """

        :param gamma: float
            gyromagnetic ratio of the subject spin
        :param j: float
            total spin quantum number, i.e. 1/2, 1, 3/2, ..
        :return: zeeman splitting. However be careful with gyromagnetic ratios of electron spin. Use their negative
        """
        return  qsum([gamma * self.magnet_field_cart[axis] * jmat(j, axis) for axis in coordinates.Coord().cart_coord])

    def h_electron(self):
        """
        calculate electron hamilton matrix with zerofield and zeeman splitting. 
        Final size of h_electron depends on self.electron_levels. 
        """
        self.h_ezfs = self.D * jmat(self.j['e'], 'z') ** 2
        self.h_eze = self.calc_zeeman(gamma=self.gamma['e'], j=self.j['e'])
        self.h_e = self.h_ezfs + self.h_eze
        return self.h_e

    def h_nitrogen(self):
        """
        calculate nitrogen hamilton operator with quadrupol, hyperfine and zeeman. 
        Final size of h_nitrogen depends on self.nitrogen_levels
        """
        self.h_nqp = self.qp[self.n_type] * jmat(self.j[self.n_type], 'z') ** 2
        self.h_nze = self.calc_zeeman(self.gamma['14n'], self.j[self.n_type])
        self.h_n = self.h_nqp + self.h_nze
        return self.h_n

    def hft_nitrogen(self):
        """
        Gives the nitrogen hyperfine tensor according to self.get_nitrogen_params()
        """
        return np.diag([self.hf_perp_n[self.n_type], self.hf_perp_n[self.n_type], self.hf_para_n[self.n_type]])

    def h_13c(self):
        """
        calculate 13C hamilton matrix with with zeeman splitting. This 
        Final size of h_electron depends on self.electron_levels. 
        """
        return self.calc_zeeman(self.gamma['13c'], 1 / 2.0)
    def h_29si(self):
        """
        calculate 13C hamilton matrix with with zeeman splitting. This
        Final size of h_electron depends on self.electron_levels.
        """
        return self.calc_zeeman(self.gamma['29si'], 1 / 2.0)

    @staticmethod
    def hft_13c_dd(*args, **kwargs):
        return hft_13c_dd(*args, **kwargs)

    def h_hf(self, hft, nsd, nslvl_l):
        """
        Calculates the hyperfine hamiltonian between electron spin and a spin 'nsq'.
        'hft' is the hyperfine tensor for the interaction, e.g. calculated from hft_nitrogen or hft_13c or inserted freely
        'nsq' is the spin that is added, i.e. nsq = 1/2.0 for a 13c
        'nslvl_l' nuclear_spin_lvl_list (i guess that's what this variable name means)
        """
        h_hf = 0 * qeye(list(np.append(self.h_nv.dims[0], len(nslvl_l))))
        eye_mat = None if self.h_nv.dims[0][1:] == [] else qeye(self.h_nv.dims[0][1:])  # unity matrix for spinsnot involved in HF
        for i in range(3): #why is here 3?
            electron = extract_states(jmat(self.spins[0], coordinates.Coord().cart_coord[i]), self.spin_levels[0])
            for j in range(3): #why is here 3?
                new = extract_states(jmat(dim2spin(nsd), coordinates.Coord().cart_coord[j]), nslvl_l)
                tmp = tensor(electron, eye_mat, new) if eye_mat is not None else tensor(electron, new)
                h_hf = h_hf + hft[i, j] * tmp
        return h_hf

    def set_h_nv(self):
        """
        calculates the base hamiltonian with parameters specified at instantiation
        """
        self.spins = np.array([1.5])
        self.spin_levels = [self.electron_levels]
        self.h_nv = extract_states(self.h_electron(), self.electron_levels)
        if self.n_type is not None:
            self.add_spin(hft=self.hft_nitrogen(), h_ns=self.h_nitrogen(), nslvl_l=self.nitrogen_levels)

    def add_spin(self, hft, h_ns, nslvl_l):
        """

        :param hft: np.array
            hyperfine tensor for the interaction between electron spin and the spin that should be added. might be taken
            from self.hft_nitrogen() or self.hft_13c_dd()
        :param h_ns: Qobj operator
            hamilton operator of the spin that should be added. ns stands for 'nsq' might be taken from
            self.h_nitrogen() or self.h_13c()
        :param nslvl_l: list
            spin levels of 'h_ns' that should be considered. For a 13C this will usually be [0,1].
        :return:
        """

        nsd = h_ns.shape[0]  # multiplicity of new spin
        nsq = dim2spin(nsd)  # quantum number of new spin
        self.dims.append(int(h_ns.shape[0]))
        h_nv_ext = tensor(self.h_nv,
                          qeye(len(nslvl_l)))  # nv hamilton operator extended with qeye of dimension of new spin
        h_ns_ext = tensor(qeye(self.h_nv.dims[0]), extract_states(h_ns, nslvl_l))  # extended hamilton operator of the new spin
        h_hf = self.h_hf(hft, nsd, nslvl_l)  # new spin - electron hyperfine interaction tensor
        self.h_nv = h_nv_ext + h_ns_ext + h_hf
        self.spins = np.append(self.spins, nsq)
        self.spin_levels.append(nslvl_l)
        return self.h_nv


class SpinHam(NVHam):
    """
    Hamiltonian for a configurable central spin coupled to nuclear spins.

    Frequencies are in MHz and magnetic fields are in Tesla. ``electron_levels``
    contains central-spin projections (m_s), including half-integer values;
    ``nuclear_levels`` contains basis indices in the usual descending-m_I
    ordering. Hyperfine tensors use the ``[x, y, z]`` convention, with
    ``hf_perp_n`` for x/y and ``hf_para_n`` for z. Their values are measured
    couplings in MHz, not position-derived dipolar estimates.

    By default, the zero-field splitting is 2870 MHz for S=1 (NV), 35 MHz for
    S=3/2 (V2), and zero for S=1/2. Supply ``D`` to override or track it.

    Example: a V2 center with a 29si nuclear spin::

        ham = SpinHam(
            magnet_field={'z': 0.5, 'y': 0.0001},
            electron_spin=1.5,
            electron_levels=[1.5, 0.5],
            n_type='29si',
            nuclear_levels=[0, 1],
        )
        evals, evecs = ham.h_nv.eigenstates()
    """

    _NUCLEAR_ALIASES = {
        '14n': '14n',
        'n14': '14n',
        '15n': '15n',
        'n15': '15n',
        'si1': '29si',
        '29si': '29si',
    }
    _ZFS_DEFAULTS = {0.5: 0.0, 1.0: 2870.0, 1.5: 35.0}

    def __init__(self, magnet_field=None, n_type=None, electron_spin=1,
                 electron_levels=None, nuclear_levels=None, D=None,
                 gamma=None, qp=None, hf_para_n=None, hf_perp_n=None):
        try:
            electron_spin = float(electron_spin)
        except (TypeError, ValueError):
            raise ValueError('electron_spin must be a positive integer or half-integer.')
        if (not np.isfinite(electron_spin) or electron_spin < 0.5
                or not np.isclose(2 * electron_spin, round(2 * electron_spin))):
            raise ValueError('electron_spin must be a positive integer or half-integer.')
        self.electron_spin = electron_spin

        if D is None:
            if electron_spin not in self._ZFS_DEFAULTS:
                raise ValueError(
                    'D must be specified for electron_spin={}.'.format(electron_spin)
                )
            D = self._ZFS_DEFAULTS[electron_spin]
        try:
            self.D = float(D)
        except (TypeError, ValueError):
            raise ValueError('D must be a finite frequency in MHz.')
        if not np.isfinite(self.D):
            raise ValueError('D must be a finite frequency in MHz.')

        self.j = {
            'e': self.electron_spin,
            '14n': 1.0,
            '15n': 0.5,
            '29si': 0.5,
            '13c': 0.5,
        }
        self._gamma = dict(globals()['gamma'])
        self._qp = {'14n': -4.945745, '15n': 0.0, '29si': 0.0, '13c': 0.0}
        self._hf_para_n = {'14n': -2.165, '15n': 3.03, '29si': -4.8118, '13c': 0.0}
        self._hf_perp_n = {'14n': -2.7, '15n': 3.65, '29si': 4.25, '13c': 0.0}
        self._update_species_values(self._gamma, gamma)
        self._update_species_values(self._qp, qp)
        self._update_species_values(self._hf_para_n, hf_para_n)
        self._update_species_values(self._hf_perp_n, hf_perp_n)

        self.n_type = n_type
        if magnet_field is None or magnet_field == {}:
            magnet_field = {'x': 0.0, 'y': 0.0, 'z': 0.0}
        self.magnet_field_cart = coordinates.Coord().coord(magnet_field, 'cart')
        self.electron_levels = self._validate_electron_levels(electron_levels)
        self.nuclear_levels = self._validate_nuclear_levels(nuclear_levels)
        self.dims = [int(2 * self.electron_spin + 1)]
        self.set_h_nv()

    @classmethod
    def _canonical_n_type(cls, n_type):
        if n_type is None:
            return None
        if not isinstance(n_type, str) or n_type.lower() not in cls._NUCLEAR_ALIASES:
            raise ValueError("n_type must be 'n14', 'n15', '29si', or None.")
        return cls._NUCLEAR_ALIASES[n_type.lower()]

    @classmethod
    def _update_species_values(cls, target, values):
        if values is None:
            return
        if not isinstance(values, dict):
            raise TypeError('Nuclear parameter overrides must be dictionaries.')
        for key, value in values.items():
            if isinstance(key, str) and key.lower() in ('e', '13c'):
                canonical_key = key.lower()
            else:
                canonical_key = cls._canonical_n_type(key)
            if canonical_key is None:
                raise ValueError('None is not a parameter dictionary key.')
            target[canonical_key] = value

    @property
    def n_type(self):
        return self._n_type

    @n_type.setter
    def n_type(self, value):
        self._nuclear_species = self._canonical_n_type(value)
        self._n_type = value

    def _validate_electron_levels(self, levels):
        full_levels = [
            self.electron_spin - index
            for index in range(int(2 * self.electron_spin + 1))
        ]
        if levels is None:
            selected = full_levels
        else:
            try:
                selected = [float(level) for level in levels]
            except (TypeError, ValueError):
                raise ValueError('electron_levels must contain valid m_s projections.')
            if not selected:
                raise ValueError('At least one electron state must be selected.')
        indices = []
        for level in selected:
            if not np.isfinite(level):
                raise ValueError('electron_levels must contain finite m_s projections.')
            index = int(round(self.electron_spin - level))
            if (not np.isclose(self.electron_spin - level, index)
                    or index < 0 or index >= len(full_levels)):
                raise ValueError(
                    'Invalid m_s={} for electron_spin={}.'.format(level, self.electron_spin)
                )
            indices.append(index)
        if len(set(indices)) != len(indices):
            raise ValueError('electron_levels must not contain duplicate projections.')
        self._electron_level_indices = indices
        return selected

    def _validate_nuclear_levels(self, levels):
        if self._nuclear_species is None:
            if levels is not None:
                try:
                    selected = list(levels)
                except TypeError:
                    raise ValueError('nuclear_levels must be a sequence of basis indices.')
                if selected:
                    raise ValueError('nuclear_levels requires a non-None n_type.')
            return []
        dimension = int(2 * self.j[self._nuclear_species] + 1)
        selected = list(range(dimension)) if levels is None else list(levels)
        indices = []
        for level in selected:
            try:
                index = int(level)
            except (TypeError, ValueError):
                raise ValueError('nuclear_levels must contain basis indices.')
            if index != level or index < 0 or index >= dimension:
                raise ValueError(
                    'Invalid nuclear basis index {}; expected 0 through {}.'.format(
                        level, dimension - 1
                    )
                )
            indices.append(index)
        if not indices:
            raise ValueError('At least one nuclear state must be selected.')
        if len(set(indices)) != len(indices):
            raise ValueError('nuclear_levels must not contain duplicate indices.')
        return indices

    def h_electron(self):
        """Return the full central-spin Hamiltonian in MHz."""
        self.h_ezfs = self.D * jmat(self.electron_spin, 'z') ** 2
        self.h_eze = self.calc_zeeman(self.gamma['e'], self.electron_spin)
        self.h_e = self.h_ezfs + self.h_eze
        return self.h_e

    def h_nuclear(self):
        """Return the selected species' full nuclear Hamiltonian in MHz."""
        if self._nuclear_species is None:
            raise ValueError('h_nuclear requires a non-None n_type.')
        spin = self.j[self._nuclear_species]
        self.h_nqp = self.qp[self._nuclear_species] * jmat(spin, 'z') ** 2
        self.h_nze = self.calc_zeeman(self.gamma[self._nuclear_species], spin)
        self.h_n = self.h_nqp + self.h_nze
        return self.h_n

    def hft_nuclear(self):
        """Return the measured diagonal hyperfine tensor for the selected nucleus."""
        if self._nuclear_species is None:
            raise ValueError('hft_nuclear requires a non-None n_type.')
        key = self._nuclear_species
        return np.diag([
            self.hf_perp_n[key],
            self.hf_perp_n[key],
            self.hf_para_n[key],
        ])

    def set_h_nv(self):
        """Build the central-spin Hamiltonian and optional configured nucleus."""
        self.spins = np.array([self.electron_spin])
        self.spin_levels = [self._electron_level_indices]
        self.h_nv = extract_states(self.h_electron(), self._electron_level_indices)
        if self._nuclear_species is not None:
            self.add_spin(
                hft=self.hft_nuclear(),
                h_ns=self.h_nuclear(),
                nslvl_l=self.nuclear_levels,
            )
        return self.h_nv


if __name__ == '__main__':
    e = Eigenvector(dims=[2, 3])
    B_list = np.linspace(0.1, 0.105, 50)
    h_nv = NVHam(magnet_field={'z': 0.0}, n_type='14n', nitrogen_levels=[0, 1, 2], electron_levels=[1, 2])
    for i in B_list:
        h_nv = NVHam(magnet_field={'z': i}, n_type='14n', nitrogen_levels=[0, 1, 2], electron_levels=[1, 2]).h_nv
        e.sort(h_nv.eigenstates()[1], h_nv.eigenenergies())
    import matplotlib.pyplot as plt
    plt.plot(B_list, e.evals_sorted_list)

    # def h_nv_rotating_frame(self, rotation_operator):
    #     U = (1j * rotation_operator * 2 * pi * t).expm()
    #     Ht = (1j*rotation_operator)
    #     return

    # C13_hyperfine_tensor = nvham.hft_13c_dd(location={'rho': 0.155e-9, 'elev': np.pi/2.})
    # C13414_ht = np.matrix([[0, 0, 0],
    #                           [0, 0, 0],
    #                           [0, 0, 0.414]])
    # C1390_ht = np.matrix([[0, 0, 0],
    #                       [0, 0, 0],
    #                       [0, 0, 0.089]])
    # nvham.add_spin(C13414_ht, nvham.h_13c(), [0, 1])
    # nvham.add_spin(C1390_ht, nvham.h_13c(), [0, 1])
    # print nvham.h_nv
    # nvham = NVHam(magnet_field={'z': 0.55}, n_type='14n', nitrogen_levels=[0, 1, 2], electron_levels=[0, 1, 2])
    # C13_hyperfine_tensor = nvham.hft_13c_dd(location={'rho': 0.155e-9, 'elev': np.pi/2.})
    # print C13_hyperfine_tensor
    # nvham.add_spin(C13_hyperfine_tensor, nvham.h_13c(), [0, 1])
    # print nvham.h_nv
    # a = nvham.h_hf(nvham.hft_nitrogen(), nvham.h_nitrogen().shape[0], nvham.nitrogen_levels)
    # C13_hyperfine_tensor = ham.hft_13c_dd(location={'rho': 0.458e-9, 'elev': pi/ 2., 'azim': 0.0})
    # ham.add_spin(C13_hyperfine_tensor, ham.h_13c(), [0, 1])
    # print ham.h_nv[0,0] - ham.h_nv[1,1]
    # print C13_hyperfine_tensor
    # C13_hamilton = ham.h_13c()
    # ham.add_spin(C13_hyperfine_tensor, C13_hamilton, nslvl_l=[0, 1])

    # print ham.hft_13c_dd(location={'rho': 1e-9, 'elev': np.pi / 2.})
    # # print ham.h_nv
    # print abs(ham.h_nv[0, 0] - ham.h_nv[1, 1]) - abs(ham.h_nv[2, 2] - ham.h_nv[3, 3])
    # print abs(ham.h_nv[4, 4] - ham.h_nv[5, 5]) - abs(ham.h_nv[2, 2] - ham.h_nv[3, 3])

    # ham = NVHam(magnet_field={'z': 0.52373915}, electron_levels=[0, 1, 2], n_type='14n', nitrogen_levels=[0, 1, 2])
    # print ham.h_nv
    # print ham.h_nv[7, 7] - ham.h_nv[6, 6]
    # print ham.h_nv[1, 1] - ham.h_nv[0, 0]
    # ham.add_spin(ham.hft_13c_dd(location = {'x': 1e-9}), ham.h_13c())
    # evals, evecs = ham.h_nv.eigenstates()
    #     print evals
    # ev = Eigenvector(dims=np.array([4,3]))
    # mag_z_l = np.linspace(0, 0.1028, 30)
    # ham = NVHam(magnet_field = {'z':0.55}, n_type='14', electron_levels=[0,1,2])
    # print ham.h_nv
    #    for mag_z in mag_z_l:
    #        ham = NVHam(magnet_field = {'rho': mag_z, 'elev': np.pi/2.}, n_type = '14n', electron_levels=[1,2], nitrogen_levels=[0, 1, 2])
    # #        ham.add_spin(ham.h_13c(), ham.hft_13c_dd())
    #        evals, evecs = ham.h_nv.eigenstates()
    #        ev.sort(evecs, evals)
    #    figure(1)
    #    colors = ['b', 'r', 'g']  # list of colors for plotting
    #    for n in range(prod(ev.dims)):
    #        plot(mag_z_l, (ev.evals_sorted_list[:, n]), lw=2)
    #    show()