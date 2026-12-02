"""Revisit unresolved root-context classifications with larger search budgets."""
from concurrent.futures import ProcessPoolExecutor

from experiments import benchmarks
from experiments.extraction_study import WORKERS, read_benchmarks, record_classification
from experiments.run_experiments import ROOT, write_csv
from experiments.study_fragments import read_rows
from src.cycle_break import dfs_cycle_break
from src.semantic_pruning import prune_local_scc
from src.witness_fast import classify_root_live


def graph_key(row):
    return row["family"], row["name"]


def refine(row):
    family, filename = graph_key(row)
    graph = benchmarks.load_graph(benchmarks.DATASET / family / filename)
    local = prune_local_scc(graph)
    if len(graph.nodes) != int(row["nodes"]) or len(graph.nodes) - len(local.nodes) != int(row["ld"]):
        raise ValueError(f"Input or local-dead count changed for {family}/{filename}")
    lower, upper = (int(row[key]) for key in ("res_lb_classes", "res_ub_classes"))
    result = classify_root_live(local, orders=256, cp_batch_limit=300, cp_node_limit=60,
                                graph_limit=3600 if lower < upper else 1800)
    classified_dead = len(result.rcd_unreach) + len(result.rcd_context)
    previous_dead = int(row["f_rcd_unreach"]) + int(row["f_rcd_context"])
    accepted = (len(result.live) >= int(row["f_live"]) and classified_dead >= previous_dead
                and lower <= result.res_lb[1] <= result.res_ub[1] <= upper)
    if accepted:
        do_solve = row["subset"] == "S-solve"
        deleted = graph.nodes.keys() - dfs_cycle_break(graph).nodes.keys() if do_solve else set()
        record_classification(row, result, do_solve=do_solve, deleted=deleted)
        row.update(f_exact=int(result.exact), f_round="2", f_inherit="count")
    print(f"{family}/{filename}: {'accepted' if accepted else 'retained initial result'}, "
          f"{len(result.unknown)} unresolved e-nodes, "
          f"{result.res_lb[1]}–{result.res_ub[1]} cyclic classes", flush=True)
    return row


def main():
    census = {graph_key(row) for row in read_benchmarks()}
    rows = read_rows(ROOT / "experiments/extraction_round1.csv")
    if len(rows) != len(census) or {graph_key(row) for row in rows} != census:
        raise ValueError("Initial classification CSV does not match the benchmark census")
    for row in rows:
        row.update(f_round="1", f_inherit="count")
    candidates = [row for row in rows if int(row["f_unknown"] or 0) > 0]
    updates = {}
    if candidates:
        with ProcessPoolExecutor(max_workers=WORKERS) as executor:
            updates = {graph_key(row): row for row in executor.map(refine, candidates)}
    write_csv("extraction.csv", [updates.get(graph_key(row), row) for row in rows], rows[0].keys())


if __name__ == "__main__":
    main()
