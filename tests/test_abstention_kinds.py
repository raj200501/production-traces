"""scripts/abstention_kinds.py on the committed raw results of the four runs on frozen harnesses
(results/data/dyn_*.tar.gz): the candidates each regime answers are the README's, the kinds are counted,
the runs' endings, the split by real verdict and the tasks add up, and results/abstention_kinds.md,
results/task_yield.md and the second table of results/selection_effect.md are the script's output."""
import json
import os
import subprocess
import sys
import tarfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RUNS = [  # archive, the directory it unpacks into, task list
    ("dyn_devfrozen.tar.gz", "out_devfrozen", "audit_tasks.json"),
    ("dyn_heldout.tar.gz", "out_heldout", "heldout_tasks.json"),
    ("dyn_heldout2.tar.gz", "out_heldout2", "heldout2_tasks.json"),
    ("dyn_heldout3.tar.gz", "out_heldout3", "heldout3_tasks.json"),
]

# candidates, answered: trace_f0, fp_both_funcs, control_full (the README's table)
ANSWERED = {
    "out_devfrozen": {"trace_f0": (1241, 72), "fp_both_funcs": (1241, 1056), "control_full": (1241, 1241)},
    "out_heldout": {"trace_f0": (1016, 0), "fp_both_funcs": (1016, 816), "control_full": (1016, 995)},
    "out_heldout2": {"trace_f0": (186, 0), "fp_both_funcs": (179, 157), "control_full": (186, 186)},
    "out_heldout3": {"trace_f0": (630, 16), "fp_both_funcs": (643, 425), "control_full": (649, 643)},
}

# trace_f0's abstained runs: no required test ran, of those an import failed, of those a gap; every
# required test ran, of those one or more passed (results/abstention_kinds.md)
ENDED = {
    "out_devfrozen": (936, 924, 0, 233, 104),
    "out_heldout": (897, 894, 0, 119, 34),
    "out_heldout2": (153, 153, 0, 33, 11),
    "out_heldout3": (529, 523, 0, 85, 22),
}

# fp_base by real verdict: correct, answered, logged a gap; wrong, answered, logged a gap
# (results/selection_effect.md)
VERDICT = {
    "out_devfrozen": (624, 267, 331, 617, 323, 243),
    "out_heldout": (476, 136, 295, 540, 218, 259),
    "out_heldout2": (61, 19, 30, 118, 62, 53),
    "out_heldout3": (22, 17, 5, 627, 268, 182),
}
# fp_base's shift in points, between tasks, within tasks (results/selection_effect.md)
SHIFT = {
    "out_devfrozen": (-5.0, 0.4, -5.4),
    "out_heldout": (-8.4, -0.9, -7.5),
    "out_heldout2": (-10.6, -9.7, -0.9),
    "out_heldout3": (2.6, 2.3, 0.2),
}
# tasks graded, with any candidate answered, with a correct and a wrong candidate, with one of each
# answered, with the real verdict on one of each, with every candidate answered (results/task_yield.md)
TASKS = {
    "out_devfrozen": {"trace_f0": (104, 7, 104, 6, 6, 5), "fp_both_funcs": (104, 96, 104, 91, 91, 65)},
    "out_heldout": {"trace_f0": (100, 0, 100, 0, 0, 0), "fp_both_funcs": (100, 86, 100, 82, 80, 59),
                    "trace_f0_facts": (100, 2, 100, 2, 0, 2)},
    "out_heldout2": {"trace_f0": (29, 0, 29, 0, 0, 0), "fp_both_funcs": (28, 26, 28, 23, 23, 19)},
    "out_heldout3": {"trace_f0": (113, 3, 2, 0, 0, 3), "fp_both_funcs": (117, 86, 2, 2, 2, 65)},
}
# runs in which some required tests had an outcome and others did not: one development candidate
# (datadriventests__ddt-98 4d645319) in eight regimes
SOME_RAN = {
    "out_devfrozen": {"trace_f0_files", "stitch_files", "fp_gold", "fp_both", "fp_both_funcs",
                      "fp_both_funcs_nofacts", "fp_base_files", "fp_gold_files"},
    "out_heldout": set(),
    "out_heldout2": set(),
    "out_heldout3": set(),
}
FIDELITY = {"out_devfrozen": "devfrozen_fidelity.json", "out_heldout": "heldout_fidelity.json",
            "out_heldout2": "heldout2_fidelity.json", "out_heldout3": "heldout3_fidelity.json"}
# regimes that answered any candidate: all 17 on the development tasks; on held-out set 1 all but
# trace_f0; on held-out set 2 all but trace_f0, trace_f0_facts, trace_f1 and trace_s0; on held-out
# set 3 all but trace_s0
ANSWERING = {"out_devfrozen": 17, "out_heldout": 16, "out_heldout2": 13, "out_heldout3": 16}
SEL_REGIMES = ("fp_base,fp_gold,fp_both,fp_base_funcs,fp_both_funcs,fp_both_funcs_nofacts,fp_base_files,"
               "fp_gold_files,control_full")


def unpack(tmp_path, archive, out_name):
    with tarfile.open(os.path.join(ROOT, "results", "data", archive)) as tf:
        members = tf.getmembers()
        assert members and all(m.isreg() and m.name.startswith(out_name + "/") and m.name.endswith(".json")
                               and ".." not in m.name for m in members)
        if hasattr(tarfile, "data_filter"):
            tf.extractall(tmp_path, filter="data")
        else:
            tf.extractall(tmp_path)
    return str(tmp_path / out_name)


def run(*args):
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "abstention_kinds.py"), *args],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout


def shift_parts(a):
    """The selection effect's shift and its parts between and within tasks, in points (None with no
    candidate answered), computed here from the script's counts."""
    n, k = a["candidates"], a["answered"]
    if not n or not k:
        return None
    p_all, p_ans, p_ind = a["correct"] / n, a["correct_answered"] / k, a["indep_correct_answered"] / k
    return 100 * (p_ans - p_all), 100 * (p_ind - p_all), 100 * (p_ans - p_ind)


@pytest.mark.parametrize("archive,out_name,tasks", RUNS, ids=[r[1] for r in RUNS])
def test_answered_and_kinds(tmp_path, archive, out_name, tasks):
    out = unpack(tmp_path, archive, out_name)
    js = tmp_path / "kinds.json"
    table = run(out, os.path.join(ROOT, "results", tasks), "--json", str(js))
    agg = json.loads(js.read_text())
    for name, (n, answered) in ANSWERED[out_name].items():
        a = agg[name]
        assert (a["candidates"], a["answered"]) == (n, answered)
        assert a["answered"] + a["abstained"] == a["candidates"]
        # every abstained run logged a main-tier kind or was stopped
        assert sum(a["combos"].values()) == a["abstained"]
        assert a["stopped_only"] == a["combos"].get("(stopped)", 0)
        assert sum(a["only_kind"].values()) <= a["abstained"]
    # the whole repository logs no gap of any kind
    assert not agg["control_full"]["kinds"].get("gap")
    for name, a in agg.items():
        if not a["candidates"]:
            continue
        # the endings and the verdicts add up
        assert a["none_ran"] + a["all_ran"] + a["some_ran"] == a["abstained"]
        assert bool(a["some_ran"]) == (name in SOME_RAN[out_name]) and a["some_ran"] <= 1
        assert a["none_ran_import"] <= a["none_ran"] and a["none_ran_gap"] <= a["none_ran"]
        assert a["all_ran_passed_one"] <= a["all_ran"]
        assert a["correct"] + a["wrong"] == a["candidates"]
        assert a["correct_answered"] + a["wrong_answered"] == a["answered"]
        # a run that logged a gap is never answered
        assert a["correct_gap"] <= a["correct"] - a["correct_answered"]
        assert a["wrong_gap"] <= a["wrong"] - a["wrong_answered"]
    t = agg["trace_f0"]
    assert (t["none_ran"], t["none_ran_import"], t["none_ran_gap"], t["all_ran"],
            t["all_ran_passed_one"]) == ENDED[out_name]
    assert t["none_ran"] + t["all_ran"] == t["abstained"]
    b = agg["fp_base"]
    assert (b["correct"], b["correct_answered"], b["correct_gap"], b["wrong"], b["wrong_answered"],
            b["wrong_gap"]) == VERDICT[out_name]
    assert tuple(round(x, 1) for x in shift_parts(b)) == SHIFT[out_name]
    # the shift is the one analyze_dyn.py wrote to the run's fidelity summary, in every regime that
    # answered a candidate; with none answered, neither gives one
    with open(os.path.join(ROOT, "results", FIDELITY[out_name])) as fh:
        fid = json.load(fh)
    fid = fid.get("regimes", fid)
    compared = 0
    for name, a in agg.items():
        mine = shift_parts(a)
        sh = (fid.get(name) or {}).get("answered_pass_shift")
        theirs = None if sh is None or sh[0] is None or sh[0] != sh[0] else 100 * sh[0]
        assert (mine is None) == (theirs is None), name
        if mine is not None:
            assert abs(mine[0] - theirs) < 1e-9 and abs(mine[1] + mine[2] - mine[0]) < 1e-9, name
            compared += 1
    assert compared == ANSWERING[out_name]
    for name, want in TASKS[out_name].items():
        a = agg[name]
        assert (a["tasks"], a["tasks"] - a["tasks_all_abstained"], a["tasks_both"], a["tasks_both_answered"],
                a["tasks_both_right"], a["tasks_all_answered"]) == want
    for name, a in agg.items():
        assert a["tasks_both_right"] <= a["tasks_both_answered"] <= a["tasks_both"] <= a["tasks"]
        assert a["tasks_all_answered"] <= a["tasks"] - a["tasks_all_abstained"]
    # the control answers every candidate with the real verdict wherever it answers one of each
    c = agg["control_full"]
    assert c["tasks_both_right"] == c["tasks_both_answered"]
    # the committed results files hold these tables, each run's in its own section
    with open(os.path.join(ROOT, "results", "abstention_kinds.md")) as fh:
        assert table in fh.read()
    verdict = run(out, os.path.join(ROOT, "results", tasks), "--tables", "verdict", "--regimes", SEL_REGIMES)
    with open(os.path.join(ROOT, "results", "selection_effect.md")) as fh:
        assert verdict in fh.read()
    yield_table = run(out, os.path.join(ROOT, "results", tasks), "--tables", "tasks")
    with open(os.path.join(ROOT, "results", "task_yield.md")) as fh:
        assert yield_table in fh.read()


def test_one_trace_fails_at_import_on_held_out_set_2(tmp_path):
    out = unpack(tmp_path, "dyn_heldout2.tar.gz", "out_heldout2")
    js = tmp_path / "kinds.json"
    run(out, os.path.join(ROOT, "results", "heldout2_tasks.json"), "--json", str(js), "--regimes", "trace_f0")
    a = json.loads(js.read_text())["trace_f0"]
    assert a["abstained"] == 186 and not a["kinds"].get("gap") and not a["kinds"].get("gap_out")
    importish = {"undef", "undef_out", "nsinit", "stub"}
    assert all(set(c.split(" + ")) & importish for c in a["combos"])
    # 153 of them ran no required test, each with an import failure in its output
    assert a["none_ran"] == a["none_ran_import"] == 153 and a["none_ran_tasks"] == 23


def test_usage():
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "abstention_kinds.py")],
                       capture_output=True, text=True)
    assert p.returncode == 2 and "usage:" in p.stdout
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "abstention_kinds.py"), "a", "b",
                        "--tables", "kinds,nope"], capture_output=True, text=True)
    assert p.returncode == 2 and "usage:" in p.stdout
