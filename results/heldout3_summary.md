# Third held-out set: what the protocol asked, answered

The third held-out set ([heldout3_protocol.md](heldout3_protocol.md), committed in `87ceda1` before
any of its tasks was built, run or graded) was graded by the second set's harness, frozen at
`23638ed` ([heldout3_freeze.txt](heldout3_freeze.txt), committed in `8002183`). The run, from an
archive of `8002183` whose files matched the record's hashes, is described in
[heldout3_run.txt](heldout3_run.txt). This file takes the protocol's "What is reported" item by
item.

Every number below comes from the committed raw results:
[data/dyn_heldout3.tar.gz](data/dyn_heldout3.tar.gz) unpacks into `out_heldout3/`, the OUT_HELDOUT3
of the commands, and `dyn_heldout2.tar.gz`, `dyn_heldout.tar.gz` and `dyn_devfrozen.tar.gz` into the
earlier runs' directories. The protocol's numbers come from the frozen scripts that compute them
(`heldout_report.py`, `analyze_dyn.py`, `dyn_table.py`, `dyn_silent.py`, `recount_dyn.py` and
`heldout_rules.py`), none of which has changed since `8002183`. Of the files the record freezes,
only `ghostrepo/ask.py`, `scripts/ask_run.py` and `scripts/analyze_ask.py` have changed since (in
`f2310ba`), and no script of this report imports them. The counts of the open holes and the
reference check come from scripts committed after `8002183`, before the run ended (`9d31757` and
`0136a69`). [docs/reproduce.md](../docs/reproduce.md) gives every command in order.

What it shows:

* **No silent error.** The 16 reconstruction regimes made 0 silent errors in 3,479 verdicts, on the
  99 tasks given a verdict (exact 95% interval for the share of tasks: 0 to 3.66%), and the
  whole-repository control 0 in 643. No run of any regime disagreed quietly with the real
  repository, the reference runs of the base and the gold patch included.
* **The first set's rate is excluded, by the rule fixed in advance.** The tasks in which a
  reconstruction quietly rejected the gold patch, out of sample, are 0 of 118 (upper end 3.08%),
  below the first set's 7 of 98 (7.1%).
* **Few correct candidates.** 22 of the 649 graded candidates pass in the real repository, in 7
  tasks, 6 of them with a verdict on one, so this set bounds false rejects of candidates only
  loosely, and mostly through the gold patch.

## 1. This set beside the second

```
python scripts/heldout_report.py OUT_HELDOUT2/ OUT_HELDOUT3/ --tasks results/heldout2_tasks.json \
  results/heldout3_tasks.json --json results/heldout3_report.json
python scripts/analyze_dyn.py OUT_HELDOUT3/ results/heldout3_fidelity.json --fig FIG_HELDOUT3/
python scripts/dyn_table.py results/heldout3_fidelity.json
python scripts/dyn_silent.py OUT_HELDOUT3/
python -I scripts/recount_dyn.py OUT_HELDOUT3/ results/heldout3_tasks.json --without results/heldout3_cuts.json
```

Committed: [heldout3_report.txt](heldout3_report.txt) and
[heldout3_report.json](heldout3_report.json) (the first protocol's measures, both sets),
[heldout3_fidelity.json](heldout3_fidelity.json), [heldout3_table.md](heldout3_table.md) and
[figures/heldout3_fidelity.png](figures/heldout3_fidelity.png) (every regime),
[heldout3_silent.txt](heldout3_silent.txt) (every silent error: none) and
[heldout3_recount.txt](heldout3_recount.txt) (the recount). The coverage by real verdict is
`analyze_dyn.py`'s `abstain_coverage_pos` and `abstain_coverage_neg`, in
[heldout3_fidelity.json](heldout3_fidelity.json) and
[heldout2_fidelity.json](heldout2_fidelity.json).
Intervals are the report's task-clustered 95% intervals (`analyze_dyn.py`, `boot_ci`), which are
the exact ones, each task one trial, where no task has an event.

| | held-out set 2 | held-out set 3 |
|---|---|---|
| tasks graded, of those attempted | 29 of 32 | 123 of 145 |
| candidates with a real verdict (passing in the real repository) | 186 (62) | 649 (22) |
| 1. silent errors, 16 reconstruction regimes | 0 of 1,112 verdicts | 0 of 3,479 verdicts |
| tasks with a silent error, of those given a verdict | 0 of 28 (0 to 12.3%) | 0 of 99 (0 to 3.66%) |
| silent errors, `control_full` | 0 of 186 | 0 of 643 |
| silent errors, `fp_both_funcs` | 0 of 157; 26 of 28 tasks given a verdict | 0 of 425; 86 of 122 tasks |
| silent errors, `trace_f0` | 0 of 0; no task given a verdict | 0 of 16; 3 of 118 tasks |
| 2. coverage, `fp_both_funcs` | 157 of 179, 87.7% (69.8 to 97.0) | 425 of 643, 66.1% (56.8 to 74.6) |
| of candidates that pass | 53 of 61, 86.9% (66.7 to 100) | 17 of 22, 77.3% (34.1 to 100) |
| of candidates that fail | 104 of 118, 88.1% (70.3 to 97.2) | 408 of 621, 65.7% (56.1 to 74.4) |
| 2. coverage, `trace_f0` | 0 of 186 (0 to 11.9%) | 16 of 630, 2.5% (0 to 7.4) |
| of candidates that pass | 0 of 62 (0 to 11.9%) | 0 of 3 (0 to 84.2%) |
| of candidates that fail | 0 of 124 (0 to 11.9%) | 16 of 627, 2.6% (0 to 7.4) |
| 3. strict false rejects, `trace_f0` | 58 of 62, 93.5% (77.9 to 100) | 3 of 3 (15.8 to 100%) |
| 4. validated pipeline, `trace_f0`: environments kept; wrong patches accepted | 2; 0 of 7 | 8; 0 of 46 |

Measure 3 is as the protocol foresaw. No candidate of this set labelled passing is in `trace_f0`, so
its denominator is the candidates labelled failing that pass in the real repository (8 of 549 on the
first set, 0 of 124 on the second): here 3 of 630, two of awelzel/flake8-gl-codeclimate-15's and one
of mgxd/etelemetry-client-4's. The strict grader rejected all 3. By the protocol, this rate is not
compared with the earlier sets'.

The recount, which imports nothing of the harness or of the analysis, gives the same counts. In
every regime its candidates, verdicts, abstentions, stopped and refused runs and silent false
rejects and accepts equal those of [heldout3_fidelity.json](heldout3_fidelity.json), and its pooled
counts give the report's measures 1 to 4 (3,479 verdicts, 99 tasks with a verdict; `trace_f0`:
3 strict false rejects, 8 environments kept, 0 of 46 accepted). There is no difference to explain.

## 2. The second and third sets pooled

```
mkdir OUT_POOLED && cp OUT_HELDOUT2/*.json OUT_HELDOUT3/*.json OUT_POOLED/
python -c "import json; a, b = (json.load(open(f'results/heldout{n}_tasks.json')) for n in (2, 3)); json.dump(a + b, open('POOLED.json', 'w'), indent=1)"
python scripts/heldout_report.py OUT_POOLED/ --tasks POOLED.json
python -I scripts/recount_dyn.py OUT_POOLED/ POOLED.json --without results/heldout3_cuts.json
```

Committed with this file, as no such files existed: [heldout3_pooled.txt](heldout3_pooled.txt),
with the paths of the machine in its first two lines replaced (OUT_POOLED, POOLED.json), and
[heldout3_recount_pooled.txt](heldout3_recount_pooled.txt) and this set's recount,
[heldout3_recount.txt](heldout3_recount.txt), as printed.

The protocol's conditions for pooling hold. The run used the second run's interpreters (harness
Python 3.13.18, task Python 3.9.25, uv 0.11.32), set none of the variables the protocol rules out,
and used the dataset files whose hashes the record gives ([heldout3_run.txt](heldout3_run.txt)). The
pooled report lists one task interpreter, Python 3.9.25 in all 152 graded tasks, and no
mixed-interpreter warning.

Pooled, 152 of 177 tasks are graded, with 835 candidates that have a real verdict (84 pass). The
16 reconstruction regimes made 0 silent errors in 4,591 verdicts, on the 127 tasks given a verdict
(0 to 2.86%), and the control 0 in 829. `fp_both_funcs`: 0 of 582, on 112 of 150 tasks; coverage
582 of 822, 70.8% (62.7 to 78.1). `trace_f0`: 0 of 16; coverage 16 of 816, 2.0% (0 to 5.8).
Measure 3: 61 of 65. Measure 4: 10 environments kept, 0 of 53 wrong patches accepted. The report and
the recount give the same counts (4,591 verdicts in 127 tasks), and in every regime the pooled
recount's counts are the sums of the two sets'.

## 3. Silent errors and their causes

There is none to investigate. [heldout3_silent.txt](heldout3_silent.txt) lists no silent error, no
draw of a reconstruction and no case of nondeterministic ground truth, in the reconstruction
regimes (9,627 graded candidate runs, 6,148 abstentions) or in the control (649, 6), and no stopped
candidate run and no run that read the real checkout. The recount lists every quiet disagreement of
every run of every regime, the reference runs, stopped runs and left-out regimes included: there
are none ([heldout3_recount.txt](heldout3_recount.txt), the section before its JSON). So no silent
error came through a hole the freeze record registers as open, and none is set apart for its cause.

## 4. The reference runs

`python -I scripts/recount_dyn.py` on each run's raw results. This set's figures, per regime, are in
[heldout3_recount.txt](heldout3_recount.txt). No committed file gave the earlier runs' per-regime
figures, so they are committed with this file, in
[heldout3_reference_runs.txt](heldout3_reference_runs.txt); their pooled verdicts and quiet
disagreements were already in [heldout3_freeze.txt](heldout3_freeze.txt) (Checks), and their
verdicts and quiet disagreements out of sample in
[test_recount_dyn.py](../tests/test_recount_dyn.py).

Pooled over the 16 reconstruction regimes (a regime left out of a task counts nothing):

| run | runs of each | base: verdicts, abstained, stopped | gold: verdicts, abstained, stopped | quiet: base, gold | out of sample: base verdicts (quiet), gold verdicts (quiet) |
|---|---:|---|---|---|---|
| development tasks, `77d100a` | 1,664 | 828, 829, 7 | 746, 911, 7 | 0, 0 | 251 (0), 363 (0) |
| held-out set 1, `77d100a` | 1,600 | 673, 910, 17 | 572, 1,011, 17 | 0, 19 | 179 (0), 278 (12) |
| held-out set 2, `23638ed` | 445 | 204, 241, 0 | 172, 270, 3 | 0, 0 | 51 (0), 79 (0) |
| held-out set 3, `23638ed` | 1,818 | 701, 1,117, 0 | 740, 1,077, 1 | 0, 0 | 194 (0), 335 (0) |

The same counts out of sample, with the last column's split (a reference run is in sample in a
regime built from its own footprint): the base's runs in the seven trace and stitch regimes,
`fp_gold` and `fp_gold_files`, and the gold patch's in those seven and the four `fp_base*` regimes.

| run | base out of sample: runs, verdicts, abstained, stopped, quiet | gold out of sample: runs, verdicts, abstained, stopped, quiet |
|---|---|---|
| development tasks, `77d100a` | 936, 251, 684, 1, 0 | 1,144, 363, 778, 3, 0 |
| held-out set 1, `77d100a` | 900, 179, 719, 2, 0 | 1,100, 278, 815, 7, 12 |
| held-out set 2, `23638ed` | 249, 51, 198, 0, 0 | 305, 79, 225, 1, 0 |
| held-out set 3, `23638ed` | 965, 194, 771, 0, 0 | 1,208, 335, 872, 1, 0 |

Each row sums the per-regime counts in the run's recount (its JSON, the last line it prints) over
those regimes; the verdicts and quiet disagreements equal the last column's. For this set:

```
python -I scripts/recount_dyn.py OUT_HELDOUT3/ results/heldout3_tasks.json | tail -n 1 | python -I -c "import json, sys; r = json.load(sys.stdin)['reference']; print({lab: {k: sum(r[n][lab].get(k, 0) for n in r if n != 'control_full' and not n.startswith(('fp_both', 'fp_' + lab))) for k in ('runs', 'verdicts', 'abstained', 'stopped', 'quiet')} for lab in ('base', 'gold')})"
```

and for the earlier runs the same with `out_devfrozen/ results/audit_tasks.json`,
`out_heldout/ results/heldout_tasks.json` and `out_heldout2/ results/heldout2_tasks.json`.

In the control, reported apart, the base and the gold patch each got 104 verdicts of 104 runs on the
development tasks, 98 of 100 on the first set, 29 of 29 on the second and 122 of 123 on this one,
with no quiet disagreement in any run.

On this set no reference run got a wrong verdict without a main-tier record, in any regime, in
sample or out of sample. Its one stopped reference run is the gold patch's in `fp_base_funcs` of
tensorflow/agents-913, stopped by the timeout after 6 `gap` records. The first set's 19 quiet
rejections of the gold patch, 12 of them out of sample, are in 7 tasks, all from holes A to E of
[heldout_causes.md](heldout_causes.md) (the freeze record, Checks); each is listed in
[heldout3_reference_runs.txt](heldout3_reference_runs.txt). In every regime of all four runs
`analyze_dyn.py`'s `n_base_wrong_silent` and `n_gold_wrong_silent` equal the recount's quiet counts.

## 5. The answer to the question of the Why, by task

Each task is one trial, over the reconstruction regimes, with the exact 95% interval, in percent:
(a) tasks with a silent false accept, of those with a verdict on a candidate the real repository
fails; (b) tasks with a silent false reject, of those with a verdict on a candidate it passes; (c)
tasks with a quiet rejection of the gold patch, of those with a gold verdict, out of sample and over
all regimes. The cuts are the lists of [heldout3_cuts.json](heldout3_cuts.json): `related`, the 15
tasks whose repository shares its owner with an earlier list's (14 with a verdict), and `touched`,
the 46 of this set whose repository's files an earlier test of the builder is known to have read (39
with a verdict), with the second set's 7 (6 with a verdict) for the pooled sets. From the recounts:
this set's and the pooled sets', with `--without results/heldout3_cuts.json` (above), and the first
and second sets', from `python -I scripts/recount_dyn.py out_heldout/ results/heldout_tasks.json`
and the same for `out_heldout2/`.

| | (a) | (b) | (c), out of sample | (c), all regimes |
|---|---|---|---|---|
| this set | 0/95 (0 to 3.8) | 0/6 (0 to 45.9) | **0/118 (0 to 3.1)** | 0/120 (0 to 3.0) |
| without `related` | 0/88 (0 to 4.1) | 0/5 (0 to 52.2) | 0/104 (0 to 3.5) | 0/106 (0 to 3.4) |
| without `touched` | 0/63 (0 to 5.7) | 0/5 (0 to 52.2) | 0/80 (0 to 4.5) | 0/81 (0 to 4.5) |
| second and third sets pooled | 0/123 (0 to 3.0) | 0/34 (0 to 10.3) | 0/146 (0 to 2.5) | 0/148 (0 to 2.5) |
| pooled, without `related` | 0/116 (0 to 3.1) | 0/33 (0 to 10.6) | 0/132 (0 to 2.8) | 0/134 (0 to 2.7) |
| pooled, without `touched` | 0/85 (0 to 4.2) | 0/27 (0 to 12.8) | 0/102 (0 to 3.6) | 0/103 (0 to 3.5) |
| first set, frozen harness `77d100a` | 1/96 (0.0 to 5.7) | 6/97 (2.3 to 13.0) | 7/98 (2.9 to 14.2) | 7/98 (2.9 to 14.2) |
| second set | 0/28 (0 to 12.3) | 0/28 (0 to 12.3) | 0/28 (0 to 12.3) | 0/28 (0 to 12.3) |

The base was never quietly accepted either: 0 of the 92 tasks with a base verdict on this set (0 of
92 out of sample), 0 of 120 pooled, 0 of 96 on the first set and 0 of 28 on the second. Post hoc,
without the tasks of the list `touched`, the first set gives 0/54, 3/54 and 4/55, and the second
0/22 each ([heldout_addendum.md](heldout_addendum.md)).

The rule fixed in advance: the first set's rate is taken as excluded if the upper end of the exact
95% interval of (c), out of sample, on this set is below 7.1% (the first set's 7/98). It is 0 of
118, with an upper end of 3.08%, so the first set's rate is excluded. The cuts and the pooled sets,
reported beside it, decide nothing (upper ends 3.5% and 4.5% without each list, 2.5% pooled, and
2.8% and 3.6% pooled without each list). Neither does the one-sided Fisher exact test of this
set's 0/118 against the first set's 7/98, which takes both as samples: p = 0.0035.

```
python -c "from scipy.stats import fisher_exact; print(fisher_exact([[0, 118], [7, 91]], alternative='less'))"
```

(b) rests on 6 tasks and bounds little, as the protocol said. (a) bounds the rewards for wrong
answers: none of the 95 tasks with a verdict on a failing candidate gave one a silent pass. Measure
1's share of tasks with a silent error, 0 of 99 here and 0 of 127 pooled, is not compared with the
first set's 7%. Apart, as the protocol asks: the trace and stitch regimes (`trace_*`, `stitch_*`)
gave 190 verdicts, in 12 tasks, and the `fp_*` regimes 3,289, in 99, with no silent error in either
(pooled: 218 in 14 tasks, and 4,373 in 127). The recount prints these, and its verdicts and silent
errors equal the sums of the rows of [heldout3_table.md](heldout3_table.md), as the protocol asks.

## 6. The fixture probe

Exploratory, and changing no other number. Before 8.4, pytest looks up `_pytestfixturefunction` on
every attribute of a test module; a partial module logs that lookup as `undef`, and the abstaining
grader abstains. On this set 95 candidate runs abstained for that lookup alone, with all their
records known (92 of them on candidates that fail in the real repository, 3 on ones that pass), and
none of the verdicts they would have had differs from the real one. 16 more are undecided, all in
`fp_both_funcs_nofacts`: their stored examples are at the cap of 5, every undef one among them that
lookup, so not every record need be known. By regime: `fp_base` 6, `fp_gold` 4, `fp_both` 7,
`fp_base+trace_f0` 8, `fp_base_funcs` 8, `fp_both_funcs` 9, `fp_both_funcs_nofacts` 53. On the
earlier runs the counts were 226, 174 and 19 (79 undecided), none differing; pooled with the second
set, 114, none differing (23 undecided). The source: [heldout3_recount.txt](heldout3_recount.txt),
its section on the fixture probe.

A note on the label, which goes by the cap alone. For 5 of this set's 16 undecided runs
(snowflakedb/snowflake-connector-python-1465's) and 12 of the earlier runs' 79 (all in the first
set, spiral-project/ihatemoney-1193's), the per-kind counts (each run's `hits`, which count every
record) add up to exactly the 5 examples shown, so every record is known, and the verdicts they
would have had equal the real ones. Counted as known, they would make this set's counts 100 known,
none differing, and 11 undecided (pooled with the second set, 119 and 18), and the earlier runs'
431, none differing, and 67. In neither class are 18 runs of ebroecker/canmatrix-470 (6 in each of
`fp_base_funcs`, `fp_both_funcs` and `fp_both_funcs_nofacts`), whose only main-tier kind is undef
(one record of 12) but none of whose 5 examples is an undef record: whether they rest on the probe
alone cannot be told from the stored results (their verdicts would have been the real ones). The
development run has 104 runs of that kind, in three tasks, and the first and second sets none. 42 of
the 104 would have had a verdict other than the real one: the runs of konradhalas/dacite-216's 6
passing candidates in its seven trace and stitch regimes, where every run, the base and gold
included, failed at collection on an import of `from_dict` from `dacite`. Both groups, from the raw
results by `recount_dyn.py`'s rules (for the earlier runs, the same with their directories and task
lists):

```
python -I - OUT_HELDOUT3/ results/heldout3_tasks.json <<'EOF'
import json, sys; sys.path.insert(0, 'scripts')
from collections import Counter
from recount_dyn import MAIN, PROBE, allpass, is_stopped, task_class, why_left_out
from abstention_kinds import truth_of
n = Counter()
for d in json.load(open(sys.argv[2])):
    t = json.load(open(f"{sys.argv[1]}/{d['instance_id']}.json"))
    if task_class(t) != 'done':
        continue
    req = t['REQ_F2P'] + t['REQ_P2P']
    for name, reg in t['regimes'].items():
        for h, real in truth_of(t, req).items():
            r = reg['runs'][h]
            hits, ex = r.get('hits') or {}, r.get('hit_examples') or []
            und = [e for e in ex if e.startswith('undef ')]
            if (name == 'control_full' or why_left_out(name, t) or is_stopped(r['rc'], r['status'], req)
                    or [k for k in MAIN if hits.get(k)] != ['undef'] or not all(e.endswith(PROBE) for e in und)):
                continue
            c = ('no undef example' if not und else 'known' if len(ex) < 5
                 else 'undecided, every record shown' if sum(hits.values()) == len(ex) else 'undecided')
            n[c, '' if c == 'known' else d['instance_id'], 'agrees' if allpass(r['status'], req) == real else 'differs'] += 1
for k, v in sorted(n.items()):
    print(*k, v)
EOF
```

and konradhalas/dacite-216's runs on the development tasks, by regime (exit code, tags and the
names the output reports missing):

```
python -I - out_devfrozen/konradhalas__dacite-216.json <<'EOF'
import json, sys
from collections import Counter
t = json.load(open(sys.argv[1]))
for name, reg in t['regimes'].items():
    print(name, Counter((r['rc'], *(r.get('tags') or []), *(r.get('missing') or [])) for r in reg['runs'].values()))
EOF
```

## The reference check, fixed before this set was read

Not one of the protocol's measures. [reference_check.md](reference_check.md) and
`scripts/reference_check.py`, committed in `0136a69` before this set's results were read, drop a
reconstruction in which a reference run got the wrong verdict with nothing logged (the check), or
keep only those in which both reference runs got a verdict and the right one (the strict check).

```
python -I scripts/reference_check.py OUT_HELDOUT3/ results/heldout3_tasks.json
```

On this set no reference run got a wrong verdict, so the check drops nothing: it keeps all 1,818
reconstructions and all 3,479 verdicts, with no silent error. The strict check keeps 595
reconstructions and 3,016 verdicts (87%), also with no silent error. Tasks with a silent error: 0
of 99 before either check, 0 of 99 after the check, 0 of 88 after the strict check. With no silent
error to remove, this set cannot show whether the check removes one.

## What the run cannot tell

* **False rejects of candidates.** The set has 22 candidates that pass in the real repository, in 7
  tasks, and 6 of those tasks have a verdict on one (iterative/shtab-166's 4 got none in any
  reconstruction). So false rejects are bounded mostly by the gold runs, (c), and a hole that fails
  some correct patches but not the gold patch would not show there.
* **Links to directories.** No task of the 145 tracks a link to a directory at its base commit
  ([known_open_heldout3.json](known_open_heldout3.json)), so this open hole of the freeze record was
  not exercised.
* **Patches applied by position.** None of the 652 candidates that ran in the real checkout has a
  text hunk whose old lines are not the base file's at the position it names. `git apply --check`
  refuses 24 of them at the base commit, each for a binary part without a full index line, as on
  the earlier sets (15, 3 and 8); 2 of the 24 pass in the real repository. Of the 384 runs on them,
  158 gave a verdict, 23 in the control and 135 in reconstructions (counted from the raw results by
  `recount_dyn.py`'s rules), and all gave the real one; the other 226 abstained.
* **Patches written inside a reconstruction.** Every candidate was written in the real repository,
  so a patch whose removed or context lines are a reconstruction's filler, which is not refused, is
  not measured, as the freeze record says.
* **Missing code, in the trace and stitch regimes and the two footprint regimes of whole files.**
  Their 0 silent errors do not test a reconstruction that lacks code the tests run. None of the
  trace and stitch regimes' 190 candidate verdicts comes from a reconstruction with a partly rebuilt
  module (a `filled` file among those the regime's build record counts by kind), and a run with a
  verdict logged no main-tier record, so it ran no module the reconstruction knows only to exist
  (running one logs a `stub`): every module of the repository those runs ran was held whole, rebuilt
  with every line or copied. 187 of the 190 are in 11 small repositories (3.6 to 40 KB of Python
  outside the tests, the results' `W_py_bytes`). The other 3 are one wrong candidate's, of
  ros-tooling/cross_compile-177, in reconstructions where every other run, the base and gold
  included, imports a stub of a module of its package: that candidate's runs ended at collection on
  an `AttributeError` (exit code 2), as its control run did, without importing any. And only 1 of
  the 190 is a passing candidate's (in `stitch_files`): the four trace regimes built from a failed
  trace hold only 3 of the 22 passing candidates (the recount's `P`), as the other 19 are in the 5
  tasks with no failed trace, and gave those 3 no verdict; `trace_s0`, built from those tasks'
  successful traces, gave none either. The two footprint regimes of whole files, `fp_base_files` and
  `fp_gold_files`, hold each module whole or as a stub, never in part, so by the same reasoning the
  runs behind their 988 candidate verdicts ran only modules copied whole. The seven built from
  executed lines or functions do test missing code: 2,098 of their 2,301 candidate verdicts, and 371
  of `fp_both_funcs`' 425, come from reconstructions with a partly rebuilt module.

The counts of the last bullet, from the raw results by `recount_dyn.py`'s rules, with each regime's
build record (`build.kinds`) and each task's `W_py_bytes`:

```
python -I - OUT_HELDOUT3/ results/heldout3_tasks.json <<'EOF'
import json, sys; sys.path.insert(0, 'scripts')
from collections import Counter
from recount_dyn import MAIN, is_stopped, task_class, why_left_out
from abstention_kinds import truth_of
n = Counter()
for d in json.load(open(sys.argv[2])):
    t = json.load(open(f"{sys.argv[1]}/{d['instance_id']}.json"))
    if task_class(t) != 'done':
        continue
    req = t['REQ_F2P'] + t['REQ_P2P']
    truth = truth_of(t, req)
    for real in truth.values():
        if real:
            n['passing candidates', d['instance_id'] if 'trace_f0' not in t['regimes'] else 'in tasks with a failed trace'] += 1
    for name, reg in t['regimes'].items():
        if name == 'control_full' or why_left_out(name, t):
            continue
        ts = name.startswith(('trace_', 'stitch_'))
        group = 'trace and stitch' if ts else 'footprint, whole files' if name.endswith('_files') else 'footprint, lines or functions'
        n[group, 'reconstructions', 'with a partly rebuilt module' if reg['build']['kinds'].get('filled') else 'without'] += 1
        for h, real in truth.items():
            r = reg['runs'][h]
            v = not is_stopped(r['rc'], r['status'], req) and not any((r.get('hits') or {}).get(k) for k in MAIN)
            for g in (name, group):
                n[g, 'candidate verdicts'] += v
                n[g, 'from a partly rebuilt module'] += v and bool(reg['build']['kinds'].get('filled'))
            if ts and real:
                n[name, 'passing candidates', 'given a verdict' if v else 'no verdict'] += 1
            if ts and v:
                n['trace and stitch', 'candidate verdicts', d['instance_id'], t['W_py_bytes']] += 1
for k, v in sorted(n.items(), key=str):
    print(*k, v)
EOF
```

and the cross_compile runs, with their reconstructions' build records:

```
python -I - OUT_HELDOUT3/ros-tooling__cross_compile-177.json <<'EOF'
import json, sys
t = json.load(open(sys.argv[1]))
for name in ('control_full', 'trace_f1', 'stitch_all', 'stitch_files'):
    print(name, t['regimes'][name]['build']['kinds'])
    for h, r in t['regimes'][name]['runs'].items():
        print('  ', h[:8], r['rc'], r.get('tags'), r.get('hits'), r.get('hit_examples'))
EOF
```
