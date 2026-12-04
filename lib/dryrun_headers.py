#!/usr/bin/env python3
"""dryrun_headers.py - render the job headers of skills as the skills render them, for /molagent:init's dry run.

  python3 lib/dryrun_headers.py OUTDIR RENDER...     (MOLAGENT_EFFECTIVE_CONFIG names the config)

Standard library only; imports only skill modules that are standard library too. For each RENDER name of
lib/dryrun_headers.json it writes OUTDIR/<name>.sh and prints one JSON line {render, script, args, error}: args are
the sbatch options the skill adds on its command line. Nothing is submitted here.
"""
import json
import os
import sys
from string import Template

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def skill(name):
    from molagent_paths import skill_dir
    return str(skill_dir(name))


def dft_charges_com(out):
    d = os.path.join(skill("dft-charges-v2"), "scripts")
    sys.path.insert(0, d)
    import molagent_config as mc
    import dft_charges
    with open(dft_charges.BUILD_COM, encoding="utf-8") as fh:
        text = fh.read()
    args = ["--output=%s/build_com.job.out" % out] + dft_charges.slurm_args(mc.slurm_defaults())
    return text, args


def dihedral_lammps(out):
    d = os.path.join(skill("dihedral-fit-pipeline"), "scripts", "lib")
    sys.path.insert(0, d)
    import lammps_runner as lr
    text = Template(lr.SLURM_TEMPLATE).substitute(
        name="dryrun", angle_list="0.0", n_angles=1, slurm_partition_block=lr._slurm_partition_block(),
        module_block=lr._module_block(), lammps_fallback=lr._lammps_fallback())
    return text, []


RENDERS = {"dft_charges_com": dft_charges_com, "dihedral_lammps": dihedral_lammps}


def main(argv):
    if len(argv) < 3:
        sys.stderr.write(__doc__)
        return 2
    out = os.path.abspath(argv[1])
    os.makedirs(out, exist_ok=True)
    for name in argv[2:]:
        rec = {"render": name, "script": None, "args": [], "error": None}
        try:
            fn = RENDERS[name]
            text, args = fn(out)
            path = os.path.join(out, name + ".sh")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            rec.update(script=path, args=args)
        except SystemExit as e:
            rec["error"] = str(e)
        except Exception as e:  # noqa: BLE001 - every failure is named, the next one still renders
            rec["error"] = "%s: %s" % (type(e).__name__, e)
        print(json.dumps(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
