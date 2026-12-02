"""Certify rooted e-node support with DAG orders and CP-SAT feasibility."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from random import Random
from time import monotonic

from .egraph import components, cyclic_components
from .exact_extract import HAS_SOLUTION, build_model, check_extraction, solve
from .semantic_pruning import _acyclic_support
from .witness_search import projection_reachable


@dataclass
class Classification:
    live: set
    rcd_unreach: set
    rcd_context: set
    unknown: set
    p2_live: int
    p3_live: int
    cp_calls: int
    validated: int
    audited: int
    wall_s: float
    res_lb: tuple
    res_ub: tuple

    @property
    def exact(self):
        return not self.unknown


def cycle_stats(graph):
    sizes = [len(group) for group in cyclic_components(graph)]
    return len(sizes), sum(sizes), max(sizes, default=0)


class Orders:
    def __init__(self, graph):
        self.graph = graph
        edges = graph.dependencies()
        self.groups = [tuple(sorted(g)) for g in components(edges)
                       if len(g) > 1 or g[0] in edges[g[0]]]
        ids = {c: i for i, group in enumerate(self.groups) for c in group}
        self.successors = {
            c: tuple(sorted(b for b in edges[c] if ids[c] == ids.get(b))) for c in ids
        }
        self.internal = {}
        for n in graph.nodes.values():
            if n.owner in ids:
                inside = tuple(b for b in n.children if ids[n.owner] == ids.get(b))
                if inside:
                    self.internal[n.label] = inside

    def subgraph(self, rank):
        if not self.internal:
            return self.graph
        return self.graph.restrict(
            {label for label, node in self.graph.nodes.items()
             if label not in self.internal or
             all(rank[node.owner] < rank[b] for b in self.internal[label])}
        )

    def bfs(self, owner, group):
        seen, queue, ordered = {owner}, deque([owner]), []
        while queue:
            current = queue.popleft()
            ordered.append(current)
            for child in self.successors[current]:
                if child not in seen:
                    seen.add(child)
                    queue.append(child)
        ordered.extend(c for c in group if c not in seen)
        return ordered

    @staticmethod
    def ranks(groups):
        # Cross-SCC edges respect the parent-first condensation order.
        return {c: index for group in groups for index, c in enumerate(group)}

    def from_witness(self, selected):
        nodes = {self.graph.nodes[label].owner: self.graph.nodes[label] for label in selected}
        incoming = dict.fromkeys(nodes, 0)
        for node in nodes.values():
            for child in node.children:
                incoming[child] += 1
        todo = deque(sorted(c for c in nodes if not incoming[c]))
        rank = {}
        while todo:
            c = todo.popleft()
            rank[c] = len(rank)
            for child in nodes[c].children:
                incoming[child] -= 1
                if not incoming[child]:
                    todo.append(child)
        assert len(rank) == len(nodes)
        for group in self.groups:
            for c in group:
                if c not in rank:
                    rank[c] = len(rank)
        return rank


def explicit_witnesses(dag, support, targets):
    """Complete root-to-target paths using productive alternatives in one order."""
    wanted = {dag.nodes[label].owner for label in targets}
    parent = {dag.root: None}
    wanted.discard(dag.root)
    queue = deque([dag.root])
    while queue and wanted:
        owner = queue.popleft()
        for node in dag.by_owner[owner]:
            if node.label not in support:
                continue
            for child in node.children:
                if child not in parent:
                    parent[child] = node
                    wanted.discard(child)
                    queue.append(child)
    for label in targets:
        c = dag.nodes[label].owner
        fixed = {c: dag.nodes[label]}
        while parent[c] is not None:
            node = parent[c]
            fixed[node.owner] = node
            c = node.owner
        used = {dag.root}
        todo = [dag.root]
        selected = set()
        while todo:
            c = todo.pop()
            node = fixed.get(c)
            if node is None:
                node = next(n for n in dag.by_owner[c] if n.label in support)
            selected.add(node.label)
            for child in node.children:
                if child not in used:
                    used.add(child)
                    todo.append(child)
        yield label, selected


class Sample:
    """Reservoir of distinct P2 discoveries, retaining only sampled orders."""
    def __init__(self, limit):
        self.limit = limit
        self.rng = Random(0)
        self.seen = 0
        self.items = []

    def add(self, labels, rank, order_id):
        if self.limit == 0:
            return
        for label in sorted(labels):
            self.seen += 1
            item = (label, rank, order_id)
            if self.limit is None or len(self.items) < self.limit:
                self.items.append(item)
            else:
                i = self.rng.randrange(self.seen)
                if i < self.limit:
                    self.items[i] = item

    def verify(self, order_graph):
        groups = defaultdict(list)
        for label, rank, order_id in self.items:
            groups[order_id].append((label, rank))
        for items in groups.values():
            dag = order_graph.subgraph(items[0][1])
            support = _acyclic_support(dag)
            for label, selected in explicit_witnesses(dag, support, [n for n, _ in items]):
                legal, rooted, _ = check_extraction(order_graph.graph, selected)
                if not legal or selected != rooted or label not in rooted:
                    raise AssertionError(f"Invalid explicit witness for {label}")
        return len(self.items)


def classify_root_live(graph, *, orders=64, seed=0, cp_batch_limit=20, cp_node_limit=10,
                       graph_limit=600, workers=6, p2_only=False, audit_samples=20):
    """Classify G1; CP timeout leaves any unproved status open.

    SCC counts describe each envelope. Only cyclic class membership and
    maximum cyclic SCC size are monotone under edge insertion.
    """
    start = monotonic()
    deadline = start + graph_limit
    reached = projection_reachable(graph)
    rcd_unreach = {label for label, node in graph.nodes.items() if node.owner not in reached}
    unknown = graph.nodes.keys() - rcd_unreach
    reachable = graph.restrict(unknown) if rcd_unreach else graph
    order_graph = Orders(reachable)
    sample = Sample(audit_samples)
    owner_pending = Counter(graph.nodes[label].owner for label in unknown)
    live, rcd_context = set(), set()
    p2_live = p3_live = cp_calls = validated = order_id = 0

    def remove(labels):
        unknown.difference_update(labels)
        for label in labels:
            owner_pending[graph.nodes[label].owner] -= 1

    def prove_by_order(rank):
        nonlocal p2_live, order_id
        order_id += 1
        newly = _acyclic_support(order_graph.subgraph(rank)) & unknown
        sample.add(newly, rank, order_id)
        remove(newly)
        live.update(newly)
        p2_live += len(newly)

    if unknown and monotonic() < deadline:
        prove_by_order(order_graph.ranks(order_graph.groups))
    if order_graph.groups and unknown:
        # Reserve the rest of the deadline for feasibility proofs. Random
        # orders are interleaved so large SCCs cannot exhaust the BFS budget.
        p2_deadline = deadline if p2_only else min(deadline, start + graph_limit / 3)
        starts = [iter(group) for group in order_graph.groups]
        rng = Random(seed)
        random_left = orders
        while unknown and monotonic() < p2_deadline:
            choices = []
            advanced = False
            for group, candidates in zip(order_graph.groups, starts):
                owner = next((c for c in candidates if owner_pending[c]), None)
                choices.append(order_graph.bfs(owner, group) if owner is not None else group)
                advanced |= owner is not None
            if advanced:
                prove_by_order(order_graph.ranks(choices))
            if random_left and unknown and monotonic() < p2_deadline:
                random_left -= 1
                choices = []
                for group in order_graph.groups:
                    order = list(group)
                    rng.shuffle(order)
                    choices.append(order)
                prove_by_order(order_graph.ranks(choices))
            if not advanced and not random_left:
                break

    if unknown and not p2_only and monotonic() < deadline:
        model, variables = build_model(reachable, acyclic="scc", reach=True)

        def query(literals, limit):
            nonlocal cp_calls
            remaining = deadline - monotonic()
            if remaining <= 0:
                return None
            model.AddBoolOr(literals)
            try:
                cp_calls += 1
                return solve(model, min(limit, remaining), workers=workers, seed=seed)
            finally:
                del model.Proto().constraints[-1]

        def accept(result):
            nonlocal p3_live, validated
            if result.status not in HAS_SOLUTION:
                raise RuntimeError(f"Unexpected feasibility result: {result.status}")
            legal, rooted, _ = check_extraction(reachable, result.selected)
            newly = rooted & unknown
            if not legal or rooted != result.selected or not newly:
                raise AssertionError("Invalid or non-covering CP-SAT witness")
            validated += 1
            p3_live += len(newly)
            remove(newly)
            live.update(newly)
            if unknown and monotonic() < deadline:
                prove_by_order(order_graph.from_witness(rooted))

        while unknown and monotonic() < deadline:
            result = query([variables.x[n] for n in sorted(unknown)], cp_batch_limit)
            if result is None:
                break
            if result.status == "INFEASIBLE":
                rcd_context.update(unknown)
                unknown.clear()
                break
            if result.status == "UNKNOWN":
                for label in sorted(unknown):
                    if label not in unknown:
                        continue
                    result = query([variables.x[label]], cp_node_limit)
                    if result is None:
                        break
                    if result.status == "INFEASIBLE":
                        rcd_context.add(label)
                        remove({label})
                    elif result.status != "UNKNOWN":
                        accept(result)
                break
            accept(result)

    lb = cycle_stats(graph.restrict(live))
    ub = cycle_stats(graph.restrict(live | unknown)) if unknown else lb
    elapsed = monotonic() - start
    audited = sample.verify(order_graph)
    return Classification(live, rcd_unreach, rcd_context, unknown, p2_live, p3_live,
                          cp_calls, validated, audited, elapsed, lb, ub)
