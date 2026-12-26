#!/usr/bin/env python3
"""
solvent-pack: CLI entry.

Pack copies of one molecule, or of several, into an orthorhombic box at a target density / count / box.

The output format follows the input format.  LAMMPS data files in give a LAMMPS data file out, carrying their
force fields.  mol2, pdb or xyz in gives the same format out -- that route is pure geometry and needs no LAMMPS,
no force field and no scheduler.  The conformer harvest runs LAMMPS NVT on one molecule, so it needs a force field
and is available on the LAMMPS route only.

Usage:
    python3 pack.py --input molecule.data --count 500 --density 0.87
    python3 pack.py --input polymer.lmp --input acceptor.lmp --ratio 80,20 --atoms 60000 --density 0.1
    python3 pack.py --config run.yaml

Run `python3 pack.py --help` for the full flag list.
"""
import argparse
import json
import math
import os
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
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
from check_charges import gate  # noqa: E402
from molagent_paths import lib_root  # noqa: E402
import molagent_config  # noqa: E402

# atoms of two copies closer than this overlap
OVERLAP_FLOOR = 1.5
# random starts of a box before it is called too full: near the limit one start gets stuck where another does not
STARTS = 5


def charge_gate_input(args):
    """LAMMPS route: the charges of every input molecule must be usable before anything is packed or submitted
    (lib/check_charges.py: whole-number total = --molecule-charge, H/O/F signs). The inputs are never renamed."""
    for path, charge in zip(args.inputs, args.charges):
        print('')
        rc = gate(path, charge, quarantine=False, min_h_charge=args.min_h_charge)
        if rc:
            sys.exit(f'  [STOP] the input molecule stopped at the charge check above (exit {rc}). Nothing was packed '
                     f'or submitted.' + ('  Ask the user each NEED question; on yes re-run with the option it names '
                                         '(--molecule-charge <that charge> or --min-h-charge <value>).' if rc == 10 else ''))


SPREAD = str(lib_root() / 'spread_charge.py')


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
    p = argparse.ArgumentParser(allow_abbrev=False,
        prog='pack.py',
        description='solvent-pack: pack copies of one or more molecules into '
                    'an orthorhombic box at a target density / count / box.',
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

  # a blend, 80:20 by volume, about 60000 atoms, loose
  pack.py --input polymer.lmp --input acceptor.lmp --ratio 80,20 \\
      --ratio-by volume --atoms 60000 --density 0.1

  # YAML form
  pack.py --config solvent_box_dme.yaml
""")

    p.add_argument('--config', help='Path to YAML config (flat key: value). '
                   'Per-flag args override YAML values.')

    p.add_argument('--input', action='append',
                   help='Single-molecule file: LAMMPS data (.data/.lmp), .mol2, .pdb or .xyz.  Once per species '
                        'for a blend.')
    p.add_argument('--output', default=None,
                   help='Output filename.  Default: <input stem>_packed with '
                        'the input extension, beside the input.')
    p.add_argument('--mode', choices=['box-count', 'count-density',
                                      'box-density'],
                   help='Workflow mode.  Inferred from which two of '
                        '--count / --density / --box you give; pass it only '
                        'to be explicit.')

    p.add_argument('--count',
                   help='Number of molecule copies (box-count, count-density); for a blend one per --input: 44,64.')
    p.add_argument('--atoms', type=int,
                   help='About this many atoms in all, in place of --count.')
    p.add_argument('--ratio',
                   help='Blend: the share of each --input, such as 80,20; with --atoms, or with a box and a density.')
    p.add_argument('--ratio-by', choices=['weight', 'volume', 'number'], default='weight', dest='ratio_by',
                   help='What --ratio counts (default weight).')
    p.add_argument('--densities',
                   help='--ratio-by volume: the density of each pure --input in g/cm^3, such as 1.15,1.35; without '
                        'it the van der Waals volumes of the molecules.')
    p.add_argument('--density', type=float,
                   help='Target density g/cm^3 of the box (count-density, box-density).')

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
                   help='Place the largest species first (default ON).')
    p.add_argument('--no-randomize', action='store_false', dest='randomize',
                   help='Place the species in input order.')

    p.add_argument('--seed', type=int, default=DEFAULT_SEED,
                   help=f'Random seed (default {DEFAULT_SEED}, so a run is '
                        f'reproducible).  Change it for a different packing.')

    # Conformer generation
    p.add_argument('--molecule-charge', default='0',
                   help='Whole-number charge of the input molecule (LAMMPS route; default 0), for a blend one per '
                        '--input: 1,-1.  Set it only after the user confirmed the molecule is an ion.')
    p.add_argument('--min-h-charge', type=float, default=None,
                   help='The lowest H charge the user confirmed as intended (only after the NEED question that '
                        'names it).')
    p.add_argument('--conformers', nargs='?', const='all', default=False, metavar='WHICH',
                   help='Run LAMMPS NVT to harvest conformers (default OFF), of every species or of those named by '
                        'their place, such as 2.  LAMMPS-input route only -- it needs a force field.')
    p.add_argument('--conformer-mode', choices=['auto', 'vacuum', 'chain'], default='auto', dest='conformer_mode',
                   help='vacuum: the full force field; chain: its Lennard-Jones terms only repel, so that a long '
                        'chain does not collapse onto itself; auto: chain for a backbone of 50 bonds or more.')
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
                   help='If LAMMPS produces zero frames, fall back to the '
                        'single geometry (default: hard error).')

    # SLURM / dispatch. The default follows runner.mode in the config, so a
    # cluster that says "slurm" gets the scheduler without anyone passing a
    # flag -- packing a polymer is numpy work on a login node otherwise.
    p.add_argument('--submit', action='store_true',
                   help='Submit a batch job (runner.slurm in site.json). '
                        'Default when runner.mode is slurm.')
    p.add_argument('--no-submit', action='store_false', dest='submit',
                   help='Run here instead of submitting. Default when '
                        'runner.mode is local.')
    p.set_defaults(submit=(_runner_mode() == 'slurm'))
    p.add_argument('--lammps-cmd', default=None,
                   help='LAMMPS command (overrides auto-detect). '
                        'Example: "mpirun -np 8 lmp_mpi".')
    p.add_argument('--ntasks', type=int, default=None,
                   help='Cores of the batch job and MPI ranks of the conformer '
                        'run (default 8 with --conformers, else 1).')
    p.add_argument('--mem', default='8gb', help='SLURM mem (default 8gb).')
    p.add_argument('--walltime', default=None,
                   help='SLURM walltime (default 1 h, and with --conformers '
                        'the --conformer-timeout of each species on top).')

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
    'count': 'count', 'density': 'density', 'atoms': 'atoms',
    'ratio': 'ratio', 'ratio-by': 'ratio_by', 'ratio_by': 'ratio_by',
    'densities': 'densities',
    'conformer-mode': 'conformer_mode', 'conformer_mode': 'conformer_mode',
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

        # Parse the command line again with every default replaced by a mark: an option still marked was not given,
        # so the YAML value counts.
        unset = object()
        sentinel_parser = build_parser()
        for action in sentinel_parser._actions:
            if action.dest not in ('help', 'config'):
                action.default = unset
        sentinel_parser.set_defaults(submit=unset)
        sentinel = sentinel_parser.parse_args(list(argv) if argv is not None else sys.argv[1:])

        for ykey, raw_val in yaml_data.items():
            dest = _YAML_KEY_MAP.get(ykey)
            if dest is None:
                print(f"  [WARN] unknown YAML key '{ykey}' -- ignoring.")
                continue
            if getattr(sentinel, dest, unset) is unset:
                setattr(args, dest, raw_val)

    # Absolute, once, before anything reads them. A relative --input is correct
    # where the caller typed it and meaningless on the compute node, which runs
    # the job from the run directory: it is copied into the compute-node YAML
    # verbatim and the job dies with "input not found". Resolving here settles
    # the YAML, the run folder derived from the input, and the output together.
    for _dest in ('output', 'config'):
        _val = getattr(args, _dest, None)
        if _val:
            setattr(args, _dest, os.path.abspath(os.path.expanduser(_val)))
    given = args.input if isinstance(args.input, list) else [args.input] if args.input else []
    args.inputs = [os.path.abspath(os.path.expanduser(str(p))) for p in given]
    args.input = args.inputs[0] if args.inputs else None

    n = len(args.inputs)
    args.counts = per_input(args.count, int, '--count', n)
    args.shares = per_input(args.ratio, float, '--ratio', n)
    args.pure = per_input(args.densities, float, '--densities', n)
    charges = per_input(args.molecule_charge, int, '--molecule-charge', None) or [0]
    if len(charges) == 1 and (n < 2 or charges == [0]):
        charges *= max(1, n)
    if n and len(charges) != n:
        sys.exit(f"  [ERR] --molecule-charge: give one whole number per --input ({n}), got {args.molecule_charge}.")
    args.charges = charges
    args.which = which_conformers(args.conformers, n)
    return args


def per_input(value, cast, name, n):
    """The numbers of an option that holds one per --input (`44,64`, a YAML number or list), or None."""
    if value is None:
        return None
    parts = value if isinstance(value, list) else str(value).split(',')
    try:
        if cast is int and any(float(p) != int(float(p)) for p in parts):
            raise ValueError
        out = [cast(float(p)) for p in parts]
    except (TypeError, ValueError):
        sys.exit(f"  [ERR] {name}: '{value}' is not {'a whole number' if cast is int else 'a number'} per --input.")
    if n is not None and len(out) != max(1, n):
        sys.exit(f"  [ERR] {name}: give one number per --input ({max(1, n)}), got {value}.")
    if name != '--molecule-charge' and any(v <= 0 for v in out):
        sys.exit(f"  [ERR] {name}: '{value}' has a number that is not above zero.")
    return out


def which_conformers(value, n):
    """The species (0-based) that --conformers names: all, or places from 1."""
    if value in (None, False):
        return []
    if value is True or value == 'all':
        return list(range(max(1, n)))
    places = [int(v) for v in per_input(value, int, '--conformers', None)]
    if any(p > n for p in places):
        sys.exit(f"  [ERR] --conformers {value}: there are {n} --input molecules.")
    return sorted({p - 1 for p in places})


# ----------------------------------------------------------------------
#  Audit + pause gate
# ----------------------------------------------------------------------

def _format_count(n, total_atoms_per_mol):
    return f"{n:>6} mols x {total_atoms_per_mol} atoms/mol = {n*total_atoms_per_mol:,} atoms"


def audit_and_gate(args, species, counts, Lx, Ly, Lz):
    """Print a one-page summary; pause for ENTER unless --yes."""
    W = 72
    print("\n" + "=" * W)
    print("  solvent-pack: dry-run AUDIT".center(W))
    print("=" * W)
    print(f"  Mode               : {args.mode}")
    print(f"  Output             : {args.output}")
    print(f"  Num structures     : {args.num_structures}")
    print()
    print(f"  Box (Ang)          : {Lx:.3f} x {Ly:.3f} x {Lz:.3f}")
    vol_A3 = Lx * Ly * Lz
    vol_cm3 = vol_A3 * A3_TO_CM3
    print(f"  Volume             : {vol_A3:,.0f} Ang^3  ({vol_cm3:.4e} cm^3)")
    print()
    grams = [n * sp['mass'] / AVOGADRO for sp, n in zip(species, counts)]
    vols = [n * sp['volume'] for sp, n in zip(species, counts)] if len(species) > 1 else None
    for k, (sp, n) in enumerate(zip(species, counts)):
        print(f"  Molecule           : {sp['path']}")
        print(f"    atoms/mol        : {len(sp['data']['atoms'])}")
        print(f"    M_mol            : {sp['mass']:.3f} g/mol")
        print(f"  Count              : {_format_count(n, len(sp['data']['atoms']))}")
        if vols:
            print(f"    share            : {100 * grams[k] / sum(grams):.2f} % by weight, {100 * vols[k] / sum(vols):.2f} "
                  f"% by volume ({'densities given' if args.pure else 'van der Waals volumes'}), "
                  f"{100 * n / sum(counts):.2f} % by number")
    if len(species) > 1:
        print(f"  Total              : {sum(counts)} mols, "
              f"{sum(n * len(sp['data']['atoms']) for sp, n in zip(species, counts)):,} atoms")

    rho = sum(grams) / vol_cm3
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
    print(f"  RNG seed           : {args.seed}")
    print()
    for sp in species:
        cp = sp.get('plan')
        if not cp:
            continue
        print(f"  Conformer plan     : {sp['label']}")
        print(f"    n_heavy          : {cp['n_heavy']}")
        print(f"    interactions     : {'chain, Lennard-Jones only repels' if cp['chain'] else 'all, in vacuum'}")
        print(f"    prod_temp        : {cp['prod_temp']:.0f} K")
        print(f"    timestep         : {cp['dt']:g} fs  (auto-selected from T_max)")
        print(f"    T_max in sim     : {cp['T_max']:.0f} K")
        equil_total = sum(t for _, _, t in cp['equil_stages'])
        print(f"    equil total      : {equil_total:.0f} ps")
        print(f"    prod ps          : {cp['prod_ps']:.0f} ps  "
              f"(= {cp['dump_every_ps']:.0f} ps x {cp['n_frames']} frames)")
    if not any(sp.get('plan') for sp in species):
        print(f"  Conformer gen.   : OFF  (single geometry, rotated copies)")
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
    has_density = args.density is not None
    has_box = args.box is not None or args.box_cubic is not None
    many = len(args.inputs) > 1
    if args.counts and (args.atoms is not None or args.shares):
        sys.exit("  [ERR] --count fixes the numbers of molecules; give it without --atoms and --ratio.")
    if args.atoms is not None and args.atoms <= 0:
        sys.exit("  [ERR] --atoms must be above zero.")
    if args.shares and not many:
        sys.exit("  [ERR] --ratio is for a blend: give --input once per species.")
    if many and not args.counts and not args.shares:
        sys.exit("  [ERR] a blend needs the amount of each species.\n"
                 "        ASK THE USER for ONE of:\n"
                 "          --count <n1>,<n2>                 the molecules of each\n"
                 "          --ratio <r1>,<r2>                 their shares by weight (--ratio-by volume or number),\n"
                 "                                            with --atoms, or with a box and a density\n"
                 "        Do not pick one yourself.")
    if args.mode:
        return args.mode
    has_count = bool(args.counts) or args.atoms is not None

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
             "--count (or --atoms), --density, --box-cubic.")


def label_of(args):
    return '_'.join(os.path.splitext(os.path.basename(p))[0] for p in args.inputs) or 'pack'


def run_dir(args):
    """Where this pack's files go.

    A run gets one folder, and that folder sits inside the folder the (first) input came
    from: `pentamer/final.lmp` -> `pentamer/final_packed/`. Never a sibling of
    that folder, and never the working directory, which is wherever the caller
    happened to be standing.

    An explicit --output names the file, so its own folder is the run folder.
    """
    if args.output:
        return os.path.dirname(os.path.abspath(args.output)) or os.getcwd()
    return os.path.join(os.path.dirname(args.input), f"{label_of(args)}_packed")


def details_dir(args):
    """Everything that is not the packed structure: YAML, batch script, logs,
    conformers. One subfolder, so the run folder holds the structure and a
    single directory -- the shape forcefield-opls already writes."""
    return os.path.join(run_dir(args), "details")


def derive_output(args):
    """Output path.  Given explicitly, or <label>_packed<ext> in the run folder."""
    if args.output:
        return args.output
    ext = os.path.splitext(args.input)[1]
    return os.path.join(run_dir(args), f"{label_of(args)}_packed{ext}")


def check_request(args):
    """What can be judged before anything is read in full, packed or submitted: the inputs, their format, two of
    count, density and box, the output's format, conformers only with a force field. Returns the format."""
    if not args.inputs:
        sys.exit("  [ERR] --input not found: None")
    for path in args.inputs:
        if not os.path.isfile(path):
            sys.exit(f"  [ERR] --input not found: {path!r}")
    try:
        fmts = [pack_io.detect_format(p) for p in args.inputs]
    except pack_io.FormatError as e:
        sys.exit(f"  [ERR] {e}")
    if len(set(fmts)) > 1:
        sys.exit(f"  [ERR] the --input files are of different formats ({', '.join(fmts)}). Give them all in one: "
                 f"structure-convert for a geometry, forcefield-opls for LAMMPS data.")
    args.mode = infer_mode(args)
    args.output = derive_output(args)
    guard_output_format(fmts[0], args.output)
    if args.which and fmts[0] != 'lammps':
        sys.exit(
            f"  [ERR] the conformer harvest runs LAMMPS NVT in vacuum, which "
            f"needs a force field.  The input is {fmts[0]}, which has none.\n"
            f"        Pack the rigid input geometry instead (drop "
            f"--conformers), or parameterize with forcefield-opls first.")
    return fmts[0]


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


def read_species(args, fmt):
    """The molecule of every --input, checked, centred and measured."""
    import packer_core as core
    if fmt == 'lammps':
        charge_gate_input(args)
    species, labels = [], []
    for k, path in enumerate(args.inputs):
        label = os.path.splitext(os.path.basename(path))[0]
        if label in labels:
            label = f"{label}_{k + 1}"
        labels.append(label)
        meta = None
        try:
            if fmt == 'lammps':
                data = pack_io.read_lammps(spread_leftover(path, details_dir(args)))
            else:
                data, meta = pack_io.read_molecule(path)
        except pack_io.FormatError as e:
            sys.exit(f"  [ERR] {e}")
        for note in meta['notes'] if meta else []:
            print(f"  NOTE: {note}")
        cut = core.split_bonds(data)
        if cut:
            sys.exit(f"  [STOP] {path}: {cut} bond(s) are cut by the walls of the file's own box, so the molecule is "
                     f"not whole. Make it whole with wrap-unwrap (unwrap.py) and pack that file. Nothing was packed.")
        pieces = core.parts(len(data['atoms']), core.bond_pairs(data['bonds'])) if data['bonds'] else 1
        if pieces > 1:
            print(f"  NOTE: {path} holds {pieces} parts without a bond between them; they are packed together, as "
                  f"one rigid molecule.")
        core.center_molecule(data['atoms'])
        X = core.coordinates(data['atoms'])
        sp = {'path': path, 'label': label, 'data': data, 'meta': meta, 'mass': core.compute_molecule_mass(data),
              'extent': core.molecule_extent(data['atoms']), 'dimensions': core.molecule_dimensions(data['atoms'])}
        if len(args.inputs) > 1:
            sp['volume'] = (sp['mass'] / AVOGADRO / args.pure[k] / A3_TO_CM3 if args.pure
                            else core.vdw_volume(X, pack_io.radii_of(data)))
        print(f"\n  Parsed '{path}': {len(X)} atoms, "
              f"M={sp['mass']:.2f} g/mol, extent={sp['extent']:.1f} Ang, "
              f"dims={sp['dimensions'][0]:.1f}x{sp['dimensions'][1]:.1f}x{sp['dimensions'][2]:.1f} Ang")
        species.append(sp)
    if fmt != 'lammps':
        print(f"\n  Route: geometry only ({fmt}) -- no force field, no LAMMPS, "
              f"no scheduler.")
    return species


def size_box(args, species):
    """The numbers of molecules and the box sides of the request."""
    box = None
    if args.box:
        try:
            box = [float(x) for x in str(args.box).split(',')]
            if len(box) != 3 or min(box) <= 0:
                raise ValueError
        except ValueError:
            sys.exit(f"  [ERR] --box must be 'X,Y,Z' floats; got {args.box!r}")
    elif args.box_cubic is not None:
        box = [float(args.box_cubic)] * 3
    counts, density = args.counts, args.density
    if args.mode == 'box-count' and (not (counts or args.atoms) or box is None):
        sys.exit("  [ERR] box-count mode requires --count and (--box-cubic OR --box)")
    if args.mode == 'count-density' and (not (counts or args.atoms) or density is None):
        sys.exit("  [ERR] count-density mode requires --count and --density")
    if args.mode == 'box-density' and (density is None or box is None):
        sys.exit("  [ERR] box-density mode requires --density and (--box-cubic OR --box)")
    masses = [sp['mass'] for sp in species]
    if args.mode == 'box-density' or not counts:
        if len(species) == 1 and args.atoms is None:
            counts = [compute_count_from_density(masses[0], float(density), *box)]
        else:
            per = {'weight': masses, 'number': [1.0] * len(species),
                   'volume': [sp.get('volume') for sp in species]}[args.ratio_by if args.shares else 'number']
            counts = pack_io.counts_from_shares(
                args.shares or [1.0], per, [len(sp['data']['atoms']) for sp in species], masses,
                atoms=args.atoms if args.mode != 'box-density' else None,
                grams=float(density) * box[0] * box[1] * box[2] * A3_TO_CM3 if args.mode == 'box-density' else None)
    if args.mode == 'count-density':
        box = [compute_box_from_density(masses, counts, float(density))] * 3
    return counts, box


def plan_conformers(args, sp, count):
    from conformer_gen import heavy_atom_temp_cap, is_chain, DEFAULT_EQUIL_STAGES, DEFAULT_DUMP_EVERY_PS
    T_cap, n_heavy = heavy_atom_temp_cap(sp['data'])
    prod_T = float(args.conformer_temp) if args.conformer_temp is not None else T_cap
    T_max = max(prod_T, max(max(a, b) for a, b, _ in DEFAULT_EQUIL_STAGES))
    n_frames = (int(args.conformer_count) if args.conformer_count is not None
                else min(count * args.num_structures, 100))
    return {'n_heavy': n_heavy, 'prod_temp': prod_T, 'T_max': T_max, 'dt': 1.0 if T_max >= 600.0 else 2.0,
            'equil_stages': DEFAULT_EQUIL_STAGES, 'dump_every_ps': DEFAULT_DUMP_EVERY_PS, 'n_frames': n_frames,
            'prod_ps': DEFAULT_DUMP_EVERY_PS * n_frames,
            'chain': args.conformer_mode == 'chain' or (args.conformer_mode == 'auto' and is_chain(sp['data']))}


def lammps_command(args):
    from conformer_gen import autodetect_lammps_cmd, SettingsError
    if args.lammps_cmd:
        return args.lammps_cmd
    try:
        cmd = autodetect_lammps_cmd(n_tasks=args.ntasks or int(os.environ.get('SLURM_NTASKS', '8')))
    except SettingsError as e:
        sys.exit(f"  [ERR] the settings that name LAMMPS cannot be read: {e}")
    if cmd is None:
        sys.exit("  [ERR] neither binaries.lammps nor binaries.lammps_fallback of "
                 "molagent.json is on PATH.  Load binaries.lammps_module, set "
                 "binaries.lammps, or pass --lammps-cmd.")
    return cmd


def run_locally(args):
    import packer_core as core
    fmt = check_request(args)
    species = read_species(args, fmt)
    styles = None
    if fmt == 'lammps' and len(species) > 1:
        try:
            styles = pack_io.joint_styles([(sp['label'], sp['data']) for sp in species])
        except pack_io.FormatError as e:
            sys.exit(f"  [STOP] {e} Nothing was packed.")
    counts, (Lx, Ly, Lz) = size_box(args, species)
    for sp, n in zip(species, counts):
        sp['count'] = n

    # -- Does one molecule fit the box, in some orientation --
    core.precheck(species, Lx, Ly, Lz)
    box_dims = sorted((Lx, Ly, Lz))
    too_big = [t for t in species
               if any(m > b for m, b in zip(sorted(t['dimensions']), box_dims))]
    if too_big and not args.allow_dense:
        longest = max(too_big[0]['dimensions'])
        sys.exit(
            f"\n  [STOP] the molecule is {longest:.1f} Ang across and the shortest "
            f"box side is {box_dims[0]:.1f} Ang.\n"
            f"         Every copy would span the whole cell and meet its own periodic image.\n"
            f"         Count and density fix the volume, not the shape. Ask the user "
            f"for one of:\n"
            f"           - a box elongated along the chain, same volume and density\n"
            f"           - a lower density, so the shortest side clears "
            f"{longest:.0f} Ang\n"
            f"           - fewer molecules, together with either of the above\n"
            f"         --allow-dense forces the attempt anyway.")

    # -- Can so many be placed at this min_dist --
    # min_dist is a placement margin, not a physical property. When the requested value does not fit the requested
    # count and density, it shrinks to one that does, down to the distance the check after packing calls an overlap.
    profiles = [(core.ExclusionProfile([(a['x'], a['y'], a['z']) for a in sp['data']['atoms']]), n)
                for sp, n in zip(species, counts)]
    fz = core.feasibility(profiles, Lx, Ly, Lz, args.min_dist)
    print()
    print(core.feasibility_report(fz, sum(counts)))
    if fz['verdict'] in ('stall', 'jam') and not args.allow_dense:
        sug = fz.get('suggested_min_dist')
        if sug is not None and sug >= OVERLAP_FLOOR:
            print(f"\n  min_dist {args.min_dist:.2f} -> {sug:.2f} Ang: the count and "
                  f"density you asked for do not fit at {args.min_dist:.2f}.")
            print(f"  {sug:.2f} still clears the {OVERLAP_FLOOR} Ang overlap check. "
                  f"Packing.")
            args.min_dist = sug
        else:
            sys.exit(
                f"\n  [STOP] {sum(counts)} molecules will not fit at this density "
                f"without atoms overlapping.\n"
                f"         The largest spacing that fits is "
                f"{sug if sug is not None else 0:.2f} Ang, below the "
                f"{OVERLAP_FLOOR} Ang overlap floor.\n"
                f"         Ask the user for a lower density or a smaller count.\n"
                f"         --allow-dense forces the attempt anyway.")

    for k in args.which:
        species[k]['plan'] = plan_conformers(args, species[k], counts[k])
    if not audit_and_gate(args, species, counts, Lx, Ly, Lz):
        sys.exit(2)

    # -- Conformers --
    if args.which:
        from conformer_gen import harvest_conformers
        cmd = lammps_command(args)
        for k in args.which:
            sp, cp = species[k], species[k]['plan']
            sp['conformers'] = harvest_conformers(
                data               = sp['data'],
                label              = sp['label'],
                n_desired          = cp['n_frames'],
                workdir            = os.path.join(details_dir(args), f"conformer_{sp['label']}"),
                lammps_cmd         = cmd,
                equil_stages       = cp['equil_stages'],
                prod_temp          = cp['prod_temp'],
                dump_every_ps      = cp['dump_every_ps'],
                allow_extreme_temp = args.allow_extreme_temp,
                allow_fallback     = args.allow_conformer_fallback,
                conformer_max      = 100,
                timeout_s          = args.conformer_timeout,
                chain              = cp['chain'],
                seed               = args.seed + k,
            )

    # -- Pack, write and check num_structures copies --
    outputs, failed = [], []
    for s_idx in range(args.num_structures):
        for start in range(STARTS):
            try:
                combined = core.pack_molecules(
                    templates       = species,
                    Lx              = Lx, Ly = Ly, Lz = Lz,
                    max_attempts    = args.max_attempts,
                    min_atomic_dist = args.min_dist,
                    dispersion_k    = args.dispersion_k,
                    seed            = args.seed + s_idx + 1000003 * start,
                    randomize       = args.randomize,
                    coeff_comments  = styles,
                )
                break
            except core.PackError as e:
                stuck = e
                if start + 1 < STARTS:
                    print(f"\n  Start {start + 1} of {STARTS}: {e} Starting again with other random numbers.")
        else:
            sys.exit(f"\n  [STOP] the box is too full: in {STARTS} starts, {stuck} Nothing was written.\n"
                     f"         Ask the user for a lower density, a larger box, fewer molecules or a smaller "
                     f"--min-dist.")
        if args.num_structures == 1:
            out_name = args.output
        else:
            base, ext_ = os.path.splitext(args.output)
            out_name = f"{base}_{s_idx+1}{ext_}"
        os.makedirs(os.path.dirname(os.path.abspath(out_name)), exist_ok=True)
        if fmt == 'lammps':
            pack_io.write_lammps(combined, out_name,
                                 f"LAMMPS data -- solvent-pack {label_of(args)} "
                                 f"(structure {s_idx+1}/{args.num_structures})")
            print('')
            if gate(out_name, sum(q * n for q, n in zip(args.charges, counts)), min_h_charge=args.min_h_charge):
                failed.append((out_name, 'the charge check'))
                continue
        else:
            for note in pack_io.write_packed(combined, [sp['meta'] for sp in species], counts, out_name):
                print(f"  NOTE: {note}")
        n_close = core.scan_close_contacts(combined['atoms'], Lx, Ly, Lz, threshold=OVERLAP_FLOOR)
        if n_close and args.min_dist < OVERLAP_FLOOR:
            print(f"    -> --min-dist {args.min_dist:g} allows them: minimise the box (lammps-run) before MD.")
        print(f"\n  Checking the written file against its molecules ...")
        try:
            back = pack_io.read_back(out_name, fmt)
            bad = core.check_packed(back, species, combined['copies'], (Lx, Ly, Lz), back['tol'])
        except (pack_io.FormatError, ValueError, KeyError, IndexError) as e:
            bad = [f"the file does not read back: {e}"]
        if n_close and args.min_dist >= OVERLAP_FLOOR:
            bad.append(f"{n_close} contact(s) below {OVERLAP_FLOOR} Ang between molecules")
        if bad:
            for line in bad:
                print(f"    [FAIL]  {line}")
            os.replace(out_name, f"{out_name}.QUARANTINE")
            failed.append((out_name, 'the check against its molecules'))
            continue
        outputs.append(out_name)

    if outputs:
        print("\n  Done.  Outputs:")
        for o in outputs:
            print(f"    {os.path.abspath(o)}")
    if failed:
        sys.exit(f"  [STOP] {len(failed)} packed file(s) failed and were renamed <file>.QUARANTINE: "
                 + ', '.join(f"{f} ({why})" for f, why in failed))


# ----------------------------------------------------------------------
#  SLURM dispatch path
# ----------------------------------------------------------------------

def job_script(workdir, label, yaml_path, config_path, ntasks, mem, walltime):
    """The batch job that runs pack.py on the compute node: runner.slurm, cluster.module_load_cmd,
    cluster.extra_modules of site.json and binaries.lammps_module of molagent.json. The session's
    settings lie on the login node's own disk, so the job reads the copy in the run folder."""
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
    lines += ['', f'export MOLAGENT_EFFECTIVE_CONFIG="{config_path}"',
              f'export MOLAGENT_PKG_ROOT="{lib_root().parent}"',
              f'export NTASKS="${{SLURM_NTASKS:-{ntasks}}}"',
              '# --no-submit: the compute node reads the same runner.mode and would submit again',
              f'python3 "{os.path.join(HERE, "pack.py")}" --config "{yaml_path}" --yes --no-submit']
    return '\n'.join(lines) + '\n'


def submit_via_slurm(args):
    """Write the batch job and submit it with runner.slurm.submitter.

    The compute node re-reads the run from a YAML: the resolved arguments, with
    submit false, in details/ of the run folder, next to a copy of the settings.
    """
    import molagent_runner

    explicit = args.output
    if check_request(args) == 'lammps':
        charge_gate_input(args)
    binaries = molagent_config.config().get('binaries') or {}
    if args.which and not (args.lammps_cmd or binaries.get('lammps') or binaries.get('lammps_fallback')):
        sys.exit("  [ERR] --conformers needs LAMMPS, and molagent.json names none (binaries.lammps). Set it, or pass "
                 "--lammps-cmd. Nothing was submitted.")
    workdir = details_dir(args)
    args.output = explicit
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
    label = label_of(args)
    ntasks = args.ntasks or (8 if args.which else 1)
    hours = 1 + math.ceil(len(args.which) * args.conformer_timeout / 3600.0)
    yaml_path = os.path.join(workdir, f'pack_{label}_compute.yaml')
    _orig_submit = args.submit
    args.submit = False
    _dump_args_to_yaml(args, yaml_path)
    args.submit = _orig_submit
    print(f"  Wrote compute-node YAML (submit forced false): {yaml_path}")
    config_path = os.path.join(workdir, 'config.json')
    with open(os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as fh:
        json.dump(molagent_config.config(), fh, indent=2)

    molagent_runner.preflight(molagent_config.slurm_defaults().get('account'))

    slurm_script = os.path.join(workdir, f'submit_pack_{label}.slurm')
    with open(slurm_script, 'w') as fh:
        fh.write(job_script(workdir, label, yaml_path, config_path, ntasks, args.mem,
                            args.walltime or f'{hours:02d}:00:00'))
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
        ('input',                 args.inputs if len(args.inputs) > 1 else args.input),
        ('output',                args.output),
        ('mode',                  args.mode),
        ('count',                 args.count),
        ('atoms',                 args.atoms),
        ('ratio',                 args.ratio),
        ('ratio_by',              args.ratio_by if args.ratio else None),
        ('densities',             args.densities),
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
        ('conformer_mode',        args.conformer_mode),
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
            elif isinstance(v, list):
                fh.write(f"{k}: [{', '.join(map(str, v))}]\n")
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
