"""Enumerate the original and DFS-CB solution sets on the selected small graphs."""
import csv
from pathlib import Path
from random import Random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.run_experiments import all_cases, write_csv
from src.cycle_break import dfs_cycle_break
from src.exhaustive_oracle import extractions_dfs


FIELDS = (
    "suite family case param seed rules solutions_original solutions_kept kept_fraction "
    "cost_trials opt_lost zero_opt_lost infeasible_trials finite_gap_trials max_relative_gap"
).split()
TRIALS = 100


def compare(meta, graph, previous):
    all_solutions = extractions_dfs(graph)
    kept = extractions_dfs(dfs_cycle_break(graph))
    if not kept <= all_solutions or len(all_solutions) != int(previous["solutions_original"]):
        raise AssertionError(f"Unexpected solution set for {meta['case']}")
    lost = zero_lost = infeasible = comparable = 0
    max_gap = None
    for seed in range(TRIALS):
        rng = Random(seed)
        costs = {label: rng.randrange(11) for label in graph.nodes}
        if not all_solutions:
            continue
        exact = min(sum(costs[label] for label in sol) for sol in all_solutions)
        if not kept:
            lost += 1
            infeasible += 1
            continue
        baseline = min(sum(costs[label] for label in sol) for sol in kept)
        assert baseline >= exact, meta["case"]
        lost += baseline > exact
        if exact == 0:
            zero_lost += baseline > exact
        else:
            comparable += 1
            gap = (baseline - exact) / exact
            max_gap = gap if max_gap is None else max(max_gap, gap)
    return dict(meta, solutions_original=len(all_solutions), solutions_kept=len(kept),
                kept_fraction=len(kept) / len(all_solutions) if all_solutions else None,
                cost_trials=TRIALS, opt_lost=lost, zero_opt_lost=zero_lost,
                infeasible_trials=infeasible, finite_gap_trials=comparable, max_relative_gap=max_gap)


def main():
    with (ROOT / "experiments/results.csv").open(newline="") as source:
        census = {r["case"]: r for r in csv.DictReader(source)}
    expected = {name for name, row in census.items() if int(row["scc_final"]) > 0
                or row["family"] in {"tcf_ring", "pairs", "rewrite"}}
    rows = [compare(meta, graph, census[meta["case"]]) for meta, graph in all_cases()
            if meta["case"] in expected]
    if {r["case"] for r in rows} != expected or len(rows) != len(expected):
        raise AssertionError("Could not match the requested fixtures to results.csv")
    write_csv("lossy_small.csv", rows, FIELDS)
    print(f"DFS-CB projection and extraction-subset checks passed on {len(rows)} small graphs.",
          flush=True)


if __name__ == "__main__":
    main()
