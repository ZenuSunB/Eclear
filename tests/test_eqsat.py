from fractions import Fraction
import unittest

from src.egraph import cyclic_components
from src.eqsat import PROGRAMS, Engine, parse, saturate
from src.exhaustive_oracle import extractions_dfs
from src.semantic_pruning import prune_local, prune_root


class EqualitySaturation(unittest.TestCase):
    def test_fixture_expectations(self):
        for code in ("G02", "G03", "G04", "G05", "G06", "G07"):
            for rules in ("base", "base+comm"):
                with self.subTest(code=code, rules=rules):
                    run = saturate(PROGRAMS[code], rules)
                    graph = run.graph
                    local = prune_local(graph)
                    final = prune_root(local)
                    ld = graph.nodes.keys() - local.nodes.keys()
                    rcd = local.nodes.keys() - final.nodes.keys()

                    def matching(op, representative):
                        return {n.label for n in graph.nodes.values() if n.operator == op
                                and run.representatives[n.owner] == representative}

                    if code in ("G02", "G06", "G07"):
                        self.assertEqual(len(ld), 1)
                        self.assertEqual(ld, matching("div" if code == "G02" else "neg", "y"))
                    elif code == "G03":
                        self.assertFalse(ld)
                        division = matching("div", "2")
                        self.assertEqual(len(division), 1)
                        self.assertTrue(division <= rcd)
                    elif code == "G04":
                        self.assertFalse(ld | rcd)
                        groups = cyclic_components(final)
                        self.assertEqual(len(groups), 1)
                        self.assertEqual({run.representatives[c] for c in groups[0]}, {"2", "6"})
                        self.assertEqual(len(extractions_dfs(graph)), 3 if rules == "base" else 4)
                    else:
                        direct = {n.label for n in graph.nodes.values() if n.owner in n.children}
                        self.assertEqual(ld, direct)
                        self.assertEqual(len(ld), 2 if rules == "base" else 4)

    def test_g05_ordered_self_dependencies(self):
        base = {("mul", "y", "1"), ("add", "y", "0")}
        commuted = {("mul", "1", "y"), ("add", "0", "y")}
        for rules, expected in (("base", base), ("base+comm", base | commuted)):
            with self.subTest(rules=rules):
                run = saturate(PROGRAMS["G05"], rules)
                graph = run.graph
                dead = graph.nodes.keys() - prune_local(graph).nodes.keys()
                self.assertEqual(len(dead), len(expected))
                observed = set()
                for label in dead:
                    node = graph.nodes[label]
                    self.assertEqual(run.representatives[node.owner], "y")
                    self.assertIn(node.owner, node.children)
                    observed.add((node.operator, *(run.representatives[c] for c in node.children)))
                self.assertEqual(observed, expected)

    def test_parser_and_exact_folding(self):
        self.assertEqual(parse("out(2/-3, a)"),
                         (("div", ("num", Fraction(2)), ("neg", ("num", Fraction(3)))), ("var", "a")))
        for program in ("y-3", "foo(y)", "2**3", "out()", "out(out(y), z)"):
            with self.assertRaises(ValueError):
                parse(program)
        run = saturate("2/-3")
        self.assertEqual(run.representatives[run.graph.root], "-2/3")
        for program in ("1/0", "(y*0)/0", "(y/0)*0"):
            graph = saturate(program).graph
            self.assertEqual(len(graph.by_owner[graph.root]), 1)
            self.assertIn(graph.by_owner[graph.root][0].operator, ("div", "mul"))

    def test_congruence_and_limits(self):
        engine = Engine()
        a, b = (engine.insert(parse(x)[0]) for x in ("a", "b"))
        exprs = [engine.insert(parse(x)[0]) for x in ("-(-a)", "-(-b)")]
        engine.union(a, b)
        engine.rebuild()
        self.assertEqual(engine.find(exprs[0]), engine.find(exprs[1]))
        run = saturate("x*y", "base+comm", node_limit=4)
        self.assertTrue(run.node_limit_hit)
        self.assertFalse(run.saturated)
        self.assertLessEqual(len(run.graph.nodes), 4)
        self.assertFalse(saturate("x*1", max_rounds=1).saturated)

    def test_all_programs_deterministic_and_saturated(self):
        for program in PROGRAMS.values():
            for rules in ("base", "base+comm"):
                a, b = (saturate(program, rules) for _ in range(2))
                self.assertTrue(a.saturated)
                self.assertFalse(a.node_limit_hit)
                self.assertEqual(a.graph.classes, b.graph.classes)
                self.assertEqual(list(a.graph.nodes.values()), list(b.graph.nodes.values()))
                self.assertEqual(a.representatives, b.representatives)
                self.assertEqual(set(a.representatives), set(a.graph.classes))
