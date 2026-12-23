"""scripts/reference_check.py on the committed raw results of the four runs on frozen harnesses
(results/data/dyn_*.tar.gz): before either check its verdicts and silent errors are the reports' in every
regime (results/*_fidelity.json); what the check and the strict check keep is what
results/reference_check.md reports; and that file holds the script's tables."""
import json
import os
import subprocess
import sys

import pytest

from test_abstention_kinds import RUNS, unpack

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FIDELITY = {"out_devfrozen": "devfrozen_fidelity.json", "out_heldout": "heldout_fidelity.json",
            "out_heldout2": "heldout2_fidelity.json", "out_heldout3": "heldout3_fidelity.json"}

# over the 16 reconstruction regimes: reconstructions, verdicts, silent errors; the same kept by the
# check; the same kept by the strict check
POOLED = {
    "out_devfrozen": (1664, 8861, 1, 1664, 8861, 1, 715, 8109, 1),
    "out_heldout": (1600, 5848, 86, 1581, 5670, 1, 539, 5212, 1),
    "out_heldout2": (445, 1112, 0, 445, 1112, 0, 172, 1058, 0),
    "out_heldout3": (1818, 3479, 0, 1818, 3479, 0, 595, 3016, 0),
}
# tasks with a silent error, of those with a verdict: before the checks, after the check, after the strict one
TASKS = {
    "out_devfrozen": (1, 104, 1, 104, 1, 99),
    "out_heldout": (7, 97, 1, 96, 1, 94),
    "out_heldout2": (0, 28, 0, 28, 0, 28),
    "out_heldout3": (0, 99, 0, 99, 0, 88),
}
KEYS = ("pairs", "verdicts", "silent", "pairs_check", "verdicts_check", "silent_check",
        "pairs_strict", "verdicts_strict", "silent_strict")
TASK_KEYS = ("tasks_silent", "tasks_verdict", "tasks_silent_check", "tasks_verdict_check",
             "tasks_silent_strict", "tasks_verdict_strict")


@pytest.mark.parametrize("archive,out_name,tasks", RUNS, ids=[r[1] for r in RUNS])
def test_reference_check(tmp_path, archive, out_name, tasks):
    out = unpack(tmp_path, archive, out_name)
    js = tmp_path / "check.json"
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "reference_check.py"), out,
                        os.path.join(ROOT, "results", tasks), "--json", str(js)],
                       capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    res = json.loads(js.read_text())
    with open(os.path.join(ROOT, "results", FIDELITY[out_name])) as fh:
        fid = json.load(fh)["regimes"]
    for name, r in res["regimes"].items():
        if not r["pairs"]:
            continue
        f = fid[name]
        # before the checks: the reports' verdicts and silent errors
        assert r["verdicts"] == f["n_answered"], name
        assert (r["FR"], r["FA"]) == (f["n_silent_FR"], f["n_silent_FA"]), name
        for s in ("", "_check", "_strict"):
            assert r["silent" + s] == r["FR" + s] + r["FA" + s], name
            assert r["verdicts" + s] == r["verdicts_P" + s] + r["verdicts_N" + s], name
        for s in ("_check", "_strict"):
            assert r["pairs" + s] <= r["pairs"] and r["verdicts" + s] <= r["verdicts"], name
            assert r["silent" + s] <= r["silent"], name
        # the strict check drops all the check drops
        assert r["pairs_strict"] <= r["pairs_check"] and r["verdicts_strict"] <= r["verdicts_check"], name
        assert sum(r["dropped_because"].values()) == r["pairs"] - r["pairs_strict"], name
    po = res["pooled"]
    assert tuple(po[k] for k in KEYS) == POOLED[out_name]
    assert tuple(po[k] for k in TASK_KEYS) == TASKS[out_name]
    with open(os.path.join(ROOT, "results", "reference_check.md")) as fh:
        assert p.stdout.split("\n\nWhy")[0] in fh.read()


def test_usage():
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "reference_check.py")],
                       capture_output=True, text=True)
    assert p.returncode == 2 and "Usage:" in p.stdout
