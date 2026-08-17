#!/usr/bin/env python3
"""
Packing feasibility for solvent-pack.

The packer rejects a placement when any atom of the new molecule lies within
``min_dist`` of any atom of an already-placed molecule. That is the same as
requiring the molecules' *exclusion bodies* — the union of spheres of radius
``min_dist / 2`` centred on every atom — never to overlap.

So feasibility is a packing-fraction question:

    phi = count * V_excl / V_box

Random sequential addition, which is what the packer does, jams near phi ~ 0.38.
Long before that it slows down sharply. Measured for 100 water at 1.0 g/cm3:

    min_dist 1.6 -> phi 0.185 ->   1.2 s
    min_dist 1.8 -> phi 0.249 ->  10.7 s
    min_dist 2.0 -> phi 0.325 ->  did not finish in 120 s

This module computes phi before any placement is attempted, so an impossible
request is reported in a second instead of grinding for hours.

One Monte-Carlo pass records each sample point's distance to the nearest atom.
Every radius is then a lookup against that sorted array, so the whole radius
sweep — including the bisection for a workable min_dist — costs one pass.

Pure stdlib.
"""

import bisect
import random

# Bands calibrated against the measurements above.
PHI_OK = 0.20
PHI_SLOW = 0.30
PHI_JAM = 0.38

R_MAX = 3.0        # largest exclusion radius profiled, i.e. min_dist 6.0 Ang
MIN_DIST_FLOOR = 0.8   # shorter than a chemical bond; meaningless below this


class ExclusionProfile:
    """Volume of the union of spheres around a molecule, for any radius.

    Deterministic for a given seed.
    """

    def __init__(self, coords, seed=20260817):
        if not coords:
            raise ValueError("no atoms")
        n = len(coords)
        samples = max(20000, min(120000, 3_000_000 // n))

        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        zs = [c[2] for c in coords]
        lo = (min(xs) - R_MAX, min(ys) - R_MAX, min(zs) - R_MAX)
        hi = (max(xs) + R_MAX, max(ys) + R_MAX, max(zs) + R_MAX)
        self.box_v = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])

        grid = None
        if n > 64:
            cell = R_MAX
            grid = {}
            for c in coords:
                k = (int((c[0] - lo[0]) / cell), int((c[1] - lo[1]) / cell),
                     int((c[2] - lo[2]) / cell))
                grid.setdefault(k, []).append(c)
            neigh = [(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1)
                     for k in (-1, 0, 1)]

        rng = random.Random(seed)
        r_max2 = R_MAX * R_MAX
        nearest = []
        for _ in range(samples):
            px = rng.uniform(lo[0], hi[0])
            py = rng.uniform(lo[1], hi[1])
            pz = rng.uniform(lo[2], hi[2])

            if grid is None:
                best = r_max2
                for (ax, ay, az) in coords:
                    d2 = (px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2
                    if d2 < best:
                        best = d2
            else:
                kx = int((px - lo[0]) / R_MAX)
                ky = int((py - lo[1]) / R_MAX)
                kz = int((pz - lo[2]) / R_MAX)
                best = r_max2
                for (dx, dy, dz) in neigh:
                    for (ax, ay, az) in grid.get((kx + dx, ky + dy, kz + dz), ()):
                        d2 = (px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2
                        if d2 < best:
                            best = d2
            if best < r_max2:
                nearest.append(best ** 0.5)

        nearest.sort()
        self._nearest = nearest
        self._samples = samples

    def volume(self, radius):
        """Union volume at *radius*. Free after construction."""
        if radius <= 0.0:
            return 0.0
        r = min(radius, R_MAX)
        covered = bisect.bisect_right(self._nearest, r)
        return self.box_v * covered / self._samples

    def phi(self, count, vol_box, min_dist):
        return count * self.volume(min_dist / 2.0) / vol_box

    def suggest_min_dist(self, count, vol_box, target=PHI_OK):
        """Largest min_dist whose phi is at or below *target*, or None."""
        if self.phi(count, vol_box, MIN_DIST_FLOOR) > target:
            return None
        lo, hi = MIN_DIST_FLOOR, 2.0 * R_MAX
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            if self.phi(count, vol_box, mid) <= target:
                lo = mid
            else:
                hi = mid
        return lo


def assess(coords, count, Lx, Ly, Lz, min_dist):
    """Judge a packing request before any placement is attempted.

    Returns a dict with ``phi``, ``verdict`` in {'ok', 'slow', 'stall', 'jam'},
    and, when the request is not 'ok', the largest ``min_dist`` that would be.
    """
    vol_box = Lx * Ly * Lz
    prof = ExclusionProfile(coords)
    phi = prof.phi(count, vol_box, min_dist)

    if phi <= PHI_OK:
        verdict = 'ok'
    elif phi <= PHI_SLOW:
        verdict = 'slow'
    elif phi <= PHI_JAM:
        verdict = 'stall'
    else:
        verdict = 'jam'

    out = {
        'phi': phi,
        'verdict': verdict,
        'v_excl': prof.volume(min_dist / 2.0),
        'vol_box': vol_box,
        'vol_per_molecule': vol_box / count if count else float('inf'),
        'min_dist': min_dist,
        'suggested_min_dist': None,
        'density_factor': None,
    }
    if verdict != 'ok':
        out['suggested_min_dist'] = prof.suggest_min_dist(count, vol_box)
        out['density_factor'] = PHI_OK / phi
    return out


def report(a, count):
    """Human-readable verdict. Every line states a number the user can act on."""
    L = [
        f"  exclusion-volume fraction phi = {a['phi']:.3f} "
        f"(min_dist {a['min_dist']:.2f} Ang, {count} molecules, "
        f"{a['vol_per_molecule']:.1f} Ang^3 each)",
    ]
    if a['verdict'] == 'ok':
        L.append(f"  FEASIBLE     phi <= {PHI_OK} — placement should take seconds.")
        return '\n'.join(L)

    if a['verdict'] == 'slow':
        L.append(f"  SLOW         phi is between {PHI_OK} and {PHI_SLOW}. "
                 f"Placement will work but may take minutes.")
    elif a['verdict'] == 'stall':
        L.append(f"  WILL STALL   phi is above {PHI_SLOW}. Random sequential "
                 f"placement grinds here and may never finish.")
    else:
        L.append(f"  IMPOSSIBLE   phi is above the RSA jamming limit "
                 f"{PHI_JAM}. No placement order can succeed.")

    L.append("  Options, both of which are yours to choose:")
    if a['suggested_min_dist'] is not None:
        L.append(f"    - lower min_dist to {a['suggested_min_dist']:.2f} Ang "
                 f"(phi ~ {PHI_OK:.2f})")
    else:
        L.append(f"    - no min_dist above {MIN_DIST_FLOOR} Ang makes this box "
                 f"feasible")
    if a['density_factor'] is not None:
        L.append(f"    - pack at {a['density_factor']:.2f}x this density into a "
                 f"larger box, then compress with NPT to the target density")
    return '\n'.join(L)
