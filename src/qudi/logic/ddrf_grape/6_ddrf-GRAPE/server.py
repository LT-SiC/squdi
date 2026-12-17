"""
server.py -- local web server for the GRAPE-DDRF Workbench.

    python3 server.py            then open http://localhost:8000

It serves the page in web/ and answers the page's requests by calling the
Python physics (workbench.py). Long calculations (GRAPE, tau scan, circuit
optimisation) run as background jobs. The page asks for their progress a few
times per second and can stop them.

Only the Python standard library plus numpy and scipy are needed.
"""

import json
import os
import sys
import threading
import traceback
import uuid
import webbrowser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
if __package__:
    from . import workbench as wb, wave_export, single_qubit
else:
    import workbench as wb
    import wave_export
    import single_qubit

WEB_DIR = os.path.join(HERE, "web")
PORT = int(os.environ.get("PORT", "8000"))


# =============================================================================
# 1. Background jobs
# =============================================================================

class Job:
    def __init__(self, fn):
        self.id = uuid.uuid4().hex[:12]
        self.lock = threading.Lock()
        self.state = {"done": False, "progress": 0.0, "message": "", "partial": None, "result": None, "error": None}
        self._stop = False
        self.thread = threading.Thread(target=self._run, args=(fn,), daemon=True)

    def _run(self, fn):
        try:
            result = fn(self)
            self.update(result=result)
        except Exception as exc:  # report errors to the page
            traceback.print_exc()
            self.update(error=f"{type(exc).__name__}: {exc}")
        finally:
            self.update(done=True)

    def update(self, **kw):
        with self.lock:
            self.state.update(kw)

    def stopped(self):
        return self._stop

    def stop(self):
        self._stop = True

    def snapshot(self):
        with self.lock:
            return dict(self.state)


def start_job(kind, body, jobs):
    S = body.get("S")
    if kind == "grape":
        fn = lambda job: wb.run_grape(S, body.get("grape"), job)
    elif kind == "scan":
        fn = lambda job: wb.scan(S, float(body["a"]), float(body["b"]), job)
    elif kind == "circuit":
        fn = lambda job: wb.circuit_run(S, body["C"], body.get("gates"), body["which"], job)
    elif kind == "single_qubit":
        fn = lambda job: single_qubit.optimize(S, job)
    else:
        raise ValueError("unknown job " + kind)
    job = Job(fn)
    jobs[job.id] = job
    job.thread.start()
    return {"id": job.id}


# =============================================================================
# 2. API: one function per request of the page
# =============================================================================

API = {
    "preset": lambda b: wb.load_preset(b["key"], b.get("prev") or {}),
    "single_preset": lambda b: single_qubit.preset(b["key"]),
    "single_preview": lambda b: single_qubit.preview(b["S"]),
    "workbench": lambda b: wb.workbench(b["S"], b.get("grape")),
    "trajectory": lambda b: wb.trajectory(b["S"], b.get("grape"), int(b["n"])),
    "bench": lambda b: wb.bench(b["S"], b.get("grape"), int(b["n"]), b["mode"], b["pulse"]),
    "snap": lambda b: {"tau": wb.snap(b["S"])},
    "circuit_results": lambda b: wb.circuit_results(b["S"], b["C"], b.get("gates")),
    "circuit_bloch": lambda b: wb.circuit_bloch(b["S"], b["C"], b.get("gates"), b["mode"], b["grape"]),
    "gate_view": lambda b: wb.gate_view(b["S"], b["C"], b.get("gates"), b["key"], b["grape"]),
}


class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port=8000, export_directory=None):
        self.jobs = {}
        self.serving = threading.Event()
        self.export_directory = Path(export_directory) if export_directory else (
            Path.home() / "OneDrive" / "Dokumente" / "Data" / "WaveFiles"
        )
        super().__init__(("127.0.0.1", port), Handler)

    def service_actions(self):
        self.serving.set()

    def stop_jobs(self):
        for job in list(self.jobs.values()):
            if not job.snapshot()["done"]:
                job.stop()


def create_server(port=8000, export_directory=None):
    return WorkbenchServer(port, export_directory)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    def send_json(self, obj, code=200):
        data = json.dumps(obj, allow_nan=False, default=float).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/job/"):
            job = self.server.jobs.get(self.path.split("/")[3])
            return self.send_json(job.snapshot() if job else {"error": "no such job", "done": True})
        return super().do_GET()

    def do_POST(self):
        try:
            origin = self.headers.get("Origin")
            if origin:
                parsed = urlsplit(origin)
                if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1")
                        or parsed.port != self.server.server_port):
                    return self.send_json({"error": "Invalid request origin"}, 403)
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self.send_json({"error": "Expected application/json"}, 415)
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 1024 * 1024:
                return self.send_json({"error": "Invalid request size"}, 413)
            body = json.loads(self.rfile.read(n) or b"{}")
            parts = self.path.strip("/").split("/")  # api/<name>  or  api/job/<id>/stop
            if parts[:2] == ["api", "job"] and len(parts) == 4 and parts[3] == "stop":
                job = self.server.jobs.get(parts[2])
                if job:
                    job.stop()
                return self.send_json({"ok": True})
            if parts == ["api", "job_start"]:
                return self.send_json(start_job(body["kind"], body, self.server.jobs))
            if parts == ["api", "export_wave"]:
                path = wave_export.save_wave_file(
                    self.server.export_directory, body["filename"], body["S"], body.get("grape")
                )
                return self.send_json({"path": str(path)})
            if parts == ["api", "single_export_wave"]:
                path = wave_export.save_single_wave_file(
                    self.server.export_directory, body["filename"], body["S"], body.get("grape")
                )
                return self.send_json({"path": str(path)})
            fn = API.get(parts[1]) if len(parts) == 2 and parts[0] == "api" else None
            if not fn:
                return self.send_json({"error": "unknown request " + self.path}, 404)
            return self.send_json(fn(body))
        except Exception as exc:
            traceback.print_exc()
            return self.send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)


def main():
    server = None
    for port in range(PORT, PORT + 20):  # use the next free port if 8000 is taken
        try:
            server = create_server(port)
            break
        except OSError:
            continue
    if server is None:
        sys.exit(f"No free port between {PORT} and {PORT + 19}")
    url = f"http://localhost:{port}"
    print(f"GRAPE-DDRF Workbench running at {url}   (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.stop_jobs()
        server.server_close()


if __name__ == "__main__":
    main()
