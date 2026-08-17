#!/usr/bin/env python3
"""
deck.py — render a LAMMPS input deck for one mode.

Styles come from molagent.json `lammps_defaults` for a real force field, so a
run here uses the same potential the rest of the package assumes. The generic
cleanup field is different: it has no charges, no dihedrals and no impropers, so
it declares its own minimal set.
"""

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
# The numbers here are crude by design and are never delivered: they exist only
# to separate atoms so the geometry can be parameterized properly afterwards.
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

write_data      {out_data} nocoeff
print           "RELAX_DONE"
"""


def _styles(cfg):
    d = (cfg.get("lammps_defaults") or {})
    return "\n".join(f"{k:<15} {v}" for k, v in (
        ("pair_style", d.get("pair_style", "lj/cut/coul/long 12.0")),
        ("bond_style", d.get("bond_style", "harmonic")),
        ("angle_style", d.get("angle_style", "harmonic")),
        ("dihedral_style", d.get("dihedral_style", "nharmonic")),
        ("improper_style", d.get("improper_style", "harmonic")),
    ))


def _post_read(cfg):
    d = (cfg.get("lammps_defaults") or {})
    out = [f"pair_modify     {d.get('pair_modify', 'mix geometric tail yes')}",
           f"kspace_style    {d.get('kspace_style', 'pppm 1.0e-4')}",
           f"special_bonds   {d.get('special_bonds', 'lj/coul 0.0 0.0 0.5')}"]
    return "\n".join(out)


def real_relax(data, out_data, cfg, min_steps=20000, thermo=500):
    return f"""# Minimisation with the molecule's own force field.
units           real
atom_style      full
boundary        p p p

{_styles(cfg)}

read_data       {data}
{_post_read(cfg)}

thermo          {thermo}
min_style       cg
minimize        1.0e-6 1.0e-8 {min_steps} {min_steps * 10}

write_data      {out_data} nocoeff
print           "RELAX_DONE"
"""


def dynamics(data, out_data, cfg, mode, temp=300.0, press=1.0, steps=100000,
             timestep=1.0, seed=48291, thermo=1000, dump=None):
    if mode == "npt":
        ens = (f"fix             run all npt temp {temp} {temp} 100.0 "
               f"iso {press} {press} 1000.0")
    else:
        ens = (f"fix             run all nvt temp {temp} {temp} 100.0")
    dumpline = (f"dump            tr all custom {max(1, steps // 100)} {dump} "
                f"id type x y z ix iy iz\ndump_modify     tr sort id"
                if dump else "")
    return f"""# {mode.upper()} equilibration with the molecule's own force field.
units           real
atom_style      full
boundary        p p p

{_styles(cfg)}

read_data       {data}
{_post_read(cfg)}

timestep        {timestep}
velocity        all create {temp} {seed} mom yes rot yes dist gaussian
{ens}
thermo          {thermo}
thermo_style    custom step temp press pe ke etotal density
{dumpline}

run             {steps}

write_data      {out_data} nocoeff
print           "RUN_DONE"
"""
