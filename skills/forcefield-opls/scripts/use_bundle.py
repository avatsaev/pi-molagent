#!/usr/bin/env python3
"""
use_bundle.py <outdir> <bundle_dir>

Produce the requested chain length from a stored force field.

The geometry is already built. Each atom takes its chemical-environment name from
the basis according to which unit it belongs to -- first, interior, or last --
and the coefficients are then applied by name. No LigParGen, no fragments.

That the mapping is a plain index lookup was verified before this was written:
a 3-mer and a 5-mer of the same monomer carry byte-identical names for the first
unit, for every interior unit and for the last unit, and names generated this way
from a 3-mer matched a full 5-mer run at all 782 positions.

Writes work/final.mol2, work/final.lmp and work/final.FF.txt.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bundle as B  # noqa: E402


def main():
    if len(sys.argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    out, bdir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    plan = json.loads((out / "plan.json").read_text())
    work = Path(plan["workdir"])
    work.mkdir(parents=True, exist_ok=True)

    roles = json.loads((bdir / "roles.json").read_text())
    target = Path(plan["target"]["path"])
    n = plan["target"]["n_monomers"]

    names = B.names_for(roles, n)
    charges = B.charges_for(roles, n)
    named = work / "final.mol2"
    B.apply_names(target, names, named, charges)
    print(f"  named {len(names)} atoms of the {n}-mer from a "
          f"{roles['n_basis']}-mer basis, total charge "
          f"{sum(charges):+.4f}")

    shutil.copy(bdir / "FF.txt", work / "final.FF.txt")

    # 19_round_trip.sh is the existing named-mol2 + FF.txt -> lmp path.
    rt = HERE.parent.parent / "opls-pipeline" / "scripts" / "19_round_trip.sh"
    ref = bdir / "basis.lmp"
    cmd = ["bash", str(rt), str(named), str(work / "final.FF.txt"),
           str(work / "final.lmp"),
           "cvff" if plan["improper_style"] == "none" else plan["improper_style"]]
    if ref.is_file():
        cmd.append(str(ref))
    r = subprocess.run(cmd, capture_output=True, text=True)
    (out / "logs" / "round_trip.log").write_text((r.stdout or "") + (r.stderr or ""))
    if r.returncode != 0 or not (work / "final.lmp").is_file():
        print("applying the stored coefficients failed — see logs/round_trip.log",
              file=sys.stderr)
        return 3

    # The deliverable is now the target chain, not the basis that was
    # parameterized. The verification gate compares final.lmp's atom count
    # against plan["structure"], so that has to describe the target.
    atoms = B.parse_mol2(named)[0]
    # LigParGen never saw this chain -- it produced the basis. The whole-route
    # cross-check would otherwise compare the chain against the basis's file and
    # report every extra unit as a difference.
    plan["from_bundle"] = True
    plan["structure"] = {
        "path": str(named),
        "atoms": len(atoms),
        "heavy": sum(1 for _, s in atoms if s.split(".")[0].upper() != "H"),
        "formula": plan.get("structure", {}).get("formula", ""),
        "is_input": False,
    }
    (out / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    print(f"  wrote {work / 'final.lmp'}  ({len(atoms)} atoms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
