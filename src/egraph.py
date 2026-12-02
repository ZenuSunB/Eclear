"""Finite labelled AND/OR representation. Child sequences preserve argument slots."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ENode:
    label: str
    owner: str
    operator: str
    children: tuple


class EGraph:
    def __init__(self, classes, nodes, root, *, costs=None):
        self.classes = tuple(classes)
        self.root = root
        self.costs = costs
        self.by_owner = {c: [] for c in self.classes}
        if root not in self.by_owner or len(self.classes) != len(self.by_owner):
            raise ValueError("Expected distinct classes and a declared root")
        self.nodes = {}
        for node in nodes:
            if node.label in self.nodes or node.owner not in self.by_owner:
                raise ValueError(f"Duplicate label or undeclared owner: {node}")
            if any(c not in self.by_owner for c in node.children):
                raise ValueError(f"Undeclared child: {node}")
            self.nodes[node.label] = node
            self.by_owner[node.owner].append(node)

    def restrict(self, labels):
        """Keep stable class and node identities, including now-empty classes."""
        return EGraph(self.classes, (n for n in self.nodes.values() if n.label in labels),
                      self.root, costs=self.costs)

    def dependencies(self):
        return {c: {b for n in nodes for b in n.children} for c, nodes in self.by_owner.items()}


def components(edges):
    """Iterative Kosaraju. Components are emitted in parent-first condensation order."""
    reverse = {v: [] for v in edges}
    for u, children in edges.items():
        for v in children:
            reverse[v].append(u)
    seen, finished = set(), []
    for start in edges:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(edges[start]))]
        while stack:
            u, children = stack[-1]
            v = next(children, None)
            if v is None:
                finished.append(u)
                stack.pop()
            elif v not in seen:
                seen.add(v)
                stack.append((v, iter(edges[v])))
    seen.clear()
    groups = []
    for start in reversed(finished):
        if start in seen:
            continue
        seen.add(start)
        group, todo = [], [start]
        while todo:
            u = todo.pop()
            group.append(u)
            for v in reverse[u]:
                if v not in seen:
                    seen.add(v)
                    todo.append(v)
        groups.append(tuple(group))
    return groups


def cyclic_components(graph):
    edges = graph.dependencies()
    return [c for c in components(edges) if len(c) > 1 or c[0] in edges[c[0]]]
