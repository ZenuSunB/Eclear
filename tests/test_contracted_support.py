import unittest

from experiments.cases import named_cases, random_case_v2
from src.contracted_support import exact_contracted_support
from src.egraph import EGraph, ENode
from src.semantic_pruning import prune_local_scc, prune_root


class ContractedSupport(unittest.TestCase):
    def test_original_node_labels_match_exact_root_pruning(self):
        cases = list(named_cases().values()) + [random_case_v2(seed) for seed in range(20)]
        for i, graph in enumerate(cases):
            with self.subTest(case=i):
                local = prune_local_scc(graph)
                sampled, live, _ = exact_contracted_support(local, orders=2)
                self.assertLessEqual(sampled, live)
                self.assertEqual(live, prune_root(local).nodes.keys())

    def test_identical_frontiers_preserve_distinct_forced_children(self):
        graph = EGraph(("R", "A", "B", "C"), [
            ENode("r_a", "R", "f", ("A",)),
            ENode("r_b", "R", "g", ("B",)),
            ENode("a", "A", "h", ("C",)),
            ENode("b", "B", "i", ("C",)),
            ENode("c", "C", "constant", ()),
        ], "R")
        _, support, _ = exact_contracted_support(graph, orders=0)
        self.assertEqual(support, graph.nodes.keys())
