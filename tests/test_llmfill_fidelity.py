"""LLM fill against the ghost of the same trace (scripts/llmfill_fidelity.py)."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from llmfill_fidelity import ranks, spearman, summarize, task_row  # noqa: E402

from ghostrepo.runner import SIGNAL_CORE  # noqa: E402

P, F = "PASSED", "FAILED"


def _run(t1, t2, verdict=None, hits=None):
    r = {"status": {"t1": t1, "t2": t2}, "hits": hits or {}}
    if verdict is not None:
        r["verdict"] = verdict
    return r


def _task():
    gold, base = _run(P, P, True), _run(F, P, False)
    return {
        "instance_id": "o__r-1", "REQ_F2P": ["t1"], "REQ_P2P": ["t2"], "discriminative": ["t1"],
        "real_gold": {"status": {"t1": P, "t2": P}}, "real_base": {"status": {"t1": F, "t2": P}},
        "real_runs": {"good": {"status": {"t1": P, "t2": P}}, "bad": {"status": {"t1": F, "t2": P}}},
        "candidates": [{"hash": "good", "real": True}, {"hash": "bad", "real": False}],
        "regimes": {
            # the fill passes the bad patch and says nothing
            "llm_fill_f0": {"runs": {"gold": gold, "base": base, "good": _run(P, P), "bad": _run(P, P)}},
            # the ghost passes it too, but the run executed code the ghost does not have
            "trace_f0": {"runs": {"gold": gold, "base": base, "good": _run(P, P),
                                  "bad": _run(P, P, hits={SIGNAL_CORE[0]: 1})}},
        },
    }


def test_ranks_average_ties():
    assert list(ranks(np.array([3.0, 1.0, 2.0, 2.0]))) == [4.0, 1.0, 2.5, 2.5]


def test_spearman_monotone_and_degenerate():
    s = spearman(range(10), [x * x for x in range(10)], n_perm=2000)
    assert abs(s["rho"] - 1.0) < 1e-12 and s["p"] < 0.01
    assert spearman([1, 2, 3], [5, 5, 5])["rho"] is None


def test_fill_error_is_silent_ghost_abstains():
    row = task_row(_task(), {"o__r-1": {"recalled": 30, "unforced": 100}})
    assert row["verdicts"] == 2 and row["fill_valid"]
    assert row["fill_strict_FA"] == 1 and row["fill_strict_FR"] == 0 and row["fill_val_FA"] == 1
    assert row["fill_signalled_runs"] == 0
    # 4 runs with a real counterpart x 2 tests; only the bad patch's t1 differs
    assert (row["fill_test_flips"], row["fill_tests_compared"]) == (1, 8)
    assert row["ghost_strict_errors"] == 1 and row["ghost_answered"] == 1 and row["ghost_silent_errors"] == 0
    s = summarize([row])
    assert s["fill_strict_error_rate"][0] == 0.5 and s["ghost_coverage"][0] == 0.5
    assert s["ghost_silent_error_rate"][0] == 0.0
