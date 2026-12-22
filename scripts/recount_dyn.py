"""Count verdicts and silent errors again from a dyn_run.py output directory, with code of its own.

Written from the output format (scripts/dyn_run.py, the writer) and the grading rules of
results/heldout_protocol.md (Tasks, Running, What is reported), results/heldout2_protocol.md and
scripts/heldout_report.py's docstring, to check the reports. It imports nothing of the harness or of
its analysis (analyze_dyn, heldout_report, dyn_silent, ghostrepo): the main-tier record kinds are
copied by hand below and only checked against the literal tuples in ghostrepo/runner.py, read as text.
It prints, by regime, the candidates, the abstaining grader's verdicts, abstentions, stopped runs and
silent errors, and every quiet disagreement (a run whose verdict differs from the real one and that
logged no main-tier record) in every run of every regime, with the reason it is or is not counted;
then the same as JSON after a line "== JSON". It writes no file.

On the committed raw results (results/data/dyn_*.tar.gz, docs/reproduce.md) it gives the reports'
counts: 1 silent error in 8,861 verdicts on the development tasks (results/devfrozen_report.txt), 86 in
5,848 on the first held-out set (results/heldout_report.txt) and 0 in 1,112 on the second
(results/heldout2_report.txt), in the 16 reconstruction regimes (tests/test_recount_dyn.py).

Usage: python -I scripts/recount_dyn.py OUT_DIR TASK_LIST [REPO_ROOT]
  REPO_ROOT (default: this script's repository) is where ghostrepo/runner.py is read.
"""
from __future__ import annotations

import ast
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict

# ---- record tiers (ghostrepo/runner.py at the freeze), copied by hand -------------------------
CORE = ("gap", "stub", "hookfail", "patchfail", "gap_out", "stub_out")
MAIN = CORE + ("undef", "undef_out", "datagap", "nsinit", "tryexit", "child", "dirgap", "pathgap", "leak")
STOP_RC = ("timeout", "storm")  # rc of a run the harness stopped (timeout, storm guard)

# which verifier footprints (dyn_run's labels) each footprint regime is built from, read off
# dyn_run's regime construction (regimes["fp_..."] = ...)
FP_BUILT_FROM = {
    "fp_base": {"base"}, "fp_gold": {"gold"}, "fp_both": {"base", "gold"},
    "fp_base+trace_f0": {"base"},
    "fp_base_funcs": {"base_funcs"},
    "fp_both_funcs": {"base_funcs", "gold_funcs"}, "fp_both_funcs_nofacts": {"base_funcs", "gold_funcs"},
    "fp_base_files": {"base"}, "fp_gold_files": {"gold"},
}
KNOWN_REGIMES = ["control_full", "trace_f0", "trace_f0_facts", "trace_f1", "trace_s0", "trace_f0_files",
                 "stitch_all", "stitch_files"] + list(FP_BUILT_FROM)


def check_tiers(root: str) -> None:
    src = open(os.path.join(root, "ghostrepo", "runner.py")).read()
    vals = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name == "SIGNAL_CORE":
                vals[name] = ast.literal_eval(node.value)
            elif name == "SIGNAL_MAIN":  # SIGNAL_CORE + (...)
                assert isinstance(node.value, ast.BinOp)
                vals[name] = vals["SIGNAL_CORE"] + ast.literal_eval(node.value.right)
    assert tuple(vals["SIGNAL_CORE"]) == CORE, vals
    assert tuple(vals["SIGNAL_MAIN"]) == MAIN, vals


def allpass(status: dict, req) -> bool:
    return all((status or {}).get(t) == "PASSED" for t in req)


def is_stopped(rc, status: dict, req) -> bool:
    """Stopped by the timeout or the storm guard before every required test had an outcome."""
    return rc in STOP_RC and any((status or {}).get(t, "MISSING") == "MISSING" for t in req)


def majority(vs):
    vs = [v for v in vs if v is not None]
    t, f = vs.count(True), vs.count(False)
    return None if t == f else t > f


def excuse_of(x, complete: bool) -> str:
    """A quiet disagreement that dyn_run made again (``rechecks[regime][run]``) is no silent error only
    if most runs of the reconstruction gave the verdict most real runs gave: "nondet" if the real
    verdict varied, "draw" if only the reconstruction's did and none of its runs made again logged a
    main-tier record (heldout2_protocol.md). "" otherwise (a silent error)."""
    if not x:
        return ""
    rm, gm = majority(x.get("real", ())), majority(x.get("ghost", ()))
    if rm is None or gm != rm:
        return ""
    if len({y for y in x["real"] if y is not None}) > 1:
        return "nondet"
    if not any(any((hh or {}).get(k) and not (complete and k == "dirgap") for k in MAIN)
               for hh in (x.get("ghost_hits") or [])[1:]):
        return "draw"
    return ""


def footprints_of(name: str) -> set:
    if name.startswith("fp_"):
        if name not in FP_BUILT_FROM:
            raise SystemExit(f"unknown footprint regime {name}")
        return FP_BUILT_FROM[name]
    return set()


def why_left_out(name: str, t: dict) -> str:
    fps = footprints_of(name)
    if fps & set(t.get("footprint_degenerate") or ()):
        return "degenerate"
    blind = {run for run, ok in (t.get("footprint_atime") or {}).items() if ok is False}
    if {f.replace("_funcs", "") for f in fps} & blind:
        return "atime"
    return ""


def task_class(t: dict) -> str:
    if t.get("stage") == "done":
        return "done"
    if t.get("stage") == "worker_died":
        return "worker_died"
    if t.get("error"):
        return "error"
    if t.get("install_ok") is False:
        return "not_installed"
    if t.get("stage") == "test_patch_failed":
        return "test_patch_failed"
    if t.get("real_stopped"):
        return "real_stopped"
    if t.get("real_leak"):
        return "real_leak"
    if t.get("valid") is False:
        return "not_reproduced"
    return "other"


def main() -> None:
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    out_dir, task_list = sys.argv[1:3]
    root = sys.argv[3] if len(sys.argv) == 4 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    check_tiers(root)
    listed = [d if isinstance(d, str) else d["instance_id"] for d in json.load(open(task_list))]
    found = sorted(f[:-5] for f in os.listdir(out_dir) if f.endswith(".json"))
    notes: list[str] = []  # format or consistency surprises
    classes: dict[str, list] = defaultdict(list)
    tasks = {}
    for iid in listed:
        p = os.path.join(out_dir, iid + ".json")
        if not os.path.exists(p):
            classes["no_result"].append(iid)
            continue
        t = json.load(open(p))
        assert t["instance_id"] == iid
        classes[task_class(t)].append(iid)
        tasks[iid] = t
    unlisted = sorted(set(found) - set(listed))

    agg: dict[str, Counter] = defaultdict(Counter)
    per_task: dict[str, dict] = defaultdict(lambda: defaultdict(Counter))
    tasks_with_verdict: dict[str, set] = defaultdict(set)
    disclosure: dict[str, list] = defaultdict(list)
    quiet: list[dict] = []          # every quiet disagreement, whatever the reason
    left_out_pairs = []
    left_out_runs = Counter()
    no_truth = []
    interp = Counter()
    cand_total = cand_pass = rc_unrecorded = not_applied = 0
    stopped_list = []
    leak_list = []
    verdict_field_mismatch = []
    real_field_mismatch = []
    missing_runs = []
    extra_runs = []
    unknown_regimes = set()
    recheck_entries = 0

    for iid in classes["done"]:
        t = tasks[iid]
        interp[t.get("python") or "unrecorded"] += 1
        req = list(t["REQ_F2P"]) + list(t["REQ_P2P"])
        f2p = set(t["REQ_F2P"])
        if not req:
            notes.append(f"{iid}: no required test")
        if not (t.get("valid") is True and t.get("discriminative") and not t.get("real_stopped")
                and not t.get("real_leak")):
            notes.append(f"{iid}: done but its validation fields look odd")
        not_applied += len(t.get("not_applied") or ())
        real_base_v = allpass(t["real_base"]["status"], req)
        real_gold_v = allpass(t["real_gold"]["status"], req)
        if real_base_v or not real_gold_v:
            notes.append(f"{iid}: real base passes or real gold fails the required tests")
        rechecks = t.get("rechecks") or {}
        recheck_entries += sum(len(v) for v in rechecks.values())
        # ---- candidates: the real verdict and whether it exists
        truth: dict[str, bool] = {}
        cand_real: dict[str, bool] = {}
        for c in t["candidates"]:
            h = c["hash"]
            cand_real[h] = bool(c["real"])
            rr = (t.get("real_runs") or {}).get(h)
            if rr is not None and allpass(rr["status"], req) != bool(c["real"]):
                real_field_mismatch.append((iid, h))
            if "rc" not in c:
                rc_unrecorded += 1
            reasons = []
            if c.get("rc") in STOP_RC and (rr is None or is_stopped(c.get("rc"), rr["status"], req)):
                reasons.append("real run stopped")
            if c.get("real_leak"):
                reasons.append("real run read the real checkout")
            again = c.get("real_again")
            if again is None:
                again = next((x["real"][1:] for runs in rechecks.values() for hh, x in runs.items() if hh == h), [])
            if majority([c["real"]] + list(again)) != bool(c["real"]):
                reasons.append(f"real verdict unsettled {[c['real']] + list(again)}")
            if reasons:
                no_truth.append((iid, h, reasons))
            else:
                truth[h] = bool(c["real"])
        cand_total += len(truth)
        cand_pass += sum(truth.values())
        labels_expected = {"base", "gold"} | set(cand_real)
        for name, reg in t["regimes"].items():
            if name not in KNOWN_REGIMES:
                unknown_regimes.add(name)
                continue
            runs = reg["runs"]
            if set(runs) - labels_expected:
                extra_runs.append((iid, name, sorted(set(runs) - labels_expected)))
            if labels_expected - set(runs):
                missing_runs.append((iid, name, sorted(labels_expected - set(runs))))
            out = why_left_out(name, t)
            complete = name == "control_full"
            ev = {}
            for lab, r in runs.items():
                hits = r.get("hits") or {}
                st = r.get("status") or {}
                main_kinds = sorted(k for k in MAIN if hits.get(k) and not (complete and k == "dirgap"))
                stop = is_stopped(r.get("rc"), st, req)
                refused = bool(hits.get("patchfail"))
                v = allpass(st, req) and not refused and not stop
                if bool(r.get("verdict")) != allpass(st, req):
                    verdict_field_mismatch.append((iid, name, lab, r.get("verdict"), allpass(st, req)))
                if hits.get("leak"):
                    leak_list.append((iid, name, lab))
                ev[lab] = (v, main_kinds, stop, refused, r)
            # validated pipeline (tests the reconstruction's gold passes; env kept if a kept fail-to-pass
            # test does not pass on its base; a refused or stopped run passes nothing)
            def eff(lab):
                v, mk, stop, refused, r = ev[lab]
                return {} if (refused or stop) else (r.get("status") or {})
            gold_st, base_st = eff("gold"), eff("base")
            kept = [x for x in req if gold_st.get(x) == "PASSED"]
            env_ok = any(x in f2p and base_st.get(x) != "PASSED" for x in kept)
            # ---- every run: quiet disagreements whatever the reason
            for lab, (v, mk, stop, refused, r) in ev.items():
                real = real_base_v if lab == "base" else real_gold_v if lab == "gold" else cand_real.get(lab)
                if real is None:
                    continue
                if v != real and not mk:
                    x = rechecks.get(name, {}).get(lab)
                    excuse = excuse_of(x, complete)
                    why = []
                    if lab in ("base", "gold"):
                        why.append(f"{lab} run (not a candidate)")
                    elif lab not in truth:
                        why.append("candidate without a real verdict")
                    if out:
                        why.append(f"regime left out ({out} footprint)")
                    if stop:
                        why.append("stopped (no verdict from the abstaining grader)")
                    if excuse:
                        why.append(f"excused as {excuse}")
                    if lab not in ("base", "gold") and lab in truth and not x:
                        why.append("NOT RECHECKED by dyn_run")
                    counts = not why or why == ["NOT RECHECKED by dyn_run"]
                    quiet.append({"task": iid, "regime": name, "run": lab, "real": real, "recon": v,
                                  "rc": r.get("rc"), "hits": r.get("hits"), "status": r.get("status"),
                                  "counted_as": ("silent error (control)" if complete else "silent error")
                                  if counts else "not counted: " + "; ".join(why)})
            if out:
                left_out_pairs.append((iid, name, out))
                left_out_runs[out] += sum(1 for h in truth if h in runs)
                continue
            a = agg[name]
            pt = per_task[name][iid]  # this task's counts in this regime (for the intervals)
            a["tasks"] += 1
            disclosure[name].append(reg["disclosure"].get("frac_py_bytes", reg["disclosure"]["frac_bytes"]))
            a["val_envs"] += int(env_ok)
            for h, real in truth.items():
                if h not in runs:
                    continue
                v, mk, stop, refused, r = ev[h]
                a["candidates"] += 1
                a["P" if real else "N"] += 1
                pt["candidates"] += 1
                pt["P" if real else "N"] += 1
                pt["strict_FR"] += int(real and not v)
                pt["strict_FA"] += int(v and not real)
                pt["verdicts"] += int(not stop and not mk)
                pt["silent"] += int(not stop and not mk and v != real
                                    and not excuse_of(rechecks.get(name, {}).get(h), complete))
                a["refused"] += int(refused)
                if v != real:
                    a["strict_wrong"] += 1
                    a["strict_FR" if real else "strict_FA"] += 1
                if env_ok:
                    vv = all(eff(h).get(x) == "PASSED" for x in kept)
                    a["val_P" if real else "val_N"] += 1
                    pt["val_P" if real else "val_N"] += 1
                    if vv and not real:
                        a["val_FA"] += 1
                        pt["val_FA"] += 1
                if stop:
                    a["stopped"] += 1
                    stopped_list.append((iid, name, h[:8], r.get("rc"), r.get("hits")))
                elif mk:
                    a["abstained"] += 1
                else:
                    a["verdicts"] += 1
                    tasks_with_verdict[name].add(iid)
                    if v != real:
                        if excuse_of(rechecks.get(name, {}).get(h), complete):
                            a["excused"] += 1
                        else:
                            a["silent"] += 1
                            a["silent_FR" if real else "silent_FA"] += 1

    # ---- report
    print("== tasks")
    print("listed", len(listed), "results", len(found), "unlisted results", unlisted)
    for k, v in sorted(classes.items()):
        print(f"  {k}: {len(v)} {sorted(v) if k != 'done' else ''}")
    print("interpreters", dict(interp))
    print("candidates with a real verdict", cand_total, "real pass", cand_pass, "| without a real verdict",
          len(no_truth), no_truth, "| not applied", not_applied, "| rc unrecorded", rc_unrecorded)
    print("recheck entries in the results", recheck_entries)
    print("left out task-regimes", len(left_out_pairs), left_out_pairs)
    print("candidate runs in left-out task-regimes", dict(left_out_runs))
    print("leak runs", leak_list)
    print("stopped candidate runs", len(stopped_list))
    for s in stopped_list:
        print("   ", s)
    print("format checks: verdict field != status", verdict_field_mismatch, "| real field != real_runs",
          real_field_mismatch, "| missing runs", missing_runs, "| extra runs", extra_runs,
          "| unknown regimes", sorted(unknown_regimes), "| notes", notes)
    print()
    hdr = ("regime", "tasks", "disc%", "cands", "P", "N", "verdicts", "abst", "stopped", "silent", "FR", "FA",
           "excused", "strictFR", "strictFA", "strict_wrong", "refused", "valEnvs", "valFA/valN", "tasks_w_verdict")
    print(" ".join(f"{h:>12s}" if i else f"{h:22s}" for i, h in enumerate(hdr)))
    per = {}
    for name in KNOWN_REGIMES:
        if name not in agg:
            continue
        a = agg[name]
        med = statistics.median(disclosure[name])
        fields = ("tasks", "candidates", "P", "N", "verdicts", "abstained", "stopped", "silent", "silent_FR",
                  "silent_FA", "excused", "strict_wrong", "strict_FR", "strict_FA", "refused", "val_envs", "val_P",
                  "val_N", "val_FA")
        per[name] = dict({k: a.get(k, 0) for k in fields}, disclosure_py_median=med,
                         tasks_with_verdict=len(tasks_with_verdict[name]))
        row = [name, a["tasks"], f"{100 * med:.1f}", a["candidates"], a["P"], a["N"], a["verdicts"], a["abstained"],
               a["stopped"], a["silent"], a["silent_FR"], a["silent_FA"], a["excused"], a["strict_FR"],
               a["strict_FA"], a["strict_wrong"], a["refused"], a["val_envs"], f"{a['val_FA']}/{a['val_N']}",
               len(tasks_with_verdict[name])]
        print(" ".join(f"{str(x):>12s}" if i else f"{x:22s}" for i, x in enumerate(row)))
    recon = [n for n in per if n != "control_full"]
    tot = Counter()
    for n in recon:
        tot.update({k: v for k, v in agg[n].items()})
    tw = set().union(*(tasks_with_verdict[n] for n in recon))
    print("reconstruction regimes pooled:", dict(tot), "tasks with a verdict", len(tw))
    print("control_full:", dict(agg["control_full"]))
    print()
    print("== quiet disagreements (reconstruction verdict differs from the real one, no main-tier record), "
          f"every run of every regime: {len(quiet)}")
    for q in quiet:
        print("  ", q["task"], q["regime"], q["run"], "real", q["real"], "recon", q["recon"], "rc", q["rc"],
              "hits", q["hits"], "->", q["counted_as"])
    summary = {"per_regime": per, "pooled": dict(tot), "pooled_tasks_with_verdict": len(tw),
               "classes": {k: sorted(v) for k, v in classes.items()}, "candidates": cand_total,
               "candidates_real_pass": cand_pass, "no_truth": no_truth, "left_out": left_out_pairs,
               "left_out_runs": dict(left_out_runs), "stopped": len(stopped_list),
               "stopped_by_regime": dict(Counter(s[1] for s in stopped_list)), "quiet": quiet,
               "interpreters": dict(interp), "leaks": leak_list, "not_applied": not_applied,
               "per_task": {n: {i: dict(c) for i, c in d.items()} for n, d in per_task.items()}}
    print("\n== JSON")
    print(json.dumps(summary, default=str))


if __name__ == "__main__":
    main()
