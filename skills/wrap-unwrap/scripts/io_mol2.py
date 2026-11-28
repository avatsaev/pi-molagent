"""MOL2 (SYBYL) file I/O. Supports atom IDs that don't start at 1 / non-contiguous."""

def read_mol2(path):
    with open(path) as f:
        text = f.read()
    sections = {}
    cur = None; buf = []
    for ln in text.splitlines():
        if ln.startswith("@<TRIPOS>"):
            if cur is not None: sections[cur] = buf
            cur = ln[len("@<TRIPOS>"):].strip(); buf = []
        else:
            if cur is not None: buf.append(ln)
    if cur is not None: sections[cur] = buf

    atoms_raw = sections.get("ATOM", [])
    bonds_raw = sections.get("BOND", [])
    atoms = []  # list of dicts in file order
    id_to_idx = {}  # mol2 atom_id -> internal 0-based
    for ln in atoms_raw:
        ln = ln.strip()
        if not ln: continue
        p = ln.split()
        try:
            aid = int(p[0])
            name = p[1]
            x, y, z = float(p[2]), float(p[3]), float(p[4])
            atype = p[5] if len(p) > 5 else 'C'
            subst_id = int(p[6]) if len(p) > 6 else 1
            subst_name = p[7] if len(p) > 7 else "MOL"
            q = float(p[8]) if len(p) > 8 else 0.0
            id_to_idx[aid] = len(atoms)
            atoms.append({"id": aid, "name": name, "x": x, "y": y, "z": z,
                          "type": atype, "subst_id": subst_id,
                          "subst_name": subst_name, "q": q})
        except (ValueError, IndexError):
            pass

    bonds = []  # list of (idx_i, idx_j) 0-based + type
    for ln in bonds_raw:
        ln = ln.strip()
        if not ln: continue
        p = ln.split()
        try:
            bid = int(p[0]); i = int(p[1]); j = int(p[2]); btype = p[3]
            ii = id_to_idx.get(i); jj = id_to_idx.get(j)
            if ii is not None and jj is not None:
                bonds.append({"id": bid, "i": ii, "j": jj, "type": btype})
        except (ValueError, IndexError):
            pass
    # Element extraction from atom type (e.g. C.ar -> C)
    elements = [a["type"].split(".")[0] for a in atoms]
    coords = [[a["x"], a["y"], a["z"]] for a in atoms]
    return {"atoms": atoms, "bonds": bonds, "elements": elements,
            "coords": coords, "raw_sections": sections, "id_to_idx": id_to_idx,
            "box_lo": None, "box_hi": None}

def write_mol2(data, path, coords_override=None):
    coords = coords_override if coords_override is not None else data["coords"]
    with open(path, "w") as f:
        # MOLECULE
        if "MOLECULE" in data.get("raw_sections", {}):
            f.write("@<TRIPOS>MOLECULE\n")
            for ln in data["raw_sections"]["MOLECULE"]:
                f.write(ln + "\n")
        else:
            f.write("@<TRIPOS>MOLECULE\nmolecule\n")
            f.write(f"{len(data['atoms'])} {len(data['bonds'])} 1 0 0\n")
            f.write("SMALL\nUSER_CHARGES\n\n")
        f.write("@<TRIPOS>ATOM\n")
        for i, a in enumerate(data["atoms"]):
            x, y, z = coords[i]
            # 6 decimals when they give the charge exactly, else the shortest exact form
            q = f"{a['q']:.6f}"
            if float(q) != a["q"]:
                q = repr(a["q"])
            f.write(f"{a['id']:7d} {a['name']:<8s} {x:10.4f} {y:10.4f} {z:10.4f} "
                    f"{a['type']:<8s} {a['subst_id']:5d} {a['subst_name']:<8s} "
                    f"{q:>10s}\n")
        f.write("@<TRIPOS>BOND\n")
        # Reverse-map idx -> original atom_id for bond endpoint output
        idx_to_id = {v: k for k, v in data["id_to_idx"].items()}
        for b in data["bonds"]:
            f.write(f"{b['id']:6d} {idx_to_id[b['i']]:6d} {idx_to_id[b['j']]:6d} {b['type']}\n")
