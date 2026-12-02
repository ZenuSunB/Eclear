#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
mode=${1:-quick}

usage() {
    cat <<'USAGE'
Usage: ./reproduce.sh [quick|tables|paper|pilot|nasrnn|full]

  quick   Run the unit tests and reproduce the 1,062 synthetic checks.
  tables  Regenerate LaTeX fragments and plot data from the recorded CSV files.
  paper   Regenerate the archived figures and compile the paper with TeX Live.
  pilot   Rerun exact extraction and witness checks on the five smallest eligible inputs.
  nasrnn  Rerun the exact root-context follow-up on the pinned Tensat nasrnn input.
  full    Rerun the synthetic and real-benchmark experiments and regenerate the tables.

Set ECLEAR_DATASET to the prepared XEG dataset for pilot, nasrnn or full.
Set ECLEAR_OUTPUT to place run directories outside .reproductions/.
Set PYTHON to select the Python interpreter, or ECLEAR_TEX_IMAGE for a TeX Live Docker image.
Set ECLEAR_BUILD_PAPER=1 to compile the regenerated paper during a full run.
USAGE
}

if (( $# > 1 )); then
    usage >&2
    exit 2
fi
case "$mode" in
    -h|--help) usage; exit 0 ;;
    quick|tables|paper|pilot|nasrnn|full) ;;
    *) usage >&2; exit 2 ;;
esac

if [[ "$mode" != paper ]]; then
    python_bin=$(command -v "${PYTHON:-python3}")
    if [[ "$python_bin" != /* ]]; then
        python_bin="$PWD/$python_bin"
    fi
    export PYTHONHASHSEED=0
    unset PYTHONOPTIMIZE
    if ! "$python_bin" -c 'import ortools; print("OR-Tools", ortools.__version__)'; then
        printf 'Install dependencies with %s -m pip install -r %s/requirements.txt\n' "$python_bin" "$root" >&2
        exit 1
    fi
fi

if [[ "$mode" == pilot || "$mode" == nasrnn || "$mode" == full ]]; then
    dataset=${ECLEAR_DATASET:-"$root/dataset"}
    if [[ ! -d "$dataset" ]]; then
        printf 'Set ECLEAR_DATASET to the prepared XEG dataset. See README.md.\n' >&2
        exit 2
    fi
    ECLEAR_DATASET=$(cd -- "$dataset" && pwd -P)
    export ECLEAR_DATASET
fi

output_base=${ECLEAR_OUTPUT:-"$root/.reproductions"}
mkdir -p -- "$output_base"
output_base=$(cd -- "$output_base" && pwd -P)
run_dir=$(mktemp -d "$output_base/$mode.XXXXXXXX")
printf 'Run directory: %s\n' "$run_dir"
cp -R -- "$root/src" "$root/tests" "$root/experiments" "$root/paper" "$run_dir/"
cd -- "$run_dir"

synthetic_checks() {
    "$python_bin" -m unittest discover -s tests -v
    "$python_bin" -m experiments.run_experiments --small-only
    "$python_bin" -m experiments.extraction_study --check-small
    "$python_bin" -m experiments.lossy_small
}

render_tables() {
    "$python_bin" -m experiments.run_experiments --from-csv
    "$python_bin" -m experiments.full_table
}

build_paper() (
    cd -- "$run_dir/paper"
    tex_command=()
    if [[ -n "${ECLEAR_TEX_IMAGE:-}" ]]; then
        tex_command=(docker run --rm --network none -u "$(id -u):$(id -g)"
                     -v "$PWD:/work" -w /work -i "$ECLEAR_TEX_IMAGE")
    fi
    "${tex_command[@]}" sh -eu <<'TEX'
for tool in latexmk pdflatex pdfjam; do
    command -v "$tool" >/dev/null || { printf 'Missing TeX Live command: %s\n' "$tool" >&2; exit 1; }
done
pdflatex -halt-on-error -interaction=nonstopmode -jobname=figure-labels figures/export.tex
pdflatex -halt-on-error -interaction=nonstopmode -jobname=figure-pages \
    '\def\CropPaperFigures{}\input{figures/export.tex}'
page=1
for figure in semantic_cycles cycle_kinds hypernetwork experiments; do
    pdfjam --fitpaper true --outfile "figures/$figure.pdf" figure-pages.pdf "$page"
    page=$((page + 1))
done
latexmk -pdf -g -halt-on-error -interaction=nonstopmode main.tex
TEX
)

case "$mode" in
    quick) synthetic_checks ;;
    tables) render_tables ;;
    paper) build_paper ;;
    pilot) "$python_bin" -m experiments.extraction_study --pilot ;;
    nasrnn)
        "$python_bin" -m experiments.nasrnn_support
        render_tables
        ;;
    full)
        "$python_bin" -c 'from experiments.extraction_study import read_benchmarks; read_benchmarks()'
        synthetic_checks
        "$python_bin" -m experiments.benchmarks
        "$python_bin" -m experiments.extraction_study
        cp -- experiments/extraction.csv experiments/extraction_round1.csv
        "$python_bin" -m experiments.refine_classification
        "$python_bin" -m experiments.nasrnn_support
        "$python_bin" -m experiments.scaling
        render_tables
        if [[ "${ECLEAR_BUILD_PAPER:-0}" == 1 ]]; then
            build_paper
        fi
        ;;
esac
printf 'Completed %s. Results are in %s\n' "$mode" "$run_dir"
