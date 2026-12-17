"""The held-out run's primary measures, as fixed in results/heldout_protocol.md before the run.

Computed from a dyn_run.py output directory with the audit's own grading code
(scripts/analyze_dyn.py: same regimes, same exclusions, same signal tiers):

1. silent errors of the abstaining grader, pooled over every reconstruction regime (all regimes
   but the full-repository control), and in fp_both_funcs;
2. the abstaining grader's coverage in fp_both_funcs and in trace_f0;
3. the strict grader's false-reject rate in trace_f0;
4. wrong patches accepted by the validated pipeline in trace_f0.

A silent error is a verdict that differs from the real repository's in a run that logged no
main-tier signal. A patch the reconstruction cannot take (patchfail) is rejected by the strict and
validated graders and gets no verdict from the abstaining one; so is a patch whose run was stopped
by the timeout or the storm guard before every required test had an outcome. A candidate whose run
in the real checkout was stopped that way has no real verdict, so no measure grades it, nor one whose
real run read the real checkout while it ran in a copy of it (dyn_run's ``real_leak``). Every rate
carries the audit's task-clustered interval (analyze_dyn.boot_ci): the smallest interval that holds
both the percentile bootstrap over tasks and the exact interval with each task as one trial. The
verdicts of a task are not independent trials, and the pooled measure counts each candidate once
per regime, so a task counts with all its regimes. The share of tasks with any silent error carries
the exact interval, each task one trial; it is out of the tasks given at least one verdict, which the
report prints with it, as it prints how many of a regime's graded tasks have a verdict (a task with
none adds nothing to a silent-error rate or its interval). A task with a degenerate footprint (dyn_run's
footprint_degenerate) is left out of the regimes built from that footprint, as analyze_dyn leaves it
out, and counted; so, in results that record it, is one whose footprint could not see what C code or
another program read (footprint_atime False). In results of a dyn_run that made quiet disagreements
again (its rechecks), a wrong verdict that most runs of the reconstruction did not give, while most of
them gave the verdict most real runs gave, is a draw: a verdict, but no silent error, counted apart as
nondeterministic ground truth if the real verdict varied too, or as a draw of the reconstruction if
only its own did (and no run of it made again logged a main-tier record), each printed next to the
silent errors; and a candidate whose real runs did not mostly give the verdict of the one graded has
no real verdict, like one whose real run was stopped (analyze_dyn.excused, analyze_dyn.real_unsettled).

Before the measures it accounts for every task: those of the task list (``--tasks``) with no result
in OUT_DIR (not run, still running, or lost) or with the record of a task process that died before
the task finished (stage ``worker_died``: no result, and the same dyn_run command runs the task
again), and results of tasks the list does not hold; every task attempted, graded, left out as the
protocol allows (did not install, did not reproduce, a real base or gold run the harness stopped:
dyn_run's ``real_stopped``, or one that read the real checkout: its ``real_leak``, listed only when
there is one), not finished (``worker_died``), or not covered by the protocol (a
harness error, a test patch the real checkout could not take); the candidates without a real
verdict, and those whose record holds no rc
of their real run (whether it was stopped is then unknown, and they are graded); and the runs it does
not grade as such: regimes left out of a task (a degenerate footprint), runs that touched the real
checkout (each logs a leak, a main-tier record, so the abstaining grader gives it no verdict; listed
by task, regime and run) and candidate runs stopped by the timeout or the storm guard. Given a task
list, it grades only the tasks the list holds: a result of a task it does not hold is listed and
left out of every count and measure. Several OUT_DIRs (for example the
development set and the held-out set) are reported side by side, with the interpreters their tasks
ran on (a warning when they differ).

Usage: python scripts/heldout_report.py OUT_DIR [OUT_DIR ...] [--tasks LIST [LIST ...]] [--json PATH]

``--tasks``: one task list per OUT_DIR, in order (``-`` for none): a JSON list of instance ids, or
of records with an ``instance_id``, as ``dyn_extract.py --ids`` reads (results/heldout_tasks.json),
or a tasks directory, whose ``order.json`` lists its tasks. Only the listed tasks are graded.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_dyn as A  # noqa: E402

PRIMARY = ("fp_both_funcs", "trace_f0")


def degenerate(done: list[dict]) -> dict[str, int]:
    """Per regime, the tasks left out because a footprint it is built from is degenerate (dyn_run's
    footprint_degenerate: the traced run was stopped or killed, or lost a required test's status,
    or read the real checkout, or its tests ran with nothing traced), as analyze_dyn.main counts
    them."""
    out: dict[str, int] = {}
    for name in A.REGIME_ORDER:
        n = sum(1 for t in done if name in t["regimes"]
                and A.fp_footprints(name) & set(t.get("footprint_degenerate") or []))
        if n:
            out[name] = n
    return out


def blind(done: list[dict]) -> dict[str, int]:
    """Per regime, the tasks left out because a footprint it is built from could not see what C code
    or another program read (dyn_run's footprint_atime False), as analyze_dyn.main counts them."""
    out: dict[str, int] = {}
    for name in A.REGIME_ORDER:
        n = sum(1 for t in done if name in t["regimes"] and A.left_out(name, t) == "atime")
        if n:
            out[name] = n
    return out


def graded(done: list[dict]) -> dict[str, list]:
    """Per regime, the (task, regime, counts) triples analyze_dyn.main grades, with its exclusions
    (``degenerate`` counts those of degenerate footprints, ``blind`` those of footprints that could
    not see native reads)."""
    out: dict[str, list] = {}
    for name in A.REGIME_ORDER:
        per = []
        for t in done:
            reg = t["regimes"].get(name)
            if reg is None or A.left_out(name, t):
                continue
            if name.startswith("trace_") and not name.endswith("_files"):
                reg = dict(reg, _source=name.split("_")[1])
            elif name == "control_full":
                reg = dict(reg, _complete=True)
            per.append((t, reg, A.grade(t, reg, name)))
        if per:
            out[name] = per
    return out


def left_out(done: list[dict], why: str = "degenerate") -> list[list[str]]:
    """The (task, regime) pairs analyze_dyn leaves out for ``why`` (``analyze_dyn.left_out``): regimes
    built from a degenerate footprint, or ("atime") from one that could not see native reads."""
    return [[t["instance_id"], name] for t in done for name in A.REGIME_ORDER
            if name in t["regimes"] and A.left_out(name, t) == why]


def leak_runs(done: list[dict]) -> dict[str, int]:
    """Per regime, the runs that touched the real checkout (gold, base and candidates; any regime)."""
    n: Counter = Counter()
    for t in done:
        for name, reg in t["regimes"].items():
            n[name] += sum(1 for x in reg.get("runs", {}).values() if (x.get("hits") or {}).get("leak"))
    return {k: v for k, v in sorted(n.items()) if v}


def leak_list(done: list[dict]) -> list[list[str]]:
    """Each run that touched the real checkout, as [task, regime, run]: the run is ``gold``, ``base``
    or a candidate's patch hash."""
    return [[t["instance_id"], name, label] for t in done for name, reg in t["regimes"].items()
            for label, x in reg.get("runs", {}).items() if (x.get("hits") or {}).get("leak")]


# the stage dyn_run records for a task whose process died before the task finished: not a result
# (dyn_run.finished), and the same command runs the task again
WORKER_DIED = "worker_died"


def outcomes(tasks: list[dict]) -> dict[str, list[str]]:
    """Every task attempted, by what became of it. The protocol leaves out a task that did not
    install, one whose environment does not reproduce it, one whose real base or gold run the
    harness stopped (dyn_run's ``real_stopped``: such a run gives no verdict, whatever its tests
    showed before the stop), and one whose real base or gold run read the real checkout while it ran
    in a copy of it (dyn_run's ``real_leak``: what it ran or read there is not the tree under test,
    so it gives no verdict either); a harness error, a test patch the real checkout could not take,
    or any other state is not among its exclusions. A task whose process died before it finished
    (``worker_died``, whose record also holds the error that ended it) has no result yet: the same
    command runs it again."""
    out: dict[str, list[str]] = {k: [] for k in ("done", "not_installed", "not_reproduced", "real_stopped",
                                                  "real_leak", WORKER_DIED, "errors", "test_patch_failed", "other")}
    for t in tasks:
        if t.get("stage") == "done":
            k = "done"
        elif t.get("stage") == WORKER_DIED:
            k = WORKER_DIED
        elif t.get("error"):
            k = "errors"
        elif t.get("install_ok") is False:
            k = "not_installed"
        elif t.get("stage") == "test_patch_failed":
            k = "test_patch_failed"
        elif t.get("real_stopped"):
            k = "real_stopped"
        elif t.get("real_leak"):
            k = "real_leak"
        elif t.get("valid") is False:
            k = "not_reproduced"
        else:
            k = "other"
        out[k].append(t["instance_id"])
    return {k: sorted(v) for k, v in out.items()}


def listed(path: str) -> list[str]:
    """The instance ids of a task list (see ``--tasks``)."""
    if os.path.isdir(path):
        path = os.path.join(path, "order.json")
    with open(path) as fh:
        return [d if isinstance(d, str) else d["instance_id"] for d in json.load(fh)]


def against_list(out_dir: str, tasks: list[dict], path: str) -> dict:
    """The tasks of the list at ``path`` that have no result (no OUT_DIR/<instance_id>.json), and
    those whose record is that of a task process that died before the task finished (``died``:
    stage ``worker_died``, which dyn_run does not take for a result and runs again), each in the
    list's order, and the results in OUT_DIR of tasks the list does not hold. dyn_run writes a
    task's result when the task ends, so a task with none was not run, is still running, or was
    lost."""
    ids = listed(path)
    died = {t["instance_id"] for t in tasks if t.get("stage") == WORKER_DIED}
    return {"path": path, "listed": len(ids),
            "no_result": [i for i in ids if not os.path.exists(os.path.join(out_dir, i + ".json"))],
            "died": [i for i in ids if i in died],
            "not_listed": sorted({t["instance_id"] for t in tasks} - set(ids))}


def stopped_runs(regs: dict[str, list]) -> dict[str, int]:
    """Per regime, the graded candidate runs stopped by the timeout or the storm guard before every
    required test had an outcome."""
    n = {name: sum(c["stop_P"] + c["stop_N"] for _, _, c in per) for name, per in regs.items()}
    return {k: v for k, v in n.items() if v}


def per_task(per: list, num, den) -> list[tuple[int, int]]:
    """(num, den) summed per task over ``per`` (one row per task and regime): a task resampled
    whole, with every regime it was graded in."""
    acc: dict[str, list[int]] = {}
    for t, _, c in per:
        a = acc.setdefault(t["instance_id"], [0, 0])
        a[0] += num(c)
        a[1] += den(c)
    return [(a[0], a[1]) for a in acc.values()]


def silent(per: list) -> dict:
    k = sum(c["abst_FN"] + c["abst_FP"] for _, _, c in per)
    n = sum(c["abst_P"] + c["abst_N"] for _, _, c in per)
    tasks = {t["instance_id"] for t, _, c in per if c["abst_FN"] + c["abst_FP"]}
    answered = {t["instance_id"] for t, _, c in per if c["abst_P"] + c["abst_N"]}
    pairs = per_task(per, lambda c: c["abst_FN"] + c["abst_FP"], lambda c: c["abst_P"] + c["abst_N"])
    out = {"silent": k, "verdicts": n, "rate": A.boot_ci(pairs), "silent_FR": sum(c["abst_FN"] for _, _, c in per),
           "silent_FA": sum(c["abst_FP"] for _, _, c in per), "tasks_with_silent": sorted(tasks),
           # the share of tasks with a silent error is out of the tasks given a verdict
           "task_rate": A.exact_ci(len(tasks), len(answered)), "tasks_answered": len(answered),
           # graded candidate runs stopped by the timeout or the storm guard: no verdict
           "stopped": sum(c["stop_P"] + c["stop_N"] for _, _, c in per)}
    if A.rechecked(t for t, _, _ in per):
        # wrong verdicts that proved draws when dyn_run made both runs again, verdicts given but no
        # silent errors: nondeterministic ground truth (the real verdict varied) and draws of the
        # reconstruction (only its own did)
        for kind, key in (("nondet", "nondeterministic"), ("draw", "reconstruction_draw")):
            out[f"{key}_FR"] = sum(c[f"abst_{kind}_FN"] for _, _, c in per)
            out[f"{key}_FA"] = sum(c[f"abst_{kind}_FP"] for _, _, c in per)
            out[key] = out[f"{key}_FR"] + out[f"{key}_FA"]
            out[f"tasks_with_{key}"] = sorted({t["instance_id"] for t, _, c in per
                                              if c[f"abst_{kind}_FN"] + c[f"abst_{kind}_FP"]})
    return out


def report(out_dir: str, task_list: str | None = None) -> dict:
    found = A.load(out_dir)
    # given a task list, only its tasks are graded; a result of another task is listed apart
    keep = set(listed(task_list)) if task_list else None
    tasks = found if keep is None else [t for t in found if t["instance_id"] in keep]
    done = [t for t in tasks if t.get("stage") == "done"]
    stages = Counter(t.get("stage") for t in tasks)
    regs = graded(done)
    recon = [x for name, per in regs.items() if name != "control_full" for x in per]
    r: dict = {
        "out_dir": out_dir,
        "task_list": against_list(out_dir, found, task_list) if task_list else None,
        "results_found": len(found),
        "tasks": {"attempted": len(tasks), "done": len(done), "stages": dict(stages),
                  **{k: v for k, v in outcomes(tasks).items() if k != "done"},
                  "candidates": sum(len(A.with_truth(t)) for t in done),
                  "candidates_real_pass": sum(c["real"] for t in done for c in A.with_truth(t)),
                  "interpreters": A.interpreters(done),
                  # drawn, but the real checkout could not take the patch: no ground truth, not graded
                  "candidates_not_applied": sum(len(t.get("not_applied", ())) for t in done),
                  # drawn, but the real run was stopped by the timeout or the storm guard before
                  # every required test had an outcome: the same
                  "candidates_real_stopped": [[t["instance_id"], c["hash"], c["rc"]] for t in done
                                              for c in t["candidates"] if A.real_stopped(t, c)],
                  # drawn, but the real run read the real checkout while it ran in a copy of it (with
                  # how many leak records): the same
                  "candidates_real_leak": [[t["instance_id"], c["hash"], c["real_leak"]] for t in done
                                           for c in t["candidates"] if A.real_leaked(c) and not A.real_stopped(t, c)],
                  # of all drawn, those whose record holds no rc of their real run: graded, since
                  # whether that run was stopped is not known
                  "candidates_drawn": sum(len(t["candidates"]) for t in done),
                  "candidates_rc_unrecorded": A.rc_unrecorded(done),
                  "candidates_rc_unrecorded_list": [[t["instance_id"], c["hash"]] for t in done
                                                    for c in t["candidates"] if "rc" not in c],
                  # per regime, the tasks whose regime was built from a degenerate footprint: left out
                  "excluded_degenerate_footprint": degenerate(done)},
        "excluded_degenerate": left_out(done),
        "leak_runs": leak_runs(done),
        "leak_list": leak_list(done),
        "stopped_runs": stopped_runs(regs),
        # 1. silent errors: every reconstruction regime pooled, then the primary footprint regime
        "silent_all_reconstructions": silent(recon),
        "silent_control_full": silent(regs.get("control_full", [])),
    }
    if A.rechecked(done):
        # drawn, but their real runs made again did not mostly give the verdict of the one graded: no
        # real verdict either, with every verdict of their real runs (results written before dyn_run
        # made them again have none; one whose real run was also stopped or read the real checkout is
        # listed above)
        r["tasks"]["candidates_real_unsettled"] = [[t["instance_id"], c["hash"], A.real_verdicts(t, c)]
                                                   for t in done for c in t["candidates"]
                                                   if not A.real_stopped(t, c) and not A.real_leaked(c)
                                                   and A.real_unsettled(t, c)]
    if A.atime_recorded(done):
        # per regime, the tasks whose regime was built from a footprint that could not see what C
        # code or another program read: left out too (results written before dyn_run recorded it
        # have none)
        r["tasks"]["excluded_atime_footprint"] = blind(done)
        r["excluded_atime"] = left_out(done, "atime")
    for name in PRIMARY:
        per = regs.get(name, [])
        g = {"n_tasks": len(per), "silent": silent(per),
             "n_excluded_degenerate_footprint": r["tasks"]["excluded_degenerate_footprint"].get(name, 0)}
        if "excluded_atime" in r:
            g["n_excluded_atime_footprint"] = r["tasks"]["excluded_atime_footprint"].get(name, 0)
        # 2. coverage: the share of candidate verdicts the abstaining grader gives
        g["coverage"] = A.boot_ci([(c["abst_P"] + c["abst_N"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        g["answered"] = sum(c["abst_P"] + c["abst_N"] for _, _, c in per)
        g["graded"] = sum(c["strict_P"] + c["strict_N"] for _, _, c in per)
        # 3. strict false rejects: real passing patches the reconstruction fails
        g["strict_FR"] = A.boot_ci([(c["strict_FN"], c["strict_P"]) for _, _, c in per])
        g["strict_FR_counts"] = [sum(c["strict_FN"] for _, _, c in per), sum(c["strict_P"] for _, _, c in per)]
        # 4. the validated pipeline: environments it keeps, wrong patches it accepts in them
        vv = [c for _, _, c in per if c["valid_validated"]]
        g["validated_envs"] = len(vv)
        g["validated_FA_counts"] = [sum(c["val_FP"] for c in vv), sum(c["val_N"] for c in vv)]
        g["validated_FA"] = A.boot_ci([(c["val_FP"], c["val_N"]) for c in vv])
        g["validated_tasks_with_FA"] = sum(1 for c in vv if c["val_FP"] > 0)
        # candidate patches the reconstruction refused, and candidate runs stopped: rejected under 3
        # and 4, no verdict under 1 and 2
        g["refused"] = sum(c["refused_P"] + c["refused_N"] for _, _, c in per)
        g["stopped"] = sum(c["stop_P"] + c["stop_N"] for _, _, c in per)
        r[name] = g
    return r


def fmt(x) -> str:
    return f"{x[0]:.4f} [{x[1]:.4f}, {x[2]:.4f}]"


def excused(s: dict) -> str:
    """The wrong verdicts ``silent`` did not count, for the line of its silent errors ("" if none)."""
    n = [f"{s[k]} {what}" for k, what in (("reconstruction_draw", "draws of the reconstruction"),
                                          ("nondeterministic", "nondeterministic")) if s.get(k)]
    return f" (and {', '.join(n)})" if n else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dirs", nargs="+")
    ap.add_argument("--tasks", nargs="+", metavar="LIST", help="one task list per OUT_DIR, in order ('-' for none)")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.tasks and len(a.tasks) != len(a.out_dirs):
        ap.error(f"--tasks: one task list per OUT_DIR ('-' for none), got {len(a.tasks)} for {len(a.out_dirs)}")
    lists = [None if x == "-" else x for x in a.tasks or ["-"] * len(a.out_dirs)]
    reps = [report(d, x) for d, x in zip(a.out_dirs, lists)]
    A.warn_mixed_interpreters(dict(sum((Counter(r["tasks"]["interpreters"]) for r in reps), Counter())),
                              "the graded tasks")
    for r in reps:
        tk = r["tasks"]
        print(f"== {r['out_dir']}")
        tl = r["task_list"]
        if tl is None:
            print("task list: none given (--tasks), so a task with no result goes unnoticed")
        else:
            print(f"task list {tl['path']}: {tl['listed']} tasks, "
                  f"{tl['listed'] - len(tl['no_result']) - len(tl['died'])} with a result")
            if tl["no_result"]:
                print(f"NO RESULT for {len(tl['no_result'])} of the {tl['listed']} listed tasks (not run, still "
                      f"running, or lost): {tl['no_result']}")
            if tl["died"]:
                print(f"NO RESULT for {len(tl['died'])} more of the {tl['listed']} listed tasks: their process died "
                      f"before the task finished (stage {WORKER_DIED}; the same command runs them again): {tl['died']}")
            if tl["not_listed"]:
                print(f"NOT IN THE TASK LIST: {len(tl['not_listed'])} of the {r['results_found']} results, not graded "
                      f"{tl['not_listed']}")
        print(f"tasks: {tk['done']} graded of {tk['attempted']} attempted; left out as the protocol allows: "
              f"{len(tk['not_installed'])} did not install {tk['not_installed']}, "
              f"{len(tk['not_reproduced'])} did not reproduce {tk['not_reproduced']}, "
              f"{len(tk['real_stopped'])} whose real base or gold run the harness stopped {tk['real_stopped']}"
              + (f", {len(tk['real_leak'])} whose real base or gold run read the real checkout {tk['real_leak']}"
                 if tk["real_leak"] else ""))
        if tk[WORKER_DIED]:
            print(f"NOT FINISHED: {len(tk[WORKER_DIED])} whose process died before the task finished (stage "
                  f"{WORKER_DIED}; the same command runs them again) {tk[WORKER_DIED]}")
        outside = [f"{len(tk[k])} {what} {tk[k]}" for k, what in (
            ("errors", "stopped on a harness error"), ("test_patch_failed", "whose test patch the real checkout could not take"),
            ("other", "in another state")) if tk[k]]
        if outside:
            print("NOT COVERED BY THE PROTOCOL: " + "; ".join(outside))
        rs, rl = tk["candidates_real_stopped"], tk["candidates_real_leak"]
        print(f"candidates: {tk['candidates']} candidate patches ({tk['candidates_real_pass']} pass in the real "
              f"repository; {tk['candidates_not_applied']} more left out, the real checkout could not take them; "
              f"{len(rs)} more left out, their real run was stopped by the timeout or the storm guard before every "
              f"required test had an outcome" + (f": {rs}" if rs else "")
              + (f"; {len(rl)} more left out, their real run read the real checkout: {rl}" if rl else "") + ")")
        if "candidates_real_unsettled" in tk:
            ru = tk["candidates_real_unsettled"]
            print(f"   {len(ru)} more left out, their real runs made again did not mostly give the verdict of the one "
                  f"graded (nondeterministic ground truth; every real verdict)" + (f": {ru}" if ru else ""))
        if tk["candidates_rc_unrecorded"]:
            print(f"RC OF THE REAL RUN NOT RECORDED for {tk['candidates_rc_unrecorded']} of the {tk['candidates_drawn']} "
                  f"candidates (dyn_run.py did not record it): whether their real run was stopped is not known, and "
                  f"they are graded: {tk['candidates_rc_unrecorded_list']}")
        print(f"interpreters: {tk['interpreters']}")
        ex = r["excluded_degenerate"]
        print(f"left out (degenerate footprint): {len(ex)} task-regimes {ex}")
        if "excluded_atime" in r:
            ex = r["excluded_atime"]
            print(f"left out (a footprint that could not see what C code or another program read): {len(ex)} "
                  f"task-regimes {ex}")
        lk = r["leak_runs"]
        print(f"runs that touched the real checkout: {sum(lk.values())}"
              + (f" (each logged a leak; the abstaining grader gives them no verdict) {lk}: {r['leak_list']}"
                 if lk else ""))
        st = r["stopped_runs"]
        print(f"candidate runs stopped by the timeout or the storm guard before every required test had an outcome: "
              f"{sum(st.values())}" + (f" (no verdict under 1 and 2, rejected under 3 and 4) {st}" if st else ""))
        s = r["silent_all_reconstructions"]
        print(f"1. silent errors, all reconstruction regimes: {s['silent']}/{s['verdicts']} verdicts "
              f"(FR {s['silent_FR']}, FA {s['silent_FA']}) rate {fmt(s['rate'])}; "
              f"tasks with any {len(s['tasks_with_silent'])} of the {s['tasks_answered']} given a verdict "
              f"{fmt(s['task_rate'])}")
        if "nondeterministic" in s:
            print(f"   not counted: {s['reconstruction_draw']} wrong verdicts of a reconstruction whose runs, made "
                  f"again, mostly gave the real verdict, which held (draws of the reconstruction; FR "
                  f"{s['reconstruction_draw_FR']}, FA {s['reconstruction_draw_FA']}) in tasks "
                  f"{s['tasks_with_reconstruction_draw']}")
            print(f"   not counted: {s['nondeterministic']} wrong verdicts whose real verdict varied when dyn_run made "
                  f"both runs again, the two mostly giving the same one (nondeterministic ground truth; FR "
                  f"{s['nondeterministic_FR']}, FA {s['nondeterministic_FA']}) in tasks "
                  f"{s['tasks_with_nondeterministic']}")
        # the control's and each primary regime's wrong verdicts not counted (draws of the
        # reconstruction, nondeterministic ground truth) follow their silent errors, where there are any
        c = r["silent_control_full"]
        print(f"   control_full (the full repository): {c['silent']}/{c['verdicts']}{excused(c)}")
        for name in PRIMARY:
            g = r[name]
            s = g["silent"]
            nd = excused(s)
            left_out = (f" ({g['n_excluded_degenerate_footprint']} more left out: a degenerate footprint)"
                        if g["n_excluded_degenerate_footprint"] else "")
            if g.get("n_excluded_atime_footprint"):
                left_out += (f" ({g['n_excluded_atime_footprint']} more left out: a footprint that could not see "
                             f"native reads)")
            print(f"   {name}: {s['silent']}/{s['verdicts']}{nd} {fmt(s['rate'])} over the {s['tasks_answered']} of "
                  f"{g['n_tasks']} graded tasks given a verdict{left_out}; "
                  f"tasks with any {len(s['tasks_with_silent'])} of {s['tasks_answered']} {fmt(s['task_rate'])}")
        for name in PRIMARY:
            g = r[name]
            print(f"2. coverage {name}: {g['answered']}/{g['graded']} {fmt(g['coverage'])}")
        g = r["trace_f0"]
        print(f"3. strict false rejects trace_f0: {g['strict_FR_counts'][0]}/{g['strict_FR_counts'][1]} {fmt(g['strict_FR'])}")
        print(f"4. validated pipeline trace_f0: keeps {g['validated_envs']} environments; accepts "
              f"{g['validated_FA_counts'][0]}/{g['validated_FA_counts'][1]} wrong patches {fmt(g['validated_FA'])} "
              f"in {g['validated_tasks_with_FA']} tasks")
        print(f"   rejected under 3 and 4 whatever their tests gave, in trace_f0: {g['refused']} candidate runs the "
              f"reconstruction refused (patchfail), {g['stopped']} stopped by the timeout or the storm guard before "
              f"every required test had an outcome")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(reps if len(reps) > 1 else reps[0], fh, indent=1)

if __name__ == "__main__":
    main()
