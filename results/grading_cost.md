# What grading in a reconstruction costs

For each regime, every candidate's run in the reconstruction against the same candidate's run in the
real repository. Both times are the pytest command of the task's required tests alone, run with the
same interpreter, environment and harness and timed by `ghostrepo/runner.py` (`secs` in
`scripts/dyn_run.py`'s results); building a reconstruction, once per task and regime, and applying
the patch are not timed and not counted. `scripts/grading_cost.py` reads the raw results with
`scripts/recount_dyn.py`'s rules (the tasks graded, the candidates with a real verdict, the regimes
not left out of a task). No protocol named these figures in advance: they are a reading of the
published results after the fact.

What it shows:

* **A verdict costs about what the real run costs.** With whole functions of the verifier footprint
  and their static facts (`fp_both_funcs`), the median answered run took 1.05, 1.13, 1.09 and 1.14
  times as long as the same candidate's real run, on the development tasks and on held-out sets 1, 2
  and 3, the middle half of those runs between 0.84 and 1.35 times on the development tasks, 1.01
  and 1.23 on set 1, 0.98 and 1.32 on set 2, and 0.99 and 1.33 on set 3; in the whole-repository
  control the median is 1.00, 1.01, 1.03 and 1.06. The answered runs' total time was 1.10, 0.96,
  1.09 and 1.05 times that of their real runs.
* **Abstaining costs less.** From one failed trace (`trace_f0`) the median run took 0.72, 0.74, 0.93
  and 0.77 times its real run's time: most of those runs stop at an import ([why the grader
  abstains](abstention_kinds.md)).
* **These are short tests.** The real runs' median is 1.3, 0.7, 1.0 and 1.3 seconds, so the figures
  say little of long suites. The tasks ran four at a time on one machine, so every time also holds
  the others' load.

```
python -I scripts/grading_cost.py OUT/ results/<set>_tasks.json
```

over the raw results in `results/data/` (`<set>_tasks.json` is `heldout_tasks.json`,
`heldout2_tasks.json` or `heldout3_tasks.json`, and for the development run `audit_tasks.json`).
Columns: the candidates' runs and those stopped by the timeout or the storm guard; the ratio of each
run's time to its real run's, its median and quartiles, over every run; the runs the abstaining
grader answers and their ratio; the sum of the answered runs' times over the sum of their real runs'
times; and the median time of the real runs.

## development, frozen (`77d100a`)

| regime | runs | stopped | time over the real run's: median [quartiles] | answered | answered: median [quartiles] | answered, total time over real | real run, s: median |
|---|---:|---:|---|---:|---|---:|---:|
| `trace_f0` | 1,241 | 0 | 0.72 [0.37, 1.02] | 72 | 1.08 [0.89, 1.33] | 1.56 | 1.28 |
| `trace_f0_facts` | 1,241 | 0 | 0.72 [0.39, 1.04] | 72 | 1.09 [0.98, 1.31] | 1.19 | 1.28 |
| `trace_f1` | 1,241 | 0 | 0.74 [0.40, 1.02] | 62 | 1.00 [0.83, 1.14] | 0.87 | 1.28 |
| `trace_s0` | 1,241 | 0 | 0.69 [0.38, 1.00] | 48 | 1.11 [0.88, 1.27] | 0.88 | 1.28 |
| `trace_f0_files` | 1,241 | 0 | 0.79 [0.42, 1.09] | 203 | 1.00 [0.89, 1.17] | 1.09 | 1.28 |
| `stitch_all` | 1,241 | 0 | 0.76 [0.42, 1.08] | 242 | 1.00 [0.79, 1.16] | 0.90 | 1.28 |
| `stitch_files` | 1,241 | 0 | 0.79 [0.44, 1.08] | 308 | 0.96 [0.79, 1.16] | 0.92 | 1.28 |
| `fp_base` | 1,241 | 2 | 1.06 [0.82, 1.28] | 590 | 1.05 [0.82, 1.28] | 1.04 | 1.28 |
| `fp_gold` | 1,241 | 2 | 1.06 [0.82, 1.30] | 690 | 1.04 [0.82, 1.27] | 1.09 | 1.28 |
| `fp_both` | 1,241 | 2 | 1.00 [0.78, 1.35] | 710 | 1.00 [0.77, 1.28] | 1.12 | 1.28 |
| `fp_base+trace_f0` | 1,241 | 2 | 1.04 [0.81, 1.32] | 762 | 1.00 [0.80, 1.27] | 1.20 | 1.28 |
| `fp_base_funcs` | 1,241 | 12 | 1.08 [0.83, 1.38] | 938 | 1.09 [0.84, 1.44] | 1.12 | 1.28 |
| `fp_both_funcs` | 1,241 | 12 | 1.06 [0.84, 1.34] | 1,056 | 1.05 [0.84, 1.35] | 1.10 | 1.28 |
| `fp_both_funcs_nofacts` | 1,241 | 12 | 1.00 [0.79, 1.27] | 727 | 1.00 [0.81, 1.28] | 1.04 | 1.28 |
| `fp_base_files` | 1,241 | 0 | 1.02 [0.82, 1.30] | 1,183 | 1.04 [0.82, 1.31] | 1.12 | 1.28 |
| `fp_gold_files` | 1,241 | 0 | 1.04 [0.83, 1.30] | 1,198 | 1.05 [0.84, 1.31] | 1.12 | 1.28 |
| `control_full` | 1,241 | 0 | 1.00 [0.86, 1.18] | 1,241 | 1.00 [0.86, 1.18] | 1.05 | 1.28 |

## held-out set 1 (`77d100a`)

| regime | runs | stopped | time over the real run's: median [quartiles] | answered | answered: median [quartiles] | answered, total time over real | real run, s: median |
|---|---:|---:|---|---:|---|---:|---:|
| `trace_f0` | 1,016 | 0 | 0.74 [0.37, 1.00] | 0 | – | – | 0.69 |
| `trace_f0_facts` | 1,016 | 0 | 0.75 [0.39, 1.02] | 20 | 1.00 [0.97, 1.13] | 1.05 | 0.69 |
| `trace_f1` | 1,016 | 0 | 0.76 [0.39, 1.00] | 8 | 0.60 [0.59, 0.65] | 0.62 | 0.69 |
| `trace_s0` | 1,016 | 0 | 0.76 [0.38, 1.00] | 1 | 0.84 [0.84, 0.84] | 0.84 | 0.69 |
| `trace_f0_files` | 1,016 | 0 | 0.78 [0.41, 1.00] | 82 | 1.00 [1.00, 1.11] | 1.02 | 0.69 |
| `stitch_all` | 1,016 | 0 | 0.83 [0.36, 1.10] | 77 | 1.00 [0.89, 1.11] | 0.76 | 0.69 |
| `stitch_files` | 1,016 | 0 | 0.86 [0.46, 1.10] | 139 | 1.00 [0.86, 1.04] | 0.88 | 0.69 |
| `fp_base` | 1,016 | 14 | 1.10 [1.00, 1.22] | 354 | 1.11 [1.00, 1.21] | 0.95 | 0.69 |
| `fp_gold` | 1,016 | 14 | 1.10 [0.99, 1.22] | 369 | 1.11 [1.00, 1.21] | 0.94 | 0.69 |
| `fp_both` | 1,016 | 14 | 1.09 [1.00, 1.20] | 395 | 1.10 [1.00, 1.19] | 0.97 | 0.69 |
| `fp_base+trace_f0` | 1,016 | 14 | 1.10 [0.99, 1.21] | 429 | 1.12 [1.00, 1.20] | 0.99 | 0.69 |
| `fp_base_funcs` | 1,016 | 25 | 1.12 [1.00, 1.26] | 786 | 1.12 [1.00, 1.24] | 0.96 | 0.69 |
| `fp_both_funcs` | 1,016 | 25 | 1.14 [1.01, 1.24] | 816 | 1.13 [1.01, 1.23] | 0.96 | 0.69 |
| `fp_both_funcs_nofacts` | 1,016 | 25 | 1.05 [0.97, 1.14] | 448 | 1.04 [0.96, 1.14] | 0.93 | 0.69 |
| `fp_base_files` | 1,016 | 0 | 1.03 [0.97, 1.13] | 963 | 1.03 [0.97, 1.13] | 0.98 | 0.69 |
| `fp_gold_files` | 1,016 | 0 | 1.03 [0.97, 1.12] | 961 | 1.03 [0.97, 1.13] | 0.97 | 0.69 |
| `control_full` | 1,016 | 0 | 1.01 [0.96, 1.12] | 995 | 1.01 [0.96, 1.12] | 0.98 | 0.69 |

## held-out set 2 (`23638ed`)

| regime | runs | stopped | time over the real run's: median [quartiles] | answered | answered: median [quartiles] | answered, total time over real | real run, s: median |
|---|---:|---:|---|---:|---|---:|---:|
| `trace_f0` | 186 | 0 | 0.93 [0.49, 1.14] | 0 | – | – | 1.02 |
| `trace_f0_facts` | 186 | 0 | 0.90 [0.49, 1.13] | 0 | – | – | 1.02 |
| `trace_f1` | 133 | 0 | 0.91 [0.46, 1.06] | 0 | – | – | 1.37 |
| `trace_s0` | 186 | 0 | 0.94 [0.64, 1.15] | 0 | – | – | 1.02 |
| `trace_f0_files` | 186 | 0 | 0.96 [0.53, 1.11] | 7 | 1.07 [1.03, 1.17] | 1.09 | 1.02 |
| `stitch_all` | 186 | 0 | 1.05 [0.69, 1.24] | 7 | 1.19 [1.08, 1.26] | 1.15 | 1.02 |
| `stitch_files` | 186 | 0 | 1.03 [0.64, 1.26] | 14 | 0.92 [0.85, 1.23] | 1.07 | 1.02 |
| `fp_base` | 179 | 6 | 1.17 [0.99, 1.35] | 81 | 1.15 [1.00, 1.32] | 1.16 | 1.02 |
| `fp_gold` | 179 | 6 | 1.15 [0.97, 1.36] | 82 | 1.12 [0.97, 1.34] | 1.15 | 1.02 |
| `fp_both` | 179 | 6 | 1.12 [1.00, 1.35] | 82 | 1.09 [1.00, 1.32] | 1.12 | 1.02 |
| `fp_base+trace_f0` | 179 | 0 | 1.13 [0.95, 1.32] | 95 | 1.13 [1.00, 1.25] | 1.12 | 1.02 |
| `fp_base_funcs` | 179 | 0 | 1.11 [0.97, 1.31] | 147 | 1.11 [1.00, 1.30] | 1.08 | 1.02 |
| `fp_both_funcs` | 179 | 0 | 1.08 [0.93, 1.32] | 157 | 1.09 [0.98, 1.32] | 1.09 | 1.02 |
| `fp_both_funcs_nofacts` | 179 | 0 | 1.02 [0.93, 1.21] | 86 | 1.07 [0.91, 1.25] | 1.13 | 1.02 |
| `fp_base_files` | 179 | 0 | 1.06 [0.94, 1.21] | 177 | 1.06 [0.93, 1.21] | 1.06 | 1.02 |
| `fp_gold_files` | 179 | 0 | 1.07 [0.97, 1.19] | 177 | 1.07 [0.96, 1.19] | 1.07 | 1.02 |
| `control_full` | 186 | 0 | 1.03 [0.97, 1.16] | 186 | 1.03 [0.97, 1.16] | 1.02 | 1.02 |

## held-out set 3 (`23638ed`)

| regime | runs | stopped | time over the real run's: median [quartiles] | answered | answered: median [quartiles] | answered, total time over real | real run, s: median |
|---|---:|---:|---|---:|---|---:|---:|
| `trace_f0` | 630 | 0 | 0.77 [0.39, 1.08] | 16 | 1.00 [0.83, 1.07] | 0.95 | 1.33 |
| `trace_f0_facts` | 630 | 0 | 0.78 [0.40, 1.09] | 16 | 0.99 [0.81, 1.06] | 0.90 | 1.33 |
| `trace_f1` | 628 | 0 | 0.77 [0.38, 1.07] | 23 | 0.83 [0.72, 1.01] | 0.78 | 1.33 |
| `trace_s0` | 19 | 0 | 0.93 [0.67, 1.52] | 0 | – | – | 0.88 |
| `trace_f0_files` | 630 | 0 | 0.78 [0.39, 1.08] | 32 | 1.00 [0.82, 1.11] | 0.93 | 1.33 |
| `stitch_all` | 649 | 0 | 0.88 [0.49, 1.16] | 46 | 1.00 [0.89, 1.10] | 1.04 | 1.33 |
| `stitch_files` | 649 | 0 | 0.84 [0.52, 1.12] | 57 | 0.93 [0.81, 1.07] | 0.92 | 1.33 |
| `fp_base` | 649 | 0 | 1.13 [0.95, 1.33] | 285 | 1.13 [0.99, 1.33] | 1.04 | 1.33 |
| `fp_gold` | 643 | 0 | 1.15 [0.97, 1.35] | 277 | 1.08 [0.94, 1.31] | 1.02 | 1.33 |
| `fp_both` | 643 | 0 | 1.14 [0.96, 1.35] | 292 | 1.12 [0.98, 1.32] | 1.04 | 1.33 |
| `fp_base+trace_f0` | 630 | 0 | 1.13 [0.97, 1.34] | 296 | 1.13 [0.99, 1.32] | 1.07 | 1.33 |
| `fp_base_funcs` | 649 | 0 | 1.14 [0.97, 1.36] | 420 | 1.14 [0.96, 1.37] | 1.03 | 1.33 |
| `fp_both_funcs` | 643 | 0 | 1.13 [0.98, 1.33] | 425 | 1.14 [0.99, 1.33] | 1.05 | 1.33 |
| `fp_both_funcs_nofacts` | 643 | 0 | 1.07 [0.91, 1.23] | 306 | 1.07 [0.92, 1.23] | 0.93 | 1.33 |
| `fp_base_files` | 649 | 0 | 1.07 [0.93, 1.22] | 494 | 1.06 [0.93, 1.24] | 0.85 | 1.33 |
| `fp_gold_files` | 643 | 0 | 1.06 [0.92, 1.24] | 494 | 1.06 [0.92, 1.24] | 0.88 | 1.33 |
| `control_full` | 649 | 0 | 1.06 [0.94, 1.21] | 643 | 1.06 [0.94, 1.21] | 1.05 | 1.33 |
