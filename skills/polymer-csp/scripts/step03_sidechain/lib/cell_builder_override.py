"""cell_builder_override.py — shared override for Method A/B's build_cell_with_sidechains.

Replaces the legacy `bg.build_*_cell` calls (pro_e_oeg-hardcoded) with the
universal step02 builders that accept K-generic rotamer tuples.
"""
ELEM_MASS = {"C": 12.011, "H": 1.008, "S": 32.06, "O": 15.999, "N": 14.007}
DEFAULT_SYBYL = {"C": "C.3", "H": "H", "O": "O.3", "S": "S.3", "N": "N.3"}


def elem_of(name):
    tail = name.split("_")[-1]
    for ch in tail:
        if ch.isalpha(): return ch
    return "C"


def make_build_cell_with_sidechains(step02_bg, backbone_heavy, backbone_h):
    """Closure factory: returns a function with step02 builders + backbone sets bound."""
    backbone_old_ids = set(backbone_heavy) | set(backbone_h)

    def build_cell_with_sidechains_v2(cell_cfg):
        label, n_mer, rot1, rot2, f2, off, expected = cell_cfg
        if n_mer == 1:
            atoms_list, bonds, lx, ly, lz = step02_bg.build_monomer_cell(rot1, include_sidechains=True)
        elif n_mer == 2:
            atoms_list, bonds, lx, ly, lz = step02_bg.build_dimer_cell(rot1, rot2, f2, off, include_sidechains=True)
        else:
            raise ValueError(f"n_mer must be 1 or 2, got {n_mer}")

        type_names = []
        for a in atoms_list:
            if a["name"] not in type_names: type_names.append(a["name"])
        name_to_type = {n: i + 1 for i, n in enumerate(type_names)}
        masses = {tid: ELEM_MASS.get(elem_of(n), 12.0) for n, tid in name_to_type.items()}

        atoms_dict = {}
        for a in atoms_list:
            sybyl = a.get("type", "")
            if not sybyl or (sybyl != "H" and "." not in sybyl):
                sybyl = DEFAULT_SYBYL.get(elem_of(a["name"]), "C.3")
            atoms_dict[a["id"]] = {
                "name": a["name"], "type_id": name_to_type[a["name"]],
                "sybyl_type": sybyl, "charge": a.get("charge", 0.0),
                "x": a["x"], "y": a["y"], "z": a["z"],
                "old_id": a.get("old_id", None),
            }

        mol = {
            "atoms": atoms_dict, "bonds": bonds, "masses": masses,
            "box": {"xlo": 0.0, "xhi": lx, "ylo": -ly/2, "yhi": ly/2, "zlo": -lz/2, "zhi": lz/2},
        }
        backbone_zs = [a["z"] for aid, a in mol["atoms"].items() if a.get("old_id") in backbone_old_ids]
        if backbone_zs:
            cz = (max(backbone_zs) + min(backbone_zs)) / 2
            for aid in mol["atoms"]:
                mol["atoms"][aid]["z"] -= cz
        return mol, expected

    return build_cell_with_sidechains_v2
