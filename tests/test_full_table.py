import unittest

from experiments.cases import named_cases
from experiments.extraction_study import record_classification
from experiments.full_table import format_residual, full_row, short_name
from experiments.study_fragments import cycle_figure_row
from src.semantic_pruning import prune_local_scc
from src.witness_fast import classify_root_live


class FullTable(unittest.TestCase):
    def test_inexact_residual_counts_display_only_the_upper_bound(self):
        self.assertEqual(format_residual(996, 1068), r"$\leq$1{,}068")
        self.assertEqual(format_residual(0, 0), "0")

    def test_cycle_plot_combines_certified_and_possible_residual_classes(self):
        rows = [dict(cyc_classes_raw="12", cyc_classes_after_ld="9",
                     res_lb_classes="2", res_ub_classes="4")]
        self.assertEqual(cycle_figure_row("tensat", rows),
                         ("tensat", "Tensat", "25.000000", "41.666666", "33.333334"))

    def test_witness_only_result_can_be_exact(self):
        local = prune_local_scc(named_cases()["Residual cycle"])
        result = classify_root_live(local, p2_only=True)
        self.assertTrue(result.exact)
        row = {}
        record_classification(row, result, do_solve=False, deleted=set())
        self.assertEqual(row["f_exact"], 1)
        self.assertEqual(row["f_unknown"], 0)

    def test_short_names(self):
        cases = [
            ("boolE", "mul16_map", "mul16map"),
            ("esyn", "C432", "C432"),
            ("morphic", "mem_ctrl", "mem_ctrl"),
            ("tensat", "resnet50", "resnet50"),
            ("impress", "large_mul2048", "mul2048"),
            ("flexc", "03d369d0-bb23-477a-8ea1-a452efc850fe", "flexc_03"),
            ("rover", "box_filter_3iteration_egraph", "box3r"),
            ("rover", "fir_8_tap_6iteration_egraph", "fir8t6r"),
            ("rover", "mcm_3_7_21_original_8iteration_egraph", "mcm378r"),
            ("diospyros", "vector_matrix_multiply_2x2_2x2_explicit_get_root_26", "vmm22r26"),
            ("maxsat", "johnson8-4-4.clq", "johnson8"),
        ]
        for family, name, expected in cases:
            with self.subTest(family=family, name=name):
                self.assertEqual(short_name(family, name + ".rename.json"), expected)
        with self.assertRaises(ValueError):
            short_name("rover", "new_fixture.rename.json")

    def test_acyclic_after_and_rcd_sources(self):
        benchmark = dict(family="esyn", name="i7.rename.json", classes="10", nodes="20", ld="1",
                         rcd="4", levelizable="0", rcd_unreachable_lb="3",
                         cyc_classes_raw="6", cyc_classes_after_ld="5")
        fast = dict(f_live="5", f_exact="0", f_rcd_unreach="1", f_rcd_context="1",
                    res_lb_classes="0", res_ub_classes="0")
        cases = [
            (dict(cyc_classes_raw="0", cyc_classes_after_ld="0", levelizable="1"),
             fast, ("na", 4, 1, 0, 0, 1)),
            (dict(cyc_classes_after_ld="0", levelizable="1"),
             fast, ("yes", 4, 1, 0, 0, 1)),
            ({}, fast, ("yes", 3, 0, 0, 0, 1)),
            ({}, dict(fast, f_exact="1", res_lb_classes="2", res_ub_classes="2"),
             ("no", 2, 1, 2, 2, 1)),
            ({}, dict(fast, res_lb_classes="2", res_ub_classes="4"),
             ("no", 3, 0, 2, 4, 0)),
            ({}, dict(fast, res_ub_classes="4", f_rcd_context="4"),
             ("unknown", 5, 0, 0, 4, 0)),
            ({}, {}, ("unknown", 3, 0, 0, 5, 0)),
        ]
        for updates, extraction, expected in cases:
            with self.subTest(updates=updates, extraction=extraction):
                row = full_row(dict(benchmark, **updates), extraction)
                self.assertEqual(tuple(row[k] for k in ("acyclic_after", "rcd", "rcd_exact",
                                                        "res_lb", "res_ub", "res_exact")), expected)
                self.assertEqual(row["kept"], 20 - 1 - row["rcd"])
