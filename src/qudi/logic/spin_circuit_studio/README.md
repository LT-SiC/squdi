# Spin Circuit Studio Qudi logic

`SpinCircuitStudioLogic` serves the Spin Circuit Studio frontend and its
hardware-independent circuit export backend from a loopback-only HTTP server.
The browser can publish OpenQASM updates to the logic module. The Qiskit
"Export to setup" action compiles supported circuits into a
TransitionTracker-backed MCAS script in the Qudi user-script folder; it does
not execute the generated script or submit a measurement.

## Activation

Add the logic module to a Qudi configuration:

```yaml
logic:
    spin_circuit_studio_logic:
        module.Class: 'spin_circuit_studio.spin_circuit_studio_logic.SpinCircuitStudioLogic'
        options:
            port: 8765
```

The sample hardware-free configuration is
`src/qudi/configs/spin_circuit_studio_dummy.cfg`. Start Qudi with that
configuration, activate `spin_circuit_studio_logic`, then open
`http://127.0.0.1:8765` in a browser. Deactivating the logic stops the HTTP
server. The listener is fixed to `127.0.0.1`; there is no host option.

## HTTP API

- `GET /api/health` returns `ok`, the studio version, and
  `hardware_connected: false`.
- `POST /api/export` accepts a JSON object with `circuit` and optional `format`
  (`qasm`, `qiskit`, or `mcas`; defaults to `qasm`). A successful response
  contains the normalized `circuit`, generated `code`, and an operation
  `summary`. Invalid input is rejected with HTTP 400. Requests are limited to
  1 MiB.
- A Qiskit export may include `"action": "setup"` to invoke the connected MCAS
  compiler. The response includes `setup_file` on success; unsupported gates
  or missing calibrations return an error.
- Generated MCAS scripts initialize the electron and Si1, perform Si1 SSR, then
  initialize each configured weak nuclear spin before running circuit gates.
  Initialization parameters include `state`, `repump_time`, `init_time`,
  `t_read`, `n_ssr1`, `init_nuc_state`, and `MW_pi2_2_added_phase`. Each weak
  spin and transition has a `ddrf_rep_increment_<spin>_<transition>` parameter.
  Until that phase is calibrated in TransitionTracker, its generated default
  is `0.0` and export emits a warning. A spin without the DDRF calibration
  needed for initialization prevents script generation. `state` must match
  the TransitionTracker state used during export; re-export to change it.
- The frontend and static assets are served from the same origin. The server
  binds only to IPv4 loopback.

## Logic API and signal

On a browser `qasm` export, the module stores the normalized circuit in the
`circuit` status variable and generated source in `openqasm_code`, then emits:

```python
sigOpenQasmUpdated(str_code, normalized_circuit_dict)
```

Other logic modules may connect to `sigOpenQasmUpdated(str, dict)`, call
`get_openqasm_code()` (or `get_openqasm()`) and `get_circuit()`, or pass a
circuit to `set_circuit(circuit)`. Returned circuits are copies.

The frontend includes the updated horizontal gate library, circuit role
controls, local QASM download, and a planned expert-editor placeholder. Its
measurement page remains illustrative. The historical MCAS format option
continues to produce a legacy template; only the separate Qiskit setup action
uses the Qudi compiler.
