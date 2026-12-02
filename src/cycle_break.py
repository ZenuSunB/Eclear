"""Deterministic, deletion-only DFS cycle breaking on the original projection."""
from .egraph import cyclic_components


def dfs_cycle_break(graph):
    """Remove e-nodes supporting a DFS back edge or owned by an unvisited class."""
    def edges(owner):
        for node in sorted(graph.by_owner[owner], key=lambda node: node.label):
            for child in node.children:
                yield child, node.label

    seen, active = {graph.root}, {graph.root}
    deleted = set()
    stack = [(graph.root, edges(graph.root))]
    while stack:
        owner, children = stack[-1]
        edge = next(children, None)
        if edge is None:
            stack.pop()
            active.remove(owner)
            continue
        child, label = edge
        if child in active:
            deleted.add(label)
        elif child not in seen:
            seen.add(child)
            active.add(child)
            stack.append((child, edges(child)))
    kept = {label for label, node in graph.nodes.items()
            if label not in deleted and node.owner in seen}
    result = graph.restrict(kept)
    assert not cyclic_components(result), "DFS cycle breaking retained a cycle"
    return result
