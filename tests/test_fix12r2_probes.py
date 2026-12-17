"""Regression tests for probes of a path the reconstruction lacks where nothing says the real
repository lacks it too. After the unseen-open fix (test_fix12_unseen_open) a read of such a path
was a data gap (main tier), but a probe of it logged only "nofile" (the lowest tier): in the
held-out task keleshev__schema-247 a test asked os.path.isfile("LICENSE-MIT") and
os.path.exists("./hai"), and a program that decides on such a probe takes the other branch there
silently. A probe that finds missing a path the real repository may hold is a data gap now, by
the same test as a read (_ghost_may_hold), whoever makes it: the program's code, a library looking
on its behalf (a configuration file in the working directory, a .pkg file), or another program
(test -f, [ -e ], stat). Quiet stay what is known missing (a footprint's known_absent, below a
directory known whole or a regular file, what the patch or the run removed, rm and unlink now
included), a module file, a test's file, and the tools that probe for their own ends: pytest
looking for its configuration and conftest files, which every regime has whole (VERIFIER_FILES,
which now names every configuration file pytest looks for), and these hooks.

Each test fails on the commit before the fix."""

import os
import re
import subprocess
import sys

import pytest

from ghostrepo import cli
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, apply_patch_edits
from ghostrepo.runner import SIGNAL_MAIN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import dyn_run  # noqa: E402

CORE = "import os\n\n\ndef probe(p):\n    return os.path.exists(p)\n"
LINES = {"pkg/__init__.py": {1: ""}, "pkg/core.py": dict(enumerate(CORE.split("\n")[:5], 1)),
         "data/known.txt": {1: "x"}, "keep.txt": {1: "x"}, "old.cfg": {1: "x"}}
LENGTHS = {"pkg/__init__.py": 1, "pkg/core.py": 5, "data/known.txt": 1, "keep.txt": 1, "old.cfg": 1}
REMOVE_OLD_CFG = ("diff --git a/old.cfg b/old.cfg\ndeleted file mode 100644\n"
                  "--- a/old.cfg\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")


def _setup(tmp_path, **world):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world(LINES, LENGTHS, set(LINES), **world).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _hits(log):
    # what the run logged, but the external programs it started (any tier)
    return [h for h in log.read_text().split("\n") if h and not h.startswith("extproc ")] if log.exists() else []


def _run(py, root, env, log, code):
    (root / "t.py").write_text(code)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return _hits(log)


def _has_pytest(py):
    return subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode == 0


# each probe finds its path missing and logs one data gap for it, and nothing else
GAP = ("import os\n"
       "def logged():\n"
       "    if not os.path.exists(os.environ['GHOST_HIT_LOG']):\n        return []\n"
       "    with open(os.environ['GHOST_HIT_LOG']) as fh:\n        return fh.read().split('\\n')[:-1]\n"
       "def gap(path, f, *a):\n"
       "    n = len(logged())\n"
       "    try:\n        r = f(*a)\n    except OSError:\n        r = None\n"
       "    assert not r, (path, f, r)\n"
       "    assert logged()[n:] == ['datagap ' + path], (path, f, logged()[n:])\n")


def test_a_probe_of_a_path_the_real_repository_may_hold_is_a_main_tier_gap(tmp_path, py):
    # no trace showed LICENSE-MIT, docs/ or data/table.csv (data/ is known in part): the real
    # repository may hold them, and a program that decides on the probe goes another way there
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import glob, pathlib, shutil, pkg.core\n" + GAP +
                "gap('LICENSE-MIT', os.path.exists, 'LICENSE-MIT')\n"
                "gap('NOTICE', os.path.isfile, 'NOTICE')\n"
                "gap('docs', os.path.isdir, 'docs')\n"
                "gap('AUTHORS', os.path.getsize, 'AUTHORS')\n"
                "gap('HISTORY', os.stat, 'HISTORY')\n"
                "gap('CHANGES', os.lstat, 'CHANGES')\n"
                "gap('TODO', os.access, 'TODO', os.R_OK)\n"
                "gap('data/table.csv', pathlib.Path('data/table.csv').exists)\n"
                "gap('data/b.csv', pathlib.Path('data/b.csv').is_file)\n"
                "gap('examples', pathlib.Path('examples').is_dir)\n"
                "gap('data/c.csv', pathlib.Path('data/c.csv').stat)\n"
                "gap('README.md', glob.glob, 'README.md')\n"
                "gap('scripts/release.sh', shutil.which, './scripts/release.sh')\n"
                # the repository's own code (as schema's tests: os.path.exists("./hai"))
                "gap('hai', pkg.core.probe, './hai')\n"
                # asked again: noted once
                "n = len(logged())\n"
                "assert not os.path.exists('LICENSE-MIT') and len(logged()) == n\n")
    assert len(hits) == 14 and all(h.startswith("datagap ") for h in hits), hits
    assert all(h.split()[0] in SIGNAL_MAIN for h in hits)


def test_a_probe_of_a_path_known_missing_from_the_real_repository_too_is_no_gap(tmp_path, py):
    # known absent (a verifier footprint's run found gone.txt missing), below a directory known
    # whole (data/) or a regular file, what the patch removed (old.cfg) or this process removed, a
    # test's file, a module file (a compiled one "nofile", as before): "nofile" at most. Then an
    # unknown path probed: the gap, so the hooks were watching. And once a process of the run may
    # have moved there what the reconstruction lacks (the run's marker: _ghost_absent_off), the path
    # below known_absent may be held after all
    root, log, env = _setup(tmp_path, complete_dirs={"data"}, known_absent={"gone.txt"})
    apply_patch_edits(str(root), REMOVE_OLD_CFG)
    hits = _run(py, root, env, log,
                "import os, pathlib\n"
                "for p in ('gone.txt', 'gone.txt/x', 'data/other.txt', 'keep.txt/x', 'old.cfg',\n"
                "          'tests/data/x.json', 'pkg/extra.py', 'tools/gen.py', 'pkg/_speedups.so'):\n"
                "    assert not os.path.exists(p) and not pathlib.Path(p).is_file()\n"
                "os.remove('keep.txt')\n"
                "assert not os.path.exists('keep.txt')\n"
                "assert not os.path.exists('LICENSE-MIT')\n"
                "open(os.environ['GHOST_HIT_LOG'] + '.absent_off', 'w').close()\n"
                "assert not os.path.isfile('gone.txt')\n")
    assert hits == ["nofile gone.txt", "nofile gone.txt/x", "nofile data/other.txt", "nofile keep.txt/x",
                    "nofile old.cfg", "nofile pkg/_speedups.so", "nofile keep.txt", "datagap LICENSE-MIT",
                    "datagap gone.txt"], hits


def test_what_a_program_the_run_started_removed_is_missing_from_the_real_repository_too(tmp_path, py):
    # rm and unlink remove what their words name, as os.remove does: a probe of it afterwards is
    # no gap. A name rm was given that was not there is not known missing for that
    root, log, env = _setup(tmp_path)
    (root / "build" / "lib").mkdir(parents=True)
    (root / "build" / "lib" / "x.txt").write_text("x")
    hits = _run(py, root, env, log,
                "import os, subprocess\n"
                "subprocess.run(['rm', '-f', 'keep.txt', 'NOTICE'], check=True)\n"
                "subprocess.run('rm -r build && unlink old.cfg', shell=True, check=True)\n"
                "for p in ('keep.txt', 'build', 'build/lib/x.txt', 'old.cfg', 'NOTICE'):\n"
                "    assert not os.path.exists(p)\n")
    assert hits == ["nofile keep.txt", "nofile build", "nofile build/lib/x.txt", "nofile old.cfg",
                    "datagap NOTICE"], hits


def test_a_root_known_whole_holds_nothing_else(tmp_path, py):
    # a footprint's regimes know the root whole (and each directory it listed): what is missing at
    # the root is missing from the real repository too; a directory the trace saw in part is not
    # known so
    root, log, env = _setup(tmp_path, complete_dirs={"."})
    hits = _run(py, root, env, log,
                "import os\n"
                "for p in ('LICENSE-MIT', 'docs/conf.txt', 'matplotlibrc', 'data/table.csv'):\n"
                "    assert not os.path.exists(p)\n")
    assert hits == ["nofile LICENSE-MIT", "nofile docs/conf.txt", "nofile matplotlibrc", "datagap data/table.csv"], hits


LIBS = {
    # as matplotlib looks for matplotlibrc in the working directory first, and numba for
    # .numba_config.yaml
    "plotlib/__init__.py": "import os\n\n\ndef rc_file():\n"
                           "    for d in (os.getcwd(), os.path.join(os.path.expanduser('~'), '.plotlib')):\n"
                           "        p = os.path.join(d, 'plotlibrc')\n"
                           "        if os.path.exists(p):\n"
                           "            return p\n"
                           "    return None\n",
    # as pytest-cov asks whether coverage's configuration file is there before it starts coverage
    "covplug.py": "import pathlib\n\n\ndef pytest_configure(config):\n"
                  "    config.covrc = pathlib.Path('.coveragerc').exists()\n",
}


@pytest.mark.parametrize("whole", [False, True], ids=["root_unknown", "root_whole"])
def test_a_library_probing_on_the_programs_behalf_is_the_program(tmp_path, py, whole):
    # a library's probe decides what the program does as the program's own does: a configuration
    # file it would read there, pkgutil.extend_path's .pkg file of a namespace package (each entry
    # of sys.path: the root is one), a test plugin's question for coverage's configuration file.
    # Where the root is known whole (a footprint's regimes), missing there is missing in the real
    # repository too: nothing waits a verdict. Below data/, which the trace saw in part, the
    # program's own probe is a gap either way: the hooks were watching
    root, log, env = _setup(tmp_path, complete_dirs={"."} if whole else ())
    for p, text in LIBS.items():
        (tmp_path / "site" / p).parent.mkdir(exist_ok=True)
        (tmp_path / "site" / p).write_text(text)
    hits = _run(py, root, env, log,
                "import os, pkgutil, sys, plotlib\n"
                "assert plotlib.rc_file() is None\n"
                f"sys.path.insert(0, {str(root)!r})\n"
                "assert pkgutil.extend_path([], 'nspkg') == []\n"
                "assert not os.path.exists('data/table.csv')\n")
    if _has_pytest(py):
        (root / "tests").mkdir()
        (root / "tests" / "test_a.py").write_text("def test_a():\n    pass\n")
        r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "covplug", "tests/test_a.py"],
                           cwd=root, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        hits = _hits(log)
    pfx = "nofile " if whole else "datagap "
    assert hits == [pfx + "plotlibrc", pfx + "nspkg.pkg", "datagap data/table.csv"] + (
        [pfx + ".coveragerc"] if _has_pytest(py) else []), hits


def test_pytest_looking_for_its_configuration_and_conftest_files_logs_nothing(tmp_path, py):
    # pytest looks for its configuration files in each directory from the tests up, and for
    # conftest.py in each it collects from: a tool, whose files every regime has whole, so a probe
    # of one that is missing answers as in the real repository. The test then probes an unknown
    # path: the gap, so the hooks were watching
    if not _has_pytest(py):
        pytest.skip("pytest is not importable by " + py)
    root, log, env = _setup(tmp_path)
    (root / "tests" / "unit").mkdir(parents=True)
    (root / "tests" / "unit" / "test_a.py").write_text(
        "import os\n\n\ndef test_a():\n    assert not os.path.exists('LICENSE-MIT')\n")
    r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/unit/test_a.py"], cwd=root,
                       env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _hits(log) == ["datagap LICENSE-MIT"], _hits(log)
    # every name pytest's discovery looks for is a verifier's file, which every regime has whole
    src = subprocess.run([py, "-c", "import inspect, _pytest.config.findpaths as f\n"
                                    "print(inspect.getsource(f.locate_config))"],
                         capture_output=True, text=True, check=True).stdout
    names = re.findall(r'"([^"]+)"', src[src.index("config_names"):src.index("]", src.index("config_names"))])
    assert "pytest.ini" in names and "setup.cfg" in names, names
    for n in names + ["conftest.py"]:
        assert cli.is_verifier(n) and cli.is_verifier("sub/" + n), n
        assert dyn_run.is_verifier(n) and dyn_run.is_verifier("sub/" + n), n


def test_the_configuration_files_of_every_pytest_are_given_whole():
    # pytest 8 looks for .pytest.ini too, pytest 9 for pytest.toml and .pytest.toml: a regime
    # without the real one would run the tests with another configuration, and nothing log it
    for n in (".pytest.ini", "pytest.toml", ".pytest.toml", "pytest.ini", "pyproject.toml", "tox.ini",
              "setup.cfg", "conftest.py"):
        assert cli.is_verifier(n) and dyn_run.is_verifier(n), n


def test_a_probe_another_program_makes_is_a_gap_as_a_python_probe_is(tmp_path, py):
    # test, [ and [[ (the shell's or a program) and stat probe the paths their operands name: one
    # the real repository may hold is a data gap; one known missing (below data/, known whole) is
    # not; a string test, a descriptor's, a comparison of words probe nothing
    root, log, env = _setup(tmp_path, complete_dirs={"data"})
    hits = _run(py, root, env, log,
                "import subprocess\n"
                "subprocess.run(['sh', '-c', 'if [ -f NOTICE ]; then echo yes; fi; test -d docs || :; '\n"
                "                '[ -e keep.txt ] && [ -s AUTHORS ]; [ HISTORY -nt keep.txt ]; [ -f data/other.txt ]; '\n"
                "                '[ -n \"$HOME\" ]; test -t 1; [ x = -f ]; [ ! -L lib/link ] && :'])\n"
                "subprocess.run(['bash', '-c', '[[ -f MANIFEST.in ]] && :; if [[ ! -s CHANGELOG ]]; then :; fi'])\n"
                "subprocess.run(['test', '-e', 'CHANGES'])\n"
                "subprocess.run(['stat', '-c', '%s', 'TODO'], capture_output=True)\n"
                "subprocess.run(['stat', '-c', '%s', 'keep.txt'], capture_output=True)\n")
    assert sorted(hits) == sorted(["datagap NOTICE", "datagap docs", "datagap AUTHORS", "datagap HISTORY",
                                   "nofile data/other.txt", "datagap lib/link", "datagap MANIFEST.in",
                                   "datagap CHANGELOG", "datagap CHANGES", "datagap TODO"]), hits


def test_a_probe_through_a_link_is_a_probe_of_where_it_leads(tmp_path, py):
    # a test directory's link to a directory the reconstruction has in part, and a link outside
    # the tree to a file it lacks: the probe asks there; a link of the test directory to a missing
    # file of it asks what is missing in the real repository too
    root, log, env = _setup(tmp_path)
    (root / "tests").mkdir()
    os.symlink(os.path.join("..", "data"), root / "tests" / "fixtures")
    os.symlink("gone.json", root / "tests" / "data.json")
    out = tmp_path / "elsewhere"
    out.mkdir()
    os.symlink(root / "AUTHORS", out / "authors")
    hits = _run(py, root, env, log,
                "import os\n"
                "assert not os.path.isfile('tests/fixtures/table.csv')\n"
                "assert not os.path.exists('tests/data.json')\n"
                f"assert not os.path.exists({str(out / 'authors')!r})\n")
    assert hits == ["datagap data/table.csv", "datagap AUTHORS"], hits
