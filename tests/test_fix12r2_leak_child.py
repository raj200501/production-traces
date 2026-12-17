"""A run in a reconstruction or in a copy that hands the real checkout to another program leaks.

The audit hook sees what this process opens and loads, not what a program it starts reads. A test
that runs ``cat <checkout>/data.txt`` (a path the install baked in) reads the real repository's file
where the run's own tree holds another: its verdict may be the real repository's, so the run is
logged as a leak, as an open would be. So is a program started in the real checkout, and a change
of directory into it.
"""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE
from ghostrepo.runner import SITE_EXTRA


def _setup(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE + SITE_EXTRA)
    real = tmp_path / "real_base"
    real.mkdir()
    (real / "data.txt").write_text("real\n")
    run = tmp_path / "run"
    run.mkdir()
    (run / "data.txt").write_text("copy\n")
    # a sibling whose name begins as the checkout's does: not the checkout
    (tmp_path / "real_base2").mkdir()
    (tmp_path / "real_base2" / "data.txt").write_text("other\n")
    log = tmp_path / "hits.log"
    env = dict(os.environ, PYTHONPATH=str(site), GHOST_ROOT=str(run), GHOST_FORBID=str(real),
               GHOST_HIT_LOG=str(log))
    return real, run, log, env


def _leaks(log):
    if not log.exists():
        return []
    return [x for x in log.read_text().splitlines() if x.startswith("leak ")]


@pytest.mark.parametrize("how", [
    "subprocess.run(['cat', REAL + '/data.txt'], check=True)",
    "subprocess.run('cat ' + REAL + '/data.txt', shell=True, check=True)",
    "subprocess.run(['cat', 'data.txt'], cwd=REAL, check=True)",
    "os.system('cat ' + REAL + '/data.txt')",
    "os.spawnv(os.P_WAIT, '/bin/cat', ['cat', REAL + '/data.txt'])",
    "os.chdir(REAL)",
])
def test_a_program_given_the_real_checkout_is_a_leak(tmp_path, how):
    real, run, log, env = _setup(tmp_path)
    code = "import os, subprocess\nREAL = %r\n%s\n" % (str(real), how)
    subprocess.run([sys.executable, "-c", code], env=env, check=True, cwd=str(run),
                   stdout=subprocess.DEVNULL)
    got = _leaks(log)
    assert got, how
    assert all(str(real) in x for x in got)


@pytest.mark.parametrize("how", [
    "subprocess.run(['cat', 'data.txt'], check=True)",
    "subprocess.run(['cat', os.path.join(os.getcwd(), 'data.txt')], check=True)",
    "subprocess.run(['cat', REAL + '2/data.txt'], check=True)",
    "subprocess.run(['echo', REAL + '.bak'], check=True)",
    "subprocess.run([sys.executable, '-c', 'pass'], check=True)",
])
def test_a_program_that_stays_in_the_run_s_tree_is_no_leak(tmp_path, how):
    real, run, log, env = _setup(tmp_path)
    code = "import os, subprocess, sys\nREAL = %r\n%s\n" % (str(real), how)
    subprocess.run([sys.executable, "-c", code], env=env, check=True, cwd=str(run),
                   stdout=subprocess.DEVNULL)
    assert _leaks(log) == [], how


def test_without_a_forbidden_checkout_nothing_is_logged(tmp_path):
    # a run in the real checkout itself (no GHOST_FORBID) may use it
    real, run, log, env = _setup(tmp_path)
    del env["GHOST_FORBID"]
    code = "import subprocess\nsubprocess.run(['cat', %r], check=True)\n" % str(real / "data.txt")
    subprocess.run([sys.executable, "-c", code], env=env, check=True, cwd=str(real),
                   stdout=subprocess.DEVNULL)
    assert _leaks(log) == []
