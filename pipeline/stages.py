"""Bash scripts for the simulation stages, written by `lowres.py setup` into the run folder.

  1_ics.sh   2LPTic + conversion to Nyx format + check + meta file   (CPU or GPU node)
  2_nyx.sh   Nyx                                                    (GPU node)
  run_all.sh 1_ics.sh, 2_nyx.sh, then `lowres.py postprocess --run`, all inside ONE interactive GPU allocation
             (only when everything fits on 1 node; larger runs will use batch jobs with dependencies, not written yet)

The commands are the ones tested in docs/TEST_RUN_64.md. Each script stops at the first error (set -euo pipefail)
and checks its outputs at the end.
"""

# Known-good resources per n_cell (all from runs on Perlmutter). For any other n_cell, give a [resources] section in the
# run config with the same keys. Resources depend mainly on n_cell; the box size changes mostly the number of Nyx steps.
RESOURCES = {
    64: dict(ics_nodes=1, ics_tasks=4, nyx_nodes=1, pp_nodes=1, pp_ntasks=4, pp_cpus=32,
             source="64^3 test runs, Dec 2026 (docs/TEST_RUN_64.md)"),
    1024: dict(ics_nodes=8, ics_tasks=1024, nyx_nodes=8, pp_nodes=8, pp_ntasks=32, pp_cpus=32,
               source="1024^3/80 Mpc/h rseed run (Nyx job 39688727, 6.1 node-h); 2LPT and converter from the hiccups doc; "
                      "gimlet at 1024^3 never timed (pp_* = the converter's 8 nodes, to measure)"),
    4096: dict(ics_nodes=32, ics_tasks=4096, nyx_nodes=512, pp_nodes=64, pp_ntasks=256, pp_cpus=32,
               source="4096^3/80 Mpc/h rseed run (~4200 GPU node-h); 2LPT 67 node-h; converter 64 nodes (8 failed)"),
}
RESOURCE_KEYS = ("ics_nodes", "ics_tasks", "nyx_nodes", "pp_nodes", "pp_ntasks", "pp_cpus")


def resources(n, cfg):
    """Resources for this run: [resources] section of the run config if present, else the known-good table."""
    if cfg.has_section("resources"):
        sec = cfg["resources"]
        missing = [k for k in RESOURCE_KEYS if k not in sec]
        if missing:
            raise ValueError(f"[resources] is missing {missing}; needed: {', '.join(RESOURCE_KEYS)}")
        res = {k: sec.getint(k) for k in RESOURCE_KEYS}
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
    ntasks = res["ics_tasks"]
    header = ["#!/bin/bash", "set -euo pipefail", f"RUN={out}", 'cd "$RUN"']
    ics = header + [
        "# Stage 1: initial conditions. Run inside an allocation, e.g.",
        "#   salloc -N 1 -C cpu -q interactive -A desi -t 00:30:00   (or within the GPU allocation of run_all.sh)",
        "export MPICH_GPU_SUPPORT_ENABLED=0   # needed on GPU nodes (CPU-only MPI codes); harmless on CPU nodes",
        "cd ics",
        f"echo \"[1_ics] 2LPTic with {ntasks} MPI tasks  $(date)\"",
        f"srun -n {ntasks} -c 2 {site['twolpt']} {lpt_name} > 2lpt.log 2>&1",
        f"echo \"[1_ics] convert to Nyx format  $(date)\"",
        f"srun -n 1 -c 2 {site['python_ic']} {site['ic_converter']} --from-2lpt $(ls -v ics_grid*_{n}.dat.[0-9]*) > convert.log 2>&1",
        "echo \"[1_ics] check particle counts  $(date)\"",
        "nfiles=0; for f in *_Nyx_IC.nyx.*; do",
        f"  {site['python_ic']} {site['ic_converter']} --read-only-nyx \"$f\"; nfiles=$((nfiles+1))",
        "done > readcheck.log 2>&1",
        'nok=$(grep -c "all files have the full number of particles required" readcheck.log || true)',
        f'[ "$nfiles" -eq {ntasks} ] && [ "$nok" -eq {ntasks} ] || {{ echo "[1_ics] FAILED: $nfiles IC files, $nok passed the check (expected {ntasks}); see ics/readcheck.log"; exit 1; }}',
        "ls -v \"$RUN\"/ics/*_Nyx_IC.nyx.* > \"$RUN\"/nyx/binarymetafile.txt",
        f"echo \"[1_ics] OK: {ntasks} IC files, meta file nyx/binarymetafile.txt, Normfac: $(grep -o 'Normfac=[0-9.]*' 2lpt.log)  $(date)\"",
    ]
    nyx = header + [
        "# Stage 2: Nyx. Run inside a GPU allocation, e.g.",
        "#   salloc -N 1 -n 4 -c 32 --gpus-per-task=1 -C gpu -q interactive -A desi -t 01:00:00",
        '[ -s nyx/binarymetafile.txt ] || { echo "[2_nyx] FAILED: nyx/binarymetafile.txt missing; run 1_ics.sh first"; exit 1; }',
        f"export LD_LIBRARY_PATH={site['sundials']}:${{LD_LIBRARY_PATH:-}}",
    ] + NYX_ENV + [
        "cd nyx",
        "echo \"[2_nyx] Nyx  $(date)\"",
        f"srun --gpu-bind=map_gpu:0,1,2,3 {site['nyx']} {nyx_name} > nyx.log 2>&1",
        'grep -q "finalized" nyx.log || { echo "[2_nyx] FAILED: Nyx did not finish; see nyx/nyx.log"; exit 1; }',
        "echo \"[2_nyx] OK: $(grep 'STEP = ' nyx.log | tail -1 | cut -d' ' -f1-3), $(ls -d out/plt* | wc -l) plotfiles, $(grep 'Run time =' nyx.log)  $(date)\"",
    ]
    scripts = {f"{out}/1_ics.sh": ics, f"{out}/2_nyx.sh": nyx}
    if res["nyx_nodes"] == 1 and res["ics_nodes"] == 1:   # fits in one interactive GPU allocation
        scripts[f"{out}/run_all.sh"] = header + [
            "# All stages in ONE interactive GPU allocation:",
            "#   salloc -N 1 -n 4 -c 32 --gpus-per-task=1 -C gpu -q interactive -A desi -t 01:00:00",
            "#   bash run_all.sh 2>&1 | tee run_all.log",
            "bash 1_ics.sh",
            "bash 2_nyx.sh",
            "echo \"[3_postprocess] $(date)\"",
            "module load python",
            f"python {lowres_py} postprocess {run_config} --run",
            "echo \"[run_all] finished  $(date)\"",
        ]
    return {path: "\n".join(lines) + "\n" for path, lines in scripts.items()}
