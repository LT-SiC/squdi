# DDRF GRAPE workbench

## Open the workbench

Start Qudi with `erik_testing.cfg` or `erik_testing_on_setup.cfg` and activate
`ddrf_grape_logic` in the Qudi Manager. The module starts a loopback-only
server and opens the default browser. The URL is also written to the Qudi log.
Deactivate the module to stop the server. The port, export directory and
automatic browser opening are configurable in the module's options.

The original standalone interface also works:

```powershell
conda activate squdi
Set-Location 'C:\Users\ehess\OneDrive\Dokumente\Software\squdi\src\qudi\logic\ddrf_grape\6_ddrf-GRAPE'
python .\server.py
```

## Single-qubit workbench

Follow **Open single-qubit GRAPE workbench** from the DDRF page. Select an
electron or nuclear target and explicitly include the nuclei to simulate. The
exact joint simulation is limited to Hilbert-space dimension 32; the interface
reports every omitted nucleus. Choose the electron branch for a nuclear
transition. To resolve a strongly coupled spin such as Si1, include it and
select its nuclear state under **Condition on spin**. The drive carrier is the
mean frequency of the selected transitions across the other included nuclear
states.

Enter the calibrated field, zero-field splitting and maximum bare Rabi
frequency. The default NV and V2 splitting values are illustrative. Select a
rotation, slice count and duration bounds. **Shortest duration** returns the
first sampled duration whose optimized ensemble mean reaches the requested
threshold; **Maximum fidelity** selects the best sampled ensemble mean. Neither
is a guarantee of a global optimum. The reference is a bounded rectangular
pulse, clipped if the duration is too short to achieve the requested rotation.
Zero-area mode rounds the duration upward so each slice spans an integer number
of carrier periods; it does not ensure alignment to the AWG sample grid.

The simulation includes all electron spin levels and every selected nucleus,
using the DDRF workbench's secular hyperfine Hamiltonian and neglecting
nuclear-nuclear interactions, unprovided hyperfine tensor components, RF
coupling to the electron, and MW coupling to nuclei. MW
driving uses a rotating-wave approximation; RF uses the selected maximum fine
step or at least 16 steps per carrier period, whichever is smaller. A pulse
may use at most 3000 integration steps. Check convergence with smaller fine steps. The reported fidelity
compares against the desired selective rotation in the **nominal drift
interaction frame**; it assumes conditional drift evolution is tracked or
corrected. It is not necessarily the fidelity of an isolated laboratory-frame
gate. The ensemble includes combinations of nominal and ± amplitude and
detuning errors; detuning is modeled as a quasistatic electron or common
nuclear Zeeman shift. Bystander priority weights reduced-channel errors after
removing the ideal gate.

The copied CSV contains duration (µs), bare drive Rabi frequency (kHz), I/Q
phase (radians), and zero detuning. The phase changes discretely between
slices; this is not frequency modulation. The CSV is not an MCAS WaveFile.

After GRAPE completes, enter a name and select **Save GRAPE WaveFile**. It saves
to the same configured directory as the DDRF export without overwriting files.
The `.dat` contains one row per slice: duration (µs), selected-transition
Rabi frequency (MHz), sine-carrier phase (radians), and zero detuning (MHz).
Its metadata records the optimized duration, physical carrier, signed model
carrier, RF/MW target, selected register, nominal fidelity and model settings.
The export multiplies the model's bare drive by the selected-transition
projection recorded in the metadata; use an RF or MW Rabi calibration measured
on that same transition, electron branch and conditioning state.

Every slice boundary must lie exactly on the 12 GHz AWG sample grid. Export
rejects off-grid durations instead of changing the optimized waveform;
zero-area timing may not be simultaneously representable on that grid. MCAS
does not apply the detuning column, which is zero for these pulses.

The file can be loaded for later use in a robust MCAS step:

```python
from qudi.logic.mcas import elements

wave = elements.WaveFile(filepath=wave_path, rp=transition_rabi_parameters)
# Supply wave as "wave_file" in a type="robust" MCAS step.
```

The file phases assume a sine carrier referenced to the start of the pulse
(`phase_offset_type="absolute"`). For electron pulses the sign of the model's
rotating-frame carrier is accounted for in the phases. The metadata carrier is
the physical transition frequency, not necessarily the AWG intermediate
frequency: the appropriate LO, sideband and possible mixer phase inversion
depend on the setup. The file does not implement the drift-frame corrections
assumed in the fidelity. Verify the carrier, phase convention, calibration,
hardware limits and compiled waveform before use. The existing DDRF
WaveFile export is unchanged.

## Export

Choose the spin and sequence parameters, run GRAPE, enter a filename and
select **Save GRAPE WaveFile**. The configured destination is
`C:\Users\ehess\OneDrive\Dokumente\Data\WaveFiles`. Files are not overwritten.
Changing the physical model invalidates the optimized pulse; rerun GRAPE.

The `.dat` file contains whitespace-separated numeric rows in the existing
`WaveFile` format: **step duration in µs, Rabi frequency in MHz, phase in
radians, detuning in MHz**. Comment lines record the carrier frequency, pi
pulse times, model settings, nominal fidelity and per-spin virtual-Z frames.
The carrier is fixed and detunings are zero; the existing robust player does
not apply the detuning column. RF-off intervals are explicit zero-amplitude
steps. Phases match MCAS's sine carrier with an absolute phase reference at
the start of the DDRF block.

The optimizer's controls describe the RF field before projection onto the
target's tilted nuclear quantization axis. Export multiplies their magnitude
by `abs(cos(tilt))` so that the Rabi column refers to the measured target
transition in the selected resonant electron branch. Use an `rp` calibrated
for that same transition and branch. The projection is recorded in metadata.

Durations must lie on the 12 GHz AWG sample grid. Export rejects unrepresentable
timings instead of rounding them, including zero-area timings that do not
coincide with this grid. Use a nonzero electron pi-pulse duration if the file
is to be used with the DDRF MCAS helper below.

## Constructing a DDRF block

`qudi.logic.ddrf_grape.mcas.append_ddrf_grape` appends robust RF steps and
synchronized electron pi pulses to an existing MCAS segment. Supply a
calibrated RF Rabi-parameter object (`rf_rp`), the MW frequency and amplitude in
MHz and normalized AWG units, and one MW phase in degrees per electron pulse:

```python
from qudi.logic.ddrf_grape.mcas import append_ddrf_grape

append_ddrf_grape(
    mcas, wave_file_path, rf_rp=calibrated_rf_rabi_parameters,
    mw_frequency=calibrated_mw_frequency_mhz,
    mw_amplitude=calibrated_mw_pi_amplitude,
    mw_phases_deg=calibrated_pi_phases_deg,
)
```

The helper does not start a segment, connect to hardware, upload a sequence,
or run a measurement. It requires pi-pulse edges on the 1 ns pulse-streamer
grid, rejects RF during pi pulses and checks RF amplitudes through the
provided calibration. Its RF phase reference is the start of the DDRF block;
`rf_phase_deg` optionally adds a global phase.

To use the same optimal-control MW pi pulse in every gap instead:

```python
from qudi.logic.ddrf_grape.mcas import append_ddrf_grape_opt_pi_pulses

append_ddrf_grape_opt_pi_pulses(
    mcas, wave_file_path, rf_rp=calibrated_rf_rabi_parameters,
    mw_filepath=mw_pi_wave_file_path, mw_rp=calibrated_mw_rabi_parameters,
    mw_frequency=calibrated_mw_frequency_mhz,
    mw_phases_deg=calibrated_pi_phases_deg,
    mw_tni=None,
)
```

The MW file must contain single-tone rows of duration (µs), Rabi frequency
(MHz), phase (radians), and zero detuning. Its total duration must match the
DDRF file's electron pi-pulse gap exactly; no rescaling is performed. The
carrier is supplied separately and `mw_tni` selects a transition in a
multi-transition MW calibration if needed. The phase list adds per-pulse
offsets in degrees to the MW file's phases, using the same coherent carrier
reference as the sine-Hermite helper. Nonzero detuning is rejected because
the robust player does not apply it.

For optimal control, select the measured nuclear Rabi file explicitly:

```python
rf_rp = tt.rp('si5 ms-1.5', source='file')
```

The spin must be active in TransitionTracker. This reads
`si5 ms-1.5_rabi.dat` from the tracker log directory on each lookup and
interpolates within its measured range, including zero for RF-off steps.
The default nuclear lookup and precalibrated gates continue to use the register;
`source='register'` selects it explicitly.

`gateMW` opens 0.256 µs before each electron pi pulse and remains open during
the pulse. RF continues during the lead time: the helper splits the robust RF
step without changing the RF envelope, carrier phase, or electron-pulse times.
The first pi pulse must start at least 0.256 µs after the DDRF block starts;
otherwise sequence construction fails instead of shifting the gate.

**Before hardware use**, check the carrier, RF calibration, MW pulse phases,
timing and output limits against the setup. The simulator treats electron
flips as ideal instantaneous operations at the centres of RF-off gaps; the
helpers use finite MW pulses. The reported fidelity assumes
virtual nuclear-Z and electron phase corrections: the helper does not apply or
track those corrections. Validate the compiled waveform and gate on the
setup before relying on the simulated fidelity. Circuit-panel multi-tone
pulses are not exported by this single-gate workflow.
