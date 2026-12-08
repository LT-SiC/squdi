"""Compile Circuit Studio circuits into calibrated Qudi MCAS pulse sequences."""
from __future__ import annotations

import math
import os
import re
import time
import warnings

from .file_builder import Mcas_file


default_sweeps = 30


def _number(value):
    return format(float(value), '.17g')


def _rotation_gate(axis, angle):
    for rotation, gate_name in (
        (math.pi / 2, 'PI2'),
        (math.pi, 'PI'),
    ):
        if math.isclose(angle, rotation, rel_tol=0.0, abs_tol=1e-9):
            return '{}({})'.format(axis.upper(), gate_name)
    raise ValueError(
        'MCAS pulse export supports only positive pi/2 and pi X/Y rotations.'
    )


class McasTranslator:
    """Translate supported circuit operations using live TransitionTracker data."""

    def __init__(
        self,
        transition_tracker,
        electron_state='-1.5',
        electron_transition_index='2',
    ):
        if transition_tracker is None:
            raise ValueError('A connected TransitionTracker is required.')
        if not isinstance(electron_state, str):
            raise TypeError('electron_state must be a string.')
        if electron_transition_index not in ('1', '2'):
            raise ValueError("electron_transition_index must be '1' or '2'.")
        self.transition_tracker = transition_tracker
        self.electron_state = electron_state
        self.electron_transition_index = electron_transition_index
        # Strongly coupled 29Si is an ancillary readout spin, not a circuit wire.
        self.nuclear_spins = tuple(
            spin_name
            for spin_name in transition_tracker.spin_name_list[1:]
            if not str(spin_name).strip().lower().startswith('29si')
        )
        self.transition_names = tuple(
            transition.name for transition in transition_tracker.transitions
        )
        self.mcas_sequence_list = []
        self.list_of_iterables = []

    def _single_qubit_operation(self, gate, wire):
        axis = gate['type'][-1] if gate['type'] in ('rx', 'ry') else gate['type']
        angle = (
            gate['angle']
            if gate['type'] in ('rx', 'ry')
            else math.pi
        )
        gate_type = _rotation_gate(axis, angle)

        if wire == 0:
            parameters = self.transition_tracker.get_electron_pulse_parameters(
                self.electron_state,
                gate_type,
                self.electron_transition_index,
            )
            phase = math.pi / 2 if axis.lower() == 'y' else 0.0
            self.mcas_sequence_list.append(
                'e_gate(mcas, {}, {}, {}, {})'.format(
                    _number(parameters['frequency']),
                    _number(parameters['electron_amp']),
                    _number(parameters['electron_duration']),
                    _number(phase),
                )
            )
            return

        spin_name = self.nuclear_spins[wire - 1]
        parameters = self.transition_tracker.get_nuclear_pulse_parameters(
            spin_name,
            gateType=gate_type,
            electron_state=self.electron_state,
        )
        phase = math.radians(parameters['phase'])
        self.mcas_sequence_list.append(
            'n_gate(mcas, {}, {}, {}, {})'.format(
                _number(parameters['frequency']),
                _number(parameters['amplitude']),
                _number(parameters['duration']),
                _number(phase),
            )
        )

    def _controlled_ddrf_operation(self, gate):
        if gate['row'] != 0:
            raise ValueError(
                'DDRF control must be on electron wire 0; nuclear control is '
                'not supported.'
            )
        target = gate['target']
        if target == 0:
            raise ValueError('DDRF target must be a nuclear-spin wire.')

        axis = gate['axis'].upper()
        signed_angle = gate['angle'] * gate['sign']
        gate_type = _rotation_gate('CDDRF' + axis, abs(signed_angle))
        spin_name = self.nuclear_spins[target - 1]
        parameters = self.transition_tracker.get_nuclear_pulse_parameters(
            spin_name,
            gateType=gate_type,
            electron_state=self.electron_state,
            electron_transition_index=self.electron_transition_index,
        )
        electron_pi = self.transition_tracker.get_electron_pulse_parameters(
            self.electron_state,
            'X(PI)',
            self.electron_transition_index,
        )
        electron_pi2 = self.transition_tracker.get_electron_pulse_parameters(
            self.electron_state,
            'X(PI2)',
            self.electron_transition_index,
        )
        pi_duration = float(electron_pi['electron_duration'])
        pi2_duration = float(electron_pi2['electron_duration'])
        if not math.isclose(
            pi_duration, pi2_duration, rel_tol=0.0, abs_tol=1e-9
        ):
            raise ValueError(
                'The calibrated electron pi and pi/2 gates must use the '
                'same duration for DDRF; got {} and {}.'.format(
                    pi_duration, pi2_duration
                )
            )
        self.mcas_sequence_list.append(
            'cddrf_gate(mcas, {}, {}, {}, {}, {}, {}, {}, {}, {!r}, {}, {}, {})'
            .format(
                _number(electron_pi['frequency']),
                _number(electron_pi['electron_amp']),
                _number(electron_pi2['electron_amp']),
                _number(pi_duration),
                _number(parameters['detuning']),
                _number(parameters['frequency']),
                _number(parameters['ddrf_tau']),
                int(parameters['n_rep_ddrf']),
                parameters['dd_method'],
                _number(parameters['ddrf_amp']),
                _number(parameters['ddrf_phase_inc']),
                _number(
                    (
                        0.0 if axis == 'X' else math.pi / 2
                    ) + (
                        math.pi if axis == 'X' else -math.pi
                    ) * (gate['sign'] == -1)
                ),
            )
        )
        warnings.warn(
            'Unconditional DDRF rotations with electron-coherence protection '
            'are not yet implemented; exported DDRF gates are electron '
            'controlled CDDRF gates.',
            UserWarning,
            stacklevel=2,
        )

    def interprete_circuit(self, circuit):
        from qudi.logic.spin_circuit_studio.backend.circuit import normalize

        normalized = normalize(circuit)
        if normalized['qubits'] > len(self.nuclear_spins) + 1:
            raise ValueError(
                'Circuit has {} wires, but TransitionTracker provides one '
                'electron and {} nuclear spins.'.format(
                    normalized['qubits'], len(self.nuclear_spins)
                )
            )

        for gate in normalized['gates']:
            gate_type = gate['type']
            if gate_type in ('x', 'y', 'rx', 'ry'):
                self._single_qubit_operation(gate, gate['row'])
            elif gate_type == 'ddrf':
                self._controlled_ddrf_operation(gate)
            elif gate_type in ('cx', 'cy'):
                self._controlled_ddrf_operation({
                    'row': gate['row'],
                    'target': gate['target'],
                    'axis': 'x' if gate_type == 'cx' else 'y',
                    'angle': math.pi,
                    'sign': 1,
                })
            elif gate_type in ('barrier', 'measure', 'id'):
                continue
            else:
                raise ValueError(
                    'MCAS pulse export does not support {!r}.'.format(gate_type)
                )

    def add_num_sweeps(self, num_sweeps):
        self.list_of_iterables.append("('sweeps', range({})),".format(num_sweeps))

    def _initialization_state(self):
        state = self.electron_state.strip()
        state_values = {
            '-3/2': -1.5,
            '-1.5': -1.5,
            '-1/2': -0.5,
            '-0.5': -0.5,
            '+1/2': 0.5,
            '1/2': 0.5,
            '+0.5': 0.5,
            '0.5': 0.5,
            '+3/2': 1.5,
            '3/2': 1.5,
            '+1.5': 1.5,
            '1.5': 1.5,
        }
        try:
            value = state_values[state]
        except KeyError:
            raise ValueError(
                "Unsupported initialization electron state '{}'."
                .format(self.electron_state)
            )
        return {
            -1.5: '-3/2',
            -0.5: '-1/2',
            0.5: '+1/2',
            1.5: '+3/2',
        }[value]

    def _initialization_setup(self):
        """Build the hardware initialization data and its MCAS parameters."""
        state = self._initialization_state()
        tracker = self.transition_tracker
        strong_spins = getattr(tracker, 'si29_list', ())
        if not strong_spins:
            raise ValueError(
                'System initialization requires a configured strongly '
                'coupled 29Si spin for the Si1 readout transitions.'
            )

        frequencies = {}
        for side in ('L', 'R'):
            side_frequencies = tuple(
                float(frequency)
                for frequency in tracker.mfl(
                    td={strong_spins[0]: [-0.5, 0.5]},
                    ms_trans=side,
                )
            )
            if len(side_frequencies) != 2 or not all(
                math.isfinite(frequency) for frequency in side_frequencies
            ):
                raise ValueError(
                    "Could not resolve both '{}' electron transitions for "
                    'system initialization.'.format(side)
                )
            frequencies[side] = side_frequencies

        electron_parameters = {}
        for transition_index in ('1', '2'):
            pi = tracker.get_electron_pulse_parameters(
                self.electron_state, 'X(PI)', transition_index
            )
            pi2 = tracker.get_electron_pulse_parameters(
                self.electron_state, 'X(PI2)', transition_index
            )
            pi_duration = float(pi['electron_duration'])
            pi2_duration = float(pi2['electron_duration'])
            if not math.isclose(
                pi_duration, pi2_duration, rel_tol=0.0, abs_tol=1e-9
            ):
                raise ValueError(
                    "Initialization requires equal pi and pi/2 durations "
                    "for transition '{}'; got {} and {}.".format(
                        transition_index, pi_duration, pi2_duration
                    )
                )
            electron_parameters[transition_index] = {
                'amplitude': float(pi['electron_amp']),
                'pi2_amplitude': float(pi2['electron_amp']),
                'e_gate_dur': pi_duration,
            }

        readout_parameters = {}
        for transition_index in ('1', '2'):
            left = tracker.get_electron_pulse_parameters(
                '-1.5', 'X(PI)', transition_index
            )
            right = tracker.get_electron_pulse_parameters(
                '+1.5', 'X(PI)', transition_index
            )
            left_duration = float(left['electron_duration'])
            right_duration = float(right['electron_duration'])
            if not math.isclose(
                left_duration, right_duration, rel_tol=0.0, abs_tol=1e-9
            ):
                raise ValueError(
                    "Si1 SSR requires matching L/R pi durations for "
                    "transition '{}'; got {} and {}.".format(
                        transition_index, left_duration, right_duration
                    )
                )
            readout_parameters[transition_index] = {
                'left_amplitude': float(left['electron_amp']),
                'right_amplitude': float(right['electron_amp']),
                'pi_duration': left_duration,
            }

        increment_parameters = []
        weak_spins = []
        for spin_name in self.nuclear_spins:
            spin_parameters = {}
            for transition_index in ('1', '2'):
                parameters = tracker.get_nuclear_pulse_parameters(
                    spin_name,
                    gateType='CDDRFX(PI2)',
                    electron_state=self.electron_state,
                    electron_transition_index=transition_index,
                )
                increment_key = 'ddrf_rep_increment_{}_{}'.format(
                    re.sub(r'\W', '_', str(spin_name)),
                    transition_index,
                )
                increment = parameters.get('ddrf_rep_increment')
                if increment is None:
                    increment = 0.0
                    warnings.warn(
                        "No calibrated ddrf_rep_increment is available for "
                        "spin '{}' and transition '{}'; the generated MCAS "
                        'parameter defaults to 0.0.'.format(
                            spin_name, transition_index
                        ),
                        UserWarning,
                        stacklevel=2,
                    )
                increment_parameters.append(
                    "({}, [{}]),".format(
                        repr(increment_key), _number(increment)
                    )
                )
                spin_parameters[transition_index] = {
                    'ddrf_amp': float(parameters['ddrf_amp']),
                    'ddrf_phase_inc': float(parameters['ddrf_phase_inc']),
                    'ddrf_tau': float(parameters['ddrf_tau']),
                    'detuning': float(parameters['detuning']),
                    'n_rep_ddrf': int(parameters['n_rep_ddrf']),
                    'dd_method': parameters['dd_method'],
                    'electron_amp': float(parameters['electron_amp']),
                    'increment_key': increment_key,
                    'bath_frequency': float(
                        tracker.c_bath
                        if 'c' in str(spin_name).lower()
                        else tracker.si_bath
                    ),
                }
            weak_spins.append({
                'name': str(spin_name),
                'parameters': spin_parameters,
            })

        setup = {
            'electron_state': state,
            'frequencies': frequencies,
            'electron_parameters': electron_parameters,
            'readout_parameters': readout_parameters,
            'si_bath': float(tracker.si_bath),
            'weak_spins': weak_spins,
        }
        iterator_parameters = [
            "('state', [{}]),".format(repr(state)),
            "('repump_time', [30]),",
            "('init_time', [200]),",
            "('t_read', [4.096]),",
            "('n_ssr1', [1500]),",
            "('n_ssr2', [1500]),",
            "('n_vals', [500]),",
            "('init_nuc_state', ['1']),",
            "('spin_to_read', {!r}),".format(
                ['e'] + [str(spin_name) for spin_name in self.nuclear_spins]
            ),
            "('MW_pi2_2_added_phase', [0.0]),",
        ] + increment_parameters
        return setup, iterator_parameters

    def write_mcas_file(self, destination, mcas_file_name):
        initialization, initialization_parameters = (
            self._initialization_setup()
        )
        sequences = [
            'initialize_system(mcas, self.queue, _I_, {!r})'.format(
                initialization
            )
        ] + self.mcas_sequence_list + [
            'readout_system(mcas, self.queue, _I_, {!r})'.format(
                initialization
            )
        ]
        writer = Mcas_file(
            sequences,
            parameters=self.list_of_iterables + initialization_parameters,
        )
        os.makedirs(destination, exist_ok=True)
        with open(
            os.path.join(destination, mcas_file_name + '.py'),
            'w',
            encoding='utf-8',
        ) as output_file:
            output_file.write(writer.get_content())


def construct_full_mcas_file(
    circuit,
    username,
    desired_file_path,
    transition_tracker,
    electron_state='-1.5',
    electron_transition_index='2',
):
    """Write an MCAS script from normalized Circuit Studio circuit data."""
    compiler = McasTranslator(
        transition_tracker,
        electron_state=electron_state,
        electron_transition_index=electron_transition_index,
    )
    compiler.add_num_sweeps(default_sweeps)
    compiler.interprete_circuit(circuit)
    file_name = '_'.join(('mcas_file', username, str(time.time_ns())))
    compiler.write_mcas_file(desired_file_path, file_name)
    return file_name
