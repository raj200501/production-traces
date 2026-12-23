# What the numbers measure, and what they do not

Part of [Ghost repos](../README.md). This page holds the conditions every number of the study
depends on, and what the numbers leave out: every run was given the tests whole, with the task's
test patch; the gold patch decided which tests count; most verdicts need the repository's owner to
disclose code; abstaining can tilt the reward; the numbers come from the audit's grader, not from
`ghostrepo grade`; no patch written inside a reconstruction was measured; the footprint the
command-line tool writes has no static facts; and verdicts depend on the grading pytest. This was
the README's section of the same name (at `0d22afc`), moved here with its words unchanged and its
links fixed; a note dated 2026-12-23 adds the third held-out set's figures where they change what it
says. The numbers it qualifies are in [Results](results.md), and its terms in the
[glossary](glossary.md).

* **The tests are given whole.** In every reconstruction regime and in the control, the verifier
  (test files, `conftest.py`, pytest configuration), the repository's binary files and the files its
  install generates are given whole, and the LLM completions have the verifier and the binary files
  whole too ([Regimes](method.md#4-regimes)). Only the rest of the repository is rebuilt; a
  pipeline that must also rebuild its tests from a trace is not measured. The verifier includes the
  task's test patch, applied in every run, real and rebuilt, and in both footprint runs. A
  candidate's edits to the test patch's files were discarded (`tp_skip`, `restore_from` in
  `scripts/dyn_run.py`); its edits to other test or configuration files were applied in the real run
  and the reconstruction alike, so a patch that passes by changing such a file is graded as the real
  checkout grades it, and no silent-error count can see it. A failed production trace brings no test
  patch. `ghostrepo grade` takes none and protects nothing: it applies every hunk of a candidate, on
  tests and `conftest.py` too, so a patch that deletes the failing assertion passes. Restore the
  verifier over the patched tree, or refuse patches with hunks on verifier paths, before trusting a
  pass.
* **The gold patch decides which tests count.** A candidate passes, in the real checkout and in a
  reconstruction alike, when every `FAIL_TO_PASS` and `PASS_TO_PASS` test that passed with the gold
  patch in the real checkout passes (`REQ` in `scripts/dyn_run.py`). A task was left out when no
  `FAIL_TO_PASS` test both passed with the gold patch and failed on the base. A pipeline without a
  reference solution must choose its tests another way; that choice is not measured.
* **Most verdicts need the owner.** From one failed trace the grader answered 0-7% of candidates.
  The footprint regimes need the owner to run the tests in the real repository and disclose every
  function they execute and every other file they open, whole (a median 43-55% of the Python source
  outside the tests), plus static facts, which that share does not count and which reveal the code's
  shape (every name each line binds, every scope's extent). In `fp_both_funcs` the facts are a
  median 26-27 KB of JSON per task on the development tasks and held-out set 2 and 39 KB on set 1:
  27-29% of the size of the Python source outside the tests. A file's facts are a median 52% of the
  size of its source (over 5,339 non-test Python files of the development repositories,
  `scripts/facts_size.py`). The verifier, the binary files and the files the install generates are
  given whole and not counted either; the verifier alone is a median 19-22 files per task in the
  first three runs on frozen harnesses, 28-31% of the repository's files. `fp_both_funcs` also needs
  the gold patch; `fp_base_funcs` does not. But both footprints ran the task's test patch and the
  test files that hold the tests its `FAIL_TO_PASS` and `PASS_TO_PASS` lists name, which come with
  the fix and which a failed production trace does not bring. Without facts the same footprint
  answered 44-59%.
* **Abstention is not neutral.** Among the candidates the grader answers, the share of correct
  patches differs from that among all candidates: by −5.0 to −10.6 points with the line-grain
  footprint (`fp_base`), by +1.7 to +2.3 points with `fp_both_funcs` (−0.3 on set 2), and by an
  amount no run tells apart from 0 with `fp_base_funcs` (`answered_pass_shift` in
  `results/reward_fidelity.json`, `devfrozen_fidelity.json`, `heldout_fidelity.json` and
  `heldout2_fidelity.json`), and a reward computed from answered runs alone carries that shift. For
  `fp_base` and `fp_both_funcs`, a percentile bootstrap over tasks excludes 0 in the three larger
  runs. That bootstrap is the only interval computed for the shift, and it can be too narrow where
  few tasks give verdicts. The three larger runs are two samples: the development tasks, graded
  twice on mostly the same candidates, and held-out set 1, whose `fp_both_funcs` interval starts
  at +0.3. As ratios, which do not depend on the share of correct candidates: on the frozen
  development run and held-out sets 1 and 2, `fp_base` answers wrong candidates 1.22, 1.41 and 1.69
  times as often as correct ones, `fp_base_funcs` 1.06, 0.97 and 1.17 times, and `fp_both_funcs`
  0.91, 0.93 and 1.01 times. A trainer that scores an abstention as a failure, instead of dropping
  it, withholds reward from every correct patch the grader does not answer: 11%, 17% and 13% of them
  with `fp_both_funcs` (69 of 624, 80 of 476, 8 of 61 [¹](results.md)), and 27%, 21% and 26% with
  `fp_base_funcs` (167, 101, 16).

  *Note added 2026-12-23:* on the third held-out set, where 22 of the 649 candidates are correct,
  the shift is +2.6 points with `fp_base` (−0.5 to +6.5), toward correct patches and mostly from
  which tasks are answered (+2.3), +0.6 (−1.3 to +2.5) with `fp_both_funcs` and +0.7 (−1.2 to +2.6)
  with `fp_base_funcs`, which answer wrong candidates 0.55, 0.85 and 0.83 times as often as correct
  ones; with so few correct candidates, a shift in points on that set is not comparable with the
  other runs'. Both footprints at function grain answered 17 of its 22 correct candidates
  ([selection effect](../results/selection_effect.md)).

* **The numbers come from the audit's grader, not from `ghostrepo grade`.** The audit's scripts
  (`scripts/dyn_run.py`, `scripts/analyze_dyn.py`) share the builder, the hooks and the patch code
  with the command-line tool, but run the tests differently ([Requirements and side
  effects](running.md#requirements-and-side-effects) lists how) and decide a verdict over the
  gold-validated tests above. `ghostrepo grade` gives a verdict over the tests you select; the
  quickstart and the unit tests exercise it, and no audit run used it.
* **Every candidate was written in the real repository.** A patch written inside a reconstruction,
  as an agent trained in one would write it, was not measured, and the grader does not refuse a
  patch whose removed or context lines are the filler
  ([third freeze record](../results/heldout3_freeze.txt), under "Known open before this run"). On
  the quickstart, a patch made with git inside the ghost that makes `fix.diff`'s change and also
  replaces the filler line `raise __GhostGap__(13)` with its own `median` passes there (all 3 tests
  pass, nothing logged), while `git apply` refuses it on the real checkout.
* **`ghostrepo footprint` writes no static facts.** It records what one run of the tests executes
  (at function grain by default), without facts. Every footprint regime the audit measured carries
  facts except `fp_both_funcs_nofacts`, which answered 44-59%; the footprint of one run without
  facts was not measured. (`ghostrepo disclose` does write the static facts of each file it
  discloses.)
* **Verdicts depend on the grading pytest**, the one in the environment that runs the tests
  ([The grading pytest](soundness.md#the-grading-pytest)). The measured runs used pytest 8.3.2
  or older, which makes a lookup that the grader counts against a verdict: in the first three runs
  on frozen harnesses, 226 candidate runs on the development tasks, 174 on set 1 and 19 on set 2
  abstained for that lookup alone with all their records known, and the verdicts they would have had
  agree with the real ones; 79 more are undecided, their records not all known
  ([third protocol](../results/heldout3_protocol.md), item 6). pytest 8.4 to 9.1 do not make it, so
  with them the grader would also answer these runs. No run used those versions, and the agreement
  above was found after the runs; on the third set, out of sample, 95 more runs abstained for that
  lookup alone and none of the verdicts they would have had differs from the real one (16 undecided;
  [summary](../results/heldout3_summary.md#6-the-fixture-probe)). pytest 9.2 makes another lookup.
