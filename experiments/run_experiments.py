"""Verify every small input, time both original filters and regenerate the paper fragments.

Run experiments/benchmarks.py first to collect the real inputs with per-file deadlines.
"""
import argparse
import csv
import json
from math import prod
from pathlib import Path
import platform
from random import Random
import re
from statistics import median
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments import benchmarks
from experiments.cases import FAMILIES, named_cases, random_case_v2
from experiments.cover import certificate
from src.egraph import cyclic_components
from src.eqsat import PROGRAMS, saturate
from src.exhaustive_oracle import extractions, extractions_dfs, minimal_hyperpaths
from src.hypergraph import BHypergraph
from src.node_classification import ld_origin, rcd_unreachable
from src.semantic_pruning import prune_local, prune_local_scc, prune_root


REPEATS = 11
PRODUCT_LIMIT = 100000
RESULT_FIELDS = ("suite family case param seed rules classes original ld rcd root_live "
                 "scc_original scc_after_ld scc_final cyc_classes_original cyc_classes_after_ld "
                 "cyc_classes_final solutions_original solutions_after_ld solutions_final "
                 "ld_us rcd_us ld_self ld_pair ld_other rcd_unreachable").split()
TABLE_FAMILIES = {
    "motivating": ("Motivating", "--"),
    "ld_ring": ("LD rings", r"$\ell{=}2$--6"),
    "rcd_ring": ("RCD rings", r"$\ell{=}2$--6"),
    "tcf_ring": ("TCF rings", r"$\ell{=}2$--6"),
    "pairs": (r"Indep.\ pairs", r"$k{=}1$--5"),
    "and_width": ("AND width", r"$w{=}1$--5"),
    "dag_ladder": ("DAG ladders", r"$d{=}1$--5"),
    "mixed": ("Mixed rings", r"$\ell{=}2$--4"),
    "rewrite": ("Rewrite-generated", "12 programs"),
    "random": ("Random", "seeds 0--999"),
}
BENCH_FAMILIES = ("boolE", "diospyros", "esyn", "flexc", "impress", "maxsat", "morphic",
                  "rover", "tensat")


def measure(fn, graph):
    result = fn(graph)
    times = []
    for _ in range(REPEATS):
        start = perf_counter_ns()
        result = fn(graph)
        times.append(perf_counter_ns() - start)
    return result, median(times) / 1000


def all_cases():
    for name, graph in named_cases().items():
        if not name.endswith(" pairs"):
            yield dict(suite="motivating", family="motivating", case=name), graph
    for generator, params in FAMILIES:
        name = generator.__name__
        for n in params:
            yield dict(suite="family", family=name, case=f"{name}-{n}", param=n), generator(n)
    for name, program in sorted(PROGRAMS.items()):
        for rules in ("base", "base+comm"):
            run = saturate(program, rules)
            case = f"{name}-{rules}"
            print(json.dumps(dict(case=case, program=program, rounds=run.rounds,
                                  node_limit_hit=run.node_limit_hit, saturated=run.saturated,
                                  representatives=run.representatives), sort_keys=True), flush=True)
            yield dict(suite="rewrite", family="rewrite", case=case, rules=rules), run.graph
    for seed in range(1000):
        yield dict(suite="random", family="random", case=f"random-{seed:03}", seed=seed), random_case_v2(seed)


def verify_case(meta, graph, checks):
    name = meta["case"]
    local, local_us = measure(prune_local, graph)
    final, root_us = measure(prune_root, local)
    stages = (graph, local, final)
    before, after_ld, after_rcd = (extractions_dfs(g) for g in stages)
    assert before == after_ld == after_rcd, ("a", name)
    tractable = prod(max(1, len(nodes)) for nodes in graph.by_owner.values()) <= PRODUCT_LIMIT
    local_support = set()
    for c in graph.classes:
        sols = before if c == graph.root else extractions_dfs(graph, c)
        if tractable and c != graph.root:
            assert extractions(graph, c) == sols, ("e", name, c)
        local_support.update(label for sol in sols for label in sol)
    assert local.nodes.keys() == local_support, ("b-local", name)
    assert final.nodes.keys() == {label for sol in before for label in sol}, ("b-root", name)
    rng = Random(1729)
    costs = {label: rng.randrange(11) for label in graph.nodes}

    def optimum(solutions):
        return min((sum(costs[n] for n in sol) for sol in solutions), default=None)

    assert optimum(before) == optimum(after_ld) == optimum(after_rcd), ("c", name)
    assert prune_local_scc(graph).nodes.keys() == local.nodes.keys(), ("d", name)
    for gate in "abcd":
        checks[gate] += 1
    # An empty class contributes one placeholder to the total-assignment oracle.
    if tractable:
        for g, sols in zip(stages, (before, after_ld, after_rcd)):
            assert extractions(g) == sols, ("e", name)
        checks["e"] += 1
    if len(BHypergraph(graph).arcs) <= 10:
        assert minimal_hyperpaths(graph) == before, ("f", name)
        checks["f"] += 1
    groups = [cyclic_components(g) for g in stages]
    row = dict(meta, classes=len(graph.classes), original=len(graph.nodes),
               ld=len(graph.nodes)-len(local.nodes), rcd=len(local.nodes)-len(final.nodes),
               root_live=len(final.nodes), solutions_original=len(before),
               solutions_after_ld=len(after_ld), solutions_final=len(after_rcd),
               ld_us=f"{local_us:.3f}", rcd_us=f"{root_us:.3f}")
    origins = ld_origin(graph, local)
    row.update(ld_self=origins.ld_self, ld_pair=origins.ld_pair, ld_other=origins.ld_other,
               rcd_unreachable=rcd_unreachable(local, final))
    for phase, components in zip(("original", "after_ld", "final"), groups):
        row["scc_" + phase] = len(components)
        row["cyc_classes_" + phase] = sum(map(len, components))
    return row


def write_csv(name, rows, fields):
    path = ROOT / "experiments" / name
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def total(rows, key):
    return sum(int(r[key]) for r in rows)


def percent(numerator, denominator):
    if not denominator:
        raise ValueError("Percentage undefined for an empty denominator")
    return f"{100*numerator/denominator:.1f}"


def tex_row(cells):
    return " & ".join(map(str, cells)) + r" \\"


def small_row(name, parameter, rows):
    counts = [len(rows)] + [total(rows, key) for key in
                            ("original", "ld", "rcd", "root_live", "scc_original", "scc_after_ld",
                             "scc_final", "solutions_original")]
    return tex_row([name, parameter, *map(tex_integer, counts)])


def small_table(rows):
    lines = []
    for family, (name, parameter) in TABLE_FAMILIES.items():
        lines.append(small_row(name, parameter, [r for r in rows if r["family"] == family]))
        if family in {"motivating", "mixed"}:
            lines.append(r"\midrule")
    return lines + [r"\midrule", small_row("Total", "--", rows)]


def tex_integer(value):
    return f"{value:,}".replace(",", "{,}")


def bench_name(row):
    name = row["name"]
    suffix = ".rename.json"
    stem = name[:-len(suffix)] if name.endswith(suffix) else name
    return row["family"] + "/" + stem


def tex_text(value):
    escapes = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
               "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
               "^": r"\textasciicircum{}", "\\": r"\textbackslash{}"}
    return "".join(escapes.get(ch, ch) for ch in value)


def bench_row(name, rows):
    cyclic = [r for r in rows if int(r["scc_raw"]) > 0]
    level = sum(int(r["levelizable"]) for r in cyclic)
    nodes, dead = total(rows, "nodes"), total(rows, "ld")
    shares = [percent(total(rows, k), dead) if dead else "--"
              for k in ("self_loop_nodes", "ld_pair", "ld_other")]
    cells = [name, len(rows), len(cyclic), f"{nodes/1000:.1f}",
             percent(dead, nodes) if nodes else "--", *shares,
             total(rows, "cyc_classes_raw"), total(rows, "cyc_classes_after_ld"),
             max((int(r["max_scc_raw"]) for r in rows), default=0),
             max((int(r["max_scc_after_ld"]) for r in rows), default=0), level]
    return tex_row([tex_integer(v) if isinstance(v, int) else v for v in cells])


def benchmark_table(bench):
    from experiments.full_table import SUITES

    ok = [r for r in bench if r["status"] == "ok"]
    lines = [bench_row(SUITES[family], [r for r in ok if r["family"] == family])
             for family in BENCH_FAMILIES]
    return lines + [r"\midrule", bench_row("Total", ok)]


def write_tex(path, lines):
    temp = path.with_suffix(".tex.tmp")
    temp.write_text("\n".join(lines) + "\n")
    temp.replace(path)


def fragments(rows, bench, *, from_csv=False):
    ok = [r for r in bench if r["status"] == "ok"]
    random = [r for r in rows if r["suite"] == "random"]
    acyclic = [r for r in ok if int(r["levelizable"])]
    raw_acyclic = sum(int(r["scc_raw"]) == 0 for r in ok)
    cyc_raw, cyc_ld = (total(ok, k) for k in ("cyc_classes_raw", "cyc_classes_after_ld"))
    times = [float(r["ld_s"]) for r in ok]
    counts = dict(
        SmallGraphCount=len(rows), SmallNodeCount=total(rows, "original"),
        SmallSolutionCount=total(rows, "solutions_original"),
        SmallResidualGraphs=sum(int(r["scc_final"]) > 0 for r in rows),
        FamilyGraphCount=sum(r["suite"] == "family" for r in rows),
        RewriteCount=sum(r["suite"] == "rewrite" for r in rows),
        RandomCount=len(random), RandomEmpty=sum(int(r["solutions_original"]) == 0 for r in random),
        RandomResidual=sum(int(r["scc_final"]) > 0 for r in random),
        RandomLD=total(random, "ld"), RandomRCD=total(random, "rcd"),
        MaxSmallMs=f"{max(float(r['ld_us']) + float(r['rcd_us']) for r in rows)/1000:.1f}",
        TimingRepeats=REPEATS,
        BenchTotal=len(bench), BenchOK=len(ok), BenchTimeout=sum(r["status"] == "timeout" for r in bench),
        BenchError=sum(r["status"] == "error" for r in bench),
        BenchNodes=total(ok, "nodes"), BenchLDPercent=percent(total(ok, "ld"), total(ok, "nodes")),
        BenchSelfLoopPercent=percent(total(ok, "self_loop_nodes"), total(ok, "ld")),
        BenchCyclic=len(ok)-raw_acyclic, BenchAcyclicRaw=raw_acyclic,
        BenchLevelizable=len(acyclic)-raw_acyclic, BenchCycClassesRaw=cyc_raw, BenchCycClassesLD=cyc_ld,
        BenchCycReduction=percent(cyc_raw-cyc_ld, cyc_raw), BenchMaxLDSeconds=f"{max(times):.1f}",
        BenchMedianLDSeconds=f"{median(times):.2f}",
        BenchLevelRCDPercent=percent(total(acyclic, "rcd"), total(acyclic, "nodes")))
    cyclic = [r for r in ok if int(r["scc_raw"])]
    newly_acyclic = [r for r in cyclic if int(r["levelizable"])]
    rewrite = [r for r in rows if r["suite"] == "rewrite"]
    families = [r for r in rows if r["suite"] in ("family", "motivating")]
    slowest = max(ok, key=lambda r: float(r["ld_s"]))
    dead = total(ok, "ld")
    level_nodes = total(newly_acyclic, "nodes")
    level_rcd = total(newly_acyclic, "rcd")
    ld_percentages = [100 * int(r["ld"]) / int(r["nodes"]) for r in cyclic]
    reductions = [100 * (int(r["cyc_classes_raw"]) - int(r["cyc_classes_after_ld"]))
                  / int(r["cyc_classes_raw"]) for r in cyclic]
    if not from_csv:
        counts["PythonVersion"] = platform.python_version()
    counts.update(
        BenchLDSelfPercent=percent(total(ok, "self_loop_nodes"), dead),
        BenchLDPairPercent=percent(total(ok, "ld_pair"), dead),
        BenchLDOtherPercent=percent(total(ok, "ld_other"), dead),
        BenchCycWithLD=sum(int(r["ld"]) > 0 for r in cyclic),
        BenchLDMedianCyclic=f"{median(ld_percentages):.1f}",
        BenchCycMedianReduction=f"{median(reductions):.1f}",
        BenchBoolECycShare=percent(total([r for r in ok if r["family"] == "boolE"], "cyc_classes_raw"), cyc_raw),
        BenchLevelOnlyNodes=level_nodes, BenchLevelOnlyLD=total(newly_acyclic, "ld"),
        BenchLevelOnlyRCD=level_rcd, BenchLevelOnlyRCDPercent=f"{100*level_rcd/level_nodes:.2f}",
        BenchLevelRCDUnreachPercent=percent(total(newly_acyclic, "rcd_unreachable"), level_rcd),
        BenchSlowestName=tex_text(bench_name(slowest)), BenchSlowestSeconds=f"{float(slowest['ld_s']):.1f}",
        BenchSlowestNodes=tex_integer(int(slowest["nodes"])),
        RewriteLD=total(rewrite, "ld"), RewriteRCD=total(rewrite, "rcd"),
        RewriteResidual=sum(int(r["scc_final"]) > 0 for r in rewrite),
        RewriteLDSelf=total(rewrite, "ld_self"), RewriteLDPair=total(rewrite, "ld_pair"),
        RewriteLDOther=total(rewrite, "ld_other"), RandomRCDUnreach=total(random, "rcd_unreachable"),
        RandomRCDUnreachPercent=percent(total(random, "rcd_unreachable"), total(random, "rcd")),
        FamilyRCDUnreach=total(families, "rcd_unreachable"))
    # Thousands separators for the prose; small counts stay plain.
    counts = {k: (f"{v:,}".replace(",", "{,}") if isinstance(v, int) and v >= 10000 else v)
              for k, v in counts.items()}
    macros = []
    for r in bench:
        prefix = "bench@" + bench_name(r)
        for key in benchmarks.FIELDS:
            if key not in ("family", "name", "status", "crosscheck", "error"):
                value = tex_text(r[key]) if key == "ld_top_ops" else r[key]
                macros.append(rf"\expandafter\def\csname {prefix}@{key}\endcsname{{{value}}}")
    for r in rows:
        if r["suite"] != "random":
            for key in RESULT_FIELDS:
                if key not in ("suite", "family", "case", "rules"):
                    macros.append(rf"\expandafter\def\csname small@{r['case']}@{key}\endcsname{{{r.get(key, '')}}}")
    from experiments.study_fragments import fragments as cycle_fragments

    cycle_counts, cycle_macros, cycle_tables = cycle_fragments()
    counts.update(cycle_counts)
    macros.extend(cycle_macros)
    summary_path = ROOT / "paper/results_summary.tex"
    retained = []
    if summary_path.is_file():
        for line in summary_path.read_text().splitlines():
            command = re.match(r"\\newcommand\{\\([A-Za-z]+)\}", line)
            if command and command[1] not in counts:
                retained.append(line)
    summary = [rf"\newcommand{{\{k}}}{{{v}}}" for k, v in counts.items()]
    for filename, lines in (("results_table.tex", small_table(rows)),
                            ("benchmark_table.tex", benchmark_table(bench)),
                            ("data_macros.tex", macros), ("results_summary.tex", retained + summary),
                            *cycle_tables):
        write_tex(ROOT / "paper" / filename, lines)


def generate_fragments(rows, *, check_dataset=False, from_csv=False):
    with benchmarks.OUTPUT.open(newline="") as stream:
        bench = list(csv.DictReader(stream))
    if check_dataset:
        paths = benchmarks.inputs()
        expected = [(p.parent.name, p.name, p.stat().st_size) for p in paths]
        observed = [(r["family"], r["name"], int(r["json_bytes"])) for r in bench]
        if expected != observed:
            raise ValueError("Benchmark CSV does not match the JSON files on disk")
    fragments(rows, bench, from_csv=from_csv)


def main(*, small_only=False):
    if not __debug__:
        raise RuntimeError("Run without -O to enable validation assertions")
    checks = dict.fromkeys("abcdef", 0)
    rows = [verify_case(meta, graph, checks) for meta, graph in all_cases()]
    covers = [certificate(family, n) for family, params in (("tcf_ring", range(2, 7)),
                                                            ("pairs", range(1, 5))) for n in params]
    write_csv("results.csv", rows, RESULT_FIELDS)
    write_csv("cover.csv", covers, covers[0].keys())
    print("Verified graph counts by gate:", checks, flush=True)
    if small_only:
        write_tex(ROOT / "paper/results_table.tex", small_table(rows))
    else:
        generate_fragments(rows, check_dataset=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--table-only", action="store_true", help="render the small table from results.csv")
    mode.add_argument("--small-only", action="store_true", help="run the small suite without benchmark inputs")
    mode.add_argument("--from-csv", action="store_true", help="regenerate fragments from recorded CSV files")
    args = parser.parse_args()
    if args.table_only or args.from_csv:
        with (ROOT / "experiments/results.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        if args.from_csv:
            generate_fragments(rows, from_csv=True)
        else:
            write_tex(ROOT / "paper/results_table.tex", small_table(rows))
    else:
        main(small_only=args.small_only)
