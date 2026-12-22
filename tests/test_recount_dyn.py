"""The committed raw results of the three runs on frozen harnesses (results/data/dyn_*.tar.gz) give,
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
]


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
                        str(tmp_path / out_name), os.path.join(ROOT, "results", tasks)],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.split("\n== JSON\n", 1)[1])


@pytest.mark.parametrize("archive,out_name,tasks,report", RUNS, ids=[r[1] for r in RUNS])
def test_recount_gives_the_reports_counts(tmp_path, archive, out_name, tasks, report):
    mine = recount(tmp_path, archive, out_name, tasks)
    rep = json.load(open(os.path.join(ROOT, "results", report)))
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
