"""Post-processing of a low-res run: plotfile -> HDF5 -> gimlet MW, driven by the [z=...] sections of the run config.

Called as `python lowres.py postprocess <run_config.ini> [--dry-run | --run]`.

Each [z=...] section lists what gimlet computes for that snapshot:
    [z=3.0]
    model1 = F=0.6556  T0=15443  gamma=1.514     # rescale mean flux, T0 and gamma
    model2 = F=0.70                              # rescale mean flux only
    model3 = lyssa_native                        # = F, T0, gamma of this Lyssa grid point at this z (HR archive)

Native statistics (no rescaling) are always computed in addition to the models; `native = no` turns them off.

The script is written to <output_dir>/gimlet/postprocess_<time>.sh and is plain bash: it can be read, and run by hand
inside a CPU (or GPU) allocation. Models whose outputs already exist are skipped, so adding a line and rerunning only
computes the new one. HDF5 files are made once per redshift and reused.
"""
import configparser
import datetime
import glob
import os
import re
import subprocess

from lowres import SetupError, check, load_config, output_dir, read_nyx  # noqa: F401 (SetupError used by lowres.main)

MODEL_KEYS = ("F", "T0", "gamma")


# ---------------------------------------------------------------- parsing the [z=...] sections
def parse_model(text, grid, z, site):
    """'F=0.6556 T0=15443 gamma=1.514' or 'lyssa_native' -> dict with some of F, T0, gamma."""
    text = text.strip()
    if text == "lyssa_native":
        return lyssa_native(grid, z, site)
    model = {}
    text = re.sub(r"\s*=\s*", "=", text)          # allow spaces around '=', e.g. 'F = 0.5'
    for token in text.split():
        check("=" in token, f"z={z}: cannot read '{token}' in '{text}'; use e.g. F=0.66 T0=15000 gamma=1.5")
        key, value = token.split("=", 1)
        check(key in MODEL_KEYS, f"z={z}: unknown parameter '{key}'; allowed: {', '.join(MODEL_KEYS)}, or lyssa_native")
        model[key] = float(value)
    check(model, f"z={z}: empty model")
    check(("T0" in model) == ("gamma" in model), f"z={z}: give T0 and gamma together (gimlet needs both): '{text}'")
    check(model.get("T0", 1) > 0 and model.get("gamma", 1) > 0 and 0 < model.get("F", 0.5) < 1,
          f"z={z}: values out of range in '{text}' (0 < F < 1, T0 > 0, gamma > 0)")
    return model


def lyssa_native(grid, z, site):
    """Native F, T0, gamma of Lyssa grid point `grid` at redshift z, from the archive (HR, 4096^3)."""
    import h5py
    with h5py.File(site["lyssa_archive"], "r") as f:
        sim = f[f"cosmo_grid_{grid}"]
        key = f"redshift_{z:.1f}"
        check(key in sim, f"lyssa_native: no z = {z} for cosmo_grid_{grid} in the archive; available: "
              + ", ".join(k.split("_")[1] for k in sim))
        a = sim[key]["native_parameters"].attrs
        return {"F": float(a["Fbar"]), "T0": float(a["T_0"]), "gamma": float(a["gamma"]), "from": "lyssa_native"}


def read_sections(cfg, grid, site):
    """Returns [(z, native, [models])] sorted by decreasing z."""
    out = []
    for name in cfg.sections():
        if not name.startswith("z="):
            continue
        z = float(name[2:])
        check(abs(z - round(z, 1)) < 1e-9, f"[{name}]: use one decimal, e.g. [z=3.0]")
        sec = cfg[name]
        check(all(abs(z - zz) > 1e-9 for zz, _, _ in out), f"[{name}]: redshift {z} appears in two sections")
        native = sec.getboolean("native", fallback=True)
        models = [parse_model(v, grid, z, site) for k, v in sec.items() if k.startswith("model")]
        for i, m in enumerate(models):
            check(m not in models[:i], f"[{name}]: the same model is listed twice ({describe(m)})")
        unknown = [k for k in sec if k != "native" and not k.startswith("model")]
        check(not unknown, f"[{name}]: unknown keys {unknown}; use native = yes/no and model1, model2, ...")
        out.append((z, native, models))
    check(out, "no [z=...] sections in the run config: nothing to post-process")
    return sorted(out, reverse=True)


# ---------------------------------------------------------------- finding files
def find_plotfile(nyx_out, z):
    """The plotfile whose redshift (from its comoving_a file) is z, within 0.01."""
    for plt in sorted(glob.glob(os.path.join(nyx_out, "plt*"))):
        a_file = os.path.join(plt, "comoving_a")
        if os.path.isfile(a_file):
            z_plt = 1 / float(open(a_file).read().split()[0]) - 1
            if abs(z_plt - z) < 0.01:
                return plt
    return None


HDF5_FIELDS = ("baryon_density", "dm_density", "temperature", "velocity_x", "velocity_y", "velocity_z",
               "particle_vx", "particle_vy", "particle_vz")


def run_parameters(out):
    """n_cell, box (Mpc/h), h, Omega_m of this run, from the Nyx config that setup wrote."""
    cfgs = glob.glob(os.path.join(out, "nyx", "nyx_grid*.ini"))
    check(len(cfgs) == 1, f"expected one nyx_grid*.ini in {out}/nyx, found {len(cfgs)}")
    nyx = read_nyx(cfgs[0])
    h = float(nyx["nyx.comoving_h"])
    return {"n": int(nyx["amr.n_cell"].split()[0]), "box_mpch": float(nyx["geometry.prob_hi"].split()[0]) * h,
            "h": h, "omega_m": float(nyx["nyx.comoving_OmM"])}


def hdf5_problem(path, z_plt, par):
    """None if the HDF5 file is complete and belongs to this run and snapshot, else a description of the problem."""
    import h5py
    try:
        with h5py.File(path, "r") as f:
            u, d = f["universe"].attrs, f["domain"].attrs
            if abs(float(u["redshift"]) - z_plt) > 1e-4:
                return f"redshift {float(u['redshift']):.5f}, but the plotfile has z = {z_plt:.5f}"
            if list(d["shape"]) != [par["n"]] * 3:
                return f"grid {list(d['shape'])}, but this run is {par['n']}^3"
            if abs(float(d["size"][0]) / par["box_mpch"] - 1) > 1e-6:
                return f"box {float(d['size'][0]):g} Mpc/h, but this run has {par['box_mpch']:g} Mpc/h"
            if abs(float(u["hubble"]) / par["h"] - 1) > 1e-6 or abs(float(u["omega_m"]) / par["omega_m"] - 1) > 1e-6:
                return f"cosmology (h = {float(u['hubble'])}, Omega_m = {float(u['omega_m'])}) differs from this run's Nyx config"
            for name in HDF5_FIELDS:
                ds = f.get(f"native_fields/{name}")
                if ds is None or ds.shape != (par["n"],) * 3:
                    return f"field native_fields/{name} missing or with the wrong shape"
    except (OSError, KeyError) as e:   # truncated file (crashed conversion) or wrong format
        return f"cannot be read as a converter output ({e})"
    return None


def plotfile_z(plt):
    return 1 / float(open(os.path.join(plt, "comoving_a")).read().split()[0]) - 1


def output_pattern(prefix, model):
    """Glob pattern of gimlet's z-axis P1D file for one model (format strings as in lya_all_axes.cc)."""
    f = f"fbar{model['F']:.4f}" if "F" in model else "fbar_box"
    t = f"T0{model['T0']:.4f}_gamma{model['gamma']:.4f}" if "T0" in model else "T0_box_gamma_box"
    return f"{prefix}_model*_{f}_{t}_z_flux_ps1d.txt"


def describe(model):
    if not model:
        return "native"
    text = "  ".join(f"{k}={model[k]:g}" for k in MODEL_KEYS if k in model)
    return text + ("  (lyssa_native)" if model.get("from") == "lyssa_native" else "")


# ---------------------------------------------------------------- main
def postprocess(run_config_path, dry_run, run_now):
    cfg, site, run = load_config(run_config_path)
    out = output_dir(run)
    grid = run.getint("lyssa_grid")

    # The [run] section must still describe the simulation that was set up.
    saved_path = os.path.join(out, "run_config.ini")
    check(os.path.isfile(saved_path), f"{saved_path} not found: run `lowres.py setup` (and the simulation) first")
    saved = configparser.ConfigParser(inline_comment_prefixes=("#",))
    saved.read(saved_path)
    check(dict(saved["run"]) == dict(run),
          f"the [run] section differs from the one used for this simulation ({saved_path}); "
          "do not edit [run] after setup (make a new run instead)")

    sections = read_sections(cfg, grid, site)
    import stages
    try:
        res = stages.resources(cfg.getint("run", "n_cell"), cfg)
    except ValueError as e:
        raise SetupError(str(e)) from None
    ntasks, cpus = res["pp_ntasks"], res["pp_cpus"]
    par = run_parameters(out)

    lines = ["#!/bin/bash", f"# Written by lowres.py postprocess from {os.path.abspath(run_config_path)}",
             f"# Run inside a Slurm allocation, e.g.: salloc -N 1 -C cpu -q interactive -A desi -t 00:30:00", "set -e",
             "export MPICH_GPU_SUPPORT_ENABLED=0   # needed on GPU nodes; harmless on CPU nodes",
             "module load PrgEnv-gnu cray-hdf5-parallel cray-fftw",
             f"ln -sf {os.path.join(os.path.dirname(site['gimlet']), 'TREECOOL_ONO16_C000_T632')} {out}/gimlet/TREECOOL_ONO16_C000_T632",
             "  # gimlet reads ../TREECOOL_ONO16_C000_T632 relative to its run folder (hardcoded)"]
    plan, n_calls = [], 0
    for z, native, models in sections:
        tag = f"z{z:.1f}"
        plt = find_plotfile(os.path.join(out, "nyx", "out"), z)
        check(plt, f"no plotfile at z = {z} in {out}/nyx/out (has Nyx finished? is z in nyx.plot_z_values?)")
        hdf5 = os.path.join(out, "hdf5", f"{tag}.hdf5")
        if os.path.exists(hdf5):   # reused only if it is complete and made from this run's plotfile at this z
            problem = hdf5_problem(hdf5, plotfile_z(plt), par)
            check(problem is None, f"{hdf5}: {problem}. Delete it (rm {hdf5}) and rerun postprocess to remake it.")
        prefix = os.path.join(out, "gimlet", "out", tag)
        plan.append(f"z = {z}: {os.path.basename(plt)} -> hdf5/{tag}.hdf5 ({'exists' if os.path.exists(hdf5) else 'to make'})")

        # group models by kind: gimlet runs one call per kind, with comma-separated lists
        todo = {"native": [], "F": [], "F,T0,gamma": [], "T0,gamma": []}
        for m in ([{}] if native else []) + models:
            kind = ",".join(k for k in MODEL_KEYS if k in m) or "native"
            done = glob.glob(output_pattern(prefix, m))
            plan.append(f"    {describe(m):55s} {'done, skipped' if done else 'to run'}")
            if not done and m not in todo[kind]:
                todo[kind].append(m)
        calls = []
        for kind, ms in todo.items():
            if not ms:
                continue
            opts = "" if kind == "native" else " ".join(
                f"-{'f' if k == 'F' else 't' if k == 'T0' else 'g'} {','.join(f'{m[k]:.10g}' for m in ms)}" for k in kind.split(","))
            calls.append(f"srun -n {ntasks} -c {cpus} {site['gimlet']} -d xyz {opts} {hdf5} ../out/{tag}".replace("  ", " "))
        if not calls:
            continue
        lines += ["", f"# ---- z = {z}"]
        if not os.path.exists(hdf5):
            lines += [f"cd {out}/hdf5   # the converter writes a profiling folder (bl_prof) here",
                      f"srun -n {ntasks} -c {cpus} {site['converter']} input_path={plt} output_path={hdf5}"]
        lines += [f"cd {out}/gimlet/run"] + calls
        n_calls += len(calls)
    lines += ["", 'echo "postprocess finished"']

    print(f"Post-processing plan for {out} ({ntasks} tasks x {cpus} cpus per srun):")
    print("\n".join(plan))
    if n_calls == 0:
        print("Nothing to do: all outputs exist.")
        return
    if dry_run:
        print(f"\nDry run: {n_calls} gimlet call(s) would be written; nothing written.")
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    script = os.path.join(out, "gimlet", f"postprocess_{stamp}.sh")
    with open(script, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(script, 0o750)
    print(f"\nWrote {script} ({n_calls} gimlet call(s)).")
    if not run_now:
        print(f"Run it inside an allocation:  bash {script} > {script[:-3]}.log 2>&1")
        return
    check("SLURM_JOB_ID" in os.environ, "--run needs a Slurm allocation (salloc first), because the script uses srun")
    log = script[:-3] + ".log"
    print(f"Running it now; log: {log}")
    with open(log, "w") as f:
        result = subprocess.run(["bash", script], stdout=f, stderr=subprocess.STDOUT)
    check(result.returncode == 0, f"postprocess script failed (exit {result.returncode}); see {log}")
    for z, _, _ in sections:   # check the HDF5 files made by this script too
        plt, hdf5 = find_plotfile(os.path.join(out, "nyx", "out"), z), os.path.join(out, "hdf5", f"z{z:.1f}.hdf5")
        problem = hdf5_problem(hdf5, plotfile_z(plt), par) if os.path.exists(hdf5) else None
        check(problem is None, f"{hdf5}: {problem}")
    print("Done.")
