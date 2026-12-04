"""structure.py — the structure analysis the stages need, through structure-analyze: its description of the
molecule (stages 00, 00a), which key dihedral is terminal (04, 05), which atoms turn with a scanned bond (00b). Stdlib.
"""
import json
import subprocess
import sys
from pathlib import Path

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
_SA = skill_dir("structure-analyze") / "scripts"
sys.path.insert(0, str(_SA))
import auto_detect  # noqa: E402


def describe_molecule(path):
    """structure-analyze's describe_molecule.py --json of a mol2 or LAMMPS data file."""
    r = subprocess.run(["python3", str(_SA / "describe_molecule.py"), str(path), "--json"],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ERROR: structure-analyze failed: {r.stderr.strip()}")
    try:
        return json.loads(r.stdout)
    except ValueError:
        sys.exit(f"ERROR: structure-analyze produced no JSON.\n{r.stdout}{r.stderr}")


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
