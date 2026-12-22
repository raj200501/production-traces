"""Regression tests for what a review of the path probes found: pytest looking aside at a namespace
stand-in, paths below one known to exist, other uses of such paths, a resource check on Python 3.9,
repository scripts that cannot run, more of a stand-in's file, and words a parse took for names.
Each case either changed a test outcome with nothing that blocks a verdict logged, or blocked
verdicts that nothing changed."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits


def _setup(tmp_path, lines, exists=None, nsdirs=False):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lengths = {p: len(d) for p, d in lines.items()}
    GhostRepo.from_world(lines, lengths, set(exists if exists is not None else lines)).write(str(root))
    if nsdirs:
        write_unknown_inits(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _hits(log):
    return log.read_text().splitlines() if log.exists() else []


def _run(py, root, env, log, code):
    (root / "t.py").write_text(code)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return _hits(log)


def test_pytest_looking_aside_at_a_namespace_stand_in_is_not_logged(tmp_path, py):
    # pytest >= 8 asks every subdirectory of a directory it collects whether it has an __init__.py,
    # then drops the ones off the way to the paths it was given: there the answer changes nothing.
    # On the way, it decides how a test module imports.
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("pytest is not importable by " + py)
    lines = {"pkg/core.py": {1: "X = 1"}, "docs/conf.py": {1: "project = 'x'"},
             "tests/test_a.py": {1: "def test_a():", 2: "    assert True"}}
    root, log, env = _setup(tmp_path, lines, nsdirs=True)
    (root / "pkg" / "test_core.py").write_text("from .core import X\n\n\ndef test_x():\n    assert X == 1\n")
    for args, expect in ((["tests/test_a.py"], []), (["pkg/test_core.py"], ["nsinit pkg"])):
        if log.exists():
            log.unlink()
        subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=root, env=env,
                       capture_output=True)
        assert sorted(set(_hits(log))) == expect, args


def test_a_path_below_one_known_to_exist_that_the_ghost_lacks_is_a_gap(tmp_path, py):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}},
                            exists={"pkg/__init__.py", "pkg/templates", "pkg/static", "pkg/assets"})
    # two the build made after all: one to copy a file in below it (a verifier's, a binary one), whose
    # other entries are as unknown as before, and one it holds whole (.ghost_complete_dirs)
    (root / "pkg" / "static").mkdir()
    (root / "pkg" / "static" / "logo.png").write_bytes(b"\x89PNG")
    (root / "pkg" / "assets").mkdir()
    with open(root / ".ghost_complete_dirs", "a") as fh:
        fh.write("pkg/assets\n")
    hits = _run(py, root, env, log,
                "import os, pathlib\n"
                "assert not os.path.exists('pkg/templates/summary.txt')\n"
                "assert not pathlib.Path('pkg/templates/sub/x.py').is_file()\n"  # noted once
                "for f in (lambda: open('pkg/templates/a.html'), lambda: os.listdir('pkg/templates/sub')):\n"
                "    try:\n        f()\n    except OSError:\n        pass\n"
                "assert os.path.exists('pkg/static/logo.png')\n"
                "assert not os.path.exists('pkg/static/missing.css')\n"
                "assert not os.path.exists('pkg/assets/missing.css')\n")
    assert hits == ["pathgap pkg/templates"] * 3 + ["pathgap pkg/static", "nofile pkg/assets/missing.css"]


@pytest.mark.parametrize("code, gap", [
    ("os.chdir('pkg/templates')", "pkg/templates"),
    ("subprocess.run(['true'], cwd='pkg/templates')", "pkg/templates"),
    ("open('pkg/templates/out.txt', 'w')", "pkg/templates"),
    ("os.mkdir('pkg/templates')", "pkg/templates"),  # succeeds here, fails in the real repository
    ("os.makedirs('pkg/templates/sub', exist_ok=True)", "pkg/templates"),
    ("pathlib.Path('pkg/VERSION').touch(exist_ok=False)", "pkg/VERSION"),
    ("os.open('pkg/VERSION', os.O_WRONLY | os.O_CREAT | os.O_EXCL)", "pkg/VERSION"),
    ("os.utime('pkg/VERSION')", "pkg/VERSION"),
    ("os.rename('pkg/VERSION', 'pkg/VERSION.bak')", "pkg/VERSION"),
    ("os.remove('pkg/templates/old.txt')", "pkg/templates"),
    ("sqlite3.connect('pkg/templates/db.sqlite')", "pkg/templates"),
    ("open('pkg/new.txt', 'w')", None),  # nothing known is there
    # relative to a directory elsewhere (shutil.rmtree's calls), not to the working directory
    ("os.mkdir('templates', dir_fd=os.open(tempfile.mkdtemp(), os.O_RDONLY))", None),
])
def test_using_a_path_known_to_exist_that_the_ghost_lacks_is_a_gap(tmp_path, py, code, gap):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}},
                            exists={"pkg/__init__.py", "pkg/VERSION", "pkg/templates", "templates"})
    hits = _run(py, root, env, log,
                "import os, pathlib, sqlite3, subprocess, tempfile\n"
                f"try:\n    {code}\nexcept (OSError, sqlite3.Error):\n    pass\n")
    assert [h for h in hits if not h.startswith("extproc ")] == ([f"pathgap {gap}"] if gap else [])


def test_asking_whether_a_package_has_a_resource_known_to_exist_is_a_gap(tmp_path, py):
    # on Python 3.9 the package's loader answers, and it stats through posix, not os; on 3.11 and
    # 3.12 is_resource lists the package's directory (importlib.resources._legacy), which the
    # reconstruction does not hold whole, and elsewhere it asks for the path: both are main tier
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}}, exists={"pkg/__init__.py", "pkg/VERSION"})
    hits = _run(py, root, env, log,
                "import importlib.resources, warnings\n"
                "warnings.simplefilter('ignore', DeprecationWarning)\n"
                "assert not importlib.resources.is_resource('pkg', 'VERSION')\n")
    lists = py == sys.executable and (3, 11) <= sys.version_info[:2] < (3, 13)
    assert hits == (["dirgap pkg"] if lists else ["pathgap pkg/VERSION"])


def test_a_file_of_the_repository_that_cannot_run_is_a_gap_however_it_is_started(tmp_path, py):
    # the reconstruction writes files without knowing their mode: a script it wrote cannot run,
    # where the real one may
    lines = {"pkg/__init__.py": {1: ""}, "bin/tool": {1: "#!/bin/sh", 2: "echo ran"},
             "bin/ok": {1: "#!/bin/sh", 2: "echo ok"}}
    root, log, env = _setup(tmp_path, lines)
    (root / "bin" / "ok").chmod(0o755)  # copied in whole, with its mode
    hits = _run(py, root, env, log,
                "import os, subprocess\n"
                "try:\n    subprocess.run(['bin/tool'])\nexcept OSError:\n    pass\n"
                "subprocess.run('bin/tool --flag', shell=True, stderr=subprocess.DEVNULL)\n"
                "subprocess.run('X=1 ./bin/tool', shell=True, stderr=subprocess.DEVNULL)\n"
                "os.system('bin/tool 2>/dev/null')\n"
                "subprocess.run(['bin/ok'], stdout=subprocess.DEVNULL)\n"
                "subprocess.run('bin/ok', shell=True, stdout=subprocess.DEVNULL)\n")
    assert hits == ["pathgap bin/tool", "extproc tool", "pathgap bin/tool", "extproc sh",
                    "pathgap bin/tool", "extproc sh", "pathgap bin/tool", "extproc system",
                    "extproc ok", "extproc sh"]


@pytest.mark.parametrize("code, logged", [
    ("mypkg.__spec__.has_location", True),
    ("mypkg.__spec__.cached", True),
    ("mypkg.__loader__.get_filename('mypkg')", True),
    ("mypkg.__loader__.get_source('mypkg')", True),
    ("dir(mypkg)", True),
    ("importlib.reload(mypkg)", True),  # which runs the real file again
    # the import system and copies ask too
    ("repr(mypkg.__spec__), mypkg.__spec__ == mypkg.__spec__", False),
    ("copy.deepcopy(mypkg.__loader__), hasattr(mypkg.__loader__, '__setstate__')", False),
])
def test_asking_a_namespace_stand_in_for_what_its_file_gives_is_logged(tmp_path, py, code, logged):
    root, log, env = _setup(tmp_path, {"mypkg/schema.py": {1: "X = 1"}}, nsdirs=True)
    hits = _run(py, root, env, log,
                "import copy, importlib\n"
                "import mypkg\n"
                f"try:\n    {code}\nexcept AttributeError:\n    pass\n")
    # importing the stand-in is logged, once; asking it so logs again
    assert set(hits) == {"nsinit mypkg"} and (len(hits) > 1) == logged, hits


def test_words_a_parse_took_for_names_are_not_known_to_exist():
    exists = {
        # ls src, which failed: "ls: cannot access 'src': No such file or directory"
        "src/cannot", "src/access", "src/'src':", "src/No", "src/such", "src/file", "src/or", "src/directory",
        # the same with a slash in the operand
        "lib/sub/cannot", "lib/sub/access", "lib/sub/'lib/sub':", "lib/sub/No",
        # ls -R: its headers are no names, but the names it lists are
        "docs/docs:", "docs/file", "docs/api",
        # a command that timed out
        "data/EXECUTION", "data/TIMED", "data/OUT", "data/raw",
        # a quoted name with an extension is no file either
        "etc/'a.cfg':",
        # a virtual environment and package metadata in the checkout
        "venv/bin", ".venv", "PKG-INFO",
    }
    g = GhostRepo.from_world({"pkg/__init__.py": {1: ""}}, {"pkg/__init__.py": 1}, exists)
    assert g.unmade == {"docs", "docs/file", "docs/api", "data", "data/raw"}
    assert set(g.files) == {"pkg/__init__.py"}


def test_the_probe_wrappers_import_nothing_bind_nowhere_and_reach_pathlib_imported_first(tmp_path, py):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}}, exists={"pkg/__init__.py", "pkg/VERSION"})
    probe = "import sys; print('pathlib' in sys.modules)"
    plain = subprocess.run([py, "-c", probe], capture_output=True, text=True, check=True).stdout
    hooked = subprocess.run([py, "-c", probe], cwd=root, env=env, capture_output=True, text=True, check=True)
    assert hooked.stdout == plain
    # pathlib's accessor before Python 3.11 takes os.stat into its class body, where a function
    # would bind as a method; a .pth file can import pathlib before the hooks are installed
    r = subprocess.run([py, "-S", "-c", "import os, pathlib, sitecustomize\n"
                        "class A:\n    stat = os.stat\n"
                        "assert A().stat('pkg/__init__.py') == os.stat('pkg/__init__.py')\n"
                        "assert not pathlib.Path('pkg/VERSION').exists()\n"],
                       cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert _hits(log) == ["pathgap pkg/VERSION"]
