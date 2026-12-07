"""Safety boundary for future S/Qudi integration. No hardware commands are issued."""
from __future__ import annotations
from .circuit import normalize

def preview(circuit: dict) -> dict:
    """Draft intermediate representation for a future, group-reviewed compiler.

    This is NOT Qudi code, is NOT a pulse schedule, and is NOT executable on hardware.
    """
    c = normalize(circuit)
    return {"status": "unconfigured", "hardware_connected": False,
            "message": "No S/Qudi converter is configured. Export JSON/QASM for offline review; never execute on hardware.",
            "operations": [{"gate": g["type"], "logical_qubit": g["row"], "time_slot": g["col"],
                            **({"other_qubit": g["target"]} if "target" in g else {}),
                            **({"angle_rad": g["angle"]} if "angle" in g else {})} for g in c["gates"]]}
