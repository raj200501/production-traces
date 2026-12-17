"""Regression tests for the namespace stand-ins of fix12's round 2. Each test but the last fails on
6881cd5; the last keeps the footprint's new record to directories that lack the file.

A package directory whose __init__.py the reconstruction does not know to exist or not is written
without one (write_unknown_inits), and imports as a namespace package: a stand-in that logged what
was asked of the real file (its location, its data, a name it may define: "nsinit", "undef") but
not the import itself, which ran nothing and logged nothing. The real __init__.py runs at that
import. planetlabs' imports .http before .auth, which is what lets the two import each other: with
the stand-in, importing pkg.auth first fails ("partially initialized module") with no record, and
the abstaining grader rejected a passing patch. Importing a stand-in is now logged ("nsinit" with
the package's directory), unless the reconstruction knows the directory has no __init__.py: it is
known whole (a listing showed every entry), its __init__.py is known absent (a footprint's run found
it missing, the patch removed it, or the run removed it), or a namespace line of setuptools' in a
.pth file made the package (that line makes the package from its spec without running the file).

A footprint's run lists a namespace package's directory when it imports a module from it, so the
directory is known whole; one it imported without that (alone, or with its modules found in another
portion first) it did not list. Its run now records each directory of such a package in the
repository that has no __init__.py as lacking one, which the footprint keeps (known_absent): the
reconstruction built from it imports the package as the namespace package it is, with nothing
logged."""

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.ghost import apply_patch_edits  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402
from test_fix3_integration import _main, _run, _write  # noqa: E402
from test_fix5_prefreeze import _git_patch, _regime, _seen, _world  # noqa: E402
from test_fix7_cli import _footprint_build, _gr, _grade, _needs_pytest, _real, _tree  # noqa: E402

PLANET = {
    # the real __init__.py imports .http before .auth, which is what lets the two import each other
    "pkg/__init__.py": "from .http import Session\nfrom .auth import Auth\n",
    "pkg/http.py": "from .auth import Auth\n\n\nclass Session:\n    auth = Auth\n",
    "pkg/auth.py": "from . import http\n\n\nclass Auth:\n    pass\n\n\nclass _SecretFile:\n    pass\n",
}
IMPORTS = {
    "from-import": "from pkg.auth import _SecretFile\nprint(_SecretFile.__name__)\n",
    "import_module": "import importlib\nprint(importlib.import_module('pkg.auth')._SecretFile.__name__)\n",
}


def _planet_world():
    """A trace showed pkg/http.py and pkg/auth.py whole, and nothing of pkg/__init__.py."""
    return _world(_seen({p: t for p, t in PLANET.items() if p != "pkg/__init__.py"}))


@pytest.mark.parametrize("how", sorted(IMPORTS))
def test_importing_a_namespace_stand_in_is_logged(tmp_path, py, how):
    """The review's probe p1: the reconstruction does not know pkg/__init__.py, so pkg is a
    namespace stand-in; importing pkg.auth first fails where the real package works."""
    real = tmp_path / "real"
    _write(real, PLANET)
    r, _ = _run(py, tmp_path, real, IMPORTS[how])
    assert r.returncode == 0 and r.stdout.split() == ["_SecretFile"], r.stderr
    dst = _regime(tmp_path, PLANET, _planet_world())
    assert (dst / ".ghost_nsdirs").read_text().split() == ["pkg"] and not (dst / "pkg/__init__.py").exists()
    r, hits = _run(py, tmp_path, dst, IMPORTS[how])
    assert r.returncode != 0 and "partially initialized module 'pkg.auth'" in r.stderr, (r.stdout, r.stderr)
    # on 6881cd5: no record at all
    assert _main(hits) == ["nsinit pkg"], hits


def test_the_planet_shape_with_its_init_unknown_is_not_graded(tmp_path, py):
    """planet as the grader sees it: the conftest imports pkg.auth first. The real checkout passes;
    the reconstruction (built by ``ghostrepo build`` from what a trace showed) fails, and the
    grade abstains on the record instead of failing the patch."""
    _needs_pytest(py)
    files = dict(PLANET)
    files["tests/conftest.py"] = "from pkg.auth import _SecretFile  # noqa: F401\n"
    files["tests/test_auth.py"] = "from pkg.auth import Auth\n\n\ndef test_auth():\n    assert Auth\n"
    repo = _tree(tmp_path, files, "repo")
    assert _real(py, repo)[0] == "pass"
    w = _planet_world()
    world, ghost = tmp_path / "world.json", tmp_path / "ghost"
    world.write_text(json.dumps({"lines": w["lines"], "lengths": w["lengths"], "exists": sorted(w["exists"])}))
    p = _gr("build", str(world), str(ghost), "--verifier-from", str(repo))
    assert p.returncode == 0, p.stdout + p.stderr
    g = _grade(tmp_path, py, ghost)
    # on 6881cd5: "fail", with nothing logged
    assert g["verdict"] == "abstain", g


ASK = ("import pkg.http\n"
       "print(getattr(pkg, '__file__', None), hasattr(pkg, 'Session'), pkg.http.Session.__name__)\n")
NS = {"pkg/http.py": "class Session:\n    pass\n", "pkg/auth.py": "class Auth:\n    pass\n"}


def test_a_directory_known_whole_without_an_init_is_the_namespace_package_it_is(tmp_path, py):
    """A listing showed every entry of pkg, and no __init__.py: the real pkg is a namespace
    package, and so is the reconstruction's, which logs nothing when imported or asked."""
    real = tmp_path / "real"
    _write(real, NS)
    r, _ = _run(py, tmp_path, real, ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False", "Session"], r.stderr
    w = _world(_seen(NS), files_exist=set(NS), dirs_exist={"pkg"}, complete_dirs={"pkg"})
    dst = _regime(tmp_path, NS, w)
    r, hits = _run(py, tmp_path, dst, ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False", "Session"], r.stderr
    # on 6881cd5: pkg was a stand-in, and asking it for its file or a name was logged
    assert _main(hits) == [], hits
    assert (dst / ".ghost_nsdirs").read_text() == ""


PLUG = {"pkg/http.py": NS["pkg/http.py"], "pkg/plugins/__init__.py": "NAME = 'plugins'\n",
        "pkg/plugins/base.py": "X = 1\n"}


def test_a_patch_below_a_directory_known_whole_leaves_it_the_namespace_package_it_is(tmp_path, py):
    """pkg is known whole (no __init__.py), pkg/plugins only by name: the patch writes a module
    into pkg/plugins. Importing it logs the stand-in pkg/plugins is (its __init__.py is unknown),
    not pkg, whose file a listing showed it lacks."""
    def change(root):
        (root / "pkg/plugins/extra.py").write_text("Y = 2\n")

    patch = _git_patch(tmp_path, PLUG, change)
    w = _world(_seen({"pkg/http.py": PLUG["pkg/http.py"]}), files_exist={"pkg/http.py"},
               dirs_exist={"pkg", "pkg/plugins"}, complete_dirs={"pkg"})
    dst = _regime(tmp_path, PLUG, w)
    apply_patch_edits(str(dst), patch)
    r, hits = _run(py, tmp_path, dst, "import pkg.plugins.extra\nprint(getattr(pkg, '__file__', None))\n")
    assert r.returncode == 0 and r.stdout.split() == ["None"], r.stderr
    # on 6881cd5: "nsinit pkg" (asking pkg for its file), and the import of pkg.plugins unlogged
    assert _main(hits) == ["nsinit pkg/plugins"], hits
    assert (dst / ".ghost_nsdirs").read_text().split() == ["pkg/plugins"]


def test_a_stand_in_whose_init_the_patch_removes_is_the_namespace_package_it_becomes(tmp_path, py):
    """The real pkg/__init__.py defines X; the patch removes it. Patched, the real pkg is a
    namespace package, and so is the reconstruction's."""
    base = {"pkg/__init__.py": "X = 1\n", "pkg/core.py": "def f():\n    return 1\n"}

    def change(root):
        os.remove(root / "pkg/__init__.py")

    patch = _git_patch(tmp_path, base, change)
    dst = _regime(tmp_path, base, _world(_seen({"pkg/core.py": base["pkg/core.py"]})))
    assert (dst / ".ghost_nsdirs").read_text().split() == ["pkg"]
    apply_patch_edits(str(dst), patch)
    r, hits = _run(py, tmp_path, dst, "import pkg.core\nprint(getattr(pkg, 'X', None), pkg.core.f())\n")
    assert r.returncode == 0 and r.stdout.split() == ["None", "1"], r.stderr
    # on 6881cd5: the stand-in stayed, and asking it for X was logged
    assert _main(hits) == [], hits
    assert (dst / ".ghost_nsdirs").read_text() == ""


REMOVE = ("import os\n"
          "try:\n    os.remove(os.path.join('pkg', '__init__.py'))\nexcept FileNotFoundError:\n    pass\n"
          "import pkg.core\nprint(pkg.core.f())\n")


@pytest.mark.parametrize("own", [False, True], ids=["the real one", "one the run wrote"])
def test_a_run_that_removes_a_stand_in_s_init_logs_the_removal_not_the_import_after(tmp_path, py, own):
    """Removing pkg/__init__.py fails here and may not in the real repository: logged. Afterwards
    the real pkg has none either, and the import is not logged again. One the run wrote itself
    is its own: removing it, and importing the package then, logs nothing."""
    base = {"pkg/__init__.py": "X = 1\n", "pkg/core.py": "def f():\n    return 1\n"}
    dst = _regime(tmp_path, base, _world(_seen({"pkg/core.py": base["pkg/core.py"]})))
    script = ("open(os.path.join('pkg', '__init__.py'), 'w').close()\n" if own else "") + REMOVE
    r, hits = _run(py, tmp_path, dst, "import os\n" + script)
    assert r.returncode == 0 and r.stdout.split() == ["1"], r.stderr
    # on 6881cd5: nothing logged either way
    assert _main(hits) == ([] if own else ["nsinit pkg"]), hits
    if own:  # (and a process that removed nothing logs the import, as before)
        r, hits = _run(py, tmp_path, dst, "import pkg.core\nprint(pkg.core.f())\n")
        assert r.returncode == 0 and _main(hits) == ["nsinit pkg"], (r.stderr, hits)


APP = {
    "app/__init__.py": "",
    "app/core.py": "def ok():\n    return True\n",
    "app/ns/helper.py": "H = 1\n",  # a namespace package the tests import alone: no module from it
    "app/plug/extra.py": "X = 1\n",  # one they import a module from
}
TEST_APP = ("import app.core\nimport app.ns\nimport app.plug.extra\n\n\n"
            "def test_ok():\n"
            "    assert app.core.ok() and app.plug.extra.X == 1\n"
            "    assert getattr(app.ns, '__file__', None) is None and getattr(app.plug, '__file__', None) is None\n")


def test_a_footprint_whose_run_imports_namespace_packages_builds_them_as_namespace_packages(tmp_path, py):
    """``ghostrepo footprint``: the run listed app/plug (it imported a module from it), not app/ns.
    Each is a namespace package in the reconstruction, and the grade is the real one's."""
    _needs_pytest(py)
    files = dict(APP, **{"tests/test_app.py": TEST_APP})
    repo, world, ghost = _footprint_build(tmp_path, py, files)
    assert _real(py, repo)[0] == "pass"
    assert "app/plug" in world["complete_dirs"] and "app/ns" not in world["complete_dirs"], world
    # on 6881cd5: nothing told the footprint that app/ns has no __init__.py
    assert "app/ns/__init__.py" in world["known_absent"], world
    assert (ghost / ".ghost_nsdirs").read_text() == ""
    g = _grade(tmp_path, py, ghost)
    assert g["verdict"] == "pass", g


def test_a_regime_of_a_footprint_whose_run_imports_a_namespace_package_alone_knows_it(tmp_path, py):
    """dyn_run's footprint: the open log of a run in the real checkout (TaskEnv.open_records)
    and access_facts, then a regime of what it learned."""
    real = tmp_path / "real"
    _write(real, APP)
    log = tmp_path / "open.log"
    r, _ = _run(py, tmp_path, real, "import app.ns\nprint(getattr(app.ns, '__file__', None))\n",
                GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0 and r.stdout.split() == ["None"], r.stderr
    facts = access_facts(TaskEnv.open_records(str(log)), set(APP) | {"t.py"}, set(APP) | {"t.py"})
    # on 6881cd5: the import system found no app/ns/__init__.py through a stat no hook saw
    assert "app/ns/__init__.py" in facts["known_absent"], facts
    w = _world(_seen({"app/__init__.py": ""}), **{k: set(facts[k]) for k in dyn_run.TREE_FACTS})
    dst = _regime(tmp_path, APP, w)
    r, hits = _run(py, tmp_path, dst, "import app.ns\nprint(getattr(app.ns, '__file__', None))\n")
    assert r.returncode == 0 and r.stdout.split() == ["None"], r.stderr
    assert _main(hits) == [], hits


def test_a_footprint_discloses_nothing_of_an_init_that_a_namespace_line_passed_over(tmp_path, py):
    """A setuptools namespace line in a .pth file makes the package from another distribution's
    directory, and a develop install's line adds the repository's directory to its path, whose
    __init__.py exists and never runs (googleapis' google/__init__.py). The run used nothing of
    that file: the footprint neither builds it whole (used_files) nor takes it for absent."""
    real = tmp_path / "real"
    _write(real, APP)
    _write(tmp_path / "dist", {"app/other.py": "O = 1\n"})  # the other distribution's portion
    log = tmp_path / "open.log"
    script = ("import importlib.machinery, importlib.util, os, sys\n"
              "m = sys.modules.setdefault('app', importlib.util.module_from_spec(\n"
              "    importlib.machinery.PathFinder.find_spec('app', [%r])))\n"
              "m.__path__.append(os.path.abspath('app'))\n"
              "import app.core\nprint(app.core.ok(), getattr(app, '__file__', None))\n" % str(tmp_path / "dist"))
    r, _ = _run(py, tmp_path, real, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0 and r.stdout.split() == ["True", "None"], r.stderr
    facts = access_facts(TaskEnv.open_records(str(log)), set(APP) | {"t.py"}, set(APP) | {"t.py"})
    assert "app/__init__.py" not in facts["used_files"] | facts["known_absent"], facts
    assert "app/__init__.py" not in dyn_run.footprint_whole(set(APP), {}, facts)
