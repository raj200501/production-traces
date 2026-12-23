# Held-out sets: earlier uses their freeze records missed

Written on 2026-12-23, after both held-out runs, when the review of the third set's disclosures
([heldout3_freeze.txt](heldout3_freeze.txt), Disclosures) found uses of the dataset's repositories
that the first two records do not list. The frozen records ([heldout_freeze.txt](heldout_freeze.txt),
[heldout2_freeze.txt](heldout2_freeze.txt)) and the numbers of both runs are unchanged.

## What the records say

The first record lists, before its protocol, the static study, and after it two checks; it says that
no held-out task was built, run or graded before the record. The second says: "These are all the uses
of this set's tasks and repositories before this record; none of them built, ran or graded a task of
the set."

## What they missed

Each of these uses read all the clones or a random draw of all the tasks. Their outputs are in the
work's transcripts, which the second set's search for its names did not cover (it searched this
repository's files and the work's logs; the first record describes no search), and most name no
held-out task (the self-test's examples name files of some held-out repositories, among them
geopandas/geopandas and robotpy/robotpy-cppheaderparser of the first set). The third set's review
found them by searching the transcripts for commands that list or loop over the clones. None of them
built, ran or graded a task: both records' claim that no held-out task was built, run or graded before
them stands, and the second record's claim to list every use does not.

| Use | When | What it read | First set (115 repositories) | Second set (32) |
|---|---|---|---|---|
| Footprint self-test, `scripts/selftest_footprint.py` (found builder bugs, fixed in `6cbbfd4`) | 2026-12-09 | up to 8 Python files at the base commit of each fetched task, in the order `random.Random(0)` shuffles `results/instances.json` to: at least its first 193 fetched tasks | 31 repositories, 17 at the set's own task | 4, 2 at its own task |
| Witness check, `scripts/fidelity.py 150 1` | 2026-12-09 | the files at the base commit of 150 random trajectories (DuckDB reservoir sample, seed 1) | 23, 8 at its own task | 3, 2 at its own task |
| Red team's pattern scans (git grep) | 2026-12-10 | the Python files of 732 of the 740 clones, at one fetched base commit each; only shares were kept | all | all |
| Builder fuzz, in a review of the filler fix `c9e936b` | 2026-12-15, after the first protocol and before its freeze | up to 4 Python files outside tests, at the fetched commit, of 45 clones drawn by `random.Random(11)` and 4 named | 4 | none |
| A loop over every clone's tree at `HEAD` | 2026-12-17, after the first freeze and before the second protocol | nothing: the clones have no `HEAD` commit | – | all; nothing read |

The draws of the self-test, the witness check and the fuzz were replayed from
`results/instances.json`, the dataset's task names and the clones' names (`scripts/heldout3_cuts.py`,
which writes [heldout3_cuts.json](heldout3_cuts.json)); together they read files of 51 of the first
set's repositories and 7 of the second's (the list `touched`). The self-test's coverage is a lower
bound: its printed examples reach the 194th entry of its order (dropbox__stone-131, a task of the
first set), and no record shows how far it went.

The transcripts have not been searched for the first or the second set's names.

## What it changes

Post hoc, so it tests nothing fixed in advance: the by-task shares of the third protocol's item 5
without the tasks of the list `touched` (`python -I scripts/recount_dyn.py OUT TASKS --without
results/heldout3_cuts.json`, on the committed raw results), with the exact 95% interval.

| | First set, all | First set, without `touched` | Second set, all | Second set, without `touched` |
|---|---|---|---|---|
| Tasks with a silent false accept | 1/96 | 0/54 | 0/28 | 0/22 |
| Tasks with a silent false reject | 6/97 (6.2%, 2.3–13.0) | 3/54 (5.6%, 1.2–15.4) | 0/28 | 0/22 |
| Tasks with a quiet rejection of the gold patch | 7/98 (7.1%, 2.9–14.2) | 4/55 (7.3%, 2.0–17.6) | 0/28 | 0/22 |

The first set's silent errors are not explained by these uses: without the repositories they touched,
its share of quiet gold rejections is 7.3%, against 7.1% with them. Of its tasks with a silent error,
`PyCQA__flake8-1726` (the false accept), `geopandas__geopandas-1336`, `ilevkivskyi__com2ann-21` and
`planetlabs__planet-client-python-768` are in the list; `PMEAL__porespy-809`, `benmoran56__esper-81`,
`keleshev__schema-247` and `pypa__build-339` are not.

## The third set

Its record lists these uses with the rest, and its protocol gives every measure of its item 5 also
without its 46 tasks of the list `touched`, and the pooled second and third sets also without the
second set's 7 (6 of them with a verdict).
