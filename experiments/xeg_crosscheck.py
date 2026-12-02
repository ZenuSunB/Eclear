"""Compare the proven optima in experiments/extraction.csv with the ILP* optima of XEG.

XEG (ASPLOS 2027) reports, in its Table 8, the final cost found by an ILP solver for every
benchmark e-graph; values marked with a dagger are best feasible solutions, not proven optima.
This script extracts that column from the text of the XEG PDF (via `pdftotext -layout`) and
compares it with every stage (E0 on G, E1 on G1, E2 on G2) that CP-SAT solved to optimality.

Usage:
    python3 experiments/xeg_crosscheck.py <path to the XEG PDF>
"""
import csv
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.full_table import short_name  # noqa: E402


def xeg_ilp_optima(pdf):
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True,
                          capture_output=True, text=True).stdout
    start = text.index("Table 8. Performance comparison")
    end = text.index("Overall Avg. runtime ratio", start)
    optima = {}
    for line in text[start:end].splitlines():
        tokens = line.split()
        for k, token in enumerate(tokens):
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", token):
                continue
            # name, #e-classes, #e-nodes, two degrees, five runtimes, five final costs
            numbers = tokens[k + 1:k + 15]
            if len(numbers) == 14 and all(re.fullmatch(r"[\d.]+†?|OOM", x) for x in numbers):
                optima[token] = numbers[12]  # final cost of ILP*
                break
    return optima


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    reported = xeg_ilp_optima(Path(sys.argv[1]))
    agree, disagree, skipped = [], [], []
    with (ROOT / "experiments/extraction.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row["subset"] != "S-solve":
                continue
            name = short_name(row["family"], row["name"])
            ours = {stage: round(float(row[stage + "_obj"])) for stage in ("e0", "e1", "e2")
                    if row.get(stage + "_status") == "OPTIMAL"}
            value = reported.get(name)
            if not ours or value is None or value.endswith("†") or value == "OOM":
                skipped.append(name)
            elif all(v == int(float(value)) for v in ours.values()):
                agree.append(name)
            else:
                disagree.append((name, value, ours))
    print(f"XEG Table 8 rows parsed: {len(reported)}")
    print(f"agree with XEG ILP*: {len(agree)}")
    print(f"disagree: {disagree}")
    print(f"skipped (no proven optimum on one side): {skipped}")


if __name__ == "__main__":
    main()
