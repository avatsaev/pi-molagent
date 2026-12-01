"""structure.py — the structure analysis the stages need, through structure-analyze's auto_detect:
which key dihedral is terminal (stages 04, 05) and which atoms turn with a scanned bond (stage 00b). Stdlib.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "structure-analyze" / "scripts"))
import auto_detect  # noqa: E402


def order_terminal_first(key_dihedrals, data_path):
    """The key dihedrals of a LAMMPS data file sorted by the heavy-atom degree of their less bonded
    end atom, lowest first: the first is the terminal family."""
    data = auto_detect.parse_data_file(str(data_path))
    graph = auto_detect.build_bond_graph(data)

    def degree(a):
        if auto_detect.is_hydrogen(data, a):
            return 0
        return sum(1 for b in graph.get(a, ()) if not auto_detect.is_hydrogen(data, b))
    return sorted(key_dihedrals, key=lambda q: min(degree(q[0]), degree(q[3])))


def side_of_bond(bonds, b, c):
    """Atoms joined to b without crossing bond b-c (b included), from bonds [(id, id)]. Exits when
    b and c are not bonded or when b-c lies in a ring."""
    graph = auto_detect.build_bond_graph({"bonds": [(k, 0, x, y) for k, (x, y) in enumerate(bonds, 1)]})
    if c not in graph.get(b, ()):
        sys.exit(f"ERROR: atoms {b} and {c} are not bonded; the scanned dihedral needs bond {b}-{c}")
    if frozenset((b, c)) in auto_detect.get_ring_bonds(auto_detect.find_rings(graph), graph):
        sys.exit(f"ERROR: bond {b}-{c} is in a ring; it cannot be turned to set the start angle")
    seen, queue = {b}, [b]
    while queue:
        cur = queue.pop()
        for nb in graph[cur]:
            if nb == c and cur != b:
                sys.exit(f"ERROR: bond {b}-{c} is in a ring of more than 7 atoms; it cannot be turned to set "
                         f"the start angle")
            if nb != c and nb not in seen:
                seen.add(nb)
                queue.append(nb)
    return sorted(seen)
