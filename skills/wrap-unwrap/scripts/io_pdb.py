"""PDB file I/O. Fixed-width columns. CONECT may be multi-line per atom."""

def read_pdb(path):
    atoms = []  # in file order
    serial_to_idx = {}
    bonds_set = set()
    box_lo = box_hi = None
    raw_lines = []  # preserve everything else (HEADER, TITLE, etc.)
    with open(path) as f:
        for ln in f:
            raw_lines.append(ln.rstrip("\n"))
            rec = ln[:6].strip()
            if rec == "CRYST1":
                # cols 7-15:a, 16-24:b, 25-33:c, 34-40:alpha, 41-47:beta, 48-54:gamma
                a = float(ln[6:15]); b = float(ln[15:24]); c = float(ln[24:33])
                al = float(ln[33:40]); be = float(ln[40:47]); ga = float(ln[47:54])
                if abs(al-90) > 1e-3 or abs(be-90) > 1e-3 or abs(ga-90) > 1e-3:
                    raise NotImplementedError("triclinic CRYST1 not supported")
                box_lo = [0.0, 0.0, 0.0]
                box_hi = [a, b, c]
            elif rec in ("ATOM", "HETATM"):
                # serial cols 7-11; name 13-16; resname 18-20; chain 22; resseq 23-26
                # x 31-38; y 39-46; z 47-54; element 77-78
                serial_str = ln[6:11].strip()
                try:
                    serial = int(serial_str)
                except ValueError:
                    raise ValueError(f"non-numeric serial in PDB: {serial_str!r}")
                name = ln[12:16].strip()
                resname = ln[17:20].strip()
                chain = ln[21:22].strip()
                resseq_str = ln[22:26].strip()
                try: resseq = int(resseq_str)
                except: resseq = 0
                x = float(ln[30:38]); y = float(ln[38:46]); z = float(ln[46:54])
                element = ln[76:78].strip() if len(ln) >= 78 else ""
                if not element:
                    # fallback: derive from atom name
                    element = ''.join(c for c in name if c.isalpha()).lstrip('0123456789')[:2]
                    if element and element[-1].isdigit(): element = element[:-1]
                    if element and len(element) > 1 and not element[1].islower():
                        element = element[0]
                serial_to_idx[serial] = len(atoms)
                atoms.append({"serial": serial, "name": name, "resname": resname,
                              "chain": chain, "resseq": resseq, "x": x, "y": y, "z": z,
                              "element": element, "raw_line": ln.rstrip("\n")})
            elif rec == "CONECT":
                # cols 7-11:atom serial; 12-16, 17-21, 22-26, 27-31: bonded atoms
                main_serial = int(ln[6:11])
                bonded_cols = [(11,16),(16,21),(21,26),(26,31)]
                for c1, c2 in bonded_cols:
                    s = ln[c1:c2].strip()
                    if s:
                        try:
                            other = int(s)
                            pair = tuple(sorted((main_serial, other)))
                            bonds_set.add(pair)
                        except ValueError:
                            pass
    # Convert bonds to (idx_i, idx_j) using serial_to_idx
    bonds = []
    for (a, b) in sorted(bonds_set):
        ii = serial_to_idx.get(a); jj = serial_to_idx.get(b)
        if ii is not None and jj is not None and ii != jj:
            bonds.append((ii, jj))
    elements = [a["element"] for a in atoms]
    coords = [[a["x"], a["y"], a["z"]] for a in atoms]
    return {"atoms": atoms, "bonds": bonds, "elements": elements,
            "coords": coords, "box_lo": box_lo, "box_hi": box_hi,
            "serial_to_idx": serial_to_idx, "raw_lines": raw_lines}

def write_pdb(data, path, coords_override=None):
    coords = coords_override if coords_override is not None else data["coords"]
    idx_to_serial = {v: k for k, v in data["serial_to_idx"].items()}
    with open(path, "w") as f:
        # CRYST1
        if data.get("box_lo") and data.get("box_hi"):
            a = data["box_hi"][0] - data["box_lo"][0]
            b = data["box_hi"][1] - data["box_lo"][1]
            c = data["box_hi"][2] - data["box_lo"][2]
            f.write(f"CRYST1{a:9.3f}{b:9.3f}{c:9.3f}  90.00  90.00  90.00 P 1           1\n")
        # ATOM/HETATM in original order with new coords
        for i, a in enumerate(data["atoms"]):
            x, y, z = coords[i]
            serial = a["serial"]
            name = a["name"][:4]
            resname = a["resname"][:3]
            chain = (a.get("chain") or "A")[:1]
            resseq = a["resseq"]
            element = a["element"][:2]
            # Standard ATOM format: a 4-character name starts in column 13, a shorter one in column 14
            name_field = f"{name:<4s}" if len(name) == 4 else f" {name:<3s}"
            f.write(f"ATOM  {serial:5d} {name_field} {resname:<3s} {chain}{resseq:4d}    "
                    f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00          {element:>2s}\n")
        # CONECT: per atom, list its bonded atoms (split to 4-per-line if needed)
        adj = {}
        for (ii, jj) in data["bonds"]:
            si, sj = idx_to_serial[ii], idx_to_serial[jj]
            adj.setdefault(si, []).append(sj)
            adj.setdefault(sj, []).append(si)
        for s in sorted(adj):
            others = sorted(adj[s])
            for k in range(0, len(others), 4):
                grp = others[k:k+4]
                line = f"CONECT{s:5d}"
                for o in grp: line += f"{o:5d}"
                f.write(line + "\n")
        f.write("END\n")
