# squdi / SiC Circuit Studio integration handoff (v0.4.0)

**Status:** This ZIP upgrades only the **stand-alone** SiC Circuit Studio application. It must not be extracted over the LT-SiC/squdi repository. The following is an architectural discussion draft based on Erik's messages, not a description verified against his current commit. No hardware connections are active.

## Existing stand-alone implementation

- `frontend/index.html`: navigation, horizontal palette, basic/expert editor modes, measurement placeholders.
- `frontend/styles.css`: layout.
- `frontend/app.js`: browser-side gate interactions, circuit state, JSON import/export, rendering, localStorage; requests `/api/export`.
- `backend/circuit.py`: circuit validation, standard gate semantics, OpenQASM 2 and Qiskit Python export; DDRF mapped to a *logical* conditional rotation only.
- `backend/legacy_mcas.py`: **small historical NV-only** three-nuclear-spin example adapter. Not the original compiler, not SiC/squdi-compatible.
- `server.py`: localhost-only threaded HTTP development server, static assets and two endpoints (`GET /api/health`, `POST /api/export`). It is not a qudi Logic module.
- `tests/`: Python/unit/static regression tests; not an integration test of the actual squdi installation.

## Proposed qudi architecture (to decide with Erik)

```
Browser: Basic / Expert editor
   │ request with independent client_id / circuit_id
   ▼
SiCCircuitStudioLogic (web HTTP server and validation boundary)
   │     ├─ read/write circuit draft (client-isolated; no global last-write-wins)
   │     └─ compiler bridge to experiment-specific pulse IR
   ▼
queue_logic (queued measurement setup / execution)
   │ start only on explicit authorized action, after validation
   ▼
Configured hardware and measurement logic
   │ measurement status + result events / stored data
   └──► SiCCircuitStudioLogic ──► Browser plots
```

The exact method, queue identifiers, signals, permissions, format and event/data contracts must be inspected in `squdi` with Erik. Qudi `Hardware`/`Logic`/`GUI` modules are distinct; a web frontend can be served *by* a Logic module without treating JavaScript as qudi code.

### Erik's three TODOs (what they entail)

1. **Translate QASM to MCAS-readable format.** A generic gate such as `rx(pi/2) q[0]` needs a hardware-specific pulse schedule, calibrated channels/timing/amplitudes, electron/nucleus assignment and conditional logic. Standard QASM alone cannot specify a validated DDRF pulse train. Prefer a versioned *intermediate representation (IR)* retaining semantic gates and metadata, followed by a physical pulse compiler.
2. **Write a file in qudi's log directory.** A production Logic module could atomically write a validated unique file such as `setup_<run-id>.qasm` into a config-approved path (write temporary then `os.replace`). Separate experiment configuration and results from arbitrary browser downloads. A fixed `setup.qasm` may cause collisions with concurrent clients.
3. **Notify queue_logic.** Notify using qudi-supported signals or a validated API containing path/ID/hash/owner, then wait for acknowledgement; no silent automatic execution. Exact code depends on Erik's actual `queue_logic` contract.

### Concurrent clients and measurement plots

Use distinct session/run IDs. Distinguish *saved draft*, *compiled setup* and *queued measurement* with explicit states; never allow the latest web export to replace a different user's pending job. For results, inspect `queue_logic`/measurement modules for status, returned arrays or data-file paths; define a typed schema with units, axes, timestamps and calibration metadata. Start with offline dummy data, then real logged measurements with supervision.

### Initial physics/MCAS milestones

- **M0**: confirm electron computational subspace (`m_s=-3/2,-1/2` or `+3/2,+1/2`) and the mapping `q0`; verify sign convention (Erik proposed higher `m_s` state positive; still needs simulation/experiment confirmation).
- **M1**: one electron qubit with calibrated MW `Rx/Ry(pi/2,pi)`, initial state and optical readout, checking phase signs.
- **M2**: add a **strongly coupled** `29Si`/`13C` nuclear spin with selective direct RF control; establish conditional frequencies and sequence calibration, test logical rotations and electron-nuclear gates.
- **M3**: add one **weakly coupled** nucleus requiring DDRF; parameterize number of electron π echoes, interpulse delays, RF frequency, power, phase increments and pulse timing. Compare to simulation.
- **M4**: generalize to larger registers without hardcoding channel behavior to specific row numbers; store per-spin calibrations and distinguish unavailable vs calibrated gates.

**Critical distinction:** The UI represents up to 25 *logical wires* but does not support 25 experimentally controllable SiC qubits. QASM/Qiskit-level DDRF is a mathematical gate representation, not a realizable pulse sequence.

## Review before merging to squdi

- Look at `git show` for the two referenced commits and compare files under `src`, `tests`, `docs` against the stand-alone directories listed above.
- Identify whether Erik embedded this exact `server.py`, reused the frontend static files, or wrote a new `Logic` server. Do not copy stand-alone server endpoints over Qudi's runtime without review.
- Decide whether `SiCCircuitStudioLogic` serves directly or proxies the front-end; configure binding `127.0.0.1`, CORS/CSP, authentication, browser origin, shut-down, errors, qudi threads/events and multi-client protection.
- Add tests for two simultaneous clients, invalid circuit rejection, queuing failure, measurement result serialization and safe shutdown.
- **No configurations, secrets, hardware addresses or laboratory tokens** are shipped in this release.
