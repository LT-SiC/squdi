"""MCAS pulse helpers used by the Circuit Studio compiler."""
from __future__ import annotations

import numpy as np

import qudi.logic.mcas.elements as E
import qudi.notebooks.UserScripts.helpers.snippets_awg as sna


state_list = ['0']


def nuclei_list(transition_tracker):
    """Return configured nuclear spins in TransitionTracker wire order."""
    return tuple(transition_tracker.spin_name_list[1:])


def transition_list(transition_tracker):
    """Return calculated transition names from TransitionTracker."""
    return tuple(transition.name for transition in transition_tracker.transitions)


def e_gate(mcas, frequency, amplitude, duration, phase=0.0):
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(0.256),
        gateMW=True,
    )
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(duration, 1),
        name='e_gate',
        gateMW=True,
        pd2g1={
            'type': 'sinehermite',
            'frequencies': [frequency],
            'amplitudes': [amplitude],
            'phases': [phase * 180 / np.pi],
            'phase_offset_type': 'coherent',
        },
    )


def n_gate(mcas, frequency, amplitude, duration, phase=0.0):
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(1),
        name='RFSafetyWait1',
        gateRF=True,
    )
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(duration, 1),
        name='nuc',
        gateRF=True,
        pd2g2={
            'type': 'sinehermite_rf',
            'frequencies': [frequency],
            'amplitudes': [amplitude],
            'phases': [phase * 180 / np.pi],
            'phase_offset_type': 'coherent',
        },
    )
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(2),
        name='RFSafetyWait2',
        gateRF=True,
    )


def cddrf_gate(
    mcas,
    mw_frequency,
    pi_amplitude,
    pi2_amplitude,
    e_gate_dur,
    detuning,
    bath_frequency,
    ddrf_tau,
    n_rep_ddrf,
    dd_method,
    ddrf_amplitude,
    ddrf_phase_inc,
    axis,
    mw_pi2_2_added_phase=0.0,
):
    mcas.asc(length_mus=0.256, gateMW=True, green=True)
    sna.ddrf(
        mcas,
        np.pi / 2,
        np.pi / 2 + mw_pi2_2_added_phase,
        ddrf_phase_inc,
        axis,
        e_gate_dur=e_gate_dur,
        detuning=detuning,
        bath_freq=bath_frequency,
        tau=ddrf_tau,
        n_rep_ddrf=n_rep_ddrf,
        ddrft=dd_method,
        mw_freq=mw_frequency,
        mw_amp=pi_amplitude,
        mw_pi2_amp=pi2_amplitude,
        rf_amp=ddrf_amplitude,
        padding=0,
        constant_phase_offset=True,
    )


def _initialization_state_key(state):
    normalized_states = {
        '-3/2': '-3/2',
        '-1.5': '-3/2',
        '-1/2': '-1/2',
        '-0.5': '-1/2',
        '+1/2': '+1/2',
        '1/2': '+1/2',
        '+0.5': '+1/2',
        '0.5': '+1/2',
        '+3/2': '+3/2',
        '3/2': '+3/2',
        '+1.5': '+3/2',
        '1.5': '+3/2',
    }
    try:
        return normalized_states[str(state).strip()]
    except KeyError:
        raise ValueError(
            "Unsupported initialization electron state '{}'."
            .format(state)
        )


def initialize_system(mcas, queue, iterator, parameters):
    """Initialize the electron, Si1, and each configured weak nuclear spin."""
    state = _initialization_state_key(iterator['state'])
    if state != parameters['electron_state']:
        raise ValueError(
            'The initialization state differs from the state used to '
            'calibrate this MCAS file. Re-export the circuit for state {}.'
            .format(state)
        )
    transition_index = str(iterator['init_nuc_state'])
    if transition_index not in ('1', '2'):
        raise ValueError("init_nuc_state must be '1' or '2'.")

    side = 'L' if state.startswith('-') else 'R'
    transitions = parameters['frequencies']
    all_left_frequencies = list(transitions['L'])
    all_right_frequencies = list(transitions['R'])
    electron_parameters = parameters['electron_parameters'][transition_index]

    sna.repump(mcas, dur=float(iterator['repump_time']))
    sna.electron_init(
        mcas,
        state,
        float(iterator['init_time']),
        all_left_frequencies,
        all_right_frequencies,
        segment_length=10,
        max_amp=0.2,
    )

    control_frequency = transitions[side][int(transition_index) - 1]
    sna.electron_rabi(
        mcas,
        new_segment=False,
        gateMW=True,
        length_mus=E.round_length_mus_to_x_multiple_ps(
            electron_parameters['e_gate_dur'], 1
        ),
        amplitudes=[electron_parameters['amplitude']],
        frequencies=[control_frequency],
        mixer_deg=-90,
        pulseshape='sinehermite',
    )

    si1_frequency, si1_amplitude, si1_pi, _ = sna.get_hardcoded_si1_values(
        state, parameters['si_bath']
    )
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(si1_pi, 1),
        name='Si1Init',
        gateRF=True,
        pd2g2={
            'type': 'sinehermite_rf',
            'frequencies': [si1_frequency],
            'amplitudes': [si1_amplitude],
            'phases': [0],
            'phase_offset_type': 'coherent',
        },
    )

    read_index = '2' if transition_index == '1' else '1'
    read_frequencies = [
        transitions['L'][int(read_index) - 1],
        transitions['R'][int(read_index) - 1],
    ]
    readout_parameters = parameters['readout_parameters'][read_index]
    sna.ssr(
        mcas=mcas,
        queue=queue,
        frequencies=[read_frequencies],
        wait_dur=0.0,
        robust=False,
        nuc='29Si8_A2',
        mixer_deg=-90,
        eom_ampl=0.0,
        step_idx=0,
        laser_dur=E.round_length_mus_to_x_multiple_ps(
            float(iterator['t_read']), 8
        ),
        length_mus_mw=readout_parameters['pi_duration'],
        amplitudes=[
            readout_parameters['left_amplitude'],
            readout_parameters['right_amplitude'],
        ],
        repetitions=int(iterator['n_ssr1']),
    )

    init_frequencies_left = [transitions['L'][int(transition_index) - 1]]
    init_frequencies_right = [transitions['R'][int(transition_index) - 1]]
    sna.electron_init(
        mcas,
        state,
        float(iterator['init_time']),
        init_frequencies_left,
        init_frequencies_right,
        segment_length=10,
        max_amp=0.14,
    )

    for weak_spin in parameters['weak_spins']:
        spin_parameters = weak_spin['parameters'][transition_index]
        increment = float(iterator[spin_parameters['increment_key']])
        mw_frequency = transitions[side][int(transition_index) - 1]
        e_gate_dur = electron_parameters['e_gate_dur']
        mw_phase_increment = float(iterator['MW_pi2_2_added_phase'])

        mcas.start_new_segment(
            'Initialize {}'.format(weak_spin['name']),
            loop_count=1,
        )
        mcas.asc(length_mus=0.256, gateMW=True, green=True)
        sna.ddrf(
            mcas,
            np.pi / 2,
            np.pi / 2 + mw_phase_increment, # TODO: Whats to correct value here?
            spin_parameters['ddrf_phase_inc'],
            0.0,
            e_gate_dur=e_gate_dur,
            detuning=spin_parameters['detuning'],
            bath_freq=spin_parameters['bath_frequency'],
            tau=spin_parameters['ddrf_tau'],
            n_rep_ddrf=spin_parameters['n_rep_ddrf'],
            ddrft=spin_parameters['dd_method'],
            mw_freq=mw_frequency,
            mw_amp=spin_parameters['electron_amp'],
            mw_pi2_amp=electron_parameters['pi2_amplitude'],
            rf_amp=spin_parameters['ddrf_amp'],
            padding=0,
            constant_phase_offset=True,
        )
        sna.ddrf(
            mcas,
            0.0,
            mw_phase_increment, # TODO: Whats to correct value here?
            spin_parameters['ddrf_phase_inc'],
            increment + np.pi / 2,
            e_gate_dur=e_gate_dur,
            detuning=spin_parameters['detuning'],
            bath_freq=spin_parameters['bath_frequency'],
            tau=spin_parameters['ddrf_tau'],
            n_rep_ddrf=spin_parameters['n_rep_ddrf'],
            ddrft=spin_parameters['dd_method'],
            mw_freq=mw_frequency,
            mw_amp=spin_parameters['electron_amp'],
            mw_pi2_amp=electron_parameters['pi2_amplitude'],
            rf_amp=spin_parameters['ddrf_amp'],
            pi2_1=False,
            pi2_2=False,
            padding=0,
            constant_phase_offset=True,
        )
        sna.electron_init(
            mcas,
            state,
            float(iterator['init_time']),
            init_frequencies_left,
            init_frequencies_right,
            segment_length=10,
            max_amp=0.1,
            newsegment=False,
        )


def readout_system(mcas, queue, iterator, parameters):
    """Map the selected spin to Si1, read it, then check the charge state."""
    state = _initialization_state_key(iterator['state'])
    if state != parameters['electron_state']:
        raise ValueError(
            'The readout state differs from the state used to calibrate '
            'this MCAS file. Re-export the circuit for state {}.'
            .format(state)
        )

    transition_index = str(iterator['init_nuc_state'])
    if transition_index not in ('1', '2'):
        raise ValueError("init_nuc_state must be '1' or '2'.")

    spin_to_read = str(iterator['spin_to_read'])
    if spin_to_read.lower() != 'e':
        weak_spin = next(
            (
                spin for spin in parameters['weak_spins']
                if str(spin['name']).lower() == spin_to_read.lower()
            ),
            None,
        )
        if weak_spin is None:
            raise ValueError(
                "No weak-spin readout parameters are available for '{}'."
                .format(spin_to_read)
            )

        spin_parameters = weak_spin['parameters'][transition_index]
        increment = float(iterator[spin_parameters['increment_key']])
        side = 'L' if state.startswith('-') else 'R'
        electron_parameters = parameters['electron_parameters'][
            transition_index
        ]
        cddrf_gate(
            mcas,
            parameters['frequencies'][side][int(transition_index) - 1],
            spin_parameters['electron_amp'],
            electron_parameters['pi2_amplitude'],
            electron_parameters['e_gate_dur'],
            spin_parameters['detuning'],
            spin_parameters['bath_frequency'],
            spin_parameters['ddrf_tau'],
            spin_parameters['n_rep_ddrf'],
            spin_parameters['dd_method'],
            spin_parameters['ddrf_amp'],
            spin_parameters['ddrf_phase_inc'],
            2 * increment,
            mw_pi2_2_added_phase=float(
                iterator['MW_pi2_2_added_phase']
            ),
        )

    mcas.start_new_segment(
        'Readout {}'.format(spin_to_read),
        loop_count=1,
    )
    si1_frequency, si1_amplitude, si1_pi, _ = (
        sna.get_hardcoded_si1_values(state, parameters['si_bath'])
    ) # TODO: This should be read from the transition tracker, not hardcoded.
    mcas.asc(
        length_mus=E.round_length_mus_to_x_multiple_ps(si1_pi, 1),
        name='Si1Readout',
        gateRF=True,
        pd2g2={
            'type': 'sinehermite_rf',
            'frequencies': [si1_frequency],
            'amplitudes': [si1_amplitude],
            'phases': [0],
            'phase_offset_type': 'coherent',
        },
    )

    read_index = '2' if transition_index == '1' else '1'
    read_frequencies = [
        parameters['frequencies']['L'][int(read_index) - 1],
        parameters['frequencies']['R'][int(read_index) - 1],
    ]
    readout_parameters = parameters['readout_parameters'][read_index]
    sna.ssr(
        mcas=mcas,
        queue=queue,
        frequencies=[read_frequencies],
        wait_dur=0.0,
        robust=False,
        nuc='29si',
        mixer_deg=-90,
        eom_ampl=0.0,
        step_idx=1,
        laser_dur=E.round_length_mus_to_x_multiple_ps(
            float(iterator['t_read']), 8
        ),
        length_mus_mw=readout_parameters['pi_duration'],
        amplitudes=[
            readout_parameters['left_amplitude'],
            readout_parameters['right_amplitude'],
        ],
        repetitions=int(iterator['n_ssr2']),
    )
    sna.ssr(
        mcas=mcas,
        queue=queue,
        frequencies=[500],
        wait_dur=0.0,
        robust=False,
        nuc='charge_state',
        mixer_deg=-90,
        eom_ampl=0.0,
        step_idx=2,
    )
