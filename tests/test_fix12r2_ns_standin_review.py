"""Regression tests for the review of fix12r2's namespace stand-ins. Each test that names what is
logged, and the footprint run that ends with os._exit, fails on 42e3537; the others guard what the
fix must leave alone (they pass there too).

A package directory whose __init__.py the reconstruction does not know was a stand-in, whose import
is logged ("nsinit"), only if it held a Python file outside its tests (write_unknown_inits): one
that held only data (templates beside the real __init__.py that defines a name), or only tests
(the reconstruction of tensorly-221's trace_f1 regime, where nothing of the package itself was
known), imported as a plain namespace package with nothing logged, and so did the top-level src
imported as a package (an import root, never a stand-in). Each such directory is now listed apart
(.ghost_nsimport), unless the reconstruction knows it has no __init__.py: importing it is logged as
a stand-in's import is, and so is what is asked of it then. A probe of its __init__.py is no
stand-in's import (a walk for packages probes every data directory), nor is its place on sys.path
(src is an import root). Since the probes fix (6cb3b90) the program's own probe of an __init__.py
the reconstruction does not know to be missing is a data gap, as any probe of a path the real
repository may hold is (the real directory may have one: a walk for packages would find it there);
pytest's own probes of it are a tool's, and quiet. A footprint's run records each directory of a namespace package it imported that lacks the
file, so its regimes import such a package with nothing logged; it now does so also when the run
ends without exit handlers (os._exit), as a forked child or a timed-out run does."""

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
from test_fix7_cli import _footprint_build, _grade, _needs_pytest, _real  # noqa: E402

TEMPLATES = {
    "pkg/__init__.py": "",
    "pkg/core.py": "def f():\n    return 1\n",
    "pkg/templates/__init__.py": "TEMPLATE = 'page.html'\n",  # the real file defines a name
    "pkg/templates/page.html": "<html></html>\n",
}
ASK = {
    "from-import": "from pkg.templates import TEMPLATE\nprint(TEMPLATE)\n",
    "attribute": "import pkg.templates\nprint(pkg.templates.TEMPLATE)\n",
    "resources": ("import importlib.resources\n"
                  "print(importlib.resources.files('pkg.templates').joinpath('page.html').read_text().strip())\n"),
}


def _manifest(dst, name):
    """A manifest's paths ([] if it is not there: 42e3537 writes no .ghost_nsimport)."""
    f = dst / name
    return f.read_text().split() if f.exists() else []


def _templates_regime(tmp_path):
    """What a trace showed: every file but pkg/templates/__init__.py."""
    return _regime(tmp_path, TEMPLATES, _world(_seen({p: t for p, t in TEMPLATES.items()
                                                       if p != "pkg/templates/__init__.py"})))


@pytest.mark.parametrize("how", sorted(ASK))
def test_importing_a_package_directory_that_holds_no_python_file_is_logged(tmp_path, py, how):
    """The review's P1: the reconstruction knows pkg/templates/page.html, not the __init__.py
    beside it. Importing pkg.templates runs that file in the real repository."""
    real = tmp_path / "real"
    _write(real, TEMPLATES)
    r, _ = _run(py, tmp_path, real, ASK[how])
    assert r.returncode == 0, r.stderr
    dst = _templates_regime(tmp_path)
    r, hits = _run(py, tmp_path, dst, ASK[how])
    # on 42e3537: nothing at the main tier but for the resources on 3.13 (dirgap), and never this
    assert "nsinit pkg/templates" in _main(hits), (r.stderr[-600:], hits)
    assert _manifest(dst, ".ghost_nsdirs") == [] and _manifest(dst, ".ghost_nsimport") == ["pkg/templates"]


TENSORLY = {
    "pkg/__init__.py": "def f():\n    return 1\n",
    "pkg/tests/test_f.py": "import pkg\n\n\ndef test_f():\n    assert pkg.f() == 1\n",
}


def test_a_package_of_which_the_reconstruction_has_only_tests_logs_its_import(tmp_path, py):
    """tensorly-221's trace_f1 regime: a trace that showed nothing of the package, whose tests every
    regime has whole. The run failed with nothing logged, and six of its verdicts were right only
    because the candidates' real ones were fails too."""
    real = tmp_path / "real"
    _write(real, TENSORLY)
    script = "import pkg\nprint(pkg.f())\n"
    r, _ = _run(py, tmp_path, real, script)
    assert r.returncode == 0 and r.stdout.split() == ["1"], r.stderr
    dst = _regime(tmp_path, TENSORLY, _world({}))
    r, hits = _run(py, tmp_path, dst, script)
    assert r.returncode != 0 and "has no attribute 'f'" in r.stderr, r.stderr
    # on 42e3537: no record
    assert _main(hits) == ["nsinit pkg", "undef pkg/__init__.py.f"], hits
    assert _manifest(dst, ".ghost_nsdirs") == [] and _manifest(dst, ".ghost_nsimport") == ["pkg"]


PLANET_SRC = {
    # src imported as a package, its __init__.py importing .http before .auth (planet's shape)
    "src/__init__.py": "from .http import Session\nfrom .auth import Auth\n",
    "src/http.py": "from .auth import Auth\n\n\nclass Session:\n    auth = Auth\n",
    "src/auth.py": "from . import http\n\n\nclass Auth:\n    pass\n\n\nclass _SecretFile:\n    pass\n",
}


def test_src_imported_as_a_package_with_its_init_unknown_logs_its_import(tmp_path, py):
    """The review's P2: the top-level src is an import root, never a stand-in, but a run may
    import it as a package all the same."""
    script = "from src.auth import _SecretFile\nprint(_SecretFile.__name__)\n"
    real = tmp_path / "real"
    _write(real, PLANET_SRC)
    r, _ = _run(py, tmp_path, real, script)
    assert r.returncode == 0 and r.stdout.split() == ["_SecretFile"], r.stderr
    dst = _regime(tmp_path, PLANET_SRC, _world(_seen({p: t for p, t in PLANET_SRC.items() if p != "src/__init__.py"})))
    r, hits = _run(py, tmp_path, dst, script)
    assert r.returncode != 0 and "partially initialized module 'src.auth'" in r.stderr, r.stderr
    # on 42e3537: no record
    assert _main(hits) == ["nsinit src"], hits
    assert _manifest(dst, ".ghost_nsdirs") == [] and _manifest(dst, ".ghost_nsimport") == ["src"]


SRC_LAYOUT = {
    "src/pkg/__init__.py": "",
    "src/pkg/core.py": "def f():\n    return 1\n",
    "src/pkg/py.typed": "",
}


def test_src_as_an_import_root_is_no_stand_in(tmp_path, py):
    """A src layout: src on sys.path, its packages imported from it, and the probe of its
    __init__.py that pytest makes to tell where a package starts. Nothing is logged, though src
    is listed for an import of it as a package."""
    script = ("import os, sys\nsys.path.insert(0, os.path.abspath('src'))\n"
              "import pkg.core\nprint(pkg.core.f(), os.path.isfile(os.path.join('src', '__init__.py')))\n")
    real = tmp_path / "real"
    _write(real, SRC_LAYOUT)
    r, _ = _run(py, tmp_path, real, script)
    assert r.returncode == 0 and r.stdout.split() == ["1", "False"], r.stderr
    dst = _regime(tmp_path, SRC_LAYOUT, _world(_seen(SRC_LAYOUT)))
    r, hits = _run(py, tmp_path, dst, script)
    assert r.returncode == 0 and r.stdout.split() == ["1", "False"], r.stderr
    # the program's own probe of src/__init__.py, which the reconstruction does not know to be
    # missing, is a data gap since the probes fix (6cb3b90); src as an import root is no stand-in
    assert _main(hits) == ["datagap src/__init__.py"], hits
    r, hits = _run(py, tmp_path, dst, script.replace(", os.path.isfile(os.path.join('src', '__init__.py'))", ""))
    assert r.returncode == 0 and r.stdout.split() == ["1"], r.stderr
    assert _main(hits) == [], hits


DATA = {
    "pkg/__init__.py": "",
    "pkg/core.py": "def f():\n    return 1\n",
    "pkg/templates/page.html": "<html></html>\n",  # no __init__.py: a namespace package if imported
}
KNOWN = {
    "known whole": dict(files_exist=set(DATA), dirs_exist={"pkg/templates"}, complete_dirs={"pkg/templates"}),
    "its __init__.py known absent": dict(known_absent={"pkg/templates/__init__.py"}),
}
NS_ASK = ("import os\nimport pkg.templates\n"
          "print(getattr(pkg.templates, '__file__', None), os.path.isfile(os.path.join('pkg', 'templates', '__init__.py')))\n")


@pytest.mark.parametrize("how", sorted(KNOWN))
def test_a_data_directory_known_to_have_no_init_imports_silently(tmp_path, py, how):
    """Where the reconstruction knows pkg/templates has no __init__.py, it imports as the
    namespace package it is in the real repository, with nothing logged."""
    real = tmp_path / "real"
    _write(real, DATA)
    r, _ = _run(py, tmp_path, real, NS_ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False"], r.stderr
    dst = _regime(tmp_path, DATA, _world(_seen(DATA), **KNOWN[how]))
    r, hits = _run(py, tmp_path, dst, NS_ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False"], r.stderr
    assert _main(hits) == [], hits
    assert _manifest(dst, ".ghost_nsimport") == []


PROBE = ("import os\n"
         "print([d for d in ('pkg', os.path.join('pkg', 'templates')) if os.path.isfile(os.path.join(d, '__init__.py'))])\n")


def test_a_data_directory_logs_its_import_not_a_probe_of_its_init(tmp_path, py):
    """A walk for packages (setuptools' find_packages) probes the __init__.py of every directory:
    one that holds no Python file is no stand-in for that. Since the probes fix (6cb3b90) the probe
    is a data gap where the reconstruction does not know the file to be missing (the real
    directory may have one, and the walk would find it there). Imported, the directory is a
    stand-in: the reconstruction does not know that the real pkg/templates has no __init__.py."""
    real = tmp_path / "real"
    _write(real, DATA)
    r, _ = _run(py, tmp_path, real, PROBE)
    assert r.returncode == 0 and r.stdout.strip() == "['pkg']", r.stderr
    dst = _regime(tmp_path, DATA, _world(_seen(DATA)))
    r, hits = _run(py, tmp_path, dst, PROBE)
    assert r.returncode == 0 and r.stdout.strip() == "['pkg']", r.stderr
    assert _main(hits) == ["datagap pkg/templates/__init__.py"], hits  # not nsinit: no import
    r, hits = _run(py, tmp_path, dst, NS_ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False"], r.stderr
    # on 42e3537: nothing logged (NS_ASK probes the __init__.py too, after the import)
    assert _main(hits) == ["datagap pkg/templates/__init__.py", "nsinit pkg/templates"], hits


def test_the_control_lists_no_directory(tmp_path, py):
    """The control has every file: a directory without an __init__.py has none. Built as dyn_run
    builds control_full, every directory of it complete (so a probe of the missing
    pkg/templates/__init__.py is no data gap either)."""
    real = tmp_path / "real"
    _write(real, DATA)
    dst = tmp_path / "control"
    dirs = dyn_run.tree_dirs(DATA)
    dyn_run.write_regime(str(dst), str(real), _world(_seen(DATA), dirs_exist=dirs, complete_dirs=dirs), set(), [], [],
                         complete=True)
    r, hits = _run(py, tmp_path, dst, NS_ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False"], r.stderr
    assert _main(hits) == [], hits
    assert not (dst / ".ghost_nsimport").exists()


def test_a_data_directory_whose_init_the_patch_removes_is_no_stand_in_after_it(tmp_path, py):
    """The patch removes pkg/templates/__init__.py: patched, the real pkg.templates is a namespace
    package, and so is the reconstruction's; before the patch its import is logged."""
    def change(root):
        os.remove(root / "pkg/templates/__init__.py")

    patch = _git_patch(tmp_path, TEMPLATES, change)
    dst = _templates_regime(tmp_path)
    r, hits = _run(py, tmp_path, dst, NS_ASK)
    # on 42e3537: nothing logged (the probe after the import: a data gap since 6cb3b90)
    assert _main(hits) == ["datagap pkg/templates/__init__.py", "nsinit pkg/templates"], hits
    apply_patch_edits(str(dst), patch)
    r, hits = _run(py, tmp_path, dst, NS_ASK)
    assert r.returncode == 0 and r.stdout.split() == ["None", "False"], r.stderr
    assert _main(hits) == [], hits
    assert _manifest(dst, ".ghost_nsimport") == []


REMOVE = ("import os\n"
          "try:\n    os.remove(os.path.join('pkg', 'templates', '__init__.py'))\nexcept FileNotFoundError:\n    pass\n"
          "import pkg.templates\nprint(pkg.templates.__name__)\n")


@pytest.mark.parametrize("own", [False, True], ids=["the real one", "one the run wrote"])
def test_a_run_that_removes_a_data_directory_s_init_logs_the_removal_not_the_import_after(tmp_path, py, own):
    """As for a stand-in: removing pkg/templates/__init__.py fails here and may not in the real
    repository (logged); afterwards the real directory has none either, and the import is not
    logged. One the run wrote itself is its own: removing it, then importing, logs nothing."""
    dst = _templates_regime(tmp_path)
    script = ("open(os.path.join('pkg', 'templates', '__init__.py'), 'w').close()\n" if own else "") + REMOVE
    r, hits = _run(py, tmp_path, dst, "import os\n" + script)
    assert r.returncode == 0 and r.stdout.split() == ["pkg.templates"], r.stderr
    # on 42e3537: nothing logged either way. (Removing a file that the real repository may hold is
    # a data gap too since test_fix12r2c_holes, as a probe of it is)
    assert _main(hits) == ([] if own else ["datagap pkg/templates/__init__.py", "nsinit pkg/templates"]), hits


NS = {
    "app/__init__.py": "",
    "app/ns/sub/mod.py": "X = 1\n",  # app.ns and app.ns.sub: namespace packages
}


def test_a_footprint_run_that_ends_without_exit_handlers_records_its_namespace_packages(tmp_path, py):
    """The review's second finding: a run that ends with os._exit (a forked child, a timed-out
    run) runs no exit handler; an import below a namespace package names it, and the run records
    it once the import system has made it."""
    real = tmp_path / "real"
    _write(real, NS)
    log = tmp_path / "open.log"
    script = "import os, sys\nimport app.ns.sub.mod\nprint(app.ns.sub.mod.X)\nsys.stdout.flush()\nos._exit(0)\n"
    r, _ = _run(py, tmp_path, real, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0 and r.stdout.split() == ["1"], r.stderr
    recs = TaskEnv.open_records(str(log))
    # on 42e3537: neither (it looked at the packages above a module only at a later import below them)
    assert {"U app/ns/__init__.py", "U app/ns/sub/__init__.py"} <= set(recs), recs
    facts = access_facts(recs, set(NS) | {"t.py"}, set(NS) | {"t.py"})
    assert {"app/ns/__init__.py", "app/ns/sub/__init__.py"} <= facts["known_absent"], facts


TEST_ASSETS = ("import os\nimport app.assets\n\n\n"
               "def test_logo():\n"
               "    d = list(app.assets.__path__)[0]\n"
               "    assert open(os.path.join(d, 'logo.txt')).read() == 'logo\\n'\n"
               "    assert getattr(app.assets, '__file__', None) is None\n")


def test_a_footprint_regime_imports_a_real_namespace_package_of_data_silently(tmp_path, py):
    """``ghostrepo footprint`` and ``build``: the run imported app.assets, a namespace package
    that holds only data, and the reconstruction knows it has no __init__.py: the grade is the
    real one's."""
    _needs_pytest(py)
    files = {"app/__init__.py": "", "app/assets/logo.txt": "logo\n", "tests/test_assets.py": TEST_ASSETS}
    repo, world, ghost = _footprint_build(tmp_path, py, files)
    assert _real(py, repo)[0] == "pass"
    assert "app/assets/__init__.py" in world["known_absent"], world
    g = _grade(tmp_path, py, ghost)
    assert g["verdict"] == "pass", g
    assert _manifest(ghost, ".ghost_nsimport") == []


def test_a_footprint_regime_imports_src_as_the_namespace_package_it_is(tmp_path, py):
    """A run that imports src as a package, where the real one has no __init__.py, and nothing
    from it (so it lists nothing there): its footprint records that src has none, and a regime of
    what it learned imports src with nothing logged."""
    files = {"src/pkg/__init__.py": "", "src/pkg/core.py": "def f():\n    return 1\n"}
    real = tmp_path / "real"
    _write(real, files)
    log = tmp_path / "open.log"
    script = "import src\nprint(getattr(src, '__file__', None))\n"
    r, _ = _run(py, tmp_path, real, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0 and r.stdout.split() == ["None"], r.stderr
    facts = access_facts(TaskEnv.open_records(str(log)), set(files) | {"t.py"}, set(files) | {"t.py"})
    assert "src/__init__.py" in facts["known_absent"] and "src" not in facts["complete_dirs"], facts
    w = _world(_seen(files), **{k: set(facts[k]) for k in dyn_run.TREE_FACTS})
    dst = _regime(tmp_path, files, w)
    r, hits = _run(py, tmp_path, dst, script)
    assert r.returncode == 0 and r.stdout.split() == ["None"], r.stderr
    assert _main(hits) == [], hits
    assert _manifest(dst, ".ghost_nsimport") == []
