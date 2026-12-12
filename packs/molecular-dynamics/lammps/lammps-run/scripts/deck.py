#!/usr/bin/env python3
"""
deck.py — render a LAMMPS input deck for one mode.

Styles of a real force field come from the system's settings file, then from the
data file itself (its improper_style named after "Improper Coeffs", else that of
its improper coefficient lines), then from molagent.json `lammps_defaults`. The generic
cleanup field is different: it has no charges, no dihedrals and no impropers, so
it declares its own minimal set.
"""

from pathlib import Path


SOFT_PUSH = """
# ---- soft push-off -------------------------------------------------------
# Overlapping atoms cannot be minimised directly: r^-12 at 0.45 A is enormous
# and the first step throws the structure apart. `soft` is finite at r = 0, so
# ramping its prefactor separates atoms gently before the real potential is
# switched on. This is the standard LAMMPS recipe for overlapping systems.
pair_style      soft 3.0
pair_coeff      * * 0.0
variable        prefactor equal ramp(0,{push_max})
fix             push all adapt 1 pair soft a * * v_prefactor
fix             int  all nve/limit 0.05
fix             temp all langevin {temp} {temp} 100.0 {seed}
thermo          {thermo}
run             {push_steps}
unfix           push
unfix           int
unfix           temp
"""


def generic_relax(data, out_data, info, temp=300, seed=48291,
                  push_steps=5000, push_max=60.0, min_steps=20000, thermo=500):
    pair_lines = "\n".join(
        f"pair_coeff      {p['type']} {p['type']} {p['eps']} {p['sigma']}"
        for p in info["pair"])
    return f"""# Geometry cleanup with a generic force field.
# The numbers here are crude by design and never reach a delivered force field:
# only the relaxed coordinates go on, in results/relaxed.mol2.
units           real
atom_style      full
boundary        p p p

pair_style      lj/cut 10.0
bond_style      harmonic
angle_style     harmonic

read_data       {data}
{SOFT_PUSH.format(push_max=push_max, temp=temp, seed=seed,
                  push_steps=push_steps, thermo=thermo)}
# ---- real potential, then minimise ---------------------------------------
pair_style      lj/cut 10.0
{pair_lines}
pair_modify     mix geometric

min_style       cg
minimize        1.0e-6 1.0e-8 {min_steps} {min_steps * 10}

# nocoeff, and deliberately: the numbers above are crude. The coordinates go on
# (results/relaxed.mol2): forcefield-opls writes them into final.lmp and
# final.mol2, and parameterizes them on its DEFERRED route. Writing the numbers
# out would hand someone a file that looks ready to simulate and is not.
write_data      {out_data} nocoeff
print           "RELAX_DONE"
"""


def longest_cutoff(deck_text):
    """The largest cutoff the deck asks for, in angstrom.

    pair_style puts its cutoffs last, after any style-specific arguments, so the
    trailing numbers are the ones that must fit in the box.
    """
    best = None
    for line in deck_text.splitlines():
        t = line.split("#")[0].strip()
        if not t.startswith("pair_style"):
            continue
        nums = []
        for tok in reversed(t.split()[2:]):
            try:
                nums.append(float(tok))
            except ValueError:
                break
        for n in nums:
            if 1.0 < n < 1000.0 and (best is None or n > best):
                best = n
    return best


def load_settings(path):
    """Read a system's own LAMMPS settings.

    lammps_defaults in molagent.json describes a site's usual organic system. It
    cannot describe every system: TIP4P water needs a tip4p pair style, a tip4p
    kspace style and a rigid constraint, and the pair style names the atom, bond
    and angle types of the water, which are properties of one data file rather
    than of a site. Putting that in the global config would make every other run
    wrong.

    So a system may carry its own file. Any `pair_style`, `bond_style`,
    `angle_style`, `dihedral_style`, `improper_style`, `pair_modify`,
    `kspace_style` or `special_bonds` line replaces the configured one, and any
    `fix` line is kept and emitted after read_data. Everything else is ignored,
    including read_data itself -- the deck decides what it reads.
    """
    styles, fixes = {}, []
    for line in Path(path).read_text(errors="replace").splitlines():
        t = line.split("#")[0].strip()
        if not t:
            continue
        head, rest = (t.split(None, 1) + [""])[:2]
        if head in ("pair_style", "bond_style", "angle_style", "dihedral_style",
                    "improper_style", "pair_modify", "kspace_style",
                    "special_bonds", "timestep"):
            styles[head] = rest.strip()
        elif head == "fix":
            fixes.append(t)
    return {"styles": styles, "fixes": fixes}


def data_styles(path):
    """The improper_style of a data file, ({"improper_style": <style>}, how): the style named after "Improper Coeffs"
    (`Improper Coeffs  # cvff`, as forcefield-opls, merge-data and LAMMPS write_data write it), else the number of
    values of its first improper coefficient line, 3 cvff, 2 harmonic; ({}, None) for a file with neither (no
    impropers), or with hybrid, whose sub-styles stand on each coefficient line."""
    with open(path, errors="replace") as f:
        section = None
        for line in f:
            body, _, cmt = line.partition("#")
            head = body.strip()
            if head == "Improper Coeffs":
                w = cmt.split()
                if w and w[0] == "hybrid":
                    return {}, None
                if len(w) == 1:
                    return {"improper_style": w[0]}, "named"
                section = head
                continue
            if section and head:
                if head[0].isalpha():
                    break
                n = len(head.split()) - 1
                style = {3: "cvff", 2: "harmonic"}.get(n)
                return ({"improper_style": style}, f"{n} values") if style else ({}, None)
    return {}, None


def _styles(cfg, override=None):
    d = dict(cfg.get("lammps_defaults") or {})
    d.update((override or {}).get("styles", {}))
    out = []
    for k, fallback in (("pair_style", "lj/cut/coul/long 12.0"),
                        ("bond_style", "harmonic"),
                        ("angle_style", "harmonic"),
                        ("dihedral_style", "nharmonic"),
                        ("improper_style", "cvff")):
        v = d.get(k, fallback)
        # A style set to "none" is omitted: a rigid water has no dihedrals, and
        # declaring a style with no terms makes LAMMPS ask for coefficients.
        if str(v).strip().lower() != "none":
            out.append(f"{k:<15} {v}")
    return "\n".join(out)


def _post_read(cfg, override=None):
    d = dict(cfg.get("lammps_defaults") or {})
    d.update((override or {}).get("styles", {}))
    out = [f"pair_modify     {d.get('pair_modify', 'mix geometric tail yes')}",
           f"kspace_style    {d.get('kspace_style', 'pppm 1.0e-4')}",
           f"special_bonds   {d.get('special_bonds', 'lj/coul 0.0 0.0 0.5')}"]
    # Constraints come from the system's own file. Rigid water is not TIP4P
    # without them -- it becomes a flexible model whose published properties no
    # longer hold.
    out.extend((override or {}).get("fixes", []))
    return "\n".join(out)


def real_relax(data, out_data, cfg, min_steps=20000, thermo=500, override=None):
    return f"""# Minimisation with the molecule's own force field.
units           real
atom_style      full
boundary        p p p

{_styles(cfg, override)}

read_data       {data}
{_post_read(cfg, override)}

thermo          {thermo}
min_style       cg
minimize        1.0e-6 1.0e-8 {min_steps} {min_steps * 10}

# A run's output is the next run's input: write_data keeps the coefficients
# of the input file, so the relaxed file runs nvt or npt as it is.
write_data      {out_data}
print           "RELAX_DONE"
"""


def dynamics(data, out_data, cfg, mode, temp=300.0, press=1.0, steps=100000,
             timestep=1.0, seed=48291, thermo=1000, dump=None, override=None,
             dump_every=None):
    if mode == "npt":
        ens = (f"fix             run all npt temp {temp} {temp} 100.0 "
               f"iso {press} {press} 1000.0")
    else:
        ens = (f"fix             run all nvt temp {temp} {temp} 100.0")
    # The caller's interval, else a hundred frames over the run.
    every = dump_every if dump_every else max(1, steps // 100)
    dumpline = (f"dump            tr all custom {every} {dump} "
                f"id type x y z ix iy iz\ndump_modify     tr sort id"
                if dump else "")
    return f"""# {mode.upper()} equilibration with the molecule's own force field.
units           real
atom_style      full
boundary        p p p

{_styles(cfg, override)}

read_data       {data}
{_post_read(cfg, override)}

timestep        {timestep}
velocity        all create {temp} {seed} mom yes rot yes dist gaussian
{ens}
thermo          {thermo}
thermo_style    custom step temp press pe ke etotal density
{dumpline}

run             {steps}

write_data      {out_data}
write_restart   {restart_of(out_data)}
print           "RUN_DONE"
"""


def restart_of(out_data):
    """the restart file written beside a dynamics result: results/npt.data -> results/npt.restart."""
    return out_data[:-5] + ".restart" if out_data.endswith(".data") else out_data + ".restart"


def equilibrate(data, out_data, cfg, body, thermo=1000, dump=None, dump_every=1000, override=None):
    """a multi-stage equilibration: body is lammps-equilibrate's protocol.body() (velocities, then per stage its
    fix, run and restart file)."""
    dumpline = (f"dump            tr all custom {dump_every} {dump} "
                f"id type x y z ix iy iz\ndump_modify     tr sort id"
                if dump else "")
    return f"""# Multi-stage equilibration (lammps-equilibrate) with the molecule's own force field.
units           real
atom_style      full
boundary        p p p

{_styles(cfg, override)}

read_data       {data}
{_post_read(cfg, override)}

thermo          {thermo}
thermo_style    custom step temp press pe ke etotal density

min_style       cg
minimize        1.0e-6 1.0e-8 20000 200000
# reset_timestep needs no dump defined: the trajectory starts with the stages
reset_timestep  0
{dumpline}

{body}

write_data      {out_data}
write_restart   {restart_of(out_data)}
print           "RUN_DONE"
"""
