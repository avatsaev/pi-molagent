#!/usr/bin/env python3
"""
solvent-pack: CLI entry.

Pack copies of a single molecule into an orthorhombic LAMMPS data file
at a target density / count / box.  Optionally harvests thermally sampled
conformers via LAMMPS NVT in vacuum before packing.

This skill is single-species.  For polymer + solvent systems chain it
with the merge-data skill -- see SKILL.md.

Usage (config-driven):
    python3 pack.py --config run.yaml

Usage (flag-driven):
    python3 pack.py --input molecule.data --mode count-density \
        --count 500 --density 0.87 --output packed.data --num-structures 1

Run `python3 pack.py --help` for the full flag list.
"""
import argparse
import os
import sys
import time

# Ensure local imports work when the script is invoked from anywhere.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from packer_core import (
    AVOGADRO, A3_TO_CM3,
    parse_lammps_data, center_molecule,
    molecule_extent, molecule_dimensions, compute_molecule_mass,
    compute_box_from_density, compute_count_from_density,
    precheck, pack_molecules, scan_close_contacts, check_bond_lengths,
    write_lammps_data,
)
from conformer_gen import (
    harvest_conformers, autodetect_lammps_cmd,
    heavy_atom_temp_cap,
    DEFAULT_EQUIL_STAGES, DEFAULT_PROD_TEMP, DEFAULT_DUMP_EVERY_PS,
)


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

    p.add_argument('--input', help='Single-molecule LAMMPS data file.')
    p.add_argument('--output', default='packed_system.data',
                   help='Output filename (default: packed_system.data)')
    p.add_argument('--mode', choices=['box-count', 'count-density',
                                      'box-density'],
                   help='Workflow mode.  See -h epilog.')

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

    p.add_argument('--randomize', action='store_true', default=True,
                   help='Randomize placement queue (default ON).')
    p.add_argument('--no-randomize', action='store_false', dest='randomize',
                   help='Pack species block-by-block in input order.')

    p.add_argument('--seed', type=int, default=None,
                   help='Random seed for reproducibility.')

    # Conformer generation
    p.add_argument('--conformers', action='store_true', default=True,
                   help='Run LAMMPS NVT to harvest conformers (default ON).')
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

    # SLURM / dispatch
    p.add_argument('--submit', action='store_true',
                   help='Render slurm.tmpl and sbatch-submit instead of '
                        'running locally.')
    p.add_argument('--no-submit', action='store_false', dest='submit',
                   help='Run locally (default).')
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

def run_locally(args):
    # -- Validate basic args --
    if not args.input or not os.path.isfile(args.input):
        sys.exit(f"  [ERR] --input not found: {args.input!r}")
    if not args.mode:
        sys.exit(f"  [ERR] --mode is required "
                 f"(one of: box-count, count-density, box-density)")

    label = os.path.splitext(os.path.basename(args.input))[0]

    # -- Parse input --
    parsed = parse_lammps_data(args.input)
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

    # -- Pre-check --
    precheck(templates, Lx, Ly, Lz)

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
            sys.exit("  [ERR] could not auto-detect lmp_mpi / lmp.  "
                     "Load the LAMMPS module for this cluster (see "
                     "binaries.lammps_module in molagent.json) or pass --lammps-cmd.")

        workdir = os.path.join(os.getcwd(), f'conformer_{label}')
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
    outputs = []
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
        write_lammps_data(combined, out_name,
                          title=f"LAMMPS data -- solvent-pack {label} "
                                f"(structure {s_idx+1}/{args.num_structures})")
        outputs.append(out_name)

    print("\n  Done.  Outputs:")
    for o in outputs:
        print(f"    {os.path.abspath(o)}")


# ----------------------------------------------------------------------
#  SLURM dispatch path
# ----------------------------------------------------------------------

def submit_via_slurm(args):
    """Render the SLURM template and sbatch-submit.

    For SLURM submission we still want a YAML on disk so the compute
    node re-reads the same config.  If --config was used, reuse it; if
    not, materialise the resolved CLI args to a YAML in the CWD.
    """
    from slurm_dispatch import (render_slurm, preflight_va_joblimits,
                                sbatch_submit, DEFAULT_ACCOUNT)

    workdir = os.path.abspath(os.getcwd())

    # Always materialise a SANITIZED child YAML for the compute node.
    # The user-facing YAML may carry `submit: true`; on the compute node
    # that would trigger another sbatch submission (infinite chain).
    # We force `submit=false` in the child by dumping from the resolved
    # args after locally setting args.submit=False.
    if args.config:
        print(f"  User YAML: {os.path.abspath(args.config)}")
    label_for_yaml = os.path.splitext(os.path.basename(args.input or 'pack'))[0]
    yaml_path = os.path.join(workdir, f'pack_{label_for_yaml}_compute.yaml')
    _orig_submit = args.submit
    args.submit = False
    _dump_args_to_yaml(args, yaml_path)
    args.submit = _orig_submit
    print(f"  Wrote compute-node YAML (submit forced false): {yaml_path}")

    # Auto-detect ntasks
    ntasks = args.ntasks or 8

    preflight_va_joblimits(account=DEFAULT_ACCOUNT)

    label = os.path.splitext(os.path.basename(args.input or 'pack'))[0]
    slurm_script = render_slurm(
        workdir    = workdir,
        job_name   = f'pack_{label}',
        input_yaml = yaml_path,
        ntasks     = ntasks,
        mem        = args.mem,
        walltime   = args.walltime,
    )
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

    rc, out, err = sbatch_submit(slurm_script, cwd=workdir)
    if rc == 0:
        print(f"  Submitted: {out}")
    else:
        print(f"  [ERR] sbatch rc={rc}: {err}")
        sys.exit(rc)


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
        ('randomize',             args.randomize),
        ('seed',                  args.seed),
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
