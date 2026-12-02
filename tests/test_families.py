import json
import unittest

from experiments.cases import FAMILIES, pairs, random_case_v2, tcf_ring
from experiments.cover import certificate
from src.egraph import cyclic_components
from src.exhaustive_oracle import extractions_dfs
from src.semantic_pruning import prune_local, prune_root


class Families(unittest.TestCase):
    def test_closed_forms(self):
        for make, params in FAMILIES:
            for n in params:
                with self.subTest(family=make.__name__, param=n):
                    expected = {
                        "ld_ring": ({"f1"}, set(), 1, (1, 0, 0)),
                        "rcd_ring": (set(), {f"f{n}"}, n, (1, 1, 0)),
                        "tcf_ring": (set(), set(), 2**n-1, (1, 1, 1)),
                        "pairs": (set(), set(), 3**n, (n, n, n)),
                        "and_width": ({"f"}, set(), 2**(n-1), (1, 0, 0)),
                        "dag_ladder": (set(), set(), 2**(n+1), (0, 0, 0)),
                        "mixed": ({"Lf1"}, {f"Qf{n}"}, n*(2**n-1), (3, 2, 1)),
                    }[make.__name__]
                    g = make(n)
                    local = prune_local(g)
                    final = prune_root(local)
                    observed = (g.nodes.keys() - local.nodes.keys(), local.nodes.keys() - final.nodes.keys(),
                                len(extractions_dfs(g)), tuple(len(cyclic_components(stage))
                                                             for stage in (g, local, final)))
                    self.assertEqual(observed, expected)

    def test_certificates(self):
        for family, make, params in (("tcf_ring", tcf_ring, range(2, 7)), ("pairs", pairs, range(1, 5))):
            for n in params:
                row = certificate(family, n)
                expected = n if family == "tcf_ring" else 2**n
                self.assertEqual((row["lower_size"], row["upper_size"]), (expected, expected))
                graph = make(n)
                solutions = extractions_dfs(graph)
                seen = set()
                for order in json.loads(row["upper_orders"]):
                    self.assertEqual(set(order), set(graph.classes))
                    self.assertEqual(len(order), len(graph.classes))
                    allowed = {node.label for node in graph.nodes.values()
                               if all(order.index(node.owner) < order.index(b) for b in node.children)}
                    seen.update(s for s in solutions if s <= allowed)
                self.assertEqual(seen, solutions)
                lower = [frozenset(s) for s in json.loads(row["lower_solutions"])]
                self.assertTrue(set(lower) <= solutions)
                for i, s in enumerate(lower):
                    for t in lower[:i]:
                        self.assertTrue(cyclic_components(graph.restrict(s | t)))

    def test_seed_range(self):
        for seed in range(1000):
            graph = random_case_v2(seed)
            self.assertTrue(2 <= len(graph.classes) <= 8)
            self.assertEqual(graph.root, graph.classes[0])
            self.assertTrue(all(1 <= len(nodes) <= 3 for nodes in graph.by_owner.values()))
            self.assertTrue(all(len(n.children) <= 2 for n in graph.nodes.values()))
