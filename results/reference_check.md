# Checking each reconstruction with the task's reference runs

A pipeline that has a task's reference fix (the gold patch) can run it, and the unpatched code (the
base), in each reconstruction before it grades any candidate there. That needs nothing of the real
repository beyond what grading there already needs. Every task graded here was validated in the real
repository: its base fails the required tests and its gold patch passes them.

* **The check** drops a reconstruction (a task in a regime) in which a reference run got a verdict
  from the abstaining grader and it was the wrong one: the base passed, or the gold patch failed,
  with nothing logged.
* **The strict check** keeps a reconstruction only if both reference runs got a verdict and both
  were right, as SWE-bench validates a task. It also drops reconstructions whose reference runs
  abstained.

A candidate's verdict in a dropped reconstruction becomes an abstention.
`scripts/reference_check.py` counts with `scripts/recount_dyn.py`'s rules, so the counts before
either check are the reports'. `scripts/dyn_run.py` already runs both reference runs in every
regime, so the figures below need no new run.

**When it was written.** On the first three runs on frozen harnesses this is a reading after the
fact. A reviewer pointed out that every silent false reject on held-out set 1 fell where the
reconstruction also rejected the gold patch with nothing logged. The script and its figures on those
three runs were committed (`0136a69`) before the third held-out set's results were read, so on that
set the check was fixed in advance. What is said below of the third set was written after its
results were read, the rest before. The set's protocol does not name these figures.

What it shows:

* **On held-out set 1 the check leaves 1 of the 86 silent errors and keeps 97% of the verdicts.** It
  drops the 19 of 1,600 reconstructions in which the gold patch failed with nothing logged. Those
  held all 85 false rejects, among 178 verdicts. The error left is the false accept of a flaky test
  (`fp_gold_files`, [cause F](heldout_causes.md#f-a-flaky-test-flake8)). By task, 1 of the 96 tasks
  still given a verdict has a silent error, against 7 of 97 before.
* **The strict check removes no further error and costs more verdicts.** It also leaves that one
  error, but keeps 89% of set 1's verdicts, 92% of the development run's, 95% of set 2's and 87% of
  set 3's (3,016 of 3,479, in 595 of its 1,818 reconstructions). The reconstructions it drops beyond
  the check's are those whose reference runs abstained or were stopped, and they held no silent
  error.
* **On the development tasks and held-out sets 2 and 3 the check drops nothing.** No reference run
  got a wrong verdict there. Sets 2 and 3 had no silent error, so the third set, on which the check
  was fixed in advance, does not test whether it catches errors: it had none to catch. The
  development run's one silent error, from a test that downloads a file over the network
  ([devfrozen_run.txt](devfrozen_run.txt)), is in a reconstruction in which the gold patch passed,
  so neither check removes it.
* **What it does not catch.** A reconstruction that fails only for some candidates, or a test that
  fails once at random, passes the check. On set 1 all five harness holes behind the false rejects
  also made the gold patch fail, but a hole that touched only code the gold patch does not reach
  would not.

```
python -I scripts/reference_check.py OUT/ results/<set>_tasks.json
```

The columns: reconstructions, the task-regime pairs graded (a regime left out of a task counts in
none); verdicts, the abstaining grader's verdicts on candidates with a real verdict; silent errors,
those that differ from the real verdict (false rejects, false accepts); then for each check, the
reconstructions it keeps, the verdicts in them (and their share of all verdicts) and the silent
errors among those.

## The development tasks, frozen harness `77d100a`

| regime | reconstructions | verdicts; silent errors (false rejects, false accepts) | the check: reconstructions kept; verdicts kept; silent errors | the strict check: reconstructions kept; verdicts kept; silent errors |
|---|---|---|---|---|
| `trace_f0` | 104 | 72; 0 (0, 0) | 104; 72 (100%); 0 (0, 0) | 5; 59 (82%); 0 (0, 0) |
| `trace_f0_facts` | 104 | 72; 0 (0, 0) | 104; 72 (100%); 0 (0, 0) | 5; 59 (82%); 0 (0, 0) |
| `trace_f1` | 104 | 62; 0 (0, 0) | 104; 62 (100%); 0 (0, 0) | 5; 59 (95%); 0 (0, 0) |
| `trace_s0` | 104 | 48; 0 (0, 0) | 104; 48 (100%); 0 (0, 0) | 3; 35 (73%); 0 (0, 0) |
| `trace_f0_files` | 104 | 203; 0 (0, 0) | 104; 203 (100%); 0 (0, 0) | 16; 185 (91%); 0 (0, 0) |
| `stitch_all` | 104 | 242; 0 (0, 0) | 104; 242 (100%); 0 (0, 0) | 19; 222 (92%); 0 (0, 0) |
| `stitch_files` | 104 | 308; 0 (0, 0) | 104; 308 (100%); 0 (0, 0) | 24; 282 (92%); 0 (0, 0) |
| `fp_base` | 104 | 590; 0 (0, 0) | 104; 590 (100%); 0 (0, 0) | 43; 477 (81%); 0 (0, 0) |
| `fp_gold` | 104 | 690; 1 (1, 0) | 104; 690 (100%); 1 (1, 0) | 55; 589 (85%); 1 (1, 0) |
| `fp_both` | 104 | 710; 0 (0, 0) | 104; 710 (100%); 0 (0, 0) | 58; 617 (87%); 0 (0, 0) |
| `fp_base+trace_f0` | 104 | 762; 0 (0, 0) | 104; 762 (100%); 0 (0, 0) | 59; 670 (88%); 0 (0, 0) |
| `fp_base_funcs` | 104 | 938; 0 (0, 0) | 104; 938 (100%); 0 (0, 0) | 74; 833 (89%); 0 (0, 0) |
| `fp_both_funcs` | 104 | 1,056; 0 (0, 0) | 104; 1,056 (100%); 0 (0, 0) | 90; 1,015 (96%); 0 (0, 0) |
| `fp_both_funcs_nofacts` | 104 | 727; 0 (0, 0) | 104; 727 (100%); 0 (0, 0) | 62; 703 (97%); 0 (0, 0) |
| `fp_base_files` | 104 | 1,183; 0 (0, 0) | 104; 1,183 (100%); 0 (0, 0) | 98; 1,146 (97%); 0 (0, 0) |
| `fp_gold_files` | 104 | 1,198; 0 (0, 0) | 104; 1,198 (100%); 0 (0, 0) | 99; 1,158 (97%); 0 (0, 0) |
| all 16 reconstruction regimes | 1,664 | 8,861; 1 (1, 0) | 1,664; 8,861 (100%); 1 (1, 0) | 715; 8,109 (92%); 1 (1, 0) |

Tasks with a silent error, of those with a verdict: 1 of 104 before the checks,
1 of 104 after the check, 1 of 99 after the strict check.

## Held-out set 1, frozen harness `77d100a`

| regime | reconstructions | verdicts; silent errors (false rejects, false accepts) | the check: reconstructions kept; verdicts kept; silent errors | the strict check: reconstructions kept; verdicts kept; silent errors |
|---|---|---|---|---|
| `trace_f0` | 100 | 0; 0 (0, 0) | 100; 0 (–); 0 (0, 0) | 0; 0 (–); 0 (0, 0) |
| `trace_f0_facts` | 100 | 20; 8 (8, 0) | 98; 0 (0%); 0 (0, 0) | 0; 0 (0%); 0 (0, 0) |
| `trace_f1` | 100 | 8; 0 (0, 0) | 100; 8 (100%); 0 (0, 0) | 0; 0 (0%); 0 (0, 0) |
| `trace_s0` | 100 | 1; 0 (0, 0) | 100; 1 (100%); 0 (0, 0) | 0; 0 (0%); 0 (0, 0) |
| `trace_f0_files` | 100 | 82; 6 (6, 0) | 99; 70 (85%); 0 (0, 0) | 7; 70 (85%); 0 (0, 0) |
| `stitch_all` | 100 | 77; 6 (6, 0) | 98; 66 (86%); 0 (0, 0) | 6; 64 (83%); 0 (0, 0) |
| `stitch_files` | 100 | 139; 6 (6, 0) | 98; 128 (92%); 0 (0, 0) | 12; 125 (90%); 0 (0, 0) |
| `fp_base` | 100 | 354; 4 (4, 0) | 99; 345 (97%); 0 (0, 0) | 28; 244 (69%); 0 (0, 0) |
| `fp_gold` | 100 | 369; 4 (4, 0) | 99; 360 (98%); 0 (0, 0) | 29; 255 (69%); 0 (0, 0) |
| `fp_both` | 100 | 395; 4 (4, 0) | 99; 386 (98%); 0 (0, 0) | 33; 294 (74%); 0 (0, 0) |
| `fp_base+trace_f0` | 100 | 429; 5 (5, 0) | 99; 419 (98%); 0 (0, 0) | 40; 353 (82%); 0 (0, 0) |
| `fp_base_funcs` | 100 | 786; 10 (10, 0) | 98; 765 (97%); 0 (0, 0) | 74; 724 (92%); 0 (0, 0) |
| `fp_both_funcs` | 100 | 816; 10 (10, 0) | 98; 795 (97%); 0 (0, 0) | 79; 773 (95%); 0 (0, 0) |
| `fp_both_funcs_nofacts` | 100 | 448; 10 (10, 0) | 98; 427 (95%); 0 (0, 0) | 43; 420 (94%); 0 (0, 0) |
| `fp_base_files` | 100 | 963; 6 (6, 0) | 99; 951 (99%); 0 (0, 0) | 94; 945 (98%); 0 (0, 0) |
| `fp_gold_files` | 100 | 961; 7 (6, 1) | 99; 949 (99%); 1 (0, 1) | 94; 945 (98%); 1 (0, 1) |
| all 16 reconstruction regimes | 1,600 | 5,848; 86 (85, 1) | 1,581; 5,670 (97%); 1 (0, 1) | 539; 5,212 (89%); 1 (0, 1) |

Tasks with a silent error, of those with a verdict: 7 of 97 before the checks,
1 of 96 after the check, 1 of 94 after the strict check.

## Held-out set 2, frozen harness `23638ed`

| regime | reconstructions | verdicts; silent errors (false rejects, false accepts) | the check: reconstructions kept; verdicts kept; silent errors | the strict check: reconstructions kept; verdicts kept; silent errors |
|---|---|---|---|---|
| `trace_f0` | 29 | 0; 0 (0, 0) | 29; 0 (–); 0 (0, 0) | 0; 0 (–); 0 (0, 0) |
| `trace_f0_facts` | 29 | 0; 0 (0, 0) | 29; 0 (–); 0 (0, 0) | 0; 0 (–); 0 (0, 0) |
| `trace_f1` | 19 | 0; 0 (0, 0) | 19; 0 (–); 0 (0, 0) | 0; 0 (–); 0 (0, 0) |
| `trace_s0` | 29 | 0; 0 (0, 0) | 29; 0 (–); 0 (0, 0) | 0; 0 (–); 0 (0, 0) |
| `trace_f0_files` | 29 | 7; 0 (0, 0) | 29; 7 (100%); 0 (0, 0) | 1; 7 (100%); 0 (0, 0) |
| `stitch_all` | 29 | 7; 0 (0, 0) | 29; 7 (100%); 0 (0, 0) | 1; 7 (100%); 0 (0, 0) |
| `stitch_files` | 29 | 14; 0 (0, 0) | 29; 14 (100%); 0 (0, 0) | 2; 14 (100%); 0 (0, 0) |
| `fp_base` | 28 | 81; 0 (0, 0) | 28; 81 (100%); 0 (0, 0) | 12; 71 (88%); 0 (0, 0) |
| `fp_gold` | 28 | 82; 0 (0, 0) | 28; 82 (100%); 0 (0, 0) | 13; 73 (89%); 0 (0, 0) |
| `fp_both` | 28 | 82; 0 (0, 0) | 28; 82 (100%); 0 (0, 0) | 13; 73 (89%); 0 (0, 0) |
| `fp_base+trace_f0` | 28 | 95; 0 (0, 0) | 28; 95 (100%); 0 (0, 0) | 13; 76 (80%); 0 (0, 0) |
| `fp_base_funcs` | 28 | 147; 0 (0, 0) | 28; 147 (100%); 0 (0, 0) | 22; 141 (96%); 0 (0, 0) |
| `fp_both_funcs` | 28 | 157; 0 (0, 0) | 28; 157 (100%); 0 (0, 0) | 25; 156 (99%); 0 (0, 0) |
| `fp_both_funcs_nofacts` | 28 | 86; 0 (0, 0) | 28; 86 (100%); 0 (0, 0) | 14; 86 (100%); 0 (0, 0) |
| `fp_base_files` | 28 | 177; 0 (0, 0) | 28; 177 (100%); 0 (0, 0) | 28; 177 (100%); 0 (0, 0) |
| `fp_gold_files` | 28 | 177; 0 (0, 0) | 28; 177 (100%); 0 (0, 0) | 28; 177 (100%); 0 (0, 0) |
| all 16 reconstruction regimes | 445 | 1,112; 0 (0, 0) | 445; 1,112 (100%); 0 (0, 0) | 172; 1,058 (95%); 0 (0, 0) |

Tasks with a silent error, of those with a verdict: 0 of 28 before the checks,
0 of 28 after the check, 0 of 28 after the strict check.

## Held-out set 3, frozen harness `23638ed`

| regime | reconstructions | verdicts; silent errors (false rejects, false accepts) | the check: reconstructions kept; verdicts kept; silent errors | the strict check: reconstructions kept; verdicts kept; silent errors |
|---|---|---|---|---|
| `trace_f0` | 118 | 16; 0 (0, 0) | 118; 16 (100%); 0 (0, 0) | 3; 16 (100%); 0 (0, 0) |
| `trace_f0_facts` | 118 | 16; 0 (0, 0) | 118; 16 (100%); 0 (0, 0) | 3; 16 (100%); 0 (0, 0) |
| `trace_f1` | 116 | 23; 0 (0, 0) | 116; 23 (100%); 0 (0, 0) | 4; 22 (96%); 0 (0, 0) |
| `trace_s0` | 5 | 0; 0 (0, 0) | 5; 0 (–); 0 (0, 0) | 0; 0 (–); 0 (0, 0) |
| `trace_f0_files` | 118 | 32; 0 (0, 0) | 118; 32 (100%); 0 (0, 0) | 8; 32 (100%); 0 (0, 0) |
| `stitch_all` | 123 | 46; 0 (0, 0) | 123; 46 (100%); 0 (0, 0) | 9; 45 (98%); 0 (0, 0) |
| `stitch_files` | 123 | 57; 0 (0, 0) | 123; 57 (100%); 0 (0, 0) | 14; 56 (98%); 0 (0, 0) |
| `fp_base` | 123 | 285; 0 (0, 0) | 123; 285 (100%); 0 (0, 0) | 36; 183 (64%); 0 (0, 0) |
| `fp_gold` | 122 | 277; 0 (0, 0) | 122; 277 (100%); 0 (0, 0) | 42; 214 (77%); 0 (0, 0) |
| `fp_both` | 122 | 292; 0 (0, 0) | 122; 292 (100%); 0 (0, 0) | 45; 227 (78%); 0 (0, 0) |
| `fp_base+trace_f0` | 118 | 296; 0 (0, 0) | 118; 296 (100%); 0 (0, 0) | 42; 208 (70%); 0 (0, 0) |
| `fp_base_funcs` | 123 | 420; 0 (0, 0) | 123; 420 (100%); 0 (0, 0) | 68; 347 (83%); 0 (0, 0) |
| `fp_both_funcs` | 122 | 425; 0 (0, 0) | 122; 425 (100%); 0 (0, 0) | 79; 407 (96%); 0 (0, 0) |
| `fp_both_funcs_nofacts` | 122 | 306; 0 (0, 0) | 122; 306 (100%); 0 (0, 0) | 58; 295 (96%); 0 (0, 0) |
| `fp_base_files` | 123 | 494; 0 (0, 0) | 123; 494 (100%); 0 (0, 0) | 92; 474 (96%); 0 (0, 0) |
| `fp_gold_files` | 122 | 494; 0 (0, 0) | 122; 494 (100%); 0 (0, 0) | 92; 474 (96%); 0 (0, 0) |
| all 16 reconstruction regimes | 1,818 | 3,479; 0 (0, 0) | 1,818; 3,479 (100%); 0 (0, 0) | 595; 3,016 (87%); 0 (0, 0) |

Tasks with a silent error, of those with a verdict: 0 of 99 before the checks,
0 of 99 after the check, 0 of 88 after the strict check.
