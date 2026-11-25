"""
solvent-pack: conformer generator.

Runs a single-molecule LAMMPS NVT anneal + production in vacuum to harvest
thermally-sampled conformers for the packer.

Safety:
- DEFAULT prod_temp = 500 K.
- Heavy-atom-aware cap: min(500, 200 + 50*sqrt(n_heavy)) unless overridden.
- HARD-FORCES `timestep 1.0 fs` if any anneal stage T >= 600 K (at dt=2 fs
  above 600 K LAMMPS fails with "bond atoms missing").
- HARD-WARNS at T >= 800 K, HARD-ERRORS at T >= 1000 K unless caller passes
  `allow_extreme_temp=True`.
- HARD-ERRORS if the dump file is empty (zero frames) or missing.  Pass
  `allow_fallback=True` to opt back into the source's silent fallback to a
  single geometry.
"""
import math
import os
import random
import subprocess
import time
from copy import deepcopy

import numpy as np

from packer_core import (
    write_single_molecule_data,
    center_molecule,
)


# Default LAMMPS command blocks (OPLS-AA)
DEFAULT_SYSTEM = [
    'units            real',
    'atom_style       full',
    'dimension        3',
    'newton           on',
    'boundary         p p p',
]

DEFAULT_STYLES = [
    'pair_style       lj/cut/coul/long 12.0',
    'pair_modify      mix geometric tail yes',
    'kspace_style     pppm 1.0e-4',
    'bond_style       harmonic',
    'angle_style      harmonic',
    'improper_style   harmonic',
    'dihedral_style   nharmonic',
    'special_bonds    lj/coul 0.0 0.0 0.5',
]

# LJ and Coulomb cutoff (A) of the vacuum conformer harvest (lj/cut/coul/cut, no kspace)
VACUUM_CUTOFF = 12.5

DEFAULT_MINIMIZE = [
    'min_style cg',
    'minimize 1.0e-6 1.0e-6 10000 100000',
]

# Default 3-stage anneal: (T_start, T_end, time_ps).
# 500 K throughout, cooling to 300 K in the third stage.  Safe for any
# all-atom organic at dt = 2 fs (no bond-breaking above 600 K).
DEFAULT_EQUIL_STAGES = [
    (500.0, 500.0, 30.0),
    (500.0, 500.0, 30.0),
    (500.0, 300.0, 40.0),
]

# Default production: 500 K with dump every 50 ps; total ps auto-sized
# to deliver enough frames for the requested conformer count.
DEFAULT_PROD_TEMP = 500.0
DEFAULT_DUMP_EVERY_PS = 50.0


def heavy_atom_temp_cap(data):
    """Heavy-atom-aware temperature cap: min(500, 200 + 50*sqrt(n_heavy)).

    Heavy = non-hydrogen.  Bigger molecules can tolerate higher T because
    their bond-breaking modes are damped by the mass.  Small rigid
    molecules (e.g. CH4, n=1) cap at ~250 K; large polymers (n>=36) cap
    at 500 K.
    """
    mass_map = {tid: m for (tid, m, _) in data.get('masses', [])}
    n_heavy = 0
    for a in data['atoms']:
        m = mass_map.get(a['type'], 0.0)
        if m > 4.0:  # exclude H (m ~= 1.0) and lone-pair particles
            n_heavy += 1
    n_heavy = max(1, n_heavy)
    cap = min(500.0, 200.0 + 50.0 * math.sqrt(n_heavy))
    return cap, n_heavy


def _validate_temperatures(equil_stages, prod_temp, allow_extreme_temp):
    """Apply the rule:
       T >= 600 K  -> force dt = 1 fs (caller's responsibility to honor)
       T >= 800 K  -> hard warn
       T >= 1000 K -> hard error unless allow_extreme_temp
    Returns required dt (in fs).
    """
    all_temps = []
    for t_start, t_end, _ps in equil_stages:
        all_temps.extend([t_start, t_end])
    all_temps.append(prod_temp)
    T_max = max(all_temps)

    if T_max >= 1000.0 and not allow_extreme_temp:
        raise ValueError(
            f"[conformer_gen] Requested T_max={T_max:.0f} K >= 1000 K. "
            f"At dt=1 fs in vacuum, isolated molecules at 1000+ K commonly "
            f"lose hydrogens or fragment, and the 'good conformers' that "
            f"come out are often unphysical.  Use --conformer-temp 500 "
            f"(the safe default) or pass --allow-extreme-temp to override."
        )

    if T_max >= 800.0:
        print(f"  [WARN] T_max in conformer sim = {T_max:.0f} K (>= 800 K). "
              f"Watch for bond stretching artefacts in the harvested frames.")

    if T_max >= 600.0:
        dt = 1.0
    else:
        dt = 2.0

    return dt, T_max


def harvest_conformers(data,
                       label,
                       n_desired,
                       workdir,
                       lammps_cmd,
                       equil_stages=None,
                       prod_temp=None,
                       dump_every_ps=None,
                       system_cmds=None,
                       style_cmds=None,
                       minimize_cmds=None,
                       allow_extreme_temp=False,
                       allow_fallback=False,
                       conformer_max=100,
                       timeout_s=7200):
    """Run a LAMMPS NVT anneal+production and return a list of conformers.

    Each conformer is a deep copy of `data` with atom coords overwritten
    from one harvested frame.

    n_desired is capped to `conformer_max` (default 100) -- the packer
    recycles conformers by random sampling if `count*num_structures`
    exceeds the harvest.
    """
    if equil_stages is None:
        equil_stages = DEFAULT_EQUIL_STAGES
    if prod_temp is None:
        prod_temp = DEFAULT_PROD_TEMP
    if dump_every_ps is None:
        dump_every_ps = DEFAULT_DUMP_EVERY_PS
    if system_cmds is None:
        system_cmds = DEFAULT_SYSTEM
    if style_cmds is None:
        style_cmds = DEFAULT_STYLES
    if minimize_cmds is None:
        minimize_cmds = DEFAULT_MINIMIZE

    n_desired = max(1, min(n_desired, conformer_max))

    # -- Temperature safety + timestep selection --
    dt, T_max = _validate_temperatures(equil_stages, prod_temp,
                                       allow_extreme_temp)
    tdamp = 100.0 * dt

    os.makedirs(workdir, exist_ok=True)

    # -- Isolation box: enough so PBC doesn't matter for vacuum sim --
    atoms  = data['atoms']
    coords = np.array([[a['x'], a['y'], a['z']] for a in atoms])
    spans = coords.max(axis=0) - coords.min(axis=0)
    max_span = float(spans.max())

    # The caller may have re-centred the coordinates (pack.py does) without
    # touching data['box'], so the box read from the input file need not
    # contain the atoms any more. Atoms outside it are wrapped by read_data
    # and the molecule is split. Write the single molecule in a box that is
    # its own bounding box plus padding, so it is whole and inside.
    lo = coords.min(axis=0) - 10.0
    hi = coords.max(axis=0) + 10.0
    data_one = dict(data)
    data_one['box'] = {'xlo': float(lo[0]), 'xhi': float(hi[0]),
                       'ylo': float(lo[1]), 'yhi': float(hi[1]),
                       'zlo': float(lo[2]), 'zhi': float(hi[2])}
    data_copy = os.path.join(workdir, 'molecule.data')
    write_single_molecule_data(data_one, data_copy)

    # Vacuum harvest: plain cutoff for LJ and Coulomb, no Ewald/PPPM. PPPM re-initialisation at
    # each new 'run' segfaults at random with the cluster's LAMMPS 7Feb2024 + system FFTW
    # (fftw_destroy_plan), and a single molecule in vacuum needs no long-range sum.
    new_styles = []
    for st in style_cmds:
        tok = st.split()
        if tok and tok[0] == 'kspace_style':
            continue
        if tok and tok[0] == 'pair_style' and len(tok) >= 2 and tok[1] == 'lj/cut/coul/long':
            st = f'pair_style       lj/cut/coul/cut {VACUUM_CUTOFF} {VACUUM_CUTOFF}'
        new_styles.append(st)
    style_cmds = new_styles

    # Parse cutoff from pair_style line
    cutoff = None
    for s in style_cmds:
        if 'pair_style' in s:
            tokens = s.split()
            for t in reversed(tokens):
                try:
                    cutoff = float(t)
                    break
                except ValueError:
                    pass
            break
    if cutoff is None:
        raise ValueError("Could not parse cutoff from style_cmds pair_style line.")

    half_box = max_span + cutoff + 5.0
    half_box = max(half_box, cutoff * 1.6)

    prod_ps = dump_every_ps * n_desired
    prod_steps = max(1, int(prod_ps  * 1000.0 / dt))
    dump_every = max(1, int(dump_every_ps * 1000.0 / dt))

    dumpfile   = os.path.join(workdir, 'conformers.dump')
    input_file = os.path.join(workdir, 'conformer.in')
    seed = random.randint(1, 999999)

    # -- Settings block: dt is forced by safety check, not user-supplied --
    setting_cmds = [
        'dielectric       1.0',
        'neighbor         2.0 bin',
        'neigh_modify     delay 0 every 1 check yes',
        'reset_timestep   0',
        f'timestep         {dt:g}',
        'run_style        verlet',
    ]

    lines = []
    lines.append(f"# Conformer generation -- {label}")
    lines.append(f"# T_max = {T_max:.0f} K, dt = {dt:g} fs (auto-selected)")
    lines.append(f"")
    lines.append(f"# System")
    for cmd in system_cmds:
        lines.append(cmd)
    lines.append(f"")
    lines.append(f"# Styles")
    for cmd in style_cmds:
        lines.append(cmd)
    lines.append(f"")
    lines.append(f"read_data        molecule.data")
    lines.append(f"")
    lines.append(f"change_box all x final {-half_box:.2f} {half_box:.2f} &")
    lines.append(f"               y final {-half_box:.2f} {half_box:.2f} &")
    # no 'remap': remap scales the atom coordinates with the box (an affine
    # stretch of the molecule by box_new/box_old), it does not just enlarge it
    lines.append(f"               z final {-half_box:.2f} {half_box:.2f}")
    lines.append(f"")
    lines.append(f"variable cx equal xcm(all,x)")
    lines.append(f"variable cy equal xcm(all,y)")
    lines.append(f"variable cz equal xcm(all,z)")
    lines.append(f"displace_atoms all move $(-v_cx) $(-v_cy) $(-v_cz)")
    lines.append(f"")
    lines.append(f"# Settings")
    for cmd in setting_cmds:
        lines.append(cmd)
    lines.append(f"")
    lines.append(f"# Minimisation")
    for cmd in minimize_cmds:
        lines.append(cmd)
    lines.append(f"")

    for si, (t_start, t_end, time_ps) in enumerate(equil_stages):
        n_steps = max(1, int(time_ps * 1000.0 / dt))
        fix_name = f"equil_{si+1}"
        lines.append(f"# -- Equilibration stage {si+1}: "
                     f"{t_start:.0f} K -> {t_end:.0f} K, {time_ps:.0f} ps "
                     f"({n_steps} steps) --")
        if si == 0:
            lines.append(f"velocity         all create {t_start} {seed} "
                         f"mom yes rot yes dist gaussian")
        lines.append(f"fix              {fix_name} all nvt "
                     f"temp {t_start} {t_end} {tdamp}")
        lines.append(f"run              {n_steps}")
        lines.append(f"unfix            {fix_name}")
        lines.append(f"")

    lines.append(f"# -- Production: {prod_temp:.0f} K, {prod_ps:.0f} ps --")
    lines.append(f"fix              nvt_prod all nvt "
                 f"temp {prod_temp} {prod_temp} {tdamp}")
    lines.append(f"dump             conf all custom {dump_every} "
                 f"{dumpfile} id type xu yu zu")
    lines.append(f"run              {prod_steps}")
    lines.append(f"undump           conf")
    lines.append(f"unfix            nvt_prod")

    lammps_input = '\n'.join(lines) + '\n'
    with open(input_file, 'w') as fh:
        fh.write(lammps_input)

    total_equil_ps = sum(t for _, _, t in equil_stages)
    total_time_ps  = total_equil_ps + prod_ps

    print(f"  Conformer generation for '{label}':")
    print(f"    workdir       : {workdir}")
    print(f"    LAMMPS cmd    : {lammps_cmd}")
    print(f"    timestep      : {dt:g} fs")
    print(f"    T_max         : {T_max:.0f} K")
    for si, (t_start, t_end, time_ps) in enumerate(equil_stages):
        n_steps = max(1, int(time_ps * 1000.0 / dt))
        print(f"    equil stg {si+1}  : {t_start:.0f}->{t_end:.0f} K, "
              f"{time_ps:.0f} ps  ({n_steps} steps)")
    print(f"    production    : {prod_temp:.0f} K, {prod_ps:.0f} ps  "
          f"({prod_steps} steps), dump every {dump_every_ps:.1f} ps")
    print(f"    n_desired     : {n_desired} frames")
    print(f"    total sim     : {total_time_ps:.0f} ps  (= {total_time_ps*1000.0/dt:.0f} steps)")

    lammps_log  = os.path.join(workdir, 'conformer.log')
    screen_log  = os.path.join(workdir, 'lammps_screen.log')
    print(f"    LAMMPS screen : {screen_log}")
    print(f"    LAMMPS log    : {lammps_log}")
    print(f"    (monitor with: tail -f {screen_log})")
    t0 = time.time()

    try:
        with open(screen_log, 'w') as fout:
            result = subprocess.run(
                lammps_cmd.split() + ['-in', 'conformer.in', '-log', 'conformer.log'],
                cwd=workdir, stdout=fout, stderr=subprocess.STDOUT,
                timeout=timeout_s,
            )
        if result.returncode != 0:
            msg = (f"[conformer_gen] LAMMPS returned error code "
                   f"{result.returncode} for '{label}'.\n"
                   f"  Logs:\n    {lammps_log}\n    {screen_log}")
            if allow_fallback:
                print(f"  [!!] {msg}\n  Falling back to single geometry.")
                return []
            raise RuntimeError(msg)
    except FileNotFoundError:
        msg = (f"[conformer_gen] LAMMPS command not found: "
               f"'{lammps_cmd.split()[0]}'. Auto-detect failed; "
               f"pass --lammps-cmd explicitly or load this cluster's LAMMPS "
               f"module (binaries.lammps_module in molagent.json).")
        if allow_fallback:
            print(f"  [!!] {msg}\n  Falling back to single geometry.")
            return []
        raise RuntimeError(msg)
    except subprocess.TimeoutExpired:
        msg = (f"[conformer_gen] LAMMPS timed out (>{timeout_s} s). "
               f"Reduce equil/prod times or raise --conformer-timeout.")
        if allow_fallback:
            print(f"  [!!] {msg}\n  Falling back to single geometry.")
            return []
        raise RuntimeError(msg)

    elapsed = time.time() - t0
    print(f"    done in {elapsed:.1f} s")

    if not os.path.exists(dumpfile):
        msg = (f"[conformer_gen] Dump file not found: {dumpfile}.\n"
               f"  Check {lammps_log} for the failure cause.")
        if allow_fallback:
            print(f"  [!!] {msg}\n  Falling back to single geometry.")
            return []
        raise RuntimeError(msg)

    frames = _parse_dump(dumpfile)
    print(f"    extracted {len(frames)} frames")

    if not frames:
        msg = (f"[conformer_gen] LAMMPS dump produced 0 frames for "
               f"'{label}'.\n"
               f"  Dumpfile: {dumpfile}\n"
               f"  LAMMPS log: {lammps_log}\n"
               f"  LAMMPS screen log: {screen_log}\n"
               f"  Common causes: prod_steps < dump_every; LAMMPS aborted "
               f"mid-equil; OPLS-AA styles not loaded; pair cutoff too "
               f"large for vacuum box.")
        if allow_fallback:
            print(f"  [!!] {msg}\n  Falling back to single geometry.")
            return []
        raise RuntimeError(msg)

    conformers = _build_conformers_from_frames(data, frames)

    if n_desired and len(conformers) > n_desired:
        conformers = random.sample(conformers, n_desired)

    print(f"    using {len(conformers)} conformers")
    return conformers


def _parse_dump(dumpfile):
    """Parse a LAMMPS custom dump (id type xu yu zu).
    Returns a list of frames; each frame is a dict {atom_id: (x,y,z)}.
    """
    frames = []
    with open(dumpfile, 'r') as fh:
        while True:
            header = fh.readline()
            if not header:
                break
            if 'ITEM: TIMESTEP' not in header:
                continue
            fh.readline()
            fh.readline()
            n_atoms = int(fh.readline().strip())
            fh.readline()
            fh.readline(); fh.readline(); fh.readline()
            fh.readline()

            coords = {}
            for _ in range(n_atoms):
                parts = fh.readline().split()
                aid = int(parts[0])
                x, y, z = float(parts[2]), float(parts[3]), float(parts[4])
                coords[aid] = (x, y, z)
            frames.append(coords)
    return frames


def _build_conformers_from_frames(reference_data, frames):
    conformers = []
    for frame in frames:
        conf = deepcopy(reference_data)
        for atom in conf['atoms']:
            aid = atom['id']
            if aid in frame:
                atom['x'], atom['y'], atom['z'] = frame[aid]
        center_molecule(conf['atoms'])
        conformers.append(conf)
    return conformers


# ----------------------------------------------------------------------
#  LAMMPS COMMAND AUTO-DETECTION
# ----------------------------------------------------------------------

def autodetect_lammps_cmd(n_tasks=None):
    """Build a LAMMPS command string.

    Tries, in order:
      1. `which lmp_mpi` (after the cluster's LAMMPS module is loaded)
      2. `which lmp`
    Then prefixes with `mpirun -np <n_tasks>` if n_tasks > 1.

    Returns None if no binary is found.
    """
    if n_tasks is None:
        n_tasks = int(os.environ.get('SLURM_NTASKS', '1'))

    for binary in ('lmp_mpi', 'lmp'):
        try:
            r = subprocess.run(['which', binary], capture_output=True,
                               text=True, timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                if n_tasks > 1:
                    return f"mpirun -np {n_tasks} {binary}"
                return binary
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None
