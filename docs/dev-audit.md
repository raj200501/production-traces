# Reward fidelity on the development tasks

Part of [Ghost repos](../README.md).

## Reward fidelity

102 of the 120 audit tasks were graded. Seven could not be installed. In ten, our environment did not
reproduce the task: no `FAIL_TO_PASS` test both passed with the gold patch and failed on the base. The graded tasks hold 1,224 candidate patches, 614 of which pass in the real repository. For
99.7% of them, the real checkout's verdict matches the outcome the trajectory dataset records. The
audit was interrupted once by a container restart and resumed from its saved per-task results with
unchanged code. The builder crashed on the 120th task (EXtra-data). The crash is fixed (self-audit log), but the
task's re-run did not finish in time for these results, so it is not among them. The held-out
protocol ([`results/heldout_protocol.md`](../results/heldout_protocol.md)) calls the audit `out7`.

| regime | tasks | Python source disclosed (median) | strict: correct patches rejected | strict: wrong patches accepted | validated pipeline: envs kept, wrong accepts | abstaining: candidates with a verdict | abstaining: silent errors / verdicts |
|---|---:|---:|---:|---:|---:|---:|---:|
| `control_full` | 102 | 100.0% | 0% (0-4) | 0% (0-4) | 102/102, 0% (0-4) | 100% (96-100) | **0** / 1,223 |
| `trace_f0` | 102 | 6.2% | 93% (86-97) | 0% (0-4) | 12/102, 6% (0-35) | 7% (2-14) | **6** / 85 |
| `trace_f0_facts` | 102 | 6.2% | 93% (86-97) | 0% (0-4) | 12/102, 6% (0-35) | 7% (2-14) | **6** / 85 |
| `trace_f1` | 102 | 5.3% | 91% (84-96) | 0% (0-4) | 13/102, 5% (0-33) | 6% (2-13) | **6** / 75 |
| `trace_s0` | 102 | 5.7% | 95% (89-99) | 0% (0-4) | 10/102, 7% (0-40) | 5% (1-11) | **6** / 61 |
| `trace_f0_files` | 102 | 11.0% | 78% (69-86) | 0% (0-4) | 24/102, 0% (0-14) | 18% (11-27) | **6** / 218 |
| `stitch_all` | 102 | 20.8% | 72% (62-80) | 0% (0-4) | 30/102, 1% (0-13) | 21% (13-30) | **0** / 252 |
| `stitch_files` | 102 | 32.3% | 66% (56-75) | 0% (0-4) | 35/102, 0% (0-10) | 28% (19-38) | **6** / 341 |
| `fp_base` | 102 | 39.9% | 58% (47-67) | 0% (0-4) | 53/102, 1% (0-8) | 44% (34-54) | **10** / 535 |
| `fp_gold` | 102 | 40.2% | 43% (33-53) | 0% (0-4) | 72/102, 0.5% (0.0-5.9) | 51% (41-61) | **10** / 624 |
| `fp_both` | 102 | 40.2% | 43% (33-53) | 0% (0-4) | 71/102, 0.5% (0.0-6.0) | 52% (42-62) | **10** / 640 |
| `fp_base+trace_f0` | 102 | 43.0% | 38% (29-48) | 0% (0-4) | 72/102, 1% (0-7) | 57% (47-67) | **6** / 701 |
| `fp_base_funcs` | 102 | 42.6% | 22% (14-32) | 0% (0-4) | 82/102, 0.4% (0.0-5.2) | 73% (64-82) | **8** / 898 |
| `fp_both_funcs` | 102 | 42.8% | 6% (2-13) | 0% (0-4) | 100/102, 0.2% (0.0-4.0) | 82% (74-89) | **8** / 1,009 |
| `fp_both_funcs_nofacts` | 102 | 42.8% | 5% (2-12) | 0% (0-4) | 101/102, 0.2% (0.0-3.9) | 58% (48-68) | **6** / 711 |
| `fp_base_files` | 102 | 72.0% | 3% (0-9) | 0% (0-4) | 99/102, 0% (0-4) | 91% (83-96) | **12** / 1,110 |
| `fp_gold_files` | 102 | 72.0% | 2% (0-7) | 0% (0-4) | 101/102, 0% (0-4) | 91% (84-96) | **12** / 1,113 |

The numbers are in [`results/reward_fidelity.json`](../results/reward_fidelity.json) (`scripts/analyze_dyn.py`)
and every silent error, by task and regime, in
[`results/reward_fidelity_silent.txt`](../results/reward_fidelity_silent.txt) (`scripts/dyn_silent.py`).

![Per regime: share of correct patches the strict grader rejects, share of candidates the abstaining grader answers, and its silent errors](../results/figures/reward_fidelity.png)

* **A trace alone does not make a grader.** Built from one failed trace (a median 6.2% of the
  Python source), a reconstruction's strict grader rejects 93% of correct patches. It rejects
  them loudly: 99% of its wrong verdicts come with a signal, but so do 93% of its
  correct rejections of wrong patches, so the abstaining grader answers only 7% of
  candidates. Stitching every trace of a task discloses a median 21% of the source, and the
  grader then answers 21%.
* **Validating on the gold patch keeps graders that accept wrong patches.** A pipeline without ground
  truth (simulated here on the required tests) keeps the tests the gold patch passes in the
  reconstruction, and discards the environment if none of them fails on the base. It keeps
  12 of the 102 one-trace environments, and in those it accepts 6% of wrong patches
  (3 tasks). In two of those tasks (three of the four patches) the tests that would
  have caught them failed on the gold patch too, and were dropped; in the third (electionguard) the
  reconstruction passed the very test that fails the patch in the real repository.
* **The verifier footprint gets most of the way.** Disclosing what the tests execute on the base and
  on the gold-patched repository, whole functions at a time (43% of the Python source, plus
  static facts), the
  abstaining grader answers 82% of candidates with 8 silent errors in 1,009
  verdicts. The base footprint alone, line by line (`fp_base`), answers 44%.
* **Abstention is not random.** In `fp_base` the grader answers 49% of wrong patches but
  39% of correct ones: a correct patch runs code the base footprint lacks. Among answered
  candidates 44% pass, against 50% of all candidates, so a reward computed only where
  the grader answers is biased against correct patches. Adding the gold footprint (`fp_both`) removes
  the bias at line grain: it answers 52% of wrong and 53% of correct patches. At
  function grain (`fp_both_funcs`) it reverses: 79% of wrong but 86% of correct
  patches are answered, so 52.4% of answered candidates are correct against 50.2% of
  all (+2.3 points, 95% CI 1.0 to 3.7). The whole-file baselines lean the same way (+1.4 and +1.2 points).
* **Static facts buy coverage.** Without them (`fp_both_funcs_nofacts`), the same source disclosure
  answers 58% instead of 82%: without facts every lookup miss in a partial module is a
  signal, including misses that real code raises too.
* **Silent errors.** Across the 16 reconstruction regimes the abstaining grader made
  118 silent errors in 8,458 verdicts (each candidate counted once per regime; the control
  adds 1,223 verdicts and 0 errors). Every one is a false reject; no regime accepted a
  wrong patch silently. 48 of them come from runs that logged an any-tier event. They come
  from 8 tasks:
  * submitit, in every one-trace regime (30 runs): with `submitit/auto/__init__.py` unknown, pytest
    imports the test module as a top-level module and its relative import fails at collection.
    pytest's probe for `__init__.py` is an existence check, which A2 did not log
    ([`redteam/filesystem/pytest_init_probe.py`](../redteam/filesystem/pytest_init_probe.py)). Fixed
    since: pytest's probe of an unknown `__init__.py` logs `nsinit` (`d749d60`).
  * yamlsettings, in the line-grain footprints (24): a harness bug. The filler gave a hidden
    line at the end of a method three lines of fill (a `finally` for an open `try`, a raise in the
    loop around it, a raise in the method body) where the gap had one, so it widened the gap over
    the witnessed lines after it, among them the header `def load(...)` of the next method.
    `ExtensionRegistry.load` disappeared. A failed attribute lookup on a class or an instance has no
    run-time hook, and the check after the run counts it only when no file of the reconstruction
    defines the name; `yamlsettings/yamldict.py` defines a module-level `load`
    ([`redteam/classbody/class_attribute_miss_unlogged.py`](../redteam/classbody/class_attribute_miss_unlogged.py)).
    The file's indentation profile puts the hidden line after both blocks, so one raise would have
    been enough; the filler did not use it here. Fixed since, before the harness was frozen for the
    held-out run (`77d100a`): where such a gap ends a function, it grows back over the function's
    own lines instead of over what follows the function, and a def or class line still given up is
    put back where the file can keep it, else a use of its name logs (`8a3e6df`, `2f74e29`,
    `c9e936b`). Run again on the development tasks, that harness made no silent error on this task
    ([`results/devfrozen_run.txt`](../results/devfrozen_run.txt)).
  * EZyRB, in `fp_base`, `fp_gold` and `fp_both` (12): a harness bug. At line grain
    `reducedordermodel.py` lacks two lines of `save()`, in branches the tests never take (at
    function grain it is whole), so it is a partial module, and the loader runs it with a builtins
    mapping that looks names up in the live builtins module, so that a miss can be logged. That
    dict subclass held only `__import__` in its own storage, and Python 3.9 reads some builtins of
    the running frame from that storage directly. `save()` pickles the model, which holds bound
    methods (`POD` keeps `self._svd`, scipy's `Rbf` its basis function), and the C pickler reduces
    a method with a `getattr` read that way: the three tests that pickle a model failed with a bare
    `AttributeError: getattr`. No hook sees such a read, the check after the run does not parse
    the message, and the only signal was an external process that every run of the complete
    control starts too (`lscpu`, any tier). Fixed since: the mapping holds a copy of the builtins
    (`c21e923`; [`redteam/hooks/partial_builtins_read_raw.py`](../redteam/hooks/partial_builtins_read_raw.py)).
  * vector and flake8-bugbear, in the function-grain footprints (4, in `fp_base_funcs` and
    `fp_both_funcs`; 18, in all three): code read without being run. numba compiles vector's functions from their bytecode, so a function it
    compiles never runs as Python; the footprint leaves out the bodies it did not see run, and
    numba's compiler rejects the filler's `raise` (`TypingError`) without running it. bugbear's
    `test_selfclean_bugbear` runs flake8 on the package's own source, which then holds the filler's
    lines. bugbear's runs were logged at the any tier (an external process); vector's at no tier.
    Fixed since: filler in the code numba compiles logs a `gap`, and a read of a module known in
    part through `tokenize.open`, as flake8 reads it, logs `datagap` (`8c603ab`;
    [`redteam/readers/code_read_not_run.py`](../redteam/readers/code_read_not_run.py)).
  * diff_cover and mkdocs, in the whole-file baselines (24): these were built without the
    footprint's knowledge of the tree, so a `templates` directory was missing. The audit script now
    gives them that knowledge (self-audit log).
  * ipopo, in `stitch_files` (6): a harness bug. 13 of the task's 67 traces list
    `pelix/ipopo/constants.py`, but one of them also yields a malformed path through it
    (`pelix/ipopo/constants.py/pelix/ipopo/constants.py`). The builder took any path with a child
    for a directory, so `constants.py` became a directory and the whole-file copy landed inside it.
    The import failed with `ModuleNotFoundError`, logged only at the any tier, and the check after
    the run saw the path as present. Such paths occur in the traces of 5 of the 102 graded tasks.
    Fixed since: a path through a `.py` name, or through a file the world knows or the regime copies
    whole, is dropped (`b258276`).

  At trace level the few verdicts given are not reliable: in `trace_f0` 6 of 85
  are silent errors, all from submitit.
* **The control.** With the whole repository the harness reproduces the real verdict of every
  candidate. One gold run failed one test that passed in the real checkout and in every footprint
  regime: fdbk's `test_summary_overview_aggregate`, which buckets ten records by the time they were
  inserted.
