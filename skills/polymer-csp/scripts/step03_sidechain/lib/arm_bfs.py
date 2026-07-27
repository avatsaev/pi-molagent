"""arm_bfs.py — BFS from a sidechain root to derive the arm's heavy atoms.

Stops at backbone atoms, the junction itself, terminal H, and H atoms (heavy-only).
Returns atoms in BFS visit order (parents always precede children) PLUS a parent map
(each arm atom -> the heavy atom it was reached from, i.e. its bond toward the junction;
the root's parent is the junction). Branching is allowed: an atom with several heavy
children just gets several entries. For a LINEAR arm, parent[order[i]] == order[i-1],
so downstream placement-off-parent is identical to the old placement-off-previous.
"""
from collections import deque


def bfs_arm(root, adj, atoms, backbone_heavy, terminal_h, junction):
    """BFS from `root`, excluding backbone, junction, terminal H, and H atoms.

    Args:
        root (int): arm root atom ID (monomer mol2 numbering)
        adj (dict[int, set[int]]): bond adjacency
        atoms (dict[int, dict]): atom dict with 'element'
        backbone_heavy (set[int]): backbone heavy atom IDs (forbidden)
        terminal_h (set[int]): terminal H atom IDs (forbidden)
        junction (int): the junction atom ID (forbidden; the arm's parent-of-root)

    Returns:
        (order, parent):
          order  (list[int]) — heavy atom IDs in BFS visit order (parents before children)
          parent (dict[int,int]) — arm atom ID -> its heavy parent toward the junction;
                                   parent[root] == junction.
    """
    forbidden = set(backbone_heavy) | set(terminal_h) | {junction}
    visited = {root}
    order = [root]
    parent = {root: junction}
    q = deque([root])
    while q:
        u = q.popleft()
        nbrs_heavy = [n for n in sorted(adj[u])
                      if n not in visited
                      and n not in forbidden
                      and atoms[n]["element"] != "H"]
        for n in nbrs_heavy:
            visited.add(n); order.append(n); parent[n] = u; q.append(n)
    return order, parent
