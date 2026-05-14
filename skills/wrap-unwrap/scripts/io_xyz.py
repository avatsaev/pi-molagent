"""XYZ file I/O. Standard format: N / comment / N×(element x y z).
Optional extended-xyz Lattice="..." for orthorhombic box."""
import re

def read_xyz(path):
    """Returns dict with: n_atoms, elements[N], coords[N][3], box_lo, box_hi, comment.
    If 'Lattice="..."' present in comment, parse it (orthorhombic only).
    """
    with open(path) as f:
        lines = f.read().splitlines()
    n = int(lines[0].strip())
    comment = lines[1]
    elements = []; coords = []
    for ln in lines[2:2+n]:
        p = ln.split()
        elements.append(p[0])
        coords.append([float(p[1]), float(p[2]), float(p[3])])
    box_lo = box_hi = None
    m = re.search(r'Lattice="([^"]+)"', comment)
    if m:
        v = [float(x) for x in m.group(1).split()]
        if len(v) == 9:
            # row-major 3x3. Orthorhombic: only diagonal nonzero
            if abs(v[1]) + abs(v[2]) + abs(v[3]) + abs(v[5]) + abs(v[6]) + abs(v[7]) > 1e-9:
                raise NotImplementedError("triclinic Lattice not supported")
            Lx, Ly, Lz = v[0], v[4], v[8]
            box_lo = [0.0, 0.0, 0.0]
            box_hi = [Lx, Ly, Lz]
    return {"n_atoms": n, "elements": elements, "coords": coords,
            "comment": comment, "box_lo": box_lo, "box_hi": box_hi}

def write_xyz(data, path, coords_override=None):
    coords = coords_override if coords_override is not None else data["coords"]
    n = len(data["elements"])
    with open(path, "w") as f:
        f.write(f"{n}\n")
        comment = data.get("comment", "")
        if data.get("box_lo") and data.get("box_hi"):
            Lx = data["box_hi"][0] - data["box_lo"][0]
            Ly = data["box_hi"][1] - data["box_lo"][1]
            Lz = data["box_hi"][2] - data["box_lo"][2]
            comment = f'Lattice="{Lx:.6f} 0.0 0.0 0.0 {Ly:.6f} 0.0 0.0 0.0 {Lz:.6f}" Properties=species:S:1:pos:R:3'
        f.write(comment + "\n")
        for i, el in enumerate(data["elements"]):
            x, y, z = coords[i]
            f.write(f"{el} {x:.10f} {y:.10f} {z:.10f}\n")
