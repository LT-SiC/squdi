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
calibrated Rabi-parameter object (`rp`), the MW frequency and amplitude in
MHz and normalized AWG units, and one MW phase in degrees per electron pulse:

```python
from qudi.logic.ddrf_grape.mcas import append_ddrf_grape

append_ddrf_grape(
    mcas, wave_file_path, calibrated_rf_rabi_parameters,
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
helper uses finite sine-Hermite MW pulses. The reported fidelity assumes
virtual nuclear-Z and electron phase corrections: the helper does not apply or
track those corrections. Validate the compiled waveform and gate on the
setup before relying on the simulated fidelity. Circuit-panel multi-tone
pulses are not exported by this single-gate workflow.
