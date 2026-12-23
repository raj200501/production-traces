"""scripts/selection_table.py prints the selection effect the committed fidelity summaries hold, and
results/selection_effect.md is its output on them."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = ["development, frozen=results/devfrozen_fidelity.json", "held-out set 1=results/heldout_fidelity.json",
        "held-out set 2=results/heldout2_fidelity.json", "held-out set 3=results/heldout3_fidelity.json"]


def table(*args):
    return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "selection_table.py"), *args],
                          cwd=ROOT, check=True, capture_output=True, text=True).stdout


def test_rows_from_the_committed_summaries():
    out = table(*RUNS)
    lines = out.splitlines()
    assert lines[0].startswith("| run | regime |") and len(lines) == 2 + len(RUNS) * 9
    row = next(x for x in lines if x.startswith("| held-out set 1 | `fp_base` |"))
    assert "| 354 | 1016 |" in row and "| 46.9 | 38.4 |" in row and "-8.4 [-13.7, -3.7] / 1.41 [1.16, 1.78]" in row
    row = next(x for x in lines if x.startswith("| development, frozen | `fp_both_funcs` |"))
    assert "+2.3 [+1.1, +3.7] / 0.91 [0.86, 0.96]" in row
    row = next(x for x in lines if x.startswith("| held-out set 3 | `fp_both_funcs` |"))
    assert "| 425 | 643 |" in row and "| 3.4 | 4.0 |" in row and "+0.6 [-1.3, +2.5] / 0.85 [0.62, 1.87]" in row
    # no "-0.0": a bound that rounds to zero has no sign
    assert "-0.0" not in out and "+0.0" not in out


def test_the_committed_table_is_the_scripts_output():
    with open(os.path.join(ROOT, "results", "selection_effect.md")) as fh:
        text = fh.read()
    assert table(*RUNS) in text


def test_usage_without_runs():
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "selection_table.py")],
                       capture_output=True, text=True)
    assert p.returncode == 2 and "usage:" in p.stdout
