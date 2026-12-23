# How many tasks get an environment that can tell a fix from a failure

SF Data works on turning production traces (in its words, "the chronology of AI working on a real
task") into reproducible tasks, starting with coding agents. Here an environment can tell a fix from
a failure when, for its task, the abstaining grader gives the real verdict on at least one correct
candidate (it passes) and one wrong candidate (it fails). Counted per regime: the tasks graded that
have a candidate to grade (one with a real verdict; the column "tasks graded"), those in which the
grader answered any candidate, those with a correct and a wrong candidate to grade, those in which
it answered one of each, those in which it gave the real verdict on one of each, and those in which
it answered every candidate. The regimes differ in what they are built from
([method](../docs/method.md#4-regimes)): what traces showed (`trace_*`, `stitch_*`), or what the
repository's owner discloses of what the verifier's tests ran (`fp_*`, which hold nothing of a
trace; `fp_base+trace_f0` adds one failed trace). `scripts/abstention_kinds.py` counts them from
`scripts/dyn_run.py`'s raw results with `scripts/recount_dyn.py`'s rules, as for [why the grader
abstains](abstention_kinds.md). No protocol named the last three counts in advance; the protocols'
reports give the tasks graded (on held-out set 3, 5 more than that column in every regime but
`trace_s0`: see below) and, for `fp_both_funcs` and `trace_f0`, the tasks given a verdict.

What it shows:

* **From what traces showed, at most a quarter, and almost none on the held-out sets.** With what
  one failed trace showed (`trace_f0`), 6 of the 104 development tasks can tell a fix from a
  failure, and none of the 100 tasks of held-out set 1 or the 29 of held-out set 2. Stitching every
  trace of the task (`stitch_all`, `stitch_files`) gives at most 25, 12 and 2. Held-out set 3 has
  only 2 tasks with both a correct and a wrong candidate (22 of its 649 candidates are correct), and
  no regime built from what traces showed tells a fix from a failure in either.
* **From the functions the verifier's tests ran, with their static facts, most do.** With whole
  functions from the base and gold runs and their facts (`fp_both_funcs`), 91 of 104 (88%), 80 of
  100 (80%) and 23 of 28 (82%); it answers every candidate in 65, 59 and 19 tasks. With whole files
  (`fp_base_files`), 99, 94 and 28. With the executed lines only, not whole functions (`fp_both`,
  with facts), it is 63 of 104, and fewer than half of the tasks of held-out sets 1 and 2 (40 of
  100, 13 of 28); without the facts (`fp_both_funcs_nofacts`), 63, 43 and 12. On held-out set 3
  every footprint regime does it in both of the 2 tasks that can, and `fp_both_funcs` answers every
  candidate in 65 of 117 tasks (56%).
* **A verdict on one of each is not always a right one.** On held-out set 1, `fp_both_funcs` answers
  a correct and a wrong candidate in 82 tasks and gives the real verdict on one of each in 80. Its
  10 silent errors on that set fall in two tasks (`geopandas__geopandas-1336`,
  `PMEAL__porespy-809`), in each of which it rejected all five correct candidates it answered; in
  porespy it answered every candidate.

Each regime's silent errors are in [`devfrozen_table.md`](devfrozen_table.md),
[`heldout_table.md`](heldout_table.md), [`heldout2_table.md`](heldout2_table.md) and
[`heldout3_table.md`](heldout3_table.md) (`fp_both_funcs`: 0 of 1,056 answered candidates on the
development tasks, 10 of 816 on held-out set 1, 0 of 157 on held-out set 2, 0 of 425 on held-out set
3). On held-out set 2 the footprint regimes have 28 tasks: they are left out of
`reframe-hpc__reframe-2656`, whose footprint is degenerate ([selection
effect](selection_effect.md)). On held-out set 3 the tables count 118 of the 123 tasks the report
counts as graded: the real checkout could take none of the other 5 tasks' candidates (25 patches).
Each of those 5 has a failed trace and no successful one, so the report counts them in every regime
but `trace_s0`. Of the 118, 113 have a failed trace and 5 only a successful one, so `trace_s0` has 5
tasks and the regimes built from a failed trace at most 113; the regimes built from the gold run's
footprint are left out of `Parallel-in-Time__pySDC-235`, whose gold footprint is degenerate.

```
python -I scripts/abstention_kinds.py OUT/ results/<set>_tasks.json --tables tasks
```

`<set>_tasks.json` is `heldout_tasks.json`, `heldout2_tasks.json` or `heldout3_tasks.json`, and for
the development run `audit_tasks.json`.

## development, frozen (`77d100a`)

| regime | tasks graded | with any candidate answered | with a correct and a wrong candidate | of those, one of each answered | of those, the real verdict on one of each | with every candidate answered |
|---|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 104 | 7 (7%) | 104 | 6 (6%) | 6 (6%) | 5 (5%) |
| `trace_f0_facts` | 104 | 7 (7%) | 104 | 6 (6%) | 6 (6%) | 5 (5%) |
| `trace_f1` | 104 | 8 (8%) | 104 | 5 (5%) | 5 (5%) | 4 (4%) |
| `trace_s0` | 104 | 5 (5%) | 104 | 4 (4%) | 4 (4%) | 3 (3%) |
| `trace_f0_files` | 104 | 18 (17%) | 104 | 17 (16%) | 17 (16%) | 13 (12%) |
| `stitch_all` | 104 | 24 (23%) | 104 | 20 (19%) | 20 (19%) | 16 (15%) |
| `stitch_files` | 104 | 30 (29%) | 104 | 25 (24%) | 25 (24%) | 21 (20%) |
| `fp_base` | 104 | 78 (75%) | 104 | 47 (45%) | 47 (45%) | 31 (30%) |
| `fp_gold` | 104 | 80 (77%) | 104 | 61 (59%) | 61 (59%) | 35 (34%) |
| `fp_both` | 104 | 81 (78%) | 104 | 63 (61%) | 63 (61%) | 37 (36%) |
| `fp_base+trace_f0` | 104 | 82 (79%) | 104 | 62 (60%) | 62 (60%) | 45 (43%) |
| `fp_base_funcs` | 104 | 94 (90%) | 104 | 75 (72%) | 75 (72%) | 56 (54%) |
| `fp_both_funcs` | 104 | 96 (92%) | 104 | 91 (88%) | 91 (88%) | 65 (62%) |
| `fp_both_funcs_nofacts` | 104 | 66 (63%) | 104 | 63 (61%) | 63 (61%) | 44 (42%) |
| `fp_base_files` | 104 | 104 (100%) | 104 | 99 (95%) | 99 (95%) | 87 (84%) |
| `fp_gold_files` | 104 | 104 (100%) | 104 | 101 (97%) | 101 (97%) | 88 (85%) |
| `control_full` | 104 | 104 (100%) | 104 | 104 (100%) | 104 (100%) | 104 (100%) |

## held-out set 1 (`77d100a`)

| regime | tasks graded | with any candidate answered | with a correct and a wrong candidate | of those, one of each answered | of those, the real verdict on one of each | with every candidate answered |
|---|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 100 | 0 (0%) | 100 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_f0_facts` | 100 | 2 (2%) | 100 | 2 (2%) | 0 (0%) | 2 (2%) |
| `trace_f1` | 100 | 3 (3%) | 100 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_s0` | 100 | 1 (1%) | 100 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_f0_files` | 100 | 8 (8%) | 100 | 8 (8%) | 7 (7%) | 7 (7%) |
| `stitch_all` | 100 | 9 (9%) | 100 | 7 (7%) | 6 (6%) | 3 (3%) |
| `stitch_files` | 100 | 16 (16%) | 100 | 13 (13%) | 12 (12%) | 10 (10%) |
| `fp_base` | 100 | 58 (58%) | 100 | 36 (36%) | 35 (35%) | 18 (18%) |
| `fp_gold` | 100 | 58 (58%) | 100 | 37 (37%) | 36 (36%) | 18 (18%) |
| `fp_both` | 100 | 61 (61%) | 100 | 41 (41%) | 40 (40%) | 20 (20%) |
| `fp_base+trace_f0` | 100 | 64 (64%) | 100 | 43 (43%) | 42 (42%) | 27 (27%) |
| `fp_base_funcs` | 100 | 85 (85%) | 100 | 79 (79%) | 77 (77%) | 56 (56%) |
| `fp_both_funcs` | 100 | 86 (86%) | 100 | 82 (82%) | 80 (80%) | 59 (59%) |
| `fp_both_funcs_nofacts` | 100 | 51 (51%) | 100 | 45 (45%) | 43 (43%) | 33 (33%) |
| `fp_base_files` | 100 | 97 (97%) | 100 | 95 (95%) | 94 (94%) | 85 (85%) |
| `fp_gold_files` | 100 | 96 (96%) | 100 | 95 (95%) | 94 (94%) | 85 (85%) |
| `control_full` | 100 | 98 (98%) | 100 | 98 (98%) | 98 (98%) | 97 (97%) |

## held-out set 2 (`23638ed`)

| regime | tasks graded | with any candidate answered | with a correct and a wrong candidate | of those, one of each answered | of those, the real verdict on one of each | with every candidate answered |
|---|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 29 | 0 (0%) | 29 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_f0_facts` | 29 | 0 (0%) | 29 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_f1` | 19 | 0 (0%) | 19 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_s0` | 29 | 0 (0%) | 29 | 0 (0%) | 0 (0%) | 0 (0%) |
| `trace_f0_files` | 29 | 1 (3%) | 29 | 1 (3%) | 1 (3%) | 1 (3%) |
| `stitch_all` | 29 | 1 (3%) | 29 | 1 (3%) | 1 (3%) | 1 (3%) |
| `stitch_files` | 29 | 2 (7%) | 29 | 2 (7%) | 2 (7%) | 2 (7%) |
| `fp_base` | 28 | 16 (57%) | 28 | 12 (43%) | 12 (43%) | 6 (21%) |
| `fp_gold` | 28 | 16 (57%) | 28 | 13 (46%) | 13 (46%) | 7 (25%) |
| `fp_both` | 28 | 16 (57%) | 28 | 13 (46%) | 13 (46%) | 7 (25%) |
| `fp_base+trace_f0` | 28 | 19 (68%) | 28 | 13 (46%) | 13 (46%) | 8 (29%) |
| `fp_base_funcs` | 28 | 25 (89%) | 28 | 21 (75%) | 21 (75%) | 17 (61%) |
| `fp_both_funcs` | 28 | 26 (93%) | 28 | 23 (82%) | 23 (82%) | 19 (68%) |
| `fp_both_funcs_nofacts` | 28 | 14 (50%) | 28 | 12 (43%) | 12 (43%) | 11 (39%) |
| `fp_base_files` | 28 | 28 (100%) | 28 | 28 (100%) | 28 (100%) | 26 (93%) |
| `fp_gold_files` | 28 | 28 (100%) | 28 | 28 (100%) | 28 (100%) | 26 (93%) |
| `control_full` | 29 | 29 (100%) | 29 | 29 (100%) | 29 (100%) | 29 (100%) |

## held-out set 3 (`23638ed`)

| regime | tasks graded | with any candidate answered | with a correct and a wrong candidate | of those, one of each answered | of those, the real verdict on one of each | with every candidate answered |
|---|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 113 | 3 (3%) | 2 | 0 (0%) | 0 (0%) | 3 (3%) |
| `trace_f0_facts` | 113 | 3 (3%) | 2 | 0 (0%) | 0 (0%) | 3 (3%) |
| `trace_f1` | 111 | 5 (5%) | 2 | 0 (0%) | 0 (0%) | 4 (4%) |
| `trace_s0` | 5 | 0 (0%) | 0 | 0 (–) | 0 (–) | 0 (0%) |
| `trace_f0_files` | 113 | 6 (5%) | 2 | 0 (0%) | 0 (0%) | 6 (5%) |
| `stitch_all` | 118 | 9 (8%) | 2 | 0 (0%) | 0 (0%) | 7 (6%) |
| `stitch_files` | 118 | 12 (10%) | 2 | 0 (0%) | 0 (0%) | 10 (8%) |
| `fp_base` | 118 | 66 (56%) | 2 | 2 (100%) | 2 (100%) | 36 (31%) |
| `fp_gold` | 117 | 64 (55%) | 2 | 2 (100%) | 2 (100%) | 36 (31%) |
| `fp_both` | 117 | 67 (57%) | 2 | 2 (100%) | 2 (100%) | 38 (32%) |
| `fp_base+trace_f0` | 113 | 66 (58%) | 2 | 2 (100%) | 2 (100%) | 38 (34%) |
| `fp_base_funcs` | 118 | 86 (73%) | 2 | 2 (100%) | 2 (100%) | 63 (53%) |
| `fp_both_funcs` | 117 | 86 (74%) | 2 | 2 (100%) | 2 (100%) | 65 (56%) |
| `fp_both_funcs_nofacts` | 117 | 62 (53%) | 2 | 2 (100%) | 2 (100%) | 48 (41%) |
| `fp_base_files` | 118 | 99 (84%) | 2 | 2 (100%) | 2 (100%) | 84 (71%) |
| `fp_gold_files` | 117 | 99 (85%) | 2 | 2 (100%) | 2 (100%) | 84 (72%) |
| `control_full` | 118 | 117 (99%) | 2 | 2 (100%) | 2 (100%) | 115 (97%) |
