# Findings

Part of [Ghost repos](../README.md). This page holds the study's eight findings, each with the files
that give its numbers: how little of a repository a trace shows, and how exactly (1, 2); what
completing a trace with an LLM agent is worth as a grader, and how much of that is recall (3); what
a ghost repo grades once the owner discloses code (4, 8); what hidden code changes without running
(5); and what the frozen harness did on the first two held-out sets (6, 7). This was the README's
section of the same name (at `0d22afc`), moved here with its words unchanged and its links fixed;
notes dated 2026-12-23 add the third held-out set's figures where they change what a finding
concludes. The terms are in the [glossary](glossary.md).

1. **A trace is a keyhole.** Over 43,920 SWE-agent trajectories on 1,372 tasks (714 repositories),
   the median trajectory sees **1.0% of the repository's bytes** and 1.2% of its files. Every hunk
   of the real fix is visible in 53% of resolved trajectories and 34% of failed ones (the sample
   holds 775 of the 782 tasks with both outcomes, the 7 others could not be fetched; within a task,
   resolved trajectories see every hunk 14 points more often; [by
   outcome](../results/figures/observability_gap.png)). Pooling every trajectory of a task raises
   the bytes seen from a mean of 3.7% to 12%; the [stitching](../results/figures/stitching.png)
   figure shows the gain trajectory by trajectory on the 897 tasks with at least 17 of them: 3.7%
   for one, 10.2% for 16.
2. **What a trace shows is exact.** Replaying file views, search hits and the agent's own edits back
   to base-commit line numbers, 421 of the 10,612,185 witnessed lines on files that exist at the
   base commit differ from the real line (99.996% exact, trailing whitespace ignored); lines
   attributed to paths absent at the base commit are not counted.
3. **LLM completion grades public repositories well, and is partly recitation.** On 35 repositories
   where an agent filled in everything a failed trace did not show, **30.2%** of 15,967 phrases from
   messages and docstrings that appear in none of the material the agent was given were written
   verbatim; the same phrases occur in the fills of *other* repositories 0.14% of the time. Among
   the 26 of these 35 with at least 20 such phrases, the median is 24% and the maximum 89% (PEtab:
   668 of 748 phrases, 123 of 138 long ones). The recall holds for long phrases (27% of phrases of
   ten words or more). None of it plants the fix: no fill wrote a long line the fix adds in code the
   trace never showed (0 of 29), while 13 of 24 long lines the fix removes came back verbatim. As
   graders, the completed environments of 30 audit tasks, chosen for few unwitnessed lines (20 to
   2,500, fewest first), gave the real verdict for 93% of 360 candidate patches, with no false
   accepts, where the ghost of the same trace, on the harness before the fixes, answers 7% (24
   verdicts, 6 of them silent errors, all in submitit); and repositories with less recall had more
   wrong verdicts (Spearman ρ = −0.45, permutation p = 0.03; for the share of test outcomes that
   differ from the real run's, ρ = −0.33, p = 0.12; neither outcome was fixed in advance, and the
   first loses significance when any one of five repositories is left out). Validating LLM-completed
   environments on public repositories may therefore measure, in part, the model's memory of those
   repositories, which a customer's private repository does not offer (the evidence is a correlation
   over 23 repositories; see [Limitations](limitations.md)).
   ([details](method.md#6-llm-completion-and-the-memorization-test))
4. **A ghost repo grades what its owner disclosed, and abstains on the rest.** In the development
   audit (102 tasks, on the harness before the fixes this audit led to; the frozen harness on the
   same tasks is in 6), disclosing the verifier footprint (what the tests execute on the base and
   the gold-patched repository, whole functions at a time: a median 43% of the Python source) with
   its static facts lets the abstaining grader answer 82% of candidate patches, with 8 silent errors
   in 1,009 verdicts; without the facts it answers 58%. One failed trace leaves it answering 7% of
   the 1,224 candidates, with 6 silent errors in 85 verdicts (all in submitit, as in Finding 3).
   Over the 16 reconstruction [regimes](method.md#4-regimes) (what a reconstruction is built from:
   one trace or all of a task's traces, as the lines they showed or as whole files, or the verifier
   footprint at line, function or file grain, alone or with one trace, with or without static facts;
   the whole-repository control is not among them) it made 118 silent errors in 8,458 verdicts.
   Every one was a false reject. They come from 8 tasks, and the cause is identified in all of them.
   A pipeline that instead validates its environments on the gold patch keeps 12 of the 102
   one-trace environments, and in those accepts 6% of wrong patches.
   ([details](dev-audit.md#reward-fidelity))
5. **Hidden code changes the meaning of visible code without running.** In 318 of the 4,246
   trajectories of the 120 audit tasks that partly show a Python file (7.5%), a hidden line changes
   a static property of the visible code: a hidden `yield` makes a function a generator, a hidden
   `@property` line changes what an attribute is, a hidden rebinding changes a module's final value.
   In another 155 (3.7%), a hidden module- or class-level statement has a side effect the
   reconstruction skips. No gap runs, so nothing would be logged. *Static facts* (the names each
   line binds, every scope's extent, each line's indentation) make the loader enforce these
   properties without showing code. The audit ran before they covered hidden class-level code (an
   overriding `__init__`, a missing method whose name another class defines, a hidden subclass that
   registers itself); since then they do, except for the cases listed under [Known
   holes](soundness.md#known-holes). They are still a disclosure: per file, a median 52% of the
   size of the source they describe (in `fp_both_funcs`, 27-29% of the size of the Python source
   outside the tests)
   ([details](method.md#3-static-facts-what-hidden-lines-change-without-running)).
6. **On repositories outside the audit, the frozen grader met holes that had caused no silent error
   on the development tasks.** The harness was frozen (`77d100a`) and run on one task from each of
   115 repositories outside the audit, none of whose tasks had been built, run or graded before (the
   [freeze record](../results/heldout_freeze.txt) lists the earlier uses of their trajectories; an
   [addendum](../results/heldout_addendum.md) lists four more uses found later: a red team's pattern
   scans read the Python files of every repository of both sets, `git grep` at one commit each,
   keeping only the share of repositories using each pattern, and tests of the builder and a check
   of the parser read files of 51 of this set's repositories and 7 of the second's), under a
   [protocol](../results/heldout_protocol.md) committed before the run. Of 100 graded tasks (1,016
   candidate patches), the whole-repository control abstained on 21 candidates, among them all 8 of
   googleapis/python-bigquery-66, whose install made every regime, the control included, load
   modules from the real checkout (caught by the leak record, which logs any use of the real
   checkout; fixed after the run); it made no silent error in the other 995 verdicts. The verifier
   footprint with static facts (`fp_both_funcs`) answered 80% of the candidates with 10 silent
   errors in 816 verdicts (on the development tasks the same frozen code answered 85%, with none in
   1,056). Over all 16 reconstruction regimes the grader made 86 silent errors in 5,848 verdicts
   (1.5%: 85 false rejects and one false accept, in 7 of the 97 tasks given a verdict), where the
   same frozen code made 1 in 8,861 on the development tasks it had been fixed on (104 graded; the
   one was a test that downloads a file, [run](../results/devfrozen_run.txt)). Each one has a traced
   cause: five holes in the harness (witnessed code built into a scope not its own, `__init__.py`
   files known only to exist built empty, a file no trace showed, a data file read from C that the
   footprint did not see, a gap that numba compiled) and one flaky test. From one failed trace
   (`trace_f0`) the grader answered none of the candidates, and with static facts its 20 verdicts
   were all the same crash, caused by the first hole: 8 of them wrong, and 12 right only because
   those candidates fail in the real repository too. ([causes](../results/heldout_causes.md), [every
   regime](../results/heldout_table.md)) After the run, each hole was fixed with regression tests
   that fail before the fix and pass after it, and checked by replaying the runs that showed it;
   what each fix leaves open is listed with it ([fixes](../results/heldout_causes.md#fixes)). These
   numbers stay those of the frozen harness. Post hoc, all 85 false rejects fell in the 19 of 1,600
   reconstructions in which the gold patch also failed with nothing logged, which a pipeline that
   has a reference fix can check before grading (a failed production trace brings none, and without
   one the 86 in 5,848 stand; [A check a pipeline can run itself](pipeline.md)).
7. **Frozen again after the fixes, the grader made no silent error on a second held-out set, which
   is too small to show more.** Before the freeze (`23638ed`), the fixed harness graded 17 tasks of
   the first set again (0 silent errors in 1,143 verdicts, where the frozen harness had made 54 in
   884 on the 15 of them it graded); these are the 17 tasks of the [freeze
   record](../results/heldout2_freeze.txt)'s Checks, six of them with silent errors in the frozen
   run, so a regression check, not a held-out measurement (porespy, hole E, was not graded again).
   The freeze record registered as open, besides what each fix leaves open, a class of hole found
   after the fixes (a link to a directory is copied only into the control, so in the other regimes
   the directory that holds it can be judged whole and the link's path known absent: a run that uses
   a path through the link, or lists that directory, can then differ from the real run with nothing
   main-tier logged). Under a [protocol](../results/heldout2_protocol.md) committed before any of
   its tasks was built or run, it ran on one task from each of 32 repositories none of whose tasks
   the development, the first held-out run or the fixes had built, run or graded (the freeze record
   lists the earlier uses of their trajectories and clones; the
   [addendum](../results/heldout_addendum.md) lists four more it missed). Of the 29 graded tasks
   (186 candidate patches, 62 of them correct), the whole-repository control made no silent error in
   186 verdicts, the verifier footprint with static facts answered 157 of the 179 candidates in the
   28 tasks whose footprint was usable (88%; 84% of all 186, counting the other task's 7 as
   abstentions; a median 44% of the Python source outside the tests) with no silent error, and the
   16 reconstruction regimes made no silent error (1,112 verdicts summed over regimes, all on the
   179 candidates of those 28 tasks; 335 of them on correct patches, where a false reject could
   show; 95% interval 0-12.3%) ([run](../results/heldout2_run.txt),
   [report](../results/heldout2_report.txt), [every regime](../results/heldout2_table.md)). A
   recount by a separate script ([recount_dyn.py](../scripts/recount_dyn.py), which shares no code
   with the harness or its analysis) gives the same counts from the raw results, committed with
   those of the two runs on the frozen harness ([results/data](../results/data/)). One failed trace
   again answered none of the candidates. With each task one trial, a zero on the 28 tasks given a
   verdict puts the share of tasks with a silent error below 12.3% (the upper end of the exact 95%
   interval), which does not exclude the 7% of the frozen harness on the first set (7 of 97). This
   set also exercised mostly the footprint regimes: the trace and stitch regimes answered in only 2
   of its tasks. In the footprint regimes the frozen harness erred in 3 of the first set's 97 tasks
   (porespy, geopandas and the flaky flake8 test). Post hoc, at that rate 28 tasks show no silent
   error 41% of the time, and at the rate of 7 in 97, 12% of the time: chances of seeing a zero, not
   bounds. The fixed harness also runs a quiet disagreement three more times, together with the real
   run, and counts it apart from the silent errors only if most runs of the reconstruction gave the
   verdict most real runs gave (`--recheck 3`, fix F in
   [causes](../results/heldout_causes.md#fixes)); the frozen harness of the first set counted the
   first draw. On this set no candidate's run disagreed quietly, so the rule changed no count. The
   sets also differ: this one holds tasks the eligibility rule had left out for their number of
   distinct patches, and two thirds of its candidates are wrong patches
   ([results](../results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set)).

   *Note added 2026-12-23:* a third held-out set, one task from each of 145 repositories graded on
   the same frozen harness under a protocol with a decision rule, is larger. Its 16 reconstruction
   regimes made no silent error in 3,479 verdicts, on the 99 tasks given a verdict (exact 95%
   interval 0 to 3.66%), and out of sample its reconstructions quietly rejected the gold patch in 0
   of 118 tasks (upper end 3.08%), which excludes the first set's 7 of 98 by the rule fixed in
   advance. One failed trace answered 16 of its 630 candidates, in 3 of 118 tasks; the trace and
   stitch regimes gave 190 verdicts, in 12 tasks, none from a reconstruction with a partly rebuilt
   module, and 187 of them in 11 small repositories. Only 22 of its 649 candidates pass in the real
   repository, so it bounds false rejects of candidates only loosely
   ([summary](../results/heldout3_summary.md)).

8. **Disclosed at function grain with static facts, most tasks become environments that tell a fix
   from a failure, and for patches written in the real repository the reward they give barely
   tilts.** Counted by task, what one failed trace showed gives the real verdict on a correct and on
   a wrong candidate in 6 of the 104 development tasks and in none of the held-out tasks (0 of 100,
   0 of 29); the base and gold runs' footprints at function grain with their facts
   (`fp_both_funcs`), which hold nothing of a trace, do in 91 of 104, 80 of 100 and 23 of 28 ([task
   yield](../results/task_yield.md)). The base run's footprint alone (`fp_base_funcs`, which needs
   no gold patch, though it does need the test patch and the test lists) does in 75 of 104, 77 of
   100 and 21 of 28. Among the candidates `fp_both_funcs` answers, the share of correct patches
   differs from their share among all candidates by +2.3, +1.7 and −0.3 points (it answers wrong
   candidates 0.91, 0.93 and 1.01 times as often as correct ones). With the base run's lines alone
   (`fp_base`) the share falls by 5.0 and 8.4 points on the development tasks and held-out set 1,
   almost all of it within tasks, where more of the correct patches' runs logged a gap (53% against
   39%, 62% against 48%); held-out set 2's −10.6 points (95% interval −23.0 to +1.3) come mostly
   (−9.7) from which tasks are answered ([selection effect](../results/selection_effect.md)). From
   one failed trace most abstaining runs never start a test: in 80% to 88% of them no required test
   had an outcome, and in almost all of those an import failed ([why the grader
   abstains](../results/abstention_kinds.md)). These counts were read from the published results
   after the runs.

   *Note added 2026-12-23:* on the third held-out set only 2 tasks have both a correct and a wrong
   candidate (22 of its 649 candidates are correct): every footprint regime tells a fix from a
   failure in both, and no regime built from what traces showed in either ([task
   yield](../results/task_yield.md)). There `fp_both_funcs` shifts the share of correct patches by
   +0.6 points (it answers wrong candidates 0.85 times as often as correct ones), and `fp_base` by
   +2.6 points, toward correct patches, mostly from which tasks are answered (+2.3); with so few
   correct candidates, these shifts are not comparable with the other runs' ([selection
   effect](../results/selection_effect.md)).
