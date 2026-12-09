"""Local, persistent circuit sessions and a compiled-job ledger.

This is NOT authentication and does NOT submit to QueueLogic or control hardware.
Data lives in an operator-writable local JSON file. Only call this over an
appropriately restricted local server, not a publicly reachable endpoint.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from threading import RLock
from uuid import UUID, uuid4

_USERNAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,39}$")
MAX_CLIENTS = 256
MAX_JOBS = 1500


def normalize_client_id(value):
    if not isinstance(value, str):
        raise ValueError("client_id must be a UUIDv4 string")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError) as error:
        raise ValueError("Invalid client_id") from error
    if parsed.version != 4 or str(parsed) != value.lower():
        raise ValueError("client_id must be a canonical UUIDv4 string")
    return str(parsed)


def normalize_username(value):
    if not isinstance(value, str) or not _USERNAME.fullmatch(value):
        raise ValueError("Username must contain 2–40 letters, digits, dot, underscore or hyphen")
    return value.lower()  # a display label, NOT a verified identity


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_file():
    root = os.getenv("SPIN_STUDIO_STATE_DIR")
    if root:
        return Path(root).expanduser() / "identity_jobs.json"
    return Path.home() / ".local" / "share" / "spin-circuit-studio" / "identity_jobs.json"


class IdentityJobStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else _default_file()
        self.lock = RLock()
        self.sessions = {}
        self.jobs = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_file():
            with self.path.open("r", encoding="utf-8") as fp:
                loaded = json.load(fp)
            if loaded.get("schema_version") != 1:
                raise ValueError("Unknown identity_jobs.json schema version")
            self.sessions = loaded.get("sessions", {})
            self.jobs = loaded.get("jobs", {})

    def _persist(self):
        data = {"schema_version": 1, "sessions": self.sessions, "jobs": self.jobs}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{uuid4().hex}.tmp")
        try:
            with tmp.open("w", encoding="utf-8") as fp:
                json.dump(data, fp, indent=2, ensure_ascii=False)
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def save_export(self, client_id, username, circuit, qasm):
        cid = normalize_client_id(client_id)
        user = normalize_username(username)
        with self.lock:
            self.sessions[cid] = {
                "client_id": cid, "username": user, "circuit": deepcopy(circuit),
                "qasm": str(qasm), "updated_at": _utc_now(),
            }
            # Keep recent sessions only, evict least recently updated.
            if len(self.sessions) > MAX_CLIENTS:
                eldest = min(self.sessions, key=lambda x: self.sessions[x]["updated_at"])
                self.sessions.pop(eldest)
            self._persist()
            return deepcopy(self.sessions[cid])

    def get_session(self, client_id):
        cid = normalize_client_id(client_id)
        with self.lock:
            return deepcopy(self.sessions.get(cid))

    def record_compiled(self, client_id, username, circuit, source_format, setup_file):
        cid = normalize_client_id(client_id)
        user = normalize_username(username)
        if not isinstance(setup_file, str) or not setup_file.strip():
            raise ValueError("Compiled script filename must be a non-empty string")
        with self.lock:
            job_id = f"job-{uuid4().hex}"
            record = {
                "job_id": job_id, "client_id": cid, "username": user,
                "status": "compiled_not_queued", "created_at": _utc_now(),
                "source_format": source_format, "setup_file": setup_file,
                "circuit": deepcopy(circuit),
            }
            self.jobs[job_id] = record
            if len(self.jobs) > MAX_JOBS:
                eldest = min(self.jobs, key=lambda k: self.jobs[k]["created_at"])
                self.jobs.pop(eldest)
            self._persist()
            return deepcopy(record)

    def jobs_for_client(self, client_id):
        cid = normalize_client_id(client_id)
        with self.lock:
            items = [deepcopy(v) for v in self.jobs.values() if v["client_id"] == cid]
            return sorted(items, key=lambda v: (v["created_at"], v["job_id"]), reverse=True)
