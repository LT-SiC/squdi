# v0.4.1 – client isolation handoff for Erik's squdi integration

**Status (December 1, 2026): local frontend and standalone server implemented; squdi integration deliberately NOT modified or committed.**

## Already functional in the standalone app

- Browser creates a stable UUIDv4 per *origin / browser profile*, stores its draft using a UUID-keyed `localStorage` key, and includes `client_id` in every `/api/export` JSON payload. Existing v0.4.0 drafts migrate by copy from `sic-circuit-studio-v2` on first load.
- Browser downloads QASM with a local timestamp, milliseconds, and first eight client UUID characters: `setup_YYYYMMDD_HHMMSS_mmm_client8.qasm`.
- `backend/client_sessions.py` contains a bounded (256 clients), thread-safe `ClientCircuitStore` mapping UUIDs to last QASM export / normalized circuit; mutable values are deep-copied. `server.py` uses it without a global last-export variable.
- This server store is **volatile** (cleared on restart). The browser draft survives restart as long as browser storage is retained. The ID is **not user authentication**. Two tabs with the same browser profile and origin share an ID and local draft; separate browser profiles/devices have distinct IDs.
- `send-to-setup` is still disabled. None of the new code executes, writes instrument instructions, or submits laboratory measurements.

## Required changes in the qudi server for Friday's integration

Current `main` layout at `LT-SiC/squdi` (verified December 1, 2026):

```
src/qudi/logic/spin_circuit_studio/frontend/*
src/qudi/logic/spin_circuit_studio/backend/*
src/qudi/logic/spin_circuit_studio/http_server.py
src/qudi/logic/spin_circuit_studio/spin_circuit_studio_logic.py
```

**Do not unzip this release over `squdi`**. Merge changes into a dedicated branch with Erik. The `squdi` version currently has its own lifecycle hooks and queue connector, which the standalone `server.py` does not know about.

### 1. Frontend
Copy or merge the v0.4.1 `frontend/` files, review version and any squdi-specific modifications. The existing `/api/export` shape is backward compatible: requests now include `client_id`.

### 2. Qudi `http_server.py`
- Parse and validate `client_id = normalize_client_id(payload.get('client_id'))` (helper can be copied into qudi's backend package).
- Keep current callback `on_qasm_export(circuit, code)` for legacy clients **only**; do not write into the shared single-circuit status on per-client requests.
- Add `on_client_qasm_export(client_id, circuit, code)` (or one new typed callback). For QASM with a non-null ID, call only this new callback; otherwise preserve legacy behavior.
- Return the parsed ID in the JSON response. Avoid new unauthenticated cross-client GET endpoints.

### 3. Qudi `spin_circuit_studio_logic.py`
- Maintain a `ClientCircuitStore` field, initialized when constructing the module (or restoring explicit session state).
- Add a dedicated `sigClientOpenQasmUpdated = QtCore.Signal(str, str, dict)` carrying client UUID, QASM string, normalized circuit.
- On client QASM export: `store.set(client_id, circuit, code)` then emit the per-client signal. Do not update the existing global `circuit` and `openqasm_code` StatusVars for client-aware requests.
- Provide `get_client_circuit(client_id)` and `get_client_openqasm(client_id)` to other qudi logic modules. The last-export methods can remain for legacy compatibility, but must not be used by multi-client queue execution.
- The current `queue_logic = Connector(interface='QueueLogic')` must be wired in the actual active `.cfg`. Check the dummy configuration or make it optional for hardware-free testing; an unresolved Connector in `on_activate()` may fail startup.

### 4. Queue and measurement workflow
- Avoid `setup.qasm` as a single shared mutable file. Prefer **server-generated** unique job IDs, each linked to `client_id`, a validated immutable circuit, a timestamp, calibration/version snapshot, and a unique output path. Never trust a client-supplied filename as a writable path.
- A circuit export and a measurement submission are distinct operations. Submit only after explicit user action and validation; acquire a queue lock/resource reservation for laboratory hardware; do not allow two clients to start conflicting sequences.
- The queue must return results tagged with the **job ID** (and client ID) for the corresponding browser. Explicit authentication/access control is required before remote multi-user instrument access.

### 5. Automated tests to add in squdi
- Export from client A, then B, verify A remains unchanged and both signals carry their corresponding UUID.
- Invalid UUID receives HTTP 400. Legacy exports continue working but do not modify client-keyed states.
- QASM/Python export must never trigger MCAS or a measurement until explicitly requested.
- Verify activation/deactivation of the server logic and connector behavior in a dummy config.
- Test across separate browsers and across two tabs of the *same* browser profile (same ID is expected).

## One important infrastructure limit

Erik's current HTTP server binds to `127.0.0.1`. **Other machines cannot directly reach that listener** on the LAN. Cross-PC shared-qudi use will require a consciously designed connection (e.g., authenticated reverse proxy / secure tunneling and controls), not simply adding client UUIDs. Do not expose unauthenticated instrument actions to the network.

## MCAS translator suggestion

Do not make experimental RF/MW pulse generation depend solely on QASM's decomposed DDRF representation; it loses hardware-specific meaning. Keep the normalized editor JSON/native DDRF operation as the canonical semantic source; optionally parse QASM through Qiskit for standard gates, then map a hardware-neutral instruction representation to MCAS pulses with calibration data supplied separately by Erik's layer.
