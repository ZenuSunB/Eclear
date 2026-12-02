"""Render LaTeX data from the three cycle-extraction experiment CSVs."""
import csv
import re
from statistics import median

from experiments.full_table import SUITES, short_name
from experiments.run_experiments import ROOT, bench_name, tex_integer, tex_row, tex_text


DATA_FILES = ("extraction.csv", "lossy_small.csv", "scaling.csv")
PROVENANCE = ROOT / "experiments/provenance"
OPT_RERUNS = PROVENANCE / "i7-reruns.csv"
NON_NUMERIC = {"family", "name", "subset", "e0_status", "e1_status", "e2_status",
               "b_status", "opt_equal", "f_inherit"}


def read_rows(path):
    with path.open(newline="") as source:
        return list(csv.DictReader(source))


def sum_int(rows, key):
    return sum(int(r[key] or 0) for r in rows)


def percent(numerator, denominator):
    return f"{100 * numerator / denominator:.1f}" if denominator else "--"


def format_row(cells):
    return tex_row([tex_integer(v) if isinstance(v, int) else v for v in cells])


def table(rows, render, *, names=None):
    families = sorted({r["family"] for r in rows})
    lines = [render(tex_text(names[family] if names else family),
                    [r for r in rows if r["family"] == family])
             for family in families]
    return lines + [r"\midrule", render("Total", rows)]


def residual_upper(row):
    return int(row["res_ub_classes"] or row["cyc_classes_after_ld"])


def witness_row(name, rows):
    return format_row([
        name, len(rows), sum(r["f_exact"] == "1" for r in rows),
        sum_int(rows, "cyc_classes_raw"), sum_int(rows, "cyc_classes_after_ld"),
        sum_int(rows, "res_lb_classes"), sum(map(residual_upper, rows)),
        sum(int(r["res_lb_classes"] or 0) > 0 for r in rows),
        sum_int(rows, "f_rcd_unreach"), sum_int(rows, "f_rcd_context"),
    ])


def exact_solves(rows, key):
    return [r for r in rows if r[key + "_status"] == "OPTIMAL"]


def both_optimal(rows):
    return exact_solves(exact_solves(rows, "e0"), "e1")


def comparable_baselines(rows):
    return [r for r in rows if r["b_abs_gap"]]


def relative_gaps(rows, key):
    return [float(r[key]) for r in rows if r[key]]


def extraction_row(name, rows):
    both = both_optimal(rows)
    times = [f"{median(float(r[key]) for r in both):.2f}" if both else "--"
             for key in ("e0_s", "e1_s")]
    comparable = comparable_baselines(rows)
    gaps = relative_gaps(comparable, "gap")
    worse = sum(int(r["b_abs_gap"]) >= 1 for r in comparable)
    counts = f"{tex_integer(worse)}/{tex_integer(len(comparable))}"
    return format_row([
        name, len(rows), sum_int(rows, "m0_acyc"), sum_int(rows, "m1_acyc"),
        len(exact_solves(rows, "e0")), len(exact_solves(rows, "e1")), *times,
        sum(r["b_status"] == "INFEASIBLE" for r in rows), counts,
        percent(max(gaps), 1) if gaps else "--",
    ])


def paper_name(row):
    return tex_text(SUITES[row["family"]] + "/" + short_name(row["family"], row["name"]))


def optimization_macros(selected):
    comparable = comparable_baselines(selected)
    gaps = relative_gaps(comparable, "gap")
    infeasible = [r for r in selected if r["b_status"] == "INFEASIBLE"]
    mismatches = [r for r in selected if r["opt_equal"] == "no"]
    macros = dict(
        XBaseGapGraphs=sum(int(r["b_abs_gap"]) >= 1 for r in comparable),
        XBaseComparable=len(comparable), XBaseMaxGap=percent(max(gaps), 1) if gaps else "--",
        XBaseInfeasible=len(infeasible),
        XBaseInfeasibleList=", ".join(map(paper_name, infeasible)),
        XOptEqualPairs=sum(r["opt_equal"] in {"yes", "no"} for r in selected),
        XOptMismatch=len(mismatches),
    )
    if mismatches:
        macros["XOptMismatchName"] = ", ".join(map(paper_name, mismatches))
    if len(mismatches) == 1:
        row = mismatches[0]
        detail = (f"CP-SAT reported {row['e0_obj']} as optimal for $G$ and "
                  f"{row['e1_obj']} for $G_1$")
        if OPT_RERUNS.is_file():
            trials = [r for r in read_rows(OPT_RERUNS)
                      if (r["family"], r["name"]) == (row["family"], row["name"])]
            seeds = sorted((r for r in trials if r["hint"] == "0"), key=lambda r: int(r["seed"]))
            hints = [r for r in trials if r["hint"] == "1"]
            if len(seeds) != 3 or len(hints) != 1:
                raise ValueError(f"Incomplete i7 rerun evidence in {OPT_RERUNS}")

            def outcome(result):
                objective = result["objective"]
                return result["status"] + (f" with objective {objective}" if objective else "")

            outcomes = [outcome(r) for r in seeds]
            if len(set(outcomes)) == 1 and [r["seed"] for r in seeds] == ["1", "2", "3"]:
                runs = f"reruns with seeds 1--3 all returned {outcomes[0]}"
            else:
                runs = ", ".join(f"seed {r['seed']} returned {outcome(r)}" for r in seeds)
            detail += f", while E0 {runs} and the E1-hinted run returned {outcome(hints[0])}"
        macros["XOptMismatchDetail"] = detail + "."
    return macros


def load_at_launch(path):
    if not path.exists():
        return "--"
    found = re.search(r"load averages?:\s*([\d.]+)", path.read_text())
    if not found:
        raise ValueError(f"Failed to read 1-minute load from {path}")
    return round(float(found[1]))


def summarize(extraction, lossy, scaling, uptime):
    selected = [r for r in extraction if r["subset"] == "S-solve"]
    cyclic = [r for r in selected if int(r["cyc_classes_raw"])]
    exact = [r for r in selected if r["w_exact"] == "1"]
    exact_cyclic = [r for r in cyclic if r["w_exact"] == "1"]
    raw = sum_int(exact_cyclic, "cyc_classes_raw")
    residual = sum_int(exact_cyclic, "res_classes")
    m0 = sum_int(extraction, "m0_acyc")
    m1 = sum_int(extraction, "m1_acyc")
    e0 = exact_solves(selected, "e0")
    e1 = exact_solves(selected, "e1")
    both = both_optimal(selected)
    speedups = [float(r["e0_s"]) / float(r["e1_s"]) for r in both if float(r["e1_s"]) > 0]
    maps = {r["name"]: r for r in selected if r["family"] == "boolE"}
    mul = maps.get("mul32_map.rename.json") or maps.get("mul16_map.rename.json")
    mul_times = [f"{float(mul[key]):.1f}" if mul and mul[key] else "--"
                 for key in ("e0_s", "e1_s", "e2_s")]
    small_gaps = relative_gaps(lossy, "max_relative_gap")
    scaling_ratios = [float(r["ld_whole_s"]) / float(r["ld_scc_s"]) for r in scaling
                      if r["whole_status"] == "ok" and float(r["ld_scc_s"]) > 0]

    counts = dict(
        XSolveCount=len(selected), XCyclicSolve=len(cyclic), XWitnessExact=len(exact),
        XWitnessExactCyclic=len(exact_cyclic),
        XResidualGraphs=sum(int(r["res_scc"]) > 0 for r in exact),
        XResidualFreeGraphs=sum(int(r["res_scc"]) == 0 for r in exact_cyclic),
        XCycClassesRaw=raw, XCycClassesLD=sum_int(exact_cyclic, "cyc_classes_after_ld"),
        XCycClassesRes=residual, XResPercent=percent(residual, raw),
        XRCDContext=sum_int(exact, "w_rcd_context"), XRCDUnreach=sum_int(exact, "w_rcd_unreach"),
        XAcycTotalZero=m0, XAcycTotalOne=m1, XAcycReduction=percent(m0 - m1, m0),
        XEZeroOpt=len(e0), XEOneOpt=len(e1), XBothOpt=len(both),
        XSpeedupMedian=f"{median(speedups):.2f}" if speedups else "--",
        XOnlyOneOpt=len(e1) - len(both), XOnlyZeroOpt=len(e0) - len(both),
        XBoolEMulTimeZero=mul_times[0], XBoolEMulTimeOne=mul_times[1],
        XBoolEMulTimeTwo=mul_times[2], XBoolEMulStatusZero=mul["e0_status"] if mul else "--",
        XBaseDeletedLive=sum_int(selected, "b_deleted_live"),
        XBaseDeletedLiveGraphs=sum(int(r["b_deleted_live"]) > 0 for r in selected),
        XLossySmallGraphs=len(lossy),
        XLossySolKeptPercent=percent(sum_int(lossy, "solutions_kept"), sum_int(lossy, "solutions_original")),
        XLossyOptLostPercent=percent(sum_int(lossy, "opt_lost"), sum_int(lossy, "cost_trials")),
        XLossyMaxGap=percent(max(small_gaps), 1) if small_gaps else "--",
        XScaleWholeTimeout=sum(r["whole_status"] == "timeout" for r in scaling),
        XScaleMaxRatio=round(max(scaling_ratios)) if scaling_ratios else "--",
        XUptime=uptime,
    )
    counts.update(optimization_macros(selected))
    if mul and mul["name"] != "mul32_map.rename.json":
        counts["XBoolEMulName"] = tex_text(bench_name(mul))
    after_ld = [r for r in extraction if int(r["cyc_classes_after_ld"])]
    fast_exact = [r for r in after_ld if r["f_exact"] == "1"]
    all_raw = sum_int(extraction, "cyc_classes_raw")
    lower = sum_int(after_ld, "res_lb_classes")
    upper = sum(map(residual_upper, after_ld))
    guaranteed_removed_hundredths = 10_000 * (all_raw - upper) // all_raw
    fast_s = [float(r["f_s"]) for r in cyclic if r["f_s"]]
    fast = dict(
        FExactGraphs=len(fast_exact), FCyclicGraphs=len(after_ld),
        FTCFCertified=sum(int(r["res_lb_classes"] or 0) > 0 for r in after_ld),
        FTCFFree=sum(residual_upper(r) == 0 for r in fast_exact),
        FResLB=lower, FResUB=upper, FResLBPercent=percent(lower, all_raw),
        FResUBPercent=f"{(10_000 - guaranteed_removed_hundredths) / 100:.2f}",
        FRemovablePercent=f"{guaranteed_removed_hundredths / 100:.2f}",
        FPtwoShare=percent(sum_int(extraction, "f_p2_live"), sum_int(extraction, "f_live")),
        FMedianSeconds=f"{median(fast_s):.1f}" if fast_s else "--",
        FUnknownNodes=sum_int(extraction, "f_unknown"),
    )
    counts.update({key: tex_integer(value) if isinstance(value, int) and value >= 10000 else value
                   for key, value in fast.items()})
    return counts, table(after_ld, witness_row), table(selected, extraction_row, names=SUITES)


def cycle_figure_row(family, rows):
    raw = sum_int(rows, "cyc_classes_raw")
    after_ld = sum_int(rows, "cyc_classes_after_ld")
    upper = sum(map(residual_upper, rows))
    scale = 10**6
    parts = [round(100 * scale * count / raw) for count in (raw - after_ld, after_ld - upper)]
    # Keep the displayed residual fraction an upper bound after rounding.
    parts.append((100 * scale * upper + raw - 1) // raw)
    largest = 0 if parts[0] >= parts[1] else 1
    parts[largest] += 100 * scale - sum(parts)
    return (family, SUITES[family] if family != "all" else "All",
            *(f"{count / scale:.6f}" for count in parts))


def plotted_time(row, stage):
    return row[stage + "_s"] if row[stage + "_status"] == "OPTIMAL" else "120"


def write_figure_data(filename, header, rows):
    path = ROOT / "paper/figures/data"
    path.mkdir(parents=True, exist_ok=True)
    output = path / filename
    tmp = output.with_suffix(".csv.tmp")
    with tmp.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header.split())
        writer.writerows(rows)
    tmp.replace(output)


def write_cycle_figure(extraction):
    cyclic = [r for r in extraction if int(r["cyc_classes_raw"])]
    families = sorted({r["family"] for r in cyclic})
    cycles = [cycle_figure_row(family, [r for r in cyclic if r["family"] == family])
              for family in families] + [cycle_figure_row("all", cyclic)]
    write_figure_data("fig_cycles.csv", "family label ld rcd residual_ub", cycles)


def figure_data(extraction, scaling):
    write_cycle_figure(extraction)
    identity = lambda row: (row["family"], row["name"])
    solve = [r for r in extraction if r["e0_status"] and r["e1_status"]]
    g1 = [(*identity(r), plotted_time(r, "e0"), plotted_time(r, "e1"),
           r["e0_status"], r["e1_status"]) for r in solve]
    g2 = [(*identity(r), plotted_time(r, "e0"), plotted_time(r, "e2"))
          for r in solve if r["e2_status"]]
    scc = [(*identity(r), r["L"], r["ld_scc_s"]) for r in scaling]
    whole = [(*identity(r), r["L"], r["ld_whole_s"]) for r in scaling if r["whole_status"] == "ok"]
    outputs = (
        ("fig_solve_g1.csv", "family name t0 t1 status0 status1", g1),
        ("fig_solve_g2.csv", "family name t0 t2", g2),
        ("fig_scaling.csv", "family name L scc", scc),
        ("fig_scaling_whole.csv", "family name L whole", whole),
    )
    for filename, header, rows in outputs:
        write_figure_data(filename, header, rows)


def fragments():
    from experiments.extraction_study import UPTIME, normalized_csv_rows

    paths = [ROOT / "experiments" / name for name in DATA_FILES]
    if not all(path.is_file() for path in paths):
        return {}, [], []
    extraction, lossy, scaling = (read_rows(path) for path in paths)
    extraction = normalized_csv_rows(extraction)
    uptime = load_at_launch(UPTIME) if UPTIME.is_file() else int((PROVENANCE / "solver-load.txt").read_text())
    counts, witness, exact = summarize(extraction, lossy, scaling, uptime)
    figure_data(extraction, scaling)
    macros = [rf"\expandafter\def\csname ext@{bench_name(row)}@{key}\endcsname{{{value}}}"
              for row in extraction for key, value in row.items() if key not in NON_NUMERIC]
    return counts, macros, [("witness_table.tex", witness), ("extraction_table.tex", exact)]
