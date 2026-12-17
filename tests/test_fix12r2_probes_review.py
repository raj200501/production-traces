"""Regression tests for the review of the probes fix (test_fix12r2_probes): looks at a path the
reconstruction lacks that still logged no main-tier gap where the real repository may hold the
path, or logged one where it cannot hold it, or asked a question that disclosure could not answer.

A probe settled as "nofile" stayed settled after the run moved or linked there a directory the
reconstruction has in part. A listing of a missing directory (an empty glob, a walk of nothing,
ls) logged "nofile" where a probe of it logged a data gap, and which of the two depended on the
call and the Python. The program's own probe, read or run of a missing Python file (a script the
tests run, a docs/conf.py) or compiled file logged nothing, or "nofile". A data gap that names a
directory (isdir("examples")) asked only for a file, and the owner's answer changed nothing, so
every round abstained. Quiet now: the verifier's files missing here (setup.cfg, tox.ini, a
conftest.py), which every regime has whole, so they are missing from the real repository too;
and the probes that the import machinery and coverage's pytest plugin make for their own ends
(imp.find_module, pkgutil.extend_path's .pkg file, pytest-cov's .coveragerc).

Each test fails on the commit before the fix."""

import json
import os
import subprocess
import sys

import pytest

from ghostrepo import cli
from ghostrepo.ask import requests_from_run
from ghostrepo.runner import SIGNAL_MAIN

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_fix12r2_probes import ROOT, _has_pytest, _hits, _run, _setup, dyn_run  # noqa: E402

# gap: the call logs a data gap for its path (one record or more: a child Python reads its script
# too) and nothing else; quiet: it logs nothing. Other programs' "extproc" records aside
GAPS = ("import os, subprocess, sys\n"
        "def logged():\n"
        "    if not os.path.exists(os.environ['GHOST_HIT_LOG']):\n        return []\n"
        "    with open(os.environ['GHOST_HIT_LOG']) as fh:\n"
        "        return [h for h in fh.read().split('\\n')[:-1] if not h.startswith('extproc ')]\n"
        "def gap(path, f, *a, **k):\n"
        "    n = len(logged())\n"
        "    try:\n        f(*a, **k)\n    except OSError:\n        pass\n"
        "    assert logged()[n:] and set(logged()[n:]) == {'datagap ' + path}, (path, f, a, logged()[n:])\n"
        "def quiet(f, *a, **k):\n"
        "    n = len(logged())\n"
        "    try:\n        f(*a, **k)\n    except (OSError, ImportError):\n        pass\n"
        "    assert logged()[n:] == [], (f, a, logged()[n:])\n")


@pytest.mark.skipif(not _has_pytest(sys.executable), reason="no pytest")
def test_a_data_gap_that_names_a_directory_asks_for_its_listing_and_disclosure_ends_it(tmp_path):
    # a test asks whether examples/ is a directory and what it holds, and no trace showed it: a
    # data gap. Asked only as a file, the owner's answer (no such file, and nothing missing there)
    # added nothing, and every round abstained the same way. Asked as a directory too, the listing
    # makes it, and the next round grades
    assert requests_from_run(["datagap examples", "datagap LICENSE-MIT"], [], str(tmp_path)) == [
        ("file", "examples"), ("dir", "examples"), ("file", "LICENSE-MIT"), ("dir", "LICENSE-MIT")]
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "examples").mkdir()
    (repo / "mod.py").write_text("X = 1\n")
    (repo / "examples" / "a.txt").write_text("a\n")
    (repo / "examples" / "b.txt").write_text("b\n")
    (repo / "tests" / "test_examples.py").write_text(
        "import os\n\n\ndef test_examples():\n"
        "    assert os.path.isdir('examples') and sorted(os.listdir('examples')) == ['a.txt', 'b.txt']\n")
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"lines": {"mod.py": {"1": "X = 1"}}, "lengths": {"mod.py": 1}, "exists": ["mod.py"]}))

    def gr(*args):
        p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=dict(os.environ, PYTHONPATH=ROOT),
                           capture_output=True, text=True)
        assert p.returncode in (0, 1, 3), p.stderr
        return p.returncode, p.stdout

    gr("build", str(world), str(tmp_path / "ghost"), "--verifier-from", str(repo))
    rc, out = gr("grade", str(tmp_path / "ghost"))
    r = json.loads(out)
    assert (rc, r["verdict"], r["hits"]) == (3, "abstain", {"datagap": 1}), r
    assert sorted(map(tuple, r["requests"])) == [("dir", "examples"), ("file", "examples")]
    (tmp_path / "grade.json").write_text(out)
    gr("disclose", str(repo), str(world), "--needs", str(tmp_path / "grade.json"), "-o", str(tmp_path / "world2.json"))
    gr("build", str(tmp_path / "world2.json"), str(tmp_path / "ghost2"), "--verifier-from", str(repo))
    rc, out = gr("grade", str(tmp_path / "ghost2"))
    r = json.loads(out)
    assert (rc, r["verdict"], r["passed"], r["hits"]) == (0, "pass", 1, {}), r


def test_a_probe_asked_again_after_the_run_moved_or_linked_a_directory_there_is_decided_again(tmp_path, py):
    # the root known whole (a footprint's regimes): out/table.csv and link/table.csv are missing
    # from the real repository too, however often a polling loop asks (noted once), until the run
    # links data/, which the trace saw in part, as link/ and moves it to out/: then the real
    # repository's data/table.csv would be there. Settled as "nofile" at the first probe, the
    # probe after logged nothing
    root, log, env = _setup(tmp_path, complete_dirs={"."})
    hits = _run(py, root, env, log,
                "import os\n"
                "for i in range(3):\n"
                "    assert not os.path.exists('out/table.csv') and not os.path.exists('link/table.csv')\n"
                "os.symlink('data', 'link')\n"
                "assert not os.path.exists('link/table.csv')\n"
                "os.rename('data', 'out')\n"
                "assert not os.path.exists('out/table.csv')\n")
    # (making the link and renaming data/ onto out/ are uses of a missing name, noted as such since
    # test_fix12r2c_holes: "nofile", the root being known whole)
    assert hits == ["nofile out/table.csv", "nofile link/table.csv", "nofile link", "datagap data/table.csv",
                    "nofile out", "datagap out/table.csv"], hits


def test_a_test_that_moves_a_directory_where_an_earlier_test_probed_abstains(tmp_path, py):
    # as above, across the tests of one session: the first asserts that an output is not there
    # yet, the second moves a directory into place and checks it. The reconstruction lacks
    # data/table.csv, which the real repository may hold: the second test fails here, and the run
    # must not be graded
    if not _has_pytest(py):
        pytest.skip("pytest is not importable by " + py)
    root, log, env = _setup(tmp_path, complete_dirs={".", "pkg"})
    (root / "tests").mkdir()
    (root / "tests" / "test_mv.py").write_text(
        "import os, shutil\n\n\n"
        "def test_a_before():\n    assert not os.path.exists('out/table.csv')\n\n\n"
        "def test_b_move():\n    shutil.move('data', 'out')\n    assert os.path.exists('out/table.csv')\n")
    r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_mv.py"], cwd=root, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 1, r.stdout + r.stderr
    assert [h for h in _hits(log) if h.split()[0] in SIGNAL_MAIN] == ["datagap out/table.csv"], _hits(log)


def test_listing_a_missing_directory_the_real_repository_may_hold_is_a_data_gap_whatever_lists_it(tmp_path, py):
    # no trace showed docs/ and the others: the real repository may hold them, and a listing
    # there finds what they hold (here an empty glob, a walk of nothing, a listing that fails). A
    # data gap, as a probe of the directory is, whatever call or program lists it (on 3.9 pathlib's
    # glob probed the directory and glob.glob listed it: one logged a data gap, the other
    # "nofile"). Below data/, known whole, missing is missing in the real repository too
    # ("nofile"); a tool's own listing logs nothing
    root, log, env = _setup(tmp_path, complete_dirs={"data"})
    (tmp_path / "site" / "coverage").mkdir()
    (tmp_path / "site" / "coverage" / "__init__.py").write_text(
        "import os\n\n\ndef scan():\n    return os.listdir('htmlcov')\n")
    _run(py, root, env, log,
         "import glob, pathlib, coverage\n" + GAPS +
         "gap('docs', glob.glob, 'docs/*.rst')\n"
         "gap('examples', lambda: list(os.walk('examples')))\n"
         "gap('notebooks', os.listdir, 'notebooks')\n"
         "gap('bench', os.scandir, 'bench')\n"
         "gap('scripts', lambda: list(pathlib.Path('scripts').glob('*.sh')))\n"
         "gap('assets', lambda: list(pathlib.Path('assets').iterdir()))\n"
         "gap('static', os.open, 'static', os.O_RDONLY | os.O_DIRECTORY)\n"
         "gap('site_docs', subprocess.run, ['ls', 'site_docs'], capture_output=True)\n"
         "gap('templates', subprocess.run, ['find', 'templates', '-name', '*.html'], capture_output=True)\n"
         "quiet(coverage.scan)\n"
         "n = len(logged())\n"
         "assert glob.glob('data/sub/*') == []\n"
         "assert logged()[n:] == ['nofile data/sub'], logged()[n:]\n")


def test_a_python_file_the_program_looks_for_reads_or_runs_is_a_data_gap(tmp_path, py):
    # a script the tests run, a docs/conf.py they read, a plugin module the program looks for: no
    # trace showed them, and the real repository may hold them. A missing .py was the module
    # machinery's whoever looked, and nothing was logged. The import system's own look and source
    # display (linecache) stay quiet, and so does imp.find_module, with which pytest before 5
    # imports test modules; below data/, known whole, missing is missing there too
    root, log, env = _setup(tmp_path, complete_dirs={"data"})
    _run(py, root, env, log,
         "import linecache, pathlib, runpy, warnings, pkg.core\n" + GAPS +
         "gap('scripts/gen.py', os.path.exists, 'scripts/gen.py')\n"
         "gap('docs/conf.py', os.path.isfile, 'docs/conf.py')\n"
         "gap('examples/plot_a.py', pathlib.Path('examples/plot_a.py').exists)\n"
         "gap('pkg/plugins/extra.py', pkg.core.probe, 'pkg/plugins/extra.py')\n"
         "gap('docs/api.py', open, 'docs/api.py')\n"
         "gap('tools/build.py', runpy.run_path, 'tools/build.py')\n"
         # a Python's script, past its options; in a shell's line too
         "gap('scripts/a.py', subprocess.run, [sys.executable, 'scripts/a.py'], capture_output=True)\n"
         "gap('scripts/b.py', subprocess.run, [sys.executable, '-u', '-W', 'ignore', '-Xdev', 'scripts/b.py', '-c'],\n"
         "    capture_output=True)\n"
         "gap('scripts/c.py', subprocess.run, sys.executable + ' -- scripts/c.py', shell=True, capture_output=True)\n"
         "quiet(subprocess.run, [sys.executable, '-c', 'import sys; sys.exit(0)', 'scripts/x.py'])\n"
         "quiet(subprocess.run, [sys.executable, '-m', 'json.tool', '-h'], capture_output=True)\n"
         "quiet(linecache.getlines, 'pkg/shown.py')\n"
         "if sys.version_info < (3, 12):\n"
         "    with warnings.catch_warnings():\n"
         "        warnings.simplefilter('ignore')\n"
         "        import imp\n"
         "    quiet(imp.find_module, 'absent', ['pkg'])\n"
         "n = len(logged())\n"
         "assert not os.path.exists('data/gen.py')\n"
         "assert logged()[n:] == ['nofile data/gen.py'], logged()[n:]\n")


def test_the_programs_own_probe_of_a_compiled_file_is_a_data_gap(tmp_path, py):
    # a model file, a shared library the program loads, a compiled module it looks for: the real
    # repository may hold them. They were quiet by their suffix, whoever probed; now the caller
    # decides, as for any other file (the import system and imp.find_module are tools: above)
    root, log, env = _setup(tmp_path)
    _run(py, root, env, log,
         "import importlib.machinery\n" + GAPS +
         "gap('data/model.so', os.path.exists, 'data/model.so')\n"
         "gap('lib/libfoo.so', os.path.isfile, 'lib/libfoo.so')\n"
         "ext = importlib.machinery.EXTENSION_SUFFIXES[0]\n"
         "gap('pkg/_speedups' + ext, os.path.exists, 'pkg/_speedups' + ext)\n")


def test_the_verifiers_files_missing_here_are_missing_from_the_real_repository_too(tmp_path, py):
    # a build copies the verifier's files whole wherever they are (cli.VERIFIER_FILES and
    # is_verifier; HARNESS in scripts/dyn_run.py): pytest's configuration files, conftest.py, test
    # modules. One missing here is missing from the real repository too, as anything in a test
    # directory is: a probe or read of it waits for nothing. Then an unknown path: the gap, so the
    # hooks were watching
    names = list(cli.VERIFIER_FILES) + ["pkg/conftest.py", "pkg/test_extra.py", "pkg/extra_test.py"]
    assert all(cli.is_verifier(n) and dyn_run.is_verifier(n) for n in names)
    root, log, env = _setup(tmp_path)
    _run(py, root, env, log,
         "import configparser\n" + GAPS +
         f"for p in {names!r}:\n"
         "    quiet(os.path.exists, p)\n"
         "    quiet(open, p)\n"
         "quiet(configparser.ConfigParser().read, ['setup.cfg', 'tox.ini'])\n"
         "gap('LICENSE-MIT', os.path.exists, 'LICENSE-MIT')\n")


def test_the_import_machinery_and_coverages_pytest_plugin_probe_for_their_own_ends(tmp_path, py):
    # pkgutil.extend_path looks for a namespace package's .pkg file in each entry of sys.path (the
    # root is one) whenever the package is imported, and pytest-cov for coverage's configuration
    # file: tools, as the import system and coverage itself are. Then the program's own probe:
    # the gap
    root, log, env = _setup(tmp_path)
    (tmp_path / "site" / "pytest_cov").mkdir()
    (tmp_path / "site" / "pytest_cov" / "__init__.py").write_text("")
    (tmp_path / "site" / "pytest_cov" / "plugin.py").write_text(
        "import os\n\n\ndef rc():\n    return os.path.exists('.coveragerc')\n")
    _run(py, root, env, log,
         "import pkgutil, pytest_cov.plugin\n" + GAPS +
         f"sys.path.insert(0, {str(root)!r})\n"
         "quiet(pkgutil.extend_path, [], 'nspkg')\n"
         "quiet(pytest_cov.plugin.rc)\n"
         "gap('data/table.csv', os.path.exists, 'data/table.csv')\n")
