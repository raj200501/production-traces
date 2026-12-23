# Disclosure on demand at scale: protocol

Written before any task of the sets below was run with `scripts/ask_run.py`. This protocol and the
three files it changes (Harness, below) are committed, and that commit is recorded in
`results/ask_freeze.txt`, before the third set's report is read: nothing the run measures is
known when what decides the numbers is fixed. Any change to them after that commit is listed in the
report with its reason, and the second set is then reported both with and without it (run again
with each: without the changes at the frozen commit itself, as Running says).

## Why

Disclosure on demand (`ghostrepo/ask.py`, `scripts/ask_run.py`) grades a task's candidate patches in a
reconstruction and answers each run that abstains with what its records name, from the real checkout,
until every run has a verdict or the rounds end ([method](../docs/method.md), section 4). It has been
shown end to end on the quickstart and run on 18 tasks: every output of `ask_run.py` kept on the
machine is of one development task (springload__typed_environment_configuration-7, its first test
end to end) or of 17 tasks of the first held-out set (pilots, and the debugging of the stalls that
this branch fixes: en0__dnry-config-4, dropbox__stone-131, planetlabs__planet-client-python-768).
None is of a task of the second or third held-out set. How many candidates it gives a verdict, how
many of those verdicts are wrong, and how much of the repository it discloses to get them, have not
been measured on many tasks. This run measures them on the graded tasks of the second and third
held-out sets.

It is a measurement, not a test of a hypothesis. No number below decides anything: none is compared
with a threshold, and no outcome changes what is reported. The intervals describe the uncertainty of
each count; they do not test anything.

## Tasks

* The second set: the 29 tasks of `results/heldout2_tasks.json` that its run graded, that is whose
  result in `results/data/dyn_heldout2.tar.gz` has stage `done`. The other 3 of its 32 are left out
  as that run left them out: click-contrib__sphinx-click-94 and duosecurity__duo_client_python-86 did
  not install, commitizen-tools__commitizen-497 did not reproduce. Its graded tasks hold 186
  candidate patches, 62 of which pass in the real repository (`results/heldout2_report.txt`).
* The third set: listed by the same rule after that set's report is committed: every task of
  `results/heldout3_tasks.json` whose result in its run's output has stage `done`, as that set's
  report counts its graded tasks (it installed and reproduced, and its real base and gold runs were
  neither stopped by the harness nor read the real checkout). Nothing of the third set's
  results is read for this run before that report is committed. By the dataset's labels, 140 of its
  145 tasks have no passing agent patch and the other 5 have no failing one (so no failed trace, and
  no `trace_f0` start). By those labels nearly all of its candidates are wrong patches, so its silent
  errors can be expected to be mostly false accepts; false rejects are measured mostly on the second
  set, and the gold runs (reported apart) are the third set's check on rejections. The real verdicts
  used are `ask_run.py`'s own (below), not the labels.

The held-out runs' outputs and extractions are put, from the repository's root, where the program
below reads them:

    tar -xzf results/data/dyn_heldout2.tar.gz && mv out_heldout2 OUT_HELDOUT2
    python scripts/dyn_extract.py results/heldout2_tasks.json TASKS_HELDOUT2/ --ids results/heldout2_tasks.json

`OUT_HELDOUT3` is the third run's output, as its report publishes it; `TASKS_HELDOUT3` is the third
run's extraction, or `python scripts/dyn_extract.py results/heldout3_tasks.json TASKS_HELDOUT3/ --ids
results/heldout3_tasks.json`. `results/ask_tasks.json`, the list of both sets' graded tasks, and the
inputs of the run (`TASKS_ASK/`, `AUDIT_ASK/`) are then written by this program (`python -I`, from the
repository's root). The list is committed before the run; the inputs are not, and step 2 of
`results/ask_freeze.txt` gives the sha256 of each of their files:

```python
import json, os, shutil, sys

# (the list, the extraction, the held-out output, the number of graded tasks it must give)
SETS = (("results/heldout2_tasks.json", "TASKS_HELDOUT2", "OUT_HELDOUT2", 29),
        ("results/heldout3_tasks.json", "TASKS_HELDOUT3", "OUT_HELDOUT3", None))
# the third set's tasks its report lists as not run (a run that ended at its deadline), copied from
# that report; only these may lack a result
NOT_RUN = {"results/heldout3_tasks.json": set()}
# written here, and renamed TASKS_ASK, AUDIT_ASK and the list once every task is in (the list last)
PARTS = ("TASKS_ASK.partial", "AUDIT_ASK.partial")
LIST, LIST_PART = "results/ask_tasks.json", "results/ask_tasks.json.partial"
made = []  # what this run renamed into place, each noted before its rename


def need(ok, why):
    if not ok:
        sys.exit("not built: " + why)


def interrupted():
    """TASKS_ASK or AUDIT_ASK without the other, or without results/ask_tasks.json beside them
    equal to TASKS_ASK/order.json: what a run of this program killed between its renames left."""
    if not (os.path.exists("TASKS_ASK") or os.path.exists("AUDIT_ASK")):
        return False
    try:
        with open(LIST) as a, open(os.path.join("TASKS_ASK", "order.json")) as b:
            return not os.path.isdir("AUDIT_ASK") or json.load(a) != json.load(b)
    except (OSError, ValueError):
        return True


def build():
    for tasks, extracted, graded, _ in SETS:
        need(os.path.isdir(extracted), extracted + " is missing")
        need(os.path.isdir(graded), graded + " is missing")
    need(not os.path.exists("TASKS_ASK") and not os.path.exists("AUDIT_ASK"), "TASKS_ASK or AUDIT_ASK exists")
    for d in PARTS:
        os.makedirs(d)
    ids = []
    for tasks, extracted, graded, want in SETS:
        listed = [t["instance_id"] for t in json.load(open(tasks))]
        n = 0
        for iid in listed:
            res = os.path.join(graded, iid + ".json")
            if not os.path.isfile(res):
                need(iid in NOT_RUN.get(tasks, ()), res + " is missing: every listed task has a result")
                continue
            if json.load(open(res)).get("stage") == "done":
                pkl = os.path.join(extracted, iid + ".pkl")
                need(os.path.isfile(pkl), pkl + " is missing")
                shutil.copy(pkl, PARTS[0])
                shutil.copy(res, PARTS[1])
                ids.append(iid)
                n += 1
        print(tasks, len(listed), "listed,", n, "graded")
        need(want is None or n == want, f"{tasks}: {n} graded tasks, not {want}")
    with open(os.path.join(PARTS[0], "order.json"), "w") as fh:
        json.dump(ids, fh)
    with open(LIST_PART, "w") as fh:
        json.dump(ids, fh, indent=1)
    for d, final in zip(PARTS, ("TASKS_ASK", "AUDIT_ASK")):
        made.append(final)  # (before the rename: a stop just after it removes it too)
        os.rename(d, final)
    os.replace(LIST_PART, LIST)  # last: the list names the tasks once their inputs are in place
    made.clear()  # built: nothing of it is removed now
    print(len(ids), "tasks")


for d in PARTS:  # what a run of this program that was killed left
    shutil.rmtree(d, ignore_errors=True)
if os.path.exists(LIST_PART):
    os.remove(LIST_PART)
if interrupted():
    for d in ("TASKS_ASK", "AUDIT_ASK"):
        shutil.rmtree(d, ignore_errors=True)
try:
    build()
except BaseException:  # a stop (need), an error or an interrupt: what this run made is removed
    # the list is this run's once its renames began and its .partial is gone (os.replace moved it)
    listed = bool(made) and not os.path.exists(LIST_PART)
    for d in PARTS + tuple(made):
        shutil.rmtree(d, ignore_errors=True)
    for f in (LIST_PART, LIST) if listed else (LIST_PART,):
        if os.path.exists(f):
            os.remove(f)
    raise
```

It stops if a directory is missing, if a listed task has no result (but those the third report lists
as not run) or a graded one no extraction, and unless the second set gives its 29 graded tasks. It
fills `TASKS_ASK.partial/`, `AUDIT_ASK.partial/` and `results/ask_tasks.json.partial`, and renames
them `TASKS_ASK/`, `AUDIT_ASK/` and `results/ask_tasks.json` only once every task is in, the list
last (`os.replace`). A stop (a check that fails, an error or an interrupt) removes what the run
made: the directories it renamed too, each noted before its rename, and the list once it is in
place, until the build is done (`made.clear()`). A run killed outright, which removes nothing, and
an interrupt while that removal runs, can leave `TASKS_ASK/` or `AUDIT_ASK/` without the other, or
without `results/ask_tasks.json` beside them equal to `TASKS_ASK/order.json`: the next run takes
that for an interrupted build and removes them first. They can also leave the list alone, which the
next build replaces. So the same program run again once the cause is fixed builds them, and given
the three it builds nothing ("TASKS_ASK or AUDIT_ASK exists"). A task whose extracted trajectories
lack a candidate that its graded result names stops on an error: it is listed, with the error, and
not graded.

A task's candidates are those its held-out run drew and graded (the result's `candidates`) that the
held-out analysis gives a real verdict (`analyze_dyn.has_truth`: its real run there was neither
stopped before every required test had an outcome nor read the real checkout, and its real runs made
again mostly gave the graded verdict), less any that `ask_run.py`'s own real runs give no verdict
(below). Those without a held-out real verdict are left out before any run, counted and listed
(`no_heldout_truth`); the second set has none, the first had 2 of 1018. The base and the gold patch
are not candidates; they are graded too, and reported apart.

## Harness

The grader is the one frozen at `23638ed` for the second and third sets: `ghostrepo/` at the parent
(`0136a69`) of the frozen commit (`f2310ba`, step 1 below) is `23638ed`'s, and so are the scripts
whose functions `ask_run.py` and `analyze_ask.py` use (`scripts/dyn_run.py`,
`scripts/analyze_dyn.py`, `scripts/common.py`) and the extraction (`scripts/dyn_extract.py`). Three
files differ from `23638ed`, as the frozen commit changes them, and only these (each changed again
after it, as listed under Changes after step 1, below, and so is `ghostrepo/cli.py`, which the run
does not use):

* `ghostrepo/ask.py`, the owner's answers. A gap at a line the reconstruction kept that the
  candidate's patched copy gave up (the patched file did not compile with what is known) asks for
  the whole file. A listed directory is known whole unless it holds what no listing names and no
  build makes (a link to a directory, a directory with no file below it, version control, a virtual
  environment, a cache, `PKG-INFO`, bytecode, package metadata; not what the install wrote that every
  build copies as it is, as a project's `*.egg-info`, but bytecode, which no build copies), or a part
  of its own path is one below which the builder makes nothing (a name it takes for the checkout's
  state, as `pkg/venv`, or for a file, as a directory named `conf.py`); then its names are given and
  its other entries stay unknown. A listing opens
  every directory it names but test directories, also one whose name only looks like a test file's
  (`test_data`). A file asked for that the real checkout lacks is known absent, new the first time,
  also where the world implies it already (asked for as that very path, in a directory it has
  whole): the hooks keep a listing of a directory a run made there quiet only at or below a path
  known absent, and the copy a candidate's patch made may not hold that directory whole. An answer
  that makes a file whole without a new line (an empty file, or one whose lines were all known but
  not its length) counts as new. Asked to (`list_above_missing`), the owner also lists the directory
  above each path newly found missing, unless that directory holds what no listing names. A module
  the real checkout has as a directory without a module file (a namespace package's portion, which
  imports whatever it holds) is not one the repository lacks (`Oracle.module_dirs`): before, the
  owner said such a module was gone, and the next round's run, whose import of it the reconstruction
  still failed, gave a verdict on it (a false reject). A request for it is answered with the listing
  of every portion of it that no module file shadows, from which the next build makes them. The
  owner finds a module as the run's import does: in the order of the run's `PYTHONPATH` (the
  checkout's root, `src`, then each import root of the environment), a package's `__init__.py`
  before a module file and a module file before a portion, in any root (`Oracle._locate`; it took
  the deepest root first, and so `src/pkg/sub.py` for a `pkg/sub.py` the run imports).
  `unbuilt_known` names every path the world knows exist that a run can import (its last part a
  module's name, in any directory: a test can put any directory on `sys.path`, one whose name has a
  dot too, as `vendor/attrs-21.4.0`) and the build lacks: the builder makes nothing a listing named
  below a name it takes for the checkout's own state (`ghost._checkout_state`, as a package named
  `venv`), nor a name known without an extension and without its entries, and an import of such a
  module fails in the reconstruction alone, logged at the any tier (`nomodule`) only for a package
  directly in the root or `src`, and not at all through a finder called directly
  (`importlib.machinery.PathFinder`, `FileFinder`, `imp.find_module`). `ask_unbuilt` asks for each
  such path, and builds again, until the build lacks none that was not asked. `blocks_verdict` also
  withholds a verdict on a stub import or a failed import that the run's records count but the lines
  kept of them do not show (the runner keeps the first 5,000 distinct records). A name a package of
  the run's tree lacks ("cannot import name 'N' from 'M'", "module 'M' has no attribute 'N'") where
  neither the tree nor the reconstruction before the patch has a module `M.N` is also a missing
  module `M.N` of the repository (`submodules_missing`): `from M import N` of a submodule the
  reconstruction lacks fails so, the owner finds no definition of the name and says it is gone, and
  a definition of `N` elsewhere in the tree is taken for an answer (`runner.unresolved`). The
  owner's answer that a module is gone answers no missing name, and one that a name is defined
  nowhere answers no missing module (`drop_answered`). The runner reads at most 50 missing names
  from a run's output, by kind, and stops once it holds 50 (`NAMES_KEPT`, `names_capped`): a missing
  module reported after 50 others may go unread.
* `scripts/ask_run.py`, the rounds. It leaves out, before any run, the candidates the held-out
  analysis gives no real verdict (`no_heldout_truth`), and grades base and gold first: a task whose
  rebuilt environment does not reproduce it is left out, with why (`not_reproduced`: "packages", a
  package the held-out run added that its environment holds is not here after the install,
  `packages_missing`; "gold", its real gold run did not pass; "base", its real base run did not fail
  a required fail-to-pass test, the held-out run's own condition, so not a base that fails only a
  pass-to-pass test; each with a real verdict), and no candidate of it is graded. A base and gold
  pair whose outcomes do not tell base from gold (no required fail-to-pass test passes on gold and
  not on base: `dyn_run.py`'s `discriminates`, over the required tests here, where `dyn_run.py`
  reads the task's whole list before it knows them), where the packages are here and the checkout
  takes the gold patch, is run twice more, as `dyn_run.py` confirms its pair: the first pair that
  tells them apart is kept if most of the three do, else the first pair. Only the outcomes decide
  which pair is kept: the pair kept may still give no ground truth (stopped, a leak) or not
  reproduce the task, and the task is then left out (`validation_reruns` records each pair's
  outcomes, rc, and why a run of it gives no ground truth, `no_truth`). A real base or gold run
  whose rc is not an int (stopped by the timeout or the storm guard, even after every test had its
  outcome) is stopped, as `dyn_run.py` takes it: no real verdict (`real_stopped`). The packages
  installed are those the held-out run added that its distributions (`dists`) hold: `dyn_run.py`
  records every package it asked for, installed or not, so a package that did not install there is
  not asked for here, and one that does not install here is found missing whatever the others did (a
  result that records no distributions: every package it names; distributions that cannot be listed
  here: each such package must install on its own, rc 0, or it is missing). Each task records its
  interpreter (`python`), its distributions (`dists`), the packages added (`extra_packages`) and how
  they differ from its held-out result's (`env_vs_audit`). A probe of a path the owner said is
  missing, which the hooks log at the any tier, asks nothing again. Before the runs of a round,
  every path the world knows exist that a run can import and the build lacks is asked for
  (`ask.ask_unbuilt`), whatever the runs log, and no run of a round whose build still lacks one gets
  a verdict (`unbuilt_left`). Which missing modules are the repository's is decided as `dyn_run.py`
  decides it (`RepoTops`, with the environment's import roots), and with every top-level name the
  checkout has below an import root; a missing module the run's copy holds below any import root is
  no gap. The owner lists the directory above a path newly found missing only in a round after one
  that disclosed nothing a run can act on (only what the repository lacks), where every missing path
  asked about anew is one the runs made up anew. The rounds end when no run is left to ask about,
  every run having a verdict or being a patchfail or a stopped run, which is not run again
  (`verdicts`), when a round discloses nothing new (`nothing_new`), when a round after one that
  disclosed nothing a run can act on discloses nothing a run can act on either (`absent_only`), or
  after 60 rounds (`capped`; `23638ed` stopped after 12). `absent_only` assumes that a run does the
  same in the same reconstruction: the round after one that changed only what the reconstruction
  lacks would see its runs do what they did. A run whose names or outcome vary from run to run (the
  time, a random draw, a temporary name; `PYTHONHASHSEED` is fixed, these are not) can be stopped
  there where a later round would have given it a verdict: it is counted without a verdict, under
  `absent_only`, which then says how its rounds ended, not that it made up names. Each start records
  why its rounds ended (`ended`) and what the world held when they ended (`end`); each round records
  every run's requests (`requests`, `request_kinds`, `request_sample`) and those of the candidates'
  runs apart (`candidate_requests`, `candidate_request_kinds`, `candidate_request_sample`), each
  request counted once however many runs made it, the directories listed above a missing path, every
  directory made whole, the files asked for whole, the runs whose every record came of a directory
  their patch emptied in the copy (`emptied_dir_stalls`, below), and the runs whose missing names
  reached the 50 the runner reads (`names_capped`), which get no verdict: a missing module the
  output reports after them is not read, and the runner keeps only the last 3,000 characters of the
  output. It starts no task while a result in its output does not parse, nor, given
  `--check-sha256`, unless every file the freeze record's hash block names has its hash: the record
  is read as the `sed` check below reads it (every block, a line's carriage return part of it, so
  that a record with CRLF line ends has no block), and each line of a block as GNU `sha256sum -c`
  reads one (a comment, a carriage return at its end, the reversed form `<sha256> <name>` and what
  it does to the later lines, the escapes `\\`, `\n` and `\r` of a name, and a line with another
  escape skipped), as the tests check against `sed` and `sha256sum` on records of many forms.
* `scripts/analyze_ask.py`, which computes what is reported (below).

Not in this branch: a change to the builder that makes a path through a name it takes for the
checkout's own state known absent (`ghost._checkout_state`: `.git`, `.hg`, `.svn`, `__pycache__`,
`.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.hypothesis`, `.tox`, `.nox`, `.eggs`, `.coverage`,
`.cache`, `venv`, `.venv`, `PKG-INFO`, a name ending in `.egg-info` or `.dist-info`): the builder drops
every known-absent path through such a name. Without it, a run that probes such a path where the
world does not have the directory above it whole asks about it, is told it is missing, which the next
build does not use, and asks again: its start ends `nothing_new` with that run unresolved, and is
counted so. The owner's answer that such a path is missing is recorded in the world, but no build
writes it, so the hooks log a probe of it as a data gap, not as `nofile` (`docs/soundness.md`). Nor
does the builder make a file or directory known only by name (from a listing) below such a name, as
the modules of a package named `venv`: a listing of that package's directory is not taken for whole,
so a run that lists it asks for a listing the build does not use, and its start ends `nothing_new`
with that run unresolved. A probe of a file there asks for the file, and every module the world
knows there is asked for before the runs (`ask.ask_unbuilt`): the builder makes the lines of either.
`ghostrepo grade` reads no world and gives the run of a failed import of such a module its verdict,
and so does `dyn_run.py`'s grader in a regime whose world names the module: open holes of those
flows (`docs/soundness.md`), not of this run.

Nor a change to how the builder applies a candidate's patch (`ghost.apply_patch_edits`): a directory
the patch empties in the reconstruction's copy is removed and left unknown (the real one may hold
bytecode the install compiled there), and the directory above it is no longer known whole. A run
that probes the emptied directory, or lists the one above it, logs a gap no answer reaches, since the
copy is made anew from the same reconstruction each round, where the reconstruction had that
directory whole or an earlier answer listed it: such a run is counted unresolved, and its start ends
`nothing_new`. Each round lists those runs (`emptied_dir_stalls`: every main-tier record of the run
is such a probe or listing, and it has no other record: no missing name to ask about, no path asked
for before the runs that the build lacks, no record past the 5,000 the runner keeps and no missing
name past the 50 it reads), and the report counts the starts they leave without full coverage
(`emptied_dir_starts`). Where neither holds, the real directory may hold what the world does not
know, which keeps it in the copy: the round asks for its listing (`ask.emptied_unlisted`, for a run
with a patch, a candidate's or the gold patch) and lists no such run.

Every hole that the third set's freeze record (`results/heldout3_freeze.txt`) registers as open is
open here too, since the builder and the hooks are the same: a tracked link to a directory (an
owner's listing no longer takes a directory that holds one for whole, but every start has the test
directories whole, and so a test directory that holds one), a candidate applied by position rather
than by its context lines, a patch that edits the filler, and the cases `docs/soundness.md` leaves
open. Two of those this branch reaches more often (`docs/soundness.md`, Harness bugs). A file a
listing names that the world knew nothing else of is written as a stand-in (a data file empty, a
module a stub of 28 bytes, an `__init__.py` one of 30), whose size a probe reads with nothing
logged, and the listings above a missing path are listings no run asked for. And a directory known
whole holds the builder's own files (`.ghost_*` manifests at the root), which a listing of it shows
with nothing logged: the root is listed above a name a run made up there, so a run that lists the
root after one does sees names the real checkout lacks. A silent error that comes through any of
these holes is counted as a silent error, in every measure, and also listed as that hole's.

### Changes after step 1

Made after the frozen commit and before the run, from a third review of this run (its findings F1 to
F7 and M1 to M8); step 2 lists each with this reason:

* `ask.py`, `ask_run.py`, `analyze_ask.py`: every path the world knows exist that a run can import
  and the build lacks is asked for before the runs, and a round whose build still lacks one gives no
  verdict (`ask_unbuilt`, `unbuilt_known`); `analyze_ask.py` counts what was asked before the runs
  (`unbuilt`, item 4) and the starts whose last round's build still lacked a path (`unbuilt_left`,
  item 5). Before, such a module was asked for only after its failed import logged `nomodule`,
  which the hooks log only for a package directly in the root or `src` (F1: a package named `venv`
  below another import root), never through a finder called directly (F4: `PathFinder.find_spec`,
  `FileFinder.find_spec`, `imp.find_module`), and not for a top-level package below another import
  root known only by name (F6). Each such run got a verdict on an import that failed in the
  reconstruction alone.
* `ask.py`: `blocks_verdict` counts the stub imports and failed imports of a run's counts that the
  lines kept of its records (the runner keeps the first 5,000 distinct) do not show, and withholds
  the verdict on them (F2: a stub import logged after 5,000 other records was not seen).
* `ask_run.py`: which missing modules are the repository's is decided with `RepoTops` and the
  environment's import roots, as `dyn_run.py` decides it, and a module the run's copy holds below
  any import root is no gap (F3: a module below another import root was taken for a third-party one,
  and its run got a verdict).
* `ask.py`: the owner finds a module in the order of the run's `PYTHONPATH`, and answers a namespace
  package with every portion no module file shadows (F5: it took `src/pkg/sub.py` for `pkg/sub.py`,
  and gave one portion of several).
* `ask.py`: the owner says a module is gone only where the real checkout has neither a file nor a
  directory that a run imports for it (`Oracle.absent_names`, `Oracle._locate`), so not where it has
  the file but the owner may not disclose it, as a module of the verifier (step2-list-incomplete:
  this came with F5 and was not listed; before, `module_file` looked only at the files the owner may
  disclose, and such a module was said to be gone, which a later run took for an answer).
* `ask.py`, `ask_run.py`, `analyze_ask.py`: a run is counted as stalled by a directory its patch
  emptied only where the reconstruction had that directory whole or an earlier answer listed it,
  and only where it has no other record (no missing name to ask about, no path asked for before the
  runs that the build lacks, no record past the 5,000 the runner keeps); else its listing is asked
  for (F7: a run was counted so where the listing would have given it a verdict, and the texts said
  more than the code did).
* This protocol: the Tasks program writes the list as `results/ask_tasks.json.partial` and renames
  it last, removes what a stopped run made, and removes what a killed one left (M1: a stop between
  its renames left `TASKS_ASK/` without the list, and the next run refused to build).
* `ask_run.py`: `--check-sha256` reads the hash block alone, as the `sed` check does, and each line
  of it as `sha256sum -c` reads one (M2: it read every hash-shaped line, the step-1 lines that
  step 2 keeps outside the block too).
* `ask_run.py`: a pair of base and gold that does not reproduce the task is confirmed as
  `dyn_run.py` confirms it (M3); where the distributions cannot be listed, each package must install
  on its own (M4: `add_packages` says True if any one of several installed); a real base or gold run
  whose rc is not an int is stopped, as `dyn_run.py` takes it (M5).
* `.gitignore`: `TASKS_ASK/` is no longer ignored, so it can be committed with the list (M6).
* This protocol: the frozen commit and its parent are named, not the branch's base (M7); the recount
  marks a real verdict that differs in a task whose record stopped on an error before any start
  (M8).

Made after those, and before the run, from a check of those changes by two verifiers (their findings
named below, `V3-` for the code's silent verdicts and measures); step 2 lists each with this reason:

* `ask.py`, `ask_run.py`, `analyze_ask.py`, `cli.py`: a run whose missing names reach the 50 the
  runner reads gets no verdict in `ask_run.py` (`names_capped`: each round lists such runs, and
  `analyze_ask.py` counts the starts they leave, `names_capped_starts`, item 5), nor is it counted
  as stalled by a directory its patch emptied, and `ghostrepo grade`, which has the whole output,
  reads every missing name (V3-C1: the runner reads the names by kind and stops before "No module
  named" once it holds 50, so a run that printed 60 NameErrors before a failed import of a module
  below another import root lost the module and got a verdict, the wrong one, in both starts).
* `ask.py`, `ask_run.py`, `cli.py`: a name a package of the run's tree lacks where neither the tree
  nor the reconstruction before the patch has a module of that name is a missing module, asked for
  as one (`submodules_missing`); the owner's answer that a module is gone, or that a name is defined
  nowhere, answers that kind alone (`drop_answered`) (V3-C7: `from mypkg import extra` of a
  submodule no trace showed fails with "cannot import name"; `ask_run.py` asked for the name alone,
  the owner found no definition of it and said it is gone, and with nothing logged below another
  import root the next round gave the run a verdict; where a module of the trace defined a name
  `extra`, nothing was asked, in any layout).
* `ask.py`: a path is one a run can import where its last part is a module's name, in any directory
  (`importable_path`) (V3-C4: a path through a directory whose name has a dot, as
  `vendor/attrs-21.4.0` or `pkg/venv/plugins.d`, which a test puts on `sys.path`, was taken for
  none, so a module known there and not built was not asked for before the runs, and its caught
  import failed with nothing logged).
* `analyze_ask.py`, this protocol: what a trace is worth counts the owner's answers to the last
  verdict too, those taken before a round's runs with them (`answers_saved_median`), and item 7 says
  that a round counts the rounds of runs (V3-M1: the answers taken before the runs are in no round,
  so `rounds_saved_median` credited the trace start with them).
* `ask.py`: `unbuilt_modules`, which no flow calls since `ask_unbuilt`, says that it is kept for the
  second review's tests (V3-N1).
* `ask_run.py`: base and gold are confirmed on the outcomes alone, as `dyn_run.py` confirms them
  (`discriminates`), and whether the pair kept gives ground truth and reproduces the task is decided
  after it is kept (M3-rule-not-dyn_run: M3's rule also took a pair a run of which gave no ground
  truth, or whose gold failed a required test, for one that does not tell base from gold, and ran
  it again, where `dyn_run.py` keeps it and leaves the task out).
* `ask_run.py`, `analyze_ask.py`: `validation_reruns` records why each run of each pair gives no
  ground truth (`no_truth`) beside its rc, and `analyze_ask.py` counts the tasks with reruns by the
  pair kept and by what became of the task, and lists them (`validation_reruns`, item 5)
  (reruns-not-counted: nothing read `validation_reruns`).
* This protocol: Running and What is reported say how the second set is run and analyzed without
  the changes, at the frozen commit (`ASK_OUT2_STEP1/`) (opening-rule-without-run: the opening said
  that the second set is then reported with and without them, and not how the run without them is
  made).
* This protocol: the entries above for F1, F4, F6 and F7 name what `analyze_ask.py` reports of them
  and every condition of a stall, and the change to `Oracle.absent_names` is listed
  (step2-list-incomplete: the list lacked them).
* This protocol: the Tasks program notes each directory before its rename, and removes the list
  too when a stop comes once it is in place and before the build is done (tasks-stop-windows: an
  interrupt between a rename and its note, or between the list's `os.replace` and `made.clear()`,
  left that directory, or the list, behind, though the text said a stop removes what the run made).
* `ask_run.py`: `--check-sha256` reads the record as `sed` and GNU `sha256sum -c` read it: for `sed`
  a carriage return is part of a line, and `sha256sum` drops one that ends a line, reads the
  reversed form `<sha256> <name>` and what it does to the later lines, and skips a name with an
  escape other than `\\`, `\n` and `\r` (sha256-forms: 3 of 34 records were read otherwise, one
  with CRLF line ends, one with a line of one space before a line of two, and one with the escape
  `\q`).
* This protocol: the Tasks program's `interrupted` and its text name the list,
  `results/ask_tasks.json`, and what it must equal, `TASKS_ASK/order.json` (interrupted-docstring).
* `ask.py`, `ask_run.py`: their texts say that the listing of a directory a patch emptied is asked
  for a run of the gold patch too (emptied-unlisted-gold).
* `.gitignore`: `AUDIT_ASK.partial/` and `results/ask_tasks.json.partial` are ignored, as
  `TASKS_ASK.partial/` is (gitignore-partials).
* This protocol, Running: both runs take 2 workers, not 4. Two other experiments share the
  machine's four CPUs while this one runs, and the third set's run, after which the protocol had
  this run take every CPU, has ended. The workers set only how many tasks run at once, not how a
  task is graded. A machine busier than the third set's slows every run, which `--timeout-scale 2`
  allows for; a run stopped at its time limit gives no verdict, so the load can lower the coverage
  measured. A test whose outcome depends on timing can differ between two runs on any machine;
  every quiet disagreement is investigated and listed with its cause (Running).
* This protocol, Tasks, and `.gitignore`: the run's inputs, `TASKS_ASK/` and `AUDIT_ASK/`, are not
  committed. Step 2 of `results/ask_freeze.txt` gives the sha256 of each of their files, and
  `--check-sha256` starts no task unless each file has it. `TASKS_ASK/` is 46 MB of pickles holding
  the dataset's trajectories, with code of the tasks' repositories under their own licenses, which
  the repository did not ship for the earlier sets either. `dyn_extract.py` remakes them from the
  public dataset: made again before this run, the second set's extraction and the third set's were
  equal, file for file, to those their runs used. `AUDIT_ASK/`'s files are members of
  `results/data/dyn_heldout2.tar.gz` and `results/data/dyn_heldout3.tar.gz`. This reverses M6 above;
  its test now checks that the list is not ignored and the inputs are.

`results/ask_freeze.txt` is written in two steps, each committed.

1. Before the third set's report is read: the commit that holds this protocol and the three files
   (the frozen commit); `git diff --stat 23638ed <frozen commit> -- ghostrepo scripts/ask_run.py
   scripts/analyze_ask.py scripts/dyn_run.py scripts/analyze_dyn.py scripts/common.py
   scripts/dyn_extract.py`, which must name only the three files above (other scripts changed after
   `23638ed`, none of which the run uses); and the sha256 of this protocol, of every file git tracks
   in `ghostrepo/` (`git ls-files ghostrepo`: not the bytecode an untracked `__pycache__/` holds,
   which a run of the tests or of the harness writes) and of those six scripts.
2. Before the run starts, once the program of the Tasks section has run: the commit the run uses,
   with `git diff --stat <frozen commit> <run commit> -- ghostrepo scripts/ask_run.py
   scripts/analyze_ask.py scripts/dyn_run.py scripts/analyze_dyn.py scripts/common.py
   scripts/dyn_extract.py results/ask_protocol.md`, which must be empty (else each change is listed
   with its reason, as above, and the hash block's line of each file it changes is replaced by the
   file's new hash, the step-1 line kept outside the block beside the reason, so that the block,
   which `--check-sha256` checks, names the files the run uses); the count of
   `results/ask_tasks.json`; the sha256 of
   `results/ask_tasks.json` and of every file of `TASKS_ASK/` and `AUDIT_ASK/`; and the interpreters
   and settings. These are the third run's:
   harness Python 3.13.18, task Python CPython 3.9.25 managed by uv 0.11.32, none of `GHOST_PY`,
   `GHOST_EXCLUDE_NEWER`, `GHOST_UV`, `GHOST_KEEP`, `GHOST_ASK_ROUNDS` or `GHOST_ASK_DEBUG` set, nor any
   of uv's settings for where and as of when it resolves packages (`UV_INDEX_URL`,
   `UV_EXTRA_INDEX_URL`, `UV_DEFAULT_INDEX`, `UV_INDEX`, `UV_EXCLUDE_NEWER`, `UV_FIND_LINKS`); they are
   checked by hand before each start and the check is written in the run's log.

Every hash is in one block, as `results/heldout2_freeze.txt` has them: a line `sha256:`, then one line
per file, `  <sha256>  <path>` (paths from the repository's root), then a blank line; the block is
checked with `sed -n '/^sha256:$/,/^$/p' results/ask_freeze.txt | sed '1d;/^$/d;s/^  //' | sha256sum
-c`, and `ask_run.py --check-sha256 results/ask_freeze.txt` starts no task unless every file it names
has its hash. Between freezing and reporting, no change to these files is used for these numbers.

## Running

The run starts after the third set's run has ended and its report is committed (that run uses every
CPU of the machine until then), with no `ASK_OUT/`:

    python scripts/ask_run.py TASKS_ASK/ AUDIT_ASK/ ASK_OUT/ --workers 2 --timeout-scale 2 --shuffle 20261223 --check-sha256 results/ask_freeze.txt

`--shuffle` takes the tasks in a random order drawn with that seed, so that a run stopped early has
done a random sample of them, less those still running. Each task is graded from three starts:
`empty` (only what every regime has whole: the verifier, the binary files, what the install wrote),
`trace_f0` (the lines witnessed by the failed trace that the held-out run's `trace_f0` regime used,
drawn with the instance id as seed; a task with no failed trace has none) and `stitch_all` (every
trace of the task). `ask_run.py` first grades the base and the gold patch in a copy of the real
checkout (twice more where the pair does not reproduce the task, as the Harness section says), in
the task's environment rebuilt as its held-out run built it (its dependency cutoff and the packages
it added that its environment held); a task this environment does not reproduce (such a package is
not here, or gold does not pass, or base does not fail a required fail-to-pass test) is left out and
listed with why (`not_reproduced`), as the held-out runs left out a task that did not reproduce. It
then grades every candidate once there;
that verdict is the real one here. A label that the real checkout cannot take, whose real run was
stopped before every required test had an outcome (base and gold: stopped at all), or whose real run
read the real checkout, has no real verdict, and is left out and counted. Where a real verdict
differs from the held-out run's for the same label, the task is listed (`real_disagrees_with_audit`)
and the difference investigated; the counts use `ask_run.py`'s real verdicts. The tasks whose
interpreter or distributions differ from their held-out run's are listed (`env_differs_from_audit`).
But for that pair, `ask_run.py` makes no run again, so a quiet disagreement may come from a test
whose outcome varies: each is investigated, still counted, and listed with its cause.

The changes step 2 lists (Changes after step 1, above) were made after the frozen commit, so the
second set is run a second time without them: at the frozen commit, from a worktree of it beside the
checkout, the run's inputs linked from the checkout, its output kept apart (`ASK_OUT2_STEP1/`), and
the step-1 hashes checked (`--check-sha256` with step 1's record, which the frozen commit's
`ask_run.py` checks whole: it holds no line outside the block). It starts once the run above has
ended, and keeps the rules of this section (a stop, the machine's failures, the reading of its log),
with a deadline of its own, 21 days after its first start:

    ROOT=$PWD; git worktree add ../ask_step1 f2310ba; cd ../ask_step1
    git show 4ec6fc0:results/ask_freeze.txt > ask_freeze_step1.txt
    for d in TASKS_ASK AUDIT_ASK OUT_HELDOUT2; do ln -s "$ROOT/$d" "$d"; done
    python scripts/ask_run.py TASKS_ASK/ AUDIT_ASK/ ASK_OUT2_STEP1/ --workers 2 --timeout-scale 2 --shuffle 20261223 --check-sha256 ask_freeze_step1.txt --only $(python -c "import json; print(*[t['instance_id'] for t in json.load(open('results/heldout2_tasks.json'))])")

Its output is copied to the checkout (`ASK_OUT2_STEP1/`) once it ends, and published with the
others.

After a stop the same command starts the run again: a task with a result is not run again, and a
task whose process died (`worker_died`) is. A run started again after it stopped first deletes each
result that does not parse (a file written just before the machine stops can come back empty, and
`ask_run.py`, as `dyn_run.py` does, takes any file there for a result); `ask_run.py` starts no task
while there is one, and names them. That check is not a reading of the results. The hashes are
checked before every start (`--check-sha256`). A task that stopped on an error has a result and is
not run again; it is listed with its error. The run goes on until every task has a result, or until
21 days after its first start (written in its log), whichever comes first. If the results are lost
with the machine before anyone has read them, the run starts again from the beginning, with the same
commands and freeze record, and the report says so.

Fixed in advance, for failures of the machine rather than of the harness (the first protocol's
rules):

- A task left out because an install failed (an `error` that begins `install failed`, or
  `not_reproduced` because a package was missing, "packages"), whose install log in its result (the
  error, or `install_log`) shows that a request to a package index or a download failed (refused,
  reset, timed out or answered with an HTTP error) or that the disk was full (`No space left on
  device`), is run once more, its result deleted first, after the run. The second result stands.
- The free disk space is logged every minute while the run lasts. If it falls below 1 GiB, every
  task that was running then (from its result file's time and its duration, `secs`) is run once
  more, its result deleted first, once space is freed after the run. The second result stands.

The results list every task run more than once, with the reason, and its first result.

Its output goes to a log file. The line `ask_run.py` prints when a task ends gives the task's
coverage, silent errors and rounds per start besides its name, outcome and duration, so until the run
ends nothing of the log is read but those three fields (`awk '{print $1, $2, $NF}'`) and the
harness's own messages, and nothing of `ASK_OUT/` but the names of its files and whether each parses;
a decision to stop early is written in the log, with its reason, before any result is read. A run
that ends at the deadline is reported over the tasks with a result, and every other task is listed
as not run.

## What is reported

For the second set, the third set and both together, each from a directory that holds only those
tasks' records (`ASK_OUT2/`, `ASK_OUT3/`, `ASK_OUT/`), and with the held-out runs' results of the same
tasks (`OUT_HELDOUT2/`, `OUT_HELDOUT3/`, `AUDIT_ASK/`). The two sets' records are split with this
program (`python -I`, from the repository's root):

```python
import json, os, shutil

for tasks, out in (("results/heldout2_tasks.json", "ASK_OUT2"), ("results/heldout3_tasks.json", "ASK_OUT3")):
    os.makedirs(out)
    for t in json.load(open(tasks)):
        f = os.path.join("ASK_OUT", t["instance_id"] + ".json")
        if os.path.exists(f):
            shutil.copy(f, out)
```

and analyzed with

    python scripts/analyze_ask.py ASK_OUT2/ ask2.json OUT_HELDOUT2/

and likewise for the others. The second set's run without the changes (Running) is analyzed with the
frozen commit's `analyze_ask.py`, in its worktree,

    python scripts/analyze_ask.py ASK_OUT2_STEP1/ ask2_step1.json OUT_HELDOUT2/

recounted with the program below, and reported beside the second set's numbers, each difference
traced to the change it comes of.

The fields named are `analyze_ask.py`'s. A candidate is a label other
than base and gold, and a start covers a task fully when the task has a candidate and the start gave
every candidate a verdict; base and gold do not count for that. Items 1 to 5 are given per start
(`empty`, `trace_f0`, `stitch_all`: `<start>.candidates`) and pooled over the three
(`pooled.candidates`; a task counts once in each by-task count, and is fully covered only if every
start covered it, so not a task whose record stopped on an error before its last start); items 6 and
7, and `facts_frac_of_repo_median`, per start only. Rates over candidates or verdicts carry the
task-clustered 95% interval of every earlier report (`analyze_dyn.boot_ci`: the bootstrap that
resamples tasks whole, pooled with all their starts, widened to the exact interval with each task one
trial); rates by task carry the exact (Clopper-Pearson) 95% interval, each task one trial.

1. Coverage (`candidates`): the share of candidates given a verdict (`coverage`), and the tasks whose
   every candidate was given one (`tasks_full_coverage`), out of the tasks with a candidate (`tasks`
   less `tasks_without_candidates`); the candidates left without a verdict and not run again, a patch
   the reconstruction could not take (`patchfail`) or a run stopped before every required test had an
   outcome with no signal to ask about (`stopped`).
2. Silent errors (`candidates`). A verdict is given only on a run that logged no main-tier record,
   so every wrong verdict is silent. False accepts out of the verdicts on candidates the real
   repository fails (`FA_rate`: `silent_FA` of `verdicts_real_fail`), false rejects out of those on
   candidates it passes (`FR_rate`: `silent_FR` of `verdicts_real_pass`), and both out of all verdicts
   (`silent_rate`), each with the task-clustered interval; and by task, with the exact interval: the
   tasks with a false accept out of the tasks with a verdict on a candidate the real repository fails
   (`task_FA_rate`: `tasks_with_FA` of `tasks_with_verdict_real_fail`), those with a false reject out
   of those with a verdict on a candidate it passes (`task_FR_rate`: `tasks_with_FR` of
   `tasks_with_verdict_real_pass`), and those with either out of the tasks with a verdict
   (`task_silent_rate`: `tasks_with_silent` of `tasks_with_verdict`). The base and gold runs are
   counted apart (`controls`): their verdicts, and each quiet disagreement with its task; a quiet
   rejection of the gold patch is a reconstruction in which the known fix fails with nothing to say
   so.
3. Disclosure (`candidates.disclosure`), over the starts with a candidate: the share of the
   repository's text bytes the reconstruction held (the bytes of the disclosed lines of its text
   files outside the verifier, over the bytes of all of them, as `dyn_run.py` measures a regime's
   disclosure), as quartiles: at each verdict on a candidate (`at_verdict_quartiles`), when the start
   gave its last verdict on a candidate (`last_verdict_quartiles`, over the starts that gave one),
   when its rounds ended (`end_quartiles`), and what it asked for beyond the start
   (`asked_quartiles`: at the end, less at the start); and, per start only and over every task's
   start (with a candidate or not), the bytes of the static facts disclosed with the code over the
   repository's text bytes (median, `<start>.facts_frac_of_repo_median`), which the shares above do
   not count.
4. Rounds (`candidates`), over the starts with a candidate: the rounds a start ran (which go on while
   any run is left to ask about, base's and gold's too), as the median and the distribution
   (`rounds_hist`), how the rounds ended (`ended`: `verdicts`, no run left to ask about; `nothing_new`;
   `absent_only`; `capped`), and so the starts the round cap stopped; and what was asked for before
   the runs (`unbuilt`: the starts that asked for any path, the requests, the builds made again for
   their answers, and the starts whose last round's build still lacked one).
5. Why each start that left a candidate without a verdict stopped (`why_not_full`,
   `not_full_starts`), classified from its record and round log by its candidates alone (a start that
   left only base or gold without a verdict is not one): every such candidate a patchfail or a stopped
   run (`patchfail_or_stopped`); the round cap (`capped`); only absences were disclosed in its last
   two rounds (`absent_only`: the runs asked about missing names made up anew, on the assumption of
   the Harness section); its last round's build still lacked a path asked for before the runs, so
   that no run of it got a verdict (`unbuilt_left`; a start that fits it and `absent_only` or one of
   the next two is counted here); its candidates' runs made no request in its last round, their
   signals naming nothing to ask for, such as a gap read from the output or one whose location is
   unknown (`nothing_new_no_request`); or they made requests, and everything they asked for was
   answered before or has no answer (`nothing_new_answered`). Each start is listed with its task and
   start (`instance_id`, `start`), its unresolved candidates (`unresolved_candidates`; `unresolved`,
   the count of every unresolved run, base and gold included) and what its last round asked for: the
   kinds of request of every run, base's and gold's included (`last_request_kinds`), and of the
   candidates' runs (`last_candidate_request_kinds`), each request counted once however many runs
   made it, and the first eight of each (`last_request_sample`, `last_candidate_request_sample`). A
   kind of request accounts for a `nothing_new_answered` start when every request its candidates'
   runs made in its last round is of that kind (`nothing_new_answered_kinds`, `mixed` when they made
   more than one kind); the starts of `mixed` are described one by one. Whatever its class, a start
   whose every candidate still asking when its rounds ended was blocked only by a directory its
   patch emptied in the copy (the Harness section) is counted (`emptied_dir_starts`), and each start
   lists those runs of its last round (`last_emptied_dir_stalls`); so is a start whose last round
   held a candidate still asking whose missing names reached the 50 the runner reads, which
   `ask_run.py` gives no verdict (`names_capped_starts`), and each start lists those runs
   (`last_names_capped`). The tasks whose base and gold ran twice more (`validation_reruns`, the
   Harness section) are counted by the pair kept (`by_kept`) and by what became of the task
   (`graded`, `left_out` as not reproduced, `other`), and listed with each pair's outcomes, rc and
   why a run of it gives no ground truth (`by_task`). The task-level records of tasks
   that no start was graded in (an error, a process that died) are listed (`not_summarized`), not
   dropped, and so are the tasks left out as not reproduced (`not_reproduced`), the candidates left
   out without a held-out real verdict (`no_heldout_truth`), and the result files that do not parse
   (`unparseable`).
6. Against the verifier footprint (`footprint_comparison`, `fp_both_funcs`: whole functions the
   tests execute on the base and the gold-patched repository, with static facts) on the same tasks,
   from the held-out runs' results, per start only: on the tasks a start covered fully, the share it
   held when it gave its last verdict on a candidate against the share that regime holds, the medians
   and their difference, and the tasks where asking held less (`tasks_ask_less`) and more; and on
   every task with that regime and a candidate, the share a start held when its rounds ended
   (`at_end`). A task whose held-out analysis leaves the regime out (a degenerate footprint, or one
   blind to what C code read: `skipped_left_out`), one the held-out run did not grade with it
   (`skipped_no_result`) and one with no candidate (`skipped_no_candidates`) are not compared, in
   either, and are counted, in each; so are, at the last verdict, a start that did not cover the task
   fully (`skipped_not_full`), and at the end one whose record has no end (`skipped_end_unrecorded`).
   Beside it, that regime's coverage and silent errors on the same set, from the held-out report,
   which graded the same tasks.
7. What a trace is worth (`trace_vs_empty`), per start pair: on the tasks both `empty` and
   `trace_f0` covered fully, what the trace start asked for beyond what it started with, against what
   the empty start asked for, both when they gave their last verdict on a candidate
   (`asked_bytes_saved_median`), the rounds to that verdict the trace saved (`rounds_saved_median`,
   `tasks_trace_needs_fewer_rounds`), and the owner's answers to that verdict the trace saved
   (`answers_saved_median`, `tasks_trace_needs_fewer_answers`, over the tasks whose records count
   them; `tasks_answers_unrecorded`, the others). A round counts the rounds of runs: what the owner
   answered before a round's runs (`ask_unbuilt`) is in no round, so a start that asked before the
   runs can need fewer rounds and as many answers. The answers are one after the runs of each round
   before the verdict's, and every answer taken before the runs of the verdict's round or an earlier
   one (each round's `unbuilt_builds` less one).

Every silent error is listed and its cause investigated, as in the held-out runs. A hole found here
may be fixed afterwards, but these numbers stay those of this branch; a run after a fix is reported
separately. No silent error is set apart from any measure for its cause.

Recount. The counts of items 1 and 2 are recounted from the raw records by the program below, which
shares no code with the harness, `ask_run.py` or `analyze_ask.py`, and reads only each record's task,
labels, unresolved runs, patchfails, stopped runs and error (and, for its lists, the real verdicts
and the labels left out with a reason), and the held-out results' real verdicts and candidates. It must give, per start and pooled, the counts `analyze_ask.py` gives under
`<start>.candidates` and `pooled.candidates`: `tasks`, `candidates`, `verdicts`, `silent_FA`,
`silent_FR`, `verdicts_real_fail`, `verdicts_real_pass`, `patchfail`, `stopped`,
`tasks_without_candidates`, `tasks_full_coverage`, `tasks_with_verdict`, `tasks_with_silent`,
`tasks_with_FA`, `tasks_with_FR`, `tasks_with_verdict_real_fail` and `tasks_with_verdict_real_pass`
(each printed under that name); a difference is reported and explained. It also lists every held-out
candidate that a task with starts neither graded nor left out with a reason, and every real verdict
that differs from the held-out run's for the same label: those of the tasks left out as not
reproduced too (their base and gold runs, marked so), which `analyze_ask.py` lists apart
(`not_reproduced`), not under `real_disagrees_with_audit`, which counts only the tasks with starts,
and those of a task whose record stopped on an error before any start, marked so too
(`(error, no starts)`), which it lists under `not_summarized`. A file that is unreadable, does not
parse, or holds no record (a JSON value other than an object) is named and skipped, as
`analyze_ask.py` lists it (`unparseable`). The shares of items 3, 4 and 6 have no second
implementation. The raw records (`ASK_OUT/*.json`) are published with the report as
`results/data/ask_heldout.tar.gz`.

```python
# python -I recount_ask.py ASK_OUT AUDIT_ASK
import glob, json, os, sys

out, audit = sys.argv[1], sys.argv[2]
records = []
for f in sorted(glob.glob(os.path.join(out, "*.json"))):
    try:
        with open(f) as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = None
    if isinstance(d, dict):
        records.append(d)
    else:
        print("does not parse", f)
CTL = ("base", "gold")
for name in ("empty", "trace_f0", "stitch_all", "pooled"):
    tasks = {}  # task: [candidates, verdicts, FA, FR, real fail, real pass, patchfail, stopped, fully covered]
    for r in records:
        for start, s in (r.get("starts") or {}).items():
            if name != "pooled" and start != name:
                continue
            given = [v for lab, v in s["labels"].items() if lab not in CTL]
            left = [lab for lab in s["unresolved"] if lab not in CTL]
            row = (len(given) + len(left), len(given),
                   sum(1 for v in given if v["verdict"] and not v["real"]),
                   sum(1 for v in given if v["real"] and not v["verdict"]),
                   sum(1 for v in given if not v["real"]), sum(1 for v in given if v["real"]),
                   sum(1 for lab in s.get("patchfail", {}) if lab not in CTL),
                   sum(1 for lab in s.get("stopped", {}) if lab not in CTL))
            # pooled, a task stopped by an error lacks its later starts: not fully covered
            t = tasks.setdefault(r["instance_id"], [0] * 8 + [name != "pooled" or not r.get("error")])
            for i, x in enumerate(row):
                t[i] += x
            t[8] = t[8] and not left
    ts = tasks.values()
    counts = {"tasks": len(tasks),
              **{k: sum(t[i] for t in ts) for i, k in enumerate(
                  ("candidates", "verdicts", "silent_FA", "silent_FR", "verdicts_real_fail",
                   "verdicts_real_pass", "patchfail", "stopped"))},
              "tasks_without_candidates": sum(1 for t in ts if not t[0]),
              "tasks_full_coverage": sum(1 for t in ts if t[0] and t[8]),
              "tasks_with_verdict": sum(1 for t in ts if t[1]),
              "tasks_with_silent": sum(1 for t in ts if t[2] or t[3]),
              "tasks_with_FA": sum(1 for t in ts if t[2]),
              "tasks_with_FR": sum(1 for t in ts if t[3]),
              "tasks_with_verdict_real_fail": sum(1 for t in ts if t[4]),
              "tasks_with_verdict_real_pass": sum(1 for t in ts if t[5])}
    print(name, " ".join(f"{k} {v}" for k, v in counts.items()))
for r in records:
    if r.get("not_reproduced"):
        print("not reproduced", r["instance_id"], r["not_reproduced"])
    a = json.load(open(os.path.join(audit, r["instance_id"] + ".json")))
    if a.get("stage") != "done":
        continue
    # real verdicts that differ from the held-out run's, per label (base, gold, candidates)
    req = a["REQ_F2P"] + a["REQ_P2P"]
    held = {"base": all(a["real_base"]["status"].get(t) == "PASSED" for t in req),
            "gold": all(a["real_gold"]["status"].get(t) == "PASSED" for t in req),
            **{c["hash"]: c["real"] for c in a.get("candidates", [])}}
    for lab, real in (r.get("real") or {}).items():
        if lab in held and held[lab] != real:
            print("real verdict differs", r["instance_id"], lab, "held-out", held[lab], "here", real,
                  "(not reproduced)" if r.get("not_reproduced") else
                  "(error, no starts)" if r.get("error") and not r.get("starts") else "")
    if not r.get("starts"):
        continue
    # every held-out candidate graded, or left out with a reason
    seen = {lab for s in r["starts"].values() for lab in list(s["labels"]) + list(s["unresolved"])}
    why = set(r.get("no_heldout_truth", [])) | set(r.get("not_applied", [])) \
        | set(r.get("real_stopped", [])) | set(r.get("real_leak", {}))
    for c in a.get("candidates", []):
        if c["hash"] not in seen and c["hash"] not in why:
            print("candidate unaccounted for", r["instance_id"], c["hash"])
```
