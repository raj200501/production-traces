Ghost repos: given a task's tests and the functions they run before and after its fix, a grader
that abstains answered 66-88% of held-out patches, no silent error after fixes; one trace: under 3%
====================================================================================================

An agent's trace shows a few percent of the repository it worked in; for a private repository it
is all there is. This project rebuilds a repository from what is known, makes every unseen line in
a function *filler* that raises if run, logs any use of a name, module or file the rebuild lacks,
and grades a patch only if the run logged none; otherwise it *abstains*. A *silent error* is a
verdict the real repository does not give. From one failed trace (a median 2.5-5.0% of the Python
outside the tests) it answered almost nothing, and on the same rebuild a *strict* grader, one that
never abstains, rejected 476 of 476, 58 of 62 and 3 of 3 correct patches. Once the owner ran the
task's tests on the unpatched code and with the reference fix, and disclosed the functions they ran
plus structural facts (a median 44-55% of that Python), it answered most. On three *held-out sets*,
from repositories none of whose tasks had been built, run or graded before:

| Held-out set | Non-test Python disclosed (median): one failed trace → functions the tests run | Patches answered, same two (answered / candidates) | Silent errors / verdicts, 16 rebuilds | Tasks with a silent error / with a verdict (exact 95% interval) |
|---|---:|---:|---:|---:|
| [1](results/heldout_report.txt): 115 repositories, harness before the fixes | [5.0% → 55%](results/heldout_table.md) | 0% (0 / 1,016) → 80% (816 / 1,016) | 86 / 5,848 | 7 / 97 (3.0-14.3%) |
| [2](results/heldout2_report.txt): 32 more, fixed harness | [4.2% → 44%](results/heldout2_table.md) | 0% (0 / 186) → 88% (157 / 179) | 0 / 1,112 | 0 / 28 (0-12.3%) |
| [3](results/heldout3_report.txt): 145 more, same harness, rule fixed in advance | [2.5% → 47%](results/heldout3_table.md) | 2.5% (16 / 630) → 66% (425 / 643) | 0 / 3,479 | 0 / 99 (0-3.66%) |
| [2 and 3 pooled](results/heldout3_pooled.txt) | as above | 2.0% (16 / 816) → 71% (582 / 822) | 0 / 4,591 | 0 / 127 (0-2.86%) |

The reports also give the strict grader's rejections; intervals count each task as one trial, as
its verdicts share code and tests. Every run had the task's tests, and a patch passes when every
`FAIL_TO_PASS` and `PASS_TO_PASS` test that passed with the reference fix in the real checkout
passes; a failed production trace brings neither. The graded patches (*candidates*) are agents'
final patches, written in the real repository; dependencies were installed from the real checkout,
where an owner would supply a lock file ([pipeline](docs/pipeline.md)). Not measured yet: patches a
policy writes inside a rebuild, disclosure on demand at scale, a setting with no test patch,
languages other than Python ([more](#what-is-not-measured-yet)). To recount set 3 with a script
that imports nothing of the harness (standard library only):

```bash
d=$(mktemp -d) && tar -xzf results/data/dyn_heldout3.tar.gz -C "$d"
python3 -I scripts/recount_dyn.py "$d/out_heldout3" results/heldout3_tasks.json \
  --without results/heldout3_cuts.json | sed '/== JSON/,$d'
```

It prints `'verdicts': 3479`, `tasks with a verdict 99` and, for the rule below,
`0/118 = 0.0% [0.0, 3.1]` ([committed output](results/heldout3_recount.txt)).

![Set 3's results, one row per rebuild](results/figures/heldout3_fidelity.png)

*Set 3, one row per rebuild ([identifiers](docs/glossary.md)), coloured by what it holds. Across:
Python disclosed (log scale), correct patches the strict grader rejects, patches the abstaining
grader answers (both with 95% intervals), silent errors.*

**The rule fixed in advance.** Set 3's protocol, committed before its run, set one decision: set 1's
rate of tasks in which a rebuild not made from the reference fix's own run failed that fix with
nothing logged, 7 of 98 (7.1%), is excluded if the upper end of set 3's exact 95% interval is below
it. Set 3 gave 0 of 118, upper end 3.08%: excluded. Beside it, deciding nothing: 0 of 104 (3.5%)
without the 15 tasks whose repository shares its owner with one of an earlier list (development or
held-out), 0 of 80 (4.5%) without the 46 whose files earlier builder tests read, 0 of 146 (2.5%)
pooled with set 2, and a one-sided Fisher exact test against 7 of 98, p = 0.0035. No task accepted a
wrong patch silently: 0 of 95 (upper end 3.8%) ([protocol](results/heldout3_protocol.md), item 5;
[summary](results/heldout3_summary.md#5-the-answer-to-the-question-of-the-why-by-task)).

## What it does

[SF Data](https://sfdata.com), with which this project is not affiliated, works on turning
production traces into reproducible tasks for coding agents. This study uses public SWE-agent
trajectories of SWE-bench-extra tasks, each with a reference fix and the tests written with it (the
*test patch*); the real repositories stand in for private ones. The package, `python -m ghostrepo`
(standard library only), turns a trace into the lines it showed (`world`), builds the rebuild, a
*ghost* (`build`), and grades a patch there (`grade`). For the owner, `footprint` records what a
test run executes, without static facts (a setting not measured), and `disclose` answers an
abstention with the code it names plus that file's *static facts*: the names each line binds, every
scope's extent, each line's indentation. The rebuilds, by identifier
([every term](docs/glossary.md)):

| In this README | Identifier |
|---|---|
| one failed trace; all of a task's traces, as lines or files | `trace_f0`; `stitch_all`, `stitch_files` |
| the main rebuild: functions the tests run, unpatched and fixed, plus facts | `fp_both_funcs` |
| the same from the unpatched run alone; without facts | `fp_base_funcs`; `fp_both_funcs_nofacts` |
| whole files; the control, the whole repository | `fp_base_files`, `fp_gold_files`; `control_full` |

## What the result rests on

Each set's protocol and the hashes of its *frozen harness* (the build-and-grade code at one commit)
were committed before its run. Set 1's 86 silent errors have six traced causes, five harness holes
and a flaky test, each fixed before set 2 ([causes](results/heldout_causes.md)); the control made
none (0 of 643 on set 3). The conditions ([measurement](docs/measurement.md)):

* **The owner discloses about half the code; the trace adds almost nothing.** Trace lines are exact
  (99.996% of 10,612,185; [findings](docs/findings.md), 2), but one trace's 16 answers on set 3 were
  all on wrong patches. On the held-out sets, all of a task's traces answered at most 14%
  ([set 1](results/heldout_table.md)); the function rebuilds, which hold no trace line, answered
  77%, 82% and 65% from the unpatched run alone; without facts, 44-48%; from whole files, at 75-79%
  disclosed, 76-99% ([tables](docs/results.md)). The test files come whole (a median 19-22 files,
  28-31% of the repository's files), and facts add a median 27-29% of the non-test Python's size, on
  the development tasks and sets 1 and 2.
* **Set 3 has few correct patches:** 22 of 649, in 7 tasks, so false rejects are loosely bounded
  (none in 6 tasks, upper end 45.9%), mostly by the reference fix's runs.
* **Not every verdict tests missing code.** Set 3's 190 verdicts from trace and stitch rebuilds come
  from runs that ran only modules held whole: 187 in 11 small repositories (3.6 to 40 KB of non-test
  Python), 3 from one wrong patch whose runs ended at collection, as in the control; so do the
  whole-file rebuilds' 988. In the line and function rebuilds, 2,098 of 2,301 verdicts, and 371 of
  the main rebuild's 425, come from a partly rebuilt module
  ([summary](results/heldout3_summary.md#what-the-run-cannot-tell)).
* **Abstaining barely tilts the reward:** among the patches the main rebuild answers, the share of
  correct ones moves by −0.3 to +2.3 points in every frozen run; scored as failures, abstentions
  withhold reward from 11-17% of correct patches (development, sets 1 and 2), and set 3's main
  rebuild answered 17 of its 22 ([selection effect](results/selection_effect.md)).

## What it costs

* **Compute:** an answered run in the main rebuild took a median 1.05-1.14 times its real run
  (1.00-1.06 in the control), on real runs of a median 0.7-1.3 s, four tasks at a time on one
  machine; building was not timed ([cost](results/grading_cost.md)). Set 3's 145 tasks ran from
  09:07 to 13:20 UTC ([run](results/heldout3_run.txt)).
* **A check, given a reference fix:** drop each rebuild in which the fix or the unpatched code gets
  a wrong verdict with nothing logged. Read after the fact on set 1, it leaves 1 of the 86 silent
  errors and keeps 97% of the verdicts; fixed in advance for set 3, it dropped nothing
  ([reference check](results/reference_check.md)).

## What is not safe yet

The command-line tool has holes a policy in training would find; the audit's numbers do not depend
on them ([reproduced](docs/running.md#holes-a-hands-on-review-reproduced),
[side effects](docs/running.md#requirements-and-side-effects)):

* `grade` applies every hunk, test files included: a patch weakening the failing assertion passes.
  Restore the test files after applying a patch.
* Hunks are placed by line number, unchecked against the ghost: a patch that overwrites filler
  passes, though `git apply` refuses it on the real checkout, and a file that is not a patch grades
  the unpatched code. Refuse such patches.
* `build` keeps what an earlier build left in its output directory, and `grade` grades it: use a
  new directory each time. It does not check a world's paths: an absolute one makes it run without
  end, one with `..` writes outside the output directory.
* `footprint` writes, whole, files pytest's collection only probes, such as a root `.env`;
  `disclose` answers requests the candidate's code makes, so a patch can pull out any file. Read
  both outputs before they leave the owner's machine.
* Nothing is sandboxed: use a container. A run in which no test ran fails with `"passed": 0`.

## What is not measured yet

* Patches a policy writes inside a rebuild: every candidate was written in the real repository.
* Disclosure on demand at scale: run on 18 tasks, none of sets 2 and 3. A run on 152 tasks of sets
  2 and 3, fixed in advance with the hash of every input, was started on 2026-12-23 and stopped
  after 14 tasks when the work ended; none of its results was read or is reported
  ([protocol](results/ask_protocol.md), [freeze record](results/ask_freeze.txt)).
* A setting with no test patch, and no reference fix to choose the tests that count.
* Languages other than Python; build time; long test suites.

## What would falsify it

* **A set with many correct patches:** set 3 tests false rejects of agent patches in only 6 tasks.
* **Patches written in a ghost:** one that edits the filler already passes in the quickstart's
  ghost, though `git apply` refuses it.
* **Traces from tools that return whole files**, which may show more than SWE-agent's.

## Try it

**Scope.** Python repositories tested with pytest, on Linux. `world` reads SWE-agent trajectories in
the study's dataset format; other JSON, SWE-agent's `.traj` included, gives an empty world (exit
0), and JSONL or plain text a traceback (exit 1). For another agent, write the world yourself
([guide](docs/own-traces.md), [example](examples/own_traces/README.md)). With Python 3.10 or
later, from the repository root:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . "pytest<9.2"
python -m pytest -q tests/test_quickstart.py tests/test_cli.py tests/test_ghost.py   # 29 tests
cd examples/quickstart && QS=$(mktemp -d)
python -m ghostrepo world trace.json --root /repo -o $QS/world.json      # 12 lines in 2 files
python -m ghostrepo build $QS/world.json $QS/ghost --verifier-from repo  # tests from repo/
python -m ghostrepo grade $QS/ghost --patch fix.diff -- -k mean          # pass, exit 0
python -m ghostrepo grade $QS/ghost --patch wrong.diff -- -k mean        # fail, exit 1
python -m ghostrepo grade $QS/ghost --patch fix.diff > $QS/grade.json    # abstain, exit 3
python -m ghostrepo disclose repo $QS/world.json --needs $QS/grade.json -o $QS/world2.json
python -m ghostrepo build $QS/world2.json $QS/ghost2 --verifier-from repo
python -m ghostrepo grade $QS/ghost2 --patch fix.diff                    # pass: all 3 tests
```

The full run reaches `median`'s unseen body, abstains and names `calc/stats.py:13`; `disclose`
answers with that function ([each step](examples/quickstart/README.md)). `grade` exits 0 (pass), 1
(fail), 3 (abstain) or 2 (usage error); a crash exits 1 with a traceback and no JSON. Read
[docs/running.md](docs/running.md) before using it on your own code: for one, the `--python`
interpreter must not have the repository installed, or its copy answers missing imports unlogged.

## Check the numbers

The other archives in `results/data/` recount the same way. Reports, tables and figures need
`pip install -e ".[scripts]"`; with the recount's `$d`:

```bash
python scripts/heldout_report.py "$d/out_heldout3" --tasks results/heldout3_tasks.json
mkdir "$d/fig" && python scripts/analyze_dyn.py "$d/out_heldout3" "$d/fig/f.json" --fig "$d/fig"
python scripts/dyn_table.py "$d/fig/f.json" | diff - results/heldout3_table.md
```

The first prints set 3's part of [heldout3_report.txt](results/heldout3_report.txt) but for the
line naming the directory; the last prints nothing; `$d/fig/reward_fidelity.png` should match the
figure above (a PNG depends on the matplotlib version). [docs/reproduce.md](docs/reproduce.md)
gives the command behind every number; some write into `results/`, so use a scratch clone. The full
suite needs `pip install -e ".[test]"` ([tests](tests/README.md)).

## Documentation

* The study: [results](docs/results.md), [what the numbers measure](docs/measurement.md),
  [findings](docs/findings.md), [pipeline needs](docs/pipeline.md), [glossary](docs/glossary.md),
  [method](docs/method.md), [soundness and known holes](docs/soundness.md),
  [limitations](docs/limitations.md), [self-audit](docs/self-audit.md) (every flaw found),
  [development audit](docs/dev-audit.md), [related work](docs/related-work.md).
* The tool: [running it](docs/running.md), [your own traces](docs/own-traces.md),
  [reproduce](docs/reproduce.md) (every number's command), [examples/](examples/),
  [tests/](tests/README.md), [redteam/](redteam/README.md).
* `results/`: each set's protocol, freeze record, run log, report and table (`heldout*_*`), set 3's
  [summary](results/heldout3_summary.md), readings made after the runs, and the raw results
  ([results/data/](results/data/)); [every document and results file, with what it
  holds](docs/results.md#the-documents-and-results-files).

## Limitations

* Python, pytest and Linux; one trace format; candidates from one agent family; one task per
  repository.
* A run that logged nothing gets the real verdict only under assumptions that leak
  ([soundness](docs/soundness.md)); the [red team](redteam/README.md) attacked class bodies and
  the file system only.
* Besides the cases each fix leaves open, three known holes were open in the frozen harness: links
  to directories (no task of set 3 has one), hunks placed by position, filler edits not refused
  ([freeze record](results/heldout3_freeze.txt)).
* Held out is not unread: the red team's scans read every set's Python files, and earlier tests of
  the builder and the parser read files of 51, 7 and at least 46 of the sets' repositories; without
  those tasks, quiet rejections of the reference fix are 4 of 55 on set 1, post hoc
  ([addendum](results/heldout_addendum.md)), and 0 of 80 on set 3.
* Set 1 was not run again in full on the fixed harness. The runs used pytest 8.3.2 or older, and
  verdicts depend on it ([soundness](docs/soundness.md#the-grading-pytest)).
* Completion by an LLM agent is a different bet: on 30 public tasks with few unseen lines it graded
  93% of 360 patches right, with no false accept, where the trace's ghost (before the fixes)
  answered 7%; but the fills partly recite public code (30.2% of 15,967 phrases absent from the
  agent's input came back verbatim, over 35 fills), and where nothing can be recalled it is not
  measured ([findings](docs/findings.md), 3).

In full: [docs/limitations.md](docs/limitations.md).

## Relation to trace-contract

[trace-contract](https://github.com/raj200501/trace-contract) covers the verifier side of a single
task; this repository covers the environment side. They share no code
([more](docs/related-work.md#relation-to-trace-contract)).

## License

MIT ([LICENSE](LICENSE)). To cite: [CITATION.cff](CITATION.cff).
