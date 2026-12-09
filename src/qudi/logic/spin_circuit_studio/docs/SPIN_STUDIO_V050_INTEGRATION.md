# Spin Circuit Studio v0.5.0 – Qudi identity/job integration

**Status: software-only metadata extension; not authorized to start hardware.**

## Identity model

- Browser-profile `client_id`: canonical UUIDv4 created locally; stable for that profile/username until browser storage is cleared.
- `username`: short lowercase human-readable label; **not authenticated**, not a login, not an access-control permission. A browser can choose any valid label, including another person's. The app creates a different `client_id` for each username within one browser profile. Multiple tabs under the same username/profile share an ID and local storage.
- Server `IdentityJobStore`: deep-copied latest exports per client, persisted as JSON (`SPIN_STUDIO_STATE_DIR`/`identity_jobs.json` or `~/.local/share/spin-circuit-studio/identity_jobs.json`). Atomic writes; no credentials stored. Do not copy this folder into Git.
- Old browser data under `sic-circuit-studio-v2` remains intact and is copied once to the `guest` workspace.
- Switching username in the same browser switches its local draft. Across distinct browsers/computers, matching usernames **do not** merge private drafts. That requires an authenticated multi-client service, designed separately.

## Job contract – step 1

- `POST /api/export` now accepts optional `client_id` and `username`. Older clients without them still work but do not get per-client storage or job IDs.
- Only `format=qiskit` and `action=setup` currently invoke the existing TransitionTracker-backed Qudi compiler. The original three-argument compiler callback is preserved.
- After **successful** compilation, server creates a unique `job-<uuid4>` with `status=compiled_not_queued`, saves source circuit and generated script filename, and returns `job` in JSON.
- `GET /api/jobs?client_id=<uuid>` returns that client's compiled job list (without circuits); `GET /api/session?client_id=<uuid>` returns the last persisted circuit and QASM. These APIs are bookkeeping, not authorization.
- **No QueueLogic submission, queue position, cancellation, execution status or HDF parsing is implemented yet.** The generated Python filename remains the one returned by Erik's current compiler. The job ledger maps UUID -> file but does not rename Python or HDF output automatically.
- The legacy shared `circuit` / `openqasm_code` fields in `SpinCircuitStudioLogic` stay for compatibility. **New integrations must use** `get_client_circuit(client_id)` and `get_client_openqasm(client_id)`; relying on shared fields can still refer to the latest *other* client.

## Basic editor / histogram

- Basic pulse selection is locked to the **planned** GRAPE-optimized default; actual optimization and experimental pulse envelopes are not yet implemented. The pulse diagram explicitly remains a *concept visualization*.
- Measurement & Analysis includes an idealized state-vector histogram for 1–4 logical qubits. This is **not measurement data**; only recognized unitary gates are simulated, and it ignores measurement collapse. It does not infer a joint distribution from separate marginal measurements.
- Strongly coupled Si1 readout is not a logical wire in the planned first two-qubit circuit. Current editor still allows up to 25 abstract wires until TransitionTracker gate-set loading and physical-wire restrictions are implemented.

## Next research integrations (not in this patch)

1. Decide and document a **canonical `MeasurementJob` schema** (`job_id`, `client_id`, username, source circuit, compilation/calibration snapshot, setup file, shots, readout mapping, requested time, status, result paths). `job_id` should appear as metadata of the measurement output and, when safe, in its actual filename; this requires a compiler/queue handoff change.
2. Implement a typed **validated compile -> QueueLogic submission** API. Do not execute arbitrary uploaded Python or import untrusted scripts as a direct consequence of web requests. Preserve physical/laser safety and queue hardware-lock behavior.
3. Link job IDs to queue tasks, provide queue-position events and explicit statuses (`queued`, `running`, `completed`, `failed`, `cancelled`). Queue position is preferable to unsupported duration estimates.
4. After the worker **flushes/closes** `data.hdf`, emit a Qt signal/event carrying `job_id`, result path and data metadata. The file itself cannot emit a signal. Bridge Qt event -> browser SSE (or WebSocket) to avoid polling. For live plots, stream point progress from worker with `job_id` and point index.
5. Clarify *joint* readout: separately estimating marginal probabilities of electron and nucleus does not by itself determine the four joint probabilities P(00), P(01), P(10), P(11). Need correlated shots or additional experiments/assumptions.
6. Use TransitionTracker/register to load only **calibrated supported gates**, reject unknown/unavailable calibrations, and enforce test-time pulse-duration limits before queueing anything. Keep physical DDRF sign/phase/calibration intact.

## API smoke check

After the Qudi module is activated with its existing config:

```bash
curl http://127.0.0.1:8765/api/health
```

Open the browser on that **same machine** and set a username. A different browser profile will get another UUID. Because the server binds to `127.0.0.1`, sharing it between lab PCs additionally requires an explicitly designed, authenticated network deployment. Client IDs alone do not enable remote connections.
