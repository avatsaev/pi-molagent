#!/usr/bin/env python3
"""02_extract_cm5.py — Extract Q-CM5 charges from a Gaussian G16 .log file.

Parser logic adapted from /xdisk/.../solvents/opls_to_FF/com/charges_extraction.py
(verified working on 15 small molecules).

Per Critic review: neutralization residual is distributed EVENLY across all atoms
instead of being dumped on the last atom (preserves molecular symmetry).

Stdlib only.

Usage:
    02_extract_cm5.py <input.log> <output.charges>

Output (one row per atom):
    <atom_id> <element> <charge>
"""

import sys

CM5_HEADER = "Hirshfeld charges, spin densities, dipoles, and CM5 charges"


def extract_cm5(log_path):
    with open(log_path) as fh:
        lines = fh.readlines()

    header_positions = [i for i, l in enumerate(lines) if CM5_HEADER in l]
    if not header_positions:
        raise ValueError(f"CM5 header not found in {log_path}")

    start = header_positions[-1] + 2
    rows = []
    tot_q = 0.0
    i = start
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            break
        toks = s.split()
        if not toks:
            break
        if toks[0].lower() == "tot":
            # Tot row: "Tot   <Q-H_tot>  <S-H_tot>  <Dx>  <Dy>  <Dz>  <Q-CM5_tot>"
            # 7 tokens total; Q-CM5_tot is the LAST token (index -1).
            try:
                tot_q = float(toks[-1])
            except ValueError:
                pass
            break
        if len(toks) >= 8 and toks[0].isdigit():
            try:
                aid = int(toks[0])
                elem = toks[1]
                q = float(toks[7])  # atom rows have 8 tokens; Q-CM5 at index 7.
                rows.append((aid, elem, q))
            except ValueError:
                break
        i += 1

    return rows, tot_q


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


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("Usage: 02_extract_cm5.py <input.log> <output.charges>\n")
        sys.exit(2)
    log_path, out_path = sys.argv[1:]

    rows, tot_q = extract_cm5(log_path)
    raw_sum = sum(q for _, _, q in rows)
    rows = neutralize_balance(rows, n_decimals=6)

    with open(out_path, "w") as fh:
        for aid, elem, q in rows:
            fh.write(f"{aid} {elem} {q:.6f}\n")

    total = sum(q for _, _, q in rows)
    sys.stderr.write(
        f"# 02_extract_cm5: {len(rows)} atoms, log Tot-q = {tot_q:.6e}, "
        f"sum-of-per-atom = {raw_sum:.6e}, "
        f"after balanced redistribution = {total:.3e} -> {out_path}\n"
    )


if __name__ == "__main__":
    main()
