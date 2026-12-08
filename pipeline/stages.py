"""Bash scripts for the simulation stages, written by `lowres.py setup` into the run folder.

  1_ics.sh          2LPTic + conversion to Nyx format + check + meta file   (CPU node(s), or the GPU node of run_all.sh)
  2_nyx.sh          Nyx                                                    (GPU node(s))
  3_postprocess.sh  `lowres.py postprocess --run`: plt -> HDF5 -> gimlet   (CPU node(s), or a GPU node)
  run_all.sh        1-3 inside ONE interactive GPU allocation (only when everything fits on 1 node)
  submit_chain.sh   1-3 as batch jobs linked with --dependency=afterok:  bash submit_chain.sh [debug|regular] [first_stage]

The commands are the ones tested in docs/TEST_RUN_64.md. Each script stops at the first error (set -euo pipefail)
and checks its outputs at the end.
"""
import os

# Known-good resources per n_cell (all from runs on Perlmutter). For any other n_cell, give a [resources] section in the
# run config with the same keys. Resources depend mainly on n_cell; the box size changes mostly the number of Nyx steps.
RESOURCES = {
    64: dict(ics_nodes=1, ics_tasks=4, conv_cpus=2, nyx_nodes=1, pp_nodes=1, pp_ntasks=4, pp_cpus=32,
             t_ics="00:15:00", t_nyx="00:15:00", t_pp="00:15:00",
             source="64^3 test runs, Dec 2026 (docs/TEST_RUN_64.md)"),
    1024: dict(ics_nodes=8, ics_tasks=1024, conv_cpus=256, nyx_nodes=8, pp_nodes=8, pp_ntasks=32, pp_cpus=32,
               t_ics="01:30:00", t_nyx="04:00:00", t_pp="06:00:00",
               source="1024^3/80 Mpc/h rseed run (Nyx job 39688727, 6.1 node-h); 2LPT and converter from the hiccups doc; "
                      "gimlet at 1024^3 never timed (pp_* = the converter's 8 nodes, to measure)"),
    4096: dict(ics_nodes=32, ics_tasks=4096, conv_cpus=256, nyx_nodes=512, pp_nodes=64, pp_ntasks=256, pp_cpus=32,
               t_ics="03:00:00", t_nyx="06:00:00", t_pp="06:00:00",
               source="4096^3/80 Mpc/h rseed run (~4200 GPU node-h); 2LPT 67 node-h; converter 64 nodes (8 failed)"),
}
RESOURCE_KEYS = ("ics_nodes", "ics_tasks", "conv_cpus", "nyx_nodes", "pp_nodes", "pp_ntasks", "pp_cpus",
                 "t_ics", "t_nyx", "t_pp")
TIME_KEYS = ("t_ics", "t_nyx", "t_pp")


def resources(n, cfg):
    """Resources for this run: [resources] section of the run config if present, else the known-good table."""
    if cfg.has_section("resources"):
        sec = cfg["resources"]
        missing = [k for k in RESOURCE_KEYS if k not in sec]
        if missing:
            raise ValueError(f"[resources] is missing {missing}; needed: {', '.join(RESOURCE_KEYS)}")
        res = {k: (sec[k] if k in TIME_KEYS else sec.getint(k)) for k in RESOURCE_KEYS}
        res["source"] = "[resources] section of the run config"
        return res
    if n not in RESOURCES:
        raise ValueError(f"no known-good resources for n_cell = {n} (known: {sorted(RESOURCES)}); add a [resources] "
                         f"section to the run config with: {', '.join(RESOURCE_KEYS)}")
    return dict(RESOURCES[n])


# Nyx environment from the Nyx team's job script, used by the successful 1024^3 and 4096^3 runs
NYX_ENV = [
    "export OMP_NUM_THREADS=8",
    "export OMP_PLACES=threads",
    "export OMP_PROC_BIND=true",
    'export SLURM_CPU_BIND="cores"',
    "export MPICH_MAX_THREAD_SAFETY=MULTIPLE   # avoids the AsyncOut 'requires MPI_THREAD_MULTIPLE' abort at many ranks",
]


def stage_scripts(out, n, site, lpt_name, nyx_name, lowres_py, run_config, res):
    nt, name = res["ics_tasks"], os.path.basename(out)
    header = ["#!/bin/bash", "set -euo pipefail", f"RUN={out}", 'cd "$RUN"']
    # Expected size of all Nyx IC files: 7 doubles (x, y, z, mass, vx, vy, vz) per particle + a 16-byte header per file
    ic_bytes = n**3 * 56 + 16 * nt
    ics = header + [
        "# Stage 1: initial conditions (CPU node(s); also works on a GPU node).",
        "export MPICH_GPU_SUPPORT_ENABLED=0   # needed on GPU nodes (CPU-only MPI codes); harmless on CPU nodes",
        "cd ics",
        f"echo \"[1_ics] 2LPTic with {nt} MPI tasks on {res['ics_nodes']} node(s)  $(date)\"",
        f"srun -N {res['ics_nodes']} -n {nt} -c 2 {site['twolpt']} {lpt_name} > 2lpt.log 2>&1",
        f"echo \"[1_ics] convert to Nyx format  $(date)\"",
        f"srun -N 1 -n 1 -c {res['conv_cpus']} {site['python_ic']} {site['ic_converter']} --from-2lpt $(ls -v ics_grid*_{n}.dat.[0-9]*) > convert.log 2>&1",
        "echo \"[1_ics] check  $(date)\"",
        "nfiles=$(ls *_Nyx_IC.nyx.* | wc -l)",
        "nbytes=$(stat -c %s *_Nyx_IC.nyx.* | awk '{s+=$1} END {print s}')",
        f"first=$(ls -v *_Nyx_IC.nyx.* | sed -n 1p); "   # not head -1: with many files ls gets SIGPIPE, fatal under pipefail
        f"{site['python_ic']} {site['ic_converter']} --read-only-nyx \"$first\" > readcheck.log 2>&1",
        f'[ "$nfiles" -eq {nt} ] && [ "$nbytes" -eq {ic_bytes} ] && grep -q "all files have the full number of particles required" readcheck.log || '
        f'{{ echo "[1_ics] FAILED: $nfiles IC files (expected {nt}), $nbytes bytes (expected {ic_bytes} = {n}^3 particles), or read check of $first failed (ics/readcheck.log)"; exit 1; }}',
        "ls -v \"$RUN\"/ics/*_Nyx_IC.nyx.* > \"$RUN\"/nyx/binarymetafile.txt",
        f"echo \"[1_ics] OK: {nt} IC files with {n}^3 particles, meta file nyx/binarymetafile.txt, $(grep -o 'Normfac=[0-9.]*' 2lpt.log)  $(date)\"",
    ]
    nyx = header + [
        "# Stage 2: Nyx (GPU node(s); 4 MPI tasks per node, 1 GPU each).",
        '[ -s nyx/binarymetafile.txt ] || { echo "[2_nyx] FAILED: nyx/binarymetafile.txt missing; run 1_ics.sh first"; exit 1; }',
        f"export LD_LIBRARY_PATH={site['sundials']}:${{LD_LIBRARY_PATH:-}}",
    ] + NYX_ENV + [
        "cd nyx",
        "echo \"[2_nyx] Nyx  $(date)\"",
        f"srun --gpu-bind=map_gpu:0,1,2,3 {site['nyx']} {nyx_name} > nyx.log 2>&1",
        'grep -q "finalized" nyx.log || { echo "[2_nyx] FAILED: Nyx did not finish; see nyx/nyx.log"; exit 1; }',
        "echo \"[2_nyx] OK: $(grep 'STEP = ' nyx.log | tail -1 | cut -d' ' -f1-3), $(ls -d out/plt* | wc -l) plotfiles, $(grep 'Run time =' nyx.log)  $(date)\"",
    ]
    post = header + [
        "# Stage 3: post-processing (plt -> HDF5 -> gimlet) for the [z=...] sections of the run config.",
        "echo \"[3_postprocess] $(date)\"",
        "module load python",
        f"python {lowres_py} postprocess {run_config} --run",
        "echo \"[3_postprocess] finished  $(date)\"",
    ]
    scripts = {f"{out}/1_ics.sh": ics, f"{out}/2_nyx.sh": nyx, f"{out}/3_postprocess.sh": post}
    if res["nyx_nodes"] == 1 and res["ics_nodes"] == 1 and res["pp_nodes"] == 1:   # fits in one interactive GPU allocation
        scripts[f"{out}/run_all.sh"] = header + [
            "# All stages in ONE interactive GPU allocation:",
            "#   salloc -N 1 -n 4 -c 32 --gpus-per-task=1 -C gpu -q interactive -A desi -t 01:00:00",
            "#   bash run_all.sh 2>&1 | tee run_all.log",
            "bash 1_ics.sh", "bash 2_nyx.sh", "bash 3_postprocess.sh",
            "echo \"[run_all] finished  $(date)\"",
        ]
    acct = site.get("account", "desi")
    scripts[f"{out}/submit_chain.sh"] = header + [
        "# Submit the stages as batch jobs; each starts only if the previous one succeeded (afterok).",
        "# Usage: bash submit_chain.sh [debug|regular] [first_stage]",
        "#   debug|regular  QOS (default regular; debug allows at most 30 min per job)",
        "#   first_stage    1, 2 or 3 (default 1): e.g. 2 to resubmit Nyx + post-processing when the ICs are already done",
        'QOS=${1:-regular}; FIRST=${2:-1}',
        'case "$FIRST" in 1|2|3) ;; *) echo "first_stage must be 1, 2 or 3"; exit 1;; esac',
        "mkdir -p logs",
        'dep=""; j1=-; j2=-; j3=-',
        f'if [ "$FIRST" -le 1 ]; then j1=$(sbatch --parsable -A {acct} -q $QOS -C cpu -N {res["ics_nodes"]} -t {res["t_ics"]} -J ics_{name} -o logs/1_ics_%j.out 1_ics.sh); dep="--dependency=afterok:$j1"; fi',
        f'if [ "$FIRST" -le 2 ]; then j2=$(sbatch --parsable $dep -A {acct} -q $QOS -C gpu -N {res["nyx_nodes"]} --ntasks-per-node=4 -c 32 '
        f'--gpus-per-task=1 -t {res["t_nyx"]} -J nyx_{name} -o logs/2_nyx_%j.out 2_nyx.sh); dep="--dependency=afterok:$j2"; fi',
        f'j3=$(sbatch --parsable $dep -A {acct} -q $QOS -C cpu -N {res["pp_nodes"]} -t {res["t_pp"]} -J pp_{name} -o logs/3_postprocess_%j.out 3_postprocess.sh)',
        'echo "submitted ($QOS, from stage $FIRST): 1_ics $j1 -> 2_nyx $j2 -> 3_postprocess $j3; logs in $RUN/logs/"',
        'echo "$(date) $QOS from_stage=$FIRST 1_ics=$j1 2_nyx=$j2 3_postprocess=$j3" >> logs/submitted.txt',
    ]
    return {path: "\n".join(lines) + "\n" for path, lines in scripts.items()}
