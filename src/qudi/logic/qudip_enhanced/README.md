# qutip_enhanced

## General central-spin Hamiltonian

`SpinHam` in `nv_hamilton.py` models a central spin and an optional nuclear
spin. Frequencies are in MHz and magnetic fields are in Tesla. Set
`electron_spin` to the central spin quantum number (`1` for NV, `3/2` for V2,
or `1/2` for SiV). `electron_levels` selects actual `m_s` projections, so
half-integer values are supported; `nuclear_levels` selects basis indices in
descending `m_I` order.

The ZFS parameter `D` defaults to 2870 MHz for spin 1, 35 MHz for spin 3/2,
and zero for spin 1/2. Pass `D` to override or track another value. Nuclear
species may be specified as `n14`/`14n`, `n15`/`15n`, `Si1`, or `None`.
Hyperfine tensors use measured MHz values with diagonal entries ordered
`[A_perp, A_perp, A_parallel]`; the `Si1` defaults are 4.25 and -4.8118 MHz,
respectively. These values can be overridden with the `hf_perp_n` and
`hf_para_n` dictionaries.

```python
ham = SpinHam(
    magnet_field={'z': 0.5, 'y': 0.0001},
    electron_spin=1.5,
    electron_levels=[1.5, 0.5],
    n_type='Si1',
    nuclear_levels=[0, 1],
    D=35,
)
evals, evecs = ham.h_nv.eigenstates()
```
