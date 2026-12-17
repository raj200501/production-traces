"""Analyze the reward-fidelity audit.

For every reconstruction regime: how much of the repository it discloses, whether it would pass
the usual environment validation (gold passes, base fails), and how its verdicts on real
candidate patches compare with the real repository's, under three grading policies:

* strict: a candidate passes iff every test that passes with the gold patch in the *real*
  environment passes in the reconstruction;
* validated: the pipeline-realistic policy. Tests are kept only if they pass with the gold patch
  *in the reconstruction*; the environment is discarded if no kept FAIL_TO_PASS test fails on the
  unpatched base; a candidate passes iff every kept test passes;
* abstaining: strict, except that a run that logged a main-tier signal (it reached something the
  reconstruction does not know) returns no verdict. A *silent error* is a verdict that differs
  from the real repository's in a run that logged no such signal. dyn_run makes such a run and
  the candidate's real run again (``rechecks``). The two disagreed by chance (a test whose outcome
  varies from run to run) only if most runs of the reconstruction then gave the verdict most real
  runs gave: nondeterministic ground truth if the real repository's verdict varied
  (``n_nondeterministic_FR``, ``n_nondeterministic_FA``), a draw of the reconstruction if only its
  own did and none of its runs logged a main-tier record (``n_reconstruction_draw_FR``,
  ``n_reconstruction_draw_FA``). Both are counted apart, not as silent errors; any other
  disagreement is a silent error. A candidate whose real runs, made again, did not mostly give the
  verdict of the one graded has no verdict one real run gives: it is left out of every measure and
  counted (``n_candidates_real_unsettled``). Results written before dyn_run made them again have
  none of these counts.

A regime built from a degenerate footprint is left out for the task and counted
(``excluded_degenerate_footprint``), and so, in results that record it, is one built from a
footprint whose run could not see what C code or another program read (``footprint_atime``
False: ``excluded_atime_footprint``).

A patch the reconstruction cannot take (``patchfail``) fails under the strict and validated
graders, as a pipeline rejects a patch it cannot apply; the abstaining grader gives it no verdict.
So does a run stopped by the timeout or the storm guard (rc ``timeout`` or ``storm``) before every
required test had an outcome; the abstaining grader counts such runs apart from its abstentions
(``n_stopped``). A run stopped after that is graded by its record. A candidate whose real run was
stopped before every required test had an outcome has no real verdict: like one the real checkout
could not take (``n_candidates_not_applied``) or one whose real verdict proved unsettled (above), it
is left out of every measure and counted (``n_candidates_real_stopped``). That needs the rc of the
real run in the candidate's record; ``n_candidates_rc_unrecorded`` counts the records without one,
which are graded. A candidate whose real run read the real checkout while it ran in a copy of it (a
``leak`` record, which dyn_run counts in the candidate's ``real_leak``) has no real verdict either:
what it ran or read there is not the patched copy. It is left out and counted too
(``n_candidates_real_leak``); a record without ``real_leak``, written before dyn_run kept it, is
graded.
Rates carry task-clustered intervals (``boot_ci``, ``boot_stat``); the share of tasks with a silent
error carries the exact one, each task one trial.

It also counts the interpreters the graded tasks ran on (``task_interpreters``) and warns when there
is more than one.

Usage: python scripts/analyze_dyn.py OUT_DIR RESULTS_JSON [--fig FIG_DIR] [--extra DIR ...]

``--extra`` merges regimes graded elsewhere on the same candidates (llmfill_grade.py output).
"""

from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter, defaultdict
from typing import Optional

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ghostrepo.runner import SIGNAL_ANY, SIGNAL_CORE, SIGNAL_MAIN  # noqa: E402

REGIME_ORDER = [
    "control_full", "trace_f0", "trace_f0_facts", "trace_f1", "trace_s0", "trace_f0_files", "stitch_all", "stitch_files",
    "fp_base", "fp_gold", "fp_both", "fp_base+trace_f0", "fp_base_funcs", "fp_both_funcs", "fp_both_funcs_nofacts",
    "fp_base_files", "fp_gold_files", "llm_fill_f0",
]


def load(out_dir: str) -> list[dict]:
    return [json.load(open(f)) for f in sorted(glob.glob(os.path.join(out_dir, "*.json")))]


def interpreters(tasks: list[dict]) -> dict[str, int]:
    """How many tasks ran on each interpreter: dyn_run records its version in a task's result
    (``python``); results written before it did are "unrecorded"."""
    return dict(Counter(t.get("python") or "unrecorded" for t in tasks))


def warn_mixed_interpreters(counts: dict[str, int], what: str) -> None:
    """Say so when tasks ran on different interpreters: that alone can change a verdict."""
    seen = sorted(set(counts) - {"unrecorded"})
    if len(seen) > 1:
        print(f"WARNING: {what} ran on {len(seen)} interpreters (see GHOST_PY): "
              + "; ".join(f"{counts[v]} on {v}" for v in seen), file=sys.stderr)


def exact_ci(k: float, n: int, alpha: float = 0.05) -> tuple[float, float, float]:
    """Clopper-Pearson interval for k events in n independent trials. ``k`` may be fractional, a
    rate times the number of trials (``boot_ci`` with each task one trial): the interval then lies
    between those of the whole numbers around it."""
    if n <= 0:
        return float("nan"), float("nan"), float("nan")
    from scipy.stats import beta

    lo = 0.0 if k == 0 else float(beta.ppf(alpha / 2, k, n - k + 1))
    hi = 1.0 if k == n else float(beta.ppf(1 - alpha / 2, k + 1, n - k))
    return k / n, lo, hi


def boot_ci(per_task: list[tuple[float, float]], n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Ratio estimate sum(num)/sum(den) with a task-clustered 95% interval: a task's units (its
    verdicts, its tests) are not independent trials, so the interval takes tasks as its units.

    It is the smallest interval that holds two others. One is the percentile bootstrap that
    resamples tasks whole (``n`` resamples). A resample can vary only as much as the tasks' own
    rates do, so this interval is too narrow when few tasks have an event: with every event in one
    of many tasks of about the same size, its upper bound is about three times the estimate (the
    97.5th percentile of the number of times a resample draws that task is three), which can be
    below the bound that no event at all gives. The other is the exact (Clopper-Pearson) interval
    with each task as one trial and the estimate times the number of tasks as the events
    (``exact_ci``): the interval the estimate would have if each task's rate were all or nothing,
    the most a rate can vary. So the upper bound with an event is never below the upper bound with
    none, and the lower bound of a rate below one never above that of a rate of one. When the rates
    cannot vary (no task has an event, every unit is one, a single task contributes, or every task
    has the same rate), every resample gives the estimate and the interval is the exact one."""
    arr = np.array([x for x in per_task if x[1] > 0], dtype=float)
    if len(arr) == 0:
        return float("nan"), float("nan"), float("nan")
    est = arr[:, 0].sum() / arr[:, 1].sum()
    _, lo, hi = exact_ci(est * len(arr), len(arr))
    if np.ptp(arr[:, 0] / arr[:, 1]) > 0:
        rng = np.random.default_rng(seed)
        idx = rng.integers(0, len(arr), size=(n, len(arr)))
        bs = arr[:, 0][idx].sum(1) / np.maximum(arr[:, 1][idx].sum(1), 1e-9)
        lo, hi = min(lo, float(np.percentile(bs, 2.5))), max(hi, float(np.percentile(bs, 97.5)))
    return float(est), lo, hi


def fp_footprints(name: str) -> set[str]:
    """The verifier footprints (dyn_run's labels) a footprint regime is built from."""
    if not name.startswith("fp_"):
        return set()
    grain = "_funcs" if "_funcs" in name else ""
    body = name[3:].split("+")[0].replace("_funcs", "").replace("_files", "").replace("_nofacts", "")
    return {lab + grain for lab in {"base": ["base"], "gold": ["gold"], "both": ["base", "gold"]}[body]}


def left_out(name: str, task: dict) -> str:
    """Why the analysis leaves this task out of a regime, "" if it grades it there. A degenerate
    footprint (dyn_run's ``footprint_degenerate``: its traced run was stopped or killed, gave no status
    for a required test that the plain run gave one, read the real checkout, or ran its tests with
    nothing traced) says nothing about what the tests need ("degenerate"). A footprint whose run could not see what C code or
    another program read or listed of the tree (dyn_run's ``footprint_atime`` False: a noatime,
    nodiratime or read-only mount) may lack files the tests read that way, and a run of the
    reconstruction then misses them with nothing logged ("atime"). Either way the regimes built from
    it are not graded for the task."""
    built_from = fp_footprints(name)
    if built_from & set(task.get("footprint_degenerate") or []):
        return "degenerate"
    blind = {run for run, seen in (task.get("footprint_atime") or {}).items() if seen is False}
    if {fp.replace("_funcs", "") for fp in built_from} & blind:  # base_funcs is the base run's footprint
        return "atime"
    return ""


def atime_recorded(tasks) -> bool:
    """Whether the results record if their footprints saw what C code or other programs read
    (``footprint_atime``: results written before dyn_run took footprints from access times lack it,
    and the reports then say nothing of it)."""
    return any("footprint_atime" in t for t in tasks)


def rechecked(tasks) -> bool:
    """Whether the results come from a dyn_run that made quiet disagreements again (``recheck`` above
    0: results written before it did lack it, and the reports then say nothing of it)."""
    return any(t.get("recheck") for t in tasks)


def varies(verdicts) -> bool:
    """Whether runs of one program gave different verdicts (None: a run that gave none)."""
    return len({v for v in verdicts if v is not None}) > 1


def usual(verdicts) -> Optional[bool]:
    """The verdict most runs of one program gave (None: a run that gave none), None if they split
    evenly."""
    vs = [v for v in verdicts if v is not None]
    return None if vs.count(True) == vs.count(False) else vs.count(True) > vs.count(False)


def real_verdicts(task: dict, cand: dict) -> list:
    """The verdicts of the candidate's runs in the real checkout: the graded one (``real``), then those
    of the runs dyn_run made again when a run of a reconstruction disagreed with it quietly
    (``real_again``, None for a run stopped before every required test had an outcome). Results
    written before candidate records held them have them in their regimes' rechecks."""
    again = cand.get("real_again")
    if again is None:
        again = next((x["real"][1:] for runs in (task.get("rechecks") or {}).values()
                      for h, x in runs.items() if h == cand["hash"]), [])
    return [cand["real"]] + list(again)


def real_unsettled(task: dict, cand: dict) -> bool:
    """The candidate's real runs, made again, did not mostly give the verdict of the one graded: the
    other verdict was more common, or they split evenly. Its real verdict is then a draw that stands
    for nothing, in a regime that agreed with it as in one that did not, and under every grader: like
    a candidate whose real run was stopped, it has no real verdict, and is left out of every measure
    and counted. A candidate whose real runs mostly gave the graded verdict keeps it, whether or not
    they varied."""
    return usual(real_verdicts(task, cand)) != cand["real"]


def excused(task: dict, name: str) -> dict[str, str]:
    """The candidates whose run in regime ``name`` gave a verdict other than their real one with no
    main-tier record, and whose runs dyn_run made again (``rechecks``) show the disagreement to be a
    draw: most runs of the reconstruction gave the verdict most real runs gave, so the graded run gave
    one it seldom gives. Each is "nondet" if the real repository's verdict varied too (nondeterministic
    ground truth), or "draw" if only the reconstruction's did (a draw of the reconstruction), and then
    only if none of its runs made again logged a main-tier record: one that reached what the
    reconstruction does not know shows its verdicts can owe their variation to what it lacks, while
    the real ones held. Both are counted apart from the silent errors. Every other quiet disagreement
    stays a silent error: one whose two sides held, one whose reconstruction mostly gave another
    verdict than the real runs or split evenly between the two, and one not made again."""
    out: dict[str, str] = {}
    for h, x in ((task.get("rechecks") or {}).get(name) or {}).items():
        real, ghost = x.get("real", ()), x.get("ghost", ())
        if usual(real) is None or usual(ghost) != usual(real):
            continue
        if varies(real):
            out[h] = "nondet"
        elif not any(has_signal(hits, SIGNAL_MAIN, complete=name == "control_full")
                     for hits in (x.get("ghost_hits") or [])[1:]):
            out[h] = "draw"
    return out


def refused(run: dict) -> bool:
    """The reconstruction could not take the run's patch (``patchfail``): what ran is what was
    applied before the refused part, not the patched program."""
    return bool((run.get("hits") or {}).get("patchfail"))


# The rc runner.run_watched gives a test command it stopped: at the timeout, or once the run's hit
# log held runner.STORM_LIMIT core-tier records (the storm guard). pytest reports the outcomes
# (-rA) when its session ends, so a run stopped before then shows its required tests MISSING, and
# one stopped after (the interpreter waiting at exit for a thread a test left running) shows them
# all.
STOPPED = ("timeout", "storm")


def no_outcome(run: dict, req) -> bool:
    """Some test of ``req`` has no outcome in the run's record (dyn_run records such a test as
    MISSING; a record straight from runner.run_tests leaves it out)."""
    return any(run["status"].get(t, "MISSING") == "MISSING" for t in req)


def stopped(run: dict, req) -> bool:
    """The run was stopped by the timeout or the storm guard before every required test (``req``)
    had an outcome. The abstaining grader gives it no verdict, whatever it logged, and counts it
    apart from the runs that finished and logged a main-tier record; under the strict and validated
    graders its patch fails, as a pipeline rejects a patch whose tests did not finish. A run stopped
    after every required test had an outcome is graded by its record, as a finished run is."""
    return run.get("rc") in STOPPED and no_outcome(run, req)


def real_stopped(task: dict, cand: dict) -> bool:
    """The candidate's run in the real checkout was stopped before every required test had an
    outcome: the candidate has no real verdict, so it is left out of every measure and counted, as
    one the real checkout could not take (``not_applied``) is. The rc is the candidate record's
    (``rc``); a record without it is graded (``rc_unrecorded``)."""
    if cand.get("rc") not in STOPPED:
        return False
    real = (task.get("real_runs") or {}).get(cand["hash"])
    return real is None or no_outcome(real, task["REQ_F2P"] + task["REQ_P2P"])


def rc_unrecorded(tasks: list[dict]) -> int:
    """The candidates whose record holds no rc of their real run, as in results written by a
    dyn_run.py that did not record it: a real run of theirs stopped before every required test had
    an outcome would go unnoticed, and they are graded."""
    return sum(1 for t in tasks for c in t["candidates"] if "rc" not in c)


def real_leaked(cand: dict) -> bool:
    """The candidate's real run, in a copy of the real checkout, read the checkout itself (dyn_run's
    ``real_leak``, the number of its ``leak`` records): what it ran or read there is not the patched
    copy, so its verdict is not the patch's. The candidate has no real verdict, as one whose real run
    was stopped has none. A record without ``real_leak`` is graded."""
    return bool(cand.get("real_leak"))


def has_truth(task: dict, cand: dict) -> bool:
    """The candidate has a real verdict to compare with: its real run was neither stopped before
    every required test had an outcome nor read the real checkout, and its real runs made again
    mostly gave the verdict of the one graded (``real_unsettled``)."""
    return not real_stopped(task, cand) and not real_leaked(cand) and not real_unsettled(task, cand)


def with_truth(task: dict) -> list[dict]:
    """The task's candidates that have a real verdict to compare with (``has_truth``)."""
    return [c for c in task["candidates"] if has_truth(task, c)]


def passed(run: dict, req) -> bool:
    """Every required test (``req``) passed in a run of the patched program. A patch the
    reconstruction refused fails, as a pipeline rejects a patch it cannot apply, and so does a run
    stopped before every required test had an outcome (``stopped``): a test without one did not
    pass, as a pipeline rejects a patch whose tests did not finish. The abstaining grader gives no
    verdict on either: ``patchfail`` is a core-tier record, and a stopped run is counted apart."""
    return not refused(run) and all(run["status"].get(t) == "PASSED" for t in req)


def has_signal(hits: dict, tier, complete: bool = False) -> bool:
    """Whether a run logged a record of ``tier``. In a reconstruction holding every file (the
    control) every directory is complete, so a listing (``dirgap``) is no gap there."""
    return any((hits or {}).get(k) for k in tier if not (complete and k == "dirgap"))


def boot_stat(rows, f, n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """``f`` of the per-task count vectors summed over tasks, with a task-clustered bootstrap CI.
    Resamples on which ``f`` is undefined (nan) are left out of the interval. With a single task
    there is no spread between tasks to resample, and no interval (nan bounds). Tasks alike in what
    ``f`` reads give every resample the estimate, and the interval has zero width: a general ``f``
    has no exact interval to fall back on."""
    rows = np.asarray(rows, dtype=float)
    if rows.size == 0:
        return float("nan"), float("nan"), float("nan")
    est = float(f(rows.sum(0)))
    if len(rows) < 2:
        return est, float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    sums = rows[rng.integers(0, len(rows), size=(n, len(rows)))].sum(1)
    vals = np.array([f(x) for x in sums], dtype=float)
    vals = vals[np.isfinite(vals)]
    if len(vals) == 0:
        return est, float("nan"), float("nan")
    return est, float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def _ratio(a: float, b: float) -> float:
    return a / b if b > 0 else float("nan")


def selection_effect(cs: list) -> dict:
    """What a learner sees if it trains only on the abstaining grader's verdicts. Every verdict it
    gets may be right and the reward still be biased: if wrong patches reach code a trace never
    showed more often than right ones, they abstain more, and correct patches make up more of the
    graded runs than of the runs. Per regime: the share of correct candidates among all and among
    those given a verdict, their difference, and the coverage of wrong candidates relative to that
    of correct ones (1 when abstaining does not depend on correctness). A run stopped by the timeout
    or the storm guard is one without a verdict."""
    rows = [[c["abst_P"], c["abst_skip_P"] + c["stop_P"], c["abst_N"], c["abst_skip_N"] + c["stop_N"]] for c in cs]
    real = lambda x: _ratio(x[0] + x[1], x.sum())  # noqa: E731
    answered = lambda x: _ratio(x[0], x[0] + x[2])  # noqa: E731
    return {"real_pass_rate": boot_stat(rows, real),
            "answered_pass_rate": boot_stat(rows, answered),
            "answered_pass_shift": boot_stat(rows, lambda x: answered(x) - real(x)),
            "coverage_ratio_neg_to_pos": boot_stat(
                rows, lambda x: _ratio(_ratio(x[2], x[2] + x[3]), _ratio(x[0], x[0] + x[1])))}


def grade(task: dict, reg: dict, name: str = "") -> dict:
    """Per-task counts for one regime, ``name`` (the regime whose rechecks dyn_run recorded)."""
    req = task["REQ_F2P"] + task["REQ_P2P"]
    f2p = set(task["REQ_F2P"])
    # in the control every file is present, so every directory is complete: a listing there is no
    # gap. The audit did not mark them complete; the log only notes listings and changes no run,
    # so leaving its "dirgap" notes out is what marking them would have given
    complete = bool(reg.get("_complete"))
    # a quiet disagreement that the runs made again of both show to be a draw (most runs of the
    # reconstruction gave the verdict most real runs gave) is no silent error: counted apart, as
    # nondeterministic ground truth ("nondet") or a draw of the reconstruction ("draw")
    why = excused(task, name)

    def signal(hits: dict, tier) -> bool:
        return has_signal(hits, tier, complete)

    def outcome(h: str, real: bool, v: bool) -> str:
        """TP, FN, FP or TN of a verdict ``v`` the abstaining grader gives candidate ``h``; a wrong one
        that proved a draw is nondet_FN or nondet_FP (the real verdict varied), or draw_FN or draw_FP
        (only the reconstruction's did)."""
        k = "TP" if real and v else "FN" if real else "FP" if v else "TN"
        return f"{why[h]}_{k}" if k in ("FN", "FP") and h in why else k

    disc = set(task["discriminative"])
    runs = reg["runs"]
    # a run of a patch the reconstruction refused is not a run of the patched program, and a run
    # stopped by the timeout or the storm guard before every required test had an outcome says
    # nothing about those tests: under the strict and validated graders either passes no test, as a
    # pipeline rejects a patch it cannot apply or whose tests do not finish
    status = {h: {} if refused(x) or stopped(x, req) else x["status"] for h, x in runs.items()}
    gold = status["gold"]
    base = status["base"]
    # the validated grader keeps the tests the reconstruction's gold run passes: none if the
    # reconstruction could not take the gold patch, since what ran was not the gold program
    ok_tests = [t for t in req if gold.get(t) == "PASSED"]
    discr_ghost = [t for t in ok_tests if t in f2p and base.get(t) != "PASSED"]
    valid_v = bool(discr_ghost)
    # (a run stopped before every required test had an outcome has a test that did not pass)
    verdict = {lab: bool(runs[lab]["verdict"]) and not refused(runs[lab]) for lab in ("gold", "base")}
    c = Counter()
    c["gold_pass_strict"] = int(verdict["gold"])
    c["base_fail_strict"] = int(not verdict["base"])
    c["valid_strict"] = int(verdict["gold"] and not verdict["base"])
    c["valid_validated"] = int(valid_v)
    c["kept_tests"] = len(ok_tests)
    c["req_tests"] = len(req)
    c["kept_disc"] = len([t for t in disc if t in ok_tests])
    c["n_disc"] = len(disc)
    # runs that touched the real checkout (must be zero: the harness forbids it and logs it)
    c["leak_runs"] = sum(1 for x in runs.values() if (x.get("hits") or {}).get("leak"))
    # runs stopped by the timeout or the storm guard before every required test had an outcome
    # (gold, base and candidates)
    c["stopped_runs"] = sum(1 for x in runs.values() if stopped(x, req))
    c["n_runs"] = len(runs)
    # every graded run, not only candidates: the reconstruction's gold and base runs too (the real
    # gold passes every required test by construction; the real base fails one)
    real_status = {"gold": task["real_gold"]["status"], "base": task["real_base"]["status"]}
    real_status.update({h: x["status"] for h, x in task.get("real_runs", {}).items()})
    # a candidate whose real run was stopped or read the real checkout, or whose real runs made again
    # did not mostly give the verdict of the one graded, has no real verdict: no measure grades it
    no_truth = {cand["hash"] for cand in task["candidates"] if not has_truth(task, cand)}
    for lab in ("gold", "base"):
        # a stopped run gives the abstaining grader no verdict, so none that could be silently wrong
        quiet = not signal(runs[lab].get("hits"), SIGNAL_MAIN) and not stopped(runs[lab], req)
        if verdict[lab] != all(real_status[lab].get(t) == "PASSED" for t in req):
            c[f"{lab}_wrong"] += 1
            c[f"{lab}_wrong_silent"] += int(quiet)
    # per test: an outcome that differs from the real run's, in a run that logged no signal. A
    # verdict can agree while tests disagree (a candidate failing for another reason), and a test
    # flip is what a per-test reward (or a training signal built from test names) would inherit.
    # A stopped run's tests have no outcome: each counts as not passed, never as a silent flip. Nor
    # are the flips of a run whose verdict proved a draw: counted apart.
    for h, x in runs.items():
        rs = real_status.get(h)
        if rs is None or h in no_truth:
            continue
        quiet = not signal(x.get("hits"), SIGNAL_MAIN) and not stopped(x, req)
        for t in req:
            flip = (status[h].get(t) == "PASSED") != (rs.get(t) == "PASSED")
            c["tests_compared"] += 1
            c["test_flips"] += int(flip)
            if quiet:
                c["tests_unsignalled"] += 1
                c["test_flips_" + why.get(h, "silent")] += int(flip)
    # a patch two source traces both wrote is "own" for each of them
    own: dict[str, set[str]] = defaultdict(set)
    for k, src in task.get("sources", {}).items():
        own[src["hash"]].add(k)
    for cand in task["candidates"]:
        h = cand["hash"]
        if h not in runs or h in no_truth:
            continue
        real = cand["real"]
        st = status[h]
        v_strict = all(st.get(t) == "PASSED" for t in req)
        pos = "P" if real else "N"
        c[f"refused_{pos}"] += int(refused(runs[h]))
        c[f"strict_{pos}"] += 1
        c[f"strict_{'TP' if real and v_strict else 'FN' if real else 'FP' if v_strict else 'TN'}"] += 1
        if valid_v:
            v_val = all(st.get(t) == "PASSED" for t in ok_tests)
            c[f"val_{pos}"] += 1
            c[f"val_{'TP' if real and v_val else 'FN' if real else 'FP' if v_val else 'TN'}"] += 1
        # on-path: the patch written by the very trace the reconstruction came from
        tag = "own" if reg.get("_source") in own.get(h, ()) else "other"
        c[f"{tag}_{pos}"] += 1
        c[f"{tag}_{'FN' if real and not v_strict else 'FP' if (not real and v_strict) else 'ok'}"] += 1
        if real and not v_strict:
            cause = ["patchfail"] if refused(runs[h]) else [runs[h]["rc"]] if stopped(runs[h], req) else []
            for tg in cause or runs[h].get("tags", []) or ["none"]:
                c[f"fn_tag_{tg}"] += 1
        # abstaining grader: when the run touched anything the reconstruction does not know
        # (a gap, a stub module, a missing module of a package it has), return no reward
        # The core signal is executing a filled gap or importing a stub module: the run provably
        # reached code the reconstruction does not have. A failed import of a module that is
        # absent from the reconstruction ("nomodule") is also logged, but real repositories
        # fail such imports too (optional dependencies), so it is reported separately.
        hits = runs[h].get("hits") or {}
        # tiers defined in ghostrepo.runner: core (gap, stub); main, the grader's signal (+ names
        # a partial module lacks, names defined nowhere that a failing run looked up, reads of
        # data known only in part); any (+ failed imports under known packages, missing files)
        sig_core = signal(hits, SIGNAL_CORE)
        sig = signal(hits, SIGNAL_MAIN)
        sig_any = signal(hits, SIGNAL_ANY)
        if not v_strict:
            kind = "FR" if real else "TR"
            c[f"rej_sigany_{kind}"] += int(sig_any)
            c[f"rej_sigcore_{kind}"] += int(sig_core)
        # a run stopped by the timeout or the storm guard before every required test had an
        # outcome has none to give, whatever it logged: no verdict under either tier, counted apart
        # from the abstentions
        cut = stopped(runs[h], req)
        if cut:
            c[f"stop_{pos}"] += 1
        elif sig:
            c[f"abst_skip_{pos}"] += 1
        else:
            c[f"abst_{pos}"] += 1
            c[f"abst_{outcome(h, real, v_strict)}"] += 1
        # the same grader abstaining on every logged signal (any tier): it also abstains where a
        # module or file nobody disclosed was missing, which A2 assumes does not exist
        if not cut and sig_any:
            c[f"absany_skip_{pos}"] += 1
        elif not cut:
            c[f"absany_{pos}"] += 1
            c[f"absany_{outcome(h, real, v_strict)}"] += 1
        if not v_strict:  # triage: does the signal separate environment faults from wrong patches?
            kind = "FR" if real else "TR"
            c[f"rej_{kind}"] += 1
            c[f"rej_sig_{kind}"] += int(sig)
    return c


def merge_extra(tasks: list[dict], extra_dirs: list[str]) -> int:
    """Add regimes graded by other scripts (same candidates, same REQ) to the audited tasks."""
    by_id = {t["instance_id"]: t for t in tasks if t.get("stage") == "done"}
    n = 0
    for d in extra_dirs:
        for e in load(d):
            t = by_id.get(e.get("instance_id"))
            if t is None or {c["hash"] for c in e["candidates"]} != {c["hash"] for c in t["candidates"]}:
                continue
            if e.get("REQ_F2P") != t.get("REQ_F2P") or e.get("REQ_P2P") != t.get("REQ_P2P"):
                continue
            t["regimes"].update(e["regimes"])
            n += 1
    return n


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("res_path")
    ap.add_argument("--fig")
    ap.add_argument("--extra", nargs="*", default=[])
    a = ap.parse_args()
    out_dir, res_path, fig_dir = a.out_dir, a.res_path, a.fig
    tasks = load(out_dir)
    n_merged = merge_extra(tasks, a.extra)
    stages = Counter(t.get("stage") for t in tasks)
    done = [t for t in tasks if t.get("stage") == "done"]
    errors = [t["instance_id"] for t in tasks if t.get("error")]
    summary: dict = {
        "n_tasks_attempted": len(tasks),
        "stages": dict(stages),
        "n_errors": len(errors),
        "n_valid_real": sum(1 for t in tasks if t.get("valid")),
        "n_done": len(done),
        "n_repos": len({t["repo"] for t in done}),
        "n_extra_merged": n_merged,
        "task_interpreters": interpreters(done),
    }
    warn_mixed_interpreters(summary["task_interpreters"], "the graded tasks")
    cands = [c for t in done for c in with_truth(t)]
    summary["n_candidates"] = len(cands)
    # drawn, but the real checkout could not take the patch: no ground truth, graded nowhere
    summary["n_candidates_not_applied"] = sum(len(t.get("not_applied", ())) for t in done)
    # drawn, but the real run was stopped by the timeout or the storm guard before every required
    # test had an outcome: no ground truth either
    summary["n_candidates_real_stopped"] = sum(1 for t in done for c in t["candidates"] if real_stopped(t, c))
    # drawn, but the real run read the real checkout while it ran in a copy of it: no ground truth
    # either (one whose real run was also stopped is counted above)
    summary["n_candidates_real_leak"] = sum(1 for t in done for c in t["candidates"]
                                            if real_leaked(c) and not real_stopped(t, c))
    again = rechecked(done)
    if again:
        # drawn, but their real runs made again did not mostly give the verdict of the one graded: no
        # ground truth either (results written before dyn_run made them again have no such count)
        # (one whose real run was also stopped or read the real checkout is counted above)
        summary["n_candidates_real_unsettled"] = sum(
            1 for t in done for c in t["candidates"]
            if not real_stopped(t, c) and not real_leaked(c) and real_unsettled(t, c))
    # of all candidates drawn, those whose record holds no rc of their real run: graded
    summary["n_candidates_rc_unrecorded"] = rc_unrecorded(done)
    summary["n_candidates_real_pass"] = sum(c["real"] for c in cands)
    summary["real_vs_nebius_agreement"] = sum(c["real"] == c["nebius"] for c in cands) / max(1, len(cands))
    # dyn_run's nebius_agreement, over the candidates with a real verdict
    summary["tasks_full_agreement"] = sum(
        1 for t in done if sum(c["real"] == c["nebius"] for c in with_truth(t)) / max(1, len(with_truth(t))) == 1.0)

    regs: dict[str, dict] = {}
    # per regime, the tasks left out for a degenerate footprint, also of a regime left with no task
    # to grade (which has no entry in "regimes"), and, in results that record whether footprints saw
    # native reads, those left out for a footprint that could not
    summary["excluded_degenerate_footprint"] = excluded = {}
    blind = atime_recorded(done)
    if blind:
        summary["excluded_atime_footprint"] = {}
    for name in REGIME_ORDER:
        per = []
        n_out: Counter = Counter()
        for t in done:
            reg = t["regimes"].get(name)
            if reg is None:
                continue
            # a degenerate footprint, or one blind to native reads (left_out), says nothing reliable
            # about what the tests need: leave those tasks out of the regimes built from it (and
            # count them)
            why = left_out(name, t)
            if why:
                n_out[why] += 1
                continue
            if name.startswith("trace_") and not name.endswith("_files"):
                reg = dict(reg, _source=name.split("_")[1])
            elif name == "llm_fill_f0":
                reg = dict(reg, _source="f0")
            elif name == "control_full":
                reg = dict(reg, _complete=True)
            per.append((t, reg, grade(t, reg, name)))
        n_degenerate = n_out["degenerate"]
        if n_degenerate:
            excluded[name] = n_degenerate
        if n_out["atime"]:
            summary["excluded_atime_footprint"][name] = n_out["atime"]
        if not per:
            continue
        r: dict = {"n_tasks": len(per), "n_excluded_degenerate_footprint": n_degenerate}
        if blind:
            r["n_excluded_atime_footprint"] = n_out["atime"]
        fr = [reg["disclosure"]["frac_bytes"] for _, reg, _ in per]
        r["disclosure_median"] = float(np.median(fr))
        r["disclosure_mean"] = float(np.mean(fr))
        # the same share of the repository's Python source only (data files and docs excluded)
        fp = [reg["disclosure"].get("frac_py_bytes", reg["disclosure"]["frac_bytes"]) for _, reg, _ in per]
        r["disclosure_py_median"] = float(np.median(fp))
        r["disclosure_py_mean"] = float(np.mean(fp))
        fb = [reg.get("build", {}).get("facts_bytes", 0) for _, reg, _ in per]
        if any(fb):
            r["facts_bytes_median"] = float(np.median(fb))
            r["facts_files_median"] = float(np.median([reg["build"].get("facts_files", 0) for _, reg, _ in per]))
        r["disclosure_files_median"] = float(np.median([reg["disclosure"]["files"] for _, reg, _ in per]))
        for key in ("gold_pass_strict", "base_fail_strict", "valid_strict", "valid_validated"):
            r[key] = sum(c[key] for _, _, c in per) / len(per)
        r["kept_test_frac"] = sum(c["kept_tests"] for _, _, c in per) / max(1, sum(c["req_tests"] for _, _, c in per))
        r["leak_runs"] = sum(c["leak_runs"] for _, _, c in per)
        r["stopped_runs"] = sum(c["stopped_runs"] for _, _, c in per)
        r["n_runs"] = sum(c["n_runs"] for _, _, c in per)
        # candidate patches the reconstruction refused (patchfail): rejected by the strict and the
        # validated graders, no verdict from the abstaining one
        r["n_refused"] = sum(c["refused_P"] + c["refused_N"] for _, _, c in per)
        # candidate runs stopped by the timeout or the storm guard: the same
        r["n_stopped"] = sum(c["stop_P"] + c["stop_N"] for _, _, c in per)
        # strict policy, all tasks
        r["strict_FR"] = boot_ci([(c["strict_FN"], c["strict_P"]) for _, _, c in per])
        r["strict_FA"] = boot_ci([(c["strict_FP"], c["strict_N"]) for _, _, c in per])
        r["strict_acc"] = boot_ci([(c["strict_TP"] + c["strict_TN"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        # strict policy, only environments that pass the usual validation
        vs = [c for _, _, c in per if c["valid_strict"]]
        r["strict_valid_envs"] = len(vs)
        r["strict_FR_on_valid_envs"] = boot_ci([(c["strict_FN"], c["strict_P"]) for c in vs])
        r["strict_FA_on_valid_envs"] = boot_ci([(c["strict_FP"], c["strict_N"]) for c in vs])
        # validated policy (tests filtered by the reconstruction's own gold run)
        vv = [c for _, _, c in per if c["valid_validated"]]
        r["validated_envs"] = len(vv)
        r["validated_FR"] = boot_ci([(c["val_FN"], c["val_P"]) for c in vv])
        r["validated_FA"] = boot_ci([(c["val_FP"], c["val_N"]) for c in vv])
        r["validated_tasks_with_FA"] = sum(1 for c in vv if c["val_FP"] > 0)
        # abstaining grader
        r["abstain_coverage_pos"] = boot_ci([(c["abst_P"], c["abst_P"] + c["abst_skip_P"] + c["stop_P"]) for _, _, c in per])
        r["abstain_coverage_neg"] = boot_ci([(c["abst_N"], c["abst_N"] + c["abst_skip_N"] + c["stop_N"]) for _, _, c in per])
        r["abstain_FR"] = boot_ci([(c["abst_FN"], c["abst_P"]) for _, _, c in per])
        r["abstain_FA"] = boot_ci([(c["abst_FP"], c["abst_N"]) for _, _, c in per])
        r["abstain_coverage"] = boot_ci([(c["abst_P"] + c["abst_N"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        r.update(selection_effect([c for _, _, c in per]))
        r["n_graded"] = sum(c["strict_P"] + c["strict_N"] for _, _, c in per)
        # of the graded candidate runs: those the abstaining grader answers, those that finished and
        # logged a main-tier signal, and those stopped (n_stopped)
        r["n_answered"] = sum(c["abst_P"] + c["abst_N"] for _, _, c in per)
        r["n_abstained"] = sum(c["abst_skip_P"] + c["abst_skip_N"] for _, _, c in per)
        r["n_silent_FR"] = sum(c["abst_FN"] for _, _, c in per)  # wrong verdicts with no signal
        r["n_silent_FA"] = sum(c["abst_FP"] for _, _, c in per)
        # silent errors per verdict, with the task-clustered interval of every rate here (the
        # verdicts of a task are not independent trials: they share its code and reconstruction),
        # and the share of tasks with any (exact, each task one trial)
        r["silent_rate"] = boot_ci([(c["abst_FN"] + c["abst_FP"], c["abst_P"] + c["abst_N"]) for _, _, c in per])
        r["silent_task_rate"] = exact_ci(sum(1 for _, _, c in per if c["abst_FN"] + c["abst_FP"]),
                                         sum(1 for _, _, c in per if c["abst_P"] + c["abst_N"]))
        r["abstain_any_coverage"] = boot_ci([(c["absany_P"] + c["absany_N"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        r["n_answered_any"] = sum(c["absany_P"] + c["absany_N"] for _, _, c in per)
        r["n_silent_any"] = sum(c["absany_FN"] + c["absany_FP"] for _, _, c in per)
        r["silent_rate_any"] = boot_ci([(c["absany_FN"] + c["absany_FP"], c["absany_P"] + c["absany_N"]) for _, _, c in per])
        for lab in ("gold", "base"):
            r[f"n_{lab}_wrong"] = sum(c[f"{lab}_wrong"] for _, _, c in per)
            r[f"n_{lab}_wrong_silent"] = sum(c[f"{lab}_wrong_silent"] for _, _, c in per)
        r["n_tests_compared"] = sum(c["tests_compared"] for _, _, c in per)
        r["test_flip_rate"] = boot_ci([(c["test_flips"], c["tests_compared"]) for _, _, c in per])
        r["n_tests_unsignalled"] = sum(c["tests_unsignalled"] for _, _, c in per)
        r["n_test_flips_silent"] = sum(c["test_flips_silent"] for _, _, c in per)
        r["test_flip_silent_rate"] = boot_ci([(c["test_flips_silent"], c["tests_unsignalled"]) for _, _, c in per])
        if again:
            # quiet disagreements that proved draws when dyn_run made both runs again (excused), in none
            # of the silent counts above: nondeterministic ground truth where the real verdict varied,
            # a draw of the reconstruction where only its own did
            for kind, key in (("nondet", "nondeterministic"), ("draw", "reconstruction_draw")):
                r[f"n_{key}_FR"] = sum(c[f"abst_{kind}_FN"] for _, _, c in per)
                r[f"n_{key}_FA"] = sum(c[f"abst_{kind}_FP"] for _, _, c in per)
                r[f"n_{key}_any"] = sum(c[f"absany_{kind}_FN"] + c[f"absany_{kind}_FP"] for _, _, c in per)
                r[f"n_test_flips_{kind}"] = sum(c[f"test_flips_{kind}"] for _, _, c in per)
        r["n_strict_FR"] = sum(c["strict_FN"] for _, _, c in per)
        r["n_strict_FA"] = sum(c["strict_FP"] for _, _, c in per)
        r["triage_recall"] = boot_ci([(c["rej_sig_FR"], c["rej_FR"]) for _, _, c in per])
        r["triage_false_alarm"] = boot_ci([(c["rej_sig_TR"], c["rej_TR"]) for _, _, c in per])
        r["triage_recall_any"] = boot_ci([(c["rej_sigany_FR"], c["rej_FR"]) for _, _, c in per])
        r["triage_recall_core"] = boot_ci([(c["rej_sigcore_FR"], c["rej_FR"]) for _, _, c in per])
        r["triage_false_alarm_core"] = boot_ci([(c["rej_sigcore_TR"], c["rej_TR"]) for _, _, c in per])
        r["triage_false_alarm_any"] = boot_ci([(c["rej_sigany_TR"], c["rej_TR"]) for _, _, c in per])
        r["n_false_rejects"] = sum(c["rej_FR"] for _, _, c in per)
        r["n_true_rejects"] = sum(c["rej_TR"] for _, _, c in per)
        # on-path vs off-path
        if name.startswith("trace_") and not name.endswith("_files"):
            r["own_patch_FR"] = boot_ci([(c["own_FN"], c["own_P"]) for _, _, c in per])
            r["own_patch_FA"] = boot_ci([(c["own_FP"], c["own_N"]) for _, _, c in per])
            r["other_patch_FR"] = boot_ci([(c["other_FN"], c["other_P"]) for _, _, c in per])
            r["other_patch_FA"] = boot_ci([(c["other_FP"], c["other_N"]) for _, _, c in per])
        tags = Counter()
        for _, _, c in per:
            for k, v in c.items():
                if k.startswith("fn_tag_"):
                    tags[k[7:]] += v
        r["false_reject_causes"] = dict(tags.most_common())
        regs[name] = r
    summary["regimes"] = regs
    summary["errors"] = errors[:20]
    with open(res_path, "w") as fh:
        json.dump(summary, fh, indent=1)

    def fmt(x):
        return f"{x[0]:.3f} [{x[1]:.3f},{x[2]:.3f}]" if isinstance(x, (list, tuple)) else f"{x:.3f}"

    print(json.dumps({k: v for k, v in summary.items() if k != "regimes"}, indent=1))
    hdr = f"{'regime':18s} {'n':>4s} {'disc':>6s} {'goldOK':>6s} {'validS':>6s} {'validV':>6s} {'keptT':>6s}  {'strict FR':>22s}  {'strict FA':>22s}  {'FR|validS':>22s}  {'val FR':>22s}  {'val FA':>22s}"
    print(hdr)
    for name, r in regs.items():
        print(f"{name:18s} {r['n_tasks']:4d} {r['disclosure_median']:6.3f} {r['gold_pass_strict']:6.2f} {r['valid_strict']:6.2f} "
              f"{r['valid_validated']:6.2f} {r['kept_test_frac']:6.2f}  {fmt(r['strict_FR']):>22s}  {fmt(r['strict_FA']):>22s}  "
              f"{fmt(r['strict_FR_on_valid_envs']):>22s}  {fmt(r['validated_FR']):>22s}  {fmt(r['validated_FA']):>22s}")
    print(f"{'regime':18s} {'cov+':>18s} {'cov-':>18s} {'abstain FR':>22s} {'abstain FA':>22s} {'triage recall':>22s} {'false alarm':>22s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['abstain_coverage_pos']):>18s} {fmt(r['abstain_coverage_neg']):>18s} {fmt(r['abstain_FR']):>22s} "
              f"{fmt(r['abstain_FA']):>22s} {fmt(r['triage_recall']):>22s} {fmt(r['triage_false_alarm']):>22s}")
    print(f"{'regime':18s} {'recall core':>22s} {'f.alarm core':>22s} {'recall +undef':>22s} {'f.alarm +undef':>22s} {'recall any':>22s} {'f.alarm any':>22s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['triage_recall_core']):>22s} {fmt(r['triage_false_alarm_core']):>22s} {fmt(r['triage_recall']):>22s} "
              f"{fmt(r['triage_false_alarm']):>22s} {fmt(r['triage_recall_any']):>22s} {fmt(r['triage_false_alarm_any']):>22s}")
    print(f"{'regime':18s} {'correct, all':>22s} {'correct, given':>22s} {'shift':>24s} {'cov- / cov+':>22s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['real_pass_rate']):>22s} {fmt(r['answered_pass_rate']):>22s} "
              f"{fmt(r['answered_pass_shift']):>24s} {fmt(r['coverage_ratio_neg_to_pos']):>22s}")
    print(f"{'regime':18s} {'coverage (main)':>22s} {'silent (main)':>14s} {'coverage (any)':>22s} {'silent (any)':>14s} "
          f"{'stopped':>7s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['abstain_coverage']):>22s} {r['n_silent_FR'] + r['n_silent_FA']:>6d}/{r['n_answered']:<7d} "
              f"{fmt(r['abstain_any_coverage']):>22s} {r['n_silent_any']:>6d}/{r['n_answered_any']:<7d} {r['n_stopped']:>7d}")
    for name, r in regs.items():
        if "own_patch_FR" in r:
            print(f"{name}: own-patch FR {fmt(r['own_patch_FR'])} FA {fmt(r['own_patch_FA'])} | other FR {fmt(r['other_patch_FR'])} FA {fmt(r['other_patch_FA'])}")
    for name, r in regs.items():
        print(name, "FR causes:", r["false_reject_causes"])
    print(f"{'regime':18s} {'n':>4s} {'excl':>4s} {'disc.py':>8s} {'facts B':>8s} {'silent/verdicts':>16s} {'silent rate':>24s} "
          f"{'tasks w/ silent':>24s} {'gold!':>6s} {'base!':>6s} {'silent test flips':>18s} {'per test':>24s}")
    for name, r in regs.items():
        print(f"{name:18s} {r['n_tasks']:4d} {r['n_excluded_degenerate_footprint']:4d} {r['disclosure_py_median']:8.4f} "
              f"{r.get('facts_bytes_median', 0):8.0f} {r['n_silent_FR'] + r['n_silent_FA']:>7d}/{r['n_answered']:<8d} {fmt(r['silent_rate']):>24s} "
              f"{fmt(r['silent_task_rate']):>24s} {r['n_gold_wrong_silent']:>3d}/{r['n_gold_wrong']:<2d} {r['n_base_wrong_silent']:>3d}/{r['n_base_wrong']:<2d} "
              f"{r['n_test_flips_silent']:>8d}/{r['n_tests_unsignalled']:<9d} {fmt(r['test_flip_silent_rate']):>24s}")
    if again:
        # the quiet disagreements excused as draws, next to the silent errors above, and the candidates
        # left out for a real verdict that proved unsettled
        print("draws of the reconstruction (quiet disagreements whose reconstruction verdict alone varied when made "
              "again, mostly giving the real one; not silent errors), FR/FA:",
              {name: f"{r['n_reconstruction_draw_FR']}/{r['n_reconstruction_draw_FA']}" for name, r in regs.items()})
        print("nondeterministic ground truth (quiet disagreements whose real verdict varied when made again, both "
              "sides mostly giving the same; not silent errors), FR/FA:",
              {name: f"{r['n_nondeterministic_FR']}/{r['n_nondeterministic_FA']}" for name, r in regs.items()})
        print("left out (real runs made again did not mostly give the verdict of the one graded):",
              summary["n_candidates_real_unsettled"], "candidates")
    if blind:
        print("left out (a footprint that could not see native reads):", summary["excluded_atime_footprint"])

    if fig_dir and not regs:
        print("no figure: no regime has a task to grade", file=sys.stderr)
    elif fig_dir:
        os.makedirs(fig_dir, exist_ok=True)
        figure(regs, os.path.join(fig_dir, "reward_fidelity.png"))


FAMILY_COLOR = {"trace": "#257de0", "footprint": "#f47230", "files": "#00b894", "control": "#666666"}
FAMILY_LABEL = {"trace": "lines a trace witnessed", "footprint": "lines the tests execute",
                "files": "whole files", "control": "whole repository (control)"}


def family(name: str) -> str:
    if name == "control_full":
        return "control"
    if name.endswith("_files"):
        return "files"
    if name.startswith("fp_"):
        return "footprint"
    return "trace"


def figure(regs: dict, path: str) -> None:
    """One row per regime (sorted by how much of the repository it discloses), one panel per
    measure: disclosure, strict false rejects, abstaining-grader coverage, silent errors."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    ink, ink2, grid, base = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    names = sorted(regs, key=lambda n: (n == "control_full", regs[n]["disclosure_py_median"]))
    names = names[::-1]  # most disclosed at the top
    y = np.arange(len(names))
    fig, axes = plt.subplots(1, 4, figsize=(12.5, 0.36 * len(names) + 1.9), sharey=True,
                             gridspec_kw={"width_ratios": [1.15, 1.15, 1.15, 0.75], "wspace": 0.08})

    def style(ax, title):
        ax.set_title(title, fontsize=9, color=ink, loc="left")
        ax.grid(axis="x", color=grid, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(base)
        ax.tick_params(colors=ink2, labelsize=8, length=0)

    def dots(ax, key, scale=100.0):
        for yi, n in zip(y, names):
            est, lo, hi = regs[n][key]
            if est != est:
                continue
            c = FAMILY_COLOR[family(n)]
            ax.plot([lo * scale, hi * scale], [yi, yi], color=c, linewidth=1.4, alpha=0.55, solid_capstyle="round")
            ax.plot([est * scale], [yi], "o", color=c, markersize=6.5, markeredgecolor="white", markeredgewidth=1.2)

    ax = axes[0]
    for yi, n in zip(y, names):
        ax.plot([regs[n]["disclosure_py_median"] * 100], [yi], "o", color=FAMILY_COLOR[family(n)], markersize=6.5,
                markeredgecolor="white", markeredgewidth=1.2)
    ax.set_xscale("log")
    ax.set_xlim(2, 150)
    ax.set_xticks([3, 10, 30, 100])
    ax.set_xticklabels(["3%", "10%", "30%", "100%"])
    ax.minorticks_off()
    style(ax, "Python source disclosed\n(median share of bytes)")
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=8, color=ink)

    dots(axes[1], "strict_FR")
    axes[1].set_xlim(-3, 103)
    style(axes[1], "correct patches rejected\n(strict grader, 95% CI)")
    dots(axes[2], "abstain_coverage")
    axes[2].set_xlim(-3, 103)
    style(axes[2], "candidates given a verdict\n(abstaining grader)")
    for a in axes[1:3]:
        a.set_xticks([0, 25, 50, 75, 100])
        a.set_xticklabels(["0", "25", "50", "75", "100%"])

    ax = axes[3]
    for yi, n in zip(y, names):
        r = regs[n]
        silent = r["n_silent_FR"] + r["n_silent_FA"]
        given = r["n_answered"]
        ax.text(0.02, yi, f"{silent:,}", va="center", ha="left", fontsize=8.5, color=ink,
                fontweight="bold" if silent else "normal")
        ax.text(0.30, yi, f"of {given:,} verdicts", va="center", ha="left", fontsize=7.5, color=ink2)
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    style(ax, "silent errors\n(wrong verdict, no signal)")
    ax.grid(False)
    ax.spines["bottom"].set_visible(False)

    handles = [Line2D([], [], marker="o", linestyle="", color=FAMILY_COLOR[f], markersize=7, label=FAMILY_LABEL[f])
               for f in ("trace", "footprint", "files", "control") if any(family(n) == f for n in names)]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.01, 1.0), ncol=len(handles), frameon=False,
               fontsize=8, labelcolor=ink, handletextpad=0.3, columnspacing=1.4)
    fig.subplots_adjust(left=0.13, right=0.99, top=1 - 0.95 / (0.36 * len(names) + 1.9), bottom=0.6 / (0.36 * len(names) + 1.9))
    fig.savefig(path, dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
