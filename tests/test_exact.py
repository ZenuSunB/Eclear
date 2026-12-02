from itertools import combinations
import unittest

from experiments.cases import FAMILIES, build, named_cases, random_case_v2
from experiments.extraction_study import normalize_report
from src.cycle_break import dfs_cycle_break
from src.egraph import EGraph, cyclic_components
from src.exact_extract import build_model, check_extraction, solve
from src.exhaustive_oracle import extractions_dfs
from src.semantic_pruning import prune_local_scc, prune_root
from src.witness_search import witness_search


def fixtures():
    yield from named_cases().items()
    for make, params in FAMILIES:
        for param in params:
            yield (make.__name__, param), make(param)
    for seed in range(20):
        yield ("random", seed), random_case_v2(seed)


class ExactExtraction(unittest.TestCase):
    def test_integer_comparisons_ignore_solver_objective_roundoff(self):
        row = dict(subset="S-solve", e0_status="OPTIMAL", e0_obj=136,
                   b_status="OPTIMAL", b_obj=136.00000000000094,
                   b_cost=136, b_cost_mismatch=1, gap=6.9e-15)
        normalized = normalize_report(row)
        self.assertEqual(normalized["b_cost_mismatch"], 0)
        self.assertEqual(normalized["gap"], 0)
        self.assertEqual(row["b_cost_mismatch"], 1)

    def test_checker_matches_exhaustive_oracle(self):
        shared = build({"R": [("r", ("A", "A"))], "A": [("a", ())],
                        "U": [("u", ("U",)), ("w", ())]})
        shared = EGraph(shared.classes, shared.nodes.values(), shared.root,
                        costs={"r": 3, "a": 2, "u": 7, "w": 8})
        graphs = [(name, graph) for name, graph in fixtures() if len(graph.nodes) <= 10]
        for name, graph in graphs + [("shared argument, off-root cycle", shared)]:
            solutions = extractions_dfs(graph)
            observed = set()
            for size in range(len(graph.nodes) + 1):
                for candidate in combinations(graph.nodes, size):
                    legal, selected, cost = check_extraction(graph, candidate)
                    if legal:
                        self.assertIn(selected, solutions, (name, candidate))
                        self.assertEqual(cost, sum(1 if graph.costs is None else graph.costs[n]
                                                   for n in selected))
                        observed.add(selected)
            self.assertEqual(observed, solutions, name)
        self.assertEqual(check_extraction(shared, {"r", "a", "u", "w"}),
                         (True, frozenset({"r", "a"}), 5))
        self.assertFalse(check_extraction(shared, {"r", "a", "missing"})[0])

    def test_witness_matches_root_pruning(self):
        for name, graph in fixtures():
            with self.subTest(name=name):
                local = prune_local_scc(graph)
                expected = prune_root(local)
                result = witness_search(local, iter_limit=10, graph_limit=60)
                self.assertTrue(result.exact)
                self.assertEqual(result.live, expected.nodes.keys())
                self.assertEqual(result.rcd_context | result.rcd_unreach,
                                 local.nodes.keys() - expected.nodes.keys())
                self.assertFalse(result.rcd_context & result.rcd_unreach)

    def test_dfs_cycle_break_is_acyclic(self):
        for name, graph in fixtures():
            with self.subTest(name=name):
                baseline = dfs_cycle_break(graph)
                self.assertFalse(cyclic_components(baseline))
                self.assertLessEqual(extractions_dfs(baseline), extractions_dfs(graph))
        # Both labels support the same back edge through different child slots.
        graph = build({"R": [("r", ("A",))], "A": [("a", ("B",))],
                       "B": [("b", ("A",)), ("b2", ("X", "A")), ("leaf", ())],
                       "X": [("x", ())], "U": [("u", ("U",))]})
        self.assertEqual(graph.nodes.keys() - dfs_cycle_break(graph).nodes.keys(),
                         {"b", "b2", "u"})

    def test_dfs_cycle_break_loses_a_residual_cycle_solution(self):
        graph = named_cases()["Residual cycle"]
        self.assertLess(extractions_dfs(dfs_cycle_break(graph)), extractions_dfs(graph))

    def test_none_rejects_cyclic_projection(self):
        graph = named_cases()["Residual cycle"]
        with self.assertRaises(ValueError):
            build_model(graph, acyclic="none")

    def test_order_counts_slots_and_forbids_self_loop(self):
        graph = build({"R": [("r", ("A", "B"))], "A": [("a", ()), ("f", ("B", "B"))],
                       "B": [("b", ()), ("g", ("A",))], "S": [("self", ("S",))]})
        model, counts = build_model(graph, acyclic="scc", cover={"self"})
        self.assertEqual((counts.n_bool, counts.n_order_vars, counts.n_acyc), (10, 3, 4))
        self.assertEqual(counts.n_constraints, len(model.Proto().constraints))
        self.assertEqual(solve(model, 10).status, "INFEASIBLE")
