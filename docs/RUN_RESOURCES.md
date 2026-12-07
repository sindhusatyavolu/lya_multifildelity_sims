# Run resources: compute, time and storage

Perlmutter nodes: GPU node = 4 A100 GPUs, 64 cores, 256 GB; CPU node = 128 cores, 512 GB. Nyx runs on GPU nodes; 2LPT,
the IC converter, the plt→HDF5 converter and gimlet are CPU codes (they also run on a GPU node with
`MPICH_GPU_SUPPORT_ENABLED=0`).

## Built-in resources (`pipeline/stages.py`, `RESOURCES`)
Used by `lowres.py setup` when the run config has no `[resources]` section. For any other n_cell, give one.

| n_cell | 2LPT nodes / tasks | converter cpus | Nyx GPU nodes | post-proc. nodes / tasks / cpus | time limits ICs / Nyx / pp | source |
|---|---|---|---|---|---|---|
| 64 | 1 / 4 | 2 | 1 | 1 / 4 / 32 | 15 / 15 / 15 min | 64³ test runs (Dec 2026) |
| 1024 | 8 / 1024 | 256 | 8 | 8 / 32 / 32 | 1:30 / 4:00 / 6:00 | Nyx: 1024³/80 Mpc/h run 39688727; 2LPT, converter: earlier runs (hiccups doc); gimlet at 1024³ not yet timed |
| 4096 | 32 / 4096 | 256 | 512 | 64 / 256 / 32 | 3:00 / 6:00 / 6:00 | 4096³/80 Mpc/h run (Nyx ~4200 node-h over 3 jobs); 2LPT 67 node-h; converter 64 nodes |

- The 1024³ time limits are generous guesses: the gimlet time is unknown, and our Nyx settings (Strang splitting, sundials 1e-6)
  differ from the timed run (SDC, 1e-4). Tighten them once the first runs are done.
- 4096³ Nyx (8.2 h of steps) does not fit in one 6 h job: it needs restarts from checkpoints, which the pipeline does not do yet.

## Measured
### 64³ (all stages on 1 node)
| Run | ICs | Nyx (steps, run time) | post-processing | total |
|---|---|---|---|---|
| grid 2, 10 Mpc/h, batch chain (debug QOS; jobs 62781081/83/86) | 41 s | 354 steps, 62 s (job 78 s) | 82 s (z = 3.0, 2.2, 4.0) | ~3.5 min |
| grid 7, 15 Mpc, `run_all.sh` on 1 GPU node | 2 min 8 s | 364 steps, 76 s | 56 s | 4.5 min |

### 1024³, 120 Mpc (Lyssa-LR grids 2 and 10, Dec 2026)
| Stage | Resources | grid 2 | grid 10 | job IDs |
|---|---|---|---|---|
| 2LPT | 8 CPU nodes, 1024 tasks | 4.2 min | 4.6 min | 62781690 / 62781722 |
| IC converter | 1 CPU node, 1 process (256 cpus for memory) | 14.6 min | 20.6 min | same jobs |
| IC check + meta file | login node, by hand | < 1 min | < 1 min | (see TROUBLESHOOTING.md) |
| Nyx | 8 GPU nodes | *queued* | *queued* | 62817581 / 62817583 |
| post-processing (z = 3.0, 2.6, 2.2) | 8 CPU nodes | *pending* | *pending* | 62817582 / 62817584 |

The IC jobs show as FAILED in `sacct` because of a bug in the final check (fixed, see TROUBLESHOOTING.md). The times above
are from the job logs. Stage 1 costs ~0.2 node-h for 2LPT plus ~0.3 node-h for the converter. The converter is serial:
on 8 nodes the other 7 sit idle for 15–20 min (2.0–2.7 node-h wasted). Splitting it into its own 1-node job would avoid that.

Expected for Nyx: the 1024³/80 Mpc/h run took 522 steps, 2747 s on 8 GPU nodes (6.1 node-h). Our boxes are 81.0 (grid 2) and
78.7 (grid 10) Mpc/h, so expect a similar number of steps.

## Storage
Measured at 64³ and scaled by (n/64)³ = 4096 for 1024³ (all fields and particles scale with n³).

| Item | 64³ (measured) | 1024³ (estimate) | count per run | 1024³ per run |
|---|---|---|---|---|
| Nyx IC files | 15 MB | measured: 60.1 GB (= n³·56 B + 16 B per file) | 1 set | 60 GB |
| plotfile (gas fields + DM particles) | 34.6 MB | 142 GB | 15 (z = 5.4–2.2) | 2.1 TB |
| checkpoint (every 100 steps, all kept) | 32.5 MB | 133 GB | ~7 (steps 0, 100, …, final) | 0.9 TB |
| HDF5 for gimlet | 9.1 MB per z | 37 GB per z | 3 z | 0.11 TB |
| 2LPT Gadget files | 23 MB | measured: 94.5 GB | 1 set | 94 GB |
| gimlet outputs | ~1.4 MB | small | | < 1 GB |
| **total** | ~0.9 GB | | | **~3.3 TB** |

- Two 1024³ runs ≈ 6.5 TB. Scratch quota is 20 TiB.
- After a run is checked, the intermediate checkpoints can go (keep the last one for restarts). The 2LPT Gadget files can
  also go once the Nyx IC files are checked, which together saves ~0.9 TB per run.
- A 4096³ run is 64× larger: ~140 TB of plotfiles alone. Plan the outputs (fewer plotfiles, no particles, HPSS) before running one.
