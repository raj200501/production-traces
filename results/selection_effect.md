# What a learner trained on the abstaining grader's verdicts sees

A grader that abstains gives a reward for some candidates and none for the rest. A trainer that
keeps only its verdicts gets every verdict right where the grader makes no silent error, and can
still get a tilted reward: if abstaining depends on whether a patch is correct, the candidates
answered hold correct patches in another proportion than the candidates do. The first table gives,
per regime and run, the share of correct and of wrong candidates answered, the share of correct
patches among all candidates and among those answered, the difference in percentage points (the
*shift*), and the coverage of wrong candidates over that of correct ones (1 when abstaining does not
depend on correctness). It reads the selection effect `scripts/analyze_dyn.py` computes
(`selection_effect`) and writes to each run's fidelity summary. Intervals are 95%, clustered by
task: the coverages' from `boot_ci`, the shift's and the ratio's from `boot_stat`, a bootstrap over
tasks with no exact interval beside it, which can be too narrow where few tasks give verdicts. The
second table splits the same candidates by their real verdict, counts the runs that logged a gap,
and splits the shift in two (`scripts/abstention_kinds.py`): the part *between tasks* comes from
which tasks are answered, and how much; the part *within tasks* from abstaining that depends on
correctness inside a task. A trainer that weights each task by its candidates over those answered
removes the part due to how much each task is answered, but not the part due to tasks with none
answered (with `fp_base` on held-out set 2 those tasks alone make −10.9 points, more than the whole
part between tasks), and its weights scale the part within tasks too: with `fp_base` the weighted
shift is −15.7, −20.1, −13.1 and +1.4 points, with `fp_both_funcs` +2.4, +1.4, −0.2 and +0.3. The
part within tasks it cannot see, since it shows only in candidates that get no verdict.

The first held-out protocol lists `analyze_dyn.py`'s other rates (the coverages by real verdict
among them) and its selection-effect statistics, with these intervals, among the other numbers it
gives. The third set's protocol, written after the second set's results were published, names the
coverage by real verdict in `fp_both_funcs` and `trace_f0` (its measure 2) for the second and third
sets, so for those two regimes it is fixed in advance for the third only. On the third set
`fp_both_funcs` answered 17 of the 22 correct candidates (77.3% [34.1, 100.0]) and 408 of the 621
wrong ones (65.7% [56.1, 74.4]), and `trace_f0` none of its 3 correct candidates (0.0% [0.0, 84.2])
and 16 of its 627 wrong ones (2.6% [0.0, 7.4]). None of these numbers is among a protocol's primary
measures.

What it shows:

* **Whole functions from the base and gold runs (`fp_both_funcs`), the regime of the protocols'
  primary measures, barely tilt the reward:** the shift is +2.3 points [+1.1, +3.7] on the frozen
  development run, +1.7 [+0.3, +3.2] on held-out set 1, −0.3 [−5.6, +3.7] on held-out set 2 and +0.6
  [−1.3, +2.5] on held-out set 3: slightly toward correct patches on the first two, whose intervals
  exclude zero, and indistinguishable from zero on sets 2 and 3. Within tasks it is +2.2, +1.5, +1.2
  and +0.2 points. On set 3 only 22 of the 643 candidates are correct, so its shift in points is not
  comparable with the other runs'; there wrong candidates are answered 0.85 times as often as
  correct ones [0.62, 1.87], an interval that includes 1.
* **With the base footprint's lines alone (`fp_base`), the tilt is against correct patches on the
  development tasks and held-out set 1:** −5.0 [−8.8, −1.7] and −8.4 [−13.7, −3.7] points, almost
  entirely within tasks (−5.4 and −7.5), and on held-out set 1 wrong candidates are answered 1.41
  times as often as correct ones. On held-out set 2 it is −10.6 [−23.0, +1.3], an interval that
  includes zero, and it comes from which tasks are answered (−9.7 between tasks, −0.9 within).
  Adding the gold run's lines (`fp_both`) removed the tilt on the development tasks (+1.1 [−0.8,
  +3.3]; `fp_gold`, the gold run's lines alone, +2.5 [+0.2, +4.8]) but not on held-out set 1 (−6.1
  [−11.0, −1.8], −5.7 within tasks); on held-out set 2 it is −9.7 [−21.7, +1.9], again between
  tasks. On held-out set 3 the tilt with `fp_base` is toward correct patches, +2.6 [−0.5, +6.5], an
  interval that includes zero, and it comes from which tasks are answered (+2.3 between tasks, +0.2
  within); with `fp_both` it is +2.4 [−0.5, +6.3].
* **Where it is within tasks, the records show why.** On the development tasks it is gaps: with the
  base footprint, 53% of the correct candidates' runs logged a `gap` (code the reconstruction
  lacks), against 39% of the wrong ones', and with the gold run's lines added, 37% against 35%, as
  it would be if correct patches ran code the base run never reached and the gold run did. On
  held-out set 1 the gold run's lines narrowed that difference only a little (62% against 48% with
  `fp_base`, 56% against 45% with `fp_both`). On held-out set 2 the records do not separate correct
  from wrong within a task: the 12 correct candidates' runs that abstained with no gap logged all
  come from two tasks with six correct candidates and one wrong (`PyThaiNLP__pythainlp-399`,
  `tobgu__pyrsistent-281`), in which `fp_base` answered no candidate. On held-out set 3 the part
  within tasks is at most +0.2 points in every regime: only 2 tasks of that set have both a correct
  and a wrong candidate.
* Whole files (`fp_base_files`, `fp_gold_files`) shift it by at most 1.3 points, and the control by
  at most 0.2 on the first three runs (on held-out set 1, from the 21 candidates its runs gave no
  verdict) and by −0.6 on held-out set 3, from its 6 abstentions, 4 of them correct candidates of
  one task.

On held-out set 2 the footprint regimes have 179 candidates in 28 tasks, against the control's 186
in 29: the footprint runs of `reframe-hpc__reframe-2656` are degenerate (`footprint_degenerate`; see
[method](../docs/method.md)), and every regime built from a degenerate footprint is left out of its
task, as the held-out protocols say and `results/heldout2_report.txt` reports. Counted instead as 7
abstentions, `fp_both_funcs` answers 157 of 186 candidates on that set (84%) and its shift is +0.4
points. On held-out set 3 the gold run's footprint of `Parallel-in-Time__pySDC-235` is degenerate,
so the five regimes built from it have 643 candidates, against 649 (`results/heldout3_report.txt`).
Counted instead as 6 abstentions, `fp_both_funcs` answers 425 of 649 candidates on that set (65%)
and its shift is still +0.6 points.

The trace regimes answer too few candidates on the held-out sets for the shift to say much (every
regime: `analyze_dyn.py`'s fidelity summaries, `results/*_fidelity.json`).

```
python scripts/selection_table.py "development, frozen=results/devfrozen_fidelity.json" \
  "held-out set 1=results/heldout_fidelity.json" "held-out set 2=results/heldout2_fidelity.json" \
  "held-out set 3=results/heldout3_fidelity.json"
```

| run | regime | answered | graded | correct answered, % | wrong answered, % | correct among all, % | correct among answered, % | shift, points / wrong-to-correct coverage |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| development, frozen | `fp_base_funcs` | 938 | 1241 | 73.2 [63.7, 81.5] | 78.0 [68.8, 85.5] | 50.3 | 48.7 | -1.6 [-3.9, +0.8] / 1.06 [0.97, 1.17] |
| development, frozen | `fp_both_funcs` | 1056 | 1241 | 88.9 [81.3, 94.2] | 81.2 [72.4, 88.2] | 50.3 | 52.6 | +2.3 [+1.1, +3.7] / 0.91 [0.86, 0.96] |
| development, frozen | `fp_both_funcs_nofacts` | 727 | 1241 | 61.2 [51.2, 70.6] | 55.9 [45.8, 65.6] | 50.3 | 52.5 | +2.3 [+1.0, +3.7] / 0.91 [0.86, 0.96] |
| development, frozen | `fp_base` | 590 | 1241 | 42.8 [33.1, 52.9] | 52.4 [42.3, 62.2] | 50.3 | 45.3 | -5.0 [-8.8, -1.7] / 1.22 [1.07, 1.43] |
| development, frozen | `fp_gold` | 690 | 1241 | 58.3 [48.3, 67.9] | 52.8 [42.8, 62.7] | 50.3 | 52.8 | +2.5 [+0.2, +4.8] / 0.91 [0.82, 0.99] |
| development, frozen | `fp_both` | 710 | 1241 | 58.5 [48.4, 68.1] | 55.9 [45.8, 65.6] | 50.3 | 51.4 | +1.1 [-0.8, +3.3] / 0.96 [0.88, 1.03] |
| development, frozen | `fp_base_files` | 1183 | 1241 | 97.1 [91.8, 100.0] | 93.5 [86.9, 97.4] | 50.3 | 51.2 | +0.9 [0.0, +1.9] / 0.96 [0.93, 1.00] |
| development, frozen | `fp_gold_files` | 1198 | 1241 | 99.0 [94.8, 100.0] | 94.0 [87.6, 97.7] | 50.3 | 51.6 | +1.3 [+0.5, +2.2] / 0.95 [0.91, 0.98] |
| development, frozen | `control_full` | 1241 | 1241 | 100.0 [96.5, 100.0] | 100.0 [96.5, 100.0] | 50.3 | 50.3 | 0.0 [0.0, 0.0] / 1.00 [1.00, 1.00] |
| held-out set 1 | `fp_base_funcs` | 786 | 1016 | 78.8 [69.5, 86.6] | 76.1 [66.5, 84.1] | 46.9 | 47.7 | +0.9 [-0.9, +2.6] / 0.97 [0.90, 1.04] |
| held-out set 1 | `fp_both_funcs` | 816 | 1016 | 83.2 [74.4, 90.4] | 77.8 [68.4, 85.5] | 46.9 | 48.5 | +1.7 [+0.3, +3.2] / 0.93 [0.88, 0.99] |
| held-out set 1 | `fp_both_funcs_nofacts` | 448 | 1016 | 45.6 [35.6, 55.9] | 42.8 [32.9, 53.1] | 46.9 | 48.4 | +1.6 [-0.9, +4.0] / 0.94 [0.85, 1.04] |
| held-out set 1 | `fp_base` | 354 | 1016 | 28.6 [20.0, 38.5] | 40.4 [30.7, 50.7] | 46.9 | 38.4 | -8.4 [-13.7, -3.7] / 1.41 [1.16, 1.78] |
| held-out set 1 | `fp_gold` | 369 | 1016 | 33.0 [23.9, 43.1] | 39.3 [29.6, 49.5] | 46.9 | 42.5 | -4.3 [-9.5, 0.0] / 1.19 [1.00, 1.48] |
| held-out set 1 | `fp_both` | 395 | 1016 | 33.8 [24.7, 44.0] | 43.3 [33.5, 53.6] | 46.9 | 40.8 | -6.1 [-11.0, -1.8] / 1.28 [1.08, 1.57] |
| held-out set 1 | `fp_base_files` | 963 | 1016 | 97.1 [91.6, 100.0] | 92.8 [85.8, 97.0] | 46.9 | 48.0 | +1.1 [+0.2, +2.3] / 0.96 [0.91, 0.99] |
| held-out set 1 | `fp_gold_files` | 961 | 1016 | 96.6 [91.0, 99.6] | 92.8 [85.8, 97.0] | 46.9 | 47.9 | +1.0 [+0.2, +2.0] / 0.96 [0.92, 0.99] |
| held-out set 1 | `control_full` | 995 | 1016 | 98.3 [93.5, 100.0] | 97.6 [92.3, 100.0] | 46.9 | 47.0 | +0.2 [-0.1, +0.6] / 0.99 [0.97, 1.00] |
| held-out set 2 | `fp_base_funcs` | 147 | 179 | 73.8 [50.0, 94.6] | 86.4 [68.2, 96.3] | 34.1 | 30.6 | -3.5 [-11.3, +2.1] / 1.17 [0.91, 1.72] |
| held-out set 2 | `fp_both_funcs` | 157 | 179 | 86.9 [66.7, 100.0] | 88.1 [70.3, 97.2] | 34.1 | 33.8 | -0.3 [-5.6, +3.7] / 1.01 [0.85, 1.30] |
| held-out set 2 | `fp_both_funcs_nofacts` | 86 | 179 | 49.2 [25.0, 73.2] | 47.5 [27.4, 69.0] | 34.1 | 34.9 | +0.8 [-12.0, +14.3] / 0.96 [0.55, 1.84] |
| held-out set 2 | `fp_base` | 81 | 179 | 31.1 [13.9, 55.3] | 52.5 [32.9, 71.6] | 34.1 | 23.5 | -10.6 [-23.0, +1.3] / 1.69 [0.94, 3.41] |
| held-out set 2 | `fp_gold` | 82 | 179 | 32.8 [15.8, 57.1] | 52.5 [32.9, 71.6] | 34.1 | 24.4 | -9.7 [-21.7, +1.9] / 1.60 [0.91, 3.07] |
| held-out set 2 | `fp_both` | 82 | 179 | 32.8 [15.8, 57.1] | 52.5 [32.9, 71.6] | 34.1 | 24.4 | -9.7 [-21.7, +1.9] / 1.60 [0.91, 3.07] |
| held-out set 2 | `fp_base_files` | 177 | 179 | 100.0 [87.7, 100.0] | 98.3 [84.6, 100.0] | 34.1 | 34.5 | +0.4 [0.0, +1.0] / 0.98 [0.96, 1.00] |
| held-out set 2 | `fp_gold_files` | 177 | 179 | 100.0 [87.7, 100.0] | 98.3 [84.6, 100.0] | 34.1 | 34.5 | +0.4 [0.0, +1.0] / 0.98 [0.96, 1.00] |
| held-out set 2 | `control_full` | 186 | 186 | 100.0 [88.1, 100.0] | 100.0 [88.1, 100.0] | 33.3 | 33.3 | 0.0 [0.0, 0.0] / 1.00 [1.00, 1.00] |
| held-out set 3 | `fp_base_funcs` | 420 | 649 | 77.3 [34.1, 100.0] | 64.3 [54.7, 73.1] | 3.4 | 4.0 | +0.7 [-1.2, +2.6] / 0.83 [0.60, 1.85] |
| held-out set 3 | `fp_both_funcs` | 425 | 643 | 77.3 [34.1, 100.0] | 65.7 [56.1, 74.4] | 3.4 | 4.0 | +0.6 [-1.3, +2.5] / 0.85 [0.62, 1.87] |
| held-out set 3 | `fp_both_funcs_nofacts` | 306 | 643 | 36.4 [4.0, 81.8] | 48.0 [38.5, 57.6] | 3.4 | 2.6 | -0.8 [-4.1, +2.3] / 1.32 [0.52, 7.98] |
| held-out set 3 | `fp_base` | 285 | 649 | 77.3 [34.1, 100.0] | 42.7 [33.5, 52.4] | 3.4 | 6.0 | +2.6 [-0.5, +6.5] / 0.55 [0.38, 1.23] |
| held-out set 3 | `fp_gold` | 277 | 643 | 77.3 [34.1, 100.0] | 41.9 [32.6, 51.6] | 3.4 | 6.1 | +2.7 [-0.4, +7.0] / 0.54 [0.37, 1.23] |
| held-out set 3 | `fp_both` | 292 | 643 | 77.3 [34.1, 100.0] | 44.3 [34.9, 54.0] | 3.4 | 5.8 | +2.4 [-0.5, +6.3] / 0.57 [0.39, 1.27] |
| held-out set 3 | `fp_base_files` | 494 | 649 | 81.8 [38.3, 100.0] | 75.9 [67.0, 83.5] | 3.4 | 3.6 | +0.3 [-1.3, +1.6] / 0.93 [0.70, 1.81] |
| held-out set 3 | `fp_gold_files` | 494 | 643 | 81.8 [38.3, 100.0] | 76.7 [67.7, 84.1] | 3.4 | 3.6 | +0.2 [-1.3, +1.6] / 0.94 [0.71, 1.77] |
| held-out set 3 | `control_full` | 643 | 649 | 81.8 [38.3, 100.0] | 99.7 [96.2, 100.0] | 3.4 | 2.8 | -0.6 [-1.9, 0.0] / 1.22 [0.99, 2.33] |

## Where the tilt comes from

Each candidate graded, by its real verdict: how many each regime answered, and how many of their
runs logged a gap (`gap` or `gap_out`); a run that logged a gap is never answered. The last column
gives the shift of the first table, split into the part between tasks and the part within tasks.

```
python -I scripts/abstention_kinds.py OUT/ results/<set>_tasks.json --tables verdict \
  --regimes fp_base,fp_gold,fp_both,fp_base_funcs,fp_both_funcs,fp_both_funcs_nofacts,fp_base_files,fp_gold_files,control_full
```

`<set>_tasks.json` is `heldout_tasks.json`, `heldout2_tasks.json` or `heldout3_tasks.json`, and for
the development run `audit_tasks.json`.

### development, frozen (`77d100a`)

| regime | correct candidates | answered | logged a gap | wrong candidates | answered | logged a gap | shift, points: between tasks, within tasks |
|---|---:|---:|---:|---:|---:|---:|---:|
| `fp_base` | 624 | 267 (43%) | 331 (53%) | 617 | 323 (52%) | 243 (39%) | -5.0: +0.4, -5.4 |
| `fp_gold` | 624 | 364 (58%) | 230 (37%) | 617 | 326 (53%) | 237 (38%) | +2.5: +0.2, +2.3 |
| `fp_both` | 624 | 365 (58%) | 229 (37%) | 617 | 345 (56%) | 217 (35%) | +1.1: +0.2, +0.9 |
| `fp_base_funcs` | 624 | 457 (73%) | 126 (20%) | 617 | 481 (78%) | 69 (11%) | -1.6: +0.1, -1.6 |
| `fp_both_funcs` | 624 | 555 (89%) | 28 (4%) | 617 | 501 (81%) | 45 (7%) | +2.3: 0.0, +2.2 |
| `fp_both_funcs_nofacts` | 624 | 382 (61%) | 21 (3%) | 617 | 345 (56%) | 38 (6%) | +2.3: +0.3, +1.9 |
| `fp_base_files` | 624 | 606 (97%) | 0 (0%) | 617 | 577 (94%) | 0 (0%) | +0.9: 0.0, +0.9 |
| `fp_gold_files` | 624 | 618 (99%) | 0 (0%) | 617 | 580 (94%) | 0 (0%) | +1.3: 0.0, +1.3 |
| `control_full` | 624 | 624 (100%) | 0 (0%) | 617 | 617 (100%) | 0 (0%) | 0.0: 0.0, 0.0 |

### held-out set 1 (`77d100a`)

| regime | correct candidates | answered | logged a gap | wrong candidates | answered | logged a gap | shift, points: between tasks, within tasks |
|---|---:|---:|---:|---:|---:|---:|---:|
| `fp_base` | 476 | 136 (29%) | 295 (62%) | 540 | 218 (40%) | 259 (48%) | -8.4: -0.9, -7.5 |
| `fp_gold` | 476 | 157 (33%) | 268 (56%) | 540 | 212 (39%) | 264 (49%) | -4.3: -0.4, -3.9 |
| `fp_both` | 476 | 161 (34%) | 266 (56%) | 540 | 234 (43%) | 241 (45%) | -6.1: -0.4, -5.7 |
| `fp_base_funcs` | 476 | 375 (79%) | 68 (14%) | 540 | 411 (76%) | 69 (13%) | +0.9: -0.2, +1.0 |
| `fp_both_funcs` | 476 | 396 (83%) | 47 (10%) | 540 | 420 (78%) | 59 (11%) | +1.7: +0.2, +1.5 |
| `fp_both_funcs_nofacts` | 476 | 217 (46%) | 49 (10%) | 540 | 231 (43%) | 63 (12%) | +1.6: +0.6, +1.0 |
| `fp_base_files` | 476 | 462 (97%) | 0 (0%) | 540 | 501 (93%) | 0 (0%) | +1.1: +0.2, +0.9 |
| `fp_gold_files` | 476 | 460 (97%) | 0 (0%) | 540 | 501 (93%) | 0 (0%) | +1.0: +0.3, +0.8 |
| `control_full` | 476 | 468 (98%) | 0 (0%) | 540 | 527 (98%) | 0 (0%) | +0.2: +0.2, 0.0 |

### held-out set 2 (`23638ed`)

| regime | correct candidates | answered | logged a gap | wrong candidates | answered | logged a gap | shift, points: between tasks, within tasks |
|---|---:|---:|---:|---:|---:|---:|---:|
| `fp_base` | 61 | 19 (31%) | 30 (49%) | 118 | 62 (53%) | 53 (45%) | -10.6: -9.7, -0.9 |
| `fp_gold` | 61 | 20 (33%) | 29 (48%) | 118 | 62 (53%) | 53 (45%) | -9.7: -9.4, -0.3 |
| `fp_both` | 61 | 20 (33%) | 29 (48%) | 118 | 62 (53%) | 53 (45%) | -9.7: -9.4, -0.3 |
| `fp_base_funcs` | 61 | 45 (74%) | 10 (16%) | 118 | 102 (86%) | 13 (11%) | -3.5: -3.5, 0.0 |
| `fp_both_funcs` | 61 | 53 (87%) | 2 (3%) | 118 | 104 (88%) | 11 (9%) | -0.3: -1.5, +1.2 |
| `fp_both_funcs_nofacts` | 61 | 30 (49%) | 1 (2%) | 118 | 56 (47%) | 10 (8%) | +0.8: -1.4, +2.2 |
| `fp_base_files` | 61 | 61 (100%) | 0 (0%) | 118 | 116 (98%) | 0 (0%) | +0.4: +0.2, +0.2 |
| `fp_gold_files` | 61 | 61 (100%) | 0 (0%) | 118 | 116 (98%) | 0 (0%) | +0.4: +0.2, +0.2 |
| `control_full` | 62 | 62 (100%) | 0 (0%) | 124 | 124 (100%) | 0 (0%) | 0.0: 0.0, 0.0 |

### held-out set 3 (`23638ed`)

| regime | correct candidates | answered | logged a gap | wrong candidates | answered | logged a gap | shift, points: between tasks, within tasks |
|---|---:|---:|---:|---:|---:|---:|---:|
| `fp_base` | 22 | 17 (77%) | 5 (23%) | 627 | 268 (43%) | 182 (29%) | +2.6: +2.3, +0.2 |
| `fp_gold` | 22 | 17 (77%) | 5 (23%) | 621 | 260 (42%) | 194 (31%) | +2.7: +2.5, +0.2 |
| `fp_both` | 22 | 17 (77%) | 5 (23%) | 621 | 275 (44%) | 171 (28%) | +2.4: +2.2, +0.2 |
| `fp_base_funcs` | 22 | 17 (77%) | 1 (5%) | 627 | 403 (64%) | 43 (7%) | +0.7: +0.5, +0.2 |
| `fp_both_funcs` | 22 | 17 (77%) | 1 (5%) | 621 | 408 (66%) | 36 (6%) | +0.6: +0.4, +0.2 |
| `fp_both_funcs_nofacts` | 22 | 8 (36%) | 0 (0%) | 621 | 298 (48%) | 25 (4%) | -0.8: -1.0, +0.2 |
| `fp_base_files` | 22 | 18 (82%) | 0 (0%) | 627 | 476 (76%) | 0 (0%) | +0.3: +0.1, +0.1 |
| `fp_gold_files` | 22 | 18 (82%) | 0 (0%) | 621 | 476 (77%) | 0 (0%) | +0.2: +0.1, +0.1 |
| `control_full` | 22 | 18 (82%) | 0 (0%) | 627 | 625 (100%) | 0 (0%) | -0.6: -0.6, +0.1 |
