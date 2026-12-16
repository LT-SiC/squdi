"""Qudi-managed local DDRF GRAPE workbench."""

import importlib
import threading
import webbrowser

from qudi.core.configoption import ConfigOption
from qudi.core.module import LogicBase


server_module = importlib.import_module(".6_ddrf-GRAPE.server", __package__)


class DdrfGrapeLogic(LogicBase):
    _port = ConfigOption("port", default=8000, missing="nothing")
    _export_directory = ConfigOption("export_directory", default=None, missing="nothing")
    _open_browser = ConfigOption("open_browser", default=True, missing="nothing")

    def on_activate(self):
        self._server = server_module.create_server(self._port, self._export_directory)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="DdrfGrapeWorkbench",
            daemon=True,
        )
        self._thread.start()
        if not self._server.serving.wait(5):
            self._server.server_close()
            raise RuntimeError("DDRF GRAPE server failed to start.")
        self.server_url = "http://127.0.0.1:{}".format(self._server.server_port)
        self.log.info("DDRF GRAPE workbench available at %s", self.server_url)
        if self._open_browser and not webbrowser.open(self.server_url):
            self.log.warning("Could not open a browser; visit %s manually.", self.server_url)

    def open_workbench(self):
        """Open the running workbench in the default browser."""
        if not webbrowser.open(self.server_url):
            raise RuntimeError("Could not open the workbench browser.")

    def on_deactivate(self):
        self._server.stop_jobs()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=10)
        if self._thread.is_alive():
            self.log.error("DDRF GRAPE server did not stop.")
        for job in list(self._server.jobs.values()):
            job.thread.join(timeout=1)
            if job.thread.is_alive():
                self.log.warning("DDRF GRAPE job %s is still stopping.", job.id)
