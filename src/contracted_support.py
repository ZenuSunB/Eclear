"""Exact root support after contracting classes with a single available e-node."""
from collections import defaultdict
from graphlib import TopologicalSorter
from random import Random

from .egraph import EGraph, ENode, cyclic_components
from .exact_extract import check_extraction
from .hypergraph import BHypergraph, SOURCE
from .semantic_pruning import _acyclic_support
from .witness_search import projection_reachable


def contract(graph):
    """Return a smaller graph, equivalent branching choices, and forced choices.

    A forced class has only one e-node after local pruning. Follow its
    dependencies up to the next branching classes, retaining the root even if
    it has one choice. Locally realizable forced classes cannot cycle on their
    own, so a lifted selection cycles exactly when its contracted selection does.
    """
    forced = {c: nodes[0] for c, nodes in graph.by_owner.items()
              if c != graph.root and len(nodes) == 1}
    boundary = [c for c in graph.classes if c not in forced]
    frontier = {c: {c} for c in boundary}
    order = TopologicalSorter({c: set(n.children) & forced.keys()
                               for c, n in forced.items()})
    for c in order.static_order():
        frontier[c] = set().union(*(frontier[child] for child in forced[c].children))

    groups = defaultdict(list)
    for c in boundary:
        for node in graph.by_owner[c]:
            children = set().union(*(frontier[child] for child in node.children))
            groups[c, tuple(sorted(children))].append(node.label)
    nodes = [ENode(labels[0], owner, "", children)
             for (owner, children), labels in groups.items()]
    aliases = {labels[0]: labels for labels in groups.values()}
    return EGraph(boundary, nodes, graph.root), aliases, forced


def sample_support(graph, orders, seed):
    """Generate parent-after-child orders by firing productive hyperarcs."""
    hyper = BHypergraph(graph)
    rng = Random(seed)
    live = set()
    for _ in range(orders):
        missing = [len(arc.tail) for arc in hyper.arcs]
        queued, ready, rank = {SOURCE}, [SOURCE], {}
        while ready:
            index = rng.randrange(len(ready))
            child = ready[index]
            ready[index] = ready[-1]
            ready.pop()
            rank[child] = len(rank)
            for i in hyper.consumers.get(child, ()):
                missing[i] -= 1
                head = hyper.arcs[i].head
                if missing[i] == 0 and head not in queued:
                    queued.add(head)
                    ready.append(head)
        dag = graph.restrict({label for label, n in graph.nodes.items()
                              if n.owner in rank and all(
                                  child in rank and rank[child] < rank[n.owner]
                                  for child in n.children)})
        live.update(_acyclic_support(dag))
        if len(live) == len(graph.nodes):
            break
    return live


def acyclic_clauses(graph, choice, identifiers):
    """Forbid cycles in selected edges using vertex elimination within each SCC.

    An edge variable records a direct dependency or a path through already
    eliminated vertices. If two such paths meet at the next vertex, their
    composition is required. A composition back to its start is forbidden.
    """
    for group in cyclic_components(graph):
        incoming = {c: {} for c in group}
        outgoing = {c: {} for c in group}
        active = set(group)

        def edge(a, b):
            if b not in outgoing[a]:
                incoming[b][a] = outgoing[a][b] = identifiers.id()
            return outgoing[a][b]

        for a in group:
            for node in graph.by_owner[a]:
                for b in node.children:
                    if a == b:
                        yield [-choice[node.label]]
                    elif b in active:
                        yield [-choice[node.label], edge(a, b)]

        while active:
            c = min(active, key=lambda v: (len(incoming[v]) * len(outgoing[v]),
                                           len(incoming[v]) + len(outgoing[v]), v))
            active.remove(c)
            for a, entering in incoming[c].items():
                for b, leaving in outgoing[c].items():
                    clause = [-entering, -leaving]
                    if a != b:
                        clause.append(edge(a, b))
                    yield clause
                del outgoing[a][c]
            for b in outgoing[c]:
                del incoming[b][c]


def support_clauses(graph, choice, identifiers):
    from pysat.card import CardEnc, EncType

    use = {c: identifiers.id() for c in graph.classes}
    parents = defaultdict(list)
    yield [use[graph.root]]
    for label, node in graph.nodes.items():
        x = choice[label]
        yield [-x, use[node.owner]]
        for child in node.children:
            yield [-x, use[child]]
            parents[child].append(x)
    for c, nodes in graph.by_owner.items():
        options = [choice[n.label] for n in nodes]
        yield [-use[c], *options]
        yield from CardEnc.atmost(options, encoding=EncType.seqcounter,
                                  vpool=identifiers).clauses
        # In an acyclic selection, repeatedly following these parent links
        # from a selected class must end at the designated root.
        if c != graph.root:
            yield [-use[c], *parents[c]]
    yield from acyclic_clauses(graph, choice, identifiers)


def expand_support(graph, live, aliases, forced):
    options = {label for representative in live for label in aliases[representative]}
    allowed = graph.restrict(options | {node.label for node in forced.values()})
    reached = projection_reachable(allowed)
    return {label for label, node in allowed.nodes.items() if node.owner in reached}


def exact_contracted_support(graph, *, orders=256, seed=0, solver_name="cadical195"):
    """Return sampled support, complete support, and SAT query count on the original labels."""
    from pysat.formula import IDPool
    from pysat.solvers import Solver

    reduced, aliases, forced = contract(graph)
    sampled_reduced = sample_support(reduced, orders, seed)
    live = sampled_reduced.copy()
    identifiers = IDPool()
    choice = {label: identifiers.id() for label in reduced.nodes}
    queries = 0
    with Solver(name=solver_name, bootstrap_with=support_clauses(
            reduced, choice, identifiers)) as solver:
        while live != reduced.nodes.keys():
            pending = reduced.nodes.keys() - live
            query = identifiers.id()
            solver.add_clause([-query, *(choice[label] for label in sorted(pending))])
            queries += 1
            if not solver.solve(assumptions=[query]):
                break
            model = {literal for literal in solver.get_model() if literal > 0}
            witness = {label for label, variable in choice.items() if variable in model}
            valid, rooted, _ = check_extraction(reduced, witness)
            if not valid or witness != rooted or not (pending & rooted):
                raise AssertionError("Invalid or non-covering contracted SAT witness")
            valid, rooted, _ = check_extraction(
                graph, expand_support(graph, witness, {n: [n] for n in witness}, forced))
            if not valid or not witness <= rooted:
                raise AssertionError("Contracted SAT witness did not lift to a legal extraction")
            live.update(witness)
            solver.add_clause([-query])
    return (expand_support(graph, sampled_reduced, aliases, forced),
            expand_support(graph, live, aliases, forced), queries)
