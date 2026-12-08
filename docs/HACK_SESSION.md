# Hack session: low-res Lyssa counterparts for a multi-fidelity P1D emulator

Goal of the session: everyone runs a small Nyx box from initial conditions to P1D with the pipeline, looks at the
outputs, and we decide the next steps for the low-resolution suite (see "Discussion" below).

## Before the session (~15 min, please do this beforehand)
You need a NERSC account in the `desi` group (`groups | grep -w desi`). All executables and inputs are read from shared
folders; nothing needs to be compiled.

1. **Get the code**
   ```bash
   git clone https://github.com/sindhusatyavolu/lya_multifildelity_sims.git
   cd lya_multifildelity_sims
   ```
2. **Check access** (prints `cannot read <path>` for each missing permission, then `check finished`):
   ```bash
   for p in /global/cfs/cdirs/desi/users/sindhu_s/codes/amrex/Nyx/Exec/LyA/Nyx3d.gnu.TPROF.MTMPI.OMP.CUDA.ex \
            /global/cfs/cdirs/desi/users/sindhu_s/codes/ini_conditions_Nyx/2LPT/src/2lpt \
            /global/cfs/cdirs/desi/users/sindhu_s/codes_builds/plt2hdf5_hdf5-1.14/convert3d.gnu.x86-milan.PROF.MPI.ex \
            /global/cfs/cdirs/desi/users/sindhu_s/codes/gimlet2_MW/apps/lya_all_axes_rhoT/lya_all_axes.ex \
            /global/common/software/desi/users/sindhu_s/multifid_nyx/bin/python \
            /global/cfs/cdirs/desicollab/users/sindhu_s/codes/ini_conditions_Nyx/lyssa_grid/cosmo_grid2/ ; do
     [ -r $p ] || echo "cannot read $p"; done; echo "check finished"
   ```
3. **Optional, but it saves time on the day: run one 64³ box** (~5 min of compute in the debug queue):
   ```bash
   module load python
   python pipeline/lowres.py setup run_configs/grid2_64_10Mpch.ini      # writes $SCRATCH/lowres/grid2_64_10Mpch
   bash $SCRATCH/lowres/grid2_64_10Mpch/submit_chain.sh debug           # 3 jobs: ICs -> Nyx -> post-processing
   ```
   When the jobs are done (`squeue --me` is empty), `ls $SCRATCH/lowres/grid2_64_10Mpch/gimlet/out` lists the P1D files.
   If `setup` stops with "... exists; refusing to overwrite", that folder is from an earlier run: change `output_dir`
   in the config to a new folder and use that path in the `bash` line. If a job fails, see
   [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Hands-on
**A. Run your own box.** Each person takes a different Lyssa grid point (0–13), so that together we cover the grid.
Copy an example config, change `lyssa_grid` and `output_dir`, and run it. A 64³ box takes ~5 min on one GPU node:
```bash
cp run_configs/grid7_64_15Mpc.ini run_configs/my_grid<N>_64.ini     # edit lyssa_grid and output_dir
python pipeline/lowres.py setup run_configs/my_grid<N>_64.ini --dry-run   # see what is changed and from where
python pipeline/lowres.py setup run_configs/my_grid<N>_64.ini
salloc -N 1 -n 4 -c 32 --gpus-per-task=1 -C gpu -q interactive -A desi -t 00:30:00
bash <output_dir>/run_all.sh                                          # all 3 stages in this allocation
```
Keep `n_cell = 64` (a multiple of 64 is required; 128³ needs a `[resources]` section, see [PIPELINE.md](PIPELINE.md)).
`run_all.sh` runs all three stages on one GPU node, which is fine at 64³ (one queue wait). Larger runs use
`submit_chain.sh` instead, which puts 2LPTic and the post-processing on CPU nodes and only Nyx on GPU nodes.

**B. Look at the outputs** with the notebooks in `notebooks/`: initial conditions, a Nyx snapshot (density, temperature,
the T–ρ relation), and the gimlet P1D.

**C. Post-process with other IGM models.** Add lines to a `[z=...]` section of your run config and rerun only the
post-processing. Existing outputs are skipped:
```
[z=3.0]
model1 = lyssa_native                      # F, T0, gamma of this grid point's high-res Lyssa run
model2 = F=0.65                            # mean flux only
model3 = F=0.65 T0=14000 gamma=1.55        # mean flux and the temperature-density relation
```
```bash
python pipeline/lowres.py postprocess run_configs/my_grid<N>_64.ini --dry-run
python pipeline/lowres.py postprocess run_configs/my_grid<N>_64.ini --run     # inside an allocation
```

Docs: [PHYSICS.md](PHYSICS.md) (what the codes compute, what rescaling can change), [PIPELINE.md](PIPELINE.md) (run config, what setup does, outputs), [TEST_RUN_64.md](TEST_RUN_64.md) (each code
run by hand, with explanations), [RUN_RESOURCES.md](RUN_RESOURCES.md) (nodes, times, storage),
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Status (2026-12-07)
- **Pipeline:** tested end to end at 64³ and 128³ (batch chain and interactive). It reproduces Lyssa's ICs exactly
  (same P(k) normalization and seed); only box and resolution differ.
- **First production runs:** Lyssa grids 2 and 10 at 1024³ / 120 Mpc. ICs are done; Nyx is in the queue.
- **Findings so far:**
  - *Splitting matters.* Lyssa used Strang splitting with a heating/cooling solver that is no longer in Nyx. In current Nyx,
    SDC splitting gives a ~20% higher T0 than Strang at z = 3 (64³ and 128³), also at fixed box and resolution.
    We use Strang (Lyssa's choice). Both are converged in the time step (4× smaller steps change T0 by < 0.5%), and the
    gap stays at 21%: the two code paths converge to different answers. Open question for the Nyx team.
  - *Time step.* Small boxes take steps limited by the 1%-per-step change in the scale factor; large, high-res boxes
    are limited by particle velocities and take more steps. This does not matter for T0, γ, ⟨F⟩ (Strang: < 0.1%).
  - *AMReX async output* writes broken plotfile headers when an MPI rank owns no box (fixed upstream). `setup` turns
    async output off in that case. Production runs (more boxes than ranks) are not affected.

## Discussion
1. Design of the low-resolution suite: parameter space, number of points, box and resolution, nesting with the 14 Lyssa
   high-res points.
2. Strang vs SDC and the time step: which to use for the low-res suite, and how the LF→HF correction absorbs it.
3. The multi-fidelity emulator: an extension of LaCE or a new package.
4. λ_P (pressure smoothing): method (Kulkarni+15) and adding it to gimlet, consistent with the Lyssa archive.
5. Missing inputs: ICs for Lyssa grids 14–17 and the fiducial; the gimlet recipe used for the archive.
6. Code versions: tagging Nyx, AMReX, gimlet and the converter for reproducibility.
