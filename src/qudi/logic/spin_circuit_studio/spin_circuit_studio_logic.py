"""Qudi logic module hosting the Spin Circuit Studio browser application."""
from __future__ import annotations

import copy
import os
import threading

from PySide6 import QtCore

from qudi.core.configoption import ConfigOption
from qudi.core.connector import Connector
from qudi.core.module import LogicBase
from qudi.core.statusvariable import StatusVar

from .backend.circuit import normalize, qasm2
from .http_server import create_server
from .identity_jobs import IdentityJobStore

from qudi.logic.compiler_mcas_qiskit.compiler_qiskit_mcas import (
    construct_full_mcas_file,
)

class SpinCircuitStudioLogic(LogicBase):
    # TODO: How to handle multiple clients? Currently, the last client to export a circuit will overwrite the previous one. Should we maintain a list of clients and their circuits, or just the last one?
    # TODO: How to get measurement data from the queue logic and disoplay it in the studio?
    """Serve the browser studio and publish generic OpenQASM updates."""
    queue_logic = Connector(interface='QueueLogic')
    transitiontracker_logic = Connector(interface='TransitionTracker')

    _port = ConfigOption(name="port", default=8765, missing="nothing")
    _electron_state = ConfigOption(
        name="electron_state",
        default="-1.5",
        missing="nothing",
    )
    _electron_transition_index = ConfigOption(
        name="electron_transition_index",
        default="2",
        missing="nothing",
    )
    
    circuit = StatusVar(name="circuit", default=None)
    openqasm_code = StatusVar(name="openqasm_code", default="")

    sigOpenQasmUpdated = QtCore.Signal(str, dict)

    def __init__(self, qudi_main_weakref, name, config=None, callbacks=None, **kwargs):
        super().__init__(
            qudi_main_weakref,
            name,
            config=config,
            callbacks=callbacks,
            **kwargs,
        )
        self._state_lock = threading.RLock()

    def on_activate(self) -> None:

        # available_qubits = transitiontracker_logic.get_available_qubits()
        self._queue_logic = self.queue_logic()
        self._tt = self.transitiontracker_logic()
        # Client-specific export and compiled-job ledger; no queue/hardware calls.
        self._identity_store = IdentityJobStore()
        self._server = create_server(
            port=self._port,
            on_qasm_export=self._record_qasm,
            on_setup_export=self._handle_setup_export,
            identity_store=self._identity_store,
        )
        self._server_thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="SpinCircuitStudioHTTPServer",
            daemon=True,
        )
        self._server_thread.start()
        if not self._server.wait_until_serving():
            self._server.server_close()
            self._server = None
            self._server_thread = None
            raise RuntimeError("Spin Circuit Studio HTTP server did not start")
        server_address = self._server.server_address
        address = server_address[0]
        port = server_address[1]
        self.server_url = f"http://{address}:{port}"
        self.log.info("Spin Circuit Studio available at %s", self.server_url)

        self._connect_signals()

        self.load_available_spins()
        self.load_available_gates()

    def load_available_spins(self):
        """Load available spins from the transition tracker logic."""
        self.available_spins = self._tt.get_available_spins()
        self.log.info("Available spins: %s", self.available_spins)

    def load_available_gates(self):
        """Load available gates from the transition tracker logic."""
        self.available_gates = self._tt.get_available_gates()
        self.log.info("Available gates: %s", self.available_gates)

    def _connect_signals(self):
        self._queue_logic.SigMeasurementUpdated.connect(
            self.measurement_updated,
            QtCore.Qt.ConnectionType.QueuedConnection,
        )

    def measurement_updated(self, save_dir) -> None:
        """Receive a measurement update from the queue logic and forward it to the studio."""
        print("save dir in studio_logic:",save_dir)
        # TODO: plot in gui
        #self._identity_store.update_measurement()
        
    def on_deactivate(self) -> None:
        server = getattr(self, "_server", None)
        thread = getattr(self, "_server_thread", None)
        if server is None:
            return

        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=10)
            if thread.is_alive():
                self.log.error("Spin Circuit Studio HTTP server did not stop within 10 seconds")
        self._server = None
        self._server_thread = None
        self.log.info("Spin Circuit Studio stopped")

    def _record_qasm(self, circuit: dict, code: str) -> None:
        normalized = copy.deepcopy(circuit)
        with self._state_lock:
            self.circuit = normalized
            self.openqasm_code = code
        self.sigOpenQasmUpdated.emit(code, copy.deepcopy(normalized))

    def _handle_setup_export(
        self, circuit: dict, code: str, code_format: str
    ) -> str:
        if code_format != "qiskit":
            raise ValueError(
                "Only Qiskit-format circuits can currently be exported to MCAS."
            )
        if not isinstance(self._electron_state, str):
            raise TypeError("electron_state must be configured as a string.")
        if not isinstance(self._electron_transition_index, str):
            raise TypeError(
                "electron_transition_index must be configured as a string."
            )

        destination = os.path.join(
            self._queue_logic.user_script_folder,
            "spin_circuit_studio",
        )
        # TODO: file name including time stamp + used name + ....
        file_name = construct_full_mcas_file(
            circuit,
            "circuit_studio",
            destination,
            transition_tracker=self._queue_logic._tt,
            electron_state=self._electron_state,
            electron_transition_index=self._electron_transition_index,
        )
        #full_path = os.path.join(destination, file_name + ".py")
        # print("USING HARDCODED DESTINATION:")
        # destination = r"C:/Users/ehess/OneDrive/Dokumente/Software/squdi/src/qudi/notebooks/UserScripts/29Si5"
        # file_name = "Transition_calibration"
        full_path = os.path.join(destination, file_name + ".py")
        self.log.info("Compiled Circuit Studio circuit to %s", full_path)
        #self._queue_logic.add_task(full_path)    
        self._queue_logic.add_to_queue(
            name=file_name,
            pd={},
            folder=destination,
            raise_errors=True,
            load_in_gui_thread=True,
        )
        return file_name


    def set_circuit(self, circuit: dict) -> str:
        """Normalize and publish a circuit supplied by another logic module."""
        normalized = normalize(circuit)
        code = qasm2(normalized)
        self._record_qasm(normalized, code)
        return code

    def get_circuit(self) -> dict | None:
        """Return a copy of the most recently exported normalized circuit."""
        with self._state_lock:
            return copy.deepcopy(self.circuit)

    def get_openqasm_code(self) -> str:
        """Return the most recently generated OpenQASM 2.0 source."""
        with self._state_lock:
            return self.openqasm_code

    def get_openqasm(self) -> str:
        """Compatibility alias for :meth:`get_openqasm_code`."""
        return self.get_openqasm_code()
    # The legacy getters above still describe the latest global export. This
    # explicit client-scoped API must be used for concurrent browser sessions.
    def get_client_circuit(self, client_id: str) -> dict | None:
        record = self._identity_store.get_session(client_id)
        return record["circuit"] if record else None

    def get_client_openqasm(self, client_id: str) -> str:
        record = self._identity_store.get_session(client_id)
        return record["qasm"] if record else ""

    def get_client_jobs(self, client_id: str) -> list[dict]:
        return self._identity_store.jobs_for_client(client_id)
