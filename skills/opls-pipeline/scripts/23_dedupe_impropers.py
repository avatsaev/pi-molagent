#!/usr/bin/env python3
"""23_dedupe_impropers.py — lossless improper-type compression.

Merges improper *types* that are physically identical — same coefficient AND
same atom-type signature (central atom type + the sorted multiset of the three
neighbor atom types). Because a LAMMPS improper type is only a coefficient
container (the atoms and their order live per-instance and are preserved), and
this script only ever merges types that carry an identical coefficient, the
operation is provably lossless: every improper instance keeps its atoms, its
order (central atom stays at position 1, as set by 17_fix_improper_centers), and
its coefficient — only the type *label* changes. Energies and forces are
unchanged.

This is applied identically to both the whole-molecule and fragmented final.lmp
so the two paths emit the same minimal set of improper types. The whole path
otherwise inherits VMD/TopoTools' un-deduplicated improper typing (one output
type per skeleton type); the fragmented path already dedupes during
compression, so there it is effectively a canonical renumber.

Determinism: new type ids are assigned by sorting the (coeff, signature) keys,
so output is reproducible and path-independent given the same atom typing.

Usage:
    python3 23_dedupe_impropers.py <input.lmp> <output.lmp>

Pure Python 3 standard library. Only the "N improper types" header line, the
"Improper Coeffs" section, and the "Impropers" section are rewritten; every
other byte is copied verbatim.
"""
import sys
import re

SECTION_NAMES = {
    "Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs", "Dihedral Coeffs",
    "Improper Coeffs", "Atoms", "Velocities", "Bonds", "Angles", "Dihedrals",
    "Impropers",
}


def section_of(line):
    """Return the section name if this line is a section header, else None.
    Handles trailing comments such as 'Atoms # full'."""
    s = line.split('#')[0].strip()
    return s if s in SECTION_NAMES else None


def body_rows(lines, header_idx):
    """Yield (index, stripped-before-comment, full-line) for a section body."""
    for j in range(header_idx + 1, len(lines)):
        if section_of(lines[j]) is not None:
            break
        s = lines[j].split('#')[0].strip()
        if s:
            yield j, s, lines[j]


def main():
    if len(sys.argv) != 3:
        print("Usage: 23_dedupe_impropers.py <input.lmp> <output.lmp>",
              file=sys.stderr)
        sys.exit(2)
    inp, outp = sys.argv[1], sys.argv[2]
    lines = open(inp).read().split('\n')
    # Keep a trailing empty element only if the file ended with a newline; we
    # rejoin with '\n' at the end so round-trip is faithful.

    # locate section headers
    hdr = {}
    for i, l in enumerate(lines):
        s = section_of(l)
        if s is not None and s not in hdr:
            hdr[s] = i

    # --- if there are no impropers, this is a no-op: copy verbatim ---
    if "Impropers" not in hdr or "Improper Coeffs" not in hdr:
        open(outp, 'w').write('\n'.join(lines))
        print("no impropers — copied unchanged")
        return

    # --- atom_id -> atom_type_id (Atoms: id mol type q x y z ...) ---
    atype = {}
    for _, _, raw in body_rows(lines, hdr["Atoms"]):
        p = raw.split()
        atype[int(p[0])] = int(p[2])

    # --- old improper type -> (coeff token tuple, comment string) ---
    old_coeff = {}
    old_comment = {}
    for _, s, raw in body_rows(lines, hdr["Improper Coeffs"]):
        toks = s.split()
        tid = int(toks[0])
        old_coeff[tid] = tuple(toks[1:])
        cmt = raw.split('#', 1)
        old_comment[tid] = cmt[1].strip() if len(cmt) > 1 else ""

    # --- improper instances: (id, old_type, a1..a4, comment) in file order ---
    instances = []
    for _, s, raw in body_rows(lines, hdr["Impropers"]):
        toks = s.split()
        iid, otype = int(toks[0]), int(toks[1])
        a1, a2, a3, a4 = (int(toks[2]), int(toks[3]), int(toks[4]), int(toks[5]))
        cmt = raw.split('#', 1)
        instances.append((iid, otype, a1, a2, a3, a4,
                          cmt[1].strip() if len(cmt) > 1 else ""))

    # --- regroup by key = (coeff, center_type, sorted(neighbor_types)) ---
    def key_for(otype, a1, a2, a3, a4):
        coeff = old_coeff[otype]
        center_t = atype[a1]                       # a1 = central atom (pos 1)
        nbr_t = tuple(sorted((atype[a2], atype[a3], atype[a4])))
        return (coeff, center_t, nbr_t)

    keys = {}
    for (_, otype, a1, a2, a3, a4, _) in instances:
        k = key_for(otype, a1, a2, a3, a4)
        keys.setdefault(k, None)
    ordered_keys = sorted(keys.keys())
    key_to_newid = {k: n for n, k in enumerate(ordered_keys, 1)}
    M = len(ordered_keys)

    # coeff + representative comment per new id
    new_coeff = {key_to_newid[k]: k[0] for k in ordered_keys}
    new_comment = {}
    for (_, otype, a1, a2, a3, a4, _cmt) in instances:
        nid = key_to_newid[key_for(otype, a1, a2, a3, a4)]
        if nid not in new_comment:
            new_comment[nid] = old_comment.get(otype, "")
    # instance id -> new type id
    inst_newtype = {}
    for (iid, otype, a1, a2, a3, a4, _cmt) in instances:
        inst_newtype[iid] = key_to_newid[key_for(otype, a1, a2, a3, a4)]

    n_old_types = len(old_coeff)
    print(f"impropers: {len(instances)} instances | "
          f"{n_old_types} old types -> {M} deduped types")

    # --- rewrite output ---
    out = []
    i = 0
    n = len(lines)
    skip = False
    while i < n:
        line = lines[i]
        if skip:
            if section_of(line) is not None:
                skip = False   # process this header below
            else:
                i += 1
                continue
        # "N improper types" header count
        if re.match(r'^\s*\d+\s+improper types\s*$', line):
            out.append(re.sub(r'(\s*)\d+(\s+improper types)',
                              r'\g<1>%d\g<2>' % M, line))
            i += 1
            continue
        sec = section_of(line)
        if sec == "Improper Coeffs":
            out.append(line)          # header
            out.append('')            # blank
            for nid in range(1, M + 1):
                cmt = new_comment.get(nid, "")
                tail = ' # ' + cmt if cmt else ''
                out.append(' %d %s%s' % (nid, ' '.join(new_coeff[nid]), tail))
            out.append('')            # trailing blank before next section
            i += 1
            skip = True
            continue
        if sec == "Impropers":
            out.append(line)          # header
            out.append('')            # blank
            for (iid, otype, a1, a2, a3, a4, cmt) in instances:
                tail = ' # ' + cmt if cmt else ''
                out.append(' %d %d %d %d %d %d%s'
                           % (iid, inst_newtype[iid], a1, a2, a3, a4, tail))
            out.append('')            # trailing blank
            i += 1
            skip = True
            continue
        out.append(line)
        i += 1

    open(outp, 'w').write('\n'.join(out))


if __name__ == '__main__':
    main()
