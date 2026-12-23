# Why the abstaining grader declines to grade

For each regime, the candidates the abstaining grader answers, and for the rest the kinds of
main-tier record their runs logged, or the stop that ended them: mostly what the reconstruction
lacked when it declined. Two kinds are limits of the harness rather than of the reconstruction
(`child`, `leak`), and so is `patchfail` where the patch holds a part the harness does not apply (a
link, in 17 runs on held-out set 1; a submodule, in 16 on held-out set 3); in its other 42 runs (6
on the development tasks, 5 on held-out set 1, 31 on held-out set 3) the patch creates a file that
the reconstruction holds from a trace and the real repository lacks. On held-out set 1 those three
kinds make all 21 of the whole-repository control's abstentions; on held-out set 3 the control's 6
abstentions are the run whose patch holds that submodule and 5 runs that logged `datagap` alone, in
two tasks. A second table says how those runs ended: before any required test had an outcome, after
every one had, or, for one development candidate in eight regimes, after some.
`scripts/abstention_kinds.py` reads `scripts/dyn_run.py`'s raw results with
`scripts/recount_dyn.py`'s rules (the tasks graded, the candidates with a real verdict, the regimes
not left out of a task; a listing is no gap in the control), and counts those candidates, so a task
graded in which no candidate has a real verdict counts in neither table (5 of held-out set 3's 123,
whose candidates the real checkout could not take). A run's `hits` hold every kind it logged, so the
counts are complete; a run that logged several kinds counts once under each. No protocol named these
counts in advance: they are a reading of the published results after the fact.

The kinds ([method](../docs/method.md), [soundness contract](../docs/soundness.md)):

| kind | the run... |
|---|---|
| `gap` | ran or reached code the reconstruction lacks: a line of a def it does not have, a definition it gave up or, with static facts, one under a hidden decorator; with static facts also a hidden statement that does more than bind names, where it would run, and a witnessed statement the build put outside its own scope or branch |
| `gap_out` | showed such a line in its test output |
| `stub` | imported a module known only to exist |
| `nsinit` | imported or searched a package whose `__init__.py` is unknown |
| `undef` | looked up, at module or class level, a name that lines the reconstruction lacks could bind |
| `undef_out` | failed, in its test output, on a name no file of the reconstruction defines |
| `datagap` | read, probed, listed or used a path the real repository may hold and the reconstruction lacks, or read a file it holds only in part, or ran a partial module as a program |
| `pathgap` | used a path at or below one known to exist that the reconstruction does not make, below a name known only to exist, or below a directory whose entries are unknown, or could not run a file of the repository |
| `dirgap` | listed a directory whose entries are unknown |
| `tryexit` | left a `try` whose handlers are hidden |
| `child` | started a child Python without the hooks |
| `leak` | touched the real checkout |
| `patchfail` | carried a patch the reconstruction could not take |

What it shows:

* **From one failed trace, most abstaining runs never start a required test.** With `trace_f0` the
  grader answered 6% of the development candidates, none on held-out sets 1 and 2, and 3% on
  held-out set 3 (16 of 630). In 80% of its abstentions on the development tasks (936 of 1,169), 88%
  on held-out set 1 (897 of 1,016), 82% on held-out set 2 (153 of 186) and 86% on held-out set 3
  (529 of 614), no required test had an outcome, and in nearly all of them an import failed (924,
  894, 153 and 523 runs: pytest's collection error, or an `ImportError` raised by a `conftest.py` or
  a plugin). None of these runs logged a `gap`. A failed trace shows the code its agent read and
  edited, not the module-level code the tests import: the names it binds, the packages'
  `__init__.py`, the modules the agent never opened. A test module whose imports fail runs none of
  its tests. The other abstaining runs (233, 119, 33 and 85) ran every required test and abstained
  on records logged as they ran: on the development tasks and held-out sets 1 and 3 most often a
  lookup of a name the trace did not show (`undef`, `undef_out`; in 79 of the 85 on set 3), on
  held-out set 2 most often a package whose `__init__.py` is unknown (`nsinit`, 27 of 33). The
  static facts of the files the trace saw (`trace_f0_facts`) do not change this (6%, 2%, 0% and 3%
  answered).
* **With the verifier footprint, gaps become the largest kind, except on held-out set 3.** With
  whole functions from the base and gold runs and their facts (`fp_both_funcs`), most abstaining
  runs ran their tests on the development tasks and held-out sets 1 and 3 (86%, 77% and 62%), and a
  `gap` is in 73 of the 185 abstentions (39%), 106 of 200 (53%), 13 of 22 (59%) and 37 of 218 (17%),
  beside lookups (`undef`, `undef_out`) and, on the development tasks and held-out sets 1 and 3,
  data gaps (`datagap`). Not all of those gaps are code only a candidate reaches: in the same
  reconstruction the base and gold runs themselves log a gap in 3, 10, 2 and 7 tasks, and 24 of the
  73, 61 of the 106, 8 of the 13 and 23 of the 37 candidates' runs logged a gap at a place one of
  those runs logged too: code those runs reach in the reconstruction that their own footprints left
  out. On held-out set 2, 17 of the 22 abstaining runs, in 5 tasks, still ran no required test. On
  held-out set 3 the largest kind is `undef_out`, in 142 of the 218: all are wrong candidates' runs,
  and 128 of them, in 26 tasks, fail on a name the base run fails on too.
* **What static facts buy is the lookups.** Without them (`fp_both_funcs_nofacts`) `undef` is logged
  in 460 of 514, 486 of 568, 89 of 93 and 275 of 337 abstentions: lookups, in a partial module, of
  names that lines the reconstruction lacks could bind. The facts say which names those lines bind,
  and with them the grader answers 85%, 80%, 88% and 66% of the candidates instead of 59%, 44%, 48%
  and 48%.

```
python -I scripts/abstention_kinds.py OUT/ results/<set>_tasks.json
```

over the raw results in `results/data/` (`<set>_tasks.json` is `heldout_tasks.json`,
`heldout2_tasks.json` or `heldout3_tasks.json`, and for the development run `audit_tasks.json`). In
the first table each kind's count is followed, in brackets, by the runs that logged that kind alone;
a stopped run is one stopped by the timeout or the storm guard before every required test had an
outcome. In the second, a task is counted when one or more of its runs ended that way, and an import
failed when the run's output carries `dyn_run.py`'s tag for pytest's collection error
(`collect_error`), an `ImportError` or a `ModuleNotFoundError`; the last column counts the runs in
which some required tests had an outcome and others did not.

## development, frozen (`77d100a`)

| regime | candidates | answered | abstained | runs logging each kind, of those abstained (that kind alone) | stopped |
|---|---:|---:|---:|---|---:|
| `trace_f0` | 1241 | 72 (6%) | 1169 | undef_out 713 (178), undef 686 (193), nsinit 228 (48), stub 166 (153), gap 46 (0), datagap 36 (24), pathgap 2 (0) | 0 |
| `trace_f0_facts` | 1241 | 72 (6%) | 1169 | undef_out 693 (178), undef 684 (193), nsinit 228 (48), stub 166 (153), gap 90 (9), datagap 36 (24), pathgap 2 (0) | 0 |
| `trace_f1` | 1241 | 62 (5%) | 1179 | undef_out 781 (240), undef 682 (135), nsinit 213 (47), stub 146 (130), datagap 36 (12), gap 19 (0), pathgap 12 (0), dirgap 12 (11), patchfail 1 (0) | 0 |
| `trace_s0` | 1241 | 48 (4%) | 1193 | undef_out 831 (234), undef 783 (181), nsinit 213 (60), stub 63 (47), gap 56 (0), pathgap 38 (0), datagap 24 (12) | 0 |
| `trace_f0_files` | 1241 | 203 (16%) | 1038 | undef 546 (240), undef_out 504 (185), nsinit 228 (72), stub 166 (153), datagap 12 (12), dirgap 8 (8), pathgap 2 (0) | 0 |
| `stitch_all` | 1241 | 242 (20%) | 999 | undef 458 (251), stub 402 (378), undef_out 266 (59), pathgap 71 (1), datagap 60 (30), gap 23 (12), nsinit 12 (0), dirgap 12 (11), patchfail 5 (1) | 0 |
| `stitch_files` | 1241 | 308 (25%) | 933 | undef 404 (276), stub 402 (380), undef_out 195 (66), pathgap 71 (13), datagap 24 (12), nsinit 12 (0), dirgap 12 (11) | 0 |
| `fp_base` | 1241 | 590 (48%) | 651 | gap 574 (393), tryexit 137 (33), undef 57 (9), undef_out 35 (32), datagap 23 (1), pathgap 7 (0), dirgap 6 (0), stub 1 (1) | 2 |
| `fp_gold` | 1241 | 690 (56%) | 551 | gap 467 (307), tryexit 137 (36), undef 57 (21), undef_out 27 (24), datagap 23 (1), stub 1 (1), pathgap 1 (0) | 2 |
| `fp_both` | 1241 | 710 (57%) | 531 | gap 446 (287), tryexit 137 (37), undef 57 (21), undef_out 27 (24), datagap 23 (1), stub 1 (1), pathgap 1 (0) | 2 |
| `fp_base+trace_f0` | 1241 | 762 (61%) | 479 | gap 399 (270), tryexit 96 (45), undef 36 (0), undef_out 31 (23), datagap 23 (1), pathgap 15 (0), stub 10 (10), dirgap 6 (0) | 2 |
| `fp_base_funcs` | 1241 | 938 (76%) | 303 | gap 195 (165), undef 57 (44), undef_out 42 (41), datagap 24 (12), pathgap 15 (9), dirgap 6 (0), stub 1 (1) | 12 |
| `fp_both_funcs` | 1241 | 1056 (85%) | 185 | gap 73 (61), undef 57 (56), undef_out 34 (33), datagap 24 (12), pathgap 9 (9), stub 1 (1) | 12 |
| `fp_both_funcs_nofacts` | 1241 | 727 (59%) | 514 | undef 460 (387), gap 59 (21), undef_out 34 (20), datagap 24 (12), pathgap 9 (0), stub 1 (1) | 12 |
| `fp_base_files` | 1241 | 1183 (95%) | 58 | undef_out 33 (33), pathgap 15 (9), stub 10 (10), dirgap 6 (0) | 0 |
| `fp_gold_files` | 1241 | 1198 (97%) | 43 | undef_out 33 (33), pathgap 9 (9), stub 1 (1) | 0 |
| `control_full` | 1241 | 1241 (100%) | 0 | – | 0 |

| regime | abstained | no required test ran (tasks) | of those, an import failed | of those, logged a gap | every required test ran (tasks) | of those, one or more passed | some ran |
|---|---:|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 1169 | 936 (80%; 79) | 924 | 0 | 233 (20%; 21) | 104 | 0 |
| `trace_f0_facts` | 1169 | 936 (80%; 79) | 924 | 32 | 233 (20%; 21) | 92 | 0 |
| `trace_f1` | 1179 | 984 (83%; 84) | 972 | 0 | 195 (17%; 18) | 78 | 0 |
| `trace_s0` | 1193 | 947 (79%; 79) | 935 | 0 | 246 (21%; 22) | 105 | 0 |
| `trace_f0_files` | 1038 | 839 (81%; 72) | 827 | 0 | 198 (19%; 19) | 81 | 1 |
| `stitch_all` | 999 | 798 (80%; 69) | 787 | 23 | 201 (20%; 21) | 119 | 0 |
| `stitch_files` | 933 | 750 (80%; 65) | 739 | 0 | 182 (20%; 18) | 100 | 1 |
| `fp_base` | 651 | 47 (7%; 14) | 33 | 25 | 604 (93%; 69) | 433 | 0 |
| `fp_gold` | 551 | 30 (5%; 12) | 16 | 17 | 520 (94%; 65) | 383 | 1 |
| `fp_both` | 531 | 30 (6%; 12) | 16 | 17 | 500 (94%; 63) | 363 | 1 |
| `fp_base+trace_f0` | 479 | 45 (9%; 13) | 31 | 23 | 434 (91%; 51) | 325 | 0 |
| `fp_base_funcs` | 303 | 42 (14%; 10) | 30 | 21 | 261 (86%; 41) | 214 | 0 |
| `fp_both_funcs` | 185 | 25 (14%; 8) | 13 | 13 | 159 (86%; 32) | 135 | 1 |
| `fp_both_funcs_nofacts` | 514 | 36 (7%; 15) | 24 | 12 | 477 (93%; 54) | 443 | 1 |
| `fp_base_files` | 58 | 21 (36%; 7) | 21 | 0 | 36 (62%; 10) | 27 | 1 |
| `fp_gold_files` | 43 | 12 (28%; 6) | 12 | 0 | 30 (70%; 10) | 21 | 1 |

## held-out set 1 (`77d100a`)

| regime | candidates | answered | abstained | runs logging each kind, of those abstained (that kind alone) | stopped |
|---|---:|---:|---:|---|---:|
| `trace_f0` | 1016 | 0 (0%) | 1016 | undef_out 725 (241), undef 544 (116), nsinit 214 (34), stub 133 (102), pathgap 14 (0), dirgap 12 (0), gap 10 (0), leak 8 (0), gap_out 7 (0), patchfail 1 (0) | 0 |
| `trace_f0_facts` | 1016 | 20 (2%) | 996 | undef_out 715 (241), undef 514 (96), nsinit 214 (34), stub 133 (102), gap 30 (10), pathgap 14 (0), dirgap 12 (0), leak 8 (0), gap_out 7 (0), patchfail 1 (0) | 0 |
| `trace_f1` | 1016 | 8 (1%) | 1008 | undef_out 686 (207), undef 553 (111), nsinit 219 (22), stub 138 (125), gap 20 (12), datagap 12 (0), dirgap 12 (0), pathgap 9 (0), leak 8 (0), gap_out 7 (0), patchfail 1 (0) | 0 |
| `trace_s0` | 1016 | 1 (0%) | 1015 | undef_out 681 (200), undef 561 (144), nsinit 234 (21), stub 133 (119), pathgap 29 (0), dirgap 12 (0), gap 8 (0), leak 8 (0), gap_out 7 (0), patchfail 3 (0) | 0 |
| `trace_f0_files` | 1016 | 82 (8%) | 934 | undef_out 609 (252), undef 440 (120), nsinit 214 (35), stub 143 (112), pathgap 14 (0), child 12 (0), dirgap 12 (0), leak 8 (0), patchfail 1 (0) | 0 |
| `stitch_all` | 1016 | 77 (8%) | 939 | stub 466 (389), undef 405 (155), undef_out 285 (54), nsinit 52 (9), pathgap 48 (0), datagap 35 (0), dirgap 19 (6), gap 10 (0), leak 8 (0), patchfail 4 (0) | 0 |
| `stitch_files` | 1016 | 139 (14%) | 877 | stub 498 (444), undef 300 (151), undef_out 183 (55), pathgap 60 (12), nsinit 52 (9), dirgap 19 (6), child 12 (0), leak 8 (0), patchfail 1 (0) | 0 |
| `fp_base` | 1016 | 354 (35%) | 662 | gap 537 (438), tryexit 93 (38), undef 63 (25), undef_out 38 (17), datagap 29 (5), gap_out 17 (17), child 11 (11), leak 8 (8), patchfail 1 (1) | 14 |
| `fp_gold` | 1016 | 369 (36%) | 647 | gap 515 (424), tryexit 93 (43), undef 63 (24), undef_out 35 (18), datagap 29 (5), gap_out 17 (17), child 11 (11), leak 8 (8), stub 2 (2), patchfail 1 (1) | 14 |
| `fp_both` | 1016 | 395 (39%) | 621 | gap 490 (400), tryexit 93 (43), undef 63 (25), undef_out 35 (18), datagap 29 (5), gap_out 17 (17), child 11 (11), leak 8 (8), patchfail 1 (1) | 14 |
| `fp_base+trace_f0` | 1016 | 429 (42%) | 587 | gap 455 (376), tryexit 82 (39), undef 62 (25), undef_out 37 (19), datagap 29 (9), gap_out 17 (17), child 12 (11), leak 8 (8), patchfail 1 (1) | 14 |
| `fp_base_funcs` | 1016 | 786 (77%) | 230 | gap 131 (107), undef 50 (25), undef_out 41 (23), datagap 29 (11), child 12 (12), leak 8 (8), gap_out 6 (6), patchfail 1 (1) | 25 |
| `fp_both_funcs` | 1016 | 816 (80%) | 200 | gap 106 (86), undef 50 (25), undef_out 37 (23), datagap 30 (12), child 12 (12), leak 8 (8), patchfail 1 (1) | 25 |
| `fp_both_funcs_nofacts` | 1016 | 448 (44%) | 568 | undef 486 (387), gap 112 (22), undef_out 37 (21), datagap 29 (11), child 12 (12), leak 8 (8), patchfail 1 (1) | 25 |
| `fp_base_files` | 1016 | 963 (95%) | 53 | undef_out 23 (23), child 12 (12), undef 9 (9), leak 8 (8), patchfail 1 (1) | 0 |
| `fp_gold_files` | 1016 | 961 (95%) | 55 | undef_out 23 (23), child 12 (12), undef 9 (9), leak 8 (8), stub 2 (2), patchfail 1 (1) | 0 |
| `control_full` | 1016 | 995 (98%) | 21 | child 12 (12), leak 8 (8), patchfail 1 (1) | 0 |

| regime | abstained | no required test ran (tasks) | of those, an import failed | of those, logged a gap | every required test ran (tasks) | of those, one or more passed | some ran |
|---|---:|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 1016 | 897 (88%; 88) | 894 | 0 | 119 (12%; 13) | 34 | 0 |
| `trace_f0_facts` | 996 | 877 (88%; 86) | 874 | 20 | 119 (12%; 13) | 34 | 0 |
| `trace_f1` | 1008 | 858 (85%; 85) | 855 | 0 | 150 (15%; 16) | 35 | 0 |
| `trace_s0` | 1015 | 896 (88%; 88) | 893 | 0 | 119 (12%; 13) | 23 | 0 |
| `trace_f0_files` | 934 | 831 (89%; 81) | 831 | 0 | 103 (11%; 12) | 30 | 0 |
| `stitch_all` | 939 | 819 (87%; 82) | 816 | 0 | 120 (13%; 16) | 60 | 0 |
| `stitch_files` | 877 | 763 (87%; 76) | 763 | 0 | 114 (13%; 14) | 55 | 0 |
| `fp_base` | 662 | 134 (20%; 17) | 100 | 113 | 528 (80%; 69) | 453 | 0 |
| `fp_gold` | 647 | 136 (21%; 17) | 102 | 113 | 511 (79%; 69) | 415 | 0 |
| `fp_both` | 621 | 132 (21%; 17) | 98 | 111 | 489 (79%; 68) | 414 | 0 |
| `fp_base+trace_f0` | 587 | 120 (20%; 15) | 86 | 100 | 467 (80%; 62) | 403 | 0 |
| `fp_base_funcs` | 230 | 48 (21%; 8) | 23 | 39 | 182 (79%; 39) | 173 | 0 |
| `fp_both_funcs` | 200 | 46 (23%; 8) | 21 | 37 | 154 (77%; 37) | 145 | 0 |
| `fp_both_funcs_nofacts` | 568 | 49 (9%; 11) | 24 | 37 | 519 (91%; 64) | 505 | 0 |
| `fp_base_files` | 53 | 6 (11%; 1) | 6 | 0 | 47 (89%; 14) | 40 | 0 |
| `fp_gold_files` | 55 | 8 (15%; 1) | 8 | 0 | 47 (85%; 14) | 40 | 0 |
| `control_full` | 21 | 0 (0%; 0) | 0 | 0 | 21 (100%; 3) | 21 | 0 |

## held-out set 2 (`23638ed`)

| regime | candidates | answered | abstained | runs logging each kind, of those abstained (that kind alone) | stopped |
|---|---:|---:|---:|---|---:|
| `trace_f0` | 186 | 0 (0%) | 186 | nsinit 124 (6), undef_out 115 (15), stub 82 (35), undef 62 (0), datagap 30 (0), pathgap 14 (0) | 0 |
| `trace_f0_facts` | 186 | 0 (0%) | 186 | nsinit 124 (6), undef_out 115 (15), stub 82 (35), undef 61 (0), datagap 30 (0), pathgap 14 (0) | 0 |
| `trace_f1` | 133 | 0 (0%) | 133 | undef_out 94 (7), nsinit 91 (7), undef 61 (0), stub 58 (0), datagap 35 (0) | 0 |
| `trace_s0` | 186 | 0 (0%) | 186 | nsinit 130 (17), undef_out 107 (0), undef 99 (0), stub 71 (28), datagap 37 (0), pathgap 6 (0) | 0 |
| `trace_f0_files` | 186 | 7 (4%) | 179 | nsinit 124 (6), undef_out 97 (15), stub 82 (35), undef 50 (0), datagap 30 (0), pathgap 14 (0) | 0 |
| `stitch_all` | 186 | 7 (4%) | 179 | stub 161 (66), undef 77 (0), undef_out 57 (7), datagap 30 (0), nsinit 23 (2), pathgap 11 (0) | 0 |
| `stitch_files` | 186 | 14 (8%) | 172 | stub 161 (73), undef 63 (0), undef_out 36 (7), datagap 30 (0), nsinit 23 (2), pathgap 11 (0) | 0 |
| `fp_base` | 179 | 81 (45%) | 98 | gap 83 (63), tryexit 26 (6), undef_out 9 (2), undef 7 (0) | 6 |
| `fp_gold` | 179 | 82 (46%) | 97 | gap 82 (61), tryexit 27 (6), undef_out 9 (2), undef 7 (0) | 6 |
| `fp_both` | 179 | 82 (46%) | 97 | gap 82 (61), tryexit 27 (6), undef_out 9 (2), undef 7 (0) | 6 |
| `fp_base+trace_f0` | 179 | 95 (53%) | 84 | gap 69 (60), tryexit 15 (6), undef_out 9 (2), undef 7 (0) | 0 |
| `fp_base_funcs` | 179 | 147 (82%) | 32 | gap 23 (23), undef_out 9 (2), undef 7 (0) | 0 |
| `fp_both_funcs` | 179 | 157 (88%) | 22 | gap 13 (13), undef_out 9 (2), undef 7 (0) | 0 |
| `fp_both_funcs_nofacts` | 179 | 86 (48%) | 93 | undef 89 (73), gap 11 (2), undef_out 9 (2) | 0 |
| `fp_base_files` | 179 | 177 (99%) | 2 | undef_out 2 (2) | 0 |
| `fp_gold_files` | 179 | 177 (99%) | 2 | undef_out 2 (2) | 0 |
| `control_full` | 186 | 186 (100%) | 0 | – | 0 |

| regime | abstained | no required test ran (tasks) | of those, an import failed | of those, logged a gap | every required test ran (tasks) | of those, one or more passed | some ran |
|---|---:|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 186 | 153 (82%; 23) | 153 | 0 | 33 (18%; 6) | 11 | 0 |
| `trace_f0_facts` | 186 | 153 (82%; 23) | 153 | 0 | 33 (18%; 6) | 11 | 0 |
| `trace_f1` | 133 | 112 (84%; 16) | 112 | 0 | 21 (16%; 3) | 7 | 0 |
| `trace_s0` | 186 | 149 (80%; 23) | 149 | 0 | 37 (20%; 7) | 8 | 0 |
| `trace_f0_files` | 179 | 142 (79%; 22) | 142 | 0 | 37 (21%; 7) | 15 | 0 |
| `stitch_all` | 179 | 136 (76%; 22) | 129 | 0 | 43 (24%; 8) | 21 | 0 |
| `stitch_files` | 172 | 129 (75%; 21) | 122 | 0 | 43 (25%; 8) | 21 | 0 |
| `fp_base` | 98 | 25 (26%; 7) | 12 | 17 | 73 (74%; 17) | 58 | 0 |
| `fp_gold` | 97 | 25 (26%; 7) | 12 | 17 | 72 (74%; 16) | 58 | 0 |
| `fp_both` | 97 | 25 (26%; 7) | 12 | 17 | 72 (74%; 16) | 58 | 0 |
| `fp_base+trace_f0` | 84 | 19 (23%; 6) | 12 | 11 | 65 (77%; 16) | 56 | 0 |
| `fp_base_funcs` | 32 | 17 (53%; 5) | 10 | 9 | 15 (47%; 7) | 7 | 0 |
| `fp_both_funcs` | 22 | 17 (77%; 5) | 10 | 9 | 5 (23%; 5) | 4 | 0 |
| `fp_both_funcs_nofacts` | 93 | 11 (12%; 5) | 4 | 0 | 82 (88%; 16) | 78 | 0 |
| `fp_base_files` | 2 | 1 (50%; 1) | 1 | 0 | 1 (50%; 1) | 1 | 0 |
| `fp_gold_files` | 2 | 1 (50%; 1) | 1 | 0 | 1 (50%; 1) | 1 | 0 |

## held-out set 3 (`23638ed`)

| regime | candidates | answered | abstained | runs logging each kind, of those abstained (that kind alone) | stopped |
|---|---:|---:|---:|---|---:|
| `trace_f0` | 630 | 16 (3%) | 614 | undef_out 431 (37), nsinit 380 (20), undef 240 (0), stub 214 (90), pathgap 42 (0), datagap 36 (0), patchfail 8 (0), gap 6 (0) | 0 |
| `trace_f0_facts` | 630 | 16 (3%) | 614 | undef_out 431 (37), nsinit 380 (20), undef 234 (0), stub 214 (90), pathgap 42 (0), datagap 36 (0), gap 36 (0), patchfail 8 (0) | 0 |
| `trace_f1` | 628 | 23 (4%) | 605 | undef_out 399 (24), nsinit 390 (14), undef 239 (0), stub 201 (65), datagap 44 (5), pathgap 31 (0), gap 6 (0), patchfail 1 (0) | 0 |
| `trace_s0` | 19 | 0 (0%) | 19 | undef_out 11 (4), nsinit 11 (5), stub 3 (3), undef 1 (0) | 0 |
| `trace_f0_files` | 630 | 32 (5%) | 598 | nsinit 380 (45), undef_out 370 (38), stub 214 (90), undef 178 (0), pathgap 42 (0), datagap 36 (0), patchfail 1 (0) | 0 |
| `stitch_all` | 649 | 46 (7%) | 603 | stub 490 (250), undef_out 212 (11), undef 165 (0), nsinit 131 (7), datagap 49 (11), pathgap 29 (0), gap 12 (0), patchfail 11 (0) | 0 |
| `stitch_files` | 649 | 57 (9%) | 592 | stub 490 (257), undef_out 194 (11), undef 153 (0), nsinit 131 (7), datagap 49 (11), pathgap 29 (0), patchfail 1 (0) | 0 |
| `fp_base` | 649 | 285 (44%) | 364 | gap 187 (120), undef_out 141 (124), tryexit 74 (34), undef 31 (9), datagap 18 (7), patchfail 1 (0) | 0 |
| `fp_gold` | 643 | 277 (43%) | 366 | gap 199 (131), undef_out 131 (117), tryexit 75 (34), undef 31 (7), datagap 18 (7), patchfail 1 (0) | 0 |
| `fp_both` | 643 | 292 (45%) | 351 | gap 176 (111), undef_out 136 (122), tryexit 74 (34), undef 31 (10), datagap 18 (7), patchfail 1 (0) | 0 |
| `fp_base+trace_f0` | 630 | 296 (47%) | 334 | gap 150 (87), undef_out 144 (129), tryexit 68 (35), undef 30 (10), datagap 18 (7), patchfail 8 (0) | 0 |
| `fp_base_funcs` | 649 | 420 (65%) | 229 | undef_out 147 (143), gap 44 (30), undef 32 (17), datagap 22 (22), patchfail 1 (0) | 0 |
| `fp_both_funcs` | 643 | 425 (66%) | 218 | undef_out 142 (139), gap 37 (23), undef 32 (18), datagap 22 (22), patchfail 1 (0) | 0 |
| `fp_both_funcs_nofacts` | 643 | 306 (48%) | 337 | undef 275 (147), undef_out 143 (48), gap 25 (2), datagap 23 (12), patchfail 1 (0) | 0 |
| `fp_base_files` | 649 | 494 (76%) | 155 | undef_out 144 (143), datagap 11 (11), patchfail 1 (0) | 0 |
| `fp_gold_files` | 643 | 494 (77%) | 149 | undef_out 138 (137), datagap 11 (11), patchfail 1 (0) | 0 |
| `control_full` | 649 | 643 (99%) | 6 | datagap 5 (5), patchfail 1 (1) | 0 |

| regime | abstained | no required test ran (tasks) | of those, an import failed | of those, logged a gap | every required test ran (tasks) | of those, one or more passed | some ran |
|---|---:|---:|---:|---:|---:|---:|---:|
| `trace_f0` | 614 | 529 (86%; 96) | 523 | 0 | 85 (14%; 16) | 22 | 0 |
| `trace_f0_facts` | 614 | 529 (86%; 96) | 523 | 18 | 85 (14%; 16) | 22 | 0 |
| `trace_f1` | 605 | 516 (85%; 93) | 510 | 0 | 89 (15%; 16) | 27 | 0 |
| `trace_s0` | 19 | 14 (74%; 4) | 14 | 0 | 5 (26%; 1) | 0 | 0 |
| `trace_f0_files` | 598 | 507 (85%; 92) | 501 | 0 | 91 (15%; 17) | 28 | 0 |
| `stitch_all` | 603 | 476 (79%; 91) | 476 | 0 | 127 (21%; 22) | 68 | 0 |
| `stitch_files` | 592 | 465 (79%; 88) | 465 | 0 | 127 (21%; 22) | 68 | 0 |
| `fp_base` | 364 | 94 (26%; 26) | 91 | 25 | 270 (74%; 63) | 213 | 0 |
| `fp_gold` | 366 | 94 (26%; 26) | 91 | 25 | 272 (74%; 62) | 216 | 0 |
| `fp_both` | 351 | 94 (27%; 26) | 91 | 25 | 257 (73%; 60) | 207 | 0 |
| `fp_base+trace_f0` | 334 | 88 (26%; 23) | 85 | 14 | 246 (74%; 57) | 193 | 0 |
| `fp_base_funcs` | 229 | 83 (36%; 21) | 83 | 8 | 146 (64%; 36) | 122 | 0 |
| `fp_both_funcs` | 218 | 83 (38%; 21) | 83 | 8 | 135 (62%; 33) | 118 | 0 |
| `fp_both_funcs_nofacts` | 337 | 79 (23%; 21) | 78 | 0 | 258 (77%; 52) | 235 | 0 |
| `fp_base_files` | 155 | 67 (43%; 15) | 67 | 0 | 88 (57%; 19) | 70 | 0 |
| `fp_gold_files` | 149 | 67 (45%; 15) | 67 | 0 | 82 (55%; 18) | 70 | 0 |
| `control_full` | 6 | 0 (0%; 0) | 0 | 0 | 6 (100%; 3) | 6 | 0 |
