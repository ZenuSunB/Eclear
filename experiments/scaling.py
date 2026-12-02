"""Measure the whole-graph local-dead filter with isolated per-input deadlines."""
import multiprocessing as mp
from multiprocessing.connection import wait
from pathlib import Path
import subprocess
import sys
from time import monotonic, perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.benchmarks import DATASET
from experiments.extraction_study import read_benchmarks
from experiments.run_experiments import write_csv
from src.semantic_pruning import prune_local


FIELDS = "family name nodes L ld_scc_s ld_whole_s whole_status".split()
LIMIT = 600
WORKERS = 4


def measure(meta, sender):
    try:
        graph = DATASET / meta["family"] / meta["name"]
        from experiments.benchmarks import load_graph
        graph = load_graph(graph)
        start = perf_counter()
        result = prune_local(graph)
        elapsed = perf_counter() - start
        observed = len(graph.nodes) - len(result.nodes)
        if observed != int(meta["ld"]):
            raise AssertionError(f"Expected LD={meta['ld']}, obtained {observed}")
        sender.send(("ok", elapsed, ""))
    except Exception as exc:
        sender.send(("error", None, f"{type(exc).__name__}: {exc}"))
    finally:
        sender.close()


def main():
    sources = read_benchmarks()
    rows = [dict(family=r["family"], name=r["name"], nodes=r["nodes"],
                 L=sum(int(r[k]) for k in ("classes", "nodes", "slots")), ld_scc_s=r["ld_s"])
            for r in sources]
    todo = iter(i for i, r in enumerate(sources) if int(r["nodes"]) <= 60000)
    active = {}
    print(subprocess.check_output(["uptime"], text=True).strip(), flush=True)
    print(f"Whole-graph LD eligible: {sum(int(r['nodes']) <= 60000 for r in sources)}", flush=True)
    try:
        while True:
            while len(active) < WORKERS:
                i = next(todo, None)
                if i is None:
                    break
                receiver, sender = mp.Pipe(duplex=False)
                child = mp.Process(target=measure, args=(sources[i], sender))
                deadline = monotonic() + LIMIT
                child.start()
                sender.close()
                active[receiver] = child, i, deadline
            if not active:
                break
            soonest = min(record[2] for record in active.values())
            ready = set(wait(active, timeout=max(0, soonest - monotonic())))
            for receiver, (child, i, deadline) in list(active.items()):
                if receiver in ready:
                    try:
                        status, elapsed, error = receiver.recv()
                    except EOFError:
                        status, elapsed, error = "error", None, "Worker exited without a result"
                elif monotonic() >= deadline:
                    child.terminate()
                    status, elapsed, error = "timeout", None, ""
                else:
                    continue
                child.join()
                receiver.close()
                del active[receiver]
                row = rows[i]
                row.update(whole_status=status, ld_whole_s=f"{elapsed:.6f}" if elapsed is not None else "")
                print(f"{row['family']}/{row['name']} {status} {row['ld_whole_s']} {error}",
                      flush=True)
    finally:
        for receiver, (child, _, _) in active.items():
            child.terminate()
            child.join()
            receiver.close()
    write_csv("scaling.csv", rows, FIELDS)
    if any(r.get("whole_status") == "error" for r in rows):
        raise RuntimeError("Whole-graph LD failed for at least one input")


if __name__ == "__main__":
    main()
