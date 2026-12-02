"""Reproduce the exact root-context follow-up for the XEG Tensat nasrnn graph."""
import hashlib
from importlib.metadata import version
from time import monotonic

from experiments import benchmarks
from experiments.extraction_study import record_classification
from experiments.run_experiments import ROOT, write_csv
from experiments.study_fragments import read_rows
from src.contracted_support import exact_contracted_support
from src.semantic_pruning import prune_local_scc
from src.witness_fast import Classification, cycle_stats
from src.witness_search import projection_reachable


FAMILY = "tensat"
NAME = "nasrnn.rename.json"
INPUT_SHA256 = "81e114ac73d438e8e95fa2b9355dd3d4a8794b03b85c1686229d7aa7b4ce34be"
SOLVER, ORDERS, SEED = "cadical195", 256, 0


def main():
    path = benchmarks.DATASET / FAMILY / NAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != INPUT_SHA256:
        raise ValueError(f"Expected the pinned XEG input at {path}")
    rows = read_rows(ROOT / "experiments/extraction.csv")
    row, = (item for item in rows if (item["family"], item["name"]) == (FAMILY, NAME))
    if row["subset"] != "S-all":
        raise ValueError("Unexpected extraction subset for nasrnn")
    graph = benchmarks.load_graph(path)
    print(f"Computing exact local support for {FAMILY}/{NAME}", flush=True)
    local = prune_local_scc(graph)
    if (len(graph.nodes), len(graph.nodes) - len(local.nodes), cycle_stats(local)[1]) != (
            int(row["nodes"]), int(row["ld"]), int(row["cyc_classes_after_ld"])):
        raise ValueError("Local support does not match the benchmark census")

    start = monotonic()
    sampled, live, queries = exact_contracted_support(
        local, orders=ORDERS, seed=SEED, solver_name=SOLVER)
    seconds = monotonic() - start
    reached = projection_reachable(local)
    unreachable = {label for label, node in local.nodes.items() if node.owner not in reached}
    contextual = local.nodes.keys() - live - unreachable
    if live & unreachable or not sampled <= live:
        raise AssertionError("Inconsistent root-support partition")
    residual = cycle_stats(local.restrict(live))
    result = Classification(live=live, rcd_unreach=unreachable, rcd_context=contextual,
                            unknown=set(), p2_live=len(sampled), p3_live=len(live - sampled),
                            cp_calls=0, validated=queries - 1, audited=0, wall_s=seconds,
                            res_lb=residual, res_ub=residual)
    # The follow-up records root support only. No optimization was run on this graph.
    for field in row:
        if field.startswith("w_"):
            row[field] = ""
    record_classification(row, result, do_solve=False, deleted=set())
    row.update(f_round="3", f_inherit="contracted-sat")
    evidence = dict(
        family=FAMILY, name=NAME, input_sha256=INPUT_SHA256,
        solver=SOLVER, python_sat_version=version("python-sat"), seed=SEED,
        sampled_orders=ORDERS, sat_queries=queries, post_ld=len(local.nodes),
        sampled_live=len(sampled), root_live=len(live), rcd_unreachable=len(unreachable),
        rcd_context=len(contextual), residual_classes=residual[1],
        live_labels_sha256=hashlib.sha256("\n".join(sorted(live)).encode()).hexdigest(),
        root_classification_s=f"{seconds:.6f}",
    )
    write_csv("provenance/nasrnn-root-support.csv", [evidence], evidence.keys())
    write_csv("extraction.csv", rows, rows[0].keys())
    print(f"{len(live):,} root-live e-nodes, {len(contextual) + len(unreachable):,} "
          f"root-context-dead e-nodes, {residual[1]:,} residual cyclic classes", flush=True)


if __name__ == "__main__":
    main()
