#!/usr/bin/env python3
import sys
import os
import re
from collections import OrderedDict, defaultdict, Counter
# OPLS_DIHEDRALS=nharmonic: the input's Dihedral Coeffs are already nharmonic ("4 C1 C2 C3 C4"),
# as in a stitched or assembled file; they are kept as they are. Unset: LigParGen's OPLS form,
# converted to nharmonic.
NHARMONIC_IN = os.environ.get("OPLS_DIHEDRALS") == "nharmonic"
# ============================================
# SECTION HEADERS
# ============================================
SECTION_HEADERS = [
    "Masses",
    "Pair Coeffs",
    "Bond Coeffs",
    "Angle Coeffs",
    "Dihedral Coeffs",
    "Improper Coeffs",
    "Atoms",
    "Bonds",
    "Angles",
    "Dihedrals",
    "Impropers"
]
HEADER_REGEX = re.compile(
    r"^\s*(" + "|".join(re.escape(h) for h in SECTION_HEADERS) + r")\s*$",
    re.IGNORECASE
)
# ============================================
# Helper: Extract sections
# ============================================
def extract_sections(text):
    lines = text.splitlines()
    sections = {}
    current = None
    buf = []
    for line in lines:
        m = HEADER_REGEX.match(line)
        if m:
            if current is not None:
                sections[current] = buf
            current = m.group(1)
            buf = []
        else:
            if current:
                buf.append(line)
    if current:
        sections[current] = buf
    return sections
# ============================================
# OUTPUT DIRECTORIES (GLOBAL)
# ============================================
OUTPUT_FOLDERS = {
    "lammps": "lammps",
    "pdb": "pdb",
    "mol2": "mol2",
    "com": "com",
    "summary": "summary"
}
for folder in OUTPUT_FOLDERS.values():
    if not os.path.isdir(folder):
        os.mkdir(folder)
# ============================================
# Generic table parser
# ============================================
def parse_table(block, ncols_min):
    out = []
    for line in block:
        t = line.split()
        if len(t) >= ncols_min and t[0].isdigit():
            out.append(t)
    return out
# ============================================
# LAMMPS DATA HOLDER CLASS
# ============================================
class LData:
    pass
# ============================================
# PARSE LAMMPS FILE
# ============================================
def parse_lammps(text):
    data = LData()
    data.xbox = data.ybox = data.zbox = None
    warnings = [] # <-- collect warnings (e.g., missing dihedral coeffs)
    # --- Read box bounds ---
    for line in text.splitlines():
        t = line.strip().split()
        if len(t) == 4:
            if t[2] == "xlo" and t[3] == "xhi":
                data.xbox = (float(t[0]), float(t[1]))
            elif t[2] == "ylo" and t[3] == "yhi":
                data.ybox = (float(t[0]), float(t[1]))
            elif t[2] == "zlo" and t[3] == "zhi":
                data.zbox = (float(t[0]), float(t[1]))
    sections = extract_sections(text)
    # --- Masses ---
    data.masses = OrderedDict()
    for t in parse_table(sections.get("Masses", []), 2):
        data.masses[int(t[0])] = float(t[1])
    # --- Pair Coeffs ---
    data.pairs = OrderedDict()
    for t in parse_table(sections.get("Pair Coeffs", []), 3):
        data.pairs[int(t[0])] = (float(t[1]), float(t[2]))
    # --- Bond Coeffs ---
    data.bondc = OrderedDict()
    for t in parse_table(sections.get("Bond Coeffs", []), 3):
        data.bondc[int(t[0])] = (float(t[1]), float(t[2]))
    # --- Angle Coeffs ---
    data.anglec = OrderedDict()
    for t in parse_table(sections.get("Angle Coeffs", []), 3):
        data.anglec[int(t[0])] = (float(t[1]), float(t[2]))
    # --- Dihedral Coeffs: OPLS (A1..A4), or nharmonic (C1..C4) kept as they are ---
    data.dihedc = OrderedDict()
    for t in parse_table(sections.get("Dihedral Coeffs", []), 2):
        if NHARMONIC_IN:
            toks = [float(x) for x in t[1:]]
            if len(toks) >= 5:
                amps = toks[1:5]   # drop the leading "4" (n-terms flag)
            elif len(toks) == 4:
                amps = toks
            else:
                amps = list(toks) + [0.0] * (4 - len(toks))
            data.dihedc[int(t[0])] = tuple(amps)
            continue
        raw = [float(x) for x in t[1:]]
        if len(raw) < 4:
            warnings.append(
                f"WARNING: dihedral type {t[0]} has only {len(raw)} OPLS coeffs. "
                f"Missing terms padded with zero."
            )
            while len(raw) < 4:
                raw.append(0.0)
        data.dihedc[int(t[0])] = tuple(raw[:4])
    # --- Improper Coeffs ---
    data.impropc = OrderedDict()
    for t in parse_table(sections.get("Improper Coeffs", []), 4):
        data.impropc[int(t[0])] = tuple(float(x) for x in t[1:4])
    # --- Atoms ---
    data.atoms = []
    for t in parse_table(sections.get("Atoms", []), 7):
        data.atoms.append((
            int(t[0]),
            int(t[1]),
            int(t[2]),
            float(t[3]),
            float(t[4]),
            float(t[5]),
            float(t[6])
        ))
    # --- Bonds ---
    data.bonds = []
    for t in parse_table(sections.get("Bonds", []), 4):
        data.bonds.append((int(t[0]), int(t[1]), int(t[2]), int(t[3])))
    # --- Angles ---
    data.angles = []
    for t in parse_table(sections.get("Angles", []), 5):
        data.angles.append((int(t[0]), int(t[1]), int(t[2]), int(t[3]), int(t[4])))
    # --- Dihedrals ---
    data.diheds = []
    for t in parse_table(sections.get("Dihedrals", []), 6):
        data.diheds.append((int(t[0]), int(t[1]), int(t[2]), int(t[3]), int(t[4]), int(t[5])))
    # --- Impropers ---
    data.improps = []
    for t in parse_table(sections.get("Impropers", []), 6):
        data.improps.append((int(t[0]), int(t[1]), int(t[2]), int(t[3]), int(t[4]), int(t[5])))
    data.warnings = warnings
    return data
# ============================================
# ELEMENT DETECTION
# ============================================
def detect_element(mass):
    if 0.5 < mass < 1.5: return "H"
    if 10 < mass < 14: return "C"
    if 13 < mass < 15: return "N"
    if 15 < mass < 17: return "O"
    if 30 < mass < 33: return "S"
    if 18 < mass < 20: return "F"
    if 34 < mass < 37: return "Cl"
    if 78 < mass < 82: return "Br"
    if 125 < mass < 128: return "I"
    return "X"
# ============================================
# NEW FUNCTION: TRANSFORM OPLS ? NHARMONIC
# ============================================
def opls_to_nharm(A1, A2, A3, A4):
    C1 = A1/2 + A2 + A3/2
    C2 = 0.5*A1 - 1.5*A3
    C3 = -A2 + 4*A4
    C4 = 2*A3
    return (C1, C2, C3, C4)
# ============================================
# INITIAL ATOM TYPE MERGE
# ============================================

def nharm_of(coeffs):
    """nharmonic C1..C4 of a dihedral type: converted from OPLS A1..A4, or kept when the
    input was nharmonic already."""
    return tuple(coeffs) if NHARMONIC_IN else opls_to_nharm(*coeffs)

def initial_atomtype_merge(data):
    key_to_group = OrderedDict()
    groups = OrderedDict()
    amap = {}
    gid_counter = 1
    for old_t, mass in data.masses.items():
        key = (mass, data.pairs[old_t])
        if key not in key_to_group:
            key_to_group[key] = gid_counter
            groups[gid_counter] = []
            gid_counter += 1
        g = key_to_group[key]
        groups[g].append(old_t)
        amap[old_t] = g
    group_coeffs = OrderedDict()
    for key, gid in key_to_group.items():
        group_coeffs[gid] = key
    return amap, groups, group_coeffs
# ============================================
# LABEL BUILDER
# ============================================
def build_atom_labels_with_prefix(groups, group_coeffs, prefix):
    # SANITIZE PREFIX: replace "-" with "_"
    prefix = prefix.replace("-", "_")
    counters = defaultdict(int)
    label_map = {}
    for gid in sorted(groups.keys()):
        mass, pair = group_coeffs[gid]
        element = detect_element(mass)
        counters[element] += 1
        label = f"{prefix}{element}{counters[element]}"
        # SANITIZE LABEL: no "-" inside atom names
        label = label.replace("-", "_")
        label_map[gid] = label
    return label_map
# ============================================
# ATOM NAME RESOLUTION
# ============================================
def atom_name_from_id(aid, data, amap, label_map):
    for rec in data.atoms:
        if rec[0] == aid:
            return label_map[amap[rec[2]]]
    raise RuntimeError(f"Atom ID {aid} not found")
# ============================================
# CANONICAL PATTERN FOR BONDED TERMS
# ============================================
def canonical_bond(a, b):
    return tuple(sorted([a, b]))
def canonical_angle(a, b, c):
    return min((a, b, c), (c, b, a))
def canonical_dihedral(a, b, c, d):
    return min((a, b, c, d), (d, c, b, a))
def canonical_improper(a, b, c, d):
    return tuple(sorted([a, b, c, d]))
# ============================================
# BUILD ALL PATTERNS FOR ALL BONDED TERMS
# ============================================
def build_all_patterns(data, amap, label_map):
    # Bond patterns
    bond_pat = {}
    for bid, btype, i, j in data.bonds:
        if btype not in bond_pat:
            ai = atom_name_from_id(i, data, amap, label_map)
            aj = atom_name_from_id(j, data, amap, label_map)
            bond_pat[btype] = canonical_bond(ai, aj)
    for t in data.bondc:
        if t not in bond_pat:
            bond_pat[t] = ("UNUSED_BOND", str(t))
    # Angle patterns
    angle_pat = {}
    for aid, atype, i, j, k in data.angles:
        if atype not in angle_pat:
            ai = atom_name_from_id(i, data, amap, label_map)
            aj = atom_name_from_id(j, data, amap, label_map)
            ak = atom_name_from_id(k, data, amap, label_map)
            angle_pat[atype] = canonical_angle(ai, aj, ak)
    for t in data.anglec:
        if t not in angle_pat:
            angle_pat[t] = ("UNUSED_ANGLE", str(t))
    # Dihedral patterns
    dihed_pat = {}
    for did, dtype, i, j, k, l in data.diheds:
        if dtype not in dihed_pat:
            ai = atom_name_from_id(i, data, amap, label_map)
            aj = atom_name_from_id(j, data, amap, label_map)
            ak = atom_name_from_id(k, data, amap, label_map)
            al = atom_name_from_id(l, data, amap, label_map)
            dihed_pat[dtype] = canonical_dihedral(ai, aj, ak, al)
    for t in data.dihedc:
        if t not in dihed_pat:
            dihed_pat[t] = ("UNUSED_DIHED", str(t))
    # Improper patterns
    improp_pat = {}
    for iid, itype, i, j, k, l in data.improps:
        if itype not in improp_pat:
            ai = atom_name_from_id(i, data, amap, label_map)
            aj = atom_name_from_id(j, data, amap, label_map)
            ak = atom_name_from_id(k, data, amap, label_map)
            al = atom_name_from_id(l, data, amap, label_map)
            improp_pat[itype] = canonical_improper(ai, aj, ak, al)
    for t in data.impropc:
        if t not in improp_pat:
            improp_pat[t] = ("UNUSED_IMPROP", str(t))
    return bond_pat, angle_pat, dihed_pat, improp_pat
# ============================================
# DETECT COEFFICIENT CONFLICTS
# ============================================
def detect_conflicts(data, bond_pat, angle_pat, dihed_pat, improp_pat):
    conflicts = []
    def check(kind, coeffs, patterns):
        idx = defaultdict(list)
        for t, pat in patterns.items():
            idx[pat].append(t)
        for pat, lst in idx.items():
            if len(lst) < 2:
                continue
            cvals = [coeffs[t] for t in lst]
            if len(set(cvals)) > 1:
                conflicts.append({
                    "kind": kind,
                    "pattern": pat,
                    "types": lst,
                    "coeffs": cvals
                })
    check("bond", data.bondc, bond_pat)
    check("angle", data.anglec, angle_pat)
    check("dihedral",data.dihedc, dihed_pat)
    # Ignore impropers as per user
    # check("improper",data.impropc, improp_pat)
    return conflicts
# ============================================
# FULL AUTO REFINEMENT (for conflicts)
# ============================================
def conflict_based_refinement(data, amap, groups, group_coeffs, prefix, summary_log):
    round_counter = 0
    while True:
        round_counter += 1
        summary_log.append(f"CONFLICT REFINEMENT round {round_counter}")
        label_map = build_atom_labels_with_prefix(groups, group_coeffs, prefix)
        bp, ap, dp, ip = build_all_patterns(data, amap, label_map)
        conflicts = detect_conflicts(data, bp, ap, dp, ip)
        if not conflicts:
            summary_log.append("No conflicts, refinement complete.")
            break
        else:
            for c in conflicts:
                global_reduction_log["problems"].append(
                    f"{c['kind']} conflict pattern {c['pattern']} types {c['types']}"
                )
        conflict = conflicts[0]
        cpattern = conflict["pattern"]
        involved_labels = sorted(set(cpattern))
        involved_gids = []
        for lab in involved_labels:
            for gid, nm in label_map.items():
                if nm == lab:
                    involved_gids.append(gid)
                    break
        fixed = False
        for gid in involved_gids:
            mem = groups[gid]
            if len(mem) <= 1:
                continue
            # Try splitting one atom type
            for atom_t in mem[:]:
                groups[gid].remove(atom_t)
                new_gid = max(groups.keys()) + 1
                groups[new_gid] = [atom_t]
                group_coeffs[new_gid] = (data.masses[atom_t], data.pairs[atom_t])
                # Update amap
                for ot in data.masses:
                    for gxx, lst in groups.items():
                        if ot in lst:
                            amap[ot] = gxx
                            break
                # Test conflict again
                new_label = build_atom_labels_with_prefix(groups, group_coeffs, prefix)
                bp2, ap2, dp2, ip2 = build_all_patterns(data, amap, new_label)
                nf = detect_conflicts(data, bp2, ap2, dp2, ip2)
                if not nf:
                    fixed = True
                    break
                else:
                    # revert
                    groups[new_gid].remove(atom_t)
                    del groups[new_gid]
                    del group_coeffs[new_gid]
                    groups[gid].append(atom_t)
                    for ot in data.masses:
                        for gxx, lst in groups.items():
                            if ot in lst:
                                amap[ot] = gxx
                                break
            if fixed:
                break
          
        if not fixed:
            msg = "ERROR: conflict not resolvable."
            summary_log.append(msg)
            global_reduction_log["problems"].append(msg)
            break
    return amap, groups, group_coeffs, summary_log
# ============================================
# HIERARCHICAL ATOM TYPE REFINEMENT
# ============================================
def refine_atomtypes_hierarchical(data, amap, groups, group_coeffs, prefix, summary_log):
    summary_log.append("Starting hierarchical atom type reduction based on connectivity, neighbors, angles, and dihedrals.")
    # Build adjacency list
    adj = defaultdict(list)
    for _, _, i, j in data.bonds:
        adj[i].append(j)
        adj[j].append(i)
    # Aid to original type
    aid_to_ot = {rec[0]: rec[2] for rec in data.atoms}
    # Assume one atom per original type
    orig_type_to_aid = {}
    for a in data.atoms:
        ot = a[2]
        aid = a[0]
        if ot in orig_type_to_aid:
            raise ValueError("Multiple atoms per original type detected; script assumes individual types per atom.")
        orig_type_to_aid[ot] = aid
    # Initial atom_id_to_group
    atom_id_to_group = {orig_type_to_aid[ot]: gid for ot, gid in amap.items()}
    # Helper to split groups by a feature function (ot -> key)
    def split_groups(feature_func, description, summary_log):
        summary_log.append(f"Subgrouping by {description}")
        new_groups = OrderedDict()
        new_group_coeffs = OrderedDict()
        new_amap = {}
        gid_counter = 1 + max(groups.keys() if groups else [0])
        split_count = 0
        for gid in sorted(groups.keys()):
            ots = groups[gid]
            feature_to_ots = defaultdict(list)
            for ot in ots:
                feature = feature_func(ot)
                feature_to_ots[feature].append(ot)
            if len(feature_to_ots) > 1:
                split_count += len(feature_to_ots) - 1
            for feature, sub_ots in feature_to_ots.items():
                new_gid = gid_counter
                gid_counter += 1
                new_groups[new_gid] = sub_ots
                new_group_coeffs[new_gid] = group_coeffs[gid]
                for ot in sub_ots:
                    new_amap[ot] = new_gid
        if split_count > 0:
            summary_log.append(f"Performed {split_count} splits based on variations in {description}.")
        else:
            summary_log.append(f"No variations detected in {description}; no splits.")
        # Update
        groups.clear()
        groups.update(new_groups)
        group_coeffs.clear()
        group_coeffs.update(new_group_coeffs)
        amap.clear()
        amap.update(new_amap)
        # Update atom_id_to_group
        atom_id_to_group.update({orig_type_to_aid[ot]: gid for ot, gid in amap.items()})
    # Feature: number of bonds (degree)
    def degree_feature(ot):
        aid = orig_type_to_aid[ot]
        return len(adj[aid])
    # Feature: neighbor pair coeffs
    def neighbor_feature(ot):
        aid = orig_type_to_aid[ot]
        neigh_pairs = [data.pairs[aid_to_ot[n]] for n in adj[aid]]
        return tuple(sorted(neigh_pairs))
    # Feature: angle environment (sorted list of (sorted neighbor pair coeffs, coeff) for central angles)
    def angle_feature(ot):
        aid = orig_type_to_aid[ot]
        angles_for_aid = []
        for _, atype, i, j, k in data.angles:
            if j != aid:
                continue
            neigh1_pair = data.pairs[aid_to_ot[i]]
            neigh2_pair = data.pairs[aid_to_ot[k]]
            pat = tuple(sorted([neigh1_pair, neigh2_pair]))
            coeff = data.anglec[atype]
            angles_for_aid.append((pat, coeff))
        angles_for_aid.sort()
        return tuple(angles_for_aid)
    # Perform hierarchical subgrouping
    split_groups(degree_feature, "number of bonds (connectivity degree)", summary_log)
    split_groups(neighbor_feature, "neighbor pair coefficients", summary_log)
    split_groups(angle_feature, "angle environments (patterns based on neighbor pair coeffs and angle coefficients)", summary_log)
    summary_log.append("Hierarchical subgrouping complete.")
    # Now perform conflict-based refinement (primarily for dihedrals)
    summary_log.append("Performing final conflict-based refinement for consistency.")
    amap, groups, group_coeffs, summary_log = conflict_based_refinement(data, amap, groups, group_coeffs, prefix, summary_log)
    return amap, groups, group_coeffs, summary_log
# ============================================
# GENERIC REDUCTION
# ============================================
def reduce_coeffs_with_patterns(coeff_dict, patterns):
    key_to_new = OrderedDict()
    new_coeffs = OrderedDict()
    old_to_new = {}
    counter = 1
    for old_t, coeff in coeff_dict.items():
        pat = patterns.get(old_t)
        key = (coeff, pat)
        if key not in key_to_new:
            key_to_new[key] = counter
            new_coeffs[counter] = coeff
            counter += 1
        old_to_new[old_t] = key_to_new[key]
    return old_to_new, new_coeffs
# ============================================
# EXAMPLE ATOMS FOR TYPE
# ============================================
def example_atoms_for_type(items, tmap):
    ex = {}
    for row in items:
        old = row[1]
        new = tmap[old]
        if new not in ex:
            ex[new] = row
    return ex
def atoms_to_names(ids, data, amap, label_map):
    return [atom_name_from_id(a, data, amap, label_map) for a in ids]
# ============================================
# WRITE REDUCED LAMMPS FILE (MODIFIED DIHEDRALS)
# ============================================
def write_reduced_lammps(outfile, data,
                         amap, groups, group_coeffs, label_map,
                         bmap, new_bonds, bond_ex,
                         angmap, new_ang, ang_ex,
                         dmap, new_dih_opls, dih_ex,
                         immap, new_imp, imp_ex):
    # Masses & Pairs unchanged
    new_masses = OrderedDict((gid, group_coeffs[gid][0]) for gid in sorted(groups))
    new_pairs = OrderedDict((gid, group_coeffs[gid][1]) for gid in sorted(groups))
    # File write
    with open(outfile, "w") as f:
        f.write("LAMMPS data file. CGCMM style. atom_style full generated by VMD/TopoTools v1.9 on Fri Dec 12 17:07:23 -0700 2025\n")
        f.write(f" {len(data.atoms)} atoms\n")
        f.write(f" {len(data.bonds)} bonds\n")
        f.write(f" {len(data.angles)} angles\n")
        f.write(f" {len(data.diheds)} dihedrals\n")
        f.write(f" {len(data.improps)} impropers\n")
        f.write(f" {len(new_masses)} atom types\n")
        f.write(f" {len(new_bonds)} bond types\n")
        f.write(f" {len(new_ang)} angle types\n")
        f.write(f" {len(new_dih_opls)} dihedral types\n")
        f.write(f" {len(new_imp)} improper types\n")
        # box
        f.write(f" {data.xbox[0]:.6f} {data.xbox[1]:.6f} xlo xhi\n")
        f.write(f" {data.ybox[0]:.6f} {data.ybox[1]:.6f} ylo yhi\n")
        f.write(f" {data.zbox[0]:.6f} {data.zbox[1]:.6f} zlo zhi\n\n")
        # Pair Coeffs
        f.write("Pair Coeffs\n\n")
        for gid in sorted(new_pairs):
            eps, sig = new_pairs[gid]
            f.write(f"{gid} {eps} {sig} # {label_map[gid]}\n")
        f.write("\n")
        # Bond Coeffs
        f.write("Bond Coeffs\n\n")
        for t in sorted(new_bonds):
            k, r0 = new_bonds[t]
            ex = bond_ex[t][2:]
            nm = "-".join(atoms_to_names(ex, data, amap, label_map))
            f.write(f"{t} {k} {r0} # {nm}\n")
        f.write("\n")
        # Angle Coeffs
        f.write("Angle Coeffs\n\n")
        for t in sorted(new_ang):
            k, a0 = new_ang[t]
            ex = ang_ex[t][2:]
            nm = "-".join(atoms_to_names(ex, data, amap, label_map))
            f.write(f"{t} {k} {a0} # {nm}\n")
        f.write("\n")
        # ============================================
        # NEW SECTION: DIHEDRAL COEFFS (NHARMONIC FORMAT)
        # ============================================
        f.write("Dihedral Coeffs\n\n")
        for t in sorted(new_dih_opls):
            C1, C2, C3, C4 = nharm_of(new_dih_opls[t])
            # Format 6 decimals
            C1s = f"{C1:.6f}"
            C2s = f"{C2:.6f}"
            C3s = f"{C3:.6f}"
            C4s = f"{C4:.6f}"
            ex = dih_ex[t][2:]
            nm = "-".join(atoms_to_names(ex, data, amap, label_map))
            # Output: typeID 4 C1 C2 C3 C4 # name
            f.write(f"{t} 4 {C1s} {C2s} {C3s} {C4s} # {nm}\n")

        f.write("\n")
        # Improper Coeffs (unchanged)
        if len(new_imp) > 0:
            f.write("Improper Coeffs\n\n")
            for t in sorted(new_imp):
                c1, c2, c3 = new_imp[t]
                ex = imp_ex[t][2:]
                nm = "-".join(atoms_to_names(ex, data, amap, label_map))
                f.write(f"{t} {c1} {c2} {c3} # {nm}\n")
            f.write("\n")
        # Masses
        f.write("Masses\n\n")
        for gid in sorted(new_masses):
            f.write(f"{gid} {new_masses[gid]:.6f} # {label_map[gid]}\n")
        f.write("\n")
        # Atoms
        f.write("Atoms # full\n\n")
        for atom in data.atoms:
            aid, molid, old_type, q, x, y, z = atom
            new_type = amap[old_type]
            type_name = label_map[new_type]
            f.write(f"{aid} {molid} {new_type} {q:.6f} {x:.6f} {y:.6f} {z:.6f} # {type_name} RES\n")
        f.write("\n")
        # Bonds
        f.write("Bonds\n\n")
        for bond in data.bonds:
            bid, old_btype, i, j = bond
            new_btype = bmap[old_btype]
            f.write(f"{bid} {new_btype} {i} {j}\n")
        f.write("\n")
        # Angles
        f.write("Angles\n\n")
        for angle in data.angles:
            aid, old_atype, i, j, k = angle
            new_atype = angmap[old_atype]
            f.write(f"{aid} {new_atype} {i} {j} {k}\n")
        f.write("\n")
        # Dihedrals
        f.write("Dihedrals\n\n")
        for dihed in data.diheds:
            did, old_dtype, i, j, k, l = dihed
            new_dtype = dmap[old_dtype]
            f.write(f"{did} {new_dtype} {i} {j} {k} {l}\n")
        f.write("\n")
        # Impropers
        if len(data.improps) > 0:
            f.write("Impropers\n\n")
            for improp in data.improps:
                iid, old_itype, i, j, k, l = improp
                new_itype = immap[old_itype]
                f.write(f"{iid} {new_itype} {i} {j} {k} {l}\n")
            f.write("\n")
def store_global_coeffs(filename, label_map,
                        new_pairs, new_bonds, new_ang, new_dih_opls, new_imp,
                        data, amap, bond_ex, ang_ex, dih_ex, imp_ex):
    global_pairs[filename] = OrderedDict()
    for gid in sorted(new_pairs):
        eps, sig = new_pairs[gid]
        nm = label_map[gid]
        global_pairs[filename][nm] = (eps, sig)
    global_bonds[filename] = OrderedDict()
    for t in sorted(new_bonds):
        k, r0 = new_bonds[t]
        ex = bond_ex[t][2:]
        nm = "-".join(atoms_to_names(ex, data, amap, label_map))
        global_bonds[filename][nm] = (k, r0)
    global_angles[filename] = OrderedDict()
    for t in sorted(new_ang):
        k, a0 = new_ang[t]
        ex = ang_ex[t][2:]
        nm = "-".join(atoms_to_names(ex, data, amap, label_map))
        global_angles[filename][nm] = (k, a0)
    # ============================================
    # DIHEDRALS store NHARMONIC converted values
    # ============================================
    global_diheds[filename] = OrderedDict()
    for t in sorted(new_dih_opls):
        C1, C2, C3, C4 = nharm_of(new_dih_opls[t])
        C1s = f"{C1:.6f}"
        C2s = f"{C2:.6f}"
        C3s = f"{C3:.6f}"
        C4s = f"{C4:.6f}"
        ex = dih_ex[t][2:]
        nm = "-".join(atoms_to_names(ex, data, amap, label_map))
        global_diheds[filename][nm] = ("4", C1s, C2s, C3s, C4s)

    # Improper coeffs
    global_improps[filename] = OrderedDict()
    for t in sorted(new_imp):
        c1, c2, c3 = new_imp[t]
        ex = imp_ex[t][2:]
        nm = "-".join(atoms_to_names(ex, data, amap, label_map))
        global_improps[filename][nm] = (c1, c2, c3)
# ============================================
# ALIGNMENT HELPER (needed by FF writer)
# ============================================
def aligned_lines(block):
    if not block:
        return []
    names = list(block.keys())
    name_col = max(len(name) for name in names)
    # Determine value formatting
    first_val = next(iter(block.values()))
    if isinstance(first_val, tuple):
        # multi-column
        val_cols = list(zip(*block.values()))
        widths = [max(len(str(v)) for v in col) for col in val_cols]
    else:
        # single value
        widths = []
    out = []
    for name, vals in block.items():
        name_s = name.ljust(name_col)
        if isinstance(vals, tuple):
            parts = [str(v).ljust(w) for v, w in zip(vals, widths)]
            vals_s = " ".join(parts)
        else:
            vals_s = str(vals)
        out.append(f"{vals_s} # {name_s}")
    return out
def write_global_ff(script_dir):
    ff_path = os.path.join(script_dir, "FF.txt")
    with open(ff_path, "w") as ff:
        # ----------------------------------------------------
        # PAIR COEFFS
        # ----------------------------------------------------
        ff.write("# Pair Coeffs\n\n")
        for fname, block in global_pairs.items():
            ff.write(f"### {fname}\n")
            if not block:
                ff.write("\n")
                continue
            for line in aligned_lines(block):
                ff.write(line + "\n")
            ff.write("\n")
        # ----------------------------------------------------
        # BOND COEFFS
        # ----------------------------------------------------
        ff.write("# Bond Coeffs\n\n")
        for fname, block in global_bonds.items():
            ff.write(f"### {fname}\n")
            if not block:
                ff.write("\n")
                continue
            for line in aligned_lines(block):
                ff.write(line + "\n")
            ff.write("\n")
        # ----------------------------------------------------
        # ANGLE COEFFS
        # ----------------------------------------------------
        ff.write("# Angle Coeffs\n\n")
        for fname, block in global_angles.items():
            ff.write(f"### {fname}\n")
            if not block:
                ff.write("\n")
                continue
            for line in aligned_lines(block):
                ff.write(line + "\n")
            ff.write("\n")
        # ----------------------------------------------------
        # DIHEDRAL COEFFS (nharmonic)
        # ----------------------------------------------------
        ff.write("# Dihedral Coeffs\n\n")
        for fname, block in global_diheds.items():
            ff.write(f"### {fname}\n")
            if not block:
                ff.write("\n")
                continue
            # Dihedrals have format: ("4", C1, C2, C3, C4)
            name_col = max(len(name) for name in block.keys())
            coef_width = 14
            for name, vals in block.items():
                # vals = ("4", "C1", "C2", "C3", "C4")
                line = (
                    vals[0].ljust(2) + " " +
                    vals[1].rjust(coef_width) + " " +
                    vals[2].rjust(coef_width) + " " +
                    vals[3].rjust(coef_width) + " " +
                    vals[4].rjust(coef_width) +
                    " # " + name.ljust(name_col)
                )
                ff.write(line + "\n")
            ff.write("\n")
        # ----------------------------------------------------
        # IMPROPER COEFFS
        # ----------------------------------------------------
        ff.write("# Improper Coeffs\n\n")
        for fname, block in global_improps.items():
            ff.write(f"### {fname}\n")
            if not block:
                ff.write("\n")
                continue
            for line in aligned_lines(block):
                ff.write(line + "\n")
            ff.write("\n")
# ============================================
# CHOOSE PREFIXES
# ============================================
def choose_prefixes(filepaths):
    names = [os.path.splitext(os.path.basename(f))[0] for f in filepaths]
    bases = [n[:2].upper() if len(n) >= 2 else n.upper() for n in names]
    count = defaultdict(int)
    for b in bases:
        count[b] += 1
    used = defaultdict(int)
    final_prefix = {}
    for fp, b in zip(filepaths, bases):
        if count[b] == 1:
            final_prefix[fp] = b + "_"
        else:
            used[b] += 1
            final_prefix[fp] = f"{b}{used[b]}_"
    return final_prefix
# ============================================
# GLOBAL STORAGE FOR FF.txt
# ============================================
global_pairs = OrderedDict()
global_bonds = OrderedDict()
global_angles = OrderedDict()
global_diheds = OrderedDict()
global_improps = OrderedDict()
global_reduction_log = {
    "problems": []
}
global_consistency = OrderedDict()
# ============================================
# PDB WRITER (unchanged)
# ============================================
def write_pdb(pdbname, data, amap, label_map, group_coeffs):
    with open(pdbname, "w") as f:
        f.write("HEADER Converted from LAMMPS\n")
        resname = "RES"
        chain = "A"
        resid = 1
        for aid, _, atype, q, x, y, z in data.atoms:
            name = label_map[amap[atype]]
            clean_name = name[:4]
            mass = group_coeffs[amap[atype]][0]
            element = detect_element(mass)
            line = (
                f"ATOM "
                f"{aid:5d} "
                f"{clean_name:<4s}"
                f"{resname:>3s} "
                f"{chain:s}"
                f"{resid:4d} "
                f"{x:8.3f}"
                f"{y:8.3f}"
                f"{z:8.3f}"
                f"{1.00:6.2f}"
                f"{0.00:6.2f} "
                f"{element:>2s}"
            )
            f.write(line + "\n")
        f.write("END\n")
# ============================================
# MOL2 WRITER (unchanged)
# ============================================
def write_mol2(filename, data, amap, label_map, group_coeffs):
    atoms = data.atoms
    bonds = data.bonds
    with open(filename, "w") as f:
        f.write("@<TRIPOS>MOLECULE\n")
        f.write(f"{os.path.basename(filename)}\n")
        f.write(f"{len(atoms)} {len(bonds)} 0 0 0\n")
        f.write("SMALL\nUSER_CHARGES\n\n")
        f.write("@<TRIPOS>ATOM\n")
        for (aid, _, atype, q, x, y, z) in atoms:
            # correct element from MASS
            mass = group_coeffs[amap[atype]][0]
            element = detect_element(mass)
            name = label_map[amap[atype]]
            # SYBYL type = element for your examples ("C", "O", "H", "S")
            sybyl = element
            f.write(
                f"{aid:<7d}"
                f"{sybyl:<8s}"
                f"{x:10.4f}{y:10.4f}{z:10.4f} "
                f"{name:<6s} "
                f"1 RES "
                f"{q: .4f}\n"
            )
        f.write("@<TRIPOS>BOND\n")
        for (bid, btype, i, j) in bonds:
            f.write(f"{bid:<6d}{i:<6d}{j:<6d}{1:<3d}\n")
# ============================================
# COM WRITER (unchanged)
# ============================================
def write_com(filename, base, data, amap, label_map, group_coeffs):
    with open(filename, "w") as f:
        f.write(f"%chk={base}.chk\n")
        f.write("%mem=50GB\n")
        f.write("%nprocshared=64\n")
        f.write("# opt freq pop=Hirshfeld M062X/6-31g**\n\n")
        f.write(f"{base}\n\n")
        f.write("0 1\n")
        for (aid, _, atype, q, x, y, z) in data.atoms:
            # REAL chemical element from Mass
            mass = group_coeffs[amap[atype]][0]
            element = detect_element(mass)
            f.write(f"{element:<2} {x:15.6f} {y:15.6f} {z:15.6f}\n")
        f.write("\n")
# ============================================
# COEFF MULTIPLICITY HELPER
# ============================================
def get_coeff_multiplicity(coeff_dict):
    mult = defaultdict(int)
    for coeff in coeff_dict.values():
        mult[coeff] += 1
    return mult
# ============================================
# INSTANCE COUNTS HELPER
# ============================================
def get_instance_counts(data, section_name, type_map, new_coeffs, old_coeffs, items):
    if section_name == 'pairs':
        # For pairs, instance counts are number of atoms with each pair coeff
        initial_counts = defaultdict(int)
        atom_type_counts = Counter(a[2] for a in data.atoms)
        for typ, cnt in atom_type_counts.items():
            if typ in old_coeffs:
                coeff = old_coeffs[typ]
                initial_counts[coeff] += cnt
        reduced_counts = defaultdict(int)
        reduced_atom_type_counts = Counter(type_map[a[2]] for a in data.atoms if a[2] in type_map)
        for typ, cnt in reduced_atom_type_counts.items():
            if typ in new_coeffs:
                coeff = new_coeffs[typ]
                reduced_counts[coeff] += cnt
        return initial_counts, reduced_counts
    else:
        # For bonds, angles, dihedrals, impropers
        initial_counts = defaultdict(int)
        type_counts = Counter(item[1] for item in items)
        for typ, cnt in type_counts.items():
            if typ in old_coeffs:
                coeff = old_coeffs[typ]
                initial_counts[coeff] += cnt
        reduced_counts = defaultdict(int)
        reduced_type_counts = Counter(type_map.get(item[1], 0) for item in items)
        for typ, cnt in reduced_type_counts.items():
            if typ in new_coeffs:
                coeff = new_coeffs[typ]
                reduced_counts[coeff] += cnt
        return initial_counts, reduced_counts
# ============================================
# CHECK INSTANCE CONSISTENCY
# ============================================
def check_instance_consistency(summary_log, initial_counts, reduced_counts, section_name):
    consistent = True
    mismatches = []
    all_coeffs = set(initial_counts.keys()) | set(reduced_counts.keys())
    for coeff in all_coeffs:
        init_cnt = initial_counts.get(coeff, 0)
        red_cnt = reduced_counts.get(coeff, 0)
        if init_cnt != red_cnt:
            consistent = False
            mismatches.append(f"Coeff {coeff}: initial {init_cnt}, reduced {red_cnt}")
    if consistent:
        summary_log.append(f"Instance count check for {section_name}: Consistent.")
    else:
        summary_log.append(f"Instance count check for {section_name}: Inconsistent.")
        for mm in mismatches:
            summary_log.append(mm)
            global_reduction_log["problems"].append(mm)
    return consistent
# ============================================
# WRITE SUMMARY INCLUDING WARNINGS
# ============================================
def write_summary(outname, summary, groups, amap, bmap, angmap, dmap, immap, warnings,
                  pair_mult_before, bond_mult_before, angle_mult_before, dihed_mult_before, improp_mult_before,
                  pair_mult_after, bond_mult_after, angle_mult_after, dihed_mult_after, improp_mult_after,
                  pair_inst_init, pair_inst_red,
                  bond_inst_init, bond_inst_red,
                  angle_inst_init, angle_inst_red,
                  dihed_inst_init, dihed_inst_red,
                  improp_inst_init, improp_inst_red):
    with open(outname, "w") as f:
        for line in summary:
            f.write(line + "\n")
        f.write("\nWARNINGS\n")
        for w in warnings:
            f.write(w + "\n")
        f.write("\nFINAL GROUPS\n")
        for gid in sorted(groups):
            f.write(f"{gid}: {groups[gid]}\n")
        f.write("\nREDUCED TYPES\n")
        f.write(f"Atoms: {len(groups)}\n")
        f.write(f"Bonds: {len(set(bmap.values()))}\n")
        f.write(f"Angles: {len(set(angmap.values()))}\n")
        f.write(f"Dihedrals: {len(set(dmap.values()))}\n")
        f.write(f"Impropers: {len(set(immap.values()))}\n")
        f.write("\nInitial Multiplicities (number of types per unique coefficient):\n")
        def print_mult(f, name, mult):
            f.write(f"{name}:\n")
            if not mult:
                f.write("None\n")
            for coeff, count in sorted(mult.items(), key=lambda x: -x[1]):
                f.write(f"{count}: {coeff}\n")
        print_mult(f, "Pairs", pair_mult_before)
        print_mult(f, "Bonds", bond_mult_before)
        print_mult(f, "Angles", angle_mult_before)
        print_mult(f, "Dihedrals", dihed_mult_before)
        print_mult(f, "Impropers", improp_mult_before)
        f.write("\nReduced Multiplicities (number of types per unique coefficient):\n")
        print_mult(f, "Pairs", pair_mult_after)
        print_mult(f, "Bonds", bond_mult_after)
        print_mult(f, "Angles", angle_mult_after)
        print_mult(f, "Dihedrals", dihed_mult_after)
        print_mult(f, "Impropers", improp_mult_after)
        f.write("\nInitial Instance Counts (number of occurrences per unique coefficient):\n")
        def print_inst(f, name, inst):
            f.write(f"{name}:\n")
            if not inst:
                f.write("None\n")
            for coeff, count in sorted(inst.items(), key=lambda x: -x[1]):
                f.write(f"{count}: {coeff}\n")
        print_inst(f, "Pairs (atoms)", pair_inst_init)
        print_inst(f, "Bonds", bond_inst_init)
        print_inst(f, "Angles", angle_inst_init)
        print_inst(f, "Dihedrals", dihed_inst_init)
        print_inst(f, "Impropers", improp_inst_init)
        f.write("\nReduced Instance Counts (number of occurrences per unique coefficient):\n")
        print_inst(f, "Pairs (atoms)", pair_inst_red)
        print_inst(f, "Bonds", bond_inst_red)
        print_inst(f, "Angles", angle_inst_red)
        print_inst(f, "Dihedrals", dihed_inst_red)
        print_inst(f, "Impropers", improp_inst_red)
# ============================================
# GLOBAL REDUCTION REPORT
# ============================================
def write_global_reduction_report(script_dir, global_log):
    """
    Writes a single small summary in the script directory:
    global_reduction_summary.txt
    """
    outpath = os.path.join(script_dir, "global_reduction_summary.txt")
    with open(outpath, "w") as f:
        if not global_log["problems"]:
            f.write("No conflicts, refinement complete. 0 problems.\n")
        else:
            f.write(f"Problems detected: {len(global_log['problems'])}\n\n")
            for item in global_log["problems"]:
                f.write(f"{item}\n")
# ============================================
# GLOBAL CONSISTENCY SUMMARY
# ============================================
def write_global_consistency_summary(script_dir, global_consistency):
    outpath = os.path.join(script_dir, "consistency_summary.txt")
    with open(outpath, "w") as f:
        for base, info in global_consistency.items():
            f.write(f"Input: {base}\n")
            for k, (ini, fin) in info['counts'].items():
                f.write(f"{k.capitalize()} types: initial {ini}, final {fin}\n")
            f.write("\n")
            for line in info['lines']:
                f.write(line + "\n")
            f.write("\n---\n")
# ============================================
# PROCESS ONE INPUT FILE
# ============================================
def process_one_file(infile, prefix, script_dir):
    # Parse input
    text = open(infile).read()
    data = parse_lammps(text)
    # Compute initial multiplicities
    pair_mult_before = get_coeff_multiplicity(data.pairs)
    bond_mult_before = get_coeff_multiplicity(data.bondc)
    angle_mult_before = get_coeff_multiplicity(data.anglec)
    dihed_mult_before = get_coeff_multiplicity(data.dihedc)
    improp_mult_before = get_coeff_multiplicity(data.impropc)
    summary = []
    warnings = data.warnings[:] # missing dihedral coeff warnings
    # Auto merge
    amap, groups, group_coeffs = initial_atomtype_merge(data)
    amap, groups, group_coeffs, summary = refine_atomtypes_hierarchical(
        data, amap, groups, group_coeffs, prefix, summary
    )
    # Renumber gids to start from 1 consecutively
    old_gids = sorted(groups.keys())
    gid_map = {old: new for new, old in enumerate(old_gids, 1)}
    new_groups = OrderedDict((gid_map[k], v) for k, v in groups.items())
    new_group_coeffs = OrderedDict((gid_map[k], v) for k, v in group_coeffs.items())
    new_amap = {ot: gid_map[gid] for ot, gid in amap.items()}
    groups = new_groups
    group_coeffs = new_group_coeffs
    amap = new_amap
    label_map = build_atom_labels_with_prefix(groups, group_coeffs, prefix)
    # Patterns
    bond_pat, angle_pat, dihed_pat, impr_pat = build_all_patterns(data, amap, label_map)
    # Reduce
    bmap, new_bonds = reduce_coeffs_with_patterns(data.bondc, bond_pat)
    angmap, new_ang = reduce_coeffs_with_patterns(data.anglec, angle_pat)
    dmap, new_dih_opls = reduce_coeffs_with_patterns(data.dihedc, dihed_pat)
    immap, new_imp = reduce_coeffs_with_patterns(data.impropc, impr_pat)
    # Compute reduced multiplicities
    new_pairs_dict = {gid: group_coeffs[gid][1] for gid in groups}
    pair_mult_after = get_coeff_multiplicity(new_pairs_dict)
    bond_mult_after = get_coeff_multiplicity(new_bonds)
    angle_mult_after = get_coeff_multiplicity(new_ang)
    dihed_mult_after = get_coeff_multiplicity(new_dih_opls)
    improp_mult_after = get_coeff_multiplicity(new_imp)
    # Compute instance counts
    pair_inst_init, pair_inst_red = get_instance_counts(data, 'pairs', amap, new_pairs_dict, data.pairs, data.atoms)
    bond_inst_init, bond_inst_red = get_instance_counts(data, 'bonds', bmap, new_bonds, data.bondc, data.bonds)
    angle_inst_init, angle_inst_red = get_instance_counts(data, 'angles', angmap, new_ang, data.anglec, data.angles)
    dihed_inst_init, dihed_inst_red = get_instance_counts(data, 'dihedrals', dmap, new_dih_opls, data.dihedc, data.diheds)
    improp_inst_init, improp_inst_red = get_instance_counts(data, 'impropers', immap, new_imp, data.impropc, data.improps)
    # Check consistency for instance counts
    check_instance_consistency(summary, pair_inst_init, pair_inst_red, 'pairs')
    check_instance_consistency(summary, bond_inst_init, bond_inst_red, 'bonds')
    check_instance_consistency(summary, angle_inst_init, angle_inst_red, 'angles')
    check_instance_consistency(summary, dihed_inst_init, dihed_inst_red, 'dihedrals')
    check_instance_consistency(summary, improp_inst_init, improp_inst_red, 'impropers')
    # Final consistency check for conflicts
    label_map = build_atom_labels_with_prefix(groups, group_coeffs, prefix)
    bp, ap, dp, ip = build_all_patterns(data, amap, label_map)
    conflicts = detect_conflicts(data, bp, ap, dp, ip)
    if not conflicts:
        summary.append("Final consistency check (conflicts): Consistent. Compression successful.")
    else:
        summary.append("Final consistency check (conflicts): Inconsistent. Unresolved conflicts.")
        for c in conflicts:
            summary.append(f"{c['kind'].capitalize()} pattern {c['pattern']} has inconsistent coefficients: {c['coeffs']}")
    # Examples
    bond_ex = example_atoms_for_type(data.bonds, bmap)
    ang_ex = example_atoms_for_type(data.angles, angmap)
    dih_ex = example_atoms_for_type(data.diheds, dmap)
    imp_ex = example_atoms_for_type(data.improps, immap)
    # Output directory
    base = os.path.splitext(os.path.basename(infile))[0]
    out_lmp = os.path.join("lammps", base + "_reduced.lmp")
    out_pdb = os.path.join("pdb", base + ".pdb")
    out_sum = os.path.join("summary", base + "_summary.txt")
    out_mol2 = os.path.join("mol2", base + ".mol2")
    out_com = os.path.join("com", base + ".com")
    # Write LAMMPS reduced
    write_reduced_lammps(out_lmp, data,
                         amap, groups, group_coeffs, label_map,
                         bmap, new_bonds, bond_ex,
                         angmap, new_ang, ang_ex,
                         dmap, new_dih_opls, dih_ex,
                         immap, new_imp, imp_ex)
    # Write PDB
    write_pdb(out_pdb, data, amap, label_map, group_coeffs)
    # Write summary including warnings
    write_summary(out_sum, summary, groups, amap, bmap, angmap, dmap, immap, warnings,
                  pair_mult_before, bond_mult_before, angle_mult_before, dihed_mult_before, improp_mult_before,
                  pair_mult_after, bond_mult_after, angle_mult_after, dihed_mult_after, improp_mult_after,
                  pair_inst_init, pair_inst_red,
                  bond_inst_init, bond_inst_red,
                  angle_inst_init, angle_inst_red,
                  dihed_inst_init, dihed_inst_red,
                  improp_inst_init, improp_inst_red)
    # Store for FF.txt (nharmonic dihedrals)
    store_global_coeffs(
        base, label_map,
        OrderedDict((gid, group_coeffs[gid][1]) for gid in sorted(groups)),
        new_bonds, new_ang, new_dih_opls, new_imp,
        data, amap, bond_ex, ang_ex, dih_ex, imp_ex
    )
    write_mol2(out_mol2, data, amap, label_map, group_coeffs)
    write_com(out_com, base, data, amap, label_map, group_coeffs)
    # Collect for global consistency summary
    consistency_info = []
    for i in range(len(summary) - 1, -1, -1):
        if summary[i].startswith("Final consistency check"):
            consistency_info = summary[i:]
            break
    counts = {
        'atom': (len(data.masses), len(groups)),
        'bond': (len(data.bondc), len(new_bonds)),
        'angle': (len(data.anglec), len(new_ang)),
        'dihedral': (len(data.dihedc), len(new_dih_opls)),
        'improper': (len(data.impropc), len(new_imp))
    }
    global_consistency[base] = {'lines': consistency_info, 'counts': counts}
# ============================================
# MAIN ENTRY POINT
# ============================================
def main():
    script_dir = os.environ.get('OPLS_OUTDIR', os.getcwd())
    # No arguments ? process all files in folder
    if len(sys.argv) == 1:
        all_files = []
        for fn in os.listdir(script_dir):
            if fn.lower().endswith(".lmp") or fn.lower().endswith(".data") or fn.lower().endswith(".lammps"):
                all_files.append(os.path.join(script_dir, fn))
        if not all_files:
            print("No LAMMPS files found.")
            return
        prefixes = choose_prefixes(all_files)
        for f in all_files:
            print("Processing", f)
            process_one_file(f, prefixes[f], script_dir)
        write_global_ff(script_dir)
        write_global_reduction_report(script_dir, global_reduction_log)
        write_global_consistency_summary(script_dir, global_consistency)
        return
    # With 1 argument ? single file mode
    if len(sys.argv) == 2:
        infile = sys.argv[1]
        if not os.path.isfile(infile):
            print("File not found:", infile)
            return
        base = os.path.splitext(os.path.basename(infile))[0]
        if NHARMONIC_IN:
            prefix = (base[:3].upper() if len(base) >= 3 else base.upper()) + "_"
        else:
            prefix_src = os.environ.get("OPLS_PREFIX_NAME") or base
            clean = re.sub(r'^[^A-Za-z]+', '', prefix_src) or prefix_src
            prefix = (clean[:2].upper() if len(clean) >= 2 else clean.upper()) + "_"
        process_one_file(infile, prefix, script_dir)
        write_global_ff(script_dir)
        write_global_reduction_report(script_dir, global_reduction_log)
        write_global_consistency_summary(script_dir, global_consistency)
        return
    print("Usage:")
    print(" python opls_auto_refine.py")
    print(" python opls_auto_refine.py file.lmp")
# ============================================
# EXECUTE
# ============================================
if __name__ == "__main__":
    main()