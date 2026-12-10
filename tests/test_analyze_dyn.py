"""The audit analysis: the selection effect of an abstaining grader on the reward's base rate."""

import math
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from analyze_dyn import boot_stat, selection_effect  # noqa: E402


def _c(given_pos, skip_pos, given_neg, skip_neg):
    return Counter(abst_P=given_pos, abst_skip_P=skip_pos, abst_N=given_neg, abst_skip_N=skip_neg)


def test_abstaining_more_on_wrong_patches_raises_the_share_of_correct_ones_among_verdicts():
    # half the candidates are correct; every correct one gets a verdict, half the wrong ones do
    r = selection_effect([_c(2, 0, 1, 1), _c(2, 0, 1, 1), _c(2, 0, 1, 1)])
    assert r["real_pass_rate"][0] == 0.5
    assert math.isclose(r["answered_pass_rate"][0], 2 / 3)
    assert math.isclose(r["answered_pass_shift"][0], 2 / 3 - 0.5)
    assert math.isclose(r["coverage_ratio_neg_to_pos"][0], 0.5)
    # identical tasks: every resample gives the estimate
    assert math.isclose(r["answered_pass_shift"][1], r["answered_pass_shift"][2])


def test_abstention_independent_of_correctness_leaves_the_base_rate():
    r = selection_effect([_c(1, 1, 3, 3), _c(2, 2, 1, 1)])
    assert math.isclose(r["answered_pass_shift"][0], 0.0, abs_tol=1e-12)
    assert math.isclose(r["coverage_ratio_neg_to_pos"][0], 1.0)
    lo, hi = r["answered_pass_shift"][1:]
    assert lo <= 0.0 <= hi


def test_boot_stat_drops_undefined_resamples():
    # a statistic undefined on some resamples (no wrong candidate drawn) still gets an interval
    rows = [[1, 0], [0, 1]]
    est, lo, hi = boot_stat(rows, lambda x: x[0] / x[1] if x[1] else float("nan"))
    assert (est, lo, hi) == (1.0, 0.0, 1.0)  # resamples give 0/2 or 1/1; 2/0 is left out
    assert all(math.isnan(v) for v in boot_stat([], lambda x: 0.0))


def test_every_footprint_regime_names_the_footprints_it_is_built_from():
    from analyze_dyn import REGIME_ORDER, fp_footprints

    for name in REGIME_ORDER:
        fps = fp_footprints(name)
        assert bool(fps) == name.startswith("fp_"), name
        assert fps <= {"base", "gold", "base_funcs", "gold_funcs"}, (name, fps)
    assert fp_footprints("fp_both_funcs_nofacts") == {"base_funcs", "gold_funcs"}


def test_a_run_whose_only_record_is_a_missing_module_gets_a_main_tier_verdict_and_no_any_tier_one():
    from analyze_dyn import grade

    req = ["t::a", "t::b"]
    passed = {t: "PASSED" for t in req}
    failed = {"t::a": "FAILED", "t::b": "PASSED"}
    task = {"REQ_F2P": ["t::a"], "REQ_P2P": ["t::b"], "discriminative": ["t::a"],
            "real_gold": {"status": passed}, "real_base": {"status": failed},
            "candidates": [{"hash": "c1", "real": False}, {"hash": "c2", "real": True}],
            "real_runs": {"c1": {"status": failed}, "c2": {"status": passed}}}
    reg = {"runs": {"gold": {"status": passed, "verdict": True, "hits": {}},
                    "base": {"status": failed, "verdict": False, "hits": {}},
                    # wrongly failed, and the only record is a module nobody disclosed
                    "c2": {"status": failed, "verdict": False, "hits": {"nomodule": 1}},
                    "c1": {"status": failed, "verdict": False, "hits": {"gap": 2}}}}
    c = grade(task, reg)
    assert (c["abst_P"], c["abst_FN"], c["abst_skip_N"]) == (1, 1, 1)  # a silent false reject (main tier)
    assert (c["absany_P"], c["absany_skip_P"], c["absany_skip_N"]) == (0, 1, 1)  # the any tier abstains


def test_a_listing_in_the_complete_control_is_no_gap():
    from analyze_dyn import grade

    req = ["t::a"]
    task = {"REQ_F2P": req, "REQ_P2P": [], "discriminative": req,
            "real_gold": {"status": {"t::a": "PASSED"}}, "real_base": {"status": {"t::a": "FAILED"}},
            "candidates": [{"hash": "c", "real": True}], "real_runs": {"c": {"status": {"t::a": "PASSED"}}}}
    runs = {"gold": {"status": {"t::a": "PASSED"}, "verdict": True, "hits": {}},
            "base": {"status": {"t::a": "FAILED"}, "verdict": False, "hits": {}},
            "c": {"status": {"t::a": "PASSED"}, "verdict": True, "hits": {"dirgap": 1}}}
    assert grade(task, {"runs": runs})["abst_skip_P"] == 1  # elsewhere a listing is a gap
    c = grade(task, {"runs": runs, "_complete": True})
    assert (c["abst_P"], c["abst_TP"], c["abst_skip_P"]) == (1, 1, 0)
