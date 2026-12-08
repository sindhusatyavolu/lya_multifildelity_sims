# Physics summary: from initial conditions to the Lyα P1D

What the codes compute, which choices affect the results, and what post-processing can and cannot change. It describes the
current pipeline (Lyssa physics in current Nyx). The statements about the code were checked in the source; the file is given
in brackets.

## 1. Initial conditions (2LPTic, z = 99)
- **One particle species carrying the total matter**: 2LPTic runs with `OmegaBaryon 0`, so each particle has mass
  Ω_m ρ_crit V / N. A 64³ glass, tiled n/64 times per side, is displaced with second-order Lagrangian perturbation theory.
- **Linear P(k)**: the CLASS total-matter P(k) of the Lyssa grid point at z = 99, renormalized to the ini's `Sigma8`
  (σ8 at z = 99). Normfac in `ics/2lpt.log`.
- **Random phases**: each Fourier mode (i, j, k), in units of k_f = 2π/L, gets the same random amplitude and phase for any
  `Nmesh` (seed table, `2LPT/src/main.c`). The grid only sets the largest mode, k_max = π·Nsample/L. So a run with the same seed
  and box as Lyssa is **the same realization** on the scales it resolves (TEST_LOG step 18).
- **Open question**: 2LPTic multiplies the tabulated P(k) by k^(n_s−1) although the CLASS table already contains the tilt
  (`2LPT/src/power.c`, `PowerSpec()`). If confirmed, the simulated spectrum has n_s,eff = 2n_s − 1, in Lyssa as in our runs
  (TEST_LOG step 17, QUESTIONS item 15). Low-res/high-res pairs are unaffected; the nominal cosmology labels may not be.
- **Gas**: Nyx multiplies the particle mass by 1 − Ω_b/Ω_m and starts the gas with the particle density field times
  Ω_b/Ω_m and the same velocities (`init_santa_barbara`, `Source/Particle/NyxParticles.cpp`).

## 2. Nyx: gravity, hydrodynamics, heating and cooling (z = 99 → 2.2)
- **Dark matter**: N-body particles, mass deposited on the grid with cloud-in-cell; gravity from the Poisson equation solved
  with multigrid on the same grid (particle-mesh). Force resolution is the cell size.
- **Gas**: Eulerian finite-volume hydrodynamics on a fixed grid (no AMR here) in comoving coordinates, unsplit PPM
  (`ppm_type 1`), ideal monatomic gas (γ = 5/3), primordial composition X = 0.76, Y = 0.24 (`h_species`, `he_species`).
- **No star formation, feedback, metals or radiative transfer.** Dense gas stays in the box; this matters little for the
  Lyα forest, which is dominated by gas near the mean density.
- **Ionization and heating/cooling, per cell** (`Source/HeatCool/f_rhs.H`):
  - A spatially uniform, optically thin UV background: photoionization and photoheating rates vs redshift from a TREECOOL
    file. Lyssa and we use **ONO16** (`TREECOOL_ONO16_C000_T632`). Reionization is in these rates; the "flash" reionization
    options are off.
  - Ionization state: equilibrium of photoionization, collisional ionization and recombination for H, He, He⁺, solved for
    n_e at the cell's density and temperature (`iterate_ne_device`).
  - Cooling: recombination, collisional excitation and ionization, free-free, and Compton cooling off the CMB.
  - Heating: photoheating × **A·Δ^B** (`nyx.uvb_density_A`, `uvb_density_B`; Δ = ρ_b/ρ̄_b). Only the heating is scaled, not the
    photoionization rates. Lyssa varies the thermal history only through A (`A_UVB` in the archive, 0.32–1.61) with B = 0.
  - The ODE for the internal energy is integrated with SUNDIALS CVODE (`heat_cool_type 11`, tolerance 1e-6). Lyssa used the
    older Fortran VODE path (`heat_cool_type 3`), which was removed from Nyx in 2020: same rates, different integrator.
- **Coupling hydro and heating/cooling** (a numerical choice):
  - **Strang** splitting (`strang_split 1`): half a step of heating/cooling, the hydro step, another half step. Lyssa's choice
    and ours.
  - **SDC** (`sdc_split 1`): deferred-correction coupling, used by the Nyx-team GPU configs.
  - In current Nyx they give a **~21% different T0** (SDC hotter), identical before photoheating starts, the same at 64³ and
    128³ and with 4× smaller time steps: the two converge to different answers (TEST_LOG steps 14–16). Open question for the Nyx team.
- **Time step**: the smallest of the gas CFL step (`nyx.cfl` 0.5), the particle step (`particles.cfl` 0.5, velocity and
  acceleration), and the step in which the scale factor grows by 1% (`relative_max_change_a`). Small boxes are limited by the
  1% rule, large high-res boxes by particle velocities. T0, γ and ⟨F⟩ change by < 0.1% with 4× smaller steps (step 15).

## 3. The thermal state of the IGM
- Low-density gas follows a power law **T = T0·Δ^(γ−1)**. Photoheating during reionization raises T; afterwards adiabatic
  cooling (expansion) and photoheating compete, and denser gas is heated more, so γ grows towards ~1.6.
  He II reionization (z ≈ 3–4 in ONO16) heats the gas again: the T0 peak near z = 3, with a dip in γ.
- gimlet fits T0 and γ by least squares of log T on log Δ over all cells with −1 < log Δ < 1 and T < 10⁵ K
  (volume-weighted, `rhot_fit.cc`).
- **Pressure smoothing** (λ_P): gas pressure smooths the gas on scales set by the whole past thermal history, not by the
  current T0. It cuts off the 3D flux power and affects the small-scale P1D. It is a property of the simulation; no
  post-processing changes it.

## 4. From the snapshot to the flux (plt → HDF5 → gimlet)
1. The converter writes the gas density (in units of the mean), temperature and velocities (cm/s) on the grid; box in Mpc/h.
2. **n_HI** in each cell from ionization equilibrium at (ρ_b, T), with gimlet's own copy of the ONO16 rates
   (`apps/lya_all_axes_rhoT/eos.f90`; the file name is fixed in the code, so it must match the Nyx UVB file).
3. **Optical depth in redshift space** along one axis (`lib/spectrum.cc`): each cell's absorption is placed at its Hubble
   velocity plus its peculiar velocity along the axis, with a Gaussian thermal profile of width b = √(2k_BT/m_p),
   integrated over each pixel. One pixel per cell. No natural (Lorentzian) line width.
4. Flux **F = e^(−τ)**, flux contrast δ_F = F/⟨F⟩ − 1, and the **P1D** from the FFT of δ_F along each line of sight, averaged
   over all n² skewers of one axis. gimlet writes k in h/Mpc and P in Mpc/h; convert with H(z)/(1+z) to s/km and km/s.
   It does this for the x, y and z axes separately (`-d xyz`).

## 5. What post-processing can change (rescaling)
| Rescaling | What gimlet does | What it changes | What it does not change |
|---|---|---|---|
| mean flux `-f F` | τ → c·τ, with c found so that ⟨e^(−cτ)⟩ = F on the z axis (computed first); the same c for x and y | amplitude of the flux fluctuations (effectively the UVB photoionization rate) | gas density, temperature, velocities |
| T0, γ `-t -g` | every cell: T → T·(T0′/T0)·Δ^(γ′−γ), then n_HI and τ again | thermal broadening, and n_HI through the recombination rate (∝ T^−0.7) | gas density field, hence pressure smoothing; velocities |

- The T0/γ rescaling acts on all cells, shocked gas included, and keeps each cell's offset from the power law.
- **`lyssa_native`** rescales a low-res box to the high-res run's own ⟨F⟩, T0 and γ. What remains between the two is
  resolution, pressure smoothing (thermal history as resolved), and the numerical differences in §2.

## 6. Low-res vs high-res (multi-fidelity)
| | low-res (this pipeline) | high-res (Lyssa) |
|---|---|---|
| grid | 1024³ | 4096³ |
| box | 120 Mpc (= 81.0 Mpc/h for grid 2) | same |
| cell | 117 kpc (79 kpc/h for grid 2) | 29 kpc (20 kpc/h) |
| ICs | same seed and modes up to the low-res grid limit | — |
| physics | ONO16, A_UVB of the grid point, B = 0, Strang | same, but Fortran VODE in a pre-2020 Nyx |

- Same realization, same physics settings: the LR/HR difference is resolution (plus the integrator difference).
- The native T0 and γ differ between LR and HR (they depend on resolution). Rescaling both to the same IGM state removes that
  part; the rest is the correction the multi-fidelity emulator learns.

## 7. Open points for the discussion
1. Strang vs SDC: which one is right, and does Strang in current Nyx reproduce Lyssa's VODE runs? (QUESTIONS items 1–2)
2. The double tilt in 2LPTic and the archive's Δ*, n* (item 15).
3. λ_P: method of the archive, to be added to gimlet so that LR and HR are measured the same way.
4. Parameterization of the emulator: input A_UVB vs measured T0/γ, which differ between LR and HR at the same input.
