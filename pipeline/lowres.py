#!/usr/bin/env python3
"""Low-resolution counterparts of Lyssa simulations: set up configs, and post-process with gimlet.

Usage:
    python lowres.py setup       <run_config.ini> [--dry-run]       # write the 2LPT and Nyx configs
    python lowres.py postprocess <run_config.ini> [--dry-run|--run] # plt -> HDF5 -> gimlet for the [z=...] sections

The run config chooses only the Lyssa grid point, the resolution, the box (in Mpc) and the output folder
(example: run_configs/grid2_64_10Mpch.ini). Everything else comes from:
  - the Lyssa 2LPT ini of that grid point (cosmology, sigma8 at z_i, n_s, seed, z_i);
  - the Lyssa Nyx config of that grid point (Omega_b, uvb_density_A/B);
  - pipeline/templates/nyx_lyssa_lr.ini (all other Nyx settings, as tested).

Only the Python standard library is used (module load python is enough), except that the `lyssa_native`
post-processing keyword reads the Lyssa archive with h5py (present in NERSC's python).
"""
import argparse
import configparser
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NYX_TEMPLATE = os.path.join(HERE, "templates", "nyx_lyssa_lr.ini")

# Defaults for NERSC; any of them can be overridden in the [site] section of the run config.
SITE_DEFAULTS = {
    "lyssa_ics": "/global/cfs/cdirs/desicollab/users/sindhu_s/codes/ini_conditions_Nyx/lyssa_grid",
    "lyssa_nyx_configs": "/global/cfs/cdirs/desi/users/sindhu_s/codes/amrex/Nyx/Exec/LyA/ini_configs/lyssa_low_fid/nyx_inputs",
    "glass_file": "/global/cfs/cdirs/desi/users/sindhu_s/codes/ini_conditions_Nyx/camb_2lpt_files/dummy_glass_dm_only_from_2comp_64.dat",
    "lyssa_archive": "/global/cfs/cdirs/desi/science/lya/y1-p1d/likelihood_files/nyx_files/models_Nyx_Sept2025_include_Nyx_fid_rseed.hdf5",
    "converter": "/global/cfs/cdirs/desi/users/sindhu_s/codes_builds/plt2hdf5_hdf5-1.14/convert3d.gnu.x86-milan.PROF.MPI.ex",
    "gimlet": "/global/cfs/cdirs/desi/users/sindhu_s/codes/gimlet2_MW/apps/lya_all_axes_rhoT/lya_all_axes.ex",
    "twolpt": "/global/cfs/cdirs/desi/users/sindhu_s/codes/ini_conditions_Nyx/2LPT/src/2lpt",
    "ic_converter": "/global/cfs/cdirs/desi/users/sindhu_s/codes/ini_conditions_Nyx/IC_conversion/convert_ic_gadget_to_nyx.py",
    "python_ic": "/global/common/software/desi/users/sindhu_s/multifid_nyx/bin/python",
    "nyx": "/global/cfs/cdirs/desi/users/sindhu_s/codes/amrex/Nyx/Exec/LyA/Nyx3d.gnu.TPROF.MTMPI.OMP.CUDA.ex",
    "sundials": "/global/cfs/cdirs/nyx/nataraj2/sundials_shared/sundials/instdir/lib",
}
GLASS_N = 64              # the glass file holds 64^3 particles; 2LPT tiles it GlassTileFac times per dimension
LYSSA_BOX_MPC = 120.0     # Lyssa box in Mpc (not Mpc/h), used as a sanity check
LYSSA_OMBH2 = 0.02233     # same for all Lyssa grid points


class SetupError(Exception):
    pass


def check(condition, message):
    if not condition:
        raise SetupError(message)


# ---------------------------------------------------------------- reading files
def load_config(path):
    """Read a run config. Returns (configparser object, site dict, [run] section)."""
    cfg = configparser.ConfigParser(inline_comment_prefixes=("#",))
    try:
        check(cfg.read(path), f"cannot read {path}")
    except (configparser.DuplicateSectionError, configparser.DuplicateOptionError) as e:
        raise SetupError(f"{path}: {e.message if hasattr(e, 'message') else e}") from None
    check(cfg.has_section("run"), f"{path} has no [run] section")
    site = dict(SITE_DEFAULTS)
    if cfg.has_section("site"):
        site.update(cfg["site"])
    return cfg, site, cfg["run"]


def output_dir(run):
    return os.path.abspath(os.path.expandvars(run["output_dir"]))


def read_2lpt(path):
    """2LPT ini: 'Key   value' per line. Returns an ordered dict of strings."""
    values = {}
    for line in open(path):
        parts = line.split(None, 1)
        if len(parts) == 2 and not parts[0].startswith("%"):
            values[parts[0]] = parts[1].strip()
    return values


def read_nyx(path):
    """Nyx inputs: 'key = value  # comment'. Returns {key: value string}; fails on duplicate keys."""
    values = {}
    for line in open(path):
        line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        key, value = (s.strip() for s in line.split("=", 1))
        check(key not in values, f"duplicate key {key} in {path}")
        values[key] = value
    return values


def lyssa_nyx_config(site, grid):
    path = os.path.join(site["lyssa_nyx_configs"], f"nyx_cosmo_grid{grid}.ini")
    if grid == 3:   # grid 3 has two configs: _dm (2LPT ICs, like all other grids) and _bar_ic (MonofoNIC gas ICs)
        path = os.path.join(site["lyssa_nyx_configs"], "nyx_cosmo_grid3_dm.ini")
        print("WARNING: grid 3 has two Lyssa Nyx configs; using nyx_cosmo_grid3_dm.ini (2LPT ICs).")
    return path


# ---------------------------------------------------------------- writing files
def write_2lpt(base_path, overrides):
    """Copy the Lyssa 2LPT ini line by line, replacing the values of the keys in overrides."""
    lines, done = [], set()
    for line in open(base_path):
        parts = line.split(None, 1)
        if parts and parts[0] in overrides:
            line = f"{parts[0]}   {overrides[parts[0]]}\n"
            done.add(parts[0])
        lines.append(line)
    check(done == set(overrides), f"keys not found in {base_path}: {set(overrides) - done}")
    return "".join(lines)


def write_nyx(template_path, overrides):
    """Copy the Nyx template line by line, replacing the values of the keys in overrides."""
    lines, done = [], set()
    for line in open(template_path):
        key = line.split("#", 1)[0].split("=", 1)[0].strip()
        if "=" in line.split("#", 1)[0] and key in overrides:
            line = f"{key} = {overrides[key]}\n"
            done.add(key)
        lines.append(line)
    check(done == set(overrides), f"keys not found in {template_path}: {set(overrides) - done}")
    return "".join(lines)


# ---------------------------------------------------------------- main logic
def setup(run_config_path, dry_run):
    cfg, site, run = load_config(run_config_path)
    grid = run.getint("lyssa_grid")
    n = run.getint("n_cell")
    box_mpc = run.getfloat("box_mpc")
    out = output_dir(run)

    # --- inputs of this grid point
    grid_dir = os.path.join(site["lyssa_ics"], f"cosmo_grid{grid}")
    lpt_base = os.path.join(grid_dir, f"2lpt_cosmo_grid{grid}_input.ini")
    transfer = os.path.join(grid_dir, f"class_cosmo_grid{grid}transfer_function_z99.0")
    spectrum = os.path.join(grid_dir, f"class_cosmo_grid{grid}power_spectrum_z99.0")
    nyx_lyssa_path = lyssa_nyx_config(site, grid)
    for f in (lpt_base, transfer, spectrum, nyx_lyssa_path, site["glass_file"], NYX_TEMPLATE):
        check(os.path.isfile(f), f"missing input: {f}"
              + ("  (Lyssa grids 14-17 and the fiducial have no inputs at NERSC yet)" if grid > 13 else ""))
    lpt = read_2lpt(lpt_base)
    nyx_lyssa = read_nyx(nyx_lyssa_path)
    tmpl = read_nyx(NYX_TEMPLATE)

    # --- values and checks
    h = float(lpt["HubbleParam"])
    om_m = float(lpt["Omega"])
    om_b = float(nyx_lyssa["nyx.comoving_OmB"])
    check(n % GLASS_N == 0, f"n_cell must be a multiple of {GLASS_N} (glass file); got {n}")
    check(abs(float(lpt["Box"]) / 1000 / h - LYSSA_BOX_MPC) < 1e-3, "Lyssa 2LPT Box is not 120 Mpc: wrong file?")
    check(abs(om_m / float(nyx_lyssa["nyx.comoving_OmM"]) - 1) < 1e-5, "Omega_m differs between Lyssa 2LPT and Nyx configs")
    check(abs(h / float(nyx_lyssa["nyx.comoving_h"]) - 1) < 1e-5, "h differs between Lyssa 2LPT and Nyx configs")
    check(abs(om_b * h**2 - LYSSA_OMBH2) < 1e-5, f"Omega_b h^2 = {om_b * h**2:.6f}, expected {LYSSA_OMBH2}")
    z_i = float(lpt["Redshift"])
    check(z_i == float(nyx_lyssa["nyx.initial_z"]) == float(tmpl["nyx.initial_z"]), "initial z differs between 2LPT, Lyssa Nyx and template")
    check(os.path.basename(nyx_lyssa["nyx.uvb_rates_file"].strip('"')) == os.path.basename(tmpl["nyx.uvb_rates_file"].strip('"')),
          "UVB file differs between Lyssa and template")
    for key in ("nyx.strang_split", "nyx.sdc_split", "nyx.heat_cool_type"):
        print(f"  note: {key} = {tmpl[key]} (template; Lyssa: {nyx_lyssa.get(key, 'absent')})")

    box_mpch = box_mpc * h
    lpt_over = {
        "Nmesh": n, "Nsample": n,
        "Box": f"{box_mpch * 1000!r}",                       # kpc/h
        "GlassFile": site["glass_file"], "GlassTileFac": n // GLASS_N,
        "FileWithTransfer": transfer, "FileWithInputSpectrum": spectrum,
        "OutputDir": f"{out}/ics/", "FileBase": f"ics_grid{grid}_{n}.dat",
    }
    nyx_over = {
        "amr.n_cell": f"{n} {n} {n}",
        "geometry.prob_hi": f"{box_mpc!r} {box_mpc!r} {box_mpc!r}",   # Mpc (not Mpc/h)
        "nyx.comoving_OmM": lpt["Omega"], "nyx.comoving_h": lpt["HubbleParam"],
        "nyx.comoving_OmB": nyx_lyssa["nyx.comoving_OmB"],
        "nyx.uvb_density_A": nyx_lyssa["nyx.uvb_density_A"], "nyx.uvb_density_B": nyx_lyssa["nyx.uvb_density_B"],
        "nyx.binary_particle_file": f"{out}/nyx/binarymetafile.txt",
        "amr.check_file": f"{out}/nyx/out/chk", "amr.plot_file": f"{out}/nyx/out/plt",
    }
    sources = {
        "Nmesh": "run config", "Nsample": "run config", "Box": "box_mpc x h x 1000 (kpc/h)",
        "GlassFile": "site", "GlassTileFac": f"n_cell / {GLASS_N}",
        "FileWithTransfer": "Lyssa grid folder", "FileWithInputSpectrum": "Lyssa grid folder",
        "OutputDir": "run config", "FileBase": "fixed pattern",
        "amr.n_cell": "run config", "geometry.prob_hi": "run config (Mpc)",
        "nyx.comoving_OmM": "Lyssa 2LPT Omega", "nyx.comoving_h": "Lyssa 2LPT HubbleParam",
        "nyx.comoving_OmB": "Lyssa Nyx config", "nyx.uvb_density_A": "Lyssa Nyx config",
        "nyx.uvb_density_B": "Lyssa Nyx config", "nyx.binary_particle_file": "run config",
        "amr.check_file": "run config", "amr.plot_file": "run config",
    }

    import stages
    try:
        res = stages.resources(n, cfg)
    except ValueError as e:
        raise SetupError(str(e)) from None
    # AMReX 24.11 (our build) writes broken plotfile headers with async output when an MPI rank owns no box
    # (fixed upstream in AMReX #5823; TEST_LOG step 13). Boxes = (n_cell / max_grid_size)^3, ranks = 4 per GPU node.
    mgs = int(tmpl["amr.max_grid_size"].split()[0])
    n_boxes, n_ranks = -(-n // mgs) ** 3, 4 * res["nyx_nodes"]
    if tmpl.get("amrex.async_out") == "1" and n_boxes < n_ranks:
        nyx_over["amrex.async_out"] = "0"
        sources["amrex.async_out"] = f"setup: {n_boxes} box(es) < {n_ranks} MPI ranks (async output needs a box on every rank)"
        print(f"NOTE: amrex.async_out set to 0: {n_boxes} box(es) for {n_ranks} MPI ranks.")
    lpt_text = write_2lpt(lpt_base, lpt_over)
    nyx_text = write_nyx(NYX_TEMPLATE, nyx_over)
    lpt_name, nyx_name = f"2lpt_grid{grid}_{n}.ini", f"nyx_grid{grid}_{n}.ini"

    summary = [f"Lyssa low-res setup: grid {grid}, {n}^3, box {box_mpc:g} Mpc = {box_mpch:.6f} Mpc/h (h = {h})",
               f"run config: {os.path.abspath(run_config_path)}", f"output folder: {out}",
               f"inputs: {lpt_base}", f"        {nyx_lyssa_path}", f"        {NYX_TEMPLATE}",
               f"plotfile redshifts (template): {tmpl['nyx.plot_z_values']}", "", "Changed keys:"]
    for name, over in ((lpt_name, lpt_over), (nyx_name, nyx_over)):
        summary.append(f"  {name}")
        summary += [f"    {k:28s} {str(v):60s} <- {sources[k]}" for k, v in over.items()]
    summary += ["", "Resources: " + ", ".join(f"{k}={res[k]}" for k in stages.RESOURCE_KEYS), f"  source: {res['source']}"]
    summary = "\n".join(summary) + "\n"
    print(summary)

    if dry_run:
        print("Dry run: nothing written.")
        return
    targets = {f"{out}/ics/{lpt_name}": lpt_text, f"{out}/nyx/{nyx_name}": nyx_text, f"{out}/SUMMARY.txt": summary,
               f"{out}/run_config.ini": open(run_config_path).read()}
    targets.update(stages.stage_scripts(out, n, site, lpt_name, nyx_name, os.path.abspath(__file__),
                                        os.path.abspath(run_config_path), res))
    for path in targets:
        check(not os.path.exists(path), f"{path} exists; refusing to overwrite (choose a new output_dir)")
    for sub in ("ics", "nyx/out", "hdf5", "gimlet/run", "gimlet/out"):
        os.makedirs(os.path.join(out, sub), exist_ok=True)
    for path, text in targets.items():
        with open(path, "w") as f:
            f.write(text)
    for path in targets:
        if path.endswith(".sh"):
            os.chmod(path, 0o750)
    print(f"Wrote {len(targets)} files under {out}")
    print(f"Batch jobs (any size):  bash {out}/submit_chain.sh [debug|regular] [first_stage]")
    if f"{out}/run_all.sh" in targets:
        print("Next, in ONE interactive GPU allocation:\n"
              "  salloc -N 1 -n 4 -c 32 --gpus-per-task=1 -C gpu -q interactive -A desi -t 01:00:00\n"
              f"  bash {out}/run_all.sh 2>&1 | tee {out}/run_all.log")
    else:
        print(f"n_cell = {n} needs more than one node: use submit_chain.sh (no run_all.sh).")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help="write the 2LPT and Nyx configs for one run")
    p.add_argument("run_config")
    p.add_argument("--dry-run", action="store_true", help="print what would be written, write nothing")
    p = sub.add_parser("postprocess", help="write (and optionally run) the plt -> HDF5 -> gimlet script")
    p.add_argument("run_config")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")
    mode.add_argument("--run", action="store_true", help="also run the script now (inside a Slurm allocation)")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            setup(args.run_config, args.dry_run)
        else:
            import postprocess   # imports this file again as module `lowres`, so catch its SetupError too
            try:
                postprocess.postprocess(args.run_config, args.dry_run, args.run)
            except postprocess.SetupError as e:
                sys.exit(f"ERROR: {e}")
    except SetupError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()
