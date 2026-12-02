import unittest

from experiments.cases import FAMILIES, named_cases, random_case_v2
from src.semantic_pruning import prune_local_scc, prune_root
from src.witness_fast import classify_root_live


class FastWitness(unittest.TestCase):
    def test_root_support_and_explicit_witnesses(self):
        cases = list(named_cases().items())
        cases += [(f"{make.__name__}-{n}", make(n)) for make, params in FAMILIES for n in params]
        cases += [(f"random-{seed}", random_case_v2(seed)) for seed in range(20)]
        for name, graph in cases:
            with self.subTest(name=name):
                local = prune_local_scc(graph)
                expected = prune_root(local)
                f = classify_root_live(local, audit_samples=None)
                self.assertTrue(f.exact)
                self.assertEqual(f.live, expected.nodes.keys())
                self.assertEqual(f.rcd_context | f.rcd_unreach, local.nodes.keys() - f.live)
                self.assertEqual(f.audited, f.p2_live)
                self.assertEqual(f.p2_live + f.p3_live, len(f.live))

    def test_motivating_envelopes(self):
        cases = named_cases()
        for name, expected in (("LD cycle", (0, 0, 0)), ("RCD cycle", (0, 0, 0)),
                               ("Residual cycle", (1, 2, 2))):
            with self.subTest(name=name):
                local = prune_local_scc(cases[name])
                exact = classify_root_live(local)
                partial = classify_root_live(local, orders=0, p2_only=True)
                self.assertEqual(exact.res_lb, expected)
                self.assertEqual(exact.res_ub, expected)
                self.assertLessEqual(partial.live, exact.live)
                self.assertLessEqual(exact.live, partial.live | partial.unknown)
                for lower, truth, upper in zip(partial.res_lb[1:], expected[1:], partial.res_ub[1:]):
                    self.assertLessEqual(lower, truth)
                    self.assertLessEqual(truth, upper)
                self.assertEqual(partial.cp_calls, 0)

    def test_cp_infeasibility_proves_contextual_dead_node(self):
        f = classify_root_live(prune_local_scc(named_cases()["RCD cycle"]), orders=0)
        self.assertEqual(f.rcd_context, {"f"})
        self.assertGreaterEqual(f.cp_calls, 1)
