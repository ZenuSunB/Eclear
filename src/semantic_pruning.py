"""Exact semantic filters. Orders here put parents before children."""
from itertools import permutations

from .egraph import components
from .hypergraph import BHypergraph


def prune_local(graph):
    hyper = BHypergraph(graph)
    productive = hyper.reachable()
    keep = set()
    for owner, nodes in graph.by_owner.items():
        if owner not in productive:
            continue
        independent = hyper.reachable(forbidden=owner)
        for node in nodes:
            if all(child in independent for child in node.children):
                keep.add(node.label)
    return graph.restrict(keep)


def _acyclic_support(graph):
    """Precondition: the e-class projection is acyclic."""
    productive = BHypergraph(graph).reachable()
    keep = set()
    if graph.root not in productive:
        return keep
    seen, todo = {graph.root}, [graph.root]
    while todo:
        owner = todo.pop()
        for node in graph.by_owner[owner]:
            if all(child in productive for child in node.children):
                keep.add(node.label)
                for child in node.children:
                    if child not in seen:
                        seen.add(child)
                        todo.append(child)
    return keep


def _component_orders(groups):
    """Stream the Cartesian product without pooling factorially many permutations."""
    choices = [iter(permutations(group)) for group in groups]
    current = [next(it) for it in choices]
    while True:
        yield current
        for i in reversed(range(len(groups))):
            order = next(choices[i], None)
            if order is not None:
                current[i] = order
                break
            choices[i] = iter(permutations(groups[i]))
            current[i] = next(choices[i])
        else:
            return


def prune_root(graph):
    """Exact root support; input normally comes from prune_local."""
    edges = graph.dependencies()
    groups = components(edges)
    if all(len(g) == 1 and g[0] not in edges[g[0]] for g in groups):
        return graph.restrict(_acyclic_support(graph))
    keep = set()
    for orders in _component_orders(groups):
        rank = {c: i for i, c in enumerate(c for group in orders for c in group)}
        forward = {n.label for n in graph.nodes.values()
                   if all(rank[n.owner] < rank[b] for b in n.children)}
        keep.update(_acyclic_support(graph.restrict(forward)))
    return graph.restrict(keep)


def prune_local_scc(graph):
    """Forbid each productive owner only in its own cyclic SCC.

    A dependency outside the owner's SCC cannot return to it. Its productivity
    is therefore unchanged by the ban. Project eligible nodes to internal
    arguments once per component, preserving labels and ordered argument slots.
    """
    from .egraph import EGraph, ENode

    productive = BHypergraph(graph).reachable()
    edges = graph.dependencies()
    keep = set()
    for group in components(edges):
        if len(group) == 1:
            owner = group[0]
            # In a singleton, the only possible internal argument is the ban itself.
            for node in graph.by_owner[owner]:
                if all(b != owner and b in productive for b in node.children):
                    keep.add(node.label)
            continue
        inside = set(group)
        projected = []
        for owner in group:
            if owner not in productive:
                continue
            for node in graph.by_owner[owner]:
                if owner in node.children or any(b not in productive for b in node.children):
                    continue
                tail = tuple(b for b in node.children if b in inside)
                projected.append(ENode(node.label, owner, node.operator, tail))
        local = EGraph(group, projected, group[0])
        hyper = BHypergraph(local)
        for owner in group:
            if owner in productive:
                independent = hyper.reachable(forbidden=owner)
                for node in local.by_owner[owner]:
                    if all(b in independent for b in node.children):
                        keep.add(node.label)
    return graph.restrict(keep)
