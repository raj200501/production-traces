# Reproduce

Part of [Ghost repos](../README.md).

## Reproduce

Paths to the data and repositories are set with `GHOST_DATA` (the trajectory parquet files and
`swe_bench_extra.parquet`; default `data/nebius`) and `GHOST_REPOS` (bare clones; default
`data/repos`); see `scripts/common.py`. The data are not in the repository; both are datasets
on the Hugging Face Hub, which keeps their parquet files in a `data/` folder. Put in the
`GHOST_DATA` directory itself, not in a subdirectory, every parquet shard of the trajectory
dataset `nebius/SWE-agent-trajectories` ([Data](method.md#data); the static study read
12, and the Hub holds 12, `data/train-000NN-of-00012.parquet`), each under a name that
matches `train-*.parquet`, and the one file of the SWE-bench-extra task table, the dataset
`nebius/SWE-bench-extra` (`data/train-00000-of-00001.parquet`: each task's repository, base commit,
gold patch, test patch, `FAIL_TO_PASS` and `PASS_TO_PASS`), renamed `swe_bench_extra.parquet`:
under a name that matches `train-*.parquet` it would be read as a trajectory shard.
`scripts/select_and_fetch.py` then fetches from GitHub the base commit of each task it selects
into a bare repository under `GHOST_REPOS`. The audit's working directories (`GHOST_WORK`,
`GHOST_ASK_WORK`) default to the system's temporary directory. Every task's environment is built by
[uv](https://docs.astral.sh/uv/) (`GHOST_UV`, a path or a command, by default the `uv` on `PATH`)
with the interpreter `GHOST_PY` names: a path, used as given, or a version request that uv resolves
among the Python builds it manages (`--managed-python`), downloading one if none is installed. The
default, `cpython@3.9.25`, is the interpreter the audit ran, uv's build of CPython 3.9.25; a bare
`3.9` would take whichever 3.9 uv already has. A `python3.9` that happens to be on `PATH` is never
used, whatever uv's own settings prefer (`UV_MANAGED_PYTHON`, `UV_NO_MANAGED_PYTHON`,
`UV_PYTHON_PREFERENCE`, or `python-preference` in a uv configuration file): another build of 3.9 is
another interpreter. `dyn_run.py` prints the interpreter before its first task and records its
version in each task's result (`python`); `analyze_dyn.py`, `compare_runs.py` and
`heldout_report.py` count the interpreters a run's tasks recorded and warn when there is more than
one. Since `e455bfd` each result also records every distribution the task's environment holds
(`dists`, as `name==version`), and `compare_runs.py` warns when a task's two results list other
distributions, or (since `f9cae55`) when one lists none and the other some. The tests run the hooks
on the Python that runs them and on a CPython 3.9 (`GHOST_PY39`, else
the one `uv python find 3.9` finds, else `python3.9` on `PATH`); without one, the 3.9 cases are
skipped with the reason. The 3.9 cases run in a virtual environment made from it with pytest >= 8
installed from uv's cache (`--offline`), as a task environment has pytest; where uv cannot make one,
the 3.9 cases are skipped with the reason. Which pytest that is depends on the cache (an audit run
caches a task's pytest as of its date, 8.3.2 at the latest); before 8.4, pytest asks every module a
test module imports for `_pytestfixturefunction` while it collects fixtures, which a partial module
logs as undef, and the cases that compare records leave that one out. The published numbers come
from the audit run before `1944dc8`; at HEAD, `dyn_run.py` gives the whole-file baselines and the
control the footprint's tree facts, so those rows will differ. It also leaves out a candidate the
real checkout cannot take (6 of the 1,224 drawn, in 2 tasks: patches that add `.egg-info` files the
install had already written), whose real verdict came from the part of it that applied; every
reconstruction now refuses them too, as it holds those files. A reconstruction that cannot take a
patch logs `patchfail`: 13 runs of the audit graded a patch applied in part (`dyn_run.py` recorded
`applied` false, and nothing read it). It also refuses a patch that creates a file a trace showed
with its text, which may be one an agent made and the real checkout lacks: rebuilt from the
development tasks, it refuses 6 more runs, each over a file an agent made, and 5 of them had logged
a main-tier signal anyway, so one verdict (a right one) is lost. The analysis now rejects a patch
that logged `patchfail` under the strict and validated graders; the audit's results predate the
record, so a re-analysis grades the audit's 13 runs by the part that applied. The analysis gives no
verdict on a run stopped by the timeout or the storm guard before every required test had an
outcome, and counts it apart. In the audit 10 runs were stopped, all at the timeout, none with a
test outcome, and all of one influx-prompt candidate that the trajectory dataset records as failing:
7 had logged a main-tier record, and the other 3 (in `control_full`, `fp_base_files` and
`fp_gold_files`) were rejects that the analysis had counted as right verdicts. That candidate's run
in the real checkout also lasted 120 seconds, as long as the timeout, and gave no test outcome; the
audit did not record the rc of a candidate's real run (none of the 1,224 records holds one), so the
analysis still grades the candidate as failing. `dyn_extract.py` keeps a task's trajectories in the
dataset's order from `148c096` on; before, it kept the order its queries and worker processes
happened to give, and `dyn_run.py` draws a task's trace sources by their position and its candidates
after them, so an extraction now of the audit's tasks can draw other sources and candidates in some
tasks than the audit did (each task's trajectories are the same; on the 17 tasks of the smoke run,
the order differs in 1).

The held-out run and the run of the development tasks on the frozen harness ran `77d100a`, from an
archive of `26720dd` whose files matched the hashes `results/heldout_freeze.txt` records
([heldout_run.txt](../results/heldout_run.txt), [devfrozen_run.txt](../results/devfrozen_run.txt));
their numbers come from that commit, whose `dyn_run.py` has no `--recheck`. The fixes after it
(`858f98e` to `9acceae`, [method](method.md#method)) change what a run gives, so a run at HEAD is
reported apart from them. The analysis at HEAD grades the frozen runs' results as before: they lack
the fields the fixes added (among them `real_leak`, `rechecks`, `footprint_atime`). Run at HEAD on
those runs' output directories, the report commands below give the committed reports, apart from the
machine's paths and, in the JSON files, the fields added since, which are 0 or empty there (the
figure, `FIG_HELDOUT/reward_fidelity.png`, comes out byte for byte). At HEAD, `dyn_run.py` runs a
validation pair that does not tell base from gold twice more (where the gold patch applied), makes a
candidate's quiet disagreement again (`--recheck K`, 3 by default, 0 for never), and takes what a
footprint's run read or listed from access times. Put `GHOST_WORK` on a filesystem that updates
access times on reads (Linux's default, `relatime`, does): on a `noatime`, `nodiratime` or read-only
mount a task's result records `footprint_atime` false, and the analysis leaves the task out of the
regimes built from that footprint ([Regimes](method.md#4-regimes)).

The second held-out run ran `23638ed`, the fixed harness frozen again, from an archive of `352ea62`
whose files matched the hashes `results/heldout2_freeze.txt` records
([heldout2_run.txt](../results/heldout2_run.txt)); its numbers come from that commit, with
`--recheck 3`, `dyn_run.py`'s default. The first held-out set has not been run again in full on the
fixed harness (`OUT_HELDOUT_POSTFIX` below): before the freeze, only the 17 tasks in the freeze
record's Checks were graded again with `23638ed`, from the frozen run's extracted inputs. The third
held-out run ran `23638ed` too, from an archive of `8002183` whose files matched the hashes
`results/heldout3_freeze.txt` records ([heldout3_run.txt](../results/heldout3_run.txt)), with the
same options.

The raw results of these four runs (each task's result file; not the pickled footprints, which no
report reads) are committed: `results/data/dyn_devfrozen.tar.gz`, `dyn_heldout.tar.gz`,
`dyn_heldout2.tar.gz` and `dyn_heldout3.tar.gz` unpack into `out_devfrozen/`, `out_heldout/`,
`out_heldout2/` and `out_heldout3/`. Given as `OUT_DEVFROZEN/`, `OUT_HELDOUT/`, `OUT_HELDOUT2/` and
`OUT_HELDOUT3/` to the report commands below, they give the committed reports, tables and figures
without running a task (in the JSON files of the first two, the fields added since are 0 or empty).
The paths of the machine that ran them are replaced in them: a task's working directory by
`GHOST_WORK/` and the home directory by `~/`; the reports do not depend on them.
`scripts/recount_dyn.py` counts the verdicts and silent errors again from them with code of its own,
which imports nothing of the harness or of the analysis; `tests/test_recount_dyn.py` checks that its
counts are the reports'. It needs only the standard library. On `out_heldout2/`, the README's
example at `0d22afc`, it prints 29 tasks done, 186 candidates with a real verdict (62 pass), 1,112
verdicts over the reconstruction regimes in 28 tasks, and no silent error in any regime.

```
pip install duckdb numpy scipy matplotlib "pytest<9.2"   # plus uv, which builds each task's environment,
                                                      # and GNU patch, for patches git apply refuses
python -m pytest -q                                   # unit and soundness tests

# static study
python scripts/select_and_fetch.py                    # results/instances.json, repositories at base commits
python scripts/parse_all.py PARSED/                   # trajectories -> witnessed worlds, one shard per parquet file
python scripts/static_metrics.py PARSED/ static.jsonl
# without the data: gunzip -c results/data/static_per_instance.jsonl.gz > static.jsonl gives the study's output of the
# line above (1,372 tasks, 43,920 trajectories; results/static_summary.json was computed from it); then run the next two lines
python scripts/analyze_static.py static.jsonl         # results/static_summary.json
python scripts/figures_static.py static.jsonl results/figures
python scripts/fidelity.py 150                        # witnessed lines vs real lines, on a sample
# two self-tests of the builder, not run by pytest; no reported number depends on them
python scripts/selftest_trace_ghosts.py PARSED/<shard>.pkl   # how often a witnessed view of a Python file, in 1,500 of
                                                      # the shard's trajectories, becomes a ghost file that parses, and how many witnessed lines survive repair
python scripts/selftest_footprint.py                  # whether a verifier footprint, simulated on 3,000 real Python files,
                                                      # becomes a ghost file that parses without repair

# reward-fidelity audit (tasks: results/audit_tasks.json)
python scripts/dyn_eligible.py eligible.json
python scripts/dyn_extract.py eligible.json TASKS/ 120   # 119 of the 120 in results/audit_tasks.json (a tie: pydantic-4012 instead of 4225)
python scripts/dyn_run.py TASKS/ OUT/ --workers 4 --timeout-scale 2
python scripts/analyze_dyn.py OUT/ results.json --fig FIG/
python scripts/dyn_table.py results.json              # the table under Reward fidelity
python scripts/dyn_silent.py OUT/                     # every silent error, by task and regime
python scripts/static_departures.py TASKS/ results/static_departures.json
python scripts/facts_size.py TASKS/ results/facts_size.json
python scripts/ask_run.py TASKS/ OUT/ ASK_OUT/        # disclosure on demand
python scripts/analyze_ask.py ASK_OUT/ ask_results.json

# red team: each repro prints the real run, the reconstruction's run and the signals it logged
for f in redteam/*/*.py; do python "$f"; done
python scripts/redteam_classbody_prevalence.py TASKS/ results/redteam_classbody_prevalence.json

# held-out validation (results/heldout_protocol.md; the frozen harness, 77d100a: results/heldout_freeze.txt)
python scripts/dyn_extract.py eligible.json TASKS_HELDOUT/ --ids results/heldout_tasks.json
python scripts/dyn_run.py TASKS_HELDOUT/ OUT_HELDOUT/ --workers 4 --timeout-scale 2
python scripts/heldout_report.py OUT_HELDOUT/ --tasks results/heldout_tasks.json --json results/heldout_report.json
                                                      # prints results/heldout_report.txt
python scripts/analyze_dyn.py OUT_HELDOUT/ results/heldout_fidelity.json --fig FIG_HELDOUT/
                                                      # FIG_HELDOUT/reward_fidelity.png: results/figures/heldout_fidelity.png
python scripts/dyn_table.py results/heldout_fidelity.json   # results/heldout_table.md
python scripts/dyn_silent.py OUT_HELDOUT/             # results/heldout_silent.txt

# the development tasks on the same frozen harness (results/devfrozen_run.txt)
python scripts/dyn_extract.py eligible.json TASKS_DEVFROZEN/ --ids results/audit_tasks.json
python scripts/dyn_run.py TASKS_DEVFROZEN/ OUT_DEVFROZEN/ --workers 4 --timeout-scale 2
python scripts/heldout_report.py OUT_DEVFROZEN/ --tasks results/audit_tasks.json --json results/devfrozen_report.json
                                                      # prints results/devfrozen_report.txt
python scripts/analyze_dyn.py OUT_DEVFROZEN/ results/devfrozen_fidelity.json
python scripts/dyn_table.py results/devfrozen_fidelity.json # results/devfrozen_table.md
python scripts/dyn_silent.py OUT_DEVFROZEN/           # results/devfrozen_silent.txt

# the first held-out set again, on the fixed harness, from the same extracted tasks into a new
# directory: not a held-out measurement, and to be reported apart from the frozen run. Not run in full:
# only the 17 tasks of the Checks in results/heldout2_freeze.txt were graded again (23638ed, before its freeze)
python scripts/dyn_run.py TASKS_HELDOUT/ OUT_HELDOUT_POSTFIX/ --workers 4 --timeout-scale 2   # --recheck 3, the default
python scripts/heldout_report.py OUT_HELDOUT_POSTFIX/ --tasks results/heldout_tasks.json
python scripts/analyze_dyn.py OUT_HELDOUT_POSTFIX/ postfix_results.json
python scripts/dyn_table.py postfix_results.json
python scripts/dyn_silent.py OUT_HELDOUT_POSTFIX/
python scripts/compare_runs.py OUT_HELDOUT/ OUT_HELDOUT_POSTFIX/   # regime by regime, over the tasks both runs finished

# the four runs' raw results instead of running them: tar -xzf results/data/dyn_heldout2.tar.gz gives out_heldout2/,
# the OUT_HELDOUT2/ below (dyn_heldout3, dyn_heldout and dyn_devfrozen likewise); then, besides the report commands,
python -I scripts/recount_dyn.py out_heldout2/ results/heldout2_tasks.json   # an independent recount, by regime
# post hoc, by recount_dyn.py's rules: why the grader abstains (results/abstention_kinds.md), the split by
# real verdict behind the reward tilt (results/selection_effect.md, second table) and the tasks that can
# tell a fix from a failure (results/task_yield.md), each run in turn
python -I scripts/abstention_kinds.py out_heldout2/ results/heldout2_tasks.json --tables kinds,ended
python -I scripts/abstention_kinds.py out_heldout2/ results/heldout2_tasks.json --tables verdict \
  --regimes fp_base,fp_gold,fp_both,fp_base_funcs,fp_both_funcs,fp_both_funcs_nofacts,fp_base_files,fp_gold_files,control_full
python -I scripts/abstention_kinds.py out_heldout2/ results/heldout2_tasks.json --tables tasks
python scripts/selection_table.py "development, frozen=results/devfrozen_fidelity.json" \
  "held-out set 1=results/heldout_fidelity.json" "held-out set 2=results/heldout2_fidelity.json" \
  "held-out set 3=results/heldout3_fidelity.json"
                                                      # the first table of results/selection_effect.md
# what a verdict costs: each run's time over the same candidate's real run (results/grading_cost.md)
python -I scripts/grading_cost.py out_heldout2/ results/heldout2_tasks.json

# what checking each reconstruction with the task's reference runs would have kept
# (results/reference_check.md)
python -I scripts/reference_check.py out_heldout2/ results/heldout2_tasks.json

# what the holes known open could have touched (results/known_open_heldout2.json and the two others): the
# tasks with a link to a directory, and the graded candidates git apply refuses or whose hunks are off
# position; needs the extracted tasks and the bare clones, and reads git objects only
python -I scripts/known_open_counts.py TASKS_HELDOUT2/ out_heldout2/ "${GHOST_REPOS:-data/repos}" --json known_open_heldout2.json

# second held-out set (results/heldout2_protocol.md; the fixed harness, frozen at 23638ed: results/heldout2_freeze.txt;
# the run, from an archive of 352ea62: results/heldout2_run.txt)
python scripts/heldout2_tasks.py results/heldout2_tasks.json   # the task list
python scripts/dyn_extract.py eligible.json TASKS_HELDOUT2/ --ids results/heldout2_tasks.json
python scripts/dyn_run.py TASKS_HELDOUT2/ OUT_HELDOUT2/ --workers 4 --timeout-scale 2   # --recheck 3, the default
python scripts/heldout_report.py OUT_HELDOUT2/ --tasks results/heldout2_tasks.json --json results/heldout2_report.json
                                                      # prints results/heldout2_report.txt
python scripts/analyze_dyn.py OUT_HELDOUT2/ results/heldout2_fidelity.json --fig FIG_HELDOUT2/
                                                      # FIG_HELDOUT2/reward_fidelity.png: results/figures/heldout2_fidelity.png
python scripts/dyn_table.py results/heldout2_fidelity.json   # results/heldout2_table.md
python scripts/dyn_silent.py OUT_HELDOUT2/            # results/heldout2_silent.txt

# third held-out set (results/heldout3_protocol.md; the second set's harness, frozen for it at 23638ed:
# results/heldout3_freeze.txt; the run, from an archive of 8002183: results/heldout3_run.txt)
python scripts/heldout3_tasks.py results/heldout3_tasks.json   # the task list
python scripts/heldout3_cuts.py results/heldout3_cuts.json     # the two lists item 5 leaves out once each
ROOT=ROOT_DIR bash scripts/heldout3_run.sh   # from the root of an archive of 8002183; ROOT_DIR holds data/nebius
# and repos, and room for the run. Its checks, then:
# python scripts/dyn_extract.py results/heldout3_tasks.json TASKS_HELDOUT3/ --ids results/heldout3_tasks.json
# python scripts/dyn_run.py TASKS_HELDOUT3/ OUT_HELDOUT3/ --workers 4 --timeout-scale 2   # --recheck 3, the default
python scripts/heldout_rules.py OUT_HELDOUT3/ ROOT_DIR/dyn/heldout3_disk.log   # the re-run rules: none applied
# or its raw results: tar -xzf results/data/dyn_heldout3.tar.gz gives out_heldout3/, the OUT_HELDOUT3/ below
python scripts/heldout_report.py OUT_HELDOUT2/ OUT_HELDOUT3/ --tasks results/heldout2_tasks.json \
  results/heldout3_tasks.json --json results/heldout3_report.json   # prints results/heldout3_report.txt
python scripts/analyze_dyn.py OUT_HELDOUT3/ results/heldout3_fidelity.json --fig FIG_HELDOUT3/
                                                      # FIG_HELDOUT3/reward_fidelity.png: results/figures/heldout3_fidelity.png
python scripts/dyn_table.py results/heldout3_fidelity.json   # results/heldout3_table.md
python scripts/dyn_silent.py OUT_HELDOUT3/            # results/heldout3_silent.txt
python -I scripts/recount_dyn.py OUT_HELDOUT3/ results/heldout3_tasks.json --without results/heldout3_cuts.json
                                                      # results/heldout3_recount.txt
# the second and third sets pooled (the protocol's item 2): results/heldout3_pooled.txt and heldout3_recount_pooled.txt
mkdir OUT_POOLED && cp OUT_HELDOUT2/*.json OUT_HELDOUT3/*.json OUT_POOLED/
python -c "import json; a, b = (json.load(open(f'results/heldout{n}_tasks.json')) for n in (2, 3)); json.dump(a + b, open('POOLED.json', 'w'), indent=1)"
python scripts/heldout_report.py OUT_POOLED/ --tasks POOLED.json
python -I scripts/recount_dyn.py OUT_POOLED/ POOLED.json --without results/heldout3_cuts.json
# item 4 on the earlier runs (results/heldout3_reference_runs.txt) and item 5 on the first and second sets
python -I scripts/recount_dyn.py out_devfrozen/ results/audit_tasks.json
python -I scripts/recount_dyn.py out_heldout/ results/heldout_tasks.json
python -I scripts/recount_dyn.py out_heldout2/ results/heldout2_tasks.json
# item 5: the one-sided Fisher exact test of this set's 0/118 against the first set's 7/98, which decides nothing
python -c "from scipy.stats import fisher_exact; print(fisher_exact([[0, 118], [7, 91]], alternative='less'))"
# the reference check, fixed in advance at 0136a69, and what the holes known open could have touched
python -I scripts/reference_check.py OUT_HELDOUT3/ results/heldout3_tasks.json
python -I scripts/known_open_counts.py TASKS_HELDOUT3/ OUT_HELDOUT3/ "${GHOST_REPOS:-data/repos}" --json results/known_open_heldout3.json

# LLM completion
python scripts/llmfill_prepare.py TASKS/ - PKG/ --from-tasks --only ID ...   # the 36 ids in results/llmfill_memorization.json
# an agent fills each PKG/<task>/world (instructions: scripts/llmfill_agent_workflow.js, an LLM coding agent workflow)
python scripts/audit_fill_agents.py --pkg-root PKG/ TRANSCRIPTS/   # did any agent read outside its package?
python scripts/llmfill_grade.py TASKS/ OUT/ PKG/ FILL_OUT/
python scripts/llmfill_grade.py TASKS/ - PKG/ MEMO/ --memo-only
python scripts/llmfill_memo_summary.py MEMO/ PKG/ --out results/llmfill_memorization.json
python scripts/llmfill_sitepkg_check.py results/llmfill_memorization.json MEMO/ PKG/
python scripts/llmfill_fixrecall.py TASKS/ results/llmfill_fixrecall.json PKG/
python scripts/llmfill_fidelity.py OUT/ results/llmfill_memorization.json results/llmfill_fidelity.json FILL_OUT/
python scripts/figures_memo.py results/llmfill_memorization.json results/figures/llm_fill_recall.png
# the leave-one-out check of the recall correlation (docs/limitations.md), from the committed
# results/llmfill_fidelity.json, with spearman() of llmfill_fidelity.py and its defaults
# (10,000 permutations, seed 0): each of the 23 repositories with at least 20 phrases left out in turn
python - <<'EOF'
import json, sys
sys.path.insert(0, "scripts")
from llmfill_fidelity import spearman
rows = [r for r in json.load(open("results/llmfill_fidelity.json"))["tasks"] if (r["unforced_phrases"] or 0) >= 20]
rec = [r["recall_phrases"] / r["unforced_phrases"] for r in rows]
err = [r["fill_strict_errors"] / r["verdicts"] for r in rows]
for i, r in enumerate(rows):
    s = spearman(rec[:i] + rec[i + 1:], err[:i] + err[i + 1:])
    print(r["instance_id"], f"recall {rec[i]:.3f}", f"wrong {r['fill_strict_errors']}/{r['verdicts']}",
          f"rho {s['rho']:.3f}", f"p {s['p']:.4f}")
EOF
```

`python -m ghostrepo --help` lists the command-line tool: `world` (trajectories to a witnessed
world), `build` (a world to a loud reconstruction), `footprint` (what a real checkout's tests
execute, and since `1f145d6` what C code and other programs they start read or list of the checkout,
taken from access times; two footprints of one checkout take turns, and where a read may leave the
access times as they were it warns and reports `"atime": false`), `grade` (pass, fail or abstain on
a patch in a reconstruction, with what an abstention needs; a run stopped at the timeout gets no
verdict, and so does a run in which no test failed that skipped a test and logged an any-tier
record, such as a module the reconstruction lacks; a pass needs a test that passed and none that
failed) and `disclose` (the owner's answer to those needs, from the real checkout).
