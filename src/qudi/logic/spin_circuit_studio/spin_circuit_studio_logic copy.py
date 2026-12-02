"""Qudi logic module hosting the SiC Circuit Studio browser application."""
from __future__ import annotations

import copy
import threading

from PySide6 import QtCore

from qudi.core.configoption import ConfigOption
from qudi.core.module import LogicBase
from qudi.core.statusvariable import StatusVar

from .backend.circuit import normalize, qasm2
from .http_server import create_server


class SicCircuitStudioLogic(LogicBase):
    """Serve the browser studio and publish generated circuit code."""

    _port = ConfigOption(name="port", default=8765, missing="nothing")

    circuit = StatusVar(name="circuit", default=None)
    openqasm_code = StatusVar(name="openqasm_code", default="")

    sigOpenQasmUpdated = QtCore.Signal(str, dict)
    sigSetupExported = QtCore.Signal(str, str)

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
        self._server = create_server(
            port=self._port,
            on_qasm_export=self._record_qasm,
            on_setup_export=self._handle_setup_export,
        )
        self._server_thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="SicCircuitStudioHTTPServer",
            daemon=True,
        )
        self._server_thread.start()
        if not self._server.wait_until_serving():
            self._server.server_close()
            self._server = None
            self._server_thread = None
            raise RuntimeError("SiC Circuit Studio HTTP server did not start")
        address, port = self._server.server_address
        self.server_url = f"http://{address}:{port}"
        self.log.info("SiC Circuit Studio available at %s", self.server_url)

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
                self.log.error("SiC Circuit Studio HTTP server did not stop within 10 seconds")
        self._server = None
        self._server_thread = None
        self.log.info("SiC Circuit Studio stopped")

    def _record_qasm(self, circuit: dict, code: str) -> None:
        normalized = copy.deepcopy(circuit)
        with self._state_lock:
            self.circuit = normalized
            self.openqasm_code = code
        self.sigOpenQasmUpdated.emit(code, copy.deepcopy(normalized))

    def _handle_setup_export(self, code: str, code_format: str) -> None:
        self.log.info("%s", code)
        self.sigSetupExported.emit(code, code_format)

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