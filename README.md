# Eclear

**Lossless cycle pruning for e-graph extraction**

Research artifact for *Not All E-Graph Cycles Are Equal: Identifying Removable Cycles for Extraction*. Eclear identifies which cycles can be removed from an e-graph while preserving every legal directed acyclic graph (DAG) extraction.

[Paper source](paper/main.tex) · [Quick start](#quick-start) · [Experimental results](#experimental-results) · [Full reproduction](#reproduce-the-xeg-experiments)

An e-class groups equivalent expressions. During extraction, the solver chooses one e-node, an operator with its child classes, for each class needed by the output. Equality saturation can create cycles in the class dependency graph, but the dependency graph alone cannot tell whether a legal extraction can use the e-nodes that create a cycle.

[![Three e-graphs with the same apparent cycle. In the first two, f(B) is crossed out for different reasons. In the third, each direction appears in a different legal extraction.](docs/figures/cycle-semantics.png)](paper/figures/semantic_cycles.pdf)

*Paper Figure 1. The same cycle between classes A and B can arise from a locally unusable e-node, from an e-node unusable at the designated root, or from a genuine choice between two legal extractions.*

## Quick start

Use Bash and a 64-bit Python with the OR-Tools 9.12.4544 and Python-SAT wheels. The commands below were tested with CPython 3.10 on Linux. The quick run generates its inputs locally.

```bash
git clone https://github.com/ZenuSunB/Eclear.git
cd Eclear
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
./reproduce.sh quick
```

The quick run tests the graph and solver implementations, checks that pruning preserves complete extraction sets on 1,062 generated e-graphs, and measures the loss of solutions under depth-first cycle breaking. Each run writes to a fresh directory under `.reproductions/` and prints its path. Set `ECLEAR_OUTPUT` to change the output location or `PYTHON` to select an interpreter.

## How pruning works

Eclear represents each e-node as a directed hyperarc from its child classes to its own class. Minimal B-hyperpaths from the source to the designated root correspond to legal DAG extractions. This representation lets the two pruning passes test whether an e-node can participate in an extraction.

| Pass | What it removes |
| --- | --- |
| **Local pruning** | An e-node is *local-dead* if no legal extraction uses it even when its own class is the root. |
| **Root-context pruning** | An e-node is *root-context-dead* if it is locally usable but absent from every legal extraction of the designated root. |

A cycle that survives both passes is *residual*. Breaking it solely by deleting e-nodes would discard at least one legal extraction. The implementation includes exact local pruning, exact root-context pruning for acyclic inputs, and witness-based classification with explicit solver limits for larger cyclic inputs.

[![Six panels trace an example from the e-graph and its class dependency graph through a B-hypergraph representation, local pruning, and root-context pruning.](docs/figures/pruning-pipeline.png)](paper/figures/hypernetwork.pdf)

*Paper Figure 3. Local pruning removes the B–C cycle, then root-context pruning removes the A–B cycle. The resulting acyclic graph has the same two legal extractions as the original.*

## Experimental results

| Experiment | Result |
| --- | --- |
| **Extraction preservation** | The complete sets of legal extractions agreed before and after both passes on all **1,062** generated e-graphs. |
| **Real benchmark cycles** | Of the **70** cyclic graphs in the 87-graph XEG suite, **12** became acyclic after pruning and **58** had certified residual cycles. |
| **Exact extraction model size** | Across the 87 XEG graphs, local pruning reduced the number of conditional acyclicity constraints from **2,389,023** to **981,657**, a **58.9%** reduction. |

[![Three plots show the breakdown of cyclic classes by benchmark suite, exact solve times before and after pruning, and local pruning time versus input size.](docs/figures/benchmark-results.png)](paper/figures/experiments.pdf)

*Paper Figure 4. The left panel shows the shares removable at each stage and the share that may remain cyclic. The middle panel compares solve time on the original graph with the locally pruned graph G₁ and, where it is acyclic, the fully pruned graph G₂. Runs without an optimal solver status are plotted at the 120-second limit, marked by dotted lines. The right panel compares the strongly connected component (SCC) implementation of local pruning with completed whole-graph runs.*

The effect on solve time varied across inputs. For the 48 cases where CP-SAT reported optimality both before and after local pruning, the median ratio of original to pruned solve time was 1.17. The results come from single runs on a shared machine. The underlying results are in [the generated-graph results](experiments/results.csv), [the extraction study](experiments/extraction.csv), and [the benchmark table data](paper/figures/data/full_table.csv).

## Reproduction commands

| Command | Runs or regenerates | Outputs within the run directory |
| --- | --- | --- |
| `./reproduce.sh quick` | Unit tests, exhaustive extraction and witness checks, and the depth-first baseline on generated inputs | `experiments/results.csv`, `experiments/cover.csv`, `experiments/lossy_small.csv` |
| `./reproduce.sh tables` | Tables, numeric macros, and plot data from the archived CSVs | `paper/*.tex`, `paper/figures/data/*.csv` |
| `./reproduce.sh paper` | The manuscript and its vector figures from the archived artifacts | `paper/main.pdf`, `paper/figures/*.pdf` |
| `./reproduce.sh pilot` | Exact extraction and witness classification on the five smallest solver-eligible XEG inputs | `experiments/extraction_pilot.csv` |
| `./reproduce.sh nasrnn` | Exact root-context follow-up on the pinned Tensat `nasrnn` graph | `experiments/extraction.csv`, `experiments/provenance/nasrnn-root-support.csv`, regenerated tables |
| `./reproduce.sh full` | Generated-graph checks, the 87-graph census, exact extraction, follow-up witness classification, and pruning-time measurements | New experimental CSVs, LaTeX fragments, and plot data |

The generated suite includes 5 motivating cases, 33 parameterized graphs, 24 graphs from equality saturation, and 1,000 seeded random graphs. Two independent extraction enumerators and small B-hyperpath checks validate the pruning at the level of individual solutions. The archived generated-graph census records CPython 3.8.20.

### Reproduce the XEG experiments

The real experiments use the 87 extraction-gym JSON graphs from the XEG benchmark suite. Check out the pinned revision and unpack the six large BoolE inputs with the upstream helper. Allow approximately 1.2 GiB for the unpacked inputs, plus space for the checkout and results. Benchmark sources and licenses are listed in the [XEG dataset documentation](https://github.com/Yi-Huaaa/XEG/blob/eee0e116df23fab5e7ab2ceee36649b568cdb29b/dataset/README.md).

```bash
git init ../XEG
git -C ../XEG fetch --depth=1 https://github.com/Yi-Huaaa/XEG.git eee0e116df23fab5e7ab2ceee36649b568cdb29b
git -C ../XEG checkout --detach FETCH_HEAD
python ../XEG/scripts/prepare_input.py --dataset ../XEG/dataset

ECLEAR_DATASET=../XEG/dataset ./reproduce.sh pilot
ECLEAR_DATASET=../XEG/dataset ./reproduce.sh nasrnn
ECLEAR_DATASET=../XEG/dataset ./reproduce.sh full
```

The pilot and full runs check the family names, filenames, and byte sizes against the archived census and read the inputs in place. The full run can take several hours. The census uses up to six processes and allows 30 minutes per input. Each exact extraction uses six CP-SAT workers, seed 0, and a 120-second limit. In the solver subset, initial root-context classification samples 64 orders and allows up to 600 seconds per graph. The first follow-up uses 256 orders and allows up to an hour per graph with unresolved cyclic-class bounds. The targeted `nasrnn` run checks the input SHA-256 and computes exact root support by contracting forced choices and testing the remaining e-nodes with SAT. It certifies 3,120 root-context-dead e-nodes and an acyclic graph on the 54,080 root-live e-nodes. The whole-graph local pruning comparison allows 600 seconds per eligible input.

The archived [initial extraction results](experiments/extraction_round1.csv), [follow-up results](experiments/extraction.csv), and [`nasrnn` support check](experiments/provenance/nasrnn-root-support.csv) preserve the measurements used in the paper. New runs may differ in timing, solver status near a time limit, and the set of cases selected for follow-up. The checks for the reported E-Syn `i7` optimum discrepancy are recorded in [the solver reruns CSV](experiments/provenance/i7-reruns.csv).

### Build the manuscript

The manuscript was compiled with a full TeX Live 2026 installation, including the ACM `acmart` class, BibTeX, `latexmk`, TikZ, PGFPlots, `preview`, and `pdfjam`.

```bash
./reproduce.sh paper
```

Set `ECLEAR_TEX_IMAGE` to use a compatible full TeX Live Docker image. Set `ECLEAR_BUILD_PAPER=1` with `full` to build the manuscript from the newly generated data in the same run. Full TeX Live container images are available from [Island of TeX](https://github.com/islandoftex/texlive).

For a standard LaTeX or Overleaf build, set `paper/main.tex` as the main document. It includes the four checked-in vector PDFs directly. Run the paper build after changing the figure sources, figure numbers referenced inside the graphics, or plot data.

## Repository layout

| Path | Contents |
| --- | --- |
| [`src/`](src/) | E-graph and B-hypergraph data structures, semantic pruning, extraction oracles, CP-SAT models, and the depth-first baseline |
| [`experiments/`](experiments/) | Experiment drivers, archived results, and manuscript data generators |
| [`tests/`](tests/) | Tests for graph semantics, pruning, extraction, and result aggregation |
| [`paper/`](paper/) | LaTeX manuscript, references, tables, and original vector figures |
