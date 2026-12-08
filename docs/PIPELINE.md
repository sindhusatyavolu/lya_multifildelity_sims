# Pipeline: low-res counterparts of Lyssa runs

`pipeline/lowres.py` turns one short **run config** into a complete run: 2LPT and Nyx configs, bash scripts for the
stages, and the gimlet post-processing. It uses the commands tested in [TEST_RUN_64.md](TEST_RUN_64.md). Read that
first if you have not run the codes by hand.

```
run config (.ini) ──setup──▶ output folder: configs + 1_ics.sh, 2_nyx.sh, 3_postprocess.sh, submit_chain.sh (+ run_all.sh)
                                              │
                    bash submit_chain.sh ─────┘  3 batch jobs: ICs (CPU) → Nyx (GPU) → post-processing (CPU)
```

## Quick start
```
module load python
cd lya_multifildelity_sims
python pipeline/lowres.py setup run_configs/lyssa_lr_grid2_1024.ini --dry-run   # inspect: what is changed, from where
python pipeline/lowres.py setup run_configs/lyssa_lr_grid2_1024.ini             # write the output folder
bash $SCRATCH/lowres/lyssa_lr/grid2_1024_120Mpc/submit_chain.sh regular         # submit the 3 jobs
```
For a 64³ run, which fits on one node, you can run everything in one interactive GPU allocation instead:
`bash <output_dir>/run_all.sh` (setup prints the `salloc` line).

## The run config
One INI file per simulation (examples in `run_configs/`). Inline comments with `#` are allowed.

**`[run]`** (required)
| Key | Meaning |
|---|---|
| `lyssa_grid` | Lyssa grid point, 0–13 (inputs for 14–17 are not at NERSC yet). Grid 3 uses the `_dm` Nyx config (with a warning). |
| `n_cell` | particles and cells per dimension; a multiple of 64 (the glass file is 64³) |
| `box_mpc` | box size in **Mpc** (not Mpc/h); Lyssa = 120. Converted with this grid point's h. |
| `output_dir` | all outputs go here; `$SCRATCH` is expanded. Setup refuses to overwrite existing configs or scripts. |

**`[z=X]`** (one section per snapshot to post-process; X must be one of the template's plotfile redshifts:
5.4, 5.0, 4.6, 4.4, …, 2.4, 2.2)
- Native statistics (no rescaling) are always computed. Only `native = no` turns them off.
- Each `modelN = ...` line adds one rescaled output on top of native:
  - `F=0.65`: rescale the mean flux only;
  - `F=0.65 T0=14000 gamma=1.55`: also rescale the temperature-density relation (T0 and γ always together);
  - `lyssa_native`: the native F, T0, γ of this grid point's **high-res** run from the Lyssa archive (z = 2.2–5.4 only).
- A redshift or model listed twice, an unknown key, or out-of-range values stop the run with an error.

**`[resources]`** (optional for n_cell = 64, 1024, 4096; required otherwise): nodes, tasks and time limits per stage.
The keys are listed in the example configs; built-in values and their sources are in [RUN_RESOURCES.md](RUN_RESOURCES.md).

**`[site]`** (optional): paths of the inputs and executables. The defaults (shown commented out in the example configs)
are the NERSC paths. Change them only if the inputs move. `account = <NERSC project>` (default `desi`) sets the account the batch jobs are charged to.

## What `setup` does
Everything that is not in the run config comes from three places:
| Source | What it provides |
|---|---|
| Lyssa 2LPT ini of the grid point | cosmology (Ω_m, Ω_Λ, h), σ8 at z_i, n_s, seed, z_i = 99, CLASS P(k)/T(k) files |
| Lyssa Nyx config of the grid point | Ω_b, `uvb_density_A`, `uvb_density_B` |
| `pipeline/templates/nyx_lyssa_lr.ini` | all other Nyx settings: Strang splitting, ONO16 UVB, sundials tolerance 1e-6, plotfile redshifts 5.4–2.2 |

Where the configs come from:
- **2LPT:** the Lyssa ini of the grid point itself, copied line by line with only the keys below replaced. So the cosmology,
  σ8, n_s, the seed and z_i are exactly Lyssa's.
- **Nyx:** our template, not the Lyssa Nyx config. The Lyssa config no longer runs in current Nyx: `heat_cool_type 3` was
  removed in 2020, and `mg.bottom_solver` is now a string. The template comes from the 64³ config tested in TEST_RUN_64.md,
  which started from the repo's earlier Nyx template (`configs/reference/template_nyx_config.ini`), itself based on
  Nyx-team inputs. The physics and solver choices were then set to Lyssa's: Strang splitting, ONO16, `uvb_density_B = 0`, z_i = 99,
  `gravity.ml_tol 1e-10`. Key-by-key differences from Lyssa are listed in `CONFIG_VS_LYSSA.md` (hack-session log folder).
  The Lyssa Nyx config is read only for Ω_b and `uvb_density_A/B`, and to check Ω_m and h.
- **From the Nyx-team production configs** (`inputs_1024/4096_nyx_team_rseed`) we use the job environment in `2_nyx.sh`
  (OMP settings, `--gpu-bind`, `MPICH_MAX_THREAD_SAFETY`), sundials tolerance 1e-6, and (since 2026-12-07) their AMReX/GPU
  performance block: memory arenas, `async_out`, GPU streams, load-balancing keys, MLMG agglomeration, `max_grid_size 256`,
  `particles.nreaders`. These change speed and memory use, not physics (128³ test: T0 0.004%, P1D ≤ 0.23%, at the GPU
  run-to-run level). Not taken: SDC and `gravity.ml_tol/sl_tol 1e-8`.
- **Async output guard:** our AMReX (24.11) writes broken plotfile headers with `async_out = 1` when an MPI rank owns no box
  (fixed upstream, AMReX #5823). `setup` sets `async_out = 0` and prints a note when (n_cell/256)³ < 4 × Nyx GPU nodes,
  e.g. for 64³ or 128³ on one node. 1024³ on 8 nodes (64 boxes, 32 ranks) keeps it on.

Changed for the low-res run: Nmesh, Nsample, Box (Mpc/h), GlassTileFac = n_cell/64, output paths; Nyx `n_cell` and
`prob_hi`. Every changed key and its source are printed and written to `SUMMARY.txt`.

Checks before anything is written:
- the input files exist;
- n_cell is a multiple of 64;
- the Lyssa box is 120 Mpc;
- Ω_m and h agree between the Lyssa 2LPT and Nyx configs;
- Ω_b h² = 0.02233;
- z_i matches;
- the UVB file is ONO16.

## The output folder
| Path | What |
|---|---|
| `SUMMARY.txt` | changed keys with sources, resources and their source |
| `run_config.ini` | copy of the run config at setup time |
| `ics/` | 2LPT ini; 2LPT and converter outputs and logs |
| `nyx/` | Nyx config, `binarymetafile.txt` (IC file list), `nyx.log`; `nyx/out/` plotfiles and checkpoints |
| `hdf5/z<z>.hdf5` | plotfiles converted for gimlet (made once per redshift) |
| `gimlet/` | `postprocess_<time>.sh/.log`; outputs in `gimlet/out/` |
| `logs/` | batch job logs; `submitted.txt` lists every submission with its job IDs |

Stage scripts (each stops at the first error and checks its outputs at the end):
| Script | Runs | Final check |
|---|---|---|
| `1_ics.sh` | 2LPTic (MPI), conversion to Nyx format, meta file | file count, exact total size (n³ particles), read check of the first file |
| `2_nyx.sh` | Nyx with the Nyx team's environment (`OMP_NUM_THREADS=8`, `--gpu-bind`, …) | "finalized" in `nyx.log` |
| `3_postprocess.sh` | `lowres.py postprocess <run config> --run` | gimlet outputs for every requested model |
| `submit_chain.sh [debug\|regular] [first_stage]` | submits the stages as batch jobs linked with `--dependency=afterok` | — |
| `run_all.sh` | stages 1–3 in one interactive GPU allocation (only written when everything fits on 1 node) | — |

`first_stage` (1, 2 or 3) restarts the chain after a failure without redoing earlier stages; see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Post-processing
Stage 3 calls `lowres.py postprocess` with the run config given to `setup` (absolute path). You can also call it yourself:
```
python pipeline/lowres.py postprocess <run config> --dry-run     # plan: which snapshot, which models, what is already done
python pipeline/lowres.py postprocess <run config>               # write gimlet/postprocess_<time>.sh, run it yourself
python pipeline/lowres.py postprocess <run config> --run         # write and run it (inside an allocation)
```
- **Adding models later:** add `[z=...]` sections or `modelN` lines to the run config and rerun. Outputs that already
  exist are skipped, and HDF5 files are reused. The `[run]` section must not change after setup; this is checked against
  `run_config.ini`. Do not move or delete the run config after setup, since `3_postprocess.sh` points to it.
- **HDF5 reuse is checked.** An existing `hdf5/z<z>.hdf5` is reused only if it can be read and matches this run and
  snapshot: same redshift as the plotfile, grid n_cell³, box, h, Ω_m, and all 9 fields present with the right shape.
  Otherwise postprocess stops and asks you to delete the file, so a truncated file or one copied from another run is
  never used. Files made by `--run` are checked the same way at the end.
- gimlet always runs on all three axes (`-d xyz`), with one output file per axis. With `F`, gimlet solves one τ factor on the z
  axis and reuses it for x and y, so the 3-axis mean flux is close to F but not exact.

Output files in `gimlet/out/` (z = 3.0 as an example; one file per axis `x`, `y`, `z`):
| File | What |
|---|---|
| `z3.0_model0_fbar_box_T0_box_gamma_box_<axis>_flux_ps1d.txt` | native P1D |
| `z3.0_model0_fbar0.6949_T015442.9460_gamma1.5140_<axis>_flux_ps1d.txt` | rescaled model with F, T0, γ in the name (`T0` + value) |
| `..._flux_mean.txt`, `_flux_pdf.txt`, `_flux_pkmu*.txt` | mean flux, flux PDF, 3D flux power P(k, μ) |
| `z3.0T_rho_fit.txt`, `z3.0T_rho_fit_mw.txt` | native T0, γ fit. Both hold volume-weighted values (see QUESTIONS item 12). |

`model0`, `model1`, … in file names are gimlet's index within one call, not the `modelN` of the run config. Identify
a model by the F, T0, γ values in the name.

## Limitations (current version)
- Lyssa grid points 0–13 only. The front end for a general low-fidelity suite (free cosmology) comes later.
- The ICs reuse the Lyssa seed and the 64³ glass, tiled n_cell/64 times.
- λ_P (pressure smoothing) is not computed yet; this is planned as a new gimlet feature.
