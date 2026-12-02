"""Generate the per-benchmark pruning table and refresh related paper data."""
import argparse
import csv
from pathlib import Path
import re
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.run_experiments import benchmark_table, tex_integer, tex_row, tex_text, write_tex


SUITES = {
    "boolE": "BoolE", "diospyros": "Diospyros", "esyn": "E-Syn",
    "flexc": "FlexC", "impress": "IMpress", "maxsat": "MaxSAT",
    "morphic": "E-morphic", "rover": "Rover", "tensat": "Tensat",
}
CSV_ORDER = ("boolE", "esyn", "morphic", "impress", "maxsat", "diospyros", "flexc", "rover", "tensat")
LEFT = ("boolE", "esyn", "morphic", "impress", "tensat")
RIGHT = ("flexc", "rover", "diospyros", "maxsat")
SUITE_DETAILS = {
    "boolE": ("boole", "Boolean reasoning and logic synthesis"),
    "esyn": ("esyn", "logic synthesis"),
    "morphic": ("emorphic", "logic synthesis"),
    "impress": ("impress", "FPGA high-level synthesis"),
    "tensat": ("tensat", "tensor graph optimization"),
    "flexc": ("flexc", "CGRA mapping"),
    "rover": ("rover", "datapath synthesis"),
    "diospyros": ("diospyros", "DSP vectorization"),
    "maxsat": ("smoothe", "maximum satisfiability"),
}
FIELDS = ("suite short family name classes nodes ld rcd rcd_exact kept reduction_pct "
          "cyc_g cyc_g1 res_lb res_ub res_exact acyclic_after").split()
DIOSPYROS_NAMES = {
    "simple_vec_add_root_7": "vaddr7",
    "vector_mac_just_mul_or_zero_root_14": "vmjmzr14",
    "vector_variadic_add_mac_root_23": "vvamr23",
    "vector_pairwise_mac_root_23": "vpmr23",
    "vector_mac_root_21": "vmacr21",
    "vector_matrix_multiply_2x2_2x2_root_21": "vmm22r21",
    "vector_matrix_multiply_2x2_2x2_explicit_get_root_26": "vmm22r26",
    "spec.rkt_root_26": "specr26",
    "vector_2d_conv_2x2_2x2_root_36": "vcv22r36",
    "vector_matrix_multiply_2x3_3x3_root_58": "vmm23r58",
    "vector_2d_conv_3x3_3x3_root_168": "vcv33r168",
    "direct_recexpr_2_root_18": "drcr2r18",
    "direct_recexpr_root_18": "drcr18",
}
MAXSAT_NAMES = {
    "maxcut-140-630-0.7-39": "maxcut39", "maxcut-140-630-0.7-1": "maxcut1",
    "s2v140c2600-1": "s2v1", "s2v140c2600-3": "s2v3",
    "hamming6-2.clq": "hamming6", "johnson8-4-4.clq": "johnson8",
}
ROVER_NAMES = (
    (r"box_filter_(\d+)iteration_egraph", "box{}r"),
    (r"fir_8_tap_(\d+)iteration_egraph", "fir8t{}r"),
    (r"mcm_3_7_21_original_(\d+)iteration_egraph", "mcm37{}r"),
)
ACYCLIC_SYMBOLS = {"na": "--", "yes": r"\checkmark", "no": r"$\times$", "unknown": "Unresolved"}


def short_name(family, filename):
    suffix = ".rename.json"
    name = filename[:-len(suffix)] if filename.endswith(suffix) else filename
    if family in {"esyn", "morphic", "tensat"}:
        return name
    if family == "boolE" and re.fullmatch(r"mul\d+(?:_map)?", name):
        return name.replace("_map", "map")
    if family == "impress" and name in {"mul512", "mul1024", "large_mul2048"}:
        return "mul2048" if name == "large_mul2048" else name
    if family == "flexc" and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", name):
        return "flexc_" + name[:2]
    if family == "rover":
        for pattern, template in ROVER_NAMES:
            match = re.fullmatch(pattern, name)
            if match:
                return template.format(match[1])
    if family == "diospyros" and name in DIOSPYROS_NAMES:
        return DIOSPYROS_NAMES[name]
    if family == "maxsat" and name in MAXSAT_NAMES:
        return MAXSAT_NAMES[name]
    raise ValueError(f"No paper short name for {family}/{filename}")


def full_row(benchmark, extraction):
    family, name = benchmark["family"], benchmark["name"]
    nodes, ld = (int(benchmark[key]) for key in ("nodes", "ld"))
    cyc_g, cyc_g1 = (int(benchmark[key]) for key in ("cyc_classes_raw", "cyc_classes_after_ld"))
    proved_rcd = sum(int(extraction.get(key) or 0) for key in ("f_rcd_unreach", "f_rcd_context"))
    fast_exact = extraction.get("f_exact") == "1"
    if benchmark["levelizable"] == "1":
        rcd, rcd_exact = int(benchmark["rcd"]), 1
    elif fast_exact:
        rcd, rcd_exact = proved_rcd, 1
    else:
        rcd, rcd_exact = max(int(benchmark["rcd_unreachable_lb"] or 0), proved_rcd), 0
    if cyc_g1 == 0:
        lower = upper = 0
    elif extraction.get("f_live", "") != "":
        lower, upper = (int(extraction[key]) for key in ("res_lb_classes", "res_ub_classes"))
        assert not fast_exact or lower == upper, (family, name)
    else:
        lower, upper = 0, cyc_g1

    assert 0 <= ld + rcd <= nodes and 0 <= lower <= upper <= cyc_g1 <= cyc_g, (family, name)
    if not cyc_g:
        acyclic = "na"
    elif not upper:
        acyclic = "yes"
    elif lower:
        acyclic = "no"
    else:
        acyclic = "unknown"
    return dict(
        suite=SUITES[family], short=short_name(family, name), family=family, name=name,
        classes=int(benchmark["classes"]), nodes=nodes, ld=ld, rcd=rcd, rcd_exact=rcd_exact,
        kept=nodes - ld - rcd, reduction_pct=100 * (ld + rcd) / nodes,
        cyc_g=cyc_g, cyc_g1=cyc_g1, res_lb=lower, res_ub=upper,
        res_exact=int(lower == upper), acyclic_after=acyclic,
    )


def full_rows(benchmarks, extraction):
    indexed = {(row["family"], row["name"]): row for row in extraction}
    benchmark_keys = {(row["family"], row["name"]) for row in benchmarks}
    assert len(benchmarks) == len(benchmark_keys) == len(extraction) == len(indexed) == 87
    assert indexed.keys() == benchmark_keys
    rows = [full_row(row, indexed[row["family"], row["name"]]) for row in benchmarks]
    assert len({row["short"] for row in rows}) == 87
    order = {family: i for i, family in enumerate(CSV_ORDER)}
    return sorted(rows, key=lambda row: (order[row["family"]], row["nodes"], row["short"]))


def format_reduction(nodes, removed, exact):
    if exact:
        return f"{100 * removed / nodes:.1f}"
    # Round a displayed lower bound down to keep the inequality valid.
    tenth_percent = 1000 * removed // nodes
    return rf"$\geq${tenth_percent / 10:.1f}"


def format_residual(lower, upper):
    start = tex_integer(lower)
    return start if lower == upper else start + "--" + tex_integer(upper)


def format_total(label, rows):
    nodes, ld, rcd, cyc_g, cyc_g1, lower, upper = (
        sum(row[key] for row in rows)
        for key in ("nodes", "ld", "rcd", "cyc_g", "cyc_g1", "res_lb", "res_ub")
    )
    exact = all(row["rcd_exact"] for row in rows)
    cyclic = sum(row["cyc_g"] > 0 for row in rows)
    acyclic = sum(row["acyclic_after"] == "yes" for row in rows)
    prefix = "" if exact else r"$\geq$"
    return tex_row([
        rf"\textit{{{label}}}", tex_integer(nodes), tex_integer(ld), prefix + tex_integer(rcd),
        format_reduction(nodes, ld + rcd, exact), tex_integer(cyc_g), tex_integer(cyc_g1),
        format_residual(lower, upper), f"{tex_integer(acyclic)}/{tex_integer(cyclic)}" if cyclic else "--",
    ])


def format_body(rows, families, *, include_grand_total=False):
    lines = []
    for family in families:
        if lines:
            lines.append(r"\midrule")
        key, domain = SUITE_DETAILS[family]
        title = rf"\textbf{{{SUITES[family]}}}~\cite{{{key}}}: {domain}"
        lines.append(rf"\multicolumn{{9}}{{@{{}}l}}{{{title}}} \\")
        group = sorted((row for row in rows if row["family"] == family),
                       key=lambda row: (row["nodes"], row["short"]))
        for row in group:
            nodes, ld, rcd = (row[key] for key in ("nodes", "ld", "rcd"))
            exact = row["rcd_exact"]
            if exact:
                rcd_cell = tex_integer(rcd)
            else:
                rcd_cell = r"$\geq$" + tex_integer(rcd)
            lines.append(tex_row([
                tex_text(row["short"]), tex_integer(nodes), tex_integer(ld),
                rcd_cell, format_reduction(nodes, ld + rcd, exact),
                tex_integer(row["cyc_g"]), tex_integer(row["cyc_g1"]),
                format_residual(row["res_lb"], row["res_ub"]),
                ACYCLIC_SYMBOLS[row["acyclic_after"]],
            ]))
        lines.extend([r"\cmidrule(l){2-9}", format_total("Total", group)])
    if include_grand_total:
        lines.extend([r"\midrule", format_total(f"All {len(rows)}", rows)])
    return lines


def write_bodies(rows):
    paper = ROOT / "paper"
    write_tex(paper / "full_table_left.tex", format_body(rows, LEFT))
    write_tex(paper / "full_table_right.tex", format_body(rows, RIGHT, include_grand_total=True))


def summary(rows):
    maximum = max(rows, key=lambda row: row["reduction_pct"])
    cyclic = [row for row in rows if row["cyc_g"]]
    nasrnn, = (row for row in rows if (row["family"], row["short"]) == ("tensat", "nasrnn"))
    return dict(
        FullRCDExact=sum(row["rcd_exact"] for row in rows),
        FullAcyclicAfter=sum(row["acyclic_after"] == "yes" for row in rows),
        FullAcyclicAfterLD=sum(row["cyc_g1"] == 0 for row in cyclic),
        FullResidualCertified=sum(row["acyclic_after"] == "no" for row in rows),
        FullUnknown=sum(row["acyclic_after"] == "unknown" for row in rows),
        FullMedianReduction=f"{median(row['reduction_pct'] for row in rows):.1f}",
        FullMaxReduction=f"{maximum['reduction_pct']:.1f}",
        FullMaxReductionName=tex_text(maximum["suite"] + "/" + maximum["short"]),
        FullCyclicMedianReduction=f"{median(row['reduction_pct'] for row in cyclic):.1f}",
        NasRnnCyclicAfterLD=nasrnn["cyc_g1"],
        NasRnnRootDead=nasrnn["rcd"],
        NasRnnRootLive=nasrnn["kept"],
    )


def update_summary(path, macros):
    lines = path.read_text().splitlines()
    remaining = macros.copy()
    for i, line in enumerate(lines):
        command = re.match(r"\\newcommand\{\\([A-Za-z]+)\}", line)
        if command and command[1] in remaining:
            name = command[1]
            lines[i] = rf"\newcommand{{\{name}}}{{{remaining.pop(name)}}}"
    lines.extend(rf"\newcommand{{\{name}}}{{{value}}}" for name, value in remaining.items())
    write_tex(path, lines)


def main(*, table_only=False):
    from experiments.study_fragments import read_rows

    benchmarks = read_rows(ROOT / "experiments/benchmarks.csv")
    original = read_rows(ROOT / "experiments/extraction.csv")
    if table_only:
        write_bodies(full_rows(benchmarks, original))
        return

    from experiments.extraction_study import normalized_csv_rows
    from experiments.run_experiments import write_csv
    from experiments.study_fragments import extraction_row, optimization_macros, table, write_cycle_figure

    extraction = normalized_csv_rows(original)
    if extraction != original:
        write_csv("extraction.csv", extraction, list(extraction[0]))
    rows = full_rows(benchmarks, extraction)
    paper = ROOT / "paper"
    path = paper / "figures/data/full_table.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".csv.tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)
    write_bodies(rows)
    write_tex(paper / "benchmark_table.tex", benchmark_table(benchmarks))
    write_cycle_figure(extraction)
    selected = [row for row in extraction if row["subset"] == "S-solve"]
    write_tex(paper / "extraction_table.tex", table(selected, extraction_row, names=SUITES))
    update_summary(paper / "results_summary.tex", {**summary(rows), **optimization_macros(selected)})
    print(f"Full table verified 87 distinct short names and wrote {len(rows)} rows.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table-only", action="store_true", help="write only the two table bodies")
    main(table_only=parser.parse_args().table_only)
