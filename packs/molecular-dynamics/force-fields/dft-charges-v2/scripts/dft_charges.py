#!/usr/bin/env python3
"""dft_charges.py: Hirshfeld-CM5 charges from Gaussian, for one molecule or a polymer repeat unit.

  pick <monomer.mol2> --head-id H --tail-id T [--max-atoms 250] [--pref 150 200] [--n-units N]
      the odd oligomer length for the Gaussian run of a monomer
  com <structure> <out_dir> --title T [--method M062X] [--basis 6-31G(d)] [--nproc 64] [--memgb 160] [--route R]
      <out_dir>/<T>.com, Opt pop=Hirshfeld, written by gaussian-input-builder in a batch job (build_com.slurm)
  job <com> [--walltime H:MM:SS]
      <dir>/run_g16.slurm with the %nprocshared of <com> and its %mem + 15 %, submitted after the preflight
  check <log>
      the finished log holds an optimized geometry and its CM5 block
  apply <log> <mol2> [--com <com>] [--target <file>]... [-o <out.mol2>]
      the CM5 charges of <log> into <mol2> (in place, or -o) and into each --target (a mol2 or LAMMPS data file
      of the same molecule, such as forcefield-opls's final.lmp and details/final.mol2), atoms matched by the
      bond graph
  split --oligomer O.mol2 --log O.log --monomer M.mol2 --head-id H --tail-id T --n-units N [--level TEXT]
        --out M.charges.json [--write-monomer-mol2 M.mol2]
      the interior, head-terminal and tail-terminal charge sets of a monomer, from its oligomer's log
  sidecar --sidecar M.charges.json --target <chain .mol2 or LAMMPS data> --n-units N --out <file>
      the three sets onto a chain built from the monomer

Structure files are read and written with structure-convert's molio, the CM5 block with gaussian-parse-output's
cm5_rows; the settings through lib/molagent_config.py, jobs through lib/molagent_runner.py. Every charged
file goes through lib/check_charges.py: exit 0 PASS, 3 FAIL (the file renamed <file>.QUARANTINE).
Standard library."""
import argparse
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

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
sys.path.insert(0, str(skill_dir("gaussian-parse-output") / "scripts"))
import molio  # noqa: E402
from molio import elements, fmt_lammps, fmt_mol2, fmt_qc, lammps_full  # noqa: E402
from parse_output import CM5_HEADER, cm5_rows, parse_route_cards  # noqa: E402
from check_charges import gate  # noqa: E402

BUILD_COM = os.path.join(HERE, "build_com.slurm")


class Stop(Exception):
    """A refusal: printed as ERROR: <message>, exit 1."""


# ---------------------------------------------------------------- reading

def read_mol2(path, frame=1):
    """(molio Structure, text) of a mol2."""
    text = molio.read_text(path)
    try:
        return fmt_mol2.read(text, frame, path), text
    except ValueError as e:
        raise Stop(f"{path}: {e}")


def graph(path):
    """({id: element}, {id: set of bonded ids}, {id: xyz}) of a mol2, LAMMPS data file or Gaussian input."""
    f = molio.for_read(path)
    if f is molio.Data:
        try:
            d = lammps_full.read(path)
        except lammps_full.DataError as e:
            raise Stop(f"{path}: {e}")
        mass = {t: float(rest.split("#")[0].split()[0]) for t, rest in d.coeffs("Masses")}
        el = {}
        for a in d.atoms:
            e = elements.from_mass(mass[a.type])[0] if a.type in mass else None
            if not e:
                raise Stop(f"{path}: no element for atom {a.id} (type {a.type}, mass {mass.get(a.type)})")
            el[a.id] = e
        adj = {a.id: set() for a in d.atoms}
        for _, _, (i, j), _ in d.rows("Bonds"):
            adj[i].add(j)
            adj[j].add(i)
        return el, adj, {a.id: (a.x, a.y, a.z) for a in d.atoms}
    if f is molio.MOL2:
        s, _ = read_mol2(path)
        ids = [a.id for a in s.atoms]
    else:
        try:
            s = molio.read(path, fmt_qc.GaussianInput if f is None else f)
        except ValueError as e:
            raise Stop(f"{path}: {e}")
        ids = list(range(1, len(s.atoms) + 1))
    adj = {i: set() for i in ids}
    for i, j, _ in s.bonds:
        adj[ids[i]].add(ids[j])
        adj[ids[j]].add(ids[i])
    return {i: a.el for i, a in zip(ids, s.atoms)}, adj, {i: a.xyz for i, a in zip(ids, s.atoms)}


def cm5(log):
    """The CM5 rows of `log`, their total spread to exactly 0 at 6 decimals: [(index, symbol, charge)]."""
    try:
        rows, tot = cm5_rows(molio.read_text(log))
    except ValueError:
        raise Stop(f"CM5 header not found in {log}")
    raw = sum(q for _, _, q in rows)
    rows = neutralize_balance(rows, n_decimals=6)
    print(f"cm5: {len(rows)} atoms from {log}, log Tot-q = {tot:.6e}, sum-of-per-atom = {raw:.6e}, "
          f"after balanced redistribution = {sum(q for _, _, q in rows):.3e}")
    return rows


def neutralize_balance(rows, n_decimals=6):
    """Neutralize total charge to exact 0 at n_decimals precision.

    1. Even-distribute the raw residual across all atoms (full precision).
    2. Round each charge to n_decimals (working in integer 10^n_decimals units
       to avoid float drift).
    3. Compute integer residual; deterministically bump |residual| atoms by
       sign(-residual) * 1 unit, picked at constant stride for symmetry.

    Result: every output charge is an EXACT multiple of 10^-n_decimals, and
    sum is exactly 0 at that precision.
    """
    n = len(rows)
    if n == 0:
        return rows
    factor = 10 ** n_decimals

    raw_total = sum(q for _, _, q in rows)
    delta = -raw_total / n
    adjusted = [(aid, elem, q + delta) for aid, elem, q in rows]

    int_q = [[aid, elem, round(q * factor)] for aid, elem, q in adjusted]
    int_total = sum(row[2] for row in int_q)

    if int_total != 0:
        sign = -1 if int_total > 0 else 1
        amount = abs(int_total)
        full_rounds, leftover = divmod(amount, n)
        if full_rounds:
            for row in int_q:
                row[2] += sign * full_rounds
        if leftover:
            order = sorted(range(n), key=lambda i: int_q[i][0])
            stride = max(1, n // leftover)
            placed = 0
            for k in range(0, n, stride):
                if placed >= leftover:
                    break
                int_q[order[k]][2] += sign
                placed += 1
            # If stride+integer-division undershot, fill from the front.
            k = 0
            while placed < leftover:
                int_q[order[k]][2] += sign
                placed += 1
                k += 1

    return [(row[0], row[1], row[2] / factor) for row in int_q]


# ---------------------------------------------------------------- the atom map

def wl_labels(elements, adj, max_rounds=30):
    """WL canonical labeling. Initial label = element, then refine by neighbor labels."""
    label = {a: elements[a] for a in elements}
    for _ in range(max_rounds):
        new_t = {a: (label[a], tuple(sorted(label[u] for u in adj[a])))
                 for a in elements}
        unique = sorted(set(new_t.values()))
        canon = {t: i for i, t in enumerate(unique)}
        new_lbl = {a: canon[new_t[a]] for a in elements}
        if new_lbl == label:
            break
        label = new_lbl
    return label


def map_atoms(cached_elem, cached_adj, our_elem, our_adj):
    """Combine into one graph, WL-label, match by buckets."""
    our_offset = max(cached_elem.keys()) + 100

    combined_elem = {}
    combined_adj = defaultdict(set)
    for a, e in cached_elem.items():
        combined_elem[a] = e
        combined_adj[a].update(cached_adj[a])
    for a, e in our_elem.items():
        b = a + our_offset
        combined_elem[b] = e
        combined_adj[b].update(u + our_offset for u in our_adj[a])

    labels = wl_labels(combined_elem, dict(combined_adj))

    cached_lbl = {a: labels[a] for a in cached_elem}
    our_lbl = {a: labels[a + our_offset] for a in our_elem}

    cb = defaultdict(list)
    ob = defaultdict(list)
    for a, lb in cached_lbl.items():
        cb[lb].append(a)
    for a, lb in our_lbl.items():
        ob[lb].append(a)

    cs = {lb: len(v) for lb, v in cb.items()}
    osz = {lb: len(v) for lb, v in ob.items()}
    if cs != osz:
        raise Stop("WL bucket sizes differ — graphs not isomorphic")

    mapping = {}
    ambiguous = 0
    for label in cb:
        ambiguous += len(cb[label]) > 1
        for c, o in zip(sorted(cb[label]), sorted(ob[label])):
            mapping[c] = o
    return mapping, ambiguous


def keeps_bonds(mapping, cached_adj, our_adj):
    """True when every bond of the first graph maps to a bond of the second."""
    return all(mapping[u] in our_adj[mapping[a]] for a in mapping for u in cached_adj[a])


def refine(colors, adj):
    """Colour refinement until no class splits: a colour becomes (colour, sorted colours of the bonded atoms)."""
    k = len(set(colors.values()))
    while True:
        sig = {a: (colors[a], tuple(sorted(colors[u] for u in adj[a]))) for a in colors}
        canon = {t: i for i, t in enumerate(sorted(set(sig.values())))}
        colors = {a: canon[sig[a]] for a in colors}
        if len(canon) == k:
            return colors
        k = len(canon)


def fit_order(c, cands, cc, oc, cached_xyz, our_xyz, nearest=16):
    """`cands` ordered by how well their distances to the atoms already mapped (singleton classes) match those
    of `c`, over the `nearest` such atoms to `c`; by id when coordinates are missing."""
    pairs = [(cc[k][0], oc[k][0]) for k in cc if len(cc[k]) == 1 and len(oc.get(k, ())) == 1]
    if c not in cached_xyz or not pairs or any(a not in cached_xyz or b not in our_xyz for a, b in pairs) or \
            any(o not in our_xyz for o in cands):
        return sorted(cands)
    d = lambda p, q: ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2) ** 0.5  # noqa: E731
    near = sorted(pairs, key=lambda ab: d(cached_xyz[c], cached_xyz[ab[0]]))[:nearest]
    score = {o: sum(abs(d(cached_xyz[c], cached_xyz[a]) - d(our_xyz[o], our_xyz[b])) for a, b in near) for o in cands}
    return sorted(cands, key=lambda o: (round(score[o], 4), o))


def search_map(cached_elem, cached_adj, our_elem, our_adj, cached_xyz=None, our_xyz=None, budget=100000, first=None):
    """A map keeping every element and bond, by individualization and refinement on the combined graph: one
    atom of the smallest class with more than one atom gets a new colour on each side, then refinement, while
    the class sizes of the two sides agree; on a disagreement the next atom of that class on our side is tried,
    in the order of fit_order; `first` = (cached atom, our atom) starts with that pair. None when no such map
    is found within `budget` tries."""
    off = max(cached_elem) + 100
    adj = {a: set(cached_adj[a]) for a in cached_elem}
    adj.update({a + off: {u + off for u in our_adj[a]} for a in our_elem})
    elems = sorted(set(cached_elem.values()) | set(our_elem.values()))
    colors = {a: elems.index(e) for a, e in cached_elem.items()}
    colors.update({a + off: elems.index(e) for a, e in our_elem.items()})
    if first:
        colors[first[0]] = colors[first[1] + off] = len(elems)
    stack = []
    while True:
        colors = refine(colors, adj)
        cc, oc = defaultdict(list), defaultdict(list)
        for a in cached_elem:
            cc[colors[a]].append(a)
        for a in our_elem:
            oc[colors[a + off]].append(a)
        if {k: len(v) for k, v in cc.items()} == {k: len(v) for k, v in oc.items()}:
            multi = [k for k, v in cc.items() if len(v) > 1]
            if not multi:
                return {cc[k][0]: oc[k][0] for k in cc}
            k = min(multi, key=lambda x: (len(cc[x]), min(cc[x])))
            c = min(cc[k])
            stack.append([colors, c, fit_order(c, oc[k], cc, oc, cached_xyz or {}, our_xyz or {}), 0])
        while stack and stack[-1][3] == len(stack[-1][2]):
            stack.pop()
        budget -= 1
        if not stack or budget < 0:
            return None
        base, c, cands, i = stack[-1]
        stack[-1][3] += 1
        colors = dict(base)
        colors[c] = colors[cands[i] + off] = max(base.values()) + 1


def fit_rms(mapping, cached_xyz, our_xyz, cut=4.0):
    """RMS difference between the distances of first-graph atom pairs closer than `cut` and those of their
    mapped atoms."""
    d = lambda p, q: ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2) ** 0.5  # noqa: E731
    ids = sorted(mapping)
    s, n = 0.0, 0
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            dc = d(cached_xyz[a], cached_xyz[b])
            if dc < cut:
                s += (dc - d(our_xyz[mapping[a]], our_xyz[mapping[b]])) ** 2
                n += 1
    return (s / n) ** 0.5 if n else 0.0


def best_map(cached_elem, cached_adj, our_elem, our_adj, cached_xyz, our_xyz):
    """search_map; when no atom is alone in its class at the start (a graph with a symmetry of the whole
    molecule) and both files have coordinates, one search per atom of the first class tried, and the map that
    fits the geometries best (fit_rms) kept."""
    off = max(cached_elem) + 100
    adj = {a: set(cached_adj[a]) for a in cached_elem}
    adj.update({a + off: {u + off for u in our_adj[a]} for a in our_elem})
    elems = sorted(set(cached_elem.values()) | set(our_elem.values()))
    colors = {a: elems.index(e) for a, e in cached_elem.items()}
    colors.update({a + off: elems.index(e) for a, e in our_elem.items()})
    colors = refine(colors, adj)
    cc, oc = defaultdict(list), defaultdict(list)
    for a in cached_elem:
        cc[colors[a]].append(a)
    for a in our_elem:
        oc[colors[a + off]].append(a)
    have_xyz = len(cached_xyz) == len(cached_elem) and len(our_xyz) == len(our_elem)
    if any(len(v) == 1 for v in cc.values()) or not have_xyz:
        return search_map(cached_elem, cached_adj, our_elem, our_adj, cached_xyz, our_xyz)
    k = min(cc, key=lambda x: (len(cc[x]), min(cc[x])))
    found = []
    for o in sorted(oc.get(k, ())):
        m = search_map(cached_elem, cached_adj, our_elem, our_adj, cached_xyz, our_xyz, first=(min(cc[k]), o))
        if m is not None:
            found.append((round(fit_rms(m, cached_xyz, our_xyz), 6), o, m))
    return min(found, key=lambda f: f[:2])[2] if found else None


def h_count_check(mapping, cached_elem, cached_adj, our_elem, our_adj):
    mismatches = []
    for c_id, o_id in mapping.items():
        if cached_elem[c_id] == "H":
            continue
        ch = sum(1 for u in cached_adj[c_id] if cached_elem[u] == "H")
        oh = sum(1 for u in our_adj[o_id] if our_elem[u] == "H")
        if ch != oh:
            mismatches.append((c_id, o_id, cached_elem[c_id], ch, oh))
    return mismatches


def atom_map(src, dst, src_path, dst_path):
    """{atom id of src: atom id of dst} keeping every element and bond. The WL map; the search (best_map) when
    it breaks a bond, or when atoms only the geometry tells apart share a WL class and both sides have
    coordinates."""
    se, sa, sx = src
    de, da, dx = dst
    if len(se) != len(de):
        raise Stop(f"atom count mismatch: {src_path} has {len(se)}, {dst_path} {len(de)}")
    if Counter(se.values()) != Counter(de.values()):
        raise Stop(f"element histogram mismatch: {src_path} {dict(Counter(se.values()))}, "
                   f"{dst_path} {dict(Counter(de.values()))}")
    mapping, ambiguous = map_atoms(se, sa, de, da)
    have_xyz = len(sx) == len(se) and len(dx) == len(de)
    if not keeps_bonds(mapping, sa, da) or (ambiguous and have_xyz):
        found = best_map(se, sa, de, da, sx, dx)
        if found is not None and keeps_bonds(found, sa, da):
            mapping = found
        elif not keeps_bonds(mapping, sa, da):
            raise Stop(f"no atom map of {src_path} onto {dst_path} keeps every bond — graphs not isomorphic")
    bad = [(c, o) for c, o in mapping.items() if se[c] != de[o]]
    if bad:
        raise Stop("element-symbol mismatch on mapped pairs: " + ", ".join(f"{c}->{o}" for c, o in bad[:10]))
    mism = h_count_check(mapping, se, sa, de, da)
    if mism:
        raise Stop("H-count-per-heavy-atom mismatch (tautomer or graph difference): " +
                   ", ".join(f"{c} ({e}, {ch}H) -> {o} ({oh}H)" for c, o, e, ch, oh in mism[:10]))
    return mapping


# ---------------------------------------------------------------- writing

def write_checked(path, text_or_data, net=0):
    """Write a charged mol2 text or lammps_full.DataFile through a temporary file and the charge check; on PASS
    it becomes `path`, on FAIL `path`.QUARANTINE. Returns the check's exit code."""
    root, ext = os.path.splitext(path)
    part = root + ".part" + ext
    if isinstance(text_or_data, str):
        molio.write_text(part, text_or_data)
    else:
        lammps_full.write(text_or_data, part)
    rc = gate(part, net, quarantine=False, ask_h=False)
    if rc == 0:
        os.replace(part, path)
    else:
        os.replace(part, path + ".QUARANTINE")
        print(f"{path}.QUARANTINE written: its charges are not usable; {path} was not changed")
    return rc


def charge_file(path, q_by_id):
    """`path` (a mol2 or LAMMPS data file) with the charges {atom id: q}, through the charge check."""
    if molio.for_read(path) is molio.Data:
        d = lammps_full.read(path)
        for a in d.atoms:
            a.q = q_by_id[a.id]
        return write_checked(path, d)
    s, text = read_mol2(path)
    return write_checked(path, fmt_mol2.replace_charges(text, [q_by_id[a.id] for a in s.atoms]))


# ---------------------------------------------------------------- pick

MAX_ATOMS = 250
PREF_LO, PREF_HI = 150, 200
MIN_N = 3


def predict(n, n_mono):
    return n * n_mono - 2 * (n - 1)


def choose(n_mono, max_atoms, pref_lo, pref_hi):
    """Largest odd n within budget, preferring a total inside the window."""
    feasible = []
    n = MIN_N
    while True:
        tot = predict(n, n_mono)
        if tot > max_atoms:
            break
        feasible.append((n, tot))
        n += 2
        if n > 999:
            break

    if not feasible:
        return MIN_N, predict(MIN_N, n_mono), "too_big"

    in_window = [(n, t) for n, t in feasible if pref_lo <= t <= pref_hi]
    if in_window:
        n, tot = in_window[-1]
        return n, tot, "ok"

    n, tot = feasible[-1]
    return n, tot, ("too_small" if tot < pref_lo else "ok")


def cmd_pick(a):
    s, _ = read_mol2(a.monomer)
    atoms = [(x.id, x.el) for x in s.atoms]
    n_mono = len(atoms)
    el = dict(atoms)
    for name, v in (("--head-id", a.head_id), ("--tail-id", a.tail_id)):
        if v not in el:
            raise Stop(f"{name}={v} is not an atom ID in {a.monomer} (1..{n_mono})")
    if a.head_id == a.tail_id:
        raise Stop("--head-id and --tail-id must differ")
    lo, hi = a.pref
    if a.n_units is not None:
        if a.n_units % 2 == 0:
            raise Stop("--n-units must be odd so a middle unit exists")
        n, tot = a.n_units, predict(a.n_units, n_mono)
        verdict, source = ("ok" if tot <= a.max_atoms else "too_big"), "forced"
    else:
        (n, tot, verdict), source = choose(n_mono, a.max_atoms, lo, hi), "rule"
    print("MONOMER_ATOMS=%d" % n_mono)
    print("HEAD=%d HEAD_ELEMENT=%s" % (a.head_id, el[a.head_id]))
    print("TAIL=%d TAIL_ELEMENT=%s" % (a.tail_id, el[a.tail_id]))
    print("N_UNITS=%d" % n)
    print("N_UNITS_SOURCE=%s" % source)
    print("MIDDLE_UNIT=%d" % ((n + 1) // 2))
    print("OLIGOMER_ATOMS=%d" % tot)
    print("INTERIOR_SET_ATOMS=%d" % (n_mono - 2))
    print("HEAD_SET_ATOMS=%d" % (n_mono - 1))
    print("TAIL_SET_ATOMS=%d" % (n_mono - 1))
    print("BUDGET_MAX=%d PREFERRED=%d-%d" % (a.max_atoms, lo, hi))
    print("VERDICT=%s" % verdict)
    if verdict == "too_big":
        print("NOTE=even a trimer exceeds the budget; ask the user about truncating sidechains")
    elif verdict == "too_small":
        print("NOTE=largest odd n still below the preferred window; cheap but valid")
    return 0


# ---------------------------------------------------------------- com, job

def slurm_args(sl):
    return [f"--{o}={sl[k]}" for k, o in (("account", "account"), ("default_partition", "partition"),
                                           ("qos", "qos")) if sl.get(k)]


def cmd_com(a):
    import molagent_config as mc
    import molagent_runner as mr
    out = os.path.abspath(a.out_dir)
    os.makedirs(out, exist_ok=True)
    env = {"STRUCT_IN": os.path.abspath(a.structure), "OUT_DIR": out, "TITLE": a.title, "METHOD": a.method,
           "BASIS": a.basis, "NPROC": str(a.nproc), "MEMGB": str(a.memgb)}
    if a.route:
        env["ROUTE"] = a.route
    os.environ.update(env)
    report = os.path.join(out, "build_com.report")
    if os.path.exists(report):
        os.remove(report)
    try:
        if mc.runner_mode() == "slurm":
            mr.submit_slurm(BUILD_COM, ["--wait", f"--output={out}/build_com.job.out"] + slurm_args(mc.slurm_defaults()))
        else:
            mr.run_local(["bash", BUILD_COM])
    except subprocess.CalledProcessError as e:  # the job's own exit; its report says why
        print(f"job: exit {e.returncode}")
    if not os.path.exists(report):
        raise Stop(f"no {report}: the job did not run; see {out}/build_com.job.out")
    text = molio.read_text(report)
    for ln in text.splitlines():
        print(f"  {ln}")
    if "gate=STOP REVIEW_REQUIRED" in text:
        return 3
    if "gate=STOP" in text:
        return 4
    com = os.path.join(out, a.title + ".com")
    if "wrote=" not in text or not os.path.exists(com):
        return 5
    route = re.search(r"^route=(.*)$", text, re.M)
    if not route or "pop=hirshfeld" not in route.group(1).lower():
        raise Stop(f"the route of {com} has no pop=Hirshfeld: that run gives no CM5 charges")
    print(f"COM={com}")
    return 0


def gb(text):
    """'160GB' / '160gb' / '163840MB' / '160' as GB."""
    m = re.match(r"^\s*([0-9.]+)\s*([a-zA-Z]*)\s*$", text)
    if not m:
        return None
    v, unit = float(m.group(1)), m.group(2).lower()
    return {"": v, "gb": v, "g": v, "mb": v / 1024.0, "m": v / 1024.0, "tb": v * 1024.0, "t": v * 1024.0,
            "kb": v / 1048576.0, "k": v / 1048576.0}.get(unit)


def cmd_job(a):
    import molagent_config as mc
    import molagent_runner as mr
    com = os.path.abspath(a.com)
    d, stem = os.path.dirname(com), os.path.splitext(os.path.basename(com))[0]
    link0 = {}
    for ln in molio.read_text(com).splitlines():
        m = re.match(r"^\s*%(\w+)\s*=\s*(\S+)", ln)
        if m:
            link0[m.group(1).lower()] = m.group(2)
    try:
        nproc = int(link0["nprocshared"])
        mem = gb(link0["mem"])
    except (KeyError, ValueError):
        raise Stop(f"{com} has no %nprocshared and %mem lines")
    if mem is None:
        raise Stop(f"{com}: %mem={link0['mem']} is no memory size")
    cfg, sl = mc.config(), mc.slurm_defaults()
    b, cl = cfg.get("binaries") or {}, cfg.get("cluster") or {}
    if not b.get("gaussian_module"):
        print("ERROR: set binaries.gaussian_module in molagent.json")
        return 4
    req = sl.get('request_walltime_h')
    walltime = a.walltime or (mc.slurm_time(req) if req is not None else None)
    memtxt = f"{math.ceil(mem * 1.15)}gb"  # above %mem: Gaussian and the system need memory of their own
    lines = ["#!/bin/bash", f"#SBATCH --job-name={stem}", "#SBATCH --nodes=1", f"#SBATCH --ntasks={nproc}",
             f"#SBATCH --mem={memtxt}"] + ([f"#SBATCH --time={walltime}"] if walltime else [])
    lines += ["#SBATCH " + x for x in slurm_args(sl)]
    lines += [f"#SBATCH --output={d}/{stem}.slurm.out", "",
              f"{cl.get('module_load_cmd') or 'module load'} {b['gaussian_module']}", "",
              f"export GAUSS_SCRDIR={cl.get('scratch_dir') or '/tmp/$SLURM_JOB_ID'}", 'mkdir -p "$GAUSS_SCRDIR"', "",
              f'cd "{d}"', f"{b.get('gaussian') or 'g16'} < {stem}.com > {stem}.log", "rc=$?", "",
              'rm -rf "$GAUSS_SCRDIR"', "exit $rc"]
    job = os.path.join(d, "run_g16.slurm")
    molio.write_text(job, "\n".join(lines) + "\n")
    print(f"JOB={job}  ntasks={nproc} mem={memtxt}, the %nprocshared and the %mem + 15 % of {com}")
    if mc.runner_mode() != "slurm":
        mr.run_local(["bash", job], cwd=d)
        print(f"LOG={os.path.join(d, stem + '.log')}")
        return 0
    mr.preflight(sl.get("account"))
    try:
        jobid = mr.submit_slurm(job)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: submitter exit {e.returncode}: {(e.stderr or '').strip()}")
        return e.returncode or 1
    print(f"Submitted batch job {jobid}")
    return 0


# ---------------------------------------------------------------- check

def cmd_check(a):
    text = molio.read_text(a.log)
    lines = text.split("\n")
    nt = text.count("Normal termination of Gaussian")
    opt_at = [i for i, ln in enumerate(lines) if "Optimization completed" in ln]
    cm5_at = [i for i, ln in enumerate(lines) if CM5_HEADER in ln]
    route = " ".join(parse_route_cards(lines)).lower()
    is_opt = re.search(r"\bopt\b", route) is not None
    print(f"normal_termination={nt} optimization_completed={len(opt_at)} cm5_blocks={len(cm5_at)} "
          f"opt_route={'yes' if is_opt else 'no'}")
    if not cm5_at:
        print("LOG=STOP no CM5 block: the route has no pop=Hirshfeld, so this log gives no CM5 charges")
        return 1
    if not nt:
        print("LOG=STOP no Normal termination: the run did not finish")
        return 1
    if is_opt and not opt_at:
        print("LOG=STOP no Optimization completed: the geometry is not a stationary point")
        return 1
    if is_opt and cm5_at[-1] < opt_at[0]:
        pos = sum(len(ln) + 1 for ln in lines[:cm5_at[-1]])
        try:
            at_cm5 = fmt_qc.read_gaussian_output(text[:pos], -1, a.log)
            final = fmt_qc.read_gaussian_output(text, -1, a.log)
        except ValueError as e:
            raise Stop(f"{a.log}: {e}")
        shift = max(((p.x - q.x) ** 2 + (p.y - q.y) ** 2 + (p.z - q.z) ** 2) ** 0.5
                    for p, q in zip(at_cm5.atoms, final.atoms))
        print(f"cm5_line={cm5_at[-1] + 1} opt_line={opt_at[0] + 1} cm5_geometry_shift={shift:.4f} A")
        if shift >= 5e-5:
            print("LOG=STOP the CM5 block is at another geometry than the optimized one: run a single point with "
                  "pop=Hirshfeld at the final geometry")
            return 1
    print("LOG=OK")
    return 0


# ---------------------------------------------------------------- apply

def cmd_apply(a):
    rows = cm5(a.log)
    s, text = read_mol2(a.mol2)
    mol_ids = [x.id for x in s.atoms]
    if a.com:
        ce, cadj, cxyz = graph(a.com)
        if [ce[k] for k in sorted(ce)] != [sym for _, sym, _ in rows]:
            raise Stop(f"the atoms of {a.com} are not those of {a.log}, in order")
        if not any(cadj.values()):
            raise Stop(f"{a.com} carries no connectivity (geom=connectivity): map the log through the mol2 it was "
                       f"run from")
        m = atom_map((ce, cadj, cxyz), graph(a.mol2), a.com, a.mol2)
        q = {m[k]: rows[k - 1][2] for k in ce}
        print(f"order: {a.log} through {a.com} onto {a.mol2}, every bond kept")
    else:
        el = [x.el for x in s.atoms]
        if len(el) != len(rows):
            raise Stop(f"atom count mismatch: {a.log} has {len(rows)}, {a.mol2} {len(el)}")
        bad = [(k + 1, e, r[1]) for k, (e, r) in enumerate(zip(el, rows)) if e != r[1]]
        if bad:
            raise Stop(f"the atoms of {a.log} are not those of {a.mol2} in file order (position {bad[0][0]}: "
                       f"{bad[0][1]} in the mol2, {bad[0][2]} in the log): give the .com the log was run from "
                       f"with --com")
        q = {i: r[2] for i, r in zip(mol_ids, rows)}
        print(f"order: the atoms of {a.log} are those of {a.mol2}, in file order")
    out = a.output or a.mol2
    rc = write_checked(out, fmt_mol2.replace_charges(text, [q[i] for i in mol_ids]))
    print(f"wrote {out}: {len(q)} charges, total q = {sum(q.values()):.3e}" if rc == 0 else f"stopped at {out}")
    if rc:
        return rc
    src = graph(out)
    for t in a.target:
        m = atom_map(src, graph(t), out, t)
        rc = charge_file(t, {m[i]: q[i] for i in q})
        print(f"target {t}: {len(m)} atoms mapped from {out}, every bond kept" if rc == 0 else f"stopped at {t}")
        if rc:
            return rc
    return 0


# ---------------------------------------------------------------- split

def cmd_split(a):
    n, head, tail = a.n_units, a.head_id, a.tail_id
    if a.regio != "ht":
        raise Stop("regio '%s' is not supported; only 'ht' keeps the terminal sets well defined" % a.regio)
    if n < 3 or n % 2 == 0:
        raise Stop("--n-units must be odd and at least 3 (got %d)" % n)

    mono, mono_text = read_mol2(a.monomer)
    n_mono = len(mono.atoms)
    mono_ids = [x.id for x in mono.atoms]
    mono_el = {x.id: x.el for x in mono.atoms}
    for nm, v in (("head-id", head), ("tail-id", tail)):
        if v not in mono_el:
            raise Stop("--%s=%d is not an atom of %s" % (nm, v, a.monomer))

    charges = sorted(cm5(a.log), key=lambda r: r[0])

    oli, _ = read_mol2(a.oligomer)
    if any(x.resid is None for x in oli.atoms):
        raise Stop("%s atom lines have no resid column" % a.oligomer)
    if len(oli.atoms) != len(charges):
        raise Stop("oligomer has %d atoms but the log gave %d CM5 rows" % (len(oli.atoms), len(charges)))
    for k, (x, c) in enumerate(zip(oli.atoms, charges), start=1):
        if x.el != c[1]:
            raise Stop("element mismatch at position %d: oligomer %s, log %s (the log is not this oligomer)"
                       % (k, x.el, c[1]))

    units = {}
    for x, c in zip(oli.atoms, charges):
        units.setdefault(x.resid, []).append((x.el, c[2]))
    if sorted(units) != list(range(1, n + 1)):
        raise Stop("oligomer resid values are %s, expected 1..%d" % (sorted(units), n))

    ids_interior = [i for i in mono_ids if i not in (head, tail)]
    ids_head = [i for i in mono_ids if i != tail]   # unit 1 keeps HEAD-H
    ids_tail = [i for i in mono_ids if i != head]   # unit n keeps TAIL-H

    def extract(unit_index, expected_ids, label):
        rows = units[unit_index]
        if len(rows) != len(expected_ids):
            raise Stop("unit %d (%s) has %d atoms but %d were expected — the oligomer was not built with "
                       "--regio ht, or HEAD/TAIL are wrong" % (unit_index, label, len(rows), len(expected_ids)))
        got = {}
        for (el, q), mid in zip(rows, expected_ids):
            if el != mono_el[mid]:
                raise Stop("unit %d (%s): element mismatch, oligomer %s vs monomer atom %d %s"
                           % (unit_index, label, el, mid, mono_el[mid]))
            got[mid] = q
        return got

    middle = (n + 1) // 2
    interior = extract(middle, ids_interior, "interior")
    head_set = extract(1, ids_head, "head-terminal")
    tail_set = extract(n, ids_tail, "tail-terminal")
    for u in range(2, n):
        if len(units[u]) != n_mono - 2:
            raise Stop("interior unit %d has %d atoms, expected %d" % (u, len(units[u]), n_mono - 2))

    def shift(d, per_atom):
        return {k: round(v - per_atom, 6) for k, v in d.items()}

    s_int = sum(interior.values())
    interior = shift(interior, s_int / len(interior))
    resid_int = sum(interior.values())
    if abs(resid_int) > 0:
        k = max(interior, key=lambda x: abs(interior[x]))
        interior[k] = round(interior[k] - resid_int, 6)

    s_joint = sum(head_set.values()) + sum(tail_set.values())
    per = s_joint / (len(head_set) + len(tail_set))
    head_set, tail_set = shift(head_set, per), shift(tail_set, per)
    resid_joint = sum(head_set.values()) + sum(tail_set.values())
    if abs(resid_joint) > 0:
        k = max(head_set, key=lambda x: abs(head_set[x]))
        head_set[k] = round(head_set[k] - resid_joint, 6)

    doc = {
        "monomer_mol2": os.path.basename(a.monomer),
        "monomer_atoms": n_mono,
        "head": head, "tail": tail,
        "regio": a.regio, "tacticity": "iso",
        "oligomer_n": n, "oligomer_atoms": len(oli.atoms),
        "middle_unit": middle,
        "level": a.level or "unrecorded",
        "source_log": a.log,
        "charge_model": "Hirshfeld-CM5",
        "normalization": "interior sum 0; head+tail sum 0 jointly",
        "interior": {str(k): interior[k] for k in sorted(interior)},
        "head_terminal": {str(k): head_set[k] for k in sorted(head_set)},
        "tail_terminal": {str(k): tail_set[k] for k in sorted(tail_set)},
    }
    with open(a.out, "w") as fh:
        json.dump(doc, fh, indent=2, sort_keys=False)
        fh.write("\n")

    print("monomer_atoms=%d  oligomer_n=%d  oligomer_atoms=%d  middle_unit=%d" % (n_mono, n, len(oli.atoms), middle))
    print("interior_atoms=%d  head_atoms=%d  tail_atoms=%d" % (len(interior), len(head_set), len(tail_set)))
    print("expected       =%d               =%d            =%d" % (n_mono - 2, n_mono - 1, n_mono - 1))
    print("sum_interior=%+.9f" % sum(interior.values()))
    print("sum_head=%+.9f  sum_tail=%+.9f  sum_head_plus_tail=%+.9f"
          % (sum(head_set.values()), sum(tail_set.values()), sum(head_set.values()) + sum(tail_set.values())))
    print("sidecar=%s" % a.out)
    if a.write_monomer_mol2:
        col = dict(interior)
        col[head] = head_set[head]    # cap H values come from their own set
        col[tail] = tail_set[tail]
        molio.write_text(a.write_monomer_mol2, fmt_mol2.replace_charges(mono_text, [col[i] for i in mono_ids]))
        print("monomer_mol2=%s  column9_sum=%+.6f  (interior set, plus cap-H values from the terminal sets)"
              % (a.write_monomer_mol2, sum(col.values())))
    return 0


# ---------------------------------------------------------------- sidecar

def unit_class(u, n):
    if u == 1:
        return "head_terminal"
    if u == n:
        return "tail_terminal"
    return "interior"


def cmd_sidecar(a):
    with open(a.sidecar) as fh:
        doc = json.load(fh)
    n = a.n_units
    if doc.get("regio") != a.regio:
        raise Stop("regio mismatch: sidecar was derived under '%s' but the chain is '%s'. Rebuild the chain with "
                   "the sidecar's regio, or recompute charges." % (doc.get("regio"), a.regio))
    if n < 2:
        raise Stop("--n-units must be at least 2 for a chain with two terminals")
    sets = {k: {int(i): q for i, q in doc[k].items()} for k in ("interior", "head_terminal", "tail_terminal")}
    n_mono, head, tail = doc["monomer_atoms"], doc["head"], doc["tail"]
    mono_ids = list(range(1, n_mono + 1))
    expect = {
        "interior": [i for i in mono_ids if i not in (head, tail)],
        "head_terminal": [i for i in mono_ids if i != tail],
        "tail_terminal": [i for i in mono_ids if i != head],
    }
    for k, ids in expect.items():
        if sorted(sets[k]) != ids:
            raise Stop("sidecar set '%s' has %d entries, expected %d for a %d-atom monomer"
                       % (k, len(sets[k]), len(ids), n_mono))

    is_data = molio.for_read(a.target) is molio.Data
    if is_data:
        d = lammps_full.read(a.target)
        atoms = [(x.id, x.mol) for x in d.atoms]
    else:
        s, text = read_mol2(a.target)
        atoms = [(x.id, x.resid) for x in s.atoms]
    if not atoms:
        raise Stop("no atom records found in %s" % a.target)
    seen, pos = {}, {}
    for aid, unit in atoms:
        pos[aid] = seen.get(unit, 0)
        seen[unit] = pos[aid] + 1
    if sorted(seen) != list(range(1, n + 1)):
        raise Stop("target has units %s, expected 1..%d" % (sorted(seen), n))
    for u in sorted(seen):
        want = len(expect[unit_class(u, n)])
        if seen[u] != want:
            raise Stop("unit %d has %d atoms, expected %d for class '%s' — the chain was not built from this "
                       "monomer, or with a different regio" % (u, seen[u], want, unit_class(u, n)))
    q = {}
    for aid, unit in atoms:
        cls = unit_class(unit, n)
        q[aid] = sets[cls][expect[cls][pos[aid]]]
    total = sum(q.values())
    print("patched=%d of %d atoms" % (len(q), len(atoms)))
    print("n_units=%d  monomer_atoms=%d  regio=%s" % (n, n_mono, doc["regio"]))
    print("total_q=%+.9f" % total)
    print("out=%s" % a.out)
    if abs(total) > 1e-6:
        print("ERROR: total charge %+.9f exceeds 1e-6; the sidecar normalization is inconsistent" % total)
        return 1
    if is_data:
        for x in d.atoms:
            x.q = q[x.id]
        return write_checked(a.out, d)
    return write_checked(a.out, fmt_mol2.replace_charges(text, [q[x.id] for x in s.atoms]))


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(allow_abbrev=False, prog="dft_charges.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", allow_abbrev=False)
    p.add_argument("monomer")
    p.add_argument("--head-id", type=int, required=True)
    p.add_argument("--tail-id", type=int, required=True)
    p.add_argument("--max-atoms", type=int, default=MAX_ATOMS)
    p.add_argument("--pref", type=int, nargs=2, default=[PREF_LO, PREF_HI])
    p.add_argument("--n-units", type=int)
    p = sub.add_parser("com", allow_abbrev=False)
    p.add_argument("structure")
    p.add_argument("out_dir")
    p.add_argument("--title", required=True)
    p.add_argument("--method", default="M062X")
    p.add_argument("--basis", default="6-31G(d)")
    p.add_argument("--nproc", type=int, default=64)
    p.add_argument("--memgb", type=int, default=160)
    p.add_argument("--route")
    p = sub.add_parser("job", allow_abbrev=False)
    p.add_argument("com")
    p.add_argument("--walltime")
    p = sub.add_parser("check", allow_abbrev=False)
    p.add_argument("log")
    p = sub.add_parser("apply", allow_abbrev=False)
    p.add_argument("log")
    p.add_argument("mol2")
    p.add_argument("--com")
    p.add_argument("--target", action="append", default=[])
    p.add_argument("-o", "--output")
    p = sub.add_parser("split", allow_abbrev=False)
    for k in ("--oligomer", "--log", "--monomer", "--out"):
        p.add_argument(k, required=True)
    p.add_argument("--head-id", type=int, required=True)
    p.add_argument("--tail-id", type=int, required=True)
    p.add_argument("--n-units", type=int, required=True)
    p.add_argument("--regio", default="ht")
    p.add_argument("--level", default="")
    p.add_argument("--write-monomer-mol2")
    p = sub.add_parser("sidecar", allow_abbrev=False)
    for k in ("--sidecar", "--target", "--out"):
        p.add_argument(k, required=True)
    p.add_argument("--n-units", type=int, required=True)
    p.add_argument("--regio", default="ht")
    a = ap.parse_args(argv)
    try:
        return {"pick": cmd_pick, "com": cmd_com, "job": cmd_job, "check": cmd_check, "apply": cmd_apply,
                "split": cmd_split, "sidecar": cmd_sidecar}[a.cmd](a)
    except Stop as e:
        print(f"ERROR: {e}")
        return 1
    except FileNotFoundError as e:
        print(f"ERROR: {e.filename}: no such file")
        return 1


if __name__ == "__main__":
    sys.exit(main())
