"""Read the extraction-gym inputs in place and measure exact local support."""
from collections import Counter, defaultdict
import csv
import json
import multiprocessing as mp
from multiprocessing.connection import wait
import os
from pathlib import Path
import sys
from time import monotonic, perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.egraph import EGraph, ENode, cyclic_components
from src.hypergraph import BHypergraph
from src.node_classification import ld_origin, rcd_unreachable, unreachable_nodes
from src.semantic_pruning import prune_local, prune_local_scc, prune_root


DATASET = Path(os.environ.get("ECLEAR_DATASET", str(ROOT / "dataset"))).expanduser().resolve()
OUTPUT = ROOT / "experiments/benchmarks.csv"
FIELDS = ("family name json_bytes classes nodes slots scc_raw cyc_classes_raw max_scc_raw "
          "self_loop_nodes unproductive_nodes ld scc_after_ld cyc_classes_after_ld "
          "max_scc_after_ld levelizable residual_scc rcd root_live rcd_unreachable_lb "
          "load_s ld_s rcd_s status crosscheck error ld_pair ld_other ld_top_ops rcd_unreachable").split()
TIMEOUT = 30 * 60
WORKERS = 6


def inputs(dataset=DATASET):
    return sorted(dataset.glob("*/*.json"), key=lambda p: (p.stat().st_size, str(p)))


def load_graph(path, *, with_cost=False):
    with path.open() as stream:
        data = json.load(stream)
    records = data["nodes"]
    classes = dict.fromkeys(record["eclass"] for record in records.values())
    roots = tuple(dict.fromkeys(data["root_eclasses"]))
    if not roots or any(c not in classes for c in roots):
        raise ValueError("Missing or undeclared root")
    root = roots[0]
    nodes = [ENode(label, record["eclass"], record["op"],
                   tuple(records[b]["eclass"] for b in record["children"]))
             for label, record in records.items()]
    if len(roots) > 1:
        root = "__root__"
        if root in classes or root in records:
            raise ValueError("Synthetic root identifier collision")
        classes[root] = None
        nodes.append(ENode(root, root, root, roots))
    costs = None
    if with_cost:
        costs = {}
        for label, record in records.items():
            value = record["cost"]
            if isinstance(value, bool) or int(value) != value:
                raise ValueError(f"Expected an integer cost for {label}")
            costs[label] = int(value)
        if len(roots) > 1:
            costs[root] = 0
    return EGraph(classes, nodes, root, costs=costs)


def cycle_stats(graph):
    sizes = [len(g) for g in cyclic_components(graph)]
    return len(sizes), sum(sizes), max(sizes, default=0)


def probe(path, row, checkpoint):
    start = perf_counter()
    graph = load_graph(path)
    row.update(load_s=round(perf_counter()-start, 6), nodes=len(graph.nodes),
               classes=len(graph.classes), slots=sum(len(n.children) for n in graph.nodes.values()))
    row["self_loop_nodes"] = sum(n.owner in n.children for n in graph.nodes.values())
    productive = BHypergraph(graph).reachable()
    row["unproductive_nodes"] = sum(any(b not in productive for b in n.children)
                                    for n in graph.nodes.values())
    row["scc_raw"], row["cyc_classes_raw"], row["max_scc_raw"] = cycle_stats(graph)
    checkpoint(row)

    start = perf_counter()
    local = prune_local_scc(graph)
    row.update(ld_s=round(perf_counter()-start, 6), ld=len(graph.nodes)-len(local.nodes))
    operators = Counter()
    origins = ld_origin(graph, local, operator_counts=operators)
    row.update(ld_pair=origins.ld_pair, ld_other=origins.ld_other, ld_top_ops=origins.ld_top_ops)
    assert row["self_loop_nodes"] + row["ld_pair"] + row["ld_other"] == row["ld"]
    row["scc_after_ld"], row["cyc_classes_after_ld"], row["max_scc_after_ld"] = cycle_stats(local)
    checkpoint(row)
    if row["nodes"] <= 5000:
        if prune_local(graph).nodes.keys() != local.nodes.keys():
            row["crosscheck"] = "fail"
            raise AssertionError("Different local support")
        row["crosscheck"] = "pass"
    row["levelizable"] = int(row["scc_after_ld"] == 0)
    if row["levelizable"]:
        start = perf_counter()
        final = prune_root(local)
        row.update(rcd_s=round(perf_counter()-start, 6), root_live=len(final.nodes),
                   rcd=len(local.nodes)-len(final.nodes), residual_scc=0)
        row["rcd_unreachable"] = rcd_unreachable(local, final)
    else:
        row["rcd_unreachable_lb"] = unreachable_nodes(local)
    row["status"] = "ok"
    return operators


def worker(path, row, sender):
    try:
        row["_operators"] = probe(path, row, sender.send)
    except Exception as exc:
        row.update(status="error", error=f"{type(exc).__name__}: {exc}")
    try:
        sender.send(row)
    finally:
        sender.close()


def run(dataset=DATASET, output=OUTPUT, workers=WORKERS, timeout=TIMEOUT):
    if not 1 <= workers <= 8:
        raise ValueError("Expected 1 to 8 workers")
    paths = inputs(dataset)
    if not paths:
        raise FileNotFoundError(dataset)
    rows = [dict(family=p.parent.name, name=p.name, json_bytes=p.stat().st_size,
                 crosscheck="skipped") for p in paths]
    active = {}
    family_operators = defaultdict(Counter)
    index = 0
    try:
        while index < len(paths) or active:
            while index < len(paths) and len(active) < workers:
                receiver, sender = mp.Pipe(duplex=False)
                child = mp.Process(target=worker, args=(paths[index], rows[index], sender))
                deadline = monotonic() + timeout
                child.start()
                sender.close()
                active[receiver] = (child, index, deadline)
                index += 1
            soonest = min(deadline for _, _, deadline in active.values())
            ready = wait(active, timeout=max(0, soonest-monotonic()))
            for receiver in ready:
                child, i, deadline = active[receiver]
                try:
                    rows[i] = receiver.recv()
                except EOFError:
                    child.join()
                    rows[i].update(status="error", error=f"Worker exited with code {child.exitcode}")
            for receiver, (child, i, deadline) in list(active.items()):
                if "status" not in rows[i]:
                    if monotonic() < deadline:
                        continue
                    child.terminate()
                    rows[i].update(status="timeout", error=f"Time limit {timeout} s")
                if rows[i]["status"] == "ok":
                    family_operators[rows[i]["family"]].update(rows[i].pop("_operators"))
                child.join()
                receiver.close()
                del active[receiver]
                print(f"[{i+1}/{len(paths)}] {paths[i].parent.name}/{paths[i].name} "
                      f"{rows[i]['status']} ld_s={rows[i].get('ld_s', '')}", flush=True)
    finally:
        for receiver, (child, _, _) in active.items():
            child.terminate()
            child.join()
            receiver.close()
    temp = output.with_suffix(".csv.tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(output)
    print("Family LD operators " + json.dumps(family_operators, sort_keys=True), flush=True)
    return rows


if __name__ == "__main__":
    run()
