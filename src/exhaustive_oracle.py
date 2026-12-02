"""Independent reference: total choice assignments, followed by root DFS.

Off-root choices are discarded. A missing choice at an empty class only
invalidates a candidate when that class is visited. Tiny inputs only.
"""
from itertools import combinations, product

from .hypergraph import BHypergraph, SOURCE


def extractions(graph, root=None):
    root = graph.root if root is None else root
    options = [graph.by_owner[c] or (None,) for c in graph.classes]
    solutions = set()
    for values in product(*options):
        assigned = dict(zip(graph.classes, values))
        active, done = set(), set()

        def visit(c):
            if c in done:
                return True
            node = assigned[c]
            if node is None or c in active:
                return False
            active.add(c)
            if not all(visit(b) for b in node.children):
                return False
            active.remove(c)
            done.add(c)
            return True

        if visit(root):
            solutions.add(frozenset(assigned[c].label for c in done))
    return solutions


def extractions_dfs(graph, root=None):
    """Branch only on required classes. Test each finished assignment using Kahn's algorithm."""
    root = graph.root if root is None else root
    assigned, solutions = {}, set()

    def acyclic():
        # Remove leaves first. Repeated arguments contribute one ordering constraint.
        parents = {c: [] for c in assigned}
        missing = {}
        for c, node in assigned.items():
            children = dict.fromkeys(node.children)
            missing[c] = len(children)
            for child in children:
                parents[child].append(c)
        todo = [c for c in assigned if not missing[c]]
        count = 0
        while todo:
            count += 1
            for c in parents[todo.pop()]:
                missing[c] -= 1
                if not missing[c]:
                    todo.append(c)
        return count == len(assigned)

    def search(pending):
        if not pending:
            if acyclic():
                solutions.add(frozenset(n.label for n in assigned.values()))
            return
        c, rest = pending[0], pending[1:]
        for node in graph.by_owner[c]:
            assigned[c] = node
            needed = tuple(dict.fromkeys(b for b in node.children if b not in assigned and b not in rest))
            search(rest + needed)
            del assigned[c]

    search((root,))
    return solutions


def minimal_hyperpaths(graph):
    """Definition-level oracle over all labelled arc subsets; no pruning routines."""
    arcs = BHypergraph(graph).arcs
    minimal = set()
    for size in range(len(arcs) + 1):
        for subset in combinations(arcs, size):
            labels = frozenset(e.label for e in subset)
            if any(p <= labels for p in minimal):
                continue
            reached = {SOURCE}
            while True:
                new = {e.head for e in subset if reached.issuperset(e.tail)} - reached
                if not new:
                    break
                reached.update(new)
            if graph.root in reached:
                minimal.add(labels)
    return minimal
