#!/usr/bin/env python3
"""
18_apply_harmonic_impropers.py — override Improper Coeffs to use OPLS-AA
production convention: improper_style harmonic with K = 86.6 kcal/mol/rad²
and equilibrium angle = 0 degrees, EXCEPT when any of the four atoms in the
improper is element O, in which case K = 136.4.

Why
---
LigParGen produces impropers in cvff form (K, d, n) with K ≈ 2.2 kcal/mol for
generic OPLS-AA aromatic out-of-plane terms. The user's production simulations
use a stiffer harmonic convention with hardcoded values K = 86.6 / 136.4 — the
same convention as in their existing pro_e_*_out.data and FF_v2.txt files, and
applied in their full_universal.py post-processor.

This script applies the same convention to the pipeline's final.lmp.

Element detection
-----------------
Chem-env atom names are of the form `<PREFIX>_<ElemSymbol><index>` (e.g.
WHO_O1, PRO_O3, WHO_C12, WHO_Cl1, WHO_H2). The element symbol is whatever
stands between the underscore and the trailing digits. We look at all four
atoms in the improper's tail-comment chem-env tuple. If any has element 'O',
K=136.4; else K=86.6.

Note: 'Cl' starts with 'C', not 'O', so chlorines never trigger the O branch.

Usage
-----
    18_apply_harmonic_impropers.py <input.lmp> [<output.lmp>]

If <output.lmp> is omitted, the input file is rewritten in place. Comments
in the Improper Coeffs section are preserved verbatim.
"""
import sys
import re


def element_from_chem_env_name(name):
    """Extract element symbol from a chem-env name like 'WHO_O1' or 'PRO_C12'."""
    parts = name.rsplit('_', 1)
    if len(parts) != 2:
        return None
    tail = parts[1]
    elem = tail.rstrip('0123456789')
    return elem or None


def has_oxygen(comment):
    """Check if any of the 4 chem-env names in a comment is element O."""
    s = comment.strip().lstrip('#').strip()
    names = s.split('-')
    if len(names) != 4:
        return False
    for n in names:
        if element_from_chem_env_name(n) == 'O':
            return True
    return False


def rewrite_impropers(lines):
    out = []
    in_section = False
    n_replaced = 0
    n_o_branch = 0
    for line in lines:
        s = line.rstrip('\n')
        stripped = s.strip()
        if stripped == 'Improper Coeffs':
            in_section = True
            out.append(line)
            continue
        if in_section and re.match(r'^[A-Z][a-z]', stripped):
            # next section header — stop replacing
            in_section = False
        if in_section and stripped and stripped[0].isdigit():
            # parse: "<id> <K> <d> <n> # <comment>" or similar
            m = re.match(r'^(\s*)(\d+)\s+([\-0-9.eE]+)(\s+[\-0-9.eE]+)?(\s+[\-0-9.eE]+)?\s*(#.*)?$', s)
            if m:
                lead, idx, _k, _d, _n, comment = m.groups()
                comment = comment or ''
                k_new = 136.4 if has_oxygen(comment) else 86.6
                if k_new == 136.4:
                    n_o_branch += 1
                # write canonical: "<id> <K> 0 <comment>"
                out.append(f"{lead}{idx} {k_new} 0 {comment}\n" if comment else f"{lead}{idx} {k_new} 0\n")
                n_replaced += 1
                continue
        out.append(line)
    return out, n_replaced, n_o_branch


def main():
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        sys.stderr.write("Usage: 18_apply_harmonic_impropers.py <input.lmp> [<output.lmp>]\n")
        sys.exit(2)
    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) == 3 else in_path
    with open(in_path) as f:
        lines = f.readlines()
    new_lines, n_replaced, n_o = rewrite_impropers(lines)
    with open(out_path, 'w') as f:
        f.writelines(new_lines)
    sys.stderr.write(
        f"# 18_apply_harmonic_impropers: {n_replaced} improper-type lines replaced "
        f"(K=86.6: {n_replaced - n_o}, K=136.4 [has O]: {n_o}); "
        f"output → {out_path}\n"
    )


if __name__ == '__main__':
    main()
