"""The committed raw results of the four runs on frozen harnesses (results/data/dyn_*.tar.gz) give,
recounted by scripts/recount_dyn.py (which shares no code with the harness or its analysis), the
verdicts and silent errors the committed reports give."""
import json
import os
import subprocess
import sys
import tarfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RUNS = [  # archive, the directory it unpacks into, task list, report
    ("dyn_devfrozen.tar.gz", "out_devfrozen", "audit_tasks.json", "devfrozen_report.json"),
    ("dyn_heldout.tar.gz", "out_heldout", "heldout_tasks.json", "heldout_report.json"),
    ("dyn_heldout2.tar.gz", "out_heldout2", "heldout2_tasks.json", "heldout2_report.json"),
    ("dyn_heldout3.tar.gz", "out_heldout3", "heldout3_tasks.json", "heldout3_report.json"),
]


# base verdicts, of them quiet; gold verdicts, of them quiet: pooled over the reconstruction regimes. The
# first held-out run's 19 quiet rejections of the gold patch all come from its silent-error causes
# (results/heldout_causes.md: A esper, com2ann; B planet, build-339; C schema; D geopandas; E porespy)
REFERENCE = {
    "out_devfrozen": (828, 0, 746, 0),
    "out_heldout": (673, 0, 572, 19),
    "out_heldout2": (204, 0, 172, 0),
    "out_heldout3": (701, 0, 740, 0),
}

# by task, each task one trial, over the reconstruction regimes: tasks with a silent false accept of those
# with a verdict on a candidate the real repository fails; the same for false rejects of passing ones;
# tasks with a quiet rejection of the gold patch of those with a gold verdict; tasks with a quiet acceptance
# of the base of those with a base verdict. The first run's 7% of tasks with a silent error was false
# rejects (6 of its 7 tasks), and its quiet gold rejections cover those six and build-339.
BY_TASK = {
    "out_devfrozen": {"false_accept": (0, 102), "false_reject": (1, 103), "gold_quiet_reject": (0, 103),
                      "base_quiet_accept": (0, 99), "gold_quiet_reject_out_of_sample": (0, 101),
                      "base_quiet_accept_out_of_sample": (0, 99)},
    "out_heldout": {"false_accept": (1, 96), "false_reject": (6, 97), "gold_quiet_reject": (7, 98),
                    "base_quiet_accept": (0, 96), "gold_quiet_reject_out_of_sample": (7, 98),
                    "base_quiet_accept_out_of_sample": (0, 96)},
    "out_heldout2": {"false_accept": (0, 28), "false_reject": (0, 28), "gold_quiet_reject": (0, 28),
                     "base_quiet_accept": (0, 28), "gold_quiet_reject_out_of_sample": (0, 28),
                     "base_quiet_accept_out_of_sample": (0, 28)},
    "out_heldout3": {"false_accept": (0, 95), "false_reject": (0, 6), "gold_quiet_reject": (0, 120),
                     "base_quiet_accept": (0, 92), "gold_quiet_reject_out_of_sample": (0, 118),
                     "base_quiet_accept_out_of_sample": (0, 92)},
}
# verdicts and silent errors of the regimes built from traces (trace_*, stitch_*) and from footprints (fp_*)
GROUPS = {"out_devfrozen": ((1007, 0), (7854, 1)), "out_heldout": ((327, 26), (5521, 60)),
          "out_heldout2": ((28, 0), (1084, 0)), "out_heldout3": ((190, 0), (3289, 0))}
# the reference runs out of sample (not the run whose traced real run gave the regime's footprint):
# base verdicts, quiet; gold verdicts, quiet
OUT_OF_SAMPLE = {"out_devfrozen": (251, 0, 363, 0), "out_heldout": (179, 0, 278, 12),
                 "out_heldout2": (51, 0, 79, 0), "out_heldout3": (194, 0, 335, 0)}
# candidate runs whose abstention rests only on pytest's fixture probe (all records known), how many of
# their verdicts would differ from the real one, and those undecided (5 examples, all the probe)
PROBE = {"out_devfrozen": (226, 0, 42), "out_heldout": (174, 0, 30), "out_heldout2": (19, 0, 7),
         "out_heldout3": (95, 0, 16)}


def recount(tmp_path, archive, out_name, tasks):
    with tarfile.open(os.path.join(ROOT, "results", "data", archive)) as tf:
        members = tf.getmembers()
        assert members and all(m.isreg() and m.name.startswith(out_name + "/") and m.name.endswith(".json")
                               and ".." not in m.name for m in members)
        if hasattr(tarfile, "data_filter"):
            tf.extractall(tmp_path, filter="data")
        else:
            tf.extractall(tmp_path)
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "recount_dyn.py"),
                        str(tmp_path / out_name), os.path.join(ROOT, "results", tasks),
                        "--without", os.path.join(ROOT, "results", "heldout3_cuts.json")],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.split("\n== JSON\n", 1)[1])


@pytest.mark.parametrize("archive,out_name,tasks,report", RUNS, ids=[r[1] for r in RUNS])
def test_recount_gives_the_reports_counts(tmp_path, archive, out_name, tasks, report):
    mine = recount(tmp_path, archive, out_name, tasks)
    rep = json.load(open(os.path.join(ROOT, "results", report)))
    if isinstance(rep, list):  # set 3's report holds set 2's block beside its own: this run's block
        (rep,) = [r for r in rep if r["task_list"]["path"] == "results/" + tasks]
    allr, ctrl = rep["silent_all_reconstructions"], rep["silent_control_full"]
    pooled = mine["pooled"]
    assert pooled.get("verdicts", 0) == allr["verdicts"]
    assert pooled.get("silent", 0) == allr["silent"]
    assert pooled.get("silent_FR", 0) == allr["silent_FR"]
    assert pooled.get("silent_FA", 0) == allr["silent_FA"]
    assert pooled.get("stopped", 0) == allr["stopped"]
    assert mine["pooled_tasks_with_verdict"] == allr["tasks_answered"]
    c = mine["per_regime"]["control_full"]
    assert (c["verdicts"], c["silent"]) == (ctrl["verdicts"], ctrl["silent"])
    # every quiet disagreement the recount counts is one of the report's silent errors
    counted = [q for q in mine["quiet"] if q["counted_as"].startswith("silent error")]
    assert len(counted) == allr["silent"] + ctrl["silent"]
    # the candidates with a real verdict, those left out without one, and the runs that read the checkout
    t = rep["tasks"]
    assert (mine["candidates"], mine["candidates_real_pass"]) == (t["candidates"], t["candidates_real_pass"])
    n = lambda x: len(x) if isinstance(x, list) else x
    assert len(mine["no_truth"]) == (n(t["candidates_real_stopped"]) + n(t.get("candidates_real_leak", 0))
                                     + n(t.get("candidates_real_unsettled", 0)))
    assert len(mine["leaks"]) == sum(rep["leak_runs"].values())
    # the reference runs (base and gold in every reconstruction regime): verdicts and quiet disagreements
    ref = mine["reference_pooled"]
    got = tuple(ref[lab].get(k, 0) for lab in ("base", "gold") for k in ("verdicts", "quiet"))
    assert got == REFERENCE[out_name]
    # (a stopped run that logged nothing is listed among the quiet disagreements but counted as stopped)
    quiet_ref = [q for q in mine["quiet"] if q["run"] in ("base", "gold") and q["regime"] != "control_full"
                 and "regime left out" not in q["counted_as"] and "stopped" not in q["counted_as"]]
    assert len(quiet_ref) == ref["base"].get("quiet", 0) + ref["gold"].get("quiet", 0)
    oos = mine["reference_out_of_sample"]
    assert tuple(oos[lab].get(k, 0) for lab in ("base", "gold") for k in ("verdicts", "quiet")) == OUT_OF_SAMPLE[out_name]
    # by task: the shares, and the tasks with a silent error are the report's
    for key, (k, n) in BY_TASK[out_name].items():
        b = mine["by_task"][key]
        assert (b["k"], b["n"]) == (k, n), key
    silent_tasks = {q["task"] for q in counted if not q["counted_as"].endswith("(control)")}
    assert silent_tasks == set(mine["by_task"]["false_accept"]["tasks"]) | set(mine["by_task"]["false_reject"]["tasks"])
    pr = mine["probe_pooled"]
    assert (pr.get("probe_only", 0), pr.get("probe_only_wrong", 0), pr.get("undecided", 0)) == PROBE[out_name]
    g = mine["groups"]
    assert ((g["trace_and_stitch"]["verdicts"], g["trace_and_stitch"]["silent"]),
            (g["footprint"]["verdicts"], g["footprint"]["silent"])) == GROUPS[out_name]
    assert len(g["trace_and_stitch"]["regimes"]) + len(g["footprint"]["regimes"]) == len(mine["per_regime"]) - 1
    for k in ("verdicts", "silent", "silent_FR", "silent_FA", "stopped"):
        assert g["trace_and_stitch"].get(k, 0) + g["footprint"].get(k, 0) == pooled.get(k, 0), k
    # the shares without each list of results/heldout3_cuts.json: the list's tasks, and only they, are out
    cuts = json.load(open(os.path.join(ROOT, "results", "heldout3_cuts.json")))
    listed = {d if isinstance(d, str) else d["instance_id"] for d in json.load(open(os.path.join(ROOT, "results", tasks)))}
    for cut in ("related", "touched"):
        w = mine["by_task_without"][cut]
        assert set(w["left_out"]) <= set(cuts[cut]) & listed
        for key in BY_TASK[out_name]:
            b, c = mine["by_task"][key], w[key]
            assert not set(c["tasks"]) & set(cuts[cut])
            assert set(c["tasks"]) == set(b["tasks"]) - set(cuts[cut])
            assert b["n"] - len(w["left_out"]) <= c["n"] <= b["n"]
    if out_name == "out_heldout2":  # 6 of the second set's 7 tasks of the list touched have a verdict
        # (reframe-hpc__reframe-2656 has none: only trace and stitch regimes, which all abstain)
        assert len(mine["by_task_without"]["touched"]["left_out"]) == 6
        assert mine["by_task_without"]["touched"]["gold_quiet_reject"]["n"] == 22
    if out_name == "out_heldout3":  # 14 of the third set's 15 tasks of the list related have a
        # verdict, and 39 of its 46 of the list touched: 4 were not graded, and in 3 every run
        # counted logged a main-tier record (iterative__shtab-166, Parallel-in-Time__pySDC-235,
        # flyingcircusio__batou-427)
        w = mine["by_task_without"]
        assert (len(w["related"]["left_out"]), len(w["touched"]["left_out"])) == (14, 39)
        # item 5 (c), out of sample, without each list
        assert (w["related"]["gold_quiet_reject_out_of_sample"]["n"],
                w["touched"]["gold_quiet_reject_out_of_sample"]["n"]) == (104, 80)


def test_the_exact_interval_is_clopper_pearsons():
    # the recount's own interval (math.comb, bisection) against scipy's beta quantiles
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import recount_dyn
    finally:
        sys.path.pop(0)
    beta = pytest.importorskip("scipy.stats").beta
    for k, n in [(0, 28), (0, 145), (0, 99), (0, 118), (1, 96), (6, 97), (7, 98), (3, 10), (10, 10), (0, 1),
                 (86, 5848)]:
        lo, hi = recount_dyn.exact_interval(k, n)
        want_lo = 0.0 if k == 0 else beta.ppf(0.025, k, n - k + 1)
        want_hi = 1.0 if k == n else beta.ppf(0.975, k + 1, n - k)
        assert abs(lo - want_lo) < 1e-9 and abs(hi - want_hi) < 1e-9, (k, n, lo, hi, want_lo, want_hi)
    lo, hi = recount_dyn.exact_interval(0, 0)
    assert lo != lo and hi != hi  # nan: no case
