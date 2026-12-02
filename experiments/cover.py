"""Check explicit upper/lower witnesses against every parent-first class order."""
from itertools import permutations, product
import json
from math import factorial

from experiments.cases import pairs, tcf_ring
from src.exhaustive_oracle import extractions_dfs


def certificate(family, param):
    if family == "tcf_ring":
        graph = tcf_ring(param)
        ring = tuple(f"A{i}" for i in range(1, param + 1))
        upper = [("R",) + ring[i:] + ring[:i] for i in range(param)]
        forced = [{f"a{i}"} | {f"f{j}" for j in range(1, param+1) if i != j}
                  for i in range(1, param+1)]
    elif family == "pairs":
        graph = pairs(param)
        upper, forced = [], []
        for flips in product((False, True), repeat=param):
            order, labels = ["R"], set()
            for i, flip in enumerate(flips):
                a, b = f"A{i}", f"B{i}"
                order.extend((b, a) if flip else (a, b))
                labels.update((f"g{i}", f"a{i}") if flip else (f"f{i}", f"b{i}"))
            upper.append(tuple(order))
            forced.append(labels)
    else:
        raise ValueError(family)
    lower = [frozenset(labels | {"r"}) for labels in forced]
    solutions = sorted(extractions_dfs(graph), key=lambda s: sorted(s))
    compatible = {s: set() for s in solutions}
    upper_ids = {}
    wanted = set(upper)
    # Each solution of either family uses every class and the root requires them all.
    # Orders with a noninitial R have empty support. Orders with the same allowed
    # nodes support identical solutions, but have distinct permutation indices.
    cache = {}
    for index, order in enumerate(permutations(graph.classes)):
        if order in wanted:
            upper_ids[order] = index
        if order[0] != graph.root:
            continue
        rank = {c: i for i, c in enumerate(order)}
        allowed = frozenset(n.label for n in graph.nodes.values()
                            if all(rank[n.owner] < rank[b] for b in n.children))
        if allowed not in cache:
            cache[allowed] = [compatible[s] for s in solutions if s <= allowed]
        for indices in cache[allowed]:
            indices.add(index)
    upper_indices = set(upper_ids.values())
    assert len(upper_indices) == len(upper)
    assert all(indices & upper_indices for indices in compatible.values())
    used = set()
    for sol in lower:
        assert compatible[sol] and used.isdisjoint(compatible[sol])
        used.update(compatible[sol])
    assert len(lower) == len(upper)
    count = index + 1
    assert count == factorial(len(graph.classes))
    return dict(family=family, param=param, classes=len(graph.classes), solutions=len(solutions),
                orders_total=count, upper_size=len(upper), lower_size=len(lower),
                upper_orders=json.dumps(upper, separators=(",", ":")),
                lower_solutions=json.dumps([sorted(s) for s in lower], separators=(",", ":")))
