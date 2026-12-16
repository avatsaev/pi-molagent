#!/usr/bin/env python3
"""
plan.py — decide a LAMMPS run and write the deck. Submits nothing.

Pure stdlib, so it is safe to run anywhere. Every setting is either taken from
molagent.json, given on the command line, or defaulted here, and the plan says
which for each one.

A .data/.lmp input goes through the charge gate (lib/check_charges.py) before anything is written: every
molecule and the whole system add up to a whole number, the system to --net-charge (default 0), H/O/F charges
have their physical sign. A file without charges asks whether the model is uncharged (--uncharged).

Exit codes
  0   PLANNED
  2   usage / bad input
  3   the input's charges failed the charge check
  4   config incomplete
  10  NEEDS_INPUT — a question for the user
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import deck as deckmod          # noqa: E402
import generic_ff               # noqa: E402
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
import check_charges            # noqa: E402

SCHEMA = 1
MODES = ("relax", "nvt", "npt", "equilibrate")


def die(code, *msg):
    for m in msg:
        print(m, file=sys.stderr)
    sys.exit(code)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_config():
    p = os.environ.get("MOLAGENT_EFFECTIVE_CONFIG", "")
    if not p or not Path(p).is_file():
        die(4, "ERROR: molagent.json was not found.",
               f"       MOLAGENT_EFFECTIVE_CONFIG={p or '(unset)'}",
               "       Run this from inside pi, or run /molagent:doctor.")
    return json.loads(Path(p).read_text()), p


def n_molecules(data_file):
    """Distinct molecule ids in a LAMMPS data file, atom_style full."""
    import re
    txt = Path(data_file).read_text(errors="replace")
    m = re.search(r"^\s*Atoms.*$", txt, re.M)
    if not m:
        return None
    mols, stop = set(), re.compile(r"^\s*[A-Z][A-Za-z ]*\s*$")
    for line in txt[m.end():].splitlines():
        t = line.split("#")[0].strip()
        if not t:
            continue
        if stop.match(line):
            break
        f = t.split()
        if len(f) >= 7 and f[0].isdigit():
            mols.add(f[1])
    return len(mols) or None


def interval_steps(text, timestep_fs):
    """'5ps' / '500fs' / '2000' -> steps. None if it cannot be read.

    The user thinks in time; LAMMPS counts steps. Converting here means the
    interval they asked for is the interval they get.
    """
    t = str(text).strip().lower().replace(" ", "")
    try:
        if t.endswith("ps"):
            return max(1, round(float(t[:-2]) * 1000.0 / timestep_fs))
        if t.endswith("fs"):
            return max(1, round(float(t[:-2]) / timestep_fs))
        return max(1, int(float(t)))
    except ValueError:
        return None


def box_lengths(data_file):
    """(Lx, Ly, Lz) from a LAMMPS data file, or None if it has no box."""
    import re
    txt = Path(data_file).read_text(errors="replace")
    out = []
    for ax in "xyz":
        m = re.search(rf"^\s*(\S+)\s+(\S+)\s+{ax}lo\s+{ax}hi", txt, re.M)
        if not m:
            return None
        out.append(float(m.group(2)) - float(m.group(1)))
    return out


def emit_needs(outdir, lines):
    (Path(outdir) / ".job").mkdir(parents=True, exist_ok=True)
    (Path(outdir) / ".job" / "STATE").write_text("NEEDS_INPUT\n")
    (Path(outdir) / ".job" / "STATE.detail").write_text((lines[0] if lines else "") + "\n")
    print("STATE=NEEDS_INPUT")
    print("")
    for ln in lines:
        print(("NEED: " + ln) if ln else "NEED:")
    print("")
    print("Nothing was submitted. Ask the user the question above, verbatim.")
    sys.exit(10)


def own_copy(out, data, src):
    """True when <data> is the copy that the earlier plan of <src> in <out> made, unchanged since:
    its plan.json names <data> and <src>, and <data> still has the input hash it recorded."""
    try:
        p = json.loads((out / ".job" / "plan.json").read_text())
        return (p.get("data") == str(data) and p["input"]["path"] == str(src)
                and sha256_of(data) == p["input"]["sha256"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def read_or_stop(src, net_charge, min_h_charge=None):
    """The charge check's reading of a data file; a file it cannot read stops the plan."""
    try:
        return check_charges.check(str(src), net_charge, min_h_charge)
    except check_charges.Unreadable as e:
        die(2, f"ERROR: the data file cannot be read: {e}.",
               "       Give a LAMMPS data file of atom_style full.")


def charge_gate(src, net_charge, out, min_h_charge=None):
    """A data file with its own force field: its charges must be usable before a deck is written."""
    uncharged = ("Is that intended, a model without charges? (yes = re-run plan with --uncharged / "
                 "no = the charges were never assigned: fix the file first)")
    res = read_or_stop(src, net_charge, min_h_charge)
    print("\n".join(check_charges.report(res, src)))
    print("")
    failed = [label for label, status, _ in res["items"] if status == "FAIL"]
    if failed == ["charges present"]:
        emit_needs(out, ["Every charge in this file is 0.", uncharged])
    if res["verdict"] == "FAIL":
        die(3, "STOP: the input's charges failed the check above. Nothing was planned or submitted.",
               "      Tell the user which check failed; do not hand-edit the charges.")
    if res["verdict"] == "NEED":
        n, lines = round(res["total"]), []
        for statement, question in zip(res["needs"][::2], res["needs"][1::2]):
            if "--net-charge" in question:
                question = (f"Is that intended? (yes = re-run plan with --net-charge {n} / no = the charges must "
                            f"be fixed first)")
            lines += [statement, question.replace("re-run with", "re-run plan with")]
        emit_needs(out, lines)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, prog="lammps.sh plan")
    ap.add_argument("structure", help=".mol2 (generic cleanup) or .data/.lmp (own force field)")
    ap.add_argument("outdir")
    ap.add_argument("--mode", choices=MODES, default=None)
    ap.add_argument("--temperature", type=float, default=300.0)
    ap.add_argument("--pressure", type=float, default=1.0)
    ap.add_argument("--steps", type=int, default=None)
    ap.add_argument("--timestep", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=48291)
    ap.add_argument("--settings", default=None,
                    help="a LAMMPS settings file for this system; its styles and "
                         "fix lines replace the ones in molagent.json")
    ap.add_argument("--cpus", type=int, default=None,
                    help="MPI ranks to run on. Default: one per 200 atoms, 1 to 16.")
    ap.add_argument("--net-charge", type=int, default=0,
                    help="whole-number charge the system is meant to carry (default 0); only after the user "
                         "confirmed it")
    ap.add_argument("--min-h-charge", type=float, default=None,
                    help="the lowest H charge the user confirmed as intended; only after the NEED question that "
                         "names it")
    ap.add_argument("--uncharged", action="store_true",
                    help="the model has no charges; skips the charge check. Only after the user confirmed it")
    ap.add_argument("--dump", action="store_true",
                    help="write a trajectory (dynamics modes only)")
    ap.add_argument("--protocol", choices=("21step", "anneal"), default="21step",
                    help="equilibrate: the stages (lammps-equilibrate)")
    ap.add_argument("--tmax", type=float, default=None, help="equilibrate: the hot temperature; 600 (21step), 700 (anneal)")
    ap.add_argument("--pmax", type=float, default=50000.0, help="equilibrate, 21step: the highest pressure, atm")
    ap.add_argument("--hold", type=int, default=800000, help="equilibrate: steps of the final NPT hold")
    ap.add_argument("--anneal-steps", type=int, default=5000000, help="equilibrate, anneal: steps of the cooling")
    ap.add_argument("--dump-every", default=None,
                    help="trajectory interval: '5ps', '500fs' or a step count. "
                         "Implies --dump. Default is 100 frames over the run.")
    args = ap.parse_args()

    cfg, cfg_path = load_config()
    # A system's settings travel with it. If settings.lammps sits beside the data
    # file, use it without being told: rigid water is not a choice the user makes
    # -- TIP4P without its constraint is a different model -- so there is nothing
    # to ask about and nothing to type.
    override, settings_src = None, None
    if args.settings:
        sp = Path(args.settings).expanduser()
        if not sp.is_file():
            die(2, f"ERROR: no such settings file: {sp}")
        settings_src = sp
    else:
        beside = Path(args.structure).expanduser().resolve().with_name("settings.lammps")
        if beside.is_file():
            settings_src = beside
    if settings_src:
        override = deckmod.load_settings(settings_src)
    src = Path(args.structure).expanduser()
    if not src.is_file():
        die(2, f"ERROR: no such file: {src}")
    src = src.resolve()
    # The data file's own improper_style (named after "Improper Coeffs", else that of its coefficient lines) comes
    # after the settings file and before lammps_defaults.
    found, how = deckmod.data_styles(src)
    own_styles = {k: v for k, v in found.items() if k not in (override or {}).get("styles", {})}
    if own_styles:
        override = override or {"styles": {}, "fixes": []}
        override["styles"].update(own_styles)
    out = Path(args.outdir).expanduser().resolve()
    if " " in str(out):
        die(2, f"ERROR: the output directory has a space in its path: {out}",
               "       LAMMPS cannot read a deck that names it. Choose a folder without spaces.")
    # A run directory holds three files: the deck, the structure it reads, and
    # the job script. Bookkeeping goes in .job, which `ls` does not show, and
    # everything LAMMPS emits goes in results/. Nothing else is created here.
    for d in (out, out / ".job", out / "results"):
        d.mkdir(parents=True, exist_ok=True)

    if args.mode is None:
        emit_needs(out, [
            "Which run is this?",
            "",
            "  relax  minimise the geometry. Use this to clean up a structure whose",
            "         atoms overlap, before anything else is done with it.",
            "  nvt    equilibrate at fixed volume and temperature.",
            "  npt    equilibrate at fixed pressure — for a packed box, not a single",
            "         molecule in vacuum.",
            "  equilibrate  bring a packed box to its density: minimise, then the 21-step",
            "         compression and decompression, or annealing, then an NPT hold.",
            "",
            "Re-run with --mode relax, --mode nvt, --mode npt or --mode equilibrate.",
        ])

    ext = src.suffix.lower()
    is_structure = ext in (".mol2",)
    if not is_structure and ext not in (".data", ".lmp", ".lmps"):
        die(2, f"ERROR: unsupported input '{ext}'.",
               "       Give a .mol2 (cleanup with a generic field) or a .data/.lmp/.lmps",
               "       carrying its own force field.")
    if is_structure:
        settings_src = None

    # A mol2 has no force field. For cleanup that is fine -- a generic one is
    # built from the topology. For dynamics it is not: running MD on invented
    # parameters would produce numbers that look real and are not.
    if is_structure and args.mode != "relax":
        emit_needs(out, [
            f"--mode {args.mode} needs a force field, and a .mol2 does not carry one.",
            "",
            "A geometry can be cleaned up with generic parameters because the result",
            "is only a set of coordinates. Dynamics is different: the trajectory would",
            "be a consequence of invented numbers, and would look like a real result.",
            "",
            "Ask the user which they want:",
            "  (a) --mode relax on this .mol2 to clean the geometry, then parameterize",
            "      it with forcefield-opls and run dynamics on the .lmp that produces,",
            "  (b) give a .data or .lmp that already carries its force field.",
        ])

    if not is_structure and not args.uncharged:
        charge_gate(src, args.net_charge, out, args.min_h_charge)
    elif not is_structure:
        read_or_stop(src, args.net_charge)

    plan = {
        "schema": SCHEMA, "skill": "lammps-run", "config_path": cfg_path,
        "outdir": str(out), "mode": args.mode,
        "name": src.stem,
        "input": {"path": str(src), "sha256": sha256_of(src), "format": ext.lstrip(".")},
        "force_field": "generic (cleanup only)" if is_structure else "from the input file",
        "settings": str(settings_src) if settings_src else None,
        "data_styles": own_styles or None,
        "data_styles_from": how if own_styles else None,
        "temperature": args.temperature,
        "seed": args.seed,
        "needs": [],
    }

    work, result = out, out / "results"
    if is_structure:
        data = work / "generic.data"
        info_path = work / "generic.json"
        m = generic_ff.build(str(src))
        generic_ff.write_data(m, data)
        info = generic_ff.pair_info(m)
        info_path.write_text(json.dumps(info, indent=2) + "\n")
        plan["generic"] = info
        steps = args.steps if args.steps is not None else 20000
        text = deckmod.generic_relax(str(data), str(result / "relaxed.data"), info,
                                     temp=args.temperature, seed=args.seed,
                                     min_steps=steps)
        plan["atoms"] = info["atoms"]
        plan["data"] = str(data)
        plan["result"] = str(result / "relaxed.data")
        plan["steps"] = steps
    else:
        # Named after what it came from, so the directory says what it holds; a
        # space becomes _, since a read_data path cannot hold one.
        data = work / src.name.replace(" ", "_")
        if data.name != src.name and data.exists() and data.resolve() != src.resolve() \
                and data.read_bytes() != src.read_bytes() and not own_copy(out, data, src):
            die(2, f"ERROR: {data} exists and is another file;",
                   f"       the copy of '{src.name}' would replace it. Choose another output folder.")
        if data.resolve() != src.resolve():
            shutil.copy(src, data)
        plan["data"] = str(data)
        if args.mode == "equilibrate":
            sys.path.insert(0, str(skill_dir("lammps-equilibrate") / "scripts"))
            import protocol
            st = protocol.stages(args.protocol, args.temperature, args.tmax, args.pressure, args.pmax,
                                 args.timestep, args.hold, args.anneal_steps)
            steps = sum(s["steps"] for s in st)
            dump = str(result / "traj.lammpstrj") if (args.dump or args.dump_every) else None
            every = interval_steps(args.dump_every, args.timestep) if args.dump_every else max(1, steps // 100)
            if every is None:
                die(2, f"ERROR: cannot read --dump-every {args.dump_every!r}.",
                       "       Use '5ps', '500fs', or a plain step count.")
            text = deckmod.equilibrate(str(data), str(result / "equilibrate.data"), cfg,
                                       protocol.body(st, str(result), args.seed), dump=dump,
                                       dump_every=every, override=override)
            plan["result"] = str(result / "equilibrate.data")
            plan["dump"] = dump
            plan["protocol"] = args.protocol
            plan["pressure"] = args.pressure
            plan["stages"] = st
        elif args.mode == "relax":
            steps = args.steps if args.steps is not None else 20000
            text = deckmod.real_relax(str(data), str(result / "relaxed.data"),
                                      cfg, min_steps=steps, override=override)
            plan["result"] = str(result / "relaxed.data")
        else:
            steps = args.steps if args.steps is not None else 100000
            dump = str(result / "traj.lammpstrj") if (args.dump or args.dump_every) else None
            every = None
            if args.dump_every:
                every = interval_steps(args.dump_every, args.timestep)
                if every is None:
                    die(2, f"ERROR: cannot read --dump-every {args.dump_every!r}.",
                           "       Use '5ps', '500fs', or a plain step count.")
            text = deckmod.dynamics(str(data), str(result / f"{args.mode}.data"),
                                    cfg, args.mode, temp=args.temperature,
                                    press=args.pressure, steps=steps,
                                    timestep=args.timestep, seed=args.seed,
                                    dump=dump, override=override, dump_every=every)
            plan["result"] = str(result / f"{args.mode}.data")
            plan["dump"] = dump
            plan["pressure"] = args.pressure
        if args.mode != "relax":
            plan["restart"] = deckmod.restart_of(plan["result"])
            plan["eqcheck"] = str(skill_dir("equilibration-check") / "scripts" / "eqcheck.py")
        plan["steps"] = steps
        n = 0
        for line in Path(data).read_text(errors="replace").splitlines():
            f = line.split()
            if len(f) >= 2 and f[1] == "atoms" and f[0].isdigit():
                n = int(f[0]); break
        plan["atoms"] = n

    # Alerts, not gates: an ALERT is shown with the plan and the plan goes on. Only a run that cannot exist at
    # all -- no mode, no force field -- stops before this point. A cutoff longer than half the shortest box side
    # lets an atom see the same neighbour through two periodic images.
    alerts = []

    cut = deckmod.longest_cutoff(text)
    box = box_lengths(data)
    if cut and box and cut > min(box) / 2:
        alerts.append(
            f"cutoff {cut} A exceeds half the shortest box side "
            f"({min(box) / 2:.2f} A): an atom can see the same neighbour through "
            f"two periodic images. LAMMPS usually still runs it. A shorter cutoff "
            f"via --settings, or more molecules, removes it.")

    if args.mode in ("npt", "equilibrate"):
        nmol = n_molecules(data)
        if nmol is not None and nmol < 2:
            alerts.append(
                "NPT on a single molecule: a barostat has nothing to press on, so "
                "the box collapses and the run usually dies in the electrostatics. "
                "--mode nvt is the meaningful one for one molecule.")

    # The deck's timestep is --timestep; a settings file's own timestep is named
    # when it differs.
    ts = (override or {}).get("styles", {}).get("timestep")
    if ts is not None and not is_structure and args.mode in ("nvt", "npt", "equilibrate"):
        try:
            same = float(ts) == args.timestep
        except ValueError:
            same = False
        if not same:
            alerts.append(
                f"timestep: the settings file says {ts} fs, the deck uses {args.timestep} fs "
                f"(--timestep). Re-run plan with --timestep {ts} to use the file's.")

    # SHAKE is never added: a timestep of 2 fs or more without it gets a suggestion, the run goes on.
    fixes = (override or {}).get("fixes", [])
    if not is_structure and args.mode in ("nvt", "npt") and args.timestep >= 2.0 and \
            not any(w in ("shake", "rattle") for f in fixes for w in f.split()[3:4]):
        alerts.append(
            f"timestep {args.timestep} fs without SHAKE: bonds to H vibrate in about 10 fs, so 2 fs or more "
            f"usually needs them held fixed. Add a fix shake line to the settings file, or use --timestep 1.")

    plan["alerts"] = alerts

    (work / "in.lammps").write_text(text)
    plan["deck"] = str(work / "in.lammps")

    # The MPI tasks follow the system size, not runner.local.ntasks: roughly one per 200 atoms, 1 to 16 (below
    # 200 atoms a task costs more in communication than it adds). --cpus sets it.
    if args.cpus is None:
        args.cpus = max(1, min(16, plan["atoms"] // 200 or 1))
        plan["cpus_auto"] = True

    runner = (cfg.get("runner") or {})
    s = (runner.get("slurm") or {})
    mode_run = runner.get("mode", "slurm")
    if mode_run == "slurm" and not s.get("default_partition"):
        die(4, "ERROR: runner.slurm.default_partition is not set in molagent.json.")
    # Minimisation is short; dynamics is not.
    hours = {"relax": 1, "equilibrate": 48}.get(args.mode, 24)
    plan["slurm"] = {
        "mode": mode_run, "partition": s.get("default_partition", ""),
        "account": s.get("account", ""), "qos": s.get("qos", ""),
        "submitter": s.get("submitter", "sbatch"),
        "time": f"{hours:02d}:00:00", "mem": "8gb",
        "ntasks": int(args.cpus),
    }
    (out / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    (out / ".job" / "STATE").write_text("PLANNED\n")
    (out / ".job" / "STATE.detail").write_text(f"mode={args.mode}, {plan['atoms']} atoms\n")
    print("STATE=PLANNED")
    print(f"PLAN_JSON={out / '.job' / 'plan.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
