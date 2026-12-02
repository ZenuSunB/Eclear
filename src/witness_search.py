"""Classify post-LD nodes using validated root witnesses and infeasibility proofs."""
from dataclasses import dataclass
from time import monotonic
from typing import Optional

from .egraph import cyclic_components
from .exact_extract import HAS_SOLUTION, build_model, check_extraction, solve


@dataclass
class WitnessResult:
    live: set
    rcd_unreach: set
    rcd_context: set
    unknown: set
    iterations: int
    validated: int
    wall_s: float
    stop: str
    res_scc: Optional[int]
    res_classes: Optional[int]
    res_max_scc: Optional[int]

    @property
    def exact(self):
        return not self.unknown


def projection_reachable(graph):
    """Return classes reached from the root by any projected parent-to-child edges."""
    seen, todo = {graph.root}, [graph.root]
    while todo:
        for node in graph.by_owner[todo.pop()]:
            for child in node.children:
                if child not in seen:
                    seen.add(child)
                    todo.append(child)
    return seen


def witness_search(graph, *, iter_limit, graph_limit, workers=6, seed=0):
    """Search G1 for rooted extractions that cover any unclassified node."""
    start = monotonic()
    deadline = start + graph_limit
    reached = projection_reachable(graph)
    rcd_unreach = {label for label, node in graph.nodes.items() if node.owner not in reached}
    unknown = graph.nodes.keys() - rcd_unreach
    live, rcd_context = set(), set()
    iterations = validated = 0
    stop = "covered"
    while unknown:
        if monotonic() >= deadline:
            stop = "graph_limit"
            break
        model = build_model(graph, acyclic="scc", reach=True, cover=unknown)[0]
        remaining = deadline - monotonic()
        if remaining <= 0:
            stop = "graph_limit"
            break
        iterations += 1
        result = solve(model, min(iter_limit, remaining), workers=workers, seed=seed)
        del model
        if result.status == "INFEASIBLE":
            rcd_context, unknown = unknown, set()
            stop = result.status
            break
        if result.status == "UNKNOWN":
            stop = result.status
            break
        if result.status not in HAS_SOLUTION:
            raise RuntimeError(f"Witness solver failed with {result.status}")
        legal, rooted, _ = check_extraction(graph, result.selected)
        if not legal or rooted != result.selected:
            raise AssertionError("Witness solver returned an invalid rooted DAG")
        newly_live = rooted & unknown
        if not newly_live:
            raise AssertionError("Witness did not contain an element of its cover")
        validated += 1
        live.update(newly_live)
        unknown.difference_update(newly_live)

    residual = (None, None, None)
    if not unknown:
        sizes = [len(group) for group in cyclic_components(graph.restrict(live))]
        residual = len(sizes), sum(sizes), max(sizes, default=0)
    return WitnessResult(live, rcd_unreach, rcd_context, unknown, iterations,
                         validated, monotonic() - start, stop, *residual)
