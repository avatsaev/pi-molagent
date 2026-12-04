"""Elements: symbols, atomic numbers, standard atomic weights, covalent radii, and element guessing
from atom names, labels and masses. Standard library only."""

import re

SYMBOLS = (
    "X H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
    "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr "
    "Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra "
    "Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og"
).split()

_MASSES = (
    0.0, 1.008, 4.0026, 6.94, 9.0122, 10.81, 12.011, 14.007, 15.999, 18.998, 20.180,
    22.990, 24.305, 26.982, 28.085, 30.974, 32.06, 35.45, 39.948, 39.098, 40.078,
    44.956, 47.867, 50.942, 51.996, 54.938, 55.845, 58.933, 58.693, 63.546, 65.38,
    69.723, 72.630, 74.922, 78.971, 79.904, 83.798, 85.468, 87.62, 88.906, 91.224,
    92.906, 95.95, 98.0, 101.07, 102.91, 106.42, 107.87, 112.41, 114.82, 118.71,
    121.76, 127.60, 126.90, 131.29, 132.91, 137.33, 138.91, 140.12, 140.91, 144.24,
    145.0, 150.36, 151.96, 157.25, 158.93, 162.50, 164.93, 167.26, 168.93, 173.05,
    174.97, 178.49, 180.95, 183.84, 186.21, 190.23, 192.22, 195.08, 196.97, 200.59,
    204.38, 207.2, 208.98, 209.0, 210.0, 222.0, 223.0, 226.0, 227.0, 232.04,
    231.04, 238.03, 237.0, 244.0, 243.0, 247.0, 247.0, 251.0, 252.0, 257.0,
    258.0, 259.0, 262.0, 267.0, 268.0, 269.0, 270.0, 269.0, 278.0, 281.0,
    282.0, 285.0, 286.0, 289.0, 290.0, 293.0, 294.0, 294.0,
)

Z = {s: i for i, s in enumerate(SYMBOLS)}
MASS = dict(zip(SYMBOLS, _MASSES))
# Deuterium and tritium keep their own symbols; they are hydrogen everywhere else.
Z.update({"D": 1, "T": 1})
MASS.update({"D": 2.014, "T": 3.016})
# Covalent radii (angstrom), Z 1..103: Cordero et al., Dalton Trans. 2008, 2832, as RDKit 2025.09 lists them
# (V 1.52, Ra 2.20; Bk to Lr 1.90). A distance below a multiple of the summed radii is what perception calls a bond.
_COVALENT = (
    0.31, 0.28, 1.28, 0.96, 0.84, 0.76, 0.71, 0.66, 0.57, 0.58, 1.66, 1.41, 1.21, 1.11, 1.07, 1.05, 1.02,
    1.06, 2.03, 1.76, 1.70, 1.60, 1.52, 1.39, 1.39, 1.32, 1.26, 1.24, 1.32, 1.22, 1.22, 1.20, 1.19, 1.20,
    1.20, 1.16, 2.20, 1.95, 1.90, 1.75, 1.64, 1.54, 1.47, 1.46, 1.42, 1.39, 1.45, 1.44, 1.42, 1.39, 1.39,
    1.38, 1.39, 1.40, 2.44, 2.15, 2.07, 2.04, 2.03, 2.01, 1.99, 1.98, 1.98, 1.96, 1.94, 1.92, 1.92, 1.89,
    1.90, 1.87, 1.87, 1.75, 1.70, 1.62, 1.51, 1.44, 1.41, 1.36, 1.36, 1.32, 1.45, 1.46, 1.48, 1.40, 1.50,
    1.50, 2.60, 2.20, 2.15, 2.06, 2.00, 1.96, 1.90, 1.87, 1.80, 1.69, 1.90, 1.90, 1.90, 1.90, 1.90, 1.90,
    1.90,
)
COVALENT = dict(zip(SYMBOLS[1:], _COVALENT))
COVALENT.update({"D": COVALENT["H"], "T": COVALENT["H"]})
_UPPER = {s.upper(): s for s in SYMBOLS[1:]}
_UPPER.update({"D": "D", "T": "T"})
DUMMY = "X"
_DUMMY_WORDS = {"X", "XX", "DU", "DUM", "BQ", "LP", "EP", "MW", "M", "VS", "GH", "*"}


def symbol(token):
    """An exact element symbol in any case ('CL', 'cl', 'Cl'), an atomic number ('17'),
    or a dummy word ('X', 'Du', 'Bq', 'LP'); None when the token is none of these."""
    t = (token or "").strip()
    if not t:
        return None
    if t.isdigit():
        n = int(t)
        return SYMBOLS[n] if 0 < n < len(SYMBOLS) else (DUMMY if n == 0 else None)
    if t.upper() in _DUMMY_WORDS:
        return DUMMY
    return _UPPER.get(t.upper())


def from_label(label):
    """Element of a label whose leading letters are meant as the element: 'C12' -> C,
    'Cl3' -> Cl, 'CL' -> Cl, 'c' -> C, '6' -> C, 'H1a' -> H. Returns (element, ambiguous):
    ambiguous is True when an upper-case two-letter start could also be one letter
    plus a label ('CA1': Ca or C)."""
    t = (label or "").strip()
    exact = symbol(t)
    if exact:
        return exact, False
    t = re.sub(r"^[0-9]+", "", t)
    t = re.split(r"[(\[{:]", t)[0]
    m = re.match(r"[A-Za-z]+", t)
    if not m:
        return None, False
    letters = m.group(0)
    exact = symbol(letters)
    if exact and len(letters) <= 2:
        return exact, False
    two = letters[:2]
    if len(two) == 2 and two[0].isupper() and two[1].islower() and two in Z:
        return two, False
    one = symbol(letters[0])
    if one and one != DUMMY:
        amb = len(two) == 2 and two.isupper() and two.capitalize() in Z
        return one, amb
    if len(two) == 2 and two.capitalize() in Z:
        return two.capitalize(), False
    return None, False


AMINO = set("""ALA ARG ASN ASP ASH ASX CYS CYX CYM GLN GLU GLH GLX GLY HIS HID HIE HIP HSD
HSE HSP ILE LEU LYS LYN MET MSE PHE PRO SER THR TRP TYR VAL ACE NME NMA NH2 SEC PYL""".split())
NUCLEIC = set("A C G T U DA DC DG DT DU RA RC RG RU ADE CYT GUA THY URA".split())
WATER = set("HOH WAT H2O SOL TIP3 TIP4 TIP5 SPC SPCE T3P T4P TIP3P TIP4P OPC DOD".split())
ION_RESIDUES = {
    "NA": "Na", "NA+": "Na", "SOD": "Na", "CL": "Cl", "CL-": "Cl", "CLA": "Cl", "K": "K",
    "K+": "K", "POT": "K", "CA": "Ca", "CAL": "Ca", "MG": "Mg", "MG2": "Mg", "ZN": "Zn",
    "ZN2": "Zn", "LI": "Li", "RB": "Rb", "CS": "Cs", "CES": "Cs", "F": "F", "BR": "Br",
    "IOD": "I", "I": "I", "FE": "Fe", "FE2": "Fe", "CU": "Cu", "MN": "Mn", "CO": "Co",
    "NI": "Ni", "CD": "Cd", "HG": "Hg", "BA": "Ba", "SR": "Sr", "AL": "Al",
}
_ALWAYS_TWO = {"CL", "BR"}
_GREEK = set("ABGDEZH")


def from_atom_name(name, resname=None):
    """Element of a PDB/GRO-style atom name, using the residue name. Standard residues
    and water take the first letter ('CA' in ALA is C); single-atom ion residues take the
    ion ('CA' in residue CA is Ca); names starting with H are hydrogen; 'Cl1', 'Fe' in
    mixed case are read as written. Returns (element, ambiguous): ambiguous is True when
    the name reads as one letter plus a label and as a two-letter element ('FE', 'CA' in
    a ligand); the more likely reading is returned."""
    n = (name or "").strip()
    r = (resname or "").strip().upper()
    core = re.sub(r"^[0-9]+", "", n)
    letters = re.match(r"[A-Za-z]*", core).group(0)
    up = letters.upper()
    if r in ION_RESIDUES and (n.upper() == r or up == ION_RESIDUES[r].upper()):
        return ION_RESIDUES[r], False
    if not letters:
        return None, False
    if up in _DUMMY_WORDS:
        return DUMMY, False
    if r in AMINO or r in NUCLEIC or r in WATER:
        if up.startswith("SE") and r in ("MSE", "SEC"):
            return "Se", False
        if r in WATER and up[0] in ("M", "E", "L"):
            return DUMMY, False
        return _UPPER.get(up[0]), False
    if up[0] == "H":
        return "H", False
    if up[:2] in _ALWAYS_TWO:
        return up[:2].capitalize(), False
    if len(letters) >= 2 and letters[0].isupper() and letters[1].islower() and letters[:2] in Z:
        return letters[:2], False
    one = _UPPER.get(up[0])
    two = up[:2].capitalize() if len(up) >= 2 and up[:2].capitalize() in Z else None
    if one and two:
        if len(up) == 2:
            return two, True
        return one, True
    return (one or two), False


# the united-atom groups CH2 and CH4 (carbon plus n hydrogens), whose masses lie within 0.1 of N and O
UNITED_ATOM = {n: MASS["C"] + n * MASS["H"] for n in (2, 4)}


def united_atom(mass, tol=0.01):
    """2 or 4 when mass is that of a united-atom CH2 or CH4 group within tol, else None."""
    return next((n for n, m in UNITED_ATOM.items() if abs(m - mass) <= tol), None)


def from_mass(mass, tight=0.01, loose=0.1):
    """Element whose standard atomic weight is nearest to mass. Returns (element, exact):
    exact is True within `tight`, False within `loose`; (None, False) beyond."""
    best, gap = None, None
    for s, m in MASS.items():
        if s in (DUMMY, "T") or m <= 0:
            continue
        d = abs(m - mass)
        if gap is None or d < gap:
            best, gap = s, d
    if gap is not None and gap <= tight:
        return best, True
    if gap is not None and gap <= loose:
        return best, False
    return None, False
