# Eclear

Research artifact for **Not All E-Graph Cycles Are Equal: Identifying Removable Cycles for Extraction**. The paper asks which cycles in an e-graph can be removed without losing any legal directed acyclic graph (DAG) extraction. The implementation maps e-nodes to arcs in a directed B-hypergraph and uses reachability to identify two kinds of dead e-nodes. A local-dead e-node cannot occur in any extraction rooted at its own e-class. A root-context-dead e-node is locally extractable but cannot occur in any extraction from the designated root. Cycles that survive both filters require an acyclicity constraint during extraction.

The repository includes implementations, regression tests, the CSV snapshots used by the paper, and the LaTeX manuscript with its vector figures.

## Quick reproduction

Use Bash and a 64-bit Python with a wheel for OR-Tools 9.12.4544. CPython 3.10 on Linux works for this workflow. The archived small-graph census records CPython 3.8.20. The synthetic inputs and the archived result tables are included in the repository.

```bash
git clone https://github.com/ZenuSunB/Eclear.git
cd Eclear
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
./reproduce.sh quick
./reproduce.sh tables
```

Each command creates a fresh directory under `.reproductions/` and prints its path. Set `ECLEAR_OUTPUT` to store runs elsewhere, or set `PYTHON` to use another Python executable.

| Command | What it reproduces | Main outputs within the run directory |
| --- | --- | --- |
| `./reproduce.sh quick` | Unit tests, exhaustive extraction checks and root-witness validation on 1,062 generated e-graphs, and the small-graph loss of solutions under depth-first cycle breaking | `experiments/results.csv`, `experiments/cover.csv`, `experiments/lossy_small.csv` |
| `./reproduce.sh tables` | Paper tables, numeric macros, and plot data from the committed CSV snapshots | `paper/*.tex`, `paper/figures/data/*.csv` |
| `./reproduce.sh paper` | The manuscript and its vector figures, using the archived results | `paper/main.pdf`, `paper/figures/*.pdf` |
| `./reproduce.sh pilot` | The solver comparison and root-witness checks on the five smallest solver-eligible XEG inputs | `experiments/extraction_pilot.csv` |
| `./reproduce.sh full` | Synthetic checks, the complete XEG census, the exact extraction study, follow-up root-witness classifications, and the pruning-time comparison | Fresh census, extraction and timing CSVs, TeX fragments, and plot data |

The synthetic suite contains 5 motivating graphs, 33 parameterized graphs, 24 graphs from equality saturation, and 1,000 seeded random graphs. It checks equality of the legal extraction sets before and after pruning, compares exact support against two enumeration methods, and checks the B-hyperpath correspondence on tractable instances. The run also checks a depth-first-search cycle-breaking baseline that can discard legal solutions.

## Real benchmark data

The real experiments use the 87 extraction-gym JSON graphs in the XEG benchmark suite. Fetch the revision below and unpack the six large BoolE inputs with XEG's own dataset helper. Allow approximately 1.2 GiB for the unpacked inputs, plus space for the checkout and experiment results. The [pinned XEG dataset documentation](https://github.com/Yi-Huaaa/XEG/blob/eee0e116df23fab5e7ab2ceee36649b568cdb29b/dataset/README.md) records the benchmark sources and licenses.

```bash
git init ../XEG
git -C ../XEG fetch --depth=1 https://github.com/Yi-Huaaa/XEG.git eee0e116df23fab5e7ab2ceee36649b568cdb29b
git -C ../XEG checkout --detach FETCH_HEAD
python ../XEG/scripts/prepare_input.py --dataset ../XEG/dataset

ECLEAR_DATASET=../XEG/dataset ./reproduce.sh pilot
ECLEAR_DATASET=../XEG/dataset ./reproduce.sh full
```

Both real-data modes check the family names, filenames, and byte sizes against the archived census. The dataset is accessed read-only by the experiments. The full run can take several hours. The census uses up to six processes with a 30-minute limit per input. The solver study compares the original graph with the locally pruned graph and, where applicable, the fully pruned acyclic graph. Each exact extraction uses six CP-SAT workers, seed 0, and a 120-second limit. Root-witness classification starts with 64 sampled orders and up to 600 seconds per graph in the solver subset. The follow-up pass uses 256 orders and allows up to an hour per graph with unresolved cyclic-class bounds. The whole-graph pruning timing has a 600-second limit per eligible input.

The committed `extraction_round1.csv` and `extraction.csv` preserve the initial and follow-up measurements reported in the paper. The run records verified feasible extractions, solver-reported optimality, timeouts, and unresolved classifications. Solver statuses and timings near the limits may vary with CPU load and parallel search. The follow-up pass revisits unresolved cases from the fresh run, so the candidate set can differ from the historical run. The recorded checks for the E-Syn `i7` solver discrepancy are in [experiments/provenance/i7-reruns.csv](experiments/provenance/i7-reruns.csv).

## Build the manuscript

The paper was compiled with TeX Live 2026. A full installation provides the ACM `acmart` class, BibTeX, `latexmk`, TikZ, PGFPlots, `preview`, and `pdfjam`. The following command regenerates the figures and builds the manuscript.

```bash
./reproduce.sh paper
```

You can use an [Island of TeX container](https://github.com/islandoftex/texlive) for this step. Set `ECLEAR_TEX_IMAGE` to a local full TeX Live 2026 image or another compatible TeX Live image. Set `ECLEAR_BUILD_PAPER=1` with the `full` command to build the newly generated results in the same run.

For a standard LaTeX or Overleaf build, open `paper/main.tex` as the main document. It includes the four checked-in vector PDFs directly. After changing figure code, figure numbering referenced inside a graphic, or plot data, run the paper build to regenerate the graphics.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/egraph.py` and `src/hypergraph.py` | E-graph data model, class dependency graph, and directed B-hypergraph reachability |
| `src/semantic_pruning.py` | Whole-graph and strongly connected component (SCC) local pruning, plus exact root-context pruning |
| `src/exhaustive_oracle.py` and `src/eqsat.py` | Independent extraction enumerators and the equality-saturation fixture generator |
| `src/exact_extract.py`, `src/witness_fast.py`, and `src/cycle_break.py` | CP-SAT extraction, root-context classification with witnesses, and the depth-first-search baseline |
| `experiments/` | Experiment drivers, archived measurements, and manuscript data generators |
| `tests/` | Tests for the extraction semantics, pruning, solver models, and result aggregation |
| `paper/` | LaTeX source, references, table fragments, and vector figures |
