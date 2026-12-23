"""scripts/grading_cost.py on the committed raw results of the four runs on frozen harnesses
(results/data/dyn_*.tar.gz): it counts the runs and the answered runs scripts/abstention_kinds.py counts,
in every regime; its medians are those results/grading_cost.md reports; and that file holds its tables."""
import json
import os
import subprocess
import sys

import pytest

from test_abstention_kinds import RUNS, unpack

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# answered runs' time over their real runs', median: fp_both_funcs, control_full; trace_f0, every run
MEDIANS = {
    "out_devfrozen": (1.05, 1.00, 0.72),
    "out_heldout": (1.13, 1.01, 0.74),
    "out_heldout2": (1.09, 1.03, 0.93),
    "out_heldout3": (1.14, 1.06, 0.77),
}
REAL_MEDIAN = {"out_devfrozen": 1.28, "out_heldout": 0.69, "out_heldout2": 1.02, "out_heldout3": 1.33}


def run(script, *args):
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", script), *args],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout


@pytest.mark.parametrize("archive,out_name,tasks", RUNS, ids=[r[1] for r in RUNS])
def test_cost(tmp_path, archive, out_name, tasks):
    out = unpack(tmp_path, archive, out_name)
    task_list = os.path.join(ROOT, "results", tasks)
    cost_js, kinds_js = tmp_path / "cost.json", tmp_path / "kinds.json"
    table = run("grading_cost.py", out, task_list, "--json", str(cost_js))
    run("abstention_kinds.py", out, task_list, "--json", str(kinds_js))
    cost, kinds = json.loads(cost_js.read_text()), json.loads(kinds_js.read_text())
    # the same runs, and the same answered runs, in every regime
    assert set(cost) == {name for name, a in kinds.items() if a["candidates"]}
    for name, c in cost.items():
        k = kinds[name]
        assert c["runs"] == k["candidates"] and c["answered_ratio"]["n"] == k["answered"], name
        assert c["tasks"] == k["tasks"] and c["stopped"] == k["stopped"], name
        for s in (c["ratio"], c["answered_ratio"], c["real_secs"]):
            if s["n"]:
                assert 0 < s["q1"] <= s["median"] <= s["q3"], name
    fbf, ctl, tf0 = MEDIANS[out_name]
    assert round(cost["fp_both_funcs"]["answered_ratio"]["median"], 2) == fbf
    assert round(cost["control_full"]["answered_ratio"]["median"], 2) == ctl
    assert round(cost["trace_f0"]["ratio"]["median"], 2) == tf0
    # every regime grades the same candidates on the same real runs where it is not left out
    assert round(cost["control_full"]["real_secs"]["median"], 2) == REAL_MEDIAN[out_name]
    with open(os.path.join(ROOT, "results", "grading_cost.md")) as fh:
        assert table in fh.read()


def test_usage():
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "grading_cost.py")],
                       capture_output=True, text=True)
    assert p.returncode == 2 and "usage:" in p.stdout
