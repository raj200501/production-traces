"""Regression tests for paths a reconstruction does not have: stat-family probes, listings and
runs of missing paths, a namespace stand-in asked for its file or data, and console scripts that
are Python children. Each case used to change a test outcome while nothing that blocks a verdict
was logged."""

import os
import subprocess

import pytest

from ghostrepo.ghost import (SITECUSTOMIZE, UNMADE_MANIFEST, GhostRepo, apply_patch_edits,
                             write_unknown_inits)


def _setup(tmp_path, lines, lengths, exists=None, nsdirs=False):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world(lines, lengths, set(exists if exists is not None else lines)).write(str(root))
    if nsdirs:
        write_unknown_inits(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _run(py, root, env, log, code):
    (root / "t.py").write_text(code)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [h for h in log.read_text().split("\n") if h] if log.exists() else [], r.stdout


def _script(path, text):
    path.write_text(text)
    path.chmod(0o755)


def test_names_known_to_exist_that_the_ghost_does_not_make_are_recorded(tmp_path):
    exists = {"pkg/__init__.py", "pkg/VERSION", "pkg/templates", "docs", "docs/conf.py", "Makefile",
              "lib/sub/LICENSE", ".git", "pkg/__pycache__", "pkg.egg-info"}
    g = GhostRepo.from_world({"pkg/__init__.py": {1: ""}}, {"pkg/__init__.py": 1}, exists, dirs_exist={"out"})
    # docs/ is made (docs/conf.py is); lib/ and lib/sub/ hold only a name that is not; version
    # control, caches and package metadata are no gaps; out/, a directory known to exist with
    # nothing known below it, is made and unmade, as its entries are unknown (git tracks no empty
    # directory)
    assert g.unmade == {"pkg/VERSION", "pkg/templates", "Makefile", "lib", "lib/sub", "lib/sub/LICENSE", "out"}
    g.write(str(tmp_path))
    assert (tmp_path / "out").is_dir()
    assert (tmp_path / UNMADE_MANIFEST).read_text().split() == sorted(g.unmade)
    # a patch that deletes one: the patched repository lacks it too
    apply_patch_edits(str(tmp_path), "diff --git a/pkg/VERSION b/pkg/VERSION\ndeleted file mode 100644\n"
                                     "--- a/pkg/VERSION\n+++ /dev/null\n@@ -1 +0,0 @@\n-1.0\n")
    assert "pkg/VERSION" not in (tmp_path / UNMADE_MANIFEST).read_text().split()


def test_a_path_known_to_exist_that_the_ghost_lacks_is_a_gap_however_it_is_reached(tmp_path, py):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}}, {"pkg/__init__.py": 1},
                            exists={"pkg/__init__.py", "pkg/VERSION", "pkg/templates", "tests/fixtures",
                                    "<string>"})
    hits, _ = _run(py, root, env, log,
                   "import os, pathlib\n"
                   # no gaps: tests are copied whole, and "<string>" (a traceback's) names no file
                   "assert not os.path.isdir('tests/fixtures') and not os.path.exists('<string>')\n"
                   "assert not os.path.isfile('pkg/VERSION')\n"
                   "assert not pathlib.Path('pkg/templates').is_dir()\n"
                   "assert not os.access('pkg/templates', os.R_OK)\n"  # a probe is noted once
                   "for f in (lambda: open('pkg/VERSION'), lambda: os.listdir('pkg/templates')):\n"
                   "    try:\n        f()\n    except OSError:\n        pass\n")
    assert hits == ["pathgap pkg/VERSION", "pathgap pkg/templates", "pathgap pkg/VERSION",
                    "pathgap pkg/templates"]


def test_looking_for_the_init_of_a_package_the_ghost_imports_as_a_namespace_is_logged(tmp_path, py):
    root, log, env = _setup(tmp_path, {"pkg/core.py": {1: "X = 1"}}, {"pkg/core.py": 1}, nsdirs=True)
    hits, _ = _run(py, root, env, log,
                   "import os, pathlib\n"
                   "assert not pathlib.Path('pkg/__init__.py').is_file()\n"
                   "assert not os.path.exists('pkg/__init__.py')\n"
                   "try:\n    open('pkg/__init__.py').read()\nexcept OSError:\n    pass\n")
    assert hits == ["nsinit pkg", "nsinit pkg"]


def test_pytest_deciding_how_to_import_a_test_module_in_such_a_package_is_logged(tmp_path, py):
    # pytest probes for __init__.py (an unaudited stat): without one it imports the test module as
    # a top-level module, and its relative import fails at collection
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("pytest is not importable by " + py)
    root, log, env = _setup(tmp_path, {"pkg/core.py": {1: "def scale(x):", 2: "    return 2 * x"}},
                            {"pkg/core.py": 2}, nsdirs=True)
    (root / "pkg" / "test_core.py").write_text(
        "from .core import scale\n\n\ndef test_scale():\n    assert scale(2) == 4\n")
    subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "pkg/test_core.py"],
                   cwd=root, env=env, capture_output=True)
    assert "nsinit pkg" in log.read_text().split("\n")


def test_unknown_paths_and_the_hooks_own_probes(tmp_path, py):
    # pkg/__init__.py is partial: a missing attribute makes the hooks probe for a submodule, which
    # logs nothing. An unknown path probed or listed is a data gap (test_fix12r2_probes,
    # test_fix12r2_probes_review)
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: "A = 1"}}, {"pkg/__init__.py": 3})
    outside = tmp_path / "elsewhere" / "x.cfg"
    hits, _ = _run(py, root, env, log,
                   "import os, pkg\n"
                   f"assert not os.path.exists({str(outside)!r})\n"
                   "assert not os.path.exists('tests/missing.txt')\n"  # tests are whole
                   "assert not os.path.isfile('pkg/data/a.csv')\n"
                   "try:\n    os.listdir('pkg/data')\nexcept OSError:\n    pass\n"
                   "assert getattr(pkg, 'helpers', None) is None\n"
                   "for name in ('elsewhere_top.sub', 'pkg.nothere'):\n"
                   "    try:\n        __import__(name)\n    except ImportError:\n        pass\n")
    assert hits == ["datagap pkg/data/a.csv", "datagap pkg/data", "undef pkg/__init__.py.helpers",
                    "nomodule pkg.nothere"]


def test_the_wrapped_stat_family_answers_exactly_as_the_real_one(tmp_path, py):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}}, {"pkg/__init__.py": 1})
    (root / "data.txt").write_text("x")
    hits, out = _run(py, root, env, log,
                     "import os, posix, shutil\n"
                     "assert os.stat is not posix.stat\n"
                     "def answer(f, *a, **k):\n"
                     "    try:\n        return f(*a, **k)\n"
                     "    except OSError as ex:\n        return type(ex), ex.errno, ex.filename, str(ex)\n"
                     "for p in ('data.txt', 'nothere', 'data.txt/x', 'pkg', b'nothere'):\n"
                     "    for w, real, a, k in ((os.stat, posix.stat, (), {}), (os.lstat, posix.lstat, (), {}),\n"
                     "                          (os.stat, posix.stat, (), {'follow_symlinks': False}),\n"
                     "                          (os.access, posix.access, (os.R_OK,), {})):\n"
                     "        assert answer(w, p, *a, **k) == answer(real, p, *a, **k), (w, p)\n"
                     "fd = os.open('data.txt', os.O_RDONLY)\n"
                     "assert os.stat(fd) == posix.stat(fd)\n"
                     "os.close(fd)\n"
                     "assert os.stat in os.supports_dir_fd and os.stat in os.supports_follow_symlinks\n"
                     "print(shutil.rmtree.avoids_symlink_attacks)\n")
    plain = subprocess.run([py, "-c", "import shutil; print(shutil.rmtree.avoids_symlink_attacks)"],
                           capture_output=True, text=True, check=True).stdout
    assert out == plain
    # (below a regular file: missing from the real repository too)
    assert hits == ["datagap nothere", "nofile data.txt/x"]


@pytest.mark.parametrize("code, logged", [
    ("mypkg.__file__", True),
    ("inspect.getfile(mypkg)", True),
    ("pkgutil.get_data('mypkg', 'schema.json')", True),
    ("importlib.resources.files('mypkg')", True),
    ("importlib.util.find_spec('mypkg').origin", True),
    ("repr(mypkg), repr(mypkg.__spec__)", False),
    ("inspect.getmodule(json.dumps.__code__)", False),  # asks every module for its __file__
])
def test_asking_a_namespace_stand_in_for_its_file_or_data_is_logged(tmp_path, py, code, logged):
    lines = {"mypkg/schema.py": {1: "X = 1"}, "mypkg/schema.json": {1: "{}"}}
    root, log, env = _setup(tmp_path, lines, {"mypkg/schema.py": 1, "mypkg/schema.json": 1}, nsdirs=True)
    hits, _ = _run(py, root, env, log,
                   "import importlib.resources, importlib.util, inspect, json, pkgutil\n"
                   "import mypkg\n"
                   f"try:\n    {code}\nexcept (AttributeError, TypeError):\n    pass\n")
    # importing the stand-in is logged, once; asking it so logs again
    assert set(hits) == {"nsinit mypkg"} and (len(hits) > 1) == logged, hits


@pytest.mark.parametrize("form", ["direct", "sh", "env"])
def test_a_script_whose_first_line_runs_python_is_a_python_child(tmp_path, py, form):
    # console scripts (flake8, pytest, black) name their interpreter directly, through env, or in
    # the /bin/sh form pip and uv write for long paths. With the hooks passed on, the child's read
    # of a reconstructed module as source (tokenize.open, as flake8 does) is a data gap.
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {1: "def f():", 2: "    return 1"}}
    root, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": 5})
    bindir = tmp_path / "bin"
    bindir.mkdir()
    head = {"direct": f"#!{py}\n", "env": "#!/usr/bin/env python3\n",
            "sh": f"#!/bin/sh\n'''exec' \"{py}\" \"$0\" \"$@\"\n' '''\n"}[form]
    _script(bindir / "lint", head + "import sys, tokenize\nwith tokenize.open(sys.argv[1]) as fh:\n    fh.read()\n")
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    hits, _ = _run(py, root, env, log,
                   "import os, subprocess\n"
                   "subprocess.run(['lint', 'pkg/m.py'], check=True)\n"
                   "subprocess.run(['lint', 'pkg/m.py'], env={'PATH': os.environ['PATH']}, check=True)\n")
    assert hits == ["datagap pkg/m.py", "child lint pkg/m.py"]


def test_other_scripts_stay_external_and_running_a_missing_one_known_to_exist_is_a_gap(tmp_path, py):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": {1: ""}}, {"pkg/__init__.py": 1},
                            exists={"pkg/__init__.py", "bin/tool"})
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _script(bindir / "shtool", "#!/bin/sh\nexit 0\n")
    _script(bindir / "isolated", f"#!{py} -E\nprint(1)\n")  # -E: the child ignores PYTHONPATH
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    hits, _ = _run(py, root, env, log,
                   "import subprocess\n"
                   "subprocess.run(['shtool'], check=True)\n"
                   "subprocess.run(['isolated'], check=True, stdout=subprocess.DEVNULL)\n"
                   "try:\n    subprocess.run(['bin/tool'])\nexcept OSError:\n    pass\n")
    assert [h.split(" ", 1)[0] for h in hits] == ["extproc", "child", "pathgap", "extproc"], hits
    assert hits[2] == "pathgap bin/tool"


def test_a_path_gap_asks_the_owner_for_the_file_or_the_directory(tmp_path):
    from ghostrepo.ask import blocks_verdict, requests_from_run
    assert requests_from_run(["pathgap pkg/templates"], [], str(tmp_path)) == [
        ("file", "pkg/templates"), ("dir", "pkg/templates")]
    assert blocks_verdict({"pathgap": 1}, ["pathgap pkg/templates"])
