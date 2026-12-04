#!/usr/bin/env python3
"""identity.py <structure.mol2> [<source>]

Reads <structure.mol2> the way LigParGen reads its input (RDKit MolFromMol2File, hydrogens
kept) and compares it with <source> as structure-convert reads it: the same elements in the
same order, the same bonds, the same net charge. Without <source> the mol2 is compared with
itself as structure-convert reads it.

Prints USE_FORMULA, USE_CHARGE, USE_SMILES, ATOMS (the counts LigParGen gets), then
VERDICT: PASS or VERDICT: FAIL with the first difference.
Exit 0 PASS, 1 FAIL (the difference, or LigParGen cannot read the mol2), 2 usage error,
3 RDKit not importable.
Needs RDKit: run it where LigParGen runs."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
import molio  # noqa: E402


def fail(msg):
    print("VERDICT: FAIL")
    print("REASON: " + msg)
    return 1


def main(argv):
    if len(argv) not in (1, 2) or not all(os.path.isfile(p) for p in argv):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    mol2 = argv[0]
    src = argv[1] if len(argv) == 2 else mol2
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem.rdMolDescriptors import CalcMolFormula
    except ImportError:
        print("ERROR: RDKit is not importable here; run where LigParGen runs", file=sys.stderr)
        return 3
    RDLogger.DisableLog("rdApp.*")

    fmt = molio.for_read(src)
    if fmt is None:
        return fail("structure-convert cannot read %s" % src)
    try:
        want = molio.read(src, fmt)
    except (ValueError, IndexError, KeyError) as e:
        return fail("structure-convert cannot read %s: %s" % (src, e))

    m = Chem.MolFromMol2File(mol2, removeHs=False)
    if m is None:
        return fail("RDKit, as LigParGen uses it, cannot read %s" % mol2)

    got_el = [a.GetSymbol() for a in m.GetAtoms()]
    want_el = [a.el for a in want.atoms]
    print("USE_FORMULA: " + CalcMolFormula(m))
    print("USE_CHARGE: %d" % Chem.GetFormalCharge(m))
    print("USE_SMILES: " + Chem.MolToSmiles(Chem.RemoveHs(m, sanitize=False)))
    print("ATOMS: %d" % m.GetNumAtoms())
    if len(got_el) != len(want_el):
        return fail("%d atoms in the mol2 as LigParGen reads it, %d in %s" % (len(got_el), len(want_el), src))
    for k, (g, w) in enumerate(zip(got_el, want_el), 1):
        if g != w and {g, w} - {"H", "D", "T"}:
            return fail("atom %d is %s in the mol2 as LigParGen reads it, %s in %s" % (k, g, w, src))
    if "bonds" in want.carries:
        mine = {(min(i, j), max(i, j)) for i, j, _ in want.bonds}
        theirs = {(min(b.GetBeginAtomIdx(), b.GetEndAtomIdx()), max(b.GetBeginAtomIdx(), b.GetEndAtomIdx()))
                  for b in m.GetBonds()}
        if mine != theirs:
            gone, new = sorted(mine - theirs), sorted(theirs - mine)
            pair = lambda p: "%d-%d" % (p[0] + 1, p[1] + 1)
            return fail("bonds differ: %d missing (%s), %d added (%s)" % (
                len(gone), " ".join(pair(p) for p in gone[:6]) or "none",
                len(new), " ".join(pair(p) for p in new[:6]) or "none"))
    if "formal" in want.carries:
        q = sum(a.formal or 0 for a in want.atoms)
        if q != Chem.GetFormalCharge(m):
            return fail("net charge %+d in the mol2 as LigParGen reads it, %+d in %s"
                        % (Chem.GetFormalCharge(m), q, src))
    radicals = sum(a.GetNumRadicalElectrons() for a in m.GetAtoms())
    if radicals:
        return fail("%d unpaired electrons in the mol2 as LigParGen reads it: a bond order or a "
                    "hydrogen is missing" % radicals)
    print("VERDICT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
