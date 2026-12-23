"""Analyze disclosure on demand (scripts/ask_run.py).

The candidates are every label of a task but ``base`` and ``gold`` (the controls); a task's
candidates are those its held-out run's analysis gives a real verdict and ask_run's own real runs
give one (ask_run leaves the others out of every start, and lists them). A start "covers" a task
fully when it has a candidate and gave every one a verdict; base and gold do not count for that.

For each starting world (``empty``: only the tests; ``trace_f0``: one failed trace; ``stitch_all``:
every trace of the task), over the tasks, every run, base and gold included (per start only):

* coverage: the share of runs (base, gold and every candidate) that got a verdict; a patch the
  reconstruction cannot take (``patchfail``) and a run stopped by the timeout or the storm guard
  before every required test had an outcome (``stopped``) get none;
* silent errors: verdicts that differ from the real repository's (every verdict ask_run gives
  comes from a run that logged no signal, so any error is silent);
* disclosure: the share of the repository's text bytes the reconstruction held when each verdict
  was given, and when the last one was (``final_frac_bytes``: any label's); what was asked for
  beyond the start; rounds, how many starts ask_run's round cap stopped (``capped``), and how many
  starts' rounds ended each way (``ended``: ``verdicts``, ``nothing_new``, ``absent_only``,
  ``capped``; ``unrecorded`` for a record written before ask_run recorded it); the static facts
  disclosed with the code (``facts_frac_of_repo_median``, over every task's start, as the other
  measures here, with a candidate or not).

Rates over runs or verdicts carry a task-clustered 95% interval (``analyze_dyn.boot_ci``: the
bootstrap that resamples tasks whole, with all their runs, widened to the exact interval with each
task one trial), as every report of the held-out runs gives them: the runs and verdicts of one task
are not independent trials. Rates by task carry the exact (Clopper-Pearson) 95% interval, each task
one trial.

For the candidates alone, per start and pooled over the starts (``candidates``:
``candidate_summary``): coverage and the tasks the start covered fully (pooled: every start of the
task covered it, and none is missing: a task stopped by an error before its last start is not
covered fully); false accepts over the verdicts given on candidates the real repository rejects,
false rejects over those it accepts, and both over all verdicts; the tasks with a silent error
over the tasks with a verdict, a task counted once however many of its starts are pooled. With them
(``disclosure``), over the starts with a candidate: the quartiles of the share of the repository's
text bytes held at each verdict on a candidate, when the start gave its last verdict on a candidate
(over the starts that gave one), and when the rounds ended (``end``, recorded by ask_run since it
records ``ended``), and of what was asked beyond the start; the distribution of rounds (the rounds
a start ran, which go on while any run, base's or gold's too, is left to ask about) and how they
ended; the candidates left without a verdict and not run again (``patchfail``, ``stopped``); and,
for each start that left a candidate without a verdict, why (``why_not_full``, from its record and
round log, by its candidates' runs alone), listed (``not_full_starts``) with its task and start, the
candidates it left without a verdict, the last round's requests (every run's kinds and first eight,
and the candidates' apart), and for the starts whose last round asked only what was answered before
(``nothing_new_answered``) the kind of request that accounts for each (``nothing_new_answered_kinds``:
the one kind of every request the candidates' runs made in that round, ``mixed`` if they made more
than one kind); of those starts, the ones whose every candidate still asking when the rounds ended
was blocked only by a directory its patch emptied in the copy that the reconstruction had whole or
an earlier answer listed (``emptied_dir_starts``, from the last round's ``emptied_dir_stalls``:
``apply_patch_edits`` leaves such a directory unknown, so no answer to what those runs ask reaches
it), whatever their class; of those starts too, the ones whose last round held a candidate still
asking whose missing names reached the 50 the runner reads from a run's output
(``names_capped_starts``, from the last round's ``names_capped``: ask_run gives such a run no
verdict, since a missing module may come after them), whatever their class; and what ask_run asked
for before the runs (``unbuilt``: the starts that asked any path, the requests, the builds made
again for their answers, and the starts whose last round's build still lacked one). By task, false
accepts are also counted out of the tasks with a verdict on a candidate the real repository fails,
and false rejects out of those with one on a candidate it passes. The base and gold runs are counted
apart (``controls``): their verdicts and quiet disagreements, with the tasks.

What a trace is worth (``trace_vs_empty``), on the tasks both ``empty`` and ``trace_f0`` covered
fully: the share the trace start asked for beyond what it started with, against the share the empty
start asked for, both when they gave their last verdict on a candidate, the rounds to that verdict
(rounds of runs: ``last_round``), and the owner's answers to it (``last_answers``: one after each
round's runs, and every answer taken before a round's runs, which is in no round of its own).

Given the reward-fidelity audit's results for the same tasks (DYN_OUT, dyn_run.py's output), it also
compares what each start disclosed with what the verifier footprint discloses (``fp_both_funcs``:
whole functions the tests execute on the base and the gold-patched repository, with static facts),
per start: on the tasks a start covered fully, the share of the repository's text it held when it
gave its last verdict on a candidate, against the share that regime holds for the same task; and
(``at_end``) on every task with that regime and a candidate, the share the start held when its rounds
ended. Both count the bytes of the disclosed lines of the repository's text files outside the
verifier, over the bytes of all of them (dyn_run's ``disclosure``). A task the audit did not finish
(``no_result``), that its analysis leaves out of the regime (``left_out``: ``analyze_dyn.left_out``,
a degenerate footprint, or one blind to what C code read), or with no candidate (``no_candidates``)
is not compared, and is counted, in both.

The tasks whose base and gold pair ask_run ran twice more, the first pair's outcomes not telling
base from gold (``validation_reruns``), are counted by the pair kept and by what became of the task
(graded, left out as not reproduced), and listed with each pair's outcomes, rc and why a run of it
gives no ground truth (``reruns_summary``).

The records of tasks no start was graded in are not summarized but listed (``not_summarized``): a
task whose process died before it finished (stage ``worker_died``: the same ask_run command runs it
again), one that stopped on an error before any start was recorded, one skipped (the audit did not
finish it). So, apart (``not_reproduced``, with why), is a task whose rebuilt environment did not
reproduce it (a package its held-out run added that its environment held is missing, or its real
gold run did not pass, or its real base run did not fail a required fail-to-pass test). A task that
stopped on an error after some of its starts
were graded is summarized with those, and listed (``errors_with_starts``). Listed too: the
candidates left out because the held-out run's analysis gives them no real verdict
(``no_heldout_truth``), the tasks whose interpreter or distributions differ from their held-out
run's (``env_differs_from_audit``), and the result files that do not parse (``unparseable``), which
are not read.

Usage: python scripts/analyze_ask.py ASK_OUT RESULTS_JSON [DYN_OUT]
"""
from __future__ import annotations

import glob
import json
import os
import statistics
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_dyn import boot_ci, exact_ci  # noqa: E402

STARTS = ("empty", "trace_f0", "stitch_all")
CONTROLS = ("base", "gold")


def med(xs):
    return statistics.median(xs) if xs else None


def candidates_of(s: dict) -> tuple[dict, list]:
    """A start's verdicts on candidates (label: its entry) and its candidates left without one."""
    return ({lab: v for lab, v in s["labels"].items() if lab not in CONTROLS},
            [lab for lab in s["unresolved"] if lab not in CONTROLS])


def covered(s: dict) -> bool:
    """The start has a candidate and gave every one a verdict (base and gold do not count)."""
    given, left = candidates_of(s)
    return bool(given) and not left


def last_share(s: dict) -> Optional[float]:
    """The share of the repository's text bytes the start held when it gave its last verdict on a
    candidate (what it holds only grows over the rounds), None if it gave none."""
    given, _ = candidates_of(s)
    return max(v["frac_bytes"] for v in given.values()) if given else None


def last_round(s: dict) -> Optional[int]:
    """The round in which the start gave its last verdict on a candidate, None if it gave none. A
    round is a round of runs: what the owner answered before a round's runs (ask_run's
    ``ask_unbuilt``) is in no round of its own (``last_answers`` counts it)."""
    given, _ = candidates_of(s)
    return max(v["round"] for v in given.values()) if given else None


def last_answers(s: dict) -> Optional[int]:
    """The owner's answers the start took until its last verdict on a candidate, None if it gave
    none: one after the runs of each round before that verdict's round, and every answer taken
    before the runs of that round or an earlier one (each round's ``unbuilt_builds`` less one: a
    build made again for each answer). None too if a round up to it does not record its builds (a
    record ask_run wrote before it asked before the runs)."""
    r = last_round(s)
    if r is None:
        return None
    rl = [x for x in s.get("round_log") or [] if x.get("round", 0) <= r]
    if len(rl) < r or any("unbuilt_builds" not in x for x in rl):
        return None
    return (r - 1) + sum(max(0, x["unbuilt_builds"] - 1) for x in rl)


def summarize(results: list[dict]) -> dict:
    out: dict = {"tasks": len(results)}
    for name in STARTS:
        recs = [r for r in results if name in (r.get("starts") or {})]
        if not recs:
            continue
        rows = [r["starts"][name] for r in recs]
        given = [v for s in rows for v in s["labels"].values()]
        total = sum(len(s["labels"]) + len(s["unresolved"]) for s in rows)
        wrong = sum(1 for v in given if v["verdict"] != v["real"])
        out[name] = {
            # every run, base and gold included
            "tasks": len(rows), "runs": total, "verdicts": len(given),
            "coverage": boot_ci([(len(s["labels"]), len(s["labels"]) + len(s["unresolved"])) for s in rows]),
            "tasks_full_coverage": sum(1 for s in rows if not s["unresolved"]),
            "patchfail": sum(len(s.get("patchfail", {})) for s in rows),
            "stopped": sum(len(s.get("stopped", {})) for s in rows),
            "silent_errors": wrong,
            "silent_rate": boot_ci([(sum(1 for v in s["labels"].values() if v["verdict"] != v["real"]),
                                     len(s["labels"])) for s in rows]),
            "silent_FA": sum(1 for v in given if v["verdict"] and not v["real"]),
            "silent_FR": sum(1 for v in given if v["real"] and not v["verdict"]),
            "start_frac_bytes_median": med([s["start"]["frac_bytes"] for s in rows]),
            "verdict_frac_bytes_median": med([v["frac_bytes"] for v in given]),
            "final_frac_bytes_median": med([s["final_frac_bytes"] for s in rows]),
            "asked_frac_bytes_median": med([s["final_frac_bytes"] - s["start"]["frac_bytes"] for s in rows]),
            "rounds_median": med([s["rounds"] for s in rows]),
            # stopped by ask_run's MAX_ROUNDS with runs pending, still disclosing something
            "capped": sum(1 for s in rows if s.get("capped")),
            "ended": {k: sum(1 for s in rows if s.get("ended", "unrecorded") == k)
                      for k in sorted({s.get("ended", "unrecorded") for s in rows})},
            "candidates": candidate_summary([(r["instance_id"], r["starts"][name], name) for r in recs]),
            "controls": control_summary([(r["instance_id"], r["starts"][name]) for r in recs]),
            # per start only: the static facts disclosed with the code, over the repository's text bytes
            "facts_files_total": sum(s.get("facts_files", 0) for s in rows),
            "facts_frac_of_repo_median": med([r["starts"][name].get("facts_bytes", 0) / max(1, r.get("W_bytes", 0))
                                              for r in recs]),
        }
    pooled = [(r["instance_id"], r["starts"][name], name) for r in results for name in STARTS
              if name in (r.get("starts") or {})]
    if pooled:
        # a task stopped by an error lacks the starts after it: not covered fully, pooled
        stopped_early = {r["instance_id"] for r in results if r.get("error")}
        out["pooled"] = {"starts": len(pooled), "candidates": candidate_summary(pooled, stopped_early),
                         "controls": control_summary([(iid, s) for iid, s, _ in pooled])}
    pairs = [r["starts"] for r in results if all(k in (r.get("starts") or {}) for k in ("empty", "trace_f0"))]
    full = [p for p in pairs if covered(p["empty"]) and covered(p["trace_f0"])]
    if full:
        # among tasks both starts covered fully: what the trace saved, by the candidates' last verdict
        out["trace_vs_empty"] = {
            "tasks_both_full": len(full),
            "asked_bytes_saved_median": med([(last_share(p["empty"]) - p["empty"]["start"]["frac_bytes"])
                                             - (last_share(p["trace_f0"]) - p["trace_f0"]["start"]["frac_bytes"])
                                             for p in full]),
            "final_bytes_diff_median": med([last_share(p["trace_f0"]) - last_share(p["empty"]) for p in full]),
            "rounds_saved_median": med([last_round(p["empty"]) - last_round(p["trace_f0"]) for p in full]),
            "tasks_trace_needs_fewer_rounds": sum(1 for p in full if last_round(p["trace_f0"]) < last_round(p["empty"])),
            # the owner's answers to that verdict, those taken before a round's runs too (a round
            # counts the rounds of runs alone); over the tasks whose records count them both
            "answers_saved_median": med([last_answers(p["empty"]) - last_answers(p["trace_f0"]) for p in full
                                         if None not in (last_answers(p["empty"]), last_answers(p["trace_f0"]))]),
            "tasks_trace_needs_fewer_answers": sum(1 for p in full if None not in (last_answers(p["empty"]),
                                                                                   last_answers(p["trace_f0"]))
                                                   and last_answers(p["trace_f0"]) < last_answers(p["empty"])),
            "tasks_answers_unrecorded": sum(1 for p in full if None in (last_answers(p["empty"]),
                                                                       last_answers(p["trace_f0"]))),
        }
    out["real_disagrees_with_audit"] = [r["instance_id"] for r in results if r.get("real_agrees_with_audit", 1.0) < 1.0]
    # labels without ground truth, left out of every start: the real checkout could not take the
    # patch, its run there was stopped before every required test had an outcome, or it read the
    # real checkout while it ran in a copy of it
    out["real_not_applied"] = sum(len(r.get("not_applied", [])) for r in results)
    out["real_stopped"] = sum(len(r.get("real_stopped", [])) for r in results)
    out["real_leak"] = sum(len(r.get("real_leak", {})) for r in results)
    return out


def quartiles(xs) -> Optional[list]:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    if len(xs) == 1:
        return [xs[0]] * 3
    q = statistics.quantiles(xs, n=4, method="inclusive")
    return [q[0], statistics.median(xs), q[2]]


def why_not_full(s: dict, requests: str = "requests") -> Optional[str]:
    """Why a start left a run of ``s["unresolved"]`` without a verdict (None if it left none), from
    its record and round log: ``patchfail_or_stopped`` if every such run is a patch the
    reconstruction could not take or a run stopped before every required test had an outcome with no
    signal to ask about; otherwise some run still abstained when the rounds ended, and how they ended
    says why: ``capped`` (the round cap, still disclosing), ``absent_only`` (that round and the one
    before disclosed only what the repository lacks), ``nothing_new_no_request`` (the last round's
    signals named nothing to ask for: a gap read from the output, one whose location is unknown) or
    ``nothing_new_answered`` (all it asked for was answered before, or the owner has no answer);
    ``unbuilt_left`` before those two, where the rounds ended so (``nothing_new``, ``absent_only``)
    with the last round's build lacking a path ask_run asked for before the runs (``unbuilt_left``:
    no run of that round could get a verdict); ``unrecorded`` for a record ask_run wrote before it
    recorded ``ended``. ``requests`` is the count in the last round's log those two read:
    ``requests`` (every run's) or ``candidate_requests`` (the candidates' runs', which ask_run
    records since it records them; read as ``requests`` where it does not).

    ``absent_only`` assumes the runs deterministic, as ask_run's rule does: a run does in the next
    round what it did in this one when the reconstruction changed only in what it lacks, so whatever
    missing path it asks about anew is one it made up anew (a name drawn from uuid4, a temporary
    name). A run whose names or outcome vary from run to run (the time, a random draw) may have been
    stopped where a later round would have given it a verdict: the class says how the rounds ended,
    not that the run makes up names."""
    if not s["unresolved"]:
        return None
    pending = [x for x in s["unresolved"] if x not in s.get("patchfail", {}) and x not in s.get("stopped", {})]
    if not pending:
        return "patchfail_or_stopped"
    ended = s.get("ended")
    if ended is None:
        return "unrecorded"
    last = (s.get("round_log") or [{}])[-1]
    if ended in ("nothing_new", "absent_only") and last.get("unbuilt_left"):
        return "unbuilt_left"
    if ended == "nothing_new":
        return "nothing_new_answered" if last.get(requests, last.get("requests")) else "nothing_new_no_request"
    return ended


def answered_kind(s: dict) -> str:
    """The kind of request that accounts for a ``nothing_new_answered`` start: the one kind of every
    request its candidates' runs made in its last round (``mixed`` if more than one; the kinds of
    every run's requests where the round log does not keep the candidates' apart)."""
    last = (s.get("round_log") or [{}])[-1]
    kinds = [k for k, n in (last.get("candidate_request_kinds", last.get("request_kinds")) or {}).items() if n]
    return kinds[0] if len(kinds) == 1 else "mixed" if kinds else "none"


def candidate_summary(rows: list[tuple], stopped_early: frozenset = frozenset()) -> dict:
    """Coverage, silent errors and disclosure of the candidates (labels other than base and gold) in
    ``rows``, (instance_id, start record[, start name]) tuples; see the module's docstring. A task in
    ``stopped_early`` (its record stopped on an error, before its last start) is not covered fully."""
    runs = verdicts = fa = fr = pos = neg = n_patchfail = n_stopped = n_emptied = n_capped = 0
    unbuilt = {"starts_asked": 0, "requests": 0, "builds_extra": 0, "starts_left": 0}
    by_task: dict[str, dict] = {}
    at_verdict, last, end, asked, rounds = [], [], [], [], []
    why: dict[str, int] = {}
    kinds: dict[str, int] = {}
    ended: dict[str, int] = {}
    not_full = []
    for row in rows:
        iid, s, start = row[0], row[1], (row[2] if len(row) > 2 else None)
        given_d, left = candidates_of(s)
        given = list(given_d.values())
        n_fa = sum(1 for v in given if v["verdict"] and not v["real"])
        n_fr = sum(1 for v in given if v["real"] and not v["verdict"])
        n_pos = sum(1 for v in given if v["real"])
        runs, verdicts, fa, fr = runs + len(given) + len(left), verdicts + len(given), fa + n_fa, fr + n_fr
        pos, neg = pos + n_pos, neg + len(given) - n_pos
        n_patchfail += sum(1 for x in s.get("patchfail", {}) if x not in CONTROLS)
        n_stopped += sum(1 for x in s.get("stopped", {}) if x not in CONTROLS)
        t = by_task.setdefault(iid, {"candidates": 0, "verdicts": 0, "full": iid not in stopped_early,
                                     "FA": 0, "FR": 0, "pos": 0, "neg": 0})
        t["candidates"] += len(given) + len(left)
        t["verdicts"] += len(given)
        t["full"] = t["full"] and not left
        t["FA"] += n_fa
        t["FR"] += n_fr
        t["pos"] += n_pos
        t["neg"] += len(given) - n_pos
        if not given and not left:
            continue  # a task with no candidate: in none of the measures below
        e_why = s.get("ended", "unrecorded")
        ended[e_why] = ended.get(e_why, 0) + 1
        at_verdict += [v["frac_bytes"] for v in given]
        if given:
            last.append(max(v["frac_bytes"] for v in given))
        e = (s.get("end") or {}).get("frac_bytes")
        end.append(e)
        asked.append(None if e is None else e - s["start"]["frac_bytes"])
        rounds.append(s["rounds"])
        # what ask_run asked for before the runs (ask_unbuilt), over every round of the start
        rl = s.get("round_log") or []
        n_unbuilt = sum(r.get("unbuilt_requests") or 0 for r in rl)
        unbuilt["starts_asked"] += bool(n_unbuilt)
        unbuilt["requests"] += n_unbuilt
        unbuilt["builds_extra"] += sum(max(0, (r.get("unbuilt_builds") or 1) - 1) for r in rl)
        unbuilt["starts_left"] += bool(rl and rl[-1].get("unbuilt_left"))
        w = why_not_full({**s, "unresolved": left}, "candidate_requests") if left else None
        if w:
            why[w] = why.get(w, 0) + 1
            lr = (s.get("round_log") or [{}])[-1]
            # the candidates still asking when the rounds ended, and of them those whose every record
            # came of a directory their patch emptied in the copy that the reconstruction had whole
            # or an earlier answer listed (ask_run's emptied_dir_stalls)
            asking = [x for x in left if x not in s.get("patchfail", {}) and x not in s.get("stopped", {})]
            stalled = [x for x in lr.get("emptied_dir_stalls") or () if x not in CONTROLS]
            if asking and set(asking) <= set(stalled):
                n_emptied += 1
            # and those whose last round held a candidate still asking whose missing names reached
            # the 50 the runner reads (ask_run's names_capped: no verdict on such a run)
            capped = [x for x in lr.get("names_capped") or () if x in asking]
            n_capped += bool(capped)
            entry = {"instance_id": iid, "start": start, "why": w, "candidates_unresolved": len(left),
                     "unresolved_candidates": left, "unresolved": len(s["unresolved"]), "rounds": s["rounds"],
                     "last_request_kinds": lr.get("request_kinds", {}),
                     "last_candidate_request_kinds": lr.get("candidate_request_kinds"),
                     "last_request_sample": lr.get("request_sample", []),
                     "last_candidate_request_sample": lr.get("candidate_request_sample"),
                     "last_emptied_dir_stalls": stalled, "last_names_capped": capped}
            if w == "nothing_new_answered":
                entry["answered_kind"] = answered_kind(s)
                kinds[entry["answered_kind"]] = kinds.get(entry["answered_kind"], 0) + 1
            not_full.append(entry)
    tasks = list(by_task.values())
    graded = [t for t in tasks if t["verdicts"]]
    silent_tasks = sum(1 for t in graded if t["FA"] or t["FR"])
    fa_tasks, fr_tasks = sum(1 for t in graded if t["FA"]), sum(1 for t in graded if t["FR"])
    neg_tasks, pos_tasks = sum(1 for t in graded if t["neg"]), sum(1 for t in graded if t["pos"])
    return {
        "tasks": len(by_task), "candidates": runs, "verdicts": verdicts,
        # over candidates and verdicts, task-clustered (a task with all its starts resampled whole)
        "coverage": boot_ci([(t["verdicts"], t["candidates"]) for t in tasks]),
        "tasks_full_coverage": sum(1 for t in tasks if t["full"] and t["candidates"]),
        "tasks_without_candidates": sum(1 for t in tasks if not t["candidates"]),
        # without a verdict and not run again: a patch the reconstruction could not take, a run
        # stopped before every required test had an outcome with no signal to ask about
        "patchfail": n_patchfail, "stopped": n_stopped,
        "silent_FA": fa, "silent_FR": fr, "verdicts_real_pass": pos, "verdicts_real_fail": neg,
        "FA_rate": boot_ci([(t["FA"], t["neg"]) for t in tasks]),
        "FR_rate": boot_ci([(t["FR"], t["pos"]) for t in tasks]),
        "silent_rate": boot_ci([(t["FA"] + t["FR"], t["verdicts"]) for t in tasks]),
        # by task, each one trial: a false accept out of the tasks with a verdict on a candidate the
        # real repository fails, a false reject out of those with one on a candidate it passes
        "tasks_with_verdict": len(graded), "tasks_with_silent": silent_tasks,
        "task_silent_rate": exact_ci(silent_tasks, len(graded)),
        "tasks_with_FA": fa_tasks, "tasks_with_verdict_real_fail": neg_tasks, "task_FA_rate": exact_ci(fa_tasks, neg_tasks),
        "tasks_with_FR": fr_tasks, "tasks_with_verdict_real_pass": pos_tasks, "task_FR_rate": exact_ci(fr_tasks, pos_tasks),
        # over the starts with a candidate
        "ended": dict(sorted(ended.items())),
        "disclosure": {"at_verdict_quartiles": quartiles(at_verdict), "last_verdict_quartiles": quartiles(last),
                       "end_quartiles": quartiles(end), "asked_quartiles": quartiles(asked),
                       "end_unrecorded": sum(1 for e in end if e is None)},
        "rounds_median": med(rounds),
        "rounds_hist": {str(k): rounds.count(k) for k in sorted(set(rounds))},
        "why_not_full": dict(sorted(why.items())),
        "nothing_new_answered_kinds": dict(sorted(kinds.items())),
        # of those starts, the ones whose every candidate still asking when the rounds ended was
        # blocked only by a directory its patch emptied in the copy that the reconstruction had
        # whole or an earlier answer listed: no answer to what they ask reaches it
        "emptied_dir_starts": n_emptied,
        # of those starts, the ones whose last round held a candidate still asking whose missing
        # names reached the 50 the runner reads, whatever their class
        "names_capped_starts": n_capped,
        # the paths asked for before the runs (ask_run's ask_unbuilt): the starts that asked any,
        # the requests, the builds made again for their answers, and the starts whose last round's
        # build still lacked one
        "unbuilt": unbuilt,
        "not_full_starts": not_full,
    }


def control_summary(rows: list[tuple[str, dict]]) -> dict:
    """The base and gold runs of ``rows`` ((instance_id, start record) pairs), apart from the
    candidates: for each, the runs (those with a real verdict), the verdicts, and the quiet
    disagreements (a verdict that differs from the real one: a quiet rejection of the gold patch is
    a reconstruction in which the known fix fails with nothing to say so), with their tasks."""
    out = {}
    for lab in CONTROLS:
        runs = [(iid, s) for iid, s in rows if lab in s["labels"] or lab in s["unresolved"]]
        given = [(iid, s["labels"][lab]) for iid, s in runs if lab in s["labels"]]
        wrong = sorted(iid for iid, v in given if v["verdict"] != v["real"])
        out[lab] = {"runs": len(runs), "verdicts": len(given), "quiet_disagreements": len(wrong),
                    "quiet_disagreement_tasks": wrong}
    return out


def not_summarized(records: list[dict]) -> dict:
    """The records ``summarize`` leaves out (no start graded), by what became of the task, those
    whose rebuilt environment did not reproduce them (apart, with why), and the summarized ones that
    stopped on an error after some of their starts. With them: the candidates left out because the
    held-out run's analysis gives them no real verdict, and the tasks whose interpreter or
    distributions differ from their held-out run's."""
    out: dict[str, list] = {"worker_died": [], "errors": [], "skipped": [], "other": []}
    not_reproduced = {}
    for d in records:
        if d.get("starts"):
            continue
        if d.get("stage") == "worker_died":
            k = "worker_died"
        elif d.get("error"):
            k = "errors"
        elif d.get("skipped"):
            k = "skipped"
        elif d.get("not_reproduced"):
            not_reproduced[d.get("instance_id")] = d["not_reproduced"]
            continue
        else:
            k = "other"
        out[k].append(d.get("instance_id"))
    no_truth = {d.get("instance_id"): d["no_heldout_truth"] for d in records if d.get("no_heldout_truth")}
    env = {d.get("instance_id"): d["env_vs_audit"] for d in records
           if d.get("env_vs_audit") and (d["env_vs_audit"].get("python_same") is False
                                         or d["env_vs_audit"].get("dists_only_here")
                                         or d["env_vs_audit"].get("dists_only_audit"))}
    return {"tasks_attempted": len(records), "not_summarized": {k: sorted(v) for k, v in out.items()},
            "not_reproduced": dict(sorted(not_reproduced.items())),
            "errors_with_starts": sorted(d.get("instance_id") for d in records if d.get("starts") and d.get("error")),
            "no_heldout_truth": {"candidates": sum(len(v) for v in no_truth.values()),
                                 "by_task": dict(sorted(no_truth.items()))},
            "env_differs_from_audit": dict(sorted(env.items()))}


def reruns_summary(records: list[dict]) -> dict:
    """The tasks whose base and gold pair ask_run ran twice more (``validation_reruns``: the first
    pair's outcomes did not tell base from gold, as dyn_run.py's ``confirm`` decides it), counted by
    the pair kept (``by_kept``: 0, the first, where most of the three did not tell them apart) and
    by what became of the task (``graded``: some start was graded; ``left_out``: not reproduced
    here, with why; ``other``: an error, or a process that died), and listed with each pair's
    outcomes, rc and why a run of it gives no ground truth (``by_task``)."""
    rows = {d.get("instance_id"): d for d in records if d.get("validation_reruns")}
    out: dict = {"tasks": len(rows), "by_kept": {}, "graded": 0, "left_out": 0, "other": 0, "by_task": {}}
    for iid, d in sorted(rows.items(), key=lambda x: str(x[0])):
        v = d["validation_reruns"]
        k = str(v.get("kept"))
        out["by_kept"][k] = out["by_kept"].get(k, 0) + 1
        what = "graded" if d.get("starts") else "left_out" if d.get("not_reproduced") else "other"
        out[what] += 1
        out["by_task"][iid] = {"kept": v.get("kept"), "outcome": what, "not_reproduced": d.get("not_reproduced"),
                               "discriminates": v.get("discriminates", v.get("tells_apart")), "rc": v.get("rc"),
                               "no_truth": v.get("no_truth")}
    out["by_kept"] = dict(sorted(out["by_kept"].items()))
    return out


FOOTPRINT = "fp_both_funcs"


def footprint_comparison(results: list[dict], dyn_dir: str, regime: str = FOOTPRINT) -> dict:
    """For each start (per start only), on the tasks it covered fully (a candidate, and a verdict on
    every one), the share of the repository's text it held when it gave its last verdict on a
    candidate against the share ``regime`` discloses for the same task in the audit's result
    (``DYN_OUT/<iid>.json``); and (``at_end``) on every task with the regime and a candidate, the
    share it held when its rounds ended. A task the audit did not finish or graded without the
    regime (``no_result``), one its analysis leaves out of the regime (``left_out``) and one with no
    candidate (``no_candidates``) are not compared, in either, and are counted (``skipped_*``); nor,
    in the first, is a start that left a candidate without a verdict (``not_full``), nor, in
    ``at_end``, one whose record has no ``end`` (``end_unrecorded``)."""
    from analyze_dyn import left_out

    dyn: dict[str, Optional[dict]] = {}
    for r in results:
        p = os.path.join(dyn_dir, r["instance_id"] + ".json")
        try:
            with open(p) as fh:
                dyn[r["instance_id"]] = json.load(fh)
        except (OSError, ValueError):
            dyn[r["instance_id"]] = None
    out: dict = {"regime": regime}
    for name in STARTS:
        rows = [r for r in results if name in (r.get("starts") or {})]
        if not rows:
            continue
        pairs, skipped = [], {"not_full": 0, "no_result": 0, "left_out": 0, "no_candidates": 0}
        ends, end_skipped = [], {"no_result": 0, "left_out": 0, "no_candidates": 0, "end_unrecorded": 0}
        for r in rows:
            s = r["starts"][name]
            d = dyn.get(r["instance_id"])
            given, left = candidates_of(s)
            if not (bool(d) and d.get("stage") == "done" and regime in (d.get("regimes") or {})):
                k = "no_result"
            elif left_out(regime, d):
                k = "left_out"
            elif not given and not left:
                k = "no_candidates"
            else:
                k = ""
            if k:
                skipped[k] += 1
                end_skipped[k] += 1
                continue
            fp = d["regimes"][regime]["disclosure"]["frac_bytes"]
            e = (s.get("end") or {}).get("frac_bytes")
            if e is None:
                end_skipped["end_unrecorded"] += 1
            else:
                ends.append((e, fp))
            if left:
                skipped["not_full"] += 1
            else:
                pairs.append((last_share(s), fp))
        out[name] = {"tasks": len(pairs), **{f"skipped_{k}": v for k, v in skipped.items()},
                     "ask_frac_bytes_median": med([a for a, _ in pairs]),
                     "footprint_frac_bytes_median": med([b for _, b in pairs]),
                     "diff_median": med([a - b for a, b in pairs]),
                     "tasks_ask_less": sum(1 for a, b in pairs if a < b),
                     "tasks_ask_more": sum(1 for a, b in pairs if a > b),
                     "at_end": {"tasks": len(ends), **{f"skipped_{k}": v for k, v in end_skipped.items()},
                                "ask_frac_bytes_median": med([a for a, _ in ends]),
                                "footprint_frac_bytes_median": med([b for _, b in ends]),
                                "tasks_ask_less": sum(1 for a, b in ends if a < b),
                                "tasks_ask_more": sum(1 for a, b in ends if a > b)}}
    return out


def read_records(ask_out: str) -> tuple[list[dict], list[str]]:
    """The records in ``ask_out``, and the files there that do not parse as one (a file written as
    the machine stopped can come back empty), which are listed rather than read."""
    records, bad = [], []
    for f in sorted(glob.glob(os.path.join(ask_out, "*.json"))):
        try:
            with open(f) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            d = None
        if isinstance(d, dict):
            records.append(d)
        else:
            bad.append(os.path.basename(f))
    return records, bad


def main() -> None:
    ask_out, res_path = sys.argv[1], sys.argv[2]
    records, bad = read_records(ask_out)
    graded = [d for d in records if d.get("starts")]
    s = summarize(graded)
    s.update(not_summarized(records))
    s["validation_reruns"] = reruns_summary(records)
    s["unparseable"] = bad
    if len(sys.argv) > 3:
        s["footprint_comparison"] = footprint_comparison(graded, sys.argv[3])
    print(json.dumps(s, indent=1))
    with open(res_path, "w") as fh:
        json.dump(s, fh, indent=1)


if __name__ == "__main__":
    main()
