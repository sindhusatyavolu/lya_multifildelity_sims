# Test run: 64³, 10 Mpc/h, Lyssa cosmo_grid2, from initial conditions to P1D

This runs the whole pipeline on a small box in about 15 minutes, most of it waiting for interactive nodes.

Tested end to end on Perlmutter on 2026-12-05. It needs:
- membership of the NERSC `desi` group, which can read all the inputs and executables used below;
- a NERSC account to charge, written `desi` below.

Pipeline:

| Step | Code | Node | Input → output |
|---|---|---|---|
| 1 | 2LPTic | CPU | CLASS P(k), T(k) at z = 99 + glass → Gadget particle files |
| 2 | `convert_ic_gadget_to_nyx.py` | CPU | Gadget files → Nyx binary particle files |
| 3 | Nyx | GPU | particles → plotfiles (`pltNNNNN/`) at the requested z |
| 4 | plt → HDF5 converter | CPU | plotfile → one HDF5 file per snapshot |
| 5 | gimlet MW (`lya_all_axes_rhoT`) | CPU | HDF5 → P1D, mean flux, flux PDF, T0/γ fit |

The physics is Lyssa's grid-2 point: cosmology, seed 181170, z_i = 99, the `TREECOOL_ONO16_C000_T632` UV background,
`uvb_density_A = 1.375`, and Strang splitting. Only the box (10 Mpc/h) and the resolution (64³) differ from Lyssa.

## 0. Set up a run folder

The clone already contains the two configs, in `configs/test_64_10Mpch/`. The outputs go to a folder that you choose
(recommended: outside the clone, on scratch). Run this from the top folder of the clone:
```bash
export RUN=/path/to/an/empty/folder     # where all outputs go (~1 GB); any folder you can write to, scratch recommended
mkdir -p $RUN/ics $RUN/nyx/out $RUN/hdf5 $RUN/gimlet/run $RUN/gimlet/out
cp configs/test_64_10Mpch/2lpt_grid2_64_10Mpch.ini $RUN/ics/
cp configs/test_64_10Mpch/nyx_grid2_64_strang.ini $RUN/nyx/
sed -i "s|<RUN>|$RUN|g" $RUN/ics/*.ini $RUN/nyx/*.ini    # writes your folder into the configs
export CODES=/global/cfs/cdirs/desi/users/sindhu_s/codes   # shared executables (readable by the desi group)
```
`RUN` and `CODES` are used in all later steps. Both need `export`, so the `salloc` shells inherit them. In a new terminal, set them again.

## 1. Initial conditions with 2LPTic (CPU)

```bash
salloc -N 1 -C cpu -q interactive -A desi -t 00:30:00
cd $RUN/ics
srun -n 4 -c 2 $CODES/ini_conditions_Nyx/2LPT/src/2lpt 2lpt_grid2_64_10Mpch.ini > 2lpt.log 2>&1
```
- **Run time:** ~4 s.
- **Output:** `ics_grid2_64.dat.0` … `.dat.3`, 2 MB each.
- **Why 4 tasks and `-c 2`:**
  - 2LPTic is MPI only (no OpenMP) and writes one file per task.
  - The number of tasks must be ≤ Nmesh.
  - `-c 2` puts one task on each physical core.

  Any task count from 1 to 64 works at this size.
- **Check:** `grep Normfac 2lpt.log` should give `0.667275`. This is identical to the original Lyssa grid-2 run, which
  confirms the same P(k) normalization.

What the config sets (`2lpt_grid2_64_10Mpch.ini`):
- `Nmesh`/`Nsample` 64;
- `Box` 10000, in kpc/h (= 10 Mpc/h);
- the 64³ glass, with `GlassTileFac` 1;
- `Seed` 181170;
- `Redshift` 99;
- the grid-2 CLASS P(k) and T(k) files.

`Sigma8` is σ8 **at z = 99**, not today's value. `OmegaBaryon 0` means a single particle species; Nyx adds the gas in step 3.

## 2. Convert ICs to Nyx format (same CPU allocation)

The converter needs `pynbody`, which is **not** in NERSC's default python. Use the shared environment:
```bash
PY=/global/common/software/desi/users/sindhu_s/multifid_nyx/bin/python
srun -n 1 -c 2 $PY $CODES/ini_conditions_Nyx/IC_conversion/convert_ic_gadget_to_nyx.py \
     --from-2lpt $RUN/ics/ics_grid2_64.dat.{0,1,2,3} > convert.log 2>&1
```
- **Run time:** ~10 s.
- **Output:** `ics_grid2_64.dat.0_Nyx_IC.nyx.0` … `.nyx.3`, 3.6 MB each. The `.dat.0` in the name comes from the first
  input file, and all four outputs carry it.
- The converter is one Python process. For big boxes it can use several cores via `--ncpu`; `srun -n` must stay 1.
- **Check:**
  ```bash
  for f in $RUN/ics/*_Nyx_IC.nyx.*; do $PY $CODES/ini_conditions_Nyx/IC_conversion/convert_ic_gadget_to_nyx.py --read-only-nyx $f; done
  ```
  Each file should report "all files have the full number of particles required" and 65536 particles (total 64³ = 262144).
  Positions should span 0–14.82, i.e. **Mpc, not Mpc/h** (10/h with h = 0.6748).

Nyx reads several particle files through a "meta file" that lists them. Make it now:
```bash
ls $RUN/ics/*_Nyx_IC.nyx.* > $RUN/nyx/binarymetafile.txt
cat $RUN/nyx/binarymetafile.txt      # 4 absolute paths
exit                                 # leave the CPU allocation
```

## 3. Run Nyx (GPU)

```bash
salloc -N 1 -n 4 -c 32 --gpus-per-task=1 -C gpu -q interactive -A desi -t 00:30:00
export LD_LIBRARY_PATH=/global/cfs/cdirs/nyx/nataraj2/sundials_shared/sundials/instdir/lib:$LD_LIBRARY_PATH
cd $RUN/nyx
srun $CODES/amrex/Nyx/Exec/LyA/Nyx3d.gnu.TPROF.MTMPI.OMP.CUDA.ex nyx_grid2_64_strang.ini > nyx.log 2>&1
exit
```
- **Run time:** ~70–75 s, 364 steps from z = 99 to z = 2.
- **Output:**
  - 21 plotfiles in `out/` (`plt00268` … `plt00364`, z = 6.0 … 2.0 in steps of 0.2), ~34 MB each;
  - checkpoints `chk00000`, `chk00100`, … ;
  - total ~850 MB.
- **Why `-n 4 -c 32 --gpus-per-task=1`:**
  - a GPU node has 4 GPUs, so one MPI task per GPU;
  - the node's 128 hardware threads are split evenly over the 4 tasks.
- **Sundials:** use the `nataraj2` sundials install (Nyx team recommendation), not the older `/global/cfs/cdirs/nyx/sundials_shared`.
- **Check:**
  - `tail nyx.log` ends with `Run time = …` and `AMReX (…) finalized`;
  - `grep "STEP = " nyx.log | tail -1` shows step 364.
  - Each plotfile's redshift: `cat out/plt00332/comoving_a` gives a = 0.250002, i.e. z = 3.0; plt00364 is z = 2.0.

What to change in the Nyx config for another grid point or box (all other keys stay):
- `geometry.prob_hi`: box size in **Mpc** (= box in Mpc/h ÷ h);
- `amr.n_cell`: the grid, same as Nmesh;
- `nyx.comoving_OmM`, `nyx.comoving_OmB`, `nyx.comoving_h`;
- `nyx.uvb_density_A`: Lyssa's `A_UVB` for that grid point.

The 2LPT ini has `OmegaBaryon 0`, so take Ω_b from the Lyssa Nyx config of that grid point (ω_b = 0.02233 for all of them).

Keys kept as in Lyssa on purpose:
- `nyx.strang_split 1` / `nyx.sdc_split 0`. In our 64³ test, SDC gave a ~20% higher T0.
- `nyx.uvb_rates_file` = ONO16, the file all Lyssa runs used. The older README's `TREECOOL_middle` gives an earlier
  H I reionization.
- `nyx.uvb_density_B 0`.

`nyx.heat_cool_type 11` is the only option the current Nyx accepts. Lyssa used 3, which was removed from Nyx in 2020.

## 4. Convert plotfiles to HDF5 (CPU)

The converter is a rebuilt copy (Dec 2026). The old build needs HDF5 1.12, which NERSC has removed.

> **Shortcut: steps 4–5 in the same GPU allocation.** The converter and gimlet are CPU codes, but they also run on a GPU
> node's CPUs (tested 2026-12-05, identical T0/γ). This saves a second queue wait. Before step 4, inside the GPU
> allocation, run `export MPICH_GPU_SUPPORT_ENABLED=0`. Without it, both codes crash with
> `GPU_SUPPORT_ENABLED is requested, but GTL library is not linked`, because the GPU environment turns on GPU-aware MPI.
> Then run steps 4–5 as below, skipping their `salloc` line. At 1024³ a GPU node's 256 GB may be too little for gimlet;
> use CPU nodes there.
```bash
salloc -N 1 -C cpu -q interactive -A desi -t 00:30:00
module load PrgEnv-gnu cray-hdf5-parallel
cd $RUN/hdf5                         # the converter writes a profiling folder (bl_prof) into the current folder
CONV=/global/cfs/cdirs/desi/users/sindhu_s/codes_builds/plt2hdf5_hdf5-1.14/convert3d.gnu.x86-milan.PROF.MPI.ex
for p in plt00332 plt00364; do       # z = 3.0 and z = 2.0
  srun -n 4 -c 32 $CONV input_path=$RUN/nyx/out/$p output_path=$RUN/hdf5/$p.hdf5
done
```
- **Run time:** ~8 s per snapshot.
- **Output:** one ~9 MB HDF5 file per snapshot, format `nyx-lyaf`:
  - `native_fields/baryon_density`, in units of the mean;
  - `native_fields/temperature`, in K;
  - `native_fields/velocity_x/y/z`, in cm/s;
  - `domain/size`, in **Mpc/h**;
  - `universe/*` (cosmology, redshift).
- **Check:**
  ```bash
  module load python && python -c "import h5py; f=h5py.File('$RUN/hdf5/plt00332.hdf5'); print(f['domain'].attrs['size'], f['universe'].attrs['redshift'])"
  ```
  This should print `[10. 10. 10.]` and `2.99996`, i.e. z = 3 to within the time step. The file also has
  `dm_density` and `particle_v*`, because the config writes particle fields; gimlet does not use them.

## 5. gimlet MW: P1D and IGM statistics (same CPU allocation)

gimlet always reads its UV background from `../TREECOOL_ONO16_C000_T632`, relative to the folder it runs in; the path is
hardcoded. So run it from `$RUN/gimlet/run`, with the file linked one level up:
```bash
module load cray-fftw cray-hdf5-parallel
ln -sf $CODES/gimlet2_MW/apps/lya_all_axes_rhoT/TREECOOL_ONO16_C000_T632 $RUN/gimlet/TREECOOL_ONO16_C000_T632
cd $RUN/gimlet/run
GIM=$CODES/gimlet2_MW/apps/lya_all_axes_rhoT/lya_all_axes.ex
for p in plt00332 plt00364; do
  srun -n 4 -c 32 $GIM -d xyz $RUN/hdf5/$p.hdf5 ../out/$p
done
exit
```
- **Run time:** ~5–8 s per snapshot.
- **Output in `$RUN/gimlet/out/`:** 20 text files per snapshot. Per axis (x, y, z):
  - `<p>_model0_fbar_box_T0_box_gamma_box_<axis>_flux_ps1d.txt`: P1D, k in h/Mpc;
  - `..._flux_mean.txt`, `_flux_pdf.txt`, `_flux_pkmu*.txt`.

  Per snapshot:
  - `<p>T_rho_fit.txt`: T0 [K] and γ of the volume-weighted fit to the gas with −1 < log Δ < 1, T < 10⁵ K. The output
    prefix gets no `_` separator here.
  - `<p>T_rho_fit_mw.txt`: despite its name, the same volume-weighted values (gimlet bug). Ignore it.
- **Always pass `-d xyz`:** the default is z only.
- **Expected values:**

  | z | T0 [K] | γ | ⟨F⟩ |
  |---|---|---|---|
  | 3.0 | 14148 | 1.642 | ≈ 0.63 |
  | 2.0 | 13393 | 1.749 | ≈ 0.87 |

  These are for the Strang run, native, with no rescaling. Nyx on GPUs is not bit-for-bit reproducible: a repeat run gave
  the same T0/γ to all printed digits, with P1D differences ≤ 0.15%. The ICs (steps 1–2) are reproduced byte for byte.

Optional rescaling before computing the statistics. Each option accepts a comma-separated list, giving one set of outputs per value:
- `-f <mean flux>` rescales τ so that ⟨F⟩ matches. It is solved on the first axis and the same factor is reused for the others, by design.
- `-t <T0> -g <gamma>` rescales the temperature–density relation.
- Don't pass 0 to mean "keep the box value", because it sets T0 = 0. Leave the option out instead.

Example: `srun -n 4 -c 32 $GIM -d xyz -f 0.6556 -t 15443 -g 1.514 $RUN/hdf5/plt00332.hdf5 ../out/plt00332_resc`

## Notes
- **Resources and disk use** for this and larger runs: `docs/RUN_RESOURCES.md` (to be added).
- **Plots** of each stage: notebooks in `notebooks/` (to be added).
- **Config differences vs Lyssa** (numerics, keys missing in the current Nyx): to be summarised in `docs/`.
