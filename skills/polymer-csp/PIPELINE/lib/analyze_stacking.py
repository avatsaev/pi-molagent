#!/usr/bin/env python3
"""analyze_stacking.py — measure pi-stacking the RIGHT way: ring-by-ring.

WHY THIS EXISTS (a real mistake this prevents):
    An earlier ad-hoc analysis fit ONE plane to a whole polymer backbone and took the
    angle between two chains' planes to decide "pi-stacked or not." That is WRONG for
    conjugated polymers: the backbone has inter-ring twists (e.g. AB = 180 deg), so a
    single "chain plane" is meaningless and its normal is garbage. It reported ~79 deg
    "misalignment" and concluded "no pi-stacking" for a structure that IS pi-stacked.

THE CORRECT METHOD (implemented here):
    1. Split into chains (bond-graph connected components).
    2. Detect INDIVIDUAL rings (smallest cycles), classify each ELEMENT-AGNOSTICALLY:
         aromatic  = every ring atom is sp2 (thiophene/furan/pyrrole/pyridine/
                     benzene/fluorene ...) [the pi-system that matters]
         dioxy     = >=2 O and not all-sp2 (ProDOT/EDOT non-aromatic dioxy ring)
       NOTE: aromaticity is NOT gated on any single element. The earlier "contains S"
       test only recognized thiophene backbones and would wrongly call an all-carbon
       or N/O-heterocycle backbone "not stacked."
    3. For every INTER-chain ring pair, fit each ring's own plane and report:
         interplanar distance (perp), lateral slip, plane-plane angle.
    4. A pair "stacks" if planes are near-parallel (<PARALLEL_TOL) AND centroids close.
    5. Verdict from the AROMATIC-aromatic pairs (thiophene over thiophene), because
       that is the real pi-overlap; also report thiophene-over-dioxy (offset registry).

    NEVER conclude pi-stacking from a single whole-molecule plane. Cross-check the
    number against the GIWAXS peak (a ~3.6 A stack -> q~1.7 A^-1) and a visual (VESTA).

Imports pymatgen -> run on SLURM (RULE #0).
Usage:  python3 analyze_stacking.py <CONTCAR|POSCAR|cif> [--parallel-tol 20] [--dmax 5.5]
"""
import argparse
import numpy as np
from collections import deque, Counter
from pymatgen.core import Structure

RCOV = {"C": 0.76, "H": 0.31, "O": 0.66, "S": 1.05, "N": 0.71}
# a cofacial aromatic pi-stack: planes near-parallel, 3.3-4.0 A apart, modest slip
PI_DMIN, PI_DMAX, PI_SLIP_MAX, PI_ANGLE_MAX = 3.2, 4.0, 2.5, 20.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("structure")
    ap.add_argument("--parallel-tol", type=float, default=25.0,
                    help="max plane-plane angle (deg) to call a ring pair 'parallel'")
    ap.add_argument("--dmax", type=float, default=5.5,
                    help="max ring-centroid distance (A) to consider a pair")
    args = ap.parse_args()

    s = Structure.from_file(args.structure)
    n = len(s); L = s.lattice; fr = s.frac_coords
    sym = [str(x) for x in s.species]

    adj = [set() for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if L.get_distance_and_image(fr[i], fr[j])[0] < \
               RCOV.get(sym[i], .8) + RCOV.get(sym[j], .8) + 0.45:
                adj[i].add(j); adj[j].add(i)

    # chains = connected components
    chain = [-1] * n; c = 0
    for i in range(n):
        if chain[i] < 0:
            q = deque([i]); chain[i] = c
            while q:
                u = q.popleft()
                for v in adj[u]:
                    if chain[v] < 0: chain[v] = c; q.append(v)
            c += 1

    # smallest ring through each edge
    rings = set()
    for u in range(n):
        for v in adj[u]:
            if v <= u:
                continue
            prev = {u: None}; q = deque([u])
            while q:
                x = q.popleft(); stop = False
                for y in adj[x]:
                    if (x == u and y == v) or (x == v and y == u):
                        continue
                    if y not in prev:
                        prev[y] = x
                        if y == v: stop = True; break
                        q.append(y)
                if stop: break
            if v in prev:
                path = [v]
                while path[-1] is not None and path[-1] != u:
                    path.append(prev[path[-1]])
                path = [p for p in path if p is not None]
                if 3 <= len(path) <= 8:
                    rings.add(frozenset(path))

    def is_sp2(i):
        # sp2 (pi-conjugated) atom: carbon with exactly 3 sigma neighbors; ring N
        # (2=pyridine, 3=pyrrole); ring O/S (2, furan/thiophene). sp3 carbons
        # (4 neighbors, e.g. the ProDOT/EDOT -O-CH2- bridge) fail. adj includes H.
        el = sym[i]; deg = len(adj[i])
        if el == "C": return deg == 3
        if el == "N": return deg in (2, 3)
        if el in ("O", "S"): return deg == 2
        return False

    def classify(r):
        els = [sym[i] for i in r]
        # GENERIC (element-agnostic) pi-ring test: a ring is conjugated/aromatic iff
        # EVERY ring atom is sp2. Thiophene(S), furan(O), pyrrole/pyridine(N),
        # benzene/fluorene(all-C) all pass; the ProDOT/EDOT dioxy bridge (sp3 CH2)
        # fails and is reported as non-aromatic. Do NOT gate aromaticity on any one
        # element (the old "S in ring" test only worked for thiophene backbones).
        if all(is_sp2(i) for i in r):
            het = "".join(sorted({e for e in els if e not in ("C", "H")}))
            return f"aromatic({het or 'carbocycle'})"
        if els.count("O") >= 2: return "dioxy(non-arom)"
        return "other"

    def ring_plane(r):
        r = list(r); base = fr[r[0]]; pts = []
        for i in r:
            d = fr[i] - base; d -= np.round(d)
            pts.append(L.get_cartesian_coords(base + d))
        P = np.array(pts); ctr = P.mean(0)
        _, _, vt = np.linalg.svd(P - ctr)
        return ctr, vt[2]

    ringinfo = []
    for r in rings:
        t = classify(r)
        if t == "other":
            continue
        ctr, nrm = ring_plane(r)
        ringinfo.append((chain[next(iter(r))], t, ctr, nrm))

    print(f"structure: {args.structure}")
    print(f"chains: {c} | rings: {dict(Counter((x[0], x[1]) for x in ringinfo))}")
    print()
    print("=== inter-chain ring pairs (parallel < %.0f deg, centroid < %.1f A) ==="
          % (args.parallel_tol, args.dmax))
    print("  ringA               ringB               d_ctr  interplane  slip  angle")
    pairs = []
    for ca, ta, cA, nA in ringinfo:
        for cb, tb, cB, nB in ringinfo:
            if cb <= ca:
                continue
            df = L.get_fractional_coords(cB) - L.get_fractional_coords(cA)
            df -= np.round(df)
            dc = L.get_cartesian_coords(df); dctr = np.linalg.norm(dc)
            ang = np.degrees(np.arccos(min(1, abs(nA @ nB))))
            if dctr < args.dmax and ang < args.parallel_tol:
                nn = nA + (nB if nA @ nB > 0 else -nB); nn /= np.linalg.norm(nn)
                perp = abs(dc @ nn); slip = max(0.0, dctr**2 - perp**2) ** 0.5
                pairs.append((ta, tb, dctr, perp, slip, ang))
    for ta, tb, dctr, perp, slip, ang in sorted(pairs, key=lambda p: p[3]):
        print(f"  {ta:<19} {tb:<19} {dctr:4.2f}  {perp:5.2f} A   {slip:4.2f} {ang:5.1f}")
    if not pairs:
        print("  (none)")

    # verdict from aromatic-aromatic cofacial pairs
    arom = [p for p in pairs if p[0].startswith("aromatic") and p[1].startswith("aromatic")
            and PI_DMIN <= p[3] <= PI_DMAX and p[4] <= PI_SLIP_MAX and p[5] <= PI_ANGLE_MAX]
    print()
    if arom:
        best = min(arom, key=lambda p: p[3])
        print(f"VERDICT: PI-STACKED (aromatic-aromatic). {len(arom)} cofacial aromatic "
              f"ring pair(s); closest {best[3]:.2f} A perp, slip {best[4]:.2f} A, tilt {best[5]:.1f} deg.")
    else:
        near = [p for p in pairs if PI_DMIN <= p[3] <= PI_DMAX and p[5] <= PI_ANGLE_MAX]
        if near:
            print("VERDICT: layered/offset stacking present but NO clean aromatic-aromatic "
                  "cofacial pair (thiophene sits over dioxy / large slip). Inspect the table.")
        else:
            print("VERDICT: no parallel close ring pairs -> not stacked (herringbone/other).")
    print("(Cross-check: a ~3.6 A stack -> GIWAXS peak near q~1.7 A^-1; also eyeball in VESTA.)")


if __name__ == "__main__":
    main()
