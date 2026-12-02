import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from experiments.benchmarks import DATASET, inputs, load_graph, probe
from experiments.cases import build, named_cases, random_case_v2
from src.egraph import cyclic_components
from src.exhaustive_oracle import extractions, extractions_dfs
from src.semantic_pruning import prune_local, prune_local_scc


class IndependentOracles(unittest.TestCase):
    def test_all_roots_and_empty_classes(self):
        graphs = list(named_cases().values())
        graphs.extend(random_case_v2(n) for n in range(40))
        graphs.append(build({"R": [("r", ("X", "X")), ("bad", ("U",))], "U": [],
                             "X": [("x", ()), ("y", ())], "Z": []}))
        for graph in graphs:
            for c in graph.classes:
                self.assertEqual(extractions(graph, c), extractions_dfs(graph, c))
            self.assertEqual(prune_local(graph).nodes, prune_local_scc(graph).nodes)

    def test_serialized_roots_slots_and_cyclic_lower_bound(self):
        records = {
            "a": {"eclass": "A", "op": "x", "children": [], "cost": 0},
            "f": {"eclass": "A", "op": "f", "children": ["b", "b"], "cost": 1},
            "b": {"eclass": "B", "op": "y", "children": [], "cost": 0},
            "g": {"eclass": "B", "op": "g", "children": ["a"], "cost": 1},
            "u": {"eclass": "U", "op": "z", "children": [], "cost": 0},
            "v": {"eclass": "V", "op": "v", "children": ["v"], "cost": 1},
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "probe.json"
            path.write_text(json.dumps(dict(nodes=records, root_eclasses=["B", "A", "B"])))
            graph = load_graph(path)
            self.assertEqual(graph.nodes[graph.root].children, ("B", "A"))
            self.assertEqual(graph.nodes["f"].children, ("B", "B"))
            row = {}
            probe(path, row, lambda r: None)
            self.assertEqual([row[k] for k in ("classes", "nodes", "slots", "self_loop_nodes",
                             "unproductive_nodes", "ld", "scc_after_ld", "levelizable",
                             "rcd_unreachable_lb", "crosscheck")], [5, 7, 6, 1, 1, 1, 1, 0, 1, "pass"])
            self.assertNotIn("rcd", row)
            path.write_text(json.dumps(dict(nodes={"a": records["a"], "u": records["u"]},
                                            root_eclasses=["A", "A"])))
            self.assertEqual(load_graph(path).root, "A")
            row = {}
            probe(path, row, lambda r: None)
            self.assertEqual([row[k] for k in ("levelizable", "residual_scc", "rcd", "root_live")],
                             [1, 0, 1, 1])

    @unittest.skipUnless(DATASET.is_dir(), "XEG benchmark directory unavailable")
    def test_three_smallest_cyclic_inputs(self):
        count = 0
        for path in inputs():
            graph = load_graph(path)
            if cyclic_components(graph):
                with self.subTest(path=path):
                    self.assertEqual(prune_local(graph).nodes, prune_local_scc(graph).nodes)
                count += 1
                if count == 3:
                    break
        self.assertEqual(count, 3)
