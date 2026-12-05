# lya_multifildelity_sims
Codes, configs and instructions to run low-resolution Nyx hydrodynamical simulations for a multi-fidelity Lyα P1D
emulator. These are low-resolution counterparts of the Lyssa 4096³ / 120 Mpc grid, plus a low-fidelity suite later.

## Pipeline
1. **2LPTic** (CPU, MPI): initial particles at z = 99 from a CLASS P(k) and T(k).
2. **`convert_ic_gadget_to_nyx.py`** (CPU, Python with pynbody): Gadget files → Nyx binary particle files.
3. **Nyx** (GPU): dark matter + gas hydrodynamics with heating/cooling in a UV background → plotfiles.
4. **plt → HDF5 converter** (CPU, MPI): plotfile → HDF5 (density, temperature, velocities).
5. **gimlet MW** (CPU, MPI): HDF5 → Lyα flux along x, y, z → P1D, mean flux, T0/γ.

## Start here
**[docs/TEST_RUN_64.md](docs/TEST_RUN_64.md)**: step-by-step test run (64³, 10 Mpc/h, Lyssa grid 2), about 15 minutes on
interactive nodes. It has the exact commands, expected outputs and checks.

## Repository contents
| Path | What |
|---|---|
| `64_10Mpch-1/ICs/params/2lpt_grid2_64_10Mpch.ini` | 2LPTic config for the test run |
| `64_10Mpch-1/Nyx/nyx_grid2_64_strang.ini` | Nyx config for the test run (Lyssa grid-2 physics) |
| `64_10Mpch-1/ICs/params/2lpt_cosmo_grid9_input.ini`, `64_10Mpch-1/Nyx/template_nyx_config.ini`, `64_10Mpch-1/UVB_rates/TREECOOL_middle` | Older files, kept for reference; not used by the test run |
| `docs/` | Instructions and documentation |

## Executables and inputs on NERSC (readable by the `desi` group)
| What | Path |
|---|---|
| 2LPTic | `/global/cfs/cdirs/desi/users/sindhu_s/codes/ini_conditions_Nyx/2LPT/src/2lpt` |
| IC converter | `/global/cfs/cdirs/desi/users/sindhu_s/codes/ini_conditions_Nyx/IC_conversion/convert_ic_gadget_to_nyx.py` |
| Python env for the IC converter (pynbody 2.0) | `/global/common/software/desi/users/sindhu_s/multifid_nyx` |
| Nyx (GPU build) | `/global/cfs/cdirs/desi/users/sindhu_s/codes/amrex/Nyx/Exec/LyA/Nyx3d.gnu.TPROF.MTMPI.OMP.CUDA.ex` |
| sundials (needed by Nyx at run time) | `/global/cfs/cdirs/nyx/nataraj2/sundials_shared/sundials/instdir/lib` |
| plt → HDF5 converter (rebuilt Dec 2026 for HDF5 1.14) | `/global/cfs/cdirs/desi/users/sindhu_s/codes_builds/plt2hdf5_hdf5-1.14/convert3d.gnu.x86-milan.PROF.MPI.ex` |
| gimlet MW | `/global/cfs/cdirs/desi/users/sindhu_s/codes/gimlet2_MW/apps/lya_all_axes_rhoT/lya_all_axes.ex` |
| UV background used by Lyssa (Nyx and gimlet) | `TREECOOL_ONO16_C000_T632`, next to the Nyx and gimlet executables |
| Lyssa CLASS files, 2LPT and Nyx configs per grid point | `/global/cfs/cdirs/desicollab/users/sindhu_s/codes/ini_conditions_Nyx/lyssa_grid/cosmo_grid<N>/` and `/global/cfs/cdirs/desi/users/sindhu_s/codes/amrex/Nyx/Exec/LyA/ini_configs/lyssa_low_fid/nyx_inputs/` |
