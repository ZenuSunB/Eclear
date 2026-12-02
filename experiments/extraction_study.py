"""Measure SCC-local CP-SAT encodings, rooted support, and deletion-only cycle breaking."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from decimal import Decimal
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments import benchmarks
from experiments.run_experiments import all_cases, write_csv
from src.cycle_break import dfs_cycle_break
from src.exact_extract import HAS_SOLUTION, build_model, check_extraction, solve
from src.semantic_pruning import prune_local_scc, prune_root
from src.witness_fast import classify_root_live


EXTRACTION_FIELDS = (
    "family name nodes subset ld levelizable m0_order m0_acyc m1_order m1_acyc "
    "e0_status e0_obj e0_bound e0_s e0_cost e1_status e1_obj e1_bound e1_s e1_cost "
    "e2_status e2_obj e2_s b_deleted b_deleted_live b_deleted_live_is_lb b_status "
    "b_obj b_s gap w_exact w_live w_rcd_unreach w_rcd_context w_unknown w_iters "
    "w_s res_scc res_classes res_max_scc cyc_classes_raw cyc_classes_after_ld opt_equal "
    "m2_order m2_acyc e2_bound e2_cost b_bound b_cost e0_cost_mismatch e1_cost_mismatch "
    "e2_cost_mismatch b_cost_mismatch b_abs_gap "
    "f_live f_rcd_unreach f_rcd_context f_unknown f_exact f_p2_live f_p3_live f_cp_calls "
    "f_s res_lb_scc res_lb_classes res_lb_max res_ub_scc res_ub_classes res_ub_max"
).split()
WORKERS = 3
LOGS = ROOT / ".experiment-state"
EXTRA_SOLVE = {"mul16_map.rename.json", "mul32_map.rename.json"}
CHECKPOINT = LOGS / "extraction-checkpoint.jsonl"
OLD_LOG = LOGS / "previous-witness.log"
UPTIME = LOGS / "solver-uptime.txt"
OLD_COVERED = re.compile(r"^W (\S+) stop=covered checked=\d+ unknown=0 ", re.M)


def read_benchmarks():
    with benchmarks.OUTPUT.open(newline="") as source:
        rows = list(csv.DictReader(source))
    expected = {(p.parent.name, p.name): p.stat().st_size for p in benchmarks.inputs()}
    snapshot = {(r["family"], r["name"]): int(r["json_bytes"]) for r in rows}
    if len(rows) != len(snapshot) or expected != snapshot:
        raise ValueError("Benchmark CSV does not match the JSON files on disk")
    if any(r["status"] != "ok" for r in rows):
        raise ValueError("Benchmark CSV contains an incomplete local classification")
    return sorted(rows, key=lambda r: (int(r["nodes"]), r["family"], r["name"]))


def in_solve(row):
    return (int(row["nodes"]) <= 25000
            or (row["family"] == "boolE" and row["name"] in EXTRA_SOLVE))


def number(value):
    if value is None or value == "":
        return value
    return round(Decimal(value)) if isinstance(value, str) else round(value)


def optimization(row, key, graph, *, acyclic):
    model, variables = build_model(graph, acyclic=acyclic, cost=graph.costs)
    result = solve(model, 120)
    row.update({key + "_status": result.status, key + "_obj": number(result.objective),
                key + "_bound": number(result.bound), key + "_s": f"{result.wall_s:.6f}"})
    if result.status in HAS_SOLUTION:
        legal, _, cost = check_extraction(graph, result.selected)
        if not legal:
            raise AssertionError(f"{row['family']}/{row['name']} {key} returned an invalid DAG")
        row[key + "_cost"] = cost
        row[key + "_cost_mismatch"] = int(cost != row[key + "_obj"])
    elif result.status not in {"INFEASIBLE", "UNKNOWN"}:
        raise RuntimeError(f"{row['family']}/{row['name']} {key}: {result.status}")
    return variables.n_order_vars, variables.n_acyc


def model_size(graph, mode):
    _, variables = build_model(graph, acyclic=mode)
    return variables.n_order_vars, variables.n_acyc


def verify_levelizable(meta, local, final, classification):
    if not classification.exact or classification.live != final.nodes.keys():
        raise AssertionError("V2 support differs from prune_root")
    if (len(classification.live), len(classification.rcd_unreach), len(classification.rcd_context)) != (
            int(meta["root_live"]), int(meta["rcd_unreachable"]),
            int(meta["rcd"]) - int(meta["rcd_unreachable"])):
        raise AssertionError("V2 classification differs from the benchmark census")
    if classification.live | classification.rcd_unreach | classification.rcd_context != local.nodes.keys():
        raise AssertionError("V2 omitted a post-LD label")


def verify_previous(meta, local, classification):
    # The interrupted run logged 'covered' only after exhausting U without an
    # infeasibility proof. The census records the same projection reachability.
    unreachable = int(meta["rcd_unreachable"] or meta["rcd_unreachable_lb"] or 0)
    expected = len(local.nodes) - unreachable, unreachable, 0, 0
    observed = tuple(len(getattr(classification, field)) for field in
                     ("live", "rcd_unreach", "rcd_context", "unknown"))
    if observed != expected:
        raise AssertionError(f"V3 disagrees with the legacy covered result: {observed} != {expected}")
    return expected


def record_classification(row, f, *, do_solve, deleted):
    row.update(f_live=len(f.live), f_rcd_unreach=len(f.rcd_unreach),
               f_rcd_context=len(f.rcd_context), f_unknown=len(f.unknown),
               f_exact=int(do_solve and f.exact), f_p2_live=f.p2_live,
               f_p3_live=f.p3_live, f_cp_calls=f.cp_calls, f_s=f"{f.wall_s:.6f}")
    for prefix, values in (("res_lb_", f.res_lb), ("res_ub_", f.res_ub)):
        row.update({prefix + key: value for key, value in zip(("scc", "classes", "max"), values)})
    if do_solve:
        row.update(
            b_deleted_live=len(deleted & f.live), b_deleted_live_is_lb=int(not f.exact),
            w_exact=int(f.exact), w_live=len(f.live), w_rcd_unreach=len(f.rcd_unreach),
            w_rcd_context=len(f.rcd_context), w_unknown=len(f.unknown), w_iters=f.cp_calls,
            w_s=f"{f.wall_s:.6f}")
        if f.exact:
            row["res_scc"], row["res_classes"], row["res_max_scc"] = f.res_lb


def compare_optima(row, *, report=True):
    optima = [(key, row[key + "_obj"]) for key in ("e0", "e1", "e2")
              if row.get(key + "_status") == "OPTIMAL"]
    row["opt_equal"] = "na"
    if len(optima) >= 2:
        row["opt_equal"] = "yes" if len({value for _, value in optima}) == 1 else "no"
        if report and row["opt_equal"] == "no":
            print(f"X-opt MISMATCH {row['family']}/{row['name']}: {optima}", flush=True)
    return optima[0][1] if optima and row["opt_equal"] != "no" else None


def compare_baseline(row, exact):
    if exact is not None and row["b_status"] == "OPTIMAL":
        row["b_abs_gap"] = row["b_obj"] - exact
        if exact:
            row["gap"] = row["b_abs_gap"] / exact


def normalize_report(checkpoint_row):
    """Round integer-model solver values before deriving cost comparisons."""
    row = checkpoint_row.copy()
    if row["subset"] == "S-solve":
        for stage in ("e0", "e1", "e2", "b"):
            for field in ("_obj", "_bound"):
                key = stage + field
                if key in row:
                    row[key] = number(row[key])
            cost = row.get(stage + "_cost")
            if cost is not None and cost != "":
                row[stage + "_cost_mismatch"] = int(int(cost) != row[stage + "_obj"])
        row.pop("b_abs_gap", None)
        row.pop("gap", None)
        compare_baseline(row, compare_optima(row, report=False))
    return row


def normalized_csv_rows(rows):
    # Keep the round provenance when rendering a post-classification update.
    normalized = []
    for row in map(normalize_report, rows):
        fields = EXTRACTION_FIELDS + [key for key in ("f_round", "f_inherit") if key in row]
        normalized.append({key: "" if row.get(key) is None else str(row[key]) for key in fields})
    return normalized


def analyze(meta, do_solve, previous):
    family, name = meta["family"], meta["name"]
    graph = benchmarks.load_graph(benchmarks.DATASET / family / name, with_cost=do_solve)
    local = prune_local_scc(graph)
    row = {key: int(meta[key]) for key in
           ("nodes", "ld", "levelizable", "cyc_classes_raw", "cyc_classes_after_ld")}
    row.update(family=family, name=name, subset="S-solve" if do_solve else "S-all")
    if (len(graph.nodes), len(graph.nodes) - len(local.nodes)) != (row["nodes"], row["ld"]):
        raise AssertionError(f"Input or LD count changed for {family}/{name}")
    if (benchmarks.cycle_stats(graph)[1], benchmarks.cycle_stats(local)[1]) != (
            row["cyc_classes_raw"], row["cyc_classes_after_ld"]):
        raise AssertionError(f"Cyclic class count changed for {family}/{name}")

    level = bool(row["cyc_classes_raw"] and row["levelizable"])
    final = prune_root(local) if level else None
    if do_solve:
        if any(cost < 0 for cost in graph.costs.values()):
            raise ValueError(f"Nonnegative cost required for {family}/{name}")
        row["m0_order"], row["m0_acyc"] = optimization(row, "e0", graph, acyclic="scc")
        row["m1_order"], row["m1_acyc"] = optimization(row, "e1", local, acyclic="scc")
        exact = compare_optima(row)
        if level:
            row["m2_order"], row["m2_acyc"] = optimization(row, "e2", final, acyclic="none")
            if row["opt_equal"] != "no":
                exact = compare_optima(row)
        baseline = dfs_cycle_break(graph)
        deleted = graph.nodes.keys() - baseline.nodes.keys()
        row["b_deleted"] = len(deleted)
        optimization(row, "b", baseline, acyclic="none")
        compare_baseline(row, exact)
        print(f"OPT {family}/{name} " + " ".join(
            f"{key}={row.get(key + '_status', '-')}/{row.get(key + '_s', '-')}"
            for key in ("e0", "e1", "e2", "b")), flush=True)
    else:
        deleted = set()
        row["m0_order"], row["m0_acyc"] = model_size(graph, "scc")
        row["m1_order"], row["m1_acyc"] = model_size(local, "scc")
        if level:
            row["m2_order"], row["m2_acyc"] = model_size(final, "none")
    do_fast = do_solve or bool(row["cyc_classes_after_ld"])
    f = classify_root_live(local, p2_only=not do_solve)
    if do_fast:
        record_classification(row, f, do_solve=do_solve, deleted=deleted)
    if level:
        if (row["m2_order"], row["m2_acyc"]) != (0, 0):
            raise AssertionError(f"G2 has unexpected order constraints for {family}/{name}")
        verify_levelizable(meta, local, final, f)
        print(f"V2 PASS {family}/{name} nodes={len(local.nodes)}", flush=True)
    if previous:
        counts = verify_previous(meta, local, f)
        print(f"V3 PASS {family}/{name} live/unreach/context/unknown={counts}", flush=True)
    if f.audited != min(20, f.p2_live):
        raise AssertionError(f"V4 incomplete witness sample on {family}/{name}")
    print(f"FAST {family}/{name} exact={int(f.exact)} p2={f.p2_live} p3={f.p3_live} "
          f"context={len(f.rcd_context)} unknown={len(f.unknown)} cp={f.cp_calls} "
          f"checked={f.validated} audited={f.audited} seconds={f.wall_s:.6f} "
          f"res_lb={f.res_lb} res_ub={f.res_ub}", flush=True)
    return row

def verify_small():
    started = monotonic()
    checked = labels = validated = audited = 0
    for meta, graph in all_cases():
        local = prune_local_scc(graph)
        w = classify_root_live(local, cp_batch_limit=10, graph_limit=300, audit_samples=None)
        expected = prune_root(local).nodes.keys()
        if not w.exact or w.live != expected:
            raise AssertionError(f"V1 failed for {meta['case']}: "
                                 f"unknown={len(w.unknown)} "
                                 f"missing={sorted(expected - w.live)} "
                                 f"unexpected={sorted(w.live - expected)}")
        checked += 1
        labels += len(local.nodes)
        validated += w.validated
        audited += w.audited
    if checked != 1062:
        raise AssertionError(f"V1 expected 1062 small graphs, got {checked}")
    print(f"V1 PASS graphs={checked} labels={labels} checked={validated} audited={audited} "
          f"seconds={monotonic() - started:.6f}", flush=True)


def read_checkpoint(stream, signature):
    done = {}
    stream.seek(0)
    while True:
        offset = stream.tell()
        line = stream.readline()
        if not line:
            break
        if not line.endswith(b"\n"):
            print("Discarding incomplete final checkpoint record", flush=True)
            stream.truncate(offset)
            break
        entry = json.loads(line)
        if entry["signature"] != signature:
            raise ValueError("Checkpoint settings or benchmark census have changed")
        row = entry["row"]
        key = row["family"], row["name"]
        if key in done:
            raise ValueError(f"Duplicate graph checkpoint: {key}")
        done[key] = row
    stream.seek(0, os.SEEK_END)
    return done


def write_checkpoint(stream, signature, row):
    line = json.dumps(dict(signature=signature, row=row), separators=(",", ":")) + "\n"
    stream.write(line.encode())
    stream.flush()
    os.fsync(stream.fileno())


def run(pilot=False):
    start = monotonic()
    rows = read_benchmarks()
    selected = [r for r in rows if in_solve(r)]
    queue = selected[:5] if pilot else selected + [r for r in rows if not in_solve(r)]
    previous = set(OLD_COVERED.findall(OLD_LOG.read_text())) if OLD_LOG.is_file() else set()
    if not pilot and not previous <= {r["family"] + "/" + r["name"] for r in selected}:
        raise ValueError("Some legacy witness checks are outside S-solve")
    uptime = subprocess.check_output(["uptime"], text=True).strip()
    print(uptime, flush=True)
    label = "Pilot" if pilot else "Full"
    print(f"{label} S-solve={len(queue) if pilot else len(selected)}, rows={len(queue)}, "
          f"legacy covered={len(previous)}", flush=True)
    if pilot:
        with ProcessPoolExecutor(max_workers=WORKERS) as pool:
            results = [pool.submit(analyze, r, True, r["family"] + "/" + r["name"] in previous)
                       for r in queue]
            ordered = [job.result() for job in results]
        write_csv("extraction_pilot.csv", [normalize_report(row) for row in ordered], EXTRACTION_FIELDS)
    else:
        LOGS.mkdir(parents=True, exist_ok=True)
        signature = "fast-v1:" + hashlib.sha256(benchmarks.OUTPUT.read_bytes()).hexdigest()
        with CHECKPOINT.open("a+b") as stream:
            completed = read_checkpoint(stream, signature)
            if not completed:
                UPTIME.write_text(uptime + "\n")
            with ProcessPoolExecutor(max_workers=WORKERS) as pool:
                jobs = {}
                for r in queue:
                    key = r["family"], r["name"]
                    if key not in completed:
                        jobs[pool.submit(analyze, r, in_solve(r), "/".join(key) in previous)] = key
                print(f"Resuming with {len(completed)} checkpointed graphs and {len(jobs)} pending",
                      flush=True)
                for task in as_completed(jobs):
                    key = jobs[task]
                    try:
                        row = task.result()
                    except Exception:
                        print(f"FAILED {key[0]}/{key[1]}", flush=True)
                        raise
                    write_checkpoint(stream, signature, row)
                    completed[key] = row
                    print(f"[{len(completed)}/{len(queue)}] {key[0]}/{key[1]}", flush=True)
            ordered = [normalize_report(completed[r["family"], r["name"]]) for r in queue]
        write_csv("extraction.csv", ordered, EXTRACTION_FIELDS)
    print(f"{label} completed seconds={monotonic() - start:.6f}", flush=True)
    return ordered


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pilot", action="store_true", help="solve only the five smallest inputs")
    mode.add_argument("--check-small", action="store_true", help="check 1062 small graphs")
    parser.add_argument("--witness", choices=("fast",), default="fast")
    args = parser.parse_args()
    if args.check_small:
        verify_small()
    else:
        run(pilot=args.pilot)
