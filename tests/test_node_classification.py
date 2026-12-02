from collections import Counter
import unittest

from experiments.cases import and_width, build, rcd_ring
from src.egraph import EGraph, ENode
from src.eqsat import PROGRAMS, saturate
from src.node_classification import ld_origin, rcd_unreachable, unreachable_nodes
from src.semantic_pruning import prune_local, prune_root


class NodeClassification(unittest.TestCase):
    def test_g02_forced_division(self):
        for rules in ("base", "base+comm"):
            graph = saturate(PROGRAMS["G02"], rules).graph
            self.assertEqual(ld_origin(graph, prune_local(graph)), (0, 1, 0, "div:1"))

    def test_g05_self_and_unreachable_constants(self):
        for rules, count in (("base", 1), ("base+comm", 2)):
            graph = saturate(PROGRAMS["G05"], rules).graph
            local = prune_local(graph)
            final = prune_root(local)
            self.assertEqual(ld_origin(graph, local), (2*count, 0, 0, f"add:{count};mul:{count}"))
            removed = local.nodes.keys() - final.nodes.keys()
            self.assertEqual({local.nodes[n].operator for n in removed}, {"1", "0"})
            self.assertEqual(rcd_unreachable(local, final), len(removed))
            self.assertEqual(unreachable_nodes(local), 2)

    def test_boolean_double_negation(self):
        graph = EGraph(("X", "N"), [ENode("x", "X", "x", ()), ENode("outer", "X", "not", ("N",)),
                                    ENode("inner", "N", "not", ("X",))], "X")
        local = prune_local(graph)
        self.assertEqual(graph.nodes.keys() - local.nodes.keys(), {"outer"})
        self.assertEqual(ld_origin(graph, local), (0, 1, 0, "not:1"))
        with self.assertRaisesRegex(AssertionError, "forced pair retained"):
            ld_origin(graph, graph)

    def test_and_width_has_a_forced_return(self):
        graph = and_width(2)
        self.assertEqual([n.children for n in graph.by_owner["B2"]], [("A",)])
        self.assertEqual(ld_origin(graph, prune_local(graph)), (0, 1, 0, "f:1"))

    def test_and_with_longer_return_is_other(self):
        graph = build({"R": [("r", ("A", "B1", "B2"))],
                       "A": [("a", ()), ("f", ("B1", "B2"))],
                       "B1": [("b", ()), ("g1", ("A",))],
                       "B2": [("g2", ("C",))], "C": [("h", ("A",))]})
        self.assertEqual(ld_origin(graph, prune_local(graph)), (0, 0, 1, "f:1"))

    def test_rcd_ring_is_reachable(self):
        local = prune_local(rcd_ring(3))
        final = prune_root(local)
        self.assertEqual(local.nodes.keys() - final.nodes.keys(), {"f3"})
        self.assertEqual(rcd_unreachable(local, final), 0)
        self.assertEqual(unreachable_nodes(local), 0)

    def test_self_priority_empty_child_and_top_three(self):
        # u qualifies for both structural causes. Empty Z cannot witness a forced pair.
        graph = build({"A": [("a", ()), ("u", ("A", "N")), ("c", ("Z",)),
                             ("b", ("A",)), ("d", ("Z",))],
                       "N": [("n", ("A",))], "Z": []}, root="A")
        counts = Counter()
        origins = ld_origin(graph, prune_local(graph), operator_counts=counts)
        self.assertEqual(origins, (2, 0, 2, "b:1;c:1;d:1"))
        self.assertEqual(counts, {"b": 1, "c": 1, "d": 1, "u": 1})
