"""cell_label_parser.py — parse step02 cell labels into config tuples.

Label conventions (from step02_backbone/02_backbone_gen.py rotamer_label):
  K=1: "M_A", "D_A_A_off{0,1}", "D_A_AF_off{0,1}"
  K=2: "M_AA"/"M_AB", "D_AA_AB_off1", ..., "D_AB_ABF_off1"
  K=3: "M_AAA"/"AAB"/"ABA"/"ABB", "D_AAA_ABBF_off1", ...

Each rotamer tag: leading 'A' (ring 0 reference orientation) + (K-1) chars
encoding dihedral states: 'A' = 0.0°, 'B' = 180.0°.

The 'F' suffix on tag2 of a dimer = chain-2 is flipped about X.
'_offN' = chain-2 slip offset (integer 0 or 1).
"""

def _tag_to_rotamer(tag):
    """Convert tag like 'AA' to rotamer tuple (0.0,) (excluding leading 'A')."""
    # First char is always 'A' (ring 0 reference); subsequent chars are dihedrals.
    return tuple(0.0 if c == "A" else 180.0 for c in tag[1:])


def parse_label(label):
    """Parse step02 label into (kind, n_mer, rot1, rot2, flip2, off).

    Returns:
        dict with keys: kind ('monomer'/'dimer'), n_mer (1 or 2),
        rot1 (tuple), rot2 (tuple or None), flip2 (bool), off (int).
    """
    parts = label.split("_")
    if parts[0] == "M":
        # M_<tag>
        return {
            "kind": "monomer", "n_mer": 1,
            "rot1": _tag_to_rotamer(parts[1]),
            "rot2": None, "flip2": False, "off": 0,
        }
    if parts[0] == "D":
        # D_<tag1>_<tag2>{F?}_off{N}
        tag1 = parts[1]
        tag2_raw = parts[2]
        off_part = parts[3]
        flip2 = tag2_raw.endswith("F")
        tag2 = tag2_raw[:-1] if flip2 else tag2_raw
        if not off_part.startswith("off"):
            raise ValueError(f"label {label}: expected 'offN' got {off_part}")
        off = int(off_part[3:])
        return {
            "kind": "dimer", "n_mer": 2,
            "rot1": _tag_to_rotamer(tag1),
            "rot2": _tag_to_rotamer(tag2),
            "flip2": flip2, "off": off,
        }
    raise ValueError(f"unrecognized label: {label}")


if __name__ == "__main__":
    # Self-test
    tests = [
        ("M_A",            {"kind": "monomer", "n_mer": 1, "rot1": (), "rot2": None, "flip2": False, "off": 0}),
        ("M_AA",           {"kind": "monomer", "n_mer": 1, "rot1": (0.0,), "rot2": None, "flip2": False, "off": 0}),
        ("M_AB",           {"kind": "monomer", "n_mer": 1, "rot1": (180.0,), "rot2": None, "flip2": False, "off": 0}),
        ("M_AAB",          {"kind": "monomer", "n_mer": 1, "rot1": (0.0, 180.0), "rot2": None, "flip2": False, "off": 0}),
        ("D_AA_AA_off0",   {"kind": "dimer", "n_mer": 2, "rot1": (0.0,), "rot2": (0.0,), "flip2": False, "off": 0}),
        ("D_AA_ABF_off1",  {"kind": "dimer", "n_mer": 2, "rot1": (0.0,), "rot2": (180.0,), "flip2": True, "off": 1}),
        ("D_AB_AAAF_off1", {"kind": "dimer", "n_mer": 2, "rot1": (180.0,), "rot2": (0.0, 0.0), "flip2": True, "off": 1}),
    ]
    for lbl, expected in tests:
        got = parse_label(lbl)
        assert got == expected, f"FAIL {lbl}: got {got}, expected {expected}"
        print(f"  {lbl} -> {got}")
    print("all tests pass")
