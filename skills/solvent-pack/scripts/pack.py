#!/usr/bin/env python3
"""
solvent-pack: CLI entry.

Pack copies of a single molecule into an orthorhombic box at a target
density / count / box.

The output format follows the input format.  A LAMMPS data file in gives a
LAMMPS data file out, carrying its force field.  A mol2, pdb or xyz in gives
the same format out -- that route is pure geometry and needs no LAMMPS, no
force field and no scheduler.

The conformer harvest runs LAMMPS NVT in vacuum, so it needs a force field and
is available on the LAMMPS route only.

This skill is single-species.  For polymer + solvent systems chain it
with the merge-data skill -- see SKILL.md.

Usage (config-driven):
    python3 pack.py --config run.yaml

Usage (flag-driven):
    python3 pack.py --input molecule.data --count 500 --density 0.87

Run `python3 pack.py --help` for the full flag list.
"""
import argparse
import os
import shlex
import shutil
import subprocess
import sys
import time

# Ensure local imports work when the script is invoked from anywhere.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# Sizing a box and dispatching a job needs only pack_io, which is stdlib.
# packer_core and conformer_gen import numpy, which is compute, so they are
# imported inside run_locally() -- the path that runs on a compute node.
from pack_io import (AVOGADRO, A3_TO_CM3,
                     compute_box_from_density, compute_count_from_density)
import pack_io
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'lib'))
from check_charges import gate  # noqa: E402
import molagent_config  # noqa: E402


def charge_gate_input(args):
    """LAMMPS route: the input molecule's charges must be usable before anything is packed or submitted
    (lib/check_charges.py: whole-number total = --molecule-charge, H/O/F signs). The input is never renamed."""
    print('')
    rc = gate(args.input, args.molecule_charge, quarantine=False, min_h_charge=args.min_h_charge)
    if rc:
        sys.exit(f'  [STOP] the input molecule stopped at the charge check above (exit {rc}). Nothing was packed '
                 f'or submitted.' + ('  Ask the user each NEED question; on yes re-run with the option it names '
                                     '(--molecule-charge <that charge> or --min-h-charge <value>).' if rc == 10 else ''))


SPREAD = os.path.join(HERE, '..', '..', '..', 'lib', 'spread_charge.py')


def spread_leftover(path, workdir):
    """LAMMPS route: the molecule's leftover from a whole-number charge, at most the 0.001 e the charge check
    takes as rounding, spread evenly over its atoms in a copy, <workdir>/<stem>_spread<ext>
    (lib/spread_charge.py), so the packed box adds up to a whole number however many copies it holds.
    Returns the file to pack from: the copy, or `path` when the molecule adds up already."""
    stem, ext = os.path.splitext(os.path.basename(path))
    copy = os.path.join(workdir, f'{stem}_spread{ext}')
    os.makedirs(workdir, exist_ok=True)
    shutil.copyfile(path, copy)
    r = subprocess.run([sys.executable, SPREAD, copy], capture_output=True, text=True)
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if r.returncode == 0 and any('nothing to do' in ln for ln in lines):
        os.remove(copy)
        return path
    for ln in lines:
        print(f'  {ln}')
    if r.returncode != 0:
        sys.exit(f'  [STOP] spread_charge.py stopped (exit {r.returncode}). Nothing was packed.')
    return copy


def _runner_mode():
    """runner.mode from the effective config; 'local' when it is unavailable."""
    try:
        return molagent_config.runner_mode()
    except (RuntimeError, OSError, ValueError):
        return 'local'

# Fixed so the same input and flags reproduce the same box.  Override with
# --seed to get a different packing.
DEFAULT_SEED = 20260817


# ----------------------------------------------------------------------
#  Minimal flat-YAML reader (stdlib, no PyYAML).
#  Supports: `key: value` pairs, comments (#), bare strings, ints, floats,
#  booleans (true/false/yes/no/on/off), null/None, and inline lists
#  [a, b, c] of scalars.  No nesting -- our schema is flat.
# ----------------------------------------------------------------------

def _coerce_scalar(s):
    s = s.strip()
    if not s:
        return None
    if (s.startswith('"') and s.endswith('"')) or \
       (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    sl = s.lower()
    if sl in ('null', 'none', '~'):
        return None
    if sl in ('true', 'yes', 'on'):
        return True
    if sl in ('false', 'no', 'off'):
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


def _parse_inline_list(s):
    inner = s[1:-1].strip()
    if not inner:
        return []
    return [_coerce_scalar(p) for p in inner.split(',')]


def parse_yaml_flat(path):
    """Parse a flat YAML file.  Returns dict.  Raises ValueError on
    malformed input.  Only supports key:value at the top level."""
    out = {}
    with open(path, 'r') as fh:
        for ln_no, raw in enumerate(fh, start=1):
            line = raw.split('#', 1)[0].rstrip()
            if not line.strip():
                continue
            if ':' not in line:
                raise ValueError(f"{path}:{ln_no}: expected 'key: value', "
                                 f"got: {raw.rstrip()!r}")
            key, _, val = line.partition(':')
            key = key.strip()
            val = val.strip()
            if val.startswith('[') and val.endswith(']'):
                out[key] = _parse_inline_list(val)
            else:
                out[key] = _coerce_scalar(val)
    return out


# ----------------------------------------------------------------------
#  Argparse
# ----------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        prog='pack.py',
        description='solvent-pack: pack a single molecule into an '
                    'orthorhombic LAMMPS data file at a target density / '
                    'count / box.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Modes:
  box-count       -- box (--box-cubic OR --box X,Y,Z) + count given;
                     density is a consequence.
  count-density   -- count + density given; cubic box is computed.
  box-density     -- box + density given; count is computed.

Examples:
  # 500 DME at 0.87 g/cm^3
  pack.py --input molecule.data --mode count-density \\
      --count 500 --density 0.87 --output packed.data

  # YAML form
  pack.py --config solvent_box_dme.yaml
""")

    p.add_argument('--config', help='Path to YAML config (flat key: value). '
                   'Per-flag args override YAML values.')

    p.add_argument('--input', help='Single-molecule file: LAMMPS data '
                                   '(.data/.lmp), .mol2, .pdb or .xyz.')
    p.add_argument('--output', default=None,
                   help='Output filename.  Default: <input stem>_packed with '
                        'the input extension, beside the input.')
    p.add_argument('--mode', choices=['box-count', 'count-density',
                                      'box-density'],
                   help='Workflow mode.  Inferred from which two of '
                        '--count / --density / --box you give; pass it only '
                        'to be explicit.')

    p.add_argument('--count', type=int,
                   help='Number of molecule copies (box-count, count-density).')
    p.add_argument('--density', type=float,
                   help='Target density g/cm^3 (count-density, box-density).')

    p.add_argument('--box-cubic', type=float, dest='box_cubic',
                   help='Cubic box side in Ang (box-count, box-density).')
    p.add_argument('--box', help='Orthorhombic box as "X,Y,Z" in Ang '
                                 '(overrides --box-cubic).')

    p.add_argument('--num-structures', type=int, default=1, dest='num_structures',
                   help='Number of independent packed structures to write '
                        '(default 1).')
    p.add_argument('--min-dist', type=float, default=2.0, dest='min_dist',
                   help='Min inter-mol atomic distance (Ang, default 2.0).')
    p.add_argument('--dispersion-k', type=int, default=2, dest='dispersion_k',
                   help='Best-of-K dispersion candidates (default 2).')
    p.add_argument('--max-attempts', type=int, default=300000, dest='max_attempts',
                   help='Max placement trials per molecule (default 300000).')
    p.add_argument('--allow-dense', action='store_true', dest='allow_dense',
                   help='Pack anyway when the feasibility check says the '
                        'request will stall.  Expect it to run for a very '
                        'long time or never finish.')

    p.add_argument('--randomize', action='store_true', default=True,
                   help='Randomize placement queue (default ON).')
    p.add_argument('--no-randomize', action='store_false', dest='randomize',
                   help='Pack species block-by-block in input order.')

    p.add_argument('--seed', type=int, default=DEFAULT_SEED,
                   help=f'Random seed (default {DEFAULT_SEED}, so a run is '
                        f'reproducible).  Change it for a different packing.')

    # Conformer generation
    p.add_argument('--molecule-charge', type=int, default=0,
                   help='Whole-number charge of the input molecule (LAMMPS route; default 0).  Set it only '
                        'after the user confirmed the molecule is an ion.')
    p.add_argument('--min-h-charge', type=float, default=None,
                   help='The lowest H charge the user confirmed as intended (only after the NEED question that '
                        'names it).')
    p.add_argument('--conformers', action='store_true', default=False,
                   help='Run LAMMPS NVT to harvest conformers (default OFF).  '
                        'LAMMPS-input route only -- it needs a force field.')
    p.add_argument('--no-conformers', action='store_false', dest='conformers',
                   help='Use only the input geometry (rotated copies).')
    p.add_argument('--conformer-temp', type=float, default=None,
                   help='Production T for conformer harvest (K).  Defaults '
                        'to min(500, 200+50*sqrt(n_heavy)).')
    p.add_argument('--conformer-count', type=int, default=None,
                   help='Frames to harvest.  Default min(count*num_structures, 100).')
    p.add_argument('--conformer-timeout', type=int, default=7200,
                   help='LAMMPS wall-clock cap (s, default 7200).')
    p.add_argument('--allow-extreme-temp', action='store_true',
                   help='Bypass the >=1000 K conformer-T safety error.')
    p.add_argument('--allow-conformer-fallback', action='store_true',
                   help='If LAMMPS produces zero frames, silently fall '
                        'back to single geometry (default: hard error).')

    # SLURM / dispatch. The default follows runner.mode in the config, so a
    # cluster that says "slurm" gets the scheduler without anyone passing a
    # flag -- packing a polymer is numpy work on a login node otherwise.
    p.add_argument('--submit', action='store_true',
                   help='Submit a batch job (runner.slurm in molagent.json). '
                        'Default when runner.mode is slurm.')
    p.add_argument('--no-submit', action='store_false', dest='submit',
                   help='Run here instead of submitting. Default when '
                        'runner.mode is local.')
    p.set_defaults(submit=(_runner_mode() == 'slurm'))
    p.add_argument('--lammps-cmd', default=None,
                   help='LAMMPS command (overrides auto-detect). '
                        'Example: "mpirun -np 8 lmp_mpi".')
    p.add_argument('--ntasks', type=int, default=None,
                   help='MPI ranks for conformer LAMMPS / SLURM template '
                        '(default: $SLURM_NTASKS or 8).')
    p.add_argument('--mem', default='8gb', help='SLURM mem (default 8gb).')
    p.add_argument('--walltime', default='20:00:00',
                   help='SLURM walltime (default 20:00:00).')

    # Gate
    p.add_argument('--yes', action='store_true',
                   help='Skip the pre-pack confirmation gate.')

    return p


# ----------------------------------------------------------------------
#  Resolve CLI args + YAML config -> namespace
# ----------------------------------------------------------------------

# Map YAML keys -> CLI dest names.  YAML uses dashes-or-underscores liberally.
_YAML_KEY_MAP = {
    'input': 'input', 'output': 'output', 'mode': 'mode',
    'count': 'count', 'density': 'density',
    'box-cubic': 'box_cubic', 'box_cubic': 'box_cubic',
    'box': 'box',
    'num-structures': 'num_structures', 'num_structures': 'num_structures',
    'min-dist': 'min_dist', 'min_dist': 'min_dist',
    'dispersion-k': 'dispersion_k', 'dispersion_k': 'dispersion_k',
    'max-attempts': 'max_attempts', 'max_attempts': 'max_attempts',
    'allow-dense': 'allow_dense', 'allow_dense': 'allow_dense',
    'randomize': 'randomize', 'seed': 'seed',
    'conformers': 'conformers',
    'conformer-temp': 'conformer_temp', 'conformer_temp': 'conformer_temp',
    'conformer-count': 'conformer_count', 'conformer_count': 'conformer_count',
    'conformer-timeout': 'conformer_timeout', 'conformer_timeout': 'conformer_timeout',
    'allow-extreme-temp': 'allow_extreme_temp',
    'allow_extreme_temp': 'allow_extreme_temp',
    'allow-conformer-fallback': 'allow_conformer_fallback',
    'allow_conformer_fallback': 'allow_conformer_fallback',
    'submit': 'submit',
    'lammps-cmd': 'lammps_cmd', 'lammps_cmd': 'lammps_cmd',
    'molecule-charge': 'molecule_charge', 'molecule_charge': 'molecule_charge',
    'min-h-charge': 'min_h_charge', 'min_h_charge': 'min_h_charge',
    'ntasks': 'ntasks', 'mem': 'mem', 'walltime': 'walltime',
}


def resolve_args(argv=None):
    p = build_parser()
    args = p.parse_args(argv)

    # If --config given, load YAML and OVERLAY only the values the CLI
    # didn't override.  We detect overrides by re-parsing argv with
    # defaults blanked.
    if args.config:
        if not os.path.isfile(args.config):
            p.error(f"--config file not found: {args.config}")
        yaml_data = parse_yaml_flat(args.config)

        # Build a parser with all defaults AND consts set to None so we can
        # detect which flags the user actually passed on the CLI (vs. defaults).
        # Both store_true and store_false actions must have const=None or YAML
        # values are silently overridden by argparse defaults (Scientist C3).
        sentinel_parser = build_parser()
        sentinel_argv = list(argv) if argv is not None else sys.argv[1:]
        for action in sentinel_parser._actions:
            if action.dest in ('help', 'config'):
                continue
            action.default = None
            action.const = None
        sentinel = sentinel_parser.parse_args(sentinel_argv)

        for ykey, raw_val in yaml_data.items():
            dest = _YAML_KEY_MAP.get(ykey)
            if dest is None:
                print(f"  [WARN] unknown YAML key '{ykey}' -- ignoring.")
                continue
            cli_val = getattr(sentinel, dest, None)
            if cli_val is None:
                setattr(args, dest, raw_val)

    # Absolute, once, before anything reads them. A relative --input is correct
    # where the caller typed it and meaningless on the compute node, which runs
    # the job from the run directory: it is copied into the compute-node YAML
    # verbatim and the job dies with "input not found". Resolving here settles
    # the YAML, the run folder derived from the input, and the output together.
    for _dest in ('input', 'output', 'config'):
        _val = getattr(args, _dest, None)
        if _val:
            setattr(args, _dest, os.path.abspath(os.path.expanduser(_val)))

    return args


# ----------------------------------------------------------------------
#  Audit + pause gate
# ----------------------------------------------------------------------

def _format_count(n, total_atoms_per_mol):
    return f"{n:>6} mols x {total_atoms_per_mol} atoms/mol = {n*total_atoms_per_mol:,} atoms"


def audit_and_gate(args, parsed, counts, Lx, Ly, Lz, mol_mass,
                   conformer_plan):
    """Print a one-page summary; pause for ENTER unless --yes."""
    W = 72
    print("\n" + "=" * W)
    print("  solvent-pack: dry-run AUDIT".center(W))
    print("=" * W)
    print(f"  Mode               : {args.mode}")
    print(f"  Input              : {args.input}")
    print(f"  Output             : {args.output}")
    print(f"  Num structures     : {args.num_structures}")
    print()
    print(f"  Box (Ang)          : {Lx:.3f} x {Ly:.3f} x {Lz:.3f}")
    vol_A3 = Lx * Ly * Lz
    vol_cm3 = vol_A3 * A3_TO_CM3
    print(f"  Volume             : {vol_A3:,.0f} Ang^3  ({vol_cm3:.4e} cm^3)")
    print()
    n_atoms_per_mol = len(parsed['atoms'])
    n = counts[0]
    print(f"  Molecule           : {args.input}")
    print(f"    atoms/mol        : {n_atoms_per_mol}")
    print(f"    M_mol            : {mol_mass:.3f} g/mol")
    print(f"  Count              : {_format_count(n, n_atoms_per_mol)}")

    total_mass_g = n * mol_mass / AVOGADRO
    rho = total_mass_g / vol_cm3
    if args.density is not None:
        print(f"  Density (target)   : {args.density:.4f} g/cm^3")
    print(f"  Density (actual)   : {rho:.4f} g/cm^3")
    if args.density is not None:
        rel = abs(rho - args.density) / args.density * 100.0
        print(f"  Density mismatch   : {rel:.2f} %  "
              f"(rounding from integer mol count)")
    print()
    print(f"  Min atomic dist    : {args.min_dist} Ang")
    print(f"  Dispersion K       : {args.dispersion_k}")
    print(f"  Randomize queue    : {'ON' if args.randomize else 'OFF (input order)'}")
    print(f"  RNG seed           : {args.seed}")
    print()
    if args.conformers:
        cp = conformer_plan
        print(f"  Conformer plan:")
        print(f"    n_heavy          : {cp['n_heavy']}")
        print(f"    T_cap (heavy-aware): {cp['T_cap']:.0f} K")
        print(f"    prod_temp        : {cp['prod_temp']:.0f} K")
        print(f"    timestep         : {cp['dt']:g} fs  (auto-selected from T_max)")
        print(f"    T_max in sim     : {cp['T_max']:.0f} K")
        equil_total = sum(t for _, _, t in cp['equil_stages'])
        print(f"    equil total      : {equil_total:.0f} ps")
        print(f"    prod ps          : {cp['prod_ps']:.0f} ps  "
              f"(= {cp['dump_every_ps']:.0f} ps x {cp['n_frames']} frames)")
        print(f"    total sim        : {equil_total + cp['prod_ps']:.0f} ps  "
              f"-- est wall ~{cp['est_wall_min']:.0f} min on {cp['ntasks']} cores")
    else:
        print(f"  Conformer gen.   : OFF  (single geometry, rotated copies)")
    print()
    if args.submit:
        print(f"  DISPATCH           : sbatch submit ({args.walltime}, "
              f"{args.ntasks or '?'} cores, {args.mem})")
    else:
        print(f"  DISPATCH           : local run (current shell)")
    print("=" * W)

    if args.yes:
        print("  --yes -> skipping confirmation gate.\n")
        return True

    try:
        resp = input("  Proceed?  [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\n  Aborted (no stdin / Ctrl-C).")
        return False
    if resp not in ('y', 'yes'):
        print("  Aborted by user.\n")
        return False
    return True


# ----------------------------------------------------------------------
#  Main packing run (local)
# ----------------------------------------------------------------------

def infer_mode(args):
    """Work out the mode from which quantities were given.

    Packing is fixed by any two of {count, density, box}.  Given two, the mode
    follows; given one, the missing one is the single question to put to the
    user; given none, so are both.
    """
    if args.mode:
        return args.mode
    has_count = args.count is not None
    has_density = args.density is not None
    has_box = args.box is not None or args.box_cubic is not None

    if has_count and has_box:
        return 'box-count'
    if has_count and has_density:
        return 'count-density'
    if has_box and has_density:
        return 'box-density'

    if has_count:
        sys.exit("  [ERR] you gave a count but no box and no density.  Packing "
                 "needs two of the three.\n"
                 "        ASK THE USER for ONE of:\n"
                 "          --density <g/cm^3>   target density, box is computed\n"
                 "          --box-cubic <Ang>    box edge, density is a consequence\n"
                 "        Do not pick one yourself.")
    if has_density:
        sys.exit("  [ERR] you gave a density but no count and no box.\n"
                 "        ASK THE USER for ONE of: --count <n>  or  "
                 "--box-cubic <Ang>.")
    if has_box:
        sys.exit("  [ERR] you gave a box but no count and no density.\n"
                 "        ASK THE USER for ONE of: --count <n>  or  "
                 "--density <g/cm^3>.")
    sys.exit("  [ERR] nothing to pack from.  ASK THE USER for two of: "
             "--count, --density, --box-cubic.")


def run_dir(input_path, explicit_output):
    """Where this pack's files go.

    A run gets one folder, and that folder sits inside the folder the input came
    from: `pentamer/final.lmp` -> `pentamer/final_packed/`. Never a sibling of
    that folder, and never the working directory, which is wherever the caller
    happened to be standing.

    An explicit --output names the file, so its own folder is the run folder.
    """
    if explicit_output:
        return os.path.dirname(os.path.abspath(explicit_output)) or os.getcwd()
    stem, _ = os.path.splitext(os.path.abspath(input_path))
    return f"{stem}_packed"


def details_dir(input_path, explicit_output):
    """Everything that is not the packed structure: YAML, batch script, logs,
    conformers. One subfolder, so the run folder holds the structure and a
    single directory -- the shape forcefield-opls already writes."""
    return os.path.join(run_dir(input_path, explicit_output), "details")


def derive_output(input_path, fmt, explicit):
    """Output path.  Given explicitly, or <stem>_packed<ext> in the run folder."""
    if explicit:
        return explicit
    stem, ext = os.path.splitext(os.path.abspath(input_path))
    return os.path.join(f"{stem}_packed", f"{os.path.basename(stem)}_packed{ext}")


def guard_output_format(input_fmt, out_path):
    """A geometry file carries no force field, so it can never become a .data."""
    out_ext = os.path.splitext(out_path)[1].lower()
    out_fmt = pack_io.format_of(out_path, write=True)
    if input_fmt == 'lammps':
        if out_fmt not in (None, 'lammps'):
            sys.exit(f"  [ERR] input is a LAMMPS data file but --output is "
                     f"'{out_ext}'.  Writing {out_fmt} would silently drop the "
                     f"force field.  Use a .data/.lmp output.")
        return
    if out_fmt == 'lammps':
        sys.exit(
            f"  [ERR] input is {input_fmt}, which carries no force field, so a "
            f"LAMMPS data file cannot be written from it.\n"
            f"        A .data file needs Masses and Pair/Bond/Angle/Dihedral "
            f"Coeffs; a {input_fmt} has none of them.\n"
            f"        Parameterize first with the forcefield-opls skill, then "
            f"pack the .lmp it produces.")
    if out_fmt not in (None, input_fmt):
        sys.exit(f"  [ERR] input is {input_fmt} but --output is '{out_ext}'.  "
                 f"This skill writes the format it was given; it does not "
                 f"convert.  Use a .{input_fmt} output, or convert the input "
                 f"first.")


def run_locally(args):
    from packer_core import (
        center_molecule, molecule_extent, molecule_dimensions,
        compute_molecule_mass, precheck, pack_molecules, scan_close_contacts,
        check_bond_lengths, feasibility, feasibility_report,
    )
    from conformer_gen import (
        harvest_conformers, autodetect_lammps_cmd,
        heavy_atom_temp_cap,
        DEFAULT_EQUIL_STAGES, DEFAULT_PROD_TEMP, DEFAULT_DUMP_EVERY_PS,
    )
    # -- Validate basic args --
    if not args.input or not os.path.isfile(args.input):
        sys.exit(f"  [ERR] --input not found: {args.input!r}")

    try:
        fmt = pack_io.detect_format(args.input)
    except pack_io.FormatError as e:
        sys.exit(f"  [ERR] {e}")

    args.mode = infer_mode(args)
    args.output = derive_output(args.input, fmt, args.output)
    guard_output_format(fmt, args.output)
    pack_from = args.input
    if fmt == 'lammps':
        charge_gate_input(args)
        pack_from = spread_leftover(args.input, details_dir(args.input, args.output))

    if args.conformers and fmt != 'lammps':
        sys.exit(
            f"  [ERR] the conformer harvest runs LAMMPS NVT in vacuum, which "
            f"needs a force field.  The input is {fmt}, which has none.\n"
            f"        Pack the rigid input geometry instead (drop "
            f"--conformers), or parameterize with forcefield-opls first.")
    label = os.path.splitext(os.path.basename(args.input))[0]

    # -- Parse input --
    meta = None
    try:
        if fmt == 'lammps':
            parsed = pack_io.read_lammps(pack_from)
        else:
            parsed, meta = pack_io.read_molecule(args.input)
    except pack_io.FormatError as e:
        sys.exit(f"  [ERR] {e}")
    if meta is not None:
        for note in meta['notes']:
            print(f"  NOTE: {note}")
        print(f"\n  Route: geometry only ({fmt}) -- no force field, no LAMMPS, "
              f"no scheduler.")
    center_molecule(parsed['atoms'])
    ext  = molecule_extent(parsed['atoms'])
    dims = molecule_dimensions(parsed['atoms'])
    mass = compute_molecule_mass(parsed)
    print(f"\n  Parsed '{args.input}': {len(parsed['atoms'])} atoms, "
          f"M={mass:.2f} g/mol, extent={ext:.1f} Ang, "
          f"dims={dims[0]:.1f}x{dims[1]:.1f}x{dims[2]:.1f} Ang")

    # -- Resolve box / count --
    box_xyz = None
    if args.box:
        try:
            box_xyz = [float(x) for x in args.box.split(',')]
            if len(box_xyz) != 3:
                raise ValueError
        except ValueError:
            sys.exit(f"  [ERR] --box must be 'X,Y,Z' floats; got {args.box!r}")

    if args.mode == 'box-count':
        if args.count is None or (box_xyz is None and args.box_cubic is None):
            sys.exit("  [ERR] box-count mode requires --count and (--box-cubic OR --box)")
        if box_xyz is None:
            Lx = Ly = Lz = float(args.box_cubic)
        else:
            Lx, Ly, Lz = box_xyz
        counts = [int(args.count)]

    elif args.mode == 'count-density':
        if args.count is None or args.density is None:
            sys.exit("  [ERR] count-density mode requires --count and --density")
        counts = [int(args.count)]
        side = compute_box_from_density([mass], counts, float(args.density))
        Lx = Ly = Lz = side

    elif args.mode == 'box-density':
        if args.density is None or (box_xyz is None and args.box_cubic is None):
            sys.exit("  [ERR] box-density mode requires --density and (--box-cubic OR --box)")
        if box_xyz is None:
            Lx = Ly = Lz = float(args.box_cubic)
        else:
            Lx, Ly, Lz = box_xyz
        n = compute_count_from_density(mass, float(args.density), Lx, Ly, Lz)
        counts = [n]
    else:
        sys.exit(f"  [ERR] unknown --mode {args.mode!r}")

    # -- Build template (single species) --
    templates = [{
        'data':       parsed,
        'conformers': [],
        'count':      counts[0],
        'label':      label,
        'extent':     ext,
        'dimensions': dims,
    }]

    # -- Pre-check: does one molecule fit the box --
    # precheck returns False when a molecule is longer than the shortest box side.
    # Its verdict used to be discarded, so a 103 A chain asked into an 83 A box
    # printed a warning and then placed at random forever: no rotation makes it
    # fit, so every attempt fails and the run never ends.
    # precheck compares the molecule's longest dimension against the box's
    # shortest side, which rejects a box that is simply the wrong way round: a
    # 103 Ang chain fits a 70 x 70 x 115 cell along z. Compare the sorted
    # dimensions instead -- a fitting orientation exists when each of the
    # molecule's dimensions, smallest to largest, is within the box's.
    precheck(templates, Lx, Ly, Lz)
    box_dims = sorted((Lx, Ly, Lz))
    too_big = [t for t in templates
               if any(m > b for m, b in zip(sorted(t['dimensions']), box_dims))]
    if too_big and not args.allow_dense:
        t = too_big[0]
        longest = max(t['dimensions'])
        shortest = min(Lx, Ly, Lz)
        sys.exit(
            f"\n  [STOP] the molecule is {longest:.1f} Ang across and the shortest "
            f"box side is {shortest:.1f} Ang.\n"
            f"         Placement is not impossible -- coordinates are unwrapped and "
            f"contacts use\n"
            f"         the minimum image -- but two things go wrong.\n\n"
            f"         Every copy spans the whole cell, so almost any position and "
            f"rotation puts\n"
            f"         some pair within min_dist of another copy. The rejection rate "
            f"approaches 1\n"
            f"         and the run does not end.\n\n"
            f"         And a molecule longer than the box necessarily meets its own "
            f"periodic\n"
            f"         image, which is never checked: a candidate is compared only "
            f"against OTHER\n"
            f"         molecules. A pack that did finish here would contain overlaps "
            f"nothing\n"
            f"         reported.\n\n"
            f"         Count and density fix the volume, not the shape. Ask the user "
            f"for one of:\n"
            f"           - a box elongated along the chain, same volume and density\n"
            f"           - a lower density, so the shortest side clears "
            f"{longest:.0f} Ang\n"
            f"           - fewer molecules, together with either of the above\n"
            f"         --allow-dense forces the attempt anyway.")

    # -- Pre-check: can `count` of them be placed at this min_dist --
    coords = [(a['x'], a['y'], a['z']) for a in parsed['atoms']]

    fz = feasibility(coords, counts[0], Lx, Ly, Lz, args.min_dist)
    print()
    print(feasibility_report(fz, counts[0]))
    # min_dist is a placement margin, not a physical property: it exists so
    # molecules are not dropped on top of each other. When the requested value
    # will not fit the requested count and density, shrink it to one that does
    # and pack. The floor is 1.5 Ang, which is what this script already calls an
    # overlap when it verifies the result -- below that the pack would fail its
    # own check, and that is worth stopping for. Asking the user to choose
    # between a spacing and a density is asking them to solve a packing problem.
    OVERLAP_FLOOR = 1.5
    if fz['verdict'] in ('stall', 'jam') and not args.allow_dense:
        sug = fz.get('suggested_min_dist')
        if sug is not None and sug >= OVERLAP_FLOOR:
            print(f"\n  min_dist {args.min_dist:.2f} -> {sug:.2f} Ang: the count and "
                  f"density you asked for do not fit at {args.min_dist:.2f}.")
            print(f"  {sug:.2f} still clears the {OVERLAP_FLOOR} Ang overlap check. "
                  f"Packing.")
            args.min_dist = sug
            fz = feasibility(coords, counts[0], Lx, Ly, Lz, args.min_dist)
        else:
            sys.exit(
                f"\n  [STOP] {counts[0]} molecules will not fit at this density "
                f"without atoms overlapping.\n"
                f"         The largest spacing that fits is "
                f"{sug if sug is not None else 0:.2f} Ang, below the "
                f"{OVERLAP_FLOOR} Ang overlap floor.\n"
                f"         Ask the user for a lower density or a smaller count.\n"
                f"         --allow-dense forces the attempt anyway.")

    # -- Plan conformer generation --
    conformer_plan = None
    if args.conformers:
        T_cap, n_heavy = heavy_atom_temp_cap(parsed)
        prod_T = (float(args.conformer_temp)
                  if args.conformer_temp is not None
                  else T_cap)
        T_max = max(prod_T, max(t for s in DEFAULT_EQUIL_STAGES
                                for t in (s[0], s[1])))
        dt = 1.0 if T_max >= 600.0 else 2.0
        n_frames_default = min(counts[0] * args.num_structures, 100)
        n_frames = (int(args.conformer_count)
                    if args.conformer_count is not None
                    else n_frames_default)
        prod_ps = DEFAULT_DUMP_EVERY_PS * n_frames
        equil_total = sum(t for _, _, t in DEFAULT_EQUIL_STAGES)
        total_ps = equil_total + prod_ps
        # Crude wall estimate: ~5e5 atom*steps/s/core for a small mol on
        # CPU.  steps = total_ps*1000/dt; atoms ~ n_atoms_per_mol.
        ntasks = args.ntasks or int(os.environ.get('SLURM_NTASKS', '8'))
        atoms_per_mol = len(parsed['atoms'])
        steps_total = total_ps * 1000.0 / dt
        est_seconds = max(10.0, atoms_per_mol * steps_total / (5.0e5 * ntasks))
        conformer_plan = {
            'n_heavy':       n_heavy,
            'T_cap':         T_cap,
            'prod_temp':     prod_T,
            'dt':            dt,
            'T_max':         T_max,
            'equil_stages':  DEFAULT_EQUIL_STAGES,
            'prod_ps':       prod_ps,
            'dump_every_ps': DEFAULT_DUMP_EVERY_PS,
            'n_frames':      n_frames,
            'est_wall_min':  est_seconds / 60.0,
            'ntasks':        ntasks,
        }

    # -- Audit + pause gate --
    if not audit_and_gate(args, parsed, counts, Lx, Ly, Lz, mass,
                          conformer_plan):
        sys.exit(2)

    # -- Run conformer gen if requested --
    if args.conformers:
        ntasks = conformer_plan['ntasks']
        lammps_cmd = args.lammps_cmd
        if lammps_cmd is None:
            lammps_cmd = autodetect_lammps_cmd(n_tasks=ntasks)
        if lammps_cmd is None:
            sys.exit("  [ERR] neither binaries.lammps nor binaries.lammps_fallback of "
                     "molagent.json is on PATH.  Load binaries.lammps_module, set "
                     "binaries.lammps, or pass --lammps-cmd.")

        workdir = os.path.join(details_dir(args.input, args.output),
                               f'conformer_{label}')
        conformers = harvest_conformers(
            data               = parsed,
            label              = label,
            n_desired          = conformer_plan['n_frames'],
            workdir            = workdir,
            lammps_cmd         = lammps_cmd,
            equil_stages       = conformer_plan['equil_stages'],
            prod_temp          = conformer_plan['prod_temp'],
            dump_every_ps      = conformer_plan['dump_every_ps'],
            allow_extreme_temp = args.allow_extreme_temp,
            allow_fallback     = args.allow_conformer_fallback,
            conformer_max      = 100,
            timeout_s          = args.conformer_timeout,
        )
        templates[0]['conformers'] = conformers

    # -- Pack and write num_structures copies --
    outputs, failed = [], []
    for s_idx in range(args.num_structures):
        seed = (args.seed + s_idx) if args.seed is not None else None
        combined = pack_molecules(
            templates       = templates,
            Lx              = Lx, Ly = Ly, Lz = Lz,
            max_attempts    = args.max_attempts,
            min_atomic_dist = args.min_dist,
            dispersion_k    = args.dispersion_k,
            seed            = seed,
            verbose         = True,
            randomize       = args.randomize,
        )
        scan_close_contacts(combined['atoms'], Lx, Ly, Lz, threshold=1.5)
        check_bond_lengths(combined['atoms'], combined['bonds'],
                           Lx, Ly, Lz, threshold=2.5)

        if args.num_structures == 1:
            out_name = args.output
        else:
            base, ext_ = os.path.splitext(args.output)
            out_name = f"{base}_{s_idx+1}{ext_}"
        os.makedirs(os.path.dirname(os.path.abspath(out_name)), exist_ok=True)
        if meta is None:
            pack_io.write_lammps(combined, out_name,
                                 f"LAMMPS data -- solvent-pack {label} "
                                 f"(structure {s_idx+1}/{args.num_structures})")
            print('')
            if gate(out_name, args.molecule_charge * counts[0], min_h_charge=args.min_h_charge):
                failed.append(out_name)
                continue
        else:
            for note in pack_io.write_packed(combined, meta, out_name, counts[0]):
                print(f"  NOTE: {note}")
        outputs.append(out_name)

    print("\n  Done.  Outputs:")
    for o in outputs:
        print(f"    {os.path.abspath(o)}")
    if failed:
        sys.exit(f"  [STOP] {len(failed)} packed file(s) failed the charge check and were renamed "
                 f"<file>.QUARANTINE: {', '.join(failed)}")


# ----------------------------------------------------------------------
#  SLURM dispatch path
# ----------------------------------------------------------------------

def preflight(account):
    """The allocation and limits commands of cluster.preflight in molagent.json, with what they print."""
    pf = (molagent_config.config().get('cluster') or {}).get('preflight') or {}
    cmds = [pf[k] for k in ('allocation_cmd', 'limits_cmd')
            if pf.get(k) and (account or '{account}' not in pf[k])]
    if not cmds:
        return
    print(f"\n  HPC preflight:")
    for c in cmds:
        cmd = shlex.split(c.format(account=account, user=os.environ.get('USER', '')))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            print(f"  $ {' '.join(cmd)}")
            for line in (r.stdout or '').splitlines():
                print(f"    {line}")
            if r.returncode != 0 and r.stderr:
                print(f"    [stderr] {r.stderr.strip()}")
        except FileNotFoundError:
            print(f"  $ {' '.join(cmd)}  -- not found in PATH")
        except subprocess.TimeoutExpired:
            print(f"  $ {' '.join(cmd)}  -- timed out")


def job_script(workdir, label, yaml_path, ntasks, mem, walltime):
    """The batch job that runs pack.py on the compute node: runner.slurm, cluster.module_load_cmd,
    cluster.extra_modules and binaries.lammps_module of molagent.json."""
    cfg, sl = molagent_config.config(), molagent_config.slurm_defaults()
    if not sl.get('default_partition'):
        sys.exit('ERROR: no SLURM partition. Set runner.slurm.default_partition in '
                 'molagent.json (then run /molagent:doctor).')
    cl, b = cfg.get('cluster') or {}, cfg.get('binaries') or {}
    load = cl.get('module_load_cmd') or 'module load'
    lines = ['#!/bin/bash', f'#SBATCH --job-name=pack_{label}', '#SBATCH --nodes=1',
             f'#SBATCH --ntasks={ntasks}', f'#SBATCH --mem={mem}', f'#SBATCH --time={walltime}']
    lines += [f'#SBATCH --{o}={sl[k]}' for k, o in (('default_partition', 'partition'),
                                                     ('account', 'account'), ('qos', 'qos')) if sl.get(k)]
    lines += [f'#SBATCH --output={workdir}/pack_%j.log', f'#SBATCH --error={workdir}/pack_%j.err',
              '', 'set -e', '', f'cd "{workdir}"', '']
    lines += [f'{load} {m}' for m in cl.get('extra_modules') or []]
    lines += ([f'{load} {b["lammps_module"]}'] if b.get('lammps_module') else
              ['# no binaries.lammps_module in molagent.json: lammps is taken from PATH'])
    lines += ['', f'export NTASKS="${{SLURM_NTASKS:-{ntasks}}}"',
              '# --no-submit: the compute node reads the same runner.mode and would submit again',
              f'python3 "{os.path.join(HERE, "pack.py")}" --config "{yaml_path}" --yes --no-submit']
    return '\n'.join(lines) + '\n'


def submit_via_slurm(args):
    """Write the batch job and submit it with runner.slurm.submitter.

    The compute node re-reads the run from a YAML: the resolved arguments, with
    submit false, in details/ of the run folder.
    """
    import molagent_runner

    try:
        if pack_io.detect_format(args.input) == 'lammps':
            charge_gate_input(args)
    except pack_io.FormatError as e:
        sys.exit(f"  [ERR] {e}")
    workdir = details_dir(args.input, args.output)
    # SLURM cannot carry a space: sbatch splits the script path on it, and an
    # `#SBATCH --output=` with one is rejected.
    if " " in workdir:
        sys.exit(
            f"  [STOP] the output directory has a space in its path:\n"
            f"         {workdir}\n"
            f"         SLURM cannot carry it: the job would fail, or run and\n"
            f"         discard its own log. Rename the folder without spaces,\n"
            f"         or pass --no-submit to pack here instead.\n"
            f"         Nothing was written.")
    os.makedirs(workdir, exist_ok=True)

    # submit false in the YAML, and --no-submit in the job: the compute node
    # reads the same runner.mode and would submit again.
    if args.config:
        print(f"  User YAML: {os.path.abspath(args.config)}")
    label = os.path.splitext(os.path.basename(args.input or 'pack'))[0]
    yaml_path = os.path.join(workdir, f'pack_{label}_compute.yaml')
    _orig_submit = args.submit
    args.submit = False
    _dump_args_to_yaml(args, yaml_path)
    args.submit = _orig_submit
    print(f"  Wrote compute-node YAML (submit forced false): {yaml_path}")

    ntasks = args.ntasks or 8
    preflight(molagent_config.slurm_defaults().get('account'))

    slurm_script = os.path.join(workdir, f'submit_pack_{label}.slurm')
    with open(slurm_script, 'w') as fh:
        fh.write(job_script(workdir, label, yaml_path, ntasks, args.mem, args.walltime))
    os.chmod(slurm_script, 0o755)
    print(f"  Rendered: {slurm_script}")

    if not args.yes:
        try:
            resp = input("  sbatch?  [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n  Aborted.")
            sys.exit(2)
        if resp not in ('y', 'yes'):
            print("  Skipped sbatch.")
            return

    try:
        jobid = molagent_runner.submit_slurm(slurm_script)
    except subprocess.CalledProcessError as e:
        print(f"  [ERR] sbatch rc={e.returncode}: {(e.stderr or '').strip()}")
        sys.exit(e.returncode)
    except (OSError, RuntimeError) as e:
        print(f"  [ERR] sbatch: {e}")
        sys.exit(1)
    print(f"  Submitted batch job {jobid}")


def _dump_args_to_yaml(args, path):
    """Serialize resolved CLI args to a YAML the compute node can read back."""
    fields_in_order = [
        ('input',                 args.input),
        ('output',                args.output),
        ('mode',                  args.mode),
        ('count',                 args.count),
        ('density',               args.density),
        ('box_cubic',             args.box_cubic),
        ('box',                   args.box),
        ('num_structures',        args.num_structures),
        ('min_dist',              args.min_dist),
        ('dispersion_k',          args.dispersion_k),
        ('max_attempts',          args.max_attempts),
        ('allow_dense',           args.allow_dense),
        ('randomize',             args.randomize),
        ('seed',                  args.seed),
        ('molecule_charge',       args.molecule_charge),
        ('min_h_charge',          args.min_h_charge),
        ('conformers',            args.conformers),
        ('conformer_temp',        args.conformer_temp),
        ('conformer_count',       args.conformer_count),
        ('conformer_timeout',     args.conformer_timeout),
        ('allow_extreme_temp',    args.allow_extreme_temp),
        ('allow_conformer_fallback', args.allow_conformer_fallback),
        ('ntasks',                args.ntasks),
        ('mem',                   args.mem),
        ('walltime',              args.walltime),
        ('lammps_cmd',            args.lammps_cmd),
        ('submit',                args.submit),
    ]
    with open(path, 'w') as fh:
        fh.write(f"# solvent-pack YAML auto-emitted at {time.ctime()}\n")
        for k, v in fields_in_order:
            if v is None:
                continue
            if isinstance(v, bool):
                fh.write(f"{k}: {'true' if v else 'false'}\n")
            elif isinstance(v, str):
                fh.write(f"{k}: {v}\n")
            else:
                fh.write(f"{k}: {v}\n")


# ----------------------------------------------------------------------
#  main
# ----------------------------------------------------------------------

def main(argv=None):
    args = resolve_args(argv)
    if args.submit:
        submit_via_slurm(args)
    else:
        run_locally(args)


if __name__ == '__main__':
    main()
