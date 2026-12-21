#!/usr/bin/env python3
"""
opls_plan.py — the deterministic half of forcefield-opls.

Everything here is pure stdlib and runs on the login node in seconds, inside
RULE #0. It parses the input, optionally builds an N-mer, sanitizes, validates,
decides the route, carves the fragments, and writes plan.json.

Nothing is submitted. Nothing is guessed. If a required fact is missing, the
run stops with NEED: lines and exit code 10.

  opls_plan.py render <plan.json>                  the plan as the user reads it (PLAN.txt)
  opls_plan.py carve <design.json> <workdir>       carve every fragment of design.json, write carved.json
  opls_plan.py redesign <plan.json> [--force-fragment]   design and carve again in the job, with the
                                              plan's fragment options; updates plan.json

Exit codes
  0   PLANNED       — plan.json written, ready for `run`
  2   usage error
  3   input invalid — bad mol2, failed validation, failed cut preflight
  4   config incomplete — a molagent.json key the run cannot proceed without
  5   environment   — a sibling skill script is missing
  10  NEEDS_INPUT   — a question for the user; nothing was carved or submitted
"""

import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
from molio.mol2_rows import rows as mol2_rows  # noqa: E402
from molio import elements  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ff_steps import IMPROPER_OPTIONS  # noqa: E402

SCHEMA = 1

# The LAMMPS settings of each water model in data/water/ (the pair_style qdist is the model's own).
WATER_SETTINGS = {"tip4p": "settings.lammps", "tip4p-2005": "settings_tip4p-2005.lammps"}

# The SYBYL atom types of the Tripos list that are no bare element symbol. A bare element symbol in
# its exact case (C, H, Cl, Na, ...) is a SYBYL type too. LigParGen reads each element from the type.
SYBYL_TYPES = {"C.3", "C.2", "C.1", "C.ar", "C.cat", "N.3", "N.2", "N.1", "N.ar", "N.am", "N.pl3", "N.4",
               "O.3", "O.2", "O.co2", "O.spc", "O.t3p", "S.3", "S.2", "S.O", "S.O2", "S.o", "S.o2", "P.3",
               "H.spc", "H.t3p", "LP", "Du", "Du.C", "Any", "Hal", "Het", "Hev", "Cr.th", "Cr.oh", "Co.oh"}

# The route is decided by 08_auto_design.py and by nothing
# here: this skill reports that decision rather than predicting it, so there is
# one place to change if the limit ever moves. The limit is on TOTAL atoms,
# hydrogens included, because that is what the designer counts and what BOSS
# actually chokes on. If the whole attempt still fails at run time, the job
# refragments and carries on without asking.
# Bridge growth radius. Every value is tried and the largest that passes is used,
# so the bridge is never smaller than it needs to be. 8 is 08_auto_design.py's own
# default, so a molecule that already worked keeps exactly the design it had.
#
# Stepping down is safe because 04_preflight_cuts.py verifies COVERAGE
# independently of size: too small a bridge loses angles and fails preflight. So
# any radius that passes is a complete design, not a cheaper one.
BRIDGE_RADII = [8, 7, 6, 5, 4, 3]

# One LigParGen/BOSS call is ~40 s on a 187-atom molecule. These are deliberately
# generous: the whole pipeline is one serial job, and a job that dies on walltime
# wastes far more than an over-request.
WALL_BASE_MIN = 25
WALL_PER_FRAG_MIN = 15
WALL_CAP_MIN = 600


class Need(Exception):
    """A question only the user can answer. Carries the exact text to relay."""

    def __init__(self, *lines):
        super().__init__(lines[0] if lines else "")
        self.lines = list(lines)


def die(code, *msg):
    for m in msg:
        print(m, file=sys.stderr)
    sys.exit(code)


# ── mol2 parsing (stdlib, no chemistry libraries) ────────────────────────────

def parse_mol2_atoms(path):
    """Return [(id, name, element)] of the mol2's atoms; the element is the part of the SYBYL type
    before the dot ('C.ar' -> 'C'), not the atom name, which is ambiguous ('CL2')."""
    return [(a["id"], a["name"], a["type"].split(".")[0]) for a in mol2_rows(path)[0]]


def unknown_bonds(path):
    """[(bond id, atom id, atom name, atom id, atom name)] of the mol2's bonds of order 'un' (unknown)."""
    atoms, bonds = mol2_rows(path)
    name = {a["id"]: a["name"] for a in atoms}
    return [(b["id"], b["a"], name.get(b["a"], "?"), b["b"], name.get(b["b"], "?"))
            for b in bonds if b["order"].lower() == "un"]


def non_sybyl(path):
    """[(atom id, type)] of the atoms of a mol2 whose type is no SYBYL type."""
    return [(a["id"], a["type"]) for a in mol2_rows(path)[0]
            if a["type"] not in SYBYL_TYPES and (a["type"] not in elements.Z or a["type"] == elements.DUMMY)]


def formula_of(atoms):
    """Hill notation: C first, H second, then the rest alphabetically."""
    counts = {}
    for _, _, el in atoms:
        el = el.capitalize()
        counts[el] = counts.get(el, 0) + 1
    order = ([e for e in ("C", "H") if e in counts]
             + sorted(e for e in counts if e not in ("C", "H")))
    return "".join(e + (str(counts[e]) if counts[e] > 1 else "") for e in order)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ── config ───────────────────────────────────────────────────────────────────

def load_config():
    p = os.environ.get("MOLAGENT_EFFECTIVE_CONFIG", "")
    if not p:
        die(4,
            "ERROR: MOLAGENT_EFFECTIVE_CONFIG is not set.",
            "       This skill reads the scheduler and LigParGen paths from site.json and molagent.json",
            "       and never hardcodes them. Run this from inside pi.",
            "       If molagent has never been configured: /molagent:init --global")
    if not os.path.isfile(p):
        die(4, f"ERROR: molagent.json not found at MOLAGENT_EFFECTIVE_CONFIG={p}",
               "       Run /molagent:doctor.")
    try:
        with open(p) as fh:
            return json.load(fh), p
    except json.JSONDecodeError as e:
        die(4, f"ERROR: {p} is not valid JSON: {e}")


def dig(cfg, *keys, default=None):
    cur = cfg
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
        if cur is None:
            return default
    return cur


# ── name / resname ───────────────────────────────────────────────────────────

def safe_name(s):
    return re.sub(r"[^A-Za-z0-9_-]", "_", s)


def derive_resname(molname):
    letters = re.sub(r"[^A-Za-z0-9]", "", molname).upper()
    return (letters[:3] + "XXX")[:3] if letters else "MOL"


# ── subprocess helper ────────────────────────────────────────────────────────

def run(cmd, logpath=None, cwd=None, env=None):
    """Run a command, tee its output to logpath. Returns (rc, combined output)."""
    r = subprocess.run([str(c) for c in cmd], capture_output=True,
                       text=True, cwd=cwd, env=env)
    out = (r.stdout or "") + (r.stderr or "")
    if logpath:
        Path(logpath).write_text(out)
    return r.returncode, out


# ── the plan ─────────────────────────────────────────────────────────────────

def build_argparser():
    ap = argparse.ArgumentParser(allow_abbrev=False,
        prog="opls.sh plan",
        description="Plan an OPLS-AA force-field build. Submits nothing.")
    ap.add_argument("input", help="structure file (.mol2)")
    ap.add_argument("outdir", help="output directory (created if absent)")

    ap.add_argument("--name", default=None,
                    help="molecule name (default: input basename)")
    ap.add_argument("--resname", default=None,
                    help="3-character residue code (default: derived from name)")
    ap.add_argument("--charge-model", default=None,
                    choices=["CM1A", "CM1A-LBCC"])
    ap.add_argument("--opt", type=int, default=None, choices=[0, 1, 2, 3],
                    help="BOSS optimization level (default 0: single point)")
    # cvff unless the user names harmonic
    ap.add_argument("--improper-style", default=None, choices=list(IMPROPER_OPTIONS),
                    help="cvff (default: LigParGen's impropers, K d n) or harmonic (the same impropers, "
                         "K_h = 2 K, chi0 = 180)")

    # Polymer mode. All three are required together; RULE #3 means head and
    # tail have exactly one legitimate source, the user, so there is no
    # detection path here and none will be added.
    ap.add_argument("--head", type=int, default=None,
                    help="polymerization HEAD atom id (1-based). From the user only.")
    ap.add_argument("--tail", type=int, default=None,
                    help="polymerization TAIL atom id (1-based). From the user only.")
    ap.add_argument("--n-monomers", type=int, default=None,
                    help="chain length; triggers polymer mode with --head/--tail")
    ap.add_argument("--regio", default="ht", choices=["ht", "alt", "random"])
    ap.add_argument("--tacticity", default="iso", choices=["iso", "syn", "atac"])
    ap.add_argument("--junction-dihedral", type=float, default=180.0)
    ap.add_argument("--seed", type=int, default=42)

    ap.add_argument("--confirm-perceived", action="store_true",
                    help="the user has confirmed the bond orders perceived from a "
                         "format that carries none (pdb/xyz) or a mol2 with bonds of order un")
    ap.add_argument("--force-fragment", action="store_true",
                    help="fragment even if the molecule fits the whole route")
    ap.add_argument("--water-model", choices=("tip4p", "tip4p-2005"), default="tip4p",
                    help="which water model to hand over; TIP4P is what OPLS-AA "
                         "was parameterized alongside")
    ap.add_argument("--accept-contacts", action="store_true",
                    help="build even though atoms in the chain overlap")
    ap.add_argument("--fresh-bundle", action="store_true",
                    help="ignore any stored force field for this monomer and "
                         "parameterize a new basis oligomer")
    ap.add_argument("--bridge-radius", type=int, default=None,
                    help="pin the bridge growth radius instead of searching for "
                         "the largest that passes preflight")
    ap.add_argument("--allow-ring-cuts", action="store_true",
                    help="use a design that cuts ring bonds, after the user agreed to the bonds "
                         "the plan named")
    ap.add_argument("--max-fragment-atoms", type=int, default=None,
                    help="cap on carved fragment size; lower it to force a small "
                         "molecule down the fragmented route (whole-vs-fragmented test)")
    return ap


def resolve_skill_paths():
    here = Path(__file__).resolve().parent
    p = {
        "skill": here.parent,
        "opls": here,
        "poly": skill_dir("polymer-builder") / "scripts" / "build_polymer.py",
        "ligpargen": here / "parameterize.sh",
    }
    required = [
        p["opls"] / "ff_design.py",
        p["opls"] / "finalize.py",
        p["poly"],
        p["ligpargen"],
    ]
    missing = [str(x) for x in required if not x.exists()]
    if missing:
        die(5, "ERROR: this skill depends on sibling skills that are not installed:",
               *("       missing: " + m for m in missing),
               "       Do not copy or substitute scripts. Report this to the user.")
    return p


def decide_mode(args):
    """AS-IS unless all three polymer flags are present. Never derived.

    Deciding that a file 'looks like a monomer' would itself be a derivation of
    the polymerization sites, which RULE #3 forbids. So the rule is mechanical
    and depends only on which flags were typed.
    """
    given = {"--head": args.head, "--tail": args.tail,
             "--n-monomers": args.n_monomers}
    present = [k for k, v in given.items() if v is not None]

    if not present:
        return "as-is", None

    if len(present) < 3:
        missing = [k for k, v in given.items() if v is None]
        raise Need(
            "This is a partial polymer request: " + ", ".join(present)
            + " given, " + ", ".join(missing) + " missing.",
            "",
            "Ask the user for the missing values and wait for an answer. Use this wording:",
            "",
            '  "I need the two polymerization sites as 1-based atom ids from this',
            '   monomer, plus the chain length. Give HEAD and TAIL as two integers',
            '   and N as the number of repeat units. Each site may be the dangling',
            '   terminal H, or the heavy atom it is bonded to."',
            "",
            "Do not derive, detect, suggest or guess HEAD and TAIL — not from charges,",
            "atom ordering, bond orders, symmetry, a structural analysis, or a polymer",
            "you recognise. No tool in this package determines them.",
            "",
            "Then re-run plan with all three: --head <id> --tail <id> --n-monomers <N>")

    if args.n_monomers < 1:
        raise Need(f"--n-monomers must be 1 or greater (got {args.n_monomers}).")
    return "polymer", {
        "head": args.head, "tail": args.tail, "n_monomers": args.n_monomers,
        "regio": args.regio, "tacticity": args.tacticity,
        "junction_dihedral": args.junction_dihedral, "seed": args.seed,
    }


# A basis needs a real interior unit, so at least 3. It also needs to be long
# enough that an interior unit's atom typing is not contaminated by the terminal
# caps -- typing looks a few bonds out, and on a short monomer a 3-mer's middle
# unit can still see the ends. 150 atoms is the floor used here.
BASIS_MIN_UNITS = 3
BASIS_MIN_ATOMS = 150


def basis_units(monomer_atoms):
    n = BASIS_MIN_UNITS
    while (monomer_atoms - 2) * n + 2 < BASIS_MIN_ATOMS:
        n += 1
    return n


# A polymer whose basis is larger than the whole-molecule limit is built from
# stand-ins (polymer.py design): whole-molecule LigParGen runs of pieces of the chain,
# every term copied from a piece in which its atoms have the same surroundings.
STANDIN_ABOVE = 200


def step_standin(paths, src, work, logs, units, ends=()):
    """Choose stand-ins for src. Returns (design, []) or (None, reason lines)."""
    design_json = work / "design.json"
    cmd = ["python3", paths["skill"] / "scripts" / "polymer.py", "design", src, design_json]
    if units:
        cmd.append("--units")
    if ends:
        cmd += ["--ends", ",".join(str(e) for e in ends)]
    rc, txt = run(cmd, logs / "standin_design.log")
    lines = [ln for ln in txt.strip().splitlines() if ln.strip()]
    if rc != 0 or not design_json.exists():
        return None, lines
    design = json.loads(design_json.read_text())
    return (design, []) if design.get("standins") else (None, lines)


def fragment_options(args):
    """True when the user set the fragmented route; stand-ins are then not used."""
    return (args.force_fragment or args.max_fragment_atoms is not None
            or args.bridge_radius is not None)


def chain_ends(built_mol2, monomer_mol2, head, tail):
    """The heavy atoms carrying the two terminal H of a chain built by build_polymer.py from
    <monomer_mol2>: in the first and in the last unit, the parent of HEAD or of TAIL that is bonded to no
    other unit. The builder writes each unit as a block in the monomer's atom order (its residue id is
    the unit's number) and drops only junction H, so the k-th heavy atom of a block is the monomer's
    k-th heavy atom; HEAD and TAIL are each the terminal H or the atom it is bonded to."""
    m_atoms, m_bonds = mol2_rows(monomer_mol2)
    el = {a["id"]: a["type"].split(".")[0] for a in m_atoms}
    nbr = collections.defaultdict(set)
    for b in m_bonds:
        nbr[b["a"]].add(b["b"])
        nbr[b["b"]].add(b["a"])

    def parent(i):
        if el[i] != "H":
            return i
        return next(j for j in sorted(nbr[i]) if el[j] != "H")
    heavy = [a["id"] for a in m_atoms if el[a["id"]] != "H"]
    rank = [heavy.index(parent(head)), heavy.index(parent(tail))]
    atoms, bonds = mol2_rows(built_mol2)
    res = {a["id"]: a["resid"] for a in atoms}
    other = collections.defaultdict(set)
    for b in bonds:
        if res[b["a"]] != res[b["b"]]:
            other[b["a"]].add(res[b["b"]])
            other[b["b"]].add(res[b["a"]])
    ends = set()
    for u in (min(res.values()), max(res.values())):
        block = [a["id"] for a in atoms if res[a["id"]] == u and a["type"].split(".")[0] != "H"]
        ends |= {block[k] for k in rank if not other[block[k]]}
    return sorted(ends)


def plan_standin(outdir, plan, design, struct, cfg, resname, work, ident_src, n_units):
    """Write the plan of a stand-in run. The job carves the stand-ins from <struct>, a chain as built, and
    relaxes a chain with overlapping atoms for final.lmp only; the design is topology only."""
    atoms = parse_mol2_atoms(struct)
    plan["route"] = "standin"
    plan["route_reason"] = (f"{len(atoms)} atoms; {len(design['standins'])} whole-molecule "
                            f"stand-ins match every term to {design['K']} bonds")
    plan["structure"] = {"path": str(struct), "atoms": len(atoms),
                         "heavy": sum(1 for _, _, e in atoms if e.upper() != "H"),
                         "formula": formula_of(atoms), "is_input": False}
    plan["standin"] = {"K": design["K"], "cap": design["cap"],
                       "classes": design["classes"], "identity_source": str(ident_src),
                       "charge_multiplier": n_units}
    plan["fragments"] = [dict(name=s["name"], atoms=s["atoms"], n_cuts=s["cuts"],
                              resname=f"{resname[0]}{i:02d}", units=s["units"],
                              real_chains=s["real_chains"])
                         for i, s in enumerate(design["standins"])]
    plan["design_json"] = str(work / "design.json")
    plan["slurm"] = resolve_slurm(cfg, len(plan["fragments"]))
    plan["workdir"] = str(work)
    (outdir / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    write_state(outdir, "PLANNED", f"route=standin, {len(plan['fragments'])} stand-in(s)")
    print("STATE=PLANNED")
    print(f"PLAN_JSON={outdir / '.job' / 'plan.json'}")
    return 0


def route_reason(design_txt, route, args, n_atoms):
    """Quote the designer's own DECISION line. It owns the threshold; repeating
    the number here would create a second copy to keep in step with it."""
    m = re.search(r"^DECISION:\s*(.+)$", design_txt, re.M)
    said = m.group(1).strip() if m else route
    if args.force_fragment:
        cap = (f", fragment cap {args.max_fragment_atoms}"
               if args.max_fragment_atoms else "")
        return f"--force-fragment was given{cap}; designer said: {said}"
    return f"{n_atoms} atoms; designer said: {said}"


def resolve_structure_source(src, outdir, args):
    """Return (mol2 to work from, provenance dict).

    A .mol2 is used directly, unless a bond has the order 'un' (unknown): LigParGen
    reads such a bond as one with no order. That mol2, and anything that is not a
    mol2, has to come through `prep`, which runs OpenBabel and RDKit in a scheduler
    job because neither may run on a login node; for the mol2 it perceives every
    bond order from the geometry.

    Conversion targets mol2 and never xyz. xyz carries no bonds at all, and
    bond orders are what LigParGen types from, what VMD builds angles,
    dihedrals and impropers from, and what the identity check compares. Going
    through xyz would discard the only thing that matters here.
    """
    prep_path = Path(outdir) / "prep.json"

    un = unknown_bonds(src) if src.suffix.lower() == ".mol2" else []
    if src.suffix.lower() == ".mol2" and not un:
        return src, {"source_format": "mol2", "converted": False,
                     "bond_orders": "read", "prep": None}

    if un and not prep_path.is_file():
        raise Need(
            f"This mol2 has {len(un)} bond(s) of order 'un' (unknown), which LigParGen reads as",
            "a bond with no order, so the job would stop at its identity check:",
            *[f"    bond {i}: atoms {a} {na} and {b} {nb}" for i, a, na, b, nb in un[:10]],
            *([f"    and {len(un) - 10} more"] if len(un) > 10 else []),
            "",
            "Its bond orders are worked out from the geometry instead, as for a pdb or xyz",
            "file. That needs OpenBabel and RDKit, which may not run on a login node, so it",
            "happens in a short scheduler job.",
            "",
            "Run this, wait for it to finish, then re-run plan unchanged:",
            "",
            f"    opls.sh prep {src} {outdir}",
            "",
            "Nothing was submitted by this command.")

    if not prep_path.is_file():
        raise Need(
            f"This input is a '{src.suffix.lstrip('.')}' file, not a mol2, so it has to be",
            "converted first. That needs OpenBabel and RDKit, which may not run on a",
            "login node, so it happens in a short scheduler job.",
            "",
            "Run this, wait for it to finish, then re-run plan unchanged:",
            "",
            f"    opls.sh prep {src} {outdir}",
            "",
            "Nothing was submitted by this command.")

    prep = json.loads(prep_path.read_text())
    if prep.get("source", {}).get("sha256") != sha256_of(src):
        raise Need(
            "The prepared file in this directory came from a different input, or the",
            "input has changed since it was prepared.",
            f"    prepared from : {prep.get('source', {}).get('path')}",
            f"    asked for now : {src}",
            "",
            "Re-run prep on the current file:",
            f"    opls.sh prep {src} {outdir}")

    mol2 = Path(prep["mol2"])
    if not mol2.is_file():
        raise Need(f"prep.json points at {mol2}, which does not exist.",
                   f"Re-run:  opls.sh prep {src} {outdir}")

    prov = {"source_format": prep["source"]["format"],
            "converted": prep["converted"],
            "bond_orders": prep["bond_orders"],
            "prep": str(prep_path),
            "formula": prep.get("formula"),
            "net_charge": prep.get("net_charge"),
            "smiles": prep.get("smiles"),
            "hydrogens": prep.get("hydrogens")}

    # Formats without bond orders had them inferred from geometry. That is
    # invented chemistry: the InChI cross-check only proves the two toolkits
    # agreed, and two toolkits can agree on the same wrong answer. So the user
    # confirms the molecule before any compute is spent on it.
    if prep["bond_orders"] in ("perceived", "unknown") and not args.confirm_perceived:
        unknown = prep["bond_orders"] == "unknown"
        nh = prep.get("hydrogens", 0)
        raise Need(
            (f"This input is a '{prep['source']['format']}' file. This skill does not know "
             f"whether that format carries bond orders,"
             if unknown else
             "This input is a 'mol2' file with bonds of order 'un' (unknown)."
             if prep["source"]["format"] == "mol2" else
             f"This input is a '{prep['source']['format']}' file, which carries no bond orders."),
            ("so they may have been read from the file or inferred from the geometry."
             if unknown else
             "They were PERCEIVED from the geometry, not read from the file."),
            "",
            "Show the user exactly this and ask whether it is the molecule they mean:",
            "",
            f"    formula     {prep.get('formula')}",
            f"    net charge  {prep.get('net_charge')}",
            f"    atoms       {prep.get('atoms')} total, {nh} hydrogen"
            + ("  <-- NO HYDROGENS: the file has none and none were added" if nh == 0 else ""),
            f"    SMILES      {prep.get('smiles')}",
            "",
            "    converted file: " + str(mol2),
            "",
            "RDKit and OpenBabel agreed on this, but agreement is not proof: both can",
            "perceive the same wrong bond orders from the same geometry. Aromatic rings,",
            "conjugated backbones and carboxylates are where it goes wrong.",
            "",
            "Only once the user has confirmed it, re-run plan with --confirm-perceived")
    return mol2, prov


def is_water(atoms):
    """One oxygen, two hydrogens, nothing else."""
    els = sorted(e.upper() for _, _, e in atoms)
    return els == ["H", "H", "O"]


def improper_sites(mol2):
    """How many impropers this structure will have: LigParGen puts one on every C and N with exactly three bonded
    neighbours.

    Counted on the input rather than the built chain because polymerisation does
    not create such atoms: removing a terminal hydrogen and forming a bond in its
    place leaves the neighbour count where it was.
    """
    atoms, bonds = mol2_rows(mol2)
    element = {a["id"]: a["type"].split(".")[0] for a in atoms}
    deg = collections.Counter()
    for b in bonds:
        deg[b["a"]] += 1
        deg[b["b"]] += 1
    return sum(1 for a in deg if deg[a] == 3 and element.get(a) in ("C", "N"))


def resolve_improper_style(args, n_impropers=None):
    """(improper option, its source): the user's, else none for a molecule without impropers, else cvff."""
    if args.improper_style:
        return args.improper_style, "user"
    if n_impropers == 0:
        return "none", "derived"
    return "cvff", "default"



# ── state on disk (never in the agent's shell) ───────────────────────────────

def write_state(outdir, state, detail=""):
    d = Path(outdir) / ".job"
    d.mkdir(parents=True, exist_ok=True)
    (d / "STATE").write_text(state + "\n")
    (d / "STATE.detail").write_text(detail.strip() + "\n")


def emit_needs(outdir, plan, need_lines):
    # A need may carry an embedded table; split it so every printed line keeps
    # the NEED: prefix and the block stays copy-pasteable to the user.
    need_lines = [ln for block in need_lines for ln in str(block).split("\n")]
    plan["needs"] = need_lines
    (Path(outdir) / ".job").mkdir(parents=True, exist_ok=True)
    (Path(outdir) / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    write_state(outdir, "NEEDS_INPUT", need_lines[0] if need_lines else "")
    print("STATE=NEEDS_INPUT")
    print("")
    for ln in need_lines:
        print(("NEED: " + ln) if ln else "NEED:")
    print("")
    print("Nothing was submitted. Ask the user the question above, verbatim,")
    print("then re-run plan with their answer.")
    sys.exit(10)


# ── pipeline steps (all pure stdlib, all login-safe) ─────────────────────────

def step_sanitize(paths, src, work, logs):
    """Materials Studio writes O.co2 on ester oxygens, which crashes RDKit
    inside LigParGen."""
    out = work / (Path(src).stem + ".sanitized.mol2")
    rc, txt = run(["python3", paths["opls"] / "ff_design.py", "00_sanitize_sybyl.py", src, out],
                  logs / "sanitize.log")
    if rc != 0 or not out.exists():
        die(3, "ERROR: mol2 sanitize failed.", txt.rstrip(),
               f"       see {logs / 'sanitize.log'}")
    return out


def step_polymer(paths, monomer, poly, work, logs, n_units, suffix=None):
    """Build the N-mer once, with the parameters shown in the plan.

    One build, not a search over tacticity, dihedral or seed. Overlaps at a
    junction are relaxed by MD; their count is reported in the plan so the user
    decides.
    """
    tag = suffix or f"{n_units}mer"
    prefix = work / f"{Path(monomer).stem}_{tag}"
    cmd = ["python3", paths["poly"], monomer,
           "--head", poly["head"], "--tail", poly["tail"],
           "--n-monomers", n_units,
           "--regio", poly["regio"], "--tacticity", poly["tacticity"],
           "--junction-dihedral", poly["junction_dihedral"], "--seed", poly["seed"],
           "--output-prefix", prefix]
    rc, txt = run(cmd, logs / f"polymer_build{'_' + suffix if suffix else ''}.log")
    built = Path(str(prefix) + ".mol2")
    if rc != 0 or not built.exists():
        die(3, "ERROR: polymer build failed.", txt.rstrip(),
               f"       see {logs / 'polymer_build.log'}",
               "       HEAD and TAIL come from the user; if they are wrong the build",
               "       can still succeed with wrong chemistry. Re-check them with the user.")
    # build_polymer.py prints the class breakdown only when there ARE close
    # contacts, and a different line when there are none. Distinguish "clean"
    # from "the builder said nothing I recognise" -- they are not the same, and
    # reporting the second as the first would claim a check that never ran.
    # The builder's own check is a flat 0.9 A on every pair, ignoring elements
    # and ignoring whether the pair is bonded. Run the element-aware one, which
    # separates "perception would call this a bond" from "this is merely tight".
    import check_contacts
    poly["contacts"] = check_contacts.check(built)

    c = poly["contacts"]
    poly["overlaps"] = len(c.get("fused") or []) + len(c.get("clashes") or [])
    poly["built_mol2"] = str(built)
    return built


RING_ENV = {}   # {"OPLS_RING_CUTS": "allow"} while ring cuts are allowed


def _env(extra=None):
    """The environment of a design or preflight run: the ring-cut switch and the given values."""
    if not RING_ENV and not extra:
        return None
    return dict(os.environ, **RING_ENV, **(extra or {}))


def _design_once(paths, src, work, logs, force_fragment, max_fragment_atoms, radius):
    design_json = work / "design.json"
    cmd = ["python3", paths["opls"] / "ff_design.py", "08_auto_design.py", src, design_json,
           "--radius", radius]
    if force_fragment:
        cmd.append("--force-fragment")
    env = _env({"OPLS_FRAG_HARDCAP": str(max_fragment_atoms)} if max_fragment_atoms else None)
    rc, txt = run(cmd, logs / "design.log", env=env)
    return rc, txt, design_json


def _coverage(preflight_txt):
    out = {}
    for kind in ("ATOM", "BOND", "ANGLE"):
        m = re.search(rf"^# {kind} COVERAGE: (\d+)/(\d+)", preflight_txt, re.M)
        if m:
            out[kind.lower()] = (int(m.group(1)), int(m.group(2)))
    return out


def _classify(preflight_txt, design_rc, design_txt):
    """Summarise one attempt.

    A design can fail for more than one reason at once -- a bridge that is over
    the size cap AND a few terms that no fragment covers. Reporting only the
    first one found hides half of what is wrong, and the reader draws the wrong
    conclusion about whether a different setting could help.
    """
    if design_rc != 0:
        m = re.search(r"^RuntimeError: (.+)$", design_txt, re.M)
        return "no design", (m.group(1) if m else "the designer failed")

    problems, details = [], []
    errs = re.findall(r"^  \[(\S+)\] (.+)$", preflight_txt, re.M)
    over = [e for e in errs if "hardcap" in e[1]]
    if over:
        problems.append("too large")
        n = len(over)
        details.append(f"{over[0][0]} {over[0][1].split('size ')[-1]}"
                       + (f" (and {n - 1} more)" if n > 1 else ""))
    cov = _coverage(preflight_txt)
    lost = [f"{v[0]}/{v[1]} {k}s" for k, v in cov.items() if v[0] != v[1]]
    if lost:
        problems.append("loses coverage")
        details.append(", ".join(lost))
    if not problems:
        other = [e for e in errs if "hardcap" not in e[1]]
        if other:
            return "rejected", f"{other[0][0]}: {other[0][1]}"
        return "rejected", "preflight failed without naming a reason"
    return " + ".join(problems), "; ".join(details)


def _try_multibridge(paths, src, work, logs, force_fragment, max_fragment_atoms):
    """Second chance when no bridge radius produces a usable design.

    08_auto_design.py builds one bridge per cut, and that bridge has to cover
    every term crossing the cut at once. Where several ring systems meet at a
    single hub atom it is forced to swallow all of them and overshoots the size
    cap -- even though no individual term needs them all. 08b_multibridge.py
    keeps the fragments that fit and rebuilds the rest as several smaller ones,
    each grown around a term nothing covers.

    Returns the same shape as step_design, or None if it cannot help.
    """
    rc, dtxt, design_json = _design_once(
        paths, src, work, logs, force_fragment, max_fragment_atoms, BRIDGE_RADII[0])
    if rc != 0 or not design_json.exists():
        return None
    out = work / "design.multibridge.json"
    cmd = ["python3", paths["opls"] / "ff_design.py", "08b_multibridge.py", src, design_json, out]
    if max_fragment_atoms:
        cmd += ["--hardcap", max_fragment_atoms]
    rc, txt = run(cmd, logs / "multibridge.log", env=_env())
    if rc != 0 or not out.exists():
        return None
    shutil.copy(out, design_json)
    ptxt = run(["python3", paths["opls"] / "ff_design.py", "04_preflight_cuts.py", design_json],
               logs / "preflight_cuts.log", env=_env())[1]
    if "PREFLIGHT: PASS" not in ptxt:
        return None
    design = json.loads(design_json.read_text())
    return design, design_json, dtxt + "\n" + txt, _coverage(ptxt)


def ring_cuts_of(design_json):
    """The cuts of a design that lie inside a ring: [(fragment, a, b)]."""
    d = json.loads(Path(design_json).read_text())
    A, B = mol2_rows(d["input_mol2"])
    atoms, bonds = {a["id"]: set() for a in A}, [(b["a"], b["b"]) for b in B]
    for x, y in bonds:
        atoms[x].add(y)
        atoms[y].add(x)

    def connected_without(a, b):
        seen, stack = {a}, [a]
        while stack:
            u = stack.pop()
            for v in atoms[u]:
                if {u, v} == {a, b}:
                    continue
                if v == b:
                    return True
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        return False
    return [(f["name"], c["a"], c["b"]) for f in d["fragments"] for c in f["cuts"]
            if connected_without(c["a"], c["b"])]


def step_design_rings(paths, src, work, logs, force_fragment, max_fragment_atoms,
                      pinned_radius, allow, first):
    """No ring-free design passes. Search again with ring cuts allowed; the user decides.

    <first> is the Need of the ring-free search. Returns what step_design returns when <allow>,
    raises <first> when ring cuts do not help either, and otherwise raises the question that
    names every ring bond the design would cut."""
    RING_ENV["OPLS_RING_CUTS"] = "allow"
    try:
        found = step_design(paths, src, work, logs, force_fragment, max_fragment_atoms,
                            pinned_radius, rings=False)
    except Need:
        raise first
    finally:
        RING_ENV.clear()
    design, design_json, route, dtxt, best, window, cov = found
    cuts = ring_cuts_of(design_json)
    if allow:
        return design, design_json, route, dtxt, best, window, cov
    raise Need(
        "No design of this molecule avoids cutting a ring; one that cuts rings fits the size",
        "limits and covers every atom, bond and angle.",
        "",
        f"It cuts {len(cuts)} ring bond(s); each cut ring is opened and both ends are capped",
        "with H in that fragment:",
        *(f"    fragment {frag}: bond {a}-{b}" for frag, a, b in cuts),
        "",
        "The terms near each cut come from another fragment in which the ring is whole, as",
        "for every cut. Ask the user whether to use this design (yes = re-run plan with",
        "--allow-ring-cuts; no = parameterize a smaller representative fragment instead).",
        "",
        *first.lines)


def step_design(paths, src, work, logs, force_fragment, max_fragment_atoms=None,
                pinned_radius=None, rings=True, allow_ring_cuts=False, chain_forced=False):
    """Design the fragmentation and pick the bridge radius. <chain_forced>: a chain built from a monomer,
    with the user's --force-fragment.

    Every radius is tried and each candidate design is checked by
    04_preflight_cuts.py, which walks the actual fragment set and confirms that
    every atom, bond and angle is covered and that no fragment exceeds the size
    limit. The largest radius that passes is used, so the bridge carries as much
    context as will fit.

    Nothing is predicted. A design is accepted because it was measured complete,
    not because a rule said it should be.
    """
    radii = [pinned_radius] if pinned_radius else BRIDGE_RADII
    window = []          # (radius, ok, verdict, detail)
    best = None
    for radius in radii:
        rc, dtxt, design_json = _design_once(
            paths, src, work, logs, force_fragment, max_fragment_atoms, radius)
        ptxt = ""
        if rc == 0 and design_json.exists():
            ptxt = run(["python3", paths["opls"] / "ff_design.py", "04_preflight_cuts.py", design_json],
                       logs / "preflight_cuts.log", env=_env())[1]
        ok = "PREFLIGHT: PASS" in ptxt
        if ok:
            window.append((radius, True, "ok", ""))
            if best is None:
                best = radius
        else:
            verdict, detail = _classify(ptxt, rc, dtxt)
            window.append((radius, False, verdict, detail))

    if best is None and not pinned_radius:
        # Nothing the single-bridge designer can express works. Try covering the
        # leftover terms with several smaller fragments instead.
        mbr = _try_multibridge(paths, src, work, logs, force_fragment, max_fragment_atoms)
        if mbr is not None:
            design, design_json, dtxt, cov = mbr
            window.append((0, True, "multi-bridge", "several small fragments"))
            return design, design_json, "fragmented", dtxt, "multi", window, cov

    if best is None:
        tried = "\n".join(f"    radius {r:<2} {v}" + (f" ({d})" if d else "")
                           for r, _, v, d in window)
        if pinned_radius:
            first = Need(f"--bridge-radius {pinned_radius} does not produce a usable design:",
                         tried, "", "Drop the flag to let the plan choose.")
            if rings:
                return step_design_rings(paths, src, work, logs, force_fragment,
                                         max_fragment_atoms, pinned_radius, allow_ring_cuts, first)
            raise first
        if max_fragment_atoms:
            first = Need(f"--max-fragment-atoms {max_fragment_atoms} does not produce a usable design:",
                         tried, "", "Drop the flag to let the plan choose, or give a larger value.")
            if rings:
                return step_design_rings(paths, src, work, logs, force_fragment,
                                         max_fragment_atoms, None, allow_ring_cuts, first)
            raise first
        if chain_forced:
            first = Need("--force-fragment does not produce a usable design of this chain:",
                         tried, "", "Drop the flag to let the plan choose.")
            if rings:
                return step_design_rings(paths, src, work, logs, force_fragment,
                                         max_fragment_atoms, None, allow_ring_cuts, first)
            raise first
        first = Need(
            "This molecule cannot be fragmented within the size limits.",
            "",
            "The cuts are not the problem; the BRIDGE is. A bridge covers the chemistry",
            "around a cut, and where two ring systems are joined by a single bond it grows",
            "to span both of them.",
            "",
            "Every bridge radius was tried, and a multi-bridge cover after them:",
            tried,
            "",
            "Too large cannot go to LigParGen: BOSS fails silently above roughly 200 atoms,",
            "returning success and writing empty files. Smaller is not available either --",
            "preflight reports the coverage it would lose.",
            "",
            "Report this to the user. Do not raise the cap and do not hand-edit the cuts.",
            "What can be done instead:",
            "  (a) parameterize a smaller representative fragment, or",
            "  (b) if it is a polymer, supply the monomer with --head/--tail and a small",
            "      --n-monomers instead of the assembled structure.")
        if rings:
            return step_design_rings(paths, src, work, logs, force_fragment,
                                     max_fragment_atoms, None, allow_ring_cuts, first)
        raise first

    # Re-run the winner so design.json and the logs describe what will be built.
    rc, dtxt, design_json = _design_once(
        paths, src, work, logs, force_fragment, max_fragment_atoms, best)
    ptxt = run(["python3", paths["opls"] / "ff_design.py", "04_preflight_cuts.py", design_json],
               logs / "preflight_cuts.log", env=_env())[1]
    design = json.loads(design_json.read_text())
    names = [f["name"] for f in design["fragments"]]
    route = "whole" if names == ["whole"] else "fragmented"

    if route == "fragmented" and len(design["fragments"]) == 1 \
            and not design["fragments"][0]["cuts"]:
        raise Need(
            "The fragmented route was requested, but the designer found nothing to cut:",
            "it returned one fragment covering the whole molecule with zero cuts.",
            "That cannot be stitched, so nothing was submitted.",
            "",
            "--force-fragment only skips the whole-molecule attempt. It does not lower",
            "the cut-selection gate, so a molecule already under that gate comes back",
            "in one piece.",
            "",
            "Ask the user which they want:",
            "  (a) drop --force-fragment and let it take the whole route, or",
            "  (b) add --max-fragment-atoms <N> below the molecule's atom count.")
    return design, design_json, route, dtxt, best, window, _coverage(ptxt)


def carve_main(argv):
    if len(argv) != 2:
        print("usage: opls_plan.py carve <design.json> <workdir>", file=sys.stderr)
        return 2
    return 0 if carve(argv[0], argv[1]) is not None else 3


def carve(design_path, workdir):
    opls = Path(__file__).resolve().parent
    design = json.loads(Path(design_path).read_text())
    work = Path(workdir)
    src = design["input_mol2"]
    out = []

    for f in design["fragments"]:
        name, cuts = f["name"], f["cuts"]
        mol2 = work / f"{name}.mol2"
        if not cuts:
            shutil.copy(src, mol2)
            note = "whole molecule (copied)"
        else:
            cmd = ["python3", str(opls / "ff_design.py"), "03_fragment_v2.py", src, str(work),
                   "--name", name]
            for c in cuts:
                cmd += ["--cut", str(c["a"]), str(c["b"]), "--keep-side", c["keep"]]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0 or not mol2.exists():
                print(f"CARVE FAIL {name}\n{r.stdout}\n{r.stderr}", file=sys.stderr)
                return None
            note = f"carved, {len(cuts)} cut(s)"
        n = len(parse_mol2_atoms(mol2))
        out.append({"name": name, "mol2": str(mol2), "atoms": n, "n_cuts": len(cuts)})
        print(f"  {name}: {note}, {n} atoms")

    (work / "carved.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


def redesign_main(argv):
    if len(argv) not in (1, 2) or argv[1:] not in ([], ["--force-fragment"]):
        print("usage: opls_plan.py redesign <plan.json> [--force-fragment]", file=sys.stderr)
        return 2
    force = "--force-fragment" in argv
    fallback = force
    plan_path = Path(argv[0])
    plan = json.loads(plan_path.read_text())
    # a deferred design applies the fragment options the user gave the plan
    force = force or bool(plan.get("force_fragment"))
    pin = plan.get("bridge_radius") if plan.get("bridge_radius_pinned") else None

    paths = resolve_skill_paths()
    work = Path(plan["workdir"])
    logs = Path(plan["outdir"]) / "logs"
    struct = plan["structure"]["path"]
    cap = plan.get("max_fragment_atoms")

    try:
        (design, design_json, route, dtxt,
         radius, window, coverage) = step_design(
            paths, struct, work, logs, force_fragment=force, max_fragment_atoms=cap,
            pinned_radius=pin, allow_ring_cuts=bool(plan.get("allow_ring_cuts")),
            chain_forced=plan.get("mode") == "polymer" and bool(plan.get("force_fragment")))
    except Need as n:
        print("REDESIGN FAILED:", file=sys.stderr)
        for ln in n.lines:
            print("  " + str(ln), file=sys.stderr)
        return 3

    carved = carve(design_json, work)
    if carved is None:
        print("REDESIGN FAILED: carving the new fragments failed", file=sys.stderr)
        return 3

    resname = plan["resname"]
    for i, c in enumerate(carved):
        c["resname"] = f"{resname[0]}{i:02d}"

    plan["route"] = route
    plan["route_reason"] = (
        "the whole-molecule attempt produced no LigParGen output; refragmented "
        "in-job with the same fragment cap and bridge-radius search as the plan"
        if fallback else
        "decided in the job on the relaxed chain, with the plan's fragment options")
    plan["fragments"] = carved
    plan["bridge_radius"] = radius
    plan["bridge_radius_reduced"] = radius != BRIDGE_RADII[0]
    plan["bridge_window"] = [{"radius": r, "ok": ok, "verdict": v, "detail": d}
                             for r, ok, v, d in window]
    plan["coverage"] = {k: list(v) for k, v in coverage.items()}
    if plan.get("allow_ring_cuts"):
        plan["ring_cuts"] = [{"fragment": f, "a": x, "b": y} for f, x, y in ring_cuts_of(design_json)]
    plan_path.write_text(json.dumps(plan, indent=2) + "\n")

    print(f"REDESIGN OK: {len(carved)} fragment(s), bridge radius {radius}"
          + (f", fragment cap {cap}" if cap else ""))
    for c in carved:
        print(f"  {c['name']}: {c['atoms']} atoms, {c['n_cuts']} cut(s), resname {c['resname']}")
    return 0


def step_carve(paths, design, work, logs):
    """Carve every fragment with carve(), which the job's fallback also runs (opls_plan.py carve,
    opls_plan.py redesign), so plan time and job time give the same fragments."""
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        carved = carve(design_json_path(work), work)
    (logs / "carve.log").write_text(buf.getvalue())
    if carved is None:
        die(3, "ERROR: carving fragments failed.", buf.getvalue().rstrip())
    return carved


def design_json_path(work):
    return Path(work) / "design.json"


def resolve_slurm(cfg, nfrag):
    mode = dig(cfg, "runner", "mode", default="slurm")
    s = dig(cfg, "runner", "slurm", default={}) or {}
    partition = s.get("default_partition") or ""
    if mode == "slurm" and not partition:
        die(4, "ERROR: runner.slurm.default_partition is not set in site.json.",
               "       Set it (plus account/qos if your site needs them), then run",
               "       /molagent:doctor. Never invent a partition name and never pick",
               "       one from live cluster load.")
    minutes = min(WALL_CAP_MIN, WALL_BASE_MIN + WALL_PER_FRAG_MIN * max(1, nfrag))
    return {
        "mode": mode,
        "partition": partition,
        "account": s.get("account") or "",
        "qos": s.get("qos") or "",
        "submitter": s.get("submitter") or "sbatch",
        "time": f"{minutes // 60:02d}:{minutes % 60:02d}:00",
        "mem": "8gb",
    }


# ── main ─────────────────────────────────────────────────────────────────────

def render_main(argv):
    if len(argv) != 1:
        print("Usage: opls_plan.py render <plan.json>", file=sys.stderr)
        return 2
    print(render(json.loads(Path(argv[0]).read_text())))
    return 0


# ── the plan as the user reads it ───────────────────────────────────────────

def _rng(nums):
    """Compact a radius list: [8,7,6] -> '8-6', [4] -> '4', [8,5] -> '8,5'."""
    n = sorted(set(nums), reverse=True)
    if len(n) > 2 and n == list(range(n[0], n[0] - len(n), -1)):
        return f"{n[0]}-{n[-1]}"
    return ",".join(str(x) for x in n)


def _runs(win):
    """Group consecutive radii that share a verdict AND the same detail.

    Merging on the verdict alone kept only the first radius's numbers, so two
    radii that failed the same way with different sizes collapsed into one line
    showing one of them -- the reader would take those numbers as applying to
    both.
    """
    w = sorted(win, key=lambda x: -x["radius"])
    out = []
    for e in w:
        if (out and out[-1][2] == e["verdict"] and out[-1][3] == e["detail"]
                and out[-1][0] - 1 == e["radius"]):
            out[-1] = (e["radius"], out[-1][1], e["verdict"], out[-1][3], e["ok"])
        else:
            out.append((e["radius"], e["radius"], e["verdict"], e["detail"], e["ok"]))
    return out


def render_tag(source):
    return {"user": "[you asked]", "molagent.json": "[molagent.json]",
            "default": "[default]", "derived": "[derived]"}.get(source, "")


def render(plan):
    L = []
    inp, st = plan["input"], plan.get("structure", {})
    name = Path(inp["path"]).name
    L.append(f"PLAN   {name}  ->  {plan['outdir']}")
    L.append("")

    L.append(f"  input          {inp['atoms']} atoms ({inp['heavy']} heavy)  {inp['formula']}")

    if plan["mode"] == "polymer":
        p = plan["polymer"]
        L.append(f"  mode           POLYMER — build a {p['n_monomers']}-mer, then parameterize it")
        L.append(f"                 HEAD={p['head']}  TAIL={p['tail']}   [you gave these; nothing derived them]")
        L.append(f"                 regio={p['regio']}  tacticity={p['tacticity']}  "
                 f"junction dihedral={p['junction_dihedral']:g}deg  seed={p['seed']}")
        L.append(f"  built          {st['atoms']} atoms ({st['heavy']} heavy)  {st['formula']}")
        c = p.get("contacts")
        if not c:
            L.append("  close contacts not checked")
        elif not (c.get("fused") or c.get("clashes")):
            L.append("  close contacts none (no FUSED, no CLASH pair)")
        else:
            L.append(f"  close contacts {len(c.get('fused') or [])} FUSED (at bonding distance), "
                     f"{len(c.get('clashes') or [])} CLASH (inside 70% of van der Waals contact)")
    else:
        L.append("  mode           AS-IS — parameterizing this file exactly as given")
        L.append("                 (no N-mer is built. To build one, re-run with")
        L.append("                  --head <id> --tail <id> --n-monomers <N>)")

    route = plan.get("route", "")
    reason = plan.get("route_reason")
    L.append(f"  route          {route.upper()}" + (f"  ({reason})" if reason else ""))
    if route == "fragmented":
        frags = plan["fragments"]
        L.append(f"                 {len(frags)} fragments, parameterized separately then stitched:")
        for f in frags:
            L.append(f"                   {f['name']:<16} {f['atoms']:>4} atoms  "
                     f"{f['n_cuts']} cut(s)  resname {f['resname']}")
    if route == "standin":
        L.append("                 each stand-in goes through LigParGen whole; every term of the")
        L.append("                 structure is copied from the stand-in where its atoms match deepest:")
        for f in plan["fragments"]:
            units = "-".join(str(u) for u in f["units"])
            real = ", ".join(f["real_chains"]) or "none (all cut to CH3)"
            L.append(f"                   {f['name']:<4} unit {units:<6} {f['atoms']:>4} atoms  "
                     f"real side chains on {real}")

    rx = plan.get("relax")
    if rx:
        L.append(f"  geometry       {rx['target']} overlapping pair(s) in the built chain, "
                 f"closest {rx['worst']} A")
        if route == "standin":
            L.append("                 the run cuts the stand-ins from the chain as built and")
            L.append("                 relaxes the chain for final.lmp")
        else:
            L.append("                 the run relaxes it before parameterizing — atoms that")
            L.append("                 close are read as bonded and LigParGen returns nothing")
            L.append("                 fragmentation is decided after that, on the relaxed chain")

    win = plan.get("bridge_window") or []
    if plan.get("bridge_radius") == "multi":
        L.append("  bridge radius  n/a — multi-bridge cover")
        L.append("                 no single bridge fits: several ring systems meet at one")
        L.append("                 atom, so one bridge would have to contain all of them.")
        L.append("                 Covered with several smaller fragments instead.")
        cov = plan.get("coverage") or {}
        if cov:
            L.append("                 covers " + ", ".join(
                f"{v[0]}/{v[1]} {k}s" for k, v in cov.items()))
        win = []
    if win:
        used = plan.get("bridge_radius")
        ok = [w["radius"] for w in win if w["ok"]]
        head = (" (you pinned it)" if plan.get("bridge_radius_pinned")
                else " (the only value that works)" if len(ok) == 1
                else f" (largest of {_rng(ok)} that fit)" if len(ok) > 1 else "")
        L.append(f"  bridge radius  {used}{head}")
        cov = plan.get("coverage") or {}
        covtxt = ", ".join(f"{v[0]}/{v[1]} {k}s" for k, v in cov.items())
        # one line per run of consecutive radii sharing a verdict, largest first
        for lo, hi, verdict, detail, is_ok in _runs(win):
            label = _rng(list(range(hi, lo - 1, -1)))
            if is_ok:
                what = f"valid ({used} used)" if lo != hi else "valid, used"
                L.append(f"                 {label:<6} {what:<16} {covtxt}")
            else:
                L.append(f"                 {label:<6} {verdict:<16} {detail}")
    prov = plan.get("provenance") or {}
    if prov.get("converted"):
        L.append(f"  source         {prov['source_format']} converted to mol2 by prep"
                 + ("  (bonds of order un)" if prov["source_format"] == "mol2" else ""))
        L.append(f"                 bond orders {prov['bond_orders'].upper()}"
                 + ("  <-- PERCEIVED from geometry, you confirmed them"
                    if prov["bond_orders"] == "perceived" else "  (read from the file)"))
        if prov.get("net_charge") is not None:
            L.append(f"  net charge     {prov['net_charge']}  (from prep)")
    for a in (plan.get("alerts") or []):
        words, line, wrapped = a.split(), "", []
        for w in words:
            if len(line) + len(w) + 1 > 60:
                wrapped.append(line); line = w
            else:
                line = f"{line} {w}".strip()
        if line:
            wrapped.append(line)
        L.append(f"  ALERT          {wrapped[0]}")
        L += [f"                 {r}" for r in wrapped[1:]]
    L.append(f"  molname        {plan['molname']}")
    L.append(f"  resname        {plan['resname']}")
    L.append(f"  charge model   {plan['charge_model']}  {render_tag(plan.get('charge_model_source'))}")
    imp = plan.get("improper_style")
    if imp == "none":
        L.append("  impropers      none — no C or N atom in this molecule has exactly")
        L.append("                 three neighbours, so there is no improper to define")
    else:
        n = plan.get("impropers")
        L.append(f"  improper style {imp}  {render_tag(plan.get('improper_style_source', 'user'))}  "
                 f"(improper_style {IMPROPER_OPTIONS.get(imp, ('?',))[0]})")
        L.append(f"                 {plan.get('improper_label', '')}")
        if n:
            L.append(f"                 {n} improper(s) expected")
    opt_txt = ("single point at the input geometry, no BOSS optimization"
               if plan["opt"] == 0 else f"BOSS optimization level {plan['opt']}")
    L.append(f"  opt level      {plan['opt']}  ({opt_txt})")
    if not (plan.get("provenance") or {}).get("converted"):
        L.append("  net charge     checked inside the job (needs RDKit, not available on the login node)")

    s = plan["slurm"]
    if s["mode"] == "slurm":
        who = " / ".join(x for x in (s["partition"], s["account"], s["qos"]) if x)
        L.append(f"  slurm          1 job  {who}  {s['mem']}  {s['time']}")
    else:
        L.append(f"  runner         {s['mode']} (no scheduler)")

    L.append("")
    needs = plan.get("needs") or []
    if needs:
        L.append("  NEED:")
        for n in needs:
            L.append("    " + n if n else "")
    else:
        L.append("  NEED: nothing. Every value above is either given or defaulted.")
        L.append("")
        L.append("  Show this to the user, then run:")
        L.append(f"      opls.sh run {plan['outdir']}")
    return "\n".join(L)


def main():
    if sys.argv[1:2] == ["render"]:
        return render_main(sys.argv[2:])
    if sys.argv[1:2] == ["carve"]:
        return carve_main(sys.argv[2:])
    if sys.argv[1:2] == ["redesign"]:
        return redesign_main(sys.argv[2:])
    args = build_argparser().parse_args()
    paths = resolve_skill_paths()
    cfg, cfg_path = load_config()

    src = Path(args.input).expanduser()
    if not src.is_file():
        die(2, f"ERROR: input file not found: {src}")
    src = src.resolve()
    if src.suffix.lower() == ".mol2":
        bad = non_sybyl(src)
        if bad:
            kinds = sorted({str(t) for _, t in bad})
            die(3, f"ERROR: the atom types of {src} are not SYBYL types ({', '.join(kinds[:4])}"
                   f"{', ...' if len(kinds) > 4 else ''}: {len(bad)} of {len(mol2_rows(src)[0])} atoms, "
                   f"the first atom {bad[0][0]}).",
                   "       LigParGen reads each element from the SYBYL type, so this file cannot be used. Start",
                   "       from a pdb, xyz or sdf of the molecule: opls.sh prep <that file> <outdir> converts it.")

    outdir = Path(args.outdir).expanduser().resolve()

    # Water first, before any directory exists. It needs no run, so it produces
    # no logs, no job, no plan and no working files -- asking for water gets the
    # two files water needs and nothing else.
    if src.suffix.lower() == ".mol2" and is_water(parse_mol2_atoms(src)):
        wsrc = resolve_skill_paths()["skill"] / "data" / "water"
        model = args.water_model
        outdir.mkdir(parents=True, exist_ok=True)
        shutil.copy(wsrc / f"{model}.data", outdir / f"{model}.data")
        # each model's own settings file, delivered as settings.lammps beside its data file
        shutil.copy(wsrc / WATER_SETTINGS[model], outdir / "settings.lammps")
        print("STATE=DONE")
        print(f"DATA={outdir / f'{model}.data'}")
        print(f"SETTINGS={outdir / 'settings.lammps'}")
        return 0

    work, logs, jobdir = outdir / "work", outdir / "logs", outdir / ".job"
    for d in (outdir, logs, jobdir):
        d.mkdir(parents=True, exist_ok=True)

    prep_stub = {"schema": SCHEMA, "skill": "forcefield-opls",
                 "config_path": cfg_path, "outdir": str(outdir), "needs": []}
    try:
        mol2_src, prov = resolve_structure_source(src, outdir, args)
    except Need as n:
        emit_needs(outdir, prep_stub, n.lines)

    in_atoms = parse_mol2_atoms(mol2_src)
    if not in_atoms:
        die(3, f"ERROR: no parseable @<TRIPOS>ATOM block in {mol2_src}.",
               "       Ask the user for a valid Tripos mol2.")

    molname = args.name or safe_name(src.stem)
    resname = (args.resname or derive_resname(molname)).upper()
    if len(resname) != 3:
        die(2, f"ERROR: --resname must be exactly 3 characters (got '{resname}').")

    plan = {
        "schema": SCHEMA,
        "skill": "forcefield-opls",
        "config_path": cfg_path,
        "provenance": prov,
        "input": {
            "path": str(src),
            "sha256": sha256_of(src),
            "atoms": len(in_atoms),
            "heavy": sum(1 for _, _, e in in_atoms if e.upper() != "H"),
            "formula": formula_of(in_atoms),
        },
        "outdir": str(outdir),
        "molname": molname, "resname": resname,
        "needs": [],
    }

    try:
        mode, poly = decide_mode(args)
        improper_style, improper_source = resolve_improper_style(args, improper_sites(mol2_src))
    except Need as n:
        emit_needs(outdir, plan, n.lines)

    plan["mode"] = mode
    plan["improper_style"] = improper_style
    plan["improper_style_source"] = improper_source
    plan["improper_label"] = (IMPROPER_OPTIONS[improper_style][1] if improper_style in IMPROPER_OPTIONS
                              else "no C or N atom has exactly three neighbours")
    plan["impropers"] = improper_sites(mol2_src)
    plan["charge_model"] = (args.charge_model
                            or dig(cfg, "ligpargen", "charge_model")
                            or "CM1A-LBCC")
    plan["charge_model_source"] = ("user" if args.charge_model else
                                   "molagent.json" if dig(cfg, "ligpargen", "charge_model")
                                   else "default")
    plan["opt"] = args.opt if args.opt is not None else 0
    plan["opt_source"] = "user" if args.opt is not None else "default"

    # Work directory is rebuilt from scratch every plan. A plan that inherits
    # leftovers from a previous route is how stale fragments get resubmitted.
    #
    # prep's output lives in <outdir>/prepared/, not here, so it survives this.
    # Assert it rather than trust it: a structure source inside work/ would be
    # deleted here and fail later with a confusing missing-file error.
    if work in Path(mol2_src).parents:
        die(3, f"ERROR: the structure source {mol2_src} is inside the work directory,",
               "       which this step rebuilds from scratch. This is a bug in the skill,",
               "       not something to work around. Report it.")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    sanitized = step_sanitize(paths, mol2_src, work, logs)

    if mode == "polymer":
        # Build what the user asked for. This is always produced; the only
        # question is where its coefficients come from.
        target = step_polymer(paths, sanitized, poly, work, logs, poly["n_monomers"])
        plan["target"] = {"path": str(target), "n_monomers": poly["n_monomers"],
                          "atoms": len(parse_mol2_atoms(target))}
        # Counted on the chain, not on one unit: 6 per styrene unit is 240 in a
        # 40-mer, and the plan states what the finished file will contain.
        plan["impropers"] = improper_sites(target)

        # Checked on the chain that will actually be delivered, on either route.
        plan["polymer"] = poly
        # This chain was built here, so making it usable is part of building it.
        # The run relaxes it, and the plan says so before anything is spent. A
        # structure the user supplied is never touched -- that path still stops.
        fused = ((poly).get("contacts") or {}).get("fused") or []
        if fused and not args.accept_contacts:
            plan["relax"] = {"target": len(fused),
                             "worst": fused[0]["d"],
                             "pairs": [(f["a"], f["b"], f["d"]) for f in fused[:4]]}


        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import polymer as bundlemod
        key = bundlemod.make_key(sanitized, poly["head"], poly["tail"],
                                 poly["regio"], plan["improper_style"],
                                 plan["charge_model"])
        # A basis names every unit of a chain after the unit at the same place in the basis, which holds
        # for a chain of two or more units joined head to tail. Any other chain is parameterized itself.
        itself = ("a 1-unit chain is the monomer itself: it is parameterized as it is, without a basis"
                  if poly["n_monomers"] == 1 else
                  f"regio {poly['regio']}: a basis gives each unit the names and charges of the basis unit "
                  f"at the same place, which holds for units joined head to tail (regio ht) only; the chain "
                  f"is parameterized itself, and no stored basis is used" if poly["regio"] != "ht" else None)
        bdir, diffs = (None, []) if itself else bundlemod.find(src, key)

        if bdir is not None and not args.fresh_bundle:
            # Everything this chain needs is already parameterized. No design, no
            # fragments, no LigParGen -- the job assigns names and applies them.
            man = json.loads((bdir / "manifest.json").read_text())
            plan["bundle"] = {
                "route": "reuse", "dir": str(bdir), "id": bdir.name,
                "built": man.get("built"), "basis_n": man.get("basis_n"),
                "built_geometry": man.get("geometry"),
            }
            plan["polymer"] = poly
            plan["route"] = "reuse"
            plan["route_reason"] = (
                f"stored force field for this monomer ({bdir.name}), "
                f"built from a {man.get('basis_n')}-mer basis")
            plan["structure"] = {
                "path": str(target), "atoms": len(parse_mol2_atoms(target)),
                "heavy": sum(1 for _, _, e in parse_mol2_atoms(target)
                             if e.upper() != "H"),
                "formula": formula_of(parse_mol2_atoms(target)),
                "is_input": False,
            }
            plan["fragments"] = []
            plan["slurm"] = resolve_slurm(cfg, 1)
            plan["workdir"] = str(work)
            (outdir / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
            write_state(outdir, "PLANNED", "route=reuse, stored force field")
            print("STATE=PLANNED")
            print(f"PLAN_JSON={outdir / '.job' / 'plan.json'}")
            return 0

        # No stored force field, or it does not apply. Parameterize a basis
        # oligomer -- short enough to be cheap, long enough that an interior
        # unit's typing is not contaminated by the chain ends.
        nb = basis_units(len(in_atoms))
        big_basis = (len(in_atoms) - 2) * nb + 2 > STANDIN_ABOVE
        if itself:
            plan.setdefault("alerts", []).append(itself)
        # the chain itself, or a basis above the whole-molecule limit while the requested chain fits it:
        # LigParGen runs on the chain
        whole_chain = ((big_basis or bool(itself)) and not fragment_options(args)
                       and plan["target"]["atoms"] <= STANDIN_ABOVE)
        if fragment_options(args):
            plan.setdefault("alerts", []).append(
                f"fragment options given: the {'chain' if itself else 'basis'} is fragmented, "
                f"stand-ins are not used")
        elif (big_basis or itself) and not whole_chain:
            design, why = step_standin(paths, target, work, logs, units=True,
                                       ends=chain_ends(target, sanitized, poly["head"], poly["tail"]))
            if design is not None:
                plan["polymer"] = poly
                return plan_standin(outdir, plan, design, target, cfg, resname, work,
                                    sanitized, poly["n_monomers"])
            plan.setdefault("alerts", []).append(
                f"stand-in design failed, using the fragmented {'chain' if itself else 'basis'}: "
                + (why[0] if why else ""))
        if whole_chain or itself:
            struct = target
        else:
            basis = step_polymer(paths, sanitized, dict(poly), work, logs, nb,
                                 suffix="basis")
            plan["bundle"] = {
                "route": "build", "basis_n": nb, "key": key,
                "id": bundlemod.key_id(key),
                "store": str(bundlemod.store_dir(src)),
                "differences": diffs,
            }
            struct = basis
    else:
        struct = sanitized
        # A structure the user supplied is never modified -- report and stop, so
        # they decide. Only chains this skill built itself are relaxed for them.
        import check_contacts
        # An alert, not a gate. Overlapping atoms are worth saying -- LigParGen
        # re-derives connectivity from coordinates and a fused pair becomes a
        # spurious bond -- but the run is the user's to launch. A structure they
        # supplied is still never modified.
        fused = check_contacts.check(str(struct)).get("fused") or []
        if fused:
            plan.setdefault("alerts", []).append(
                f"{len(fused)} pair(s) of atoms closer than a bond, e.g. "
                f"{fused[0]['a']} ({fused[0]['ela']}) and {fused[0]['b']} "
                f"({fused[0]['elb']}) at {fused[0]['d']} A. LigParGen re-derives "
                f"bonds from coordinates and may return nothing. Relax it first "
                f"with lammps-run --mode relax if it does.")

    plan["polymer"] = poly

    # Water has a model of its own. LigParGen types it as an alcohol-like oxygen
    # and the file passes every check, but those parameters were never fitted for
    # bulk water. TIP4P is what OPLS-AA was parameterized alongside, so a solute
    # here and water from anywhere else would not be a consistent system.
    st_atoms = parse_mol2_atoms(struct)
    plan["structure"] = {
        "path": str(struct),
        "atoms": len(st_atoms),
        "heavy": sum(1 for _, _, e in st_atoms if e.upper() != "H"),
        "formula": formula_of(st_atoms),
        "is_input": str(struct) == str(mol2_src),
    }

    # Fragmentation is decided from the geometry, so it cannot be decided before
    # the geometry is finished. When the run has to relax first, the design is
    # left to the job, which re-runs the same search on the relaxed structure.
    if plan.get("relax"):
        plan["route"] = "deferred"
        plan["route_reason"] = ("decided in the job, after the built chain is "
                                "relaxed -- fragmentation follows the geometry")
        plan["fragments"] = []
        # Two relaxations, a design search and an unknown number of fragments.
        # The count is not known until the geometry is final, so ask for the time
        # a mid-sized fragmented run would take rather than a single fragment's.
        plan["slurm"] = resolve_slurm(cfg, 6)
        plan["workdir"] = str(work)
        # the job's redesign applies the same fragment options
        plan["max_fragment_atoms"] = args.max_fragment_atoms
        plan["force_fragment"] = args.force_fragment
        plan["bridge_radius_pinned"] = args.bridge_radius is not None
        if args.bridge_radius is not None:
            plan["bridge_radius"] = args.bridge_radius
        (outdir / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
        write_state(outdir, "PLANNED",
                    f"relax then parameterize "
                    f"({plan['relax']['target']} overlapping pair(s))")
        print("STATE=PLANNED")
        print(f"PLAN_JSON={outdir / '.job' / 'plan.json'}")
        return 0

    # OPLS_FORCE_STANDIN=1 sends a single molecule through stand-ins (validation
    # against its whole-molecule run).
    if mode != "polymer" and os.environ.get("OPLS_FORCE_STANDIN") == "1":
        design, why = step_standin(paths, struct, work, logs, units=False)
        if design is None:
            die(3, "ERROR: no stand-in design:", *why)
        return plan_standin(outdir, plan, design, struct, cfg, resname, work, struct, 1)

    # ring-free fragments first, then stand-ins, then a design that cuts rings (the user decides)
    try:
        (design, design_json, route, design_txt,
         bridge_radius, attempts, coverage) = step_design(
            paths, struct, work, logs, args.force_fragment, args.max_fragment_atoms,
            args.bridge_radius, rings=False, chain_forced=mode == "polymer" and args.force_fragment)
    except Need as n:
        if mode != "polymer" and not fragment_options(args):
            design, why = step_standin(paths, struct, work, logs, units=False)
            if design is not None:
                return plan_standin(outdir, plan, design, struct, cfg, resname, work,
                                    struct, 1)
            n.lines += ["", "Stand-in design failed too:", *why]
        try:
            (design, design_json, route, design_txt,
             bridge_radius, attempts, coverage) = step_design_rings(
                paths, struct, work, logs, args.force_fragment, args.max_fragment_atoms,
                args.bridge_radius, args.allow_ring_cuts, n)
        except Need as m:
            emit_needs(outdir, plan, m.lines)
    plan["max_fragment_atoms"] = args.max_fragment_atoms
    if args.allow_ring_cuts:
        plan["allow_ring_cuts"] = True
        plan["ring_cuts"] = [{"fragment": f, "a": x, "b": y} for f, x, y in ring_cuts_of(design_json)]
    plan["bridge_radius"] = bridge_radius
    plan["bridge_radius_default"] = BRIDGE_RADII[0]
    plan["bridge_radius_reduced"] = bridge_radius != BRIDGE_RADII[0]
    plan["bridge_radius_pinned"] = args.bridge_radius is not None
    plan["bridge_window"] = [{"radius": r, "ok": ok, "verdict": v, "detail": d}
                             for r, ok, v, d in attempts]
    plan["coverage"] = {k: list(v) for k, v in coverage.items()}
    plan["route"] = route
    plan["route_reason"] = route_reason(design_txt, route, args, len(st_atoms))


    carved = step_carve(paths, design, work, logs)

    # Per-fragment residue codes must be deterministic, or two runs of the same
    # molecule produce different filenames and cannot be diffed.
    for i, c in enumerate(carved):
        c["resname"] = (resname if route == "whole"
                        else f"{resname[0]}{i:02d}")
    plan["fragments"] = carved
    plan["slurm"] = resolve_slurm(cfg, len(carved))
    plan["design_json"] = str(design_json)
    plan["workdir"] = str(work)

    (outdir / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    write_state(outdir, "PLANNED", f"route={route}, {len(carved)} fragment(s)")
    print("STATE=PLANNED")
    print(f"PLAN_JSON={outdir / '.job' / 'plan.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
