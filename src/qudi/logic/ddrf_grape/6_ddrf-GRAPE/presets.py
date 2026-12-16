"""
presets.py -- platforms, nuclear-spin registers and default settings.

Larmor coefficient gamma in kHz/mT with the NMR sign convention omega_L = -gamma_n B,
so that f(m_s) = omega_L + m_s A_par (as in Kuna et al. 2025).
"""

# Larmor coefficient (kHz per mT), NMR sign
ISOTOPES = {"13C": -10.7084, "29Si": 8.4655}
ISOTOPE_LABELS = {"13C": "¹³C", "29Si": "²⁹Si"}

# Electron gyromagnetic ratio (kHz per mT), used for the electron crosstalk estimate
GAMMA_E = 28024.95

PRESETS = {
    # NV centre with four 13C (illustrative couplings)
    "nv": {"B": 40.3, "ms": "0,-1", "N": 20, "sweetN": 2, "theta": 90, "resBranch": 1, "M": 2, "Omax": 2.5,
           "lr": 0.02, "iters": 120, "method": "lbfgs", "lam": 0, "dt": 50, "ampPct": 0, "detK": 0,
           "spins": [
               {"name": "C1", "iso": "13C", "Apar": 36.4, "Aperp": 26.6, "role": "target"},
               {"name": "C2", "iso": "13C", "Apar": -21.0, "Aperp": 43.0, "role": "bystander"},
               {"name": "C3", "iso": "13C", "Apar": 11.0, "Aperp": 59.0, "role": "bystander"},
               {"name": "C4", "iso": "13C", "Apar": -8.0, "Aperp": 22.0, "role": "bystander"}]},
    # NV centre with a bystander 1.1 kHz from the target
    "nvc": {"B": 40.3, "ms": "0,-1", "N": 20, "sweetN": 2, "theta": 90, "resBranch": 1, "M": 4, "Omax": 3,
            "lr": 0.03, "iters": 150, "method": "lbfgs", "lam": 0, "dt": 50, "ampPct": 3, "detK": 0,
            "spins": [
                {"name": "C1", "iso": "13C", "Apar": 36.4, "Aperp": 26.6, "role": "target"},
                {"name": "C6", "iso": "13C", "Apar": 35.5, "Aperp": 22.0, "role": "bystander"},
                {"name": "C2", "iso": "13C", "Apar": -21.0, "Aperp": 43.0, "role": "bystander"}]},
    # V2 centre in 4H-SiC, illustrative crowded 29Si spectrum
    "v2": {"B": 30, "ms": "0.5,-0.5", "N": 20, "sweetN": 2, "theta": 90, "resBranch": 1, "M": 4, "Omax": 3,
           "lr": 0.03, "iters": 150, "method": "lbfgs", "lam": 0, "dt": 50, "ampPct": 0, "detK": 0,
           "spins": [
               {"name": "Si1", "iso": "29Si", "Apar": -48.0, "Aperp": 20.0, "role": "target"},
               {"name": "Si2", "iso": "29Si", "Apar": 30.0, "Aperp": 35.0, "role": "bystander"},
               {"name": "Si3", "iso": "29Si", "Apar": -41.0, "Aperp": 12.0, "role": "bystander"},
               {"name": "C1", "iso": "13C", "Apar": -70.0, "Aperp": 40.0, "role": "bystander"}]},
    # Kuna et al., arXiv:2512.20281 (2025), Table I: B = 196.09 mT along c, DDRF with 2 tau ~ 40 us
    "kuna": {"B": 196.09, "ms": "-0.5,-1.5", "N": 20, "tauNear": 20, "theta": 90, "resBranch": 1, "M": 4,
             "Omax": 3, "lr": 0.03, "iters": 100, "method": "lbfgs", "lam": 0, "dt": 50, "ampPct": 0, "detK": 0,
             "spins": [
                 {"name": "Si1", "iso": "29Si", "Apar": -4811.8, "Aperp": 260, "role": "bystander"},
                 {"name": "Si2", "iso": "29Si", "Apar": 545.4, "Aperp": 63, "role": "bystander"},
                 {"name": "Si3", "iso": "29Si", "Apar": -162.85, "Aperp": 23, "role": "bystander"},
                 {"name": "Si4", "iso": "29Si", "Apar": -122.99, "Aperp": 21, "role": "bystander"},
                 {"name": "Si5", "iso": "29Si", "Apar": 25.874, "Aperp": 3, "role": "target"},
                 {"name": "Si6", "iso": "29Si", "Apar": 20.18, "Aperp": 52.6, "role": "bystander"},
                 {"name": "Si7", "iso": "29Si", "Apar": -11.15, "Aperp": 22, "role": "bystander"},
                 {"name": "Si8", "iso": "29Si", "Apar": -8.35, "Aperp": 9, "role": "bystander"},
                 {"name": "Si9", "iso": "29Si", "Apar": -25.31, "Aperp": 7, "role": "bystander"},
                 {"name": "Si10", "iso": "29Si", "Apar": 1.8, "Aperp": 25, "role": "bystander"},
                 {"name": "Si11", "iso": "29Si", "Apar": 8.56, "Aperp": 10, "role": "bystander"},
                 {"name": "Si12", "iso": "29Si", "Apar": -66.68, "Aperp": 42, "role": "bystander"},
                 {"name": "Si13", "iso": "29Si", "Apar": 12.0, "Aperp": 7, "role": "bystander"},
                 {"name": "Si14", "iso": "29Si", "Apar": 7.7, "Aperp": 18, "role": "bystander"},
                 {"name": "Si15", "iso": "29Si", "Apar": 5.06, "Aperp": 12, "role": "bystander"},
                 {"name": "Si17", "iso": "29Si", "Apar": 3.85, "Aperp": 10, "role": "bystander"},
                 {"name": "Si18", "iso": "29Si", "Apar": -8.61, "Aperp": 9, "role": "bystander"},
                 {"name": "Si19", "iso": "29Si", "Apar": 6.67, "Aperp": 8, "role": "bystander"},
                 {"name": "Si21", "iso": "29Si", "Apar": -4.14, "Aperp": 11, "role": "bystander"},
                 {"name": "Si22", "iso": "29Si", "Apar": -4.2, "Aperp": 12, "role": "bystander"},
                 {"name": "Si23", "iso": "29Si", "Apar": -8.07, "Aperp": 10, "role": "bystander"},
                 {"name": "Si24", "iso": "29Si", "Apar": 3.5, "Aperp": 11, "role": "bystander"},
                 {"name": "Si25", "iso": "29Si", "Apar": 12.52, "Aperp": 9, "role": "bystander"},
                 {"name": "Si26", "iso": "29Si", "Apar": -10.93, "Aperp": 11, "role": "bystander"},
                 {"name": "C1", "iso": "13C", "Apar": -21.73, "Aperp": 61, "role": "bystander"},
                 {"name": "C2", "iso": "13C", "Apar": -6.07, "Aperp": 47, "role": "bystander"},
                 {"name": "C3", "iso": "13C", "Apar": -3.9, "Aperp": 47, "role": "bystander"}]},
}

PRESET_NOTES = {
    "nv": "Couplings are illustrative, not fitted to a specific device. Edit them to match your register.",
    "nvc": "Illustrative couplings: a bystander 1.1 kHz from the target in the m<sub>s</sub> = −1 manifold.",
    "v2": "Illustrative couplings chosen to make a crowded, crossing spectrum.",
    "kuna": "All 27 spins of Table I in <a href=\"https://arxiv.org/abs/2512.20281\" target=\"_blank\" rel=\"noopener\">"
            "Kuna et al., arXiv:2512.20281</a> (25 localised plus Si21, Si22). B = 196.09 mT, qubit on "
            "m<sub>s</sub> = −½ / −³⁄₂, RF resonant in −³⁄₂. The τ scan is not run automatically for this many "
            "spins; press Scan τ.",
}
