# Reproduce

Part of [Ghost repos](../README.md).

## Reproduce

Paths to the data and repositories are set with `GHOST_DATA` (the trajectory parquet files and
`swe_bench_extra.parquet`; default `data/nebius`) and `GHOST_REPOS` (bare clones; default
`data/repos`); see `scripts/common.py`. The audit's working directories (`GHOST_WORK`,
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
one. The tests run the hooks on the Python that runs them and on a CPython 3.9 (`GHOST_PY39`, else
the one `uv python find 3.9` finds, else `python3.9` on `PATH`); without one, the 3.9 cases are
skipped with the reason. The 3.9 cases run in a virtual environment made from it with pytest >= 8
installed from uv's cache (`--offline`), as a task environment has pytest; where uv cannot make one,
the cases that need pytest on 3.9 are skipped with the reason. The published numbers come from the
audit run before `1944dc8`; at HEAD,
`dyn_run.py` gives the whole-file baselines and the control the footprint's tree facts, so those rows
will differ. It also
leaves out a candidate the real checkout cannot take (6 of the 1,224 drawn, in 2 tasks: patches that
add `.egg-info` files the install had already written), whose real verdict came from the part of it
that applied; every reconstruction now refuses them too, as it holds those files. A reconstruction
that cannot take a patch logs `patchfail`: 13 runs of the audit graded a patch applied in part
(`dyn_run.py` recorded `applied` false, and nothing read it). It also refuses a patch that creates a
file a trace showed with its text, which may be one an agent made and the real checkout lacks:
rebuilt from the development tasks, it refuses 6 more runs, each over a file an agent made, and 5
of them had logged a main-tier signal anyway, so one verdict (a right one) is lost. The analysis
now rejects a patch that logged `patchfail` under the strict and validated graders; the audit's
results predate the record, so a re-analysis grades the audit's 13 runs by the part that applied.
The analysis gives no verdict on a run stopped by the timeout or the storm guard before every
required test had an outcome, and counts it apart. In the audit 10 runs were stopped, all at the
timeout, none with a test outcome, and all of one influx-prompt candidate that the trajectory
dataset records as failing: 7 had logged a main-tier record, and the other 3 (in `control_full`,
`fp_base_files` and `fp_gold_files`) were rejects that the analysis had counted as right verdicts.
That candidate's run in the real checkout also lasted 120 seconds, as long as the timeout, and gave
no test outcome; the audit did not record the rc of a candidate's real run (none of the 1,224
records holds one), so the analysis still grades the candidate as failing. `dyn_extract.py` keeps a
task's trajectories in the dataset's order from `148c096` on; before, it kept the order its queries
and worker processes happened to give, and `dyn_run.py` draws a task's trace sources by their
position and its candidates after them, so an extraction now of the audit's tasks can draw other
sources and candidates in some tasks than the audit did (each task's trajectories are the same; on
the 17 tasks of the smoke run, the order differs in 1).

```
pip install duckdb numpy scipy matplotlib pytest      # plus uv, which builds each task's environment,
                                                      # and GNU patch, for patches git apply refuses
python -m pytest -q                                   # unit and soundness tests

# static study
python scripts/select_and_fetch.py                    # results/instances.json, repositories at base commits
python scripts/parse_all.py PARSED/                   # trajectories -> witnessed worlds, one shard per parquet file
python scripts/static_metrics.py PARSED/ static.jsonl
python scripts/analyze_static.py static.jsonl         # results/static_summary.json
python scripts/figures_static.py static.jsonl results/figures
python scripts/fidelity.py 150                        # witnessed lines vs real lines, on a sample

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

# held-out validation (results/heldout_protocol.md; the frozen harness: results/heldout_freeze.txt)
python scripts/dyn_extract.py eligible.json TASKS_HELDOUT/ --ids results/heldout_tasks.json
python scripts/dyn_run.py TASKS_HELDOUT/ OUT_HELDOUT/ --workers 4 --timeout-scale 2
python scripts/heldout_report.py OUT_HELDOUT/ --tasks results/heldout_tasks.json

# LLM completion
python scripts/llmfill_prepare.py TASKS/ - PKG/ --from-tasks --only ID ...   # the 36 ids in results/llmfill_memorization.json
# an agent fills each PKG/<task>/world (instructions: scripts/llmfill_agent_workflow.js, a Claude Code workflow)
python scripts/audit_fill_agents.py --pkg-root PKG/ TRANSCRIPTS/   # did any agent read outside its package?
python scripts/llmfill_grade.py TASKS/ OUT/ PKG/ FILL_OUT/
python scripts/llmfill_grade.py TASKS/ - PKG/ MEMO/ --memo-only
python scripts/llmfill_memo_summary.py MEMO/ PKG/ --out results/llmfill_memorization.json
python scripts/llmfill_sitepkg_check.py results/llmfill_memorization.json MEMO/ PKG/
python scripts/llmfill_fixrecall.py TASKS/ results/llmfill_fixrecall.json PKG/
python scripts/llmfill_fidelity.py OUT/ results/llmfill_memorization.json results/llmfill_fidelity.json FILL_OUT/
python scripts/figures_memo.py results/llmfill_memorization.json results/figures/llm_fill_recall.png
```

`python -m ghostrepo --help` lists the command-line tool: `world` (trajectories to a witnessed world),
`build` (a world to a loud reconstruction), `footprint` (what a real checkout's tests execute),
`grade` (pass, fail or abstain on a patch in a reconstruction, with what an abstention needs; a
run stopped at the timeout gets no verdict, and so does a run in which no test failed that skipped a
test and logged an any-tier record, such as a module the reconstruction lacks; a pass needs a test
that passed and none that failed) and `disclose` (the owner's answer to those needs, from the real
checkout).
