"""Per-client QASM export registry for the hardware-free development server.

Client IDs are identifiers, not authentication tokens. Never use this registry to
control laboratory hardware or authorize a measurement.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock
from uuid import UUID

MAX_CLIENTS = 256


def normalize_client_id(value: object) -> str | None:
    if value is None:
        return None  # Older standalone clients can still generate stateless exports.
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError('client_id must be a canonical UUIDv4 string.')
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ValueError('client_id must be a canonical UUIDv4 string.') from exc
    if parsed.version != 4 or str(parsed) != value.lower():
        raise ValueError('client_id must be a canonical UUIDv4 string.')
    return str(parsed)


class ClientCircuitStore:
    """Volatile last-QASM-export state, isolated by browser-profile UUID."""
    def __init__(self, limit: int = MAX_CLIENTS):
        self._data = OrderedDict()
        self._lock = RLock()
        self._limit = limit

    def set(self, client_id: str, circuit: dict, qasm: str) -> None:
        client_id = normalize_client_id(client_id)
        if client_id is None:
            raise ValueError('An explicit client_id is required to save an export.')
        with self._lock:
            self._data.pop(client_id, None)
            self._data[client_id] = {
                'client_id': client_id,
                'circuit': deepcopy(circuit),
                'qasm': str(qasm),
                'updated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            }
            while len(self._data) > self._limit:
                self._data.popitem(last=False)

    def get(self, client_id: str) -> dict | None:
        client_id = normalize_client_id(client_id)
        if client_id is None:
            return None
        with self._lock:
            result = self._data.get(client_id)
            return deepcopy(result) if result is not None else None
