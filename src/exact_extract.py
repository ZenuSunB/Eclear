"""CP-SAT models for DAG extraction and an independent solution checker."""
from dataclasses import dataclass
from typing import Optional

from ortools.sat.python import cp_model

from .egraph import cyclic_components


HAS_SOLUTION = frozenset(("OPTIMAL", "FEASIBLE"))


@dataclass
class Variables:
    x: dict
    y: dict
    t: dict
    n_bool: int
    n_order_vars: int
    n_acyc: int
    n_constraints: int


@dataclass
class Solution:
    status: str
    objective: Optional[float]
    bound: Optional[float]
    wall_s: float
    selected: frozenset


def build_model(graph, *, acyclic, reach=False, cost=None, cover=None):
    """Build closure, optional rootedness, and guarded SCC-local order constraints."""
    if acyclic not in ("scc", "none"):
        raise ValueError(f"Unknown acyclicity mode: {acyclic}")
    if cost is not None and cover is not None:
        raise ValueError("Specify only one of cost and cover")
    cyclic = cyclic_components(graph)
    if acyclic == "none" and cyclic:
        raise ValueError("acyclic='none' requires an acyclic dependency projection")

    model = cp_model.CpModel()
    # The dictionaries retain identity without duplicating labels in the solver proto.
    x = {label: model.NewBoolVar("") for label in graph.nodes}
    y = {owner: model.NewBoolVar("") for owner in graph.classes}
    t = {owner: model.NewIntVar(0, len(group) - 1, "")
         for group in cyclic for owner in group}
    component = {owner: i for i, group in enumerate(cyclic) for owner in group}
    incoming = {owner: [] for owner in graph.classes} if reach else None
    model.Add(y[graph.root] == 1)
    for owner, nodes in graph.by_owner.items():
        model.Add(cp_model.LinearExpr.Sum([x[n.label] for n in nodes]) == y[owner])
    n_acyc = 0
    for label, node in graph.nodes.items():
        choose = x[label]
        for child in node.children:
            model.Add(choose <= y[child])
            if node.owner in component and component[node.owner] == component.get(child):
                model.Add(t[node.owner] + 1 <= t[child]).OnlyEnforceIf(choose)
                n_acyc += 1
        if reach:
            for child in dict.fromkeys(node.children):
                if child != graph.root:
                    incoming[child].append(choose)
    if reach:
        for owner, parents in incoming.items():
            if owner != graph.root:
                model.Add(y[owner] <= cp_model.LinearExpr.Sum(parents))
    if cost is not None:
        model.Minimize(cp_model.LinearExpr.WeightedSum(list(x.values()),
                                                     [cost[label] for label in x]))
    if cover is not None:
        if not graph.nodes.keys() >= cover:
            raise ValueError("Cover contains an undeclared e-node")
        # Iterate in graph order so model layout does not depend on set iteration.
        score = cp_model.LinearExpr.Sum([var for label, var in x.items() if label in cover])
        model.Add(score >= 1)
        model.Maximize(score)
    variables = Variables(x, y, t, len(x) + len(y), len(t), n_acyc,
                          len(model.Proto().constraints))
    model.extraction_variables = variables
    return model, variables


def solve(model, time_limit, workers=6, seed=0):
    """Solve one model and expose assigned labels only when an incumbent exists."""
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = seed
    status = solver.StatusName(solver.Solve(model))
    feasible = status in HAS_SOLUTION
    values = solver.ResponseProto().solution if feasible else ()
    selected = frozenset(label for label, var in model.extraction_variables.x.items()
                         if feasible and values[var.Index()])
    return Solution(status, solver.ObjectiveValue() if feasible else None,
                    solver.BestObjectiveBound() if feasible or status == "UNKNOWN" else None,
                    solver.WallTime(), selected)


def check_extraction(graph, selected):
    """Check only the root-reachable portion of a selected set, counting each node once."""
    choices = {}
    for label in selected:
        node = graph.nodes.get(label)
        if node is None:
            return False, frozenset(), None
        choices.setdefault(node.owner, set()).add(label)

    def choice(owner):
        labels = choices.get(owner)
        return graph.nodes[next(iter(labels))] if labels and len(labels) == 1 else None

    root = choice(graph.root)
    if root is None:
        return False, frozenset(), None
    visited = {graph.root}
    active = {graph.root}
    reachable = {root.label}
    stack = [(graph.root, iter(root.children))]
    while stack:
        owner, children = stack[-1]
        child = next(children, None)
        if child is None:
            stack.pop()
            active.remove(owner)
        elif child in active:
            return False, frozenset(), None
        elif child not in visited:
            node = choice(child)
            if node is None:
                return False, frozenset(), None
            visited.add(child)
            active.add(child)
            reachable.add(node.label)
            stack.append((child, iter(node.children)))
    costs = graph.costs
    dag_cost = len(reachable) if costs is None else sum(costs[label] for label in reachable)
    return True, frozenset(reachable), dag_cost
