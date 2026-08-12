#!/usr/bin/env python3
"""
plan.py — the deterministic half of forcefield-opls.

Everything here is pure stdlib and runs on the login node in seconds, inside
RULE #0. It parses the input, optionally builds an N-mer, sanitizes, validates,
decides the route, carves the fragments, and writes plan.json.

Nothing is submitted. Nothing is guessed. If a required fact is missing, the
run stops with NEED: lines and exit code 10.

Exit codes
  0   PLANNED       — plan.json written, ready for `run`
  2   usage error
  3   input invalid — bad mol2, failed validation, failed cut preflight
  4   config incomplete — a molagent.json key the run cannot proceed without
  5   environment   — a sibling skill script is missing
  10  NEEDS_INPUT   — a question for the user; nothing was carved or submitted
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCHEMA = 1

# The route gate lives in opls-pipeline/scripts/08_auto_design.py as
# WHOLE_ATTEMPT_MAX = 200 and is measured on TOTAL atoms, hydrogens included.
# It is mirrored here only so the plan can explain the decision before running
# the designer; the designer remains the authority and is what actually decides.
#
# Note for anyone updating this: ligpargen-from-mol/SKILL.md calls the same
# limit "200 heavy atoms" and cites y6 at "187 heavy" and bo at "208 heavy".
# Both numbers are TOTAL atom counts (y6 is 187 total / 101 heavy, bo is 208
# total / 109 heavy). The limit is on total atoms. Gating on heavy atoms would
# route a 199-heavy / ~380-total molecule to the whole path, where BOSS fails
# silently and leaves 0-byte output.
WHOLE_ATTEMPT_MAX = 200

FORMAT_KEYS = ["lammps", "gromacs", "openmm", "charmm", "tinker",
               "q", "desmond", "xplor", "pqr", "boss"]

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
    """Return [(id, name, element)] from the @<TRIPOS>ATOM block.

    The Sybyl type column ('C.ar', 'S.3', 'H') is the element source; the part
    before the dot is the element. The atom NAME column is not usable for this:
    names like 'C1'/'CL2' are ambiguous about whether the element is C or Cl.
    """
    atoms = []
    mode = None
    with open(path, errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"):
                mode = "atom"
                continue
            if s.startswith("@<TRIPOS>"):
                if mode == "atom":
                    break
                mode = None
                continue
            if mode != "atom" or not s:
                continue
            f = s.split()
            if len(f) < 6 or not f[0].isdigit():
                continue
            atoms.append((int(f[0]), f[1], f[5].split(".")[0]))
    return atoms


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
            "       This skill reads the scheduler and LigParGen paths from molagent.json",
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

def run(cmd, logpath=None, cwd=None):
    """Run a command, tee its output to logpath. Returns (rc, combined output)."""
    r = subprocess.run([str(c) for c in cmd], capture_output=True,
                       text=True, cwd=cwd)
    out = (r.stdout or "") + (r.stderr or "")
    if logpath:
        Path(logpath).write_text(out)
    return r.returncode, out


# ── the plan ─────────────────────────────────────────────────────────────────

def build_argparser():
    ap = argparse.ArgumentParser(
        prog="opls.sh plan",
        description="Plan an OPLS-AA force-field build. Submits nothing.")
    ap.add_argument("input", help="structure file (.mol2)")
    ap.add_argument("outdir", help="output directory (created if absent)")

    ap.add_argument("--name", default=None,
                    help="molecule name (default: input basename)")
    ap.add_argument("--resname", default=None,
                    help="3-character residue code (default: derived from name)")
    ap.add_argument("--formats", default=None,
                    help="comma-separated: " + " ".join(FORMAT_KEYS))
    ap.add_argument("--charge-model", default=None,
                    choices=["CM1A", "CM1A-LBCC"])
    ap.add_argument("--opt", type=int, default=None, choices=[0, 1, 2, 3],
                    help="BOSS optimization level (default 0: single point)")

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
    ap.add_argument("--junction-dihedral", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=42)

    ap.add_argument("--force-fragment", action="store_true",
                    help="fragment even if the molecule fits the whole route")
    return ap


def resolve_skill_paths():
    here = Path(__file__).resolve().parent
    skills_root = here.parent.parent
    p = {
        "skill": here.parent,
        "opls": skills_root / "opls-pipeline" / "scripts",
        "poly": skills_root / "polymer-builder" / "scripts" / "build_polymer.py",
        "ligpargen": skills_root / "ligpargen-from-mol" / "scripts" / "parameterize.sh",
    }
    required = [
        p["opls"] / "00_sanitize_sybyl.py",
        p["opls"] / "08_auto_design.py",
        p["opls"] / "04_preflight_cuts.py",
        p["opls"] / "03_fragment_v2.py",
        p["opls"] / "09b_finalize.sh",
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
        "n_chains": 1,
    }


def resolve_formats(args, cfg):
    """Returns (formats, source). Source matters: a default may be narrowed
    silently, a user's explicit request may not."""
    if args.formats:
        fmts = [f.strip() for f in args.formats.split(",") if f.strip()]
        bad = [f for f in fmts if f not in FORMAT_KEYS]
        if bad:
            raise Need(
                f"Unknown output format(s): {', '.join(bad)}.",
                "Valid keys: " + " ".join(FORMAT_KEYS),
                "Ask the user which of those they meant, then re-run plan.")
        return fmts, "user"
    cfgfmt = dig(cfg, "ligpargen", "default_formats")
    if isinstance(cfgfmt, list) and cfgfmt:
        return [str(f) for f in cfgfmt], "molagent.json"
    return ["lammps"], "default"


# ── state on disk (never in the agent's shell) ───────────────────────────────

def write_state(outdir, state, detail=""):
    (Path(outdir) / "STATE").write_text(state + "\n")
    (Path(outdir) / "STATE.detail").write_text(detail.strip() + "\n")


def emit_needs(outdir, plan, need_lines):
    plan["needs"] = need_lines
    (Path(outdir) / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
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
    inside LigParGen. The sanitizer is the same one the validated driver uses."""
    out = work / (Path(src).stem + ".sanitized.mol2")
    rc, txt = run(["python3", paths["opls"] / "00_sanitize_sybyl.py", src, out],
                  logs / "sanitize.log")
    if rc != 0 or not out.exists():
        die(3, "ERROR: mol2 sanitize failed.", txt.rstrip(),
               f"       see {logs / 'sanitize.log'}")
    return out


def step_polymer(paths, monomer, poly, work, logs):
    """Build the N-mer once, with the parameters shown in the plan.

    Deliberately ONE build, not a search. The old driver cycled six
    tacticity/dihedral/seed combinations until the overlap count hit zero,
    which changes the chemistry being parameterized based on a geometric
    construction artefact. Overlaps at a junction are relaxed by MD; silently
    swapping to a different conformer is not something to do behind the user.
    The count is reported in the plan so the user decides.
    """
    prefix = work / f"{Path(monomer).stem}_{poly['n_monomers']}mer"
    cmd = ["python3", paths["poly"], monomer,
           "--head", poly["head"], "--tail", poly["tail"],
           "--n-monomers", poly["n_monomers"], "--n-chains", poly["n_chains"],
           "--regio", poly["regio"], "--tacticity", poly["tacticity"],
           "--junction-dihedral", poly["junction_dihedral"],
           "--bond-length", 1.54, "--seed", poly["seed"],
           "--output-prefix", prefix]
    rc, txt = run(cmd, logs / "polymer_build.log")
    built = Path(str(prefix) + ".mol2")
    if rc != 0 or not built.exists():
        die(3, "ERROR: polymer build failed.", txt.rstrip(),
               f"       see {logs / 'polymer_build.log'}",
               "       HEAD and TAIL come from the user; if they are wrong the build",
               "       can still succeed with wrong chemistry. Re-check them with the user.")
    m = re.search(r"intra-chain=(\d+)\s+inter-chain=(\d+)", txt)
    poly["overlaps"] = {"intra": int(m.group(1)), "inter": int(m.group(2))} if m else None
    poly["built_mol2"] = str(built)
    return built


def step_design(paths, src, work, logs, force_fragment):
    design_json = work / "design.json"
    cmd = ["python3", paths["opls"] / "08_auto_design.py", src, design_json]
    if force_fragment:
        cmd.append("--force-fragment")
    rc, txt = run(cmd, logs / "design.log")
    if rc != 0 or not design_json.exists():
        die(3, "ERROR: auto-design failed.", txt.rstrip(),
               f"       see {logs / 'design.log'}")
    design = json.loads(design_json.read_text())
    names = [f["name"] for f in design["fragments"]]
    route = "whole" if names == ["whole"] else "fragmented"
    return design, design_json, route, txt


def step_preflight_cuts(paths, design_json, logs):
    rc, txt = run(["python3", paths["opls"] / "04_preflight_cuts.py", design_json],
                  logs / "preflight_cuts.log")
    if "PREFLIGHT: PASS" not in txt:
        die(3, "ERROR: the chosen fragment cuts did not pass preflight.",
               "       Nothing was submitted.",
               f"       Read the # ERRORS block in {logs / 'preflight_cuts.log'}",
               "       and report it to the user. Do not hand-edit the cut list.")
    return txt


def step_carve(paths, design, work, logs):
    """Carve every fragment. The implementation lives in carve.py, which the
    in-job fallback also calls, so plan time and job time can never drift."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import carve as carve_mod
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        carved = carve_mod.carve(design_json_path(work), work)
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
        die(4, "ERROR: runner.slurm.default_partition is not set in molagent.json.",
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

def main():
    args = build_argparser().parse_args()
    paths = resolve_skill_paths()
    cfg, cfg_path = load_config()

    src = Path(args.input).expanduser()
    if not src.is_file():
        die(2, f"ERROR: input file not found: {src}")
    if src.suffix.lower() != ".mol2":
        die(2, f"ERROR: input must be a .mol2 (got '{src.suffix}').",
               "       This skill parameterizes a Tripos mol2 with real bond orders.",
               "       xyz/pdb carry none and would be perceived, not read.")
    src = src.resolve()

    in_atoms = parse_mol2_atoms(src)
    if not in_atoms:
        die(3, f"ERROR: no parseable @<TRIPOS>ATOM block in {src}.",
               "       Ask the user for a valid Tripos mol2.")

    outdir = Path(args.outdir).expanduser().resolve()
    work, logs, jobdir = outdir / "work", outdir / "logs", outdir / ".job"
    for d in (outdir, logs, jobdir):
        d.mkdir(parents=True, exist_ok=True)

    molname = args.name or safe_name(src.stem)
    resname = (args.resname or derive_resname(molname)).upper()
    if len(resname) != 3:
        die(2, f"ERROR: --resname must be exactly 3 characters (got '{resname}').")

    plan = {
        "schema": SCHEMA,
        "skill": "forcefield-opls",
        "config_path": cfg_path,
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
        formats, formats_source = resolve_formats(args, cfg)
    except Need as n:
        emit_needs(outdir, plan, n.lines)

    plan["mode"] = mode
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
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    sanitized = step_sanitize(paths, src, work, logs)

    if mode == "polymer":
        struct = step_polymer(paths, sanitized, poly, work, logs)
    else:
        struct = sanitized
    plan["polymer"] = poly

    st_atoms = parse_mol2_atoms(struct)
    plan["structure"] = {
        "path": str(struct),
        "atoms": len(st_atoms),
        "heavy": sum(1 for _, _, e in st_atoms if e.upper() != "H"),
        "formula": formula_of(st_atoms),
        "is_input": str(struct) == str(src),
    }

    design, design_json, route, design_txt = step_design(
        paths, struct, work, logs, args.force_fragment)
    plan["route"] = route
    plan["route_reason"] = (
        f"{len(st_atoms)} atoms <= {WHOLE_ATTEMPT_MAX}, one LigParGen run"
        if route == "whole" and not args.force_fragment else
        "--force-fragment was given" if args.force_fragment else
        f"{len(st_atoms)} atoms > {WHOLE_ATTEMPT_MAX}, BOSS fails silently above it")

    # The fragmented route stitches a LAMMPS data file; there is no stitcher for
    # the other nine LigParGen formats. Narrowing a DEFAULT is fine and is
    # reported. Narrowing what the USER asked for is not — that would deliver
    # less than was requested without saying so, so it becomes a question.
    plan["formats_source"] = formats_source
    if route == "fragmented" and formats != ["lammps"]:
        if formats_source == "user":
            extra = [f for f in formats if f != "lammps"]
            emit_needs(outdir, plan, [
                f"You asked for {', '.join(extra)}, but this molecule takes the",
                f"FRAGMENTED route ({len(st_atoms)} atoms > {WHOLE_ATTEMPT_MAX}), and only",
                "lammps can be produced there: the stitching step that reassembles the",
                "fragments is LAMMPS-specific. No stitcher exists for the other formats.",
                "",
                "Ask the user which they want:",
                "  (a) --formats lammps  — accept LAMMPS only, or",
                "  (b) a smaller molecule / a single fragment parameterized on its own.",
            ])
        plan["formats_note"] = (
            f"narrowed from {','.join(formats)} to lammps "
            f"(source: {formats_source}; the fragmented route can produce no other)")
        formats = ["lammps"]
    plan["formats"] = formats

    step_preflight_cuts(paths, design_json, logs)
    carved = step_carve(paths, design, work, logs)

    # Deterministic per-fragment residue codes. The validated driver used
    # "${PREFIX:0:1}$(printf '%02d' $RANDOM | head -c2)", which gives a different
    # force field filename on every run and makes two runs impossible to diff.
    for i, c in enumerate(carved):
        c["resname"] = (resname if route == "whole"
                        else f"{resname[0]}{i:02d}")
    plan["fragments"] = carved
    plan["slurm"] = resolve_slurm(cfg, len(carved))
    plan["design_json"] = str(design_json)
    plan["workdir"] = str(work)

    (outdir / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    write_state(outdir, "PLANNED", f"route={route}, {len(carved)} fragment(s)")
    print("STATE=PLANNED")
    print(f"PLAN_JSON={outdir / 'plan.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
