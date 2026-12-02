import itertools
import unittest

from experiments.cases import build, named_cases, pairs, random_case
from src.egraph import EGraph, ENode, cyclic_components
from src.exhaustive_oracle import extractions, minimal_hyperpaths
from src.hypergraph import BHypergraph
from src.semantic_pruning import prune_local, prune_root


class Semantics(unittest.TestCase):
    def verify(self, graph):
        g1 = prune_local(graph)
        g2 = prune_root(g1)
        sols = extractions(graph)
        self.assertEqual(sols, extractions(g1))
        self.assertEqual(sols, extractions(g2))
        self.assertEqual(set(g2.nodes), set().union(*sols))
        local = {n for c in graph.classes for sol in extractions(graph, c) for n in sol}
        self.assertEqual(set(g1.nodes), local)
        return g1, g2

    def test_named_cases(self):
        for name, graph in named_cases().items():
            with self.subTest(name=name):
                g1, g2 = self.verify(graph)
                if name in ("LD cycle", "AND dependency"):
                    self.assertEqual(set(graph.nodes) - set(g1.nodes), {"f"})
                if name == "RCD cycle":
                    self.assertEqual(set(g1.nodes) - set(g2.nodes), {"f"})
                if name == "Shared diamond":
                    self.assertEqual(extractions(g2), {frozenset(("r","u","v",x)) for x in ("x","y")})

    def test_hyperpath_bijection(self):
        for name, graph in named_cases().items():
            if len(graph.nodes) <= 9:
                self.assertEqual(minimal_hyperpaths(graph), extractions(graph), name)

    def test_parallel_labels_repeated_arguments_and_source(self):
        graph = EGraph(("s", "R"), [ENode("x", "s", "x", ()), ENode("y", "s", "y", ()),
                       ENode("f", "R", "f", ("s", "s")), ENode("g", "R", "g", ("s",)),
                       ENode("self", "R", "z", ("R",))], "R")
        hyper = BHypergraph(graph)
        self.assertEqual(hyper.direct_self, {"self"})
        self.assertEqual(hyper.arcs[2].tail, ("s",))
        self.assertEqual(len(hyper.vertices), 3)
        self.assertEqual(minimal_hyperpaths(graph), extractions(graph))
        _, final = self.verify(graph)
        self.assertEqual(final.nodes["f"].children, ("s","s"))
        self.assertEqual(len(extractions(final)), 4)

    def test_unreachable_and_unproductive(self):
        graph = build({"R": [("r", ()), ("bad", "Z")], "Z": [], "U": [("u", ())]})
        local, final = self.verify(graph)
        self.assertEqual(set(local.nodes), {"r", "u"})
        self.assertEqual(set(final.nodes), {"r"})
        empty = build({"R": [("r", "X")], "X": [("x", "R")], "Y": [("y", ())]})
        self.assertFalse(self.verify(empty)[1].nodes)

    def test_lossy_order_can_exclude_unique_optimum(self):
        graph = named_cases()["Residual cycle"]
        costs = dict(r=0, a=0, g=0, b=1, f=1)
        solutions = extractions(graph)
        rank = dict(R=0, A=1, B=2)
        kept = {n.label for n in graph.nodes.values()
                if all(rank[n.owner] < rank[c] for c in n.children)}
        restricted = extractions(graph.restrict(kept))
        def cost(sol):
            return sum(costs[n] for n in sol)
        self.assertEqual({s for s in solutions if cost(s) == 0}, {frozenset(("r", "a", "g"))})
        self.assertEqual(min(map(cost, restricted)), 1)

    def test_shared_edge_support(self):
        # Removing a self-dependent alternative keeps its other edge R -> A.
        graph = build({"R": [("ok", "A"), ("bad", "RA")], "A": [("a", ())]})
        g1, _ = self.verify(graph)
        self.assertEqual(g1.dependencies()["R"], {"A"})

    def test_independent_regions_and_order_cover(self):
        for k in range(1, 5):
            graph = pairs(k)
            solutions = extractions(graph)
            self.assertEqual(len(solutions), 3**k)
            self.assertEqual(len(cyclic_components(prune_root(prune_local(graph)))), k)
            # Project each solution to the total order orientations it permits.
            orientations = set(itertools.product("fg", repeat=k))
            mandatory, covered = set(), set()
            for sol in solutions:
                allowed = {o for o in orientations if all(
                    (f"f{i}" not in sol or bit == "f") and
                    (f"g{i}" not in sol or bit == "g") for i, bit in enumerate(o))}
                self.assertTrue(allowed)
                covered.update(allowed)
                if len(allowed) == 1:
                    mandatory.update(allowed)
            self.assertEqual(mandatory, orientations)
            self.assertEqual(len(covered), 2**k)

    def test_random(self):
        for seed in range(128):
            with self.subTest(seed=seed):
                graph = random_case(seed)
                self.verify(graph)
                if len(graph.nodes) <= 8:
                    self.assertEqual(minimal_hyperpaths(graph), extractions(graph))


if __name__ == "__main__":
    unittest.main()
