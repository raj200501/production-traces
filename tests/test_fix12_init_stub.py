"""Regression tests for the held-out run's init stubs (planetlabs__planet-client-python-768,
stitch_all and stitch_files: 12 silent false rejects). Each test fails on the frozen harness but
those marked as guards, which hold on both: what must stay quiet.

An ``__init__.py`` the reconstruction knows exists but not what it runs (a listing named it, the
lines a trace showed of it do not build, or a footprint's run listed or probed it) was written
empty, and importing the package ran nothing with nothing logged: the real one's imports and their
order, registrations and configuration were dropped. planet's imports ``.http`` before ``.auth``;
with it empty, the conftest's ``from planet.auth import _SecretFile`` imported ``planet.auth``
first, which imported ``planet.http``, which imported ``Auth`` from the partially initialized
``planet.auth``: an ImportError before any stub or gap was reached, and no record. Such a file now
logs its import as a stub module's ("stub" with the package's name), wherever it runs (a patch that
edits it leaves it so), while one the reconstruction knows has no statements stays quiet (a Python
file whose length is known to be 0 is known: empty); a footprint (the audit's and ``ghostrepo
footprint``) discloses a Python file it knows only to exist whose source has no statements as
known: its lines blank, its comments withheld, its length.

From the review of that fix: a stub run under a name that is not its own (a plugin loader's
``spec_from_file_location``) logged that name, which the owner answered "no such module", and the
next round dropped the record and gave a verdict (a wrong one) from a run that ran the file as
nothing; the record now names the file there, which no answer about names drops. And the regimes
that give every file a trace saw whole (``trace_f0_files``, ``stitch_files``) gave a Python file it
showed to be empty (its length 0) as an init stub, which the regimes of its lines build empty."""

import json
import os
import pickle
import gzip
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.ask import Oracle, blocks_verdict, disclose, drop_answered, requests_from_run  # noqa: E402
from ghostrepo.ghost import GhostRepo, PatchFailed, apply_patch_edits  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402
from test_fix2_artifacts import git  # noqa: E402
from test_fix3_integration import _main, _run, _write  # noqa: E402
from test_fix5_prefreeze import _git_patch, _regime, _seen, _world  # noqa: E402
from test_fix7_cli import _edit, _footprint_build, _gr, _grade, _needs_pytest, _real  # noqa: E402


def _stubs(hits):
    return [h for h in _main(hits) if h.startswith("stub ")]


# --- an __init__.py known only to exist logs its import --------------------------------------------------

CORE = "def f():\n    return 1\n"
REAL = {"pkg/__init__.py": "from .core import f\n\nREGISTRY = {'f': f}\n", "pkg/core.py": CORE}


def _init_unknown(how):
    """A world that knows pkg/core.py whole and pkg/__init__.py ``how``."""
    w = _world(_seen({"pkg/core.py": CORE}))
    if how == "named by a listing":
        w["exists"].add("pkg/__init__.py")
    elif how == "lines that do not build":  # what a trace showed of it does not parse as a file
        w["lines"]["pkg/__init__.py"], w["lengths"]["pkg/__init__.py"] = {1: ")"}, 1
        w["exists"].add("pkg/__init__.py")
    else:  # a footprint's run listed its directory (and ran nothing of it)
        w["files_exist"] = {"pkg/__init__.py"}
        w["dirs_exist"], w["complete_dirs"] = {"pkg"}, {"pkg"}
    return w


RUNS = {
    "import": "import pkg.core\nprint(pkg.core.f())\n",
    "spec_from_file_location": ("import importlib.util\n"
                                "s = importlib.util.spec_from_file_location('pkg', 'pkg/__init__.py',\n"
                                "    submodule_search_locations=['pkg'])\n"
                                "m = importlib.util.module_from_spec(s)\ns.loader.exec_module(m)\nprint(1)\n"),
}


@pytest.mark.parametrize("run", sorted(RUNS))
@pytest.mark.parametrize("how", ["named by a listing", "lines that do not build", "listed by a footprint's run"])
def test_an_init_known_only_to_exist_logs_its_import(tmp_path, py, how, run):
    w = _init_unknown(how)
    g = GhostRepo.from_world(w["lines"], w["lengths"], w["exists"], files_exist=w.get("files_exist", ()))
    assert g.files["pkg/__init__.py"].kind == "init_stub"
    dst = _regime(tmp_path, REAL, w)
    r, hits = _run(py, tmp_path, dst, RUNS[run])
    assert r.returncode == 0 and r.stdout.split() == ["1"], r.stderr
    # on the frozen harness: nothing at the main tier (the package's code ran as nothing)
    assert _stubs(hits) == ["stub pkg"], hits


PLANET = {
    # the real __init__.py imports .http before .auth, which is what lets the two import each other
    "pkg/__init__.py": "from .http import Session\nfrom .auth import Auth\n",
    "pkg/http.py": "from .auth import Auth\n\n\nclass Session:\n    auth = Auth\n",
    "pkg/auth.py": "from . import http\n\n\nclass Auth:\n    pass\n\n\nclass _SecretFile:\n    pass\n",
}
CONFTEST_IMPORT = "from pkg.auth import _SecretFile\nprint(_SecretFile.__name__)\n"


def test_two_modules_made_to_import_each_other_by_their_init_s_order_log_instead_of_failing_silently(tmp_path, py):
    """planet: the conftest imports ``planet.auth`` first. With the real ``__init__.py`` that works;
    with one known only by a listing, the import fails, and the record says why the reconstruction
    may differ."""
    real = tmp_path / "real"
    _write(real, PLANET)
    r, hits = _run(py, tmp_path, real, CONFTEST_IMPORT)
    assert r.returncode == 0 and r.stdout.split() == ["_SecretFile"], r.stderr
    w = _world(_seen({p: t for p, t in PLANET.items() if p != "pkg/__init__.py"}))
    w["exists"].add("pkg/__init__.py")  # an `ls pkg` named it; no trace showed it
    dst = _regime(tmp_path, PLANET, w)
    r, hits = _run(py, tmp_path, dst, CONFTEST_IMPORT)
    assert r.returncode != 0 and "partially initialized module 'pkg.auth'" in r.stderr, (r.stdout, r.stderr)
    # on the frozen harness: no record at all, so the abstaining grader rejected a passing patch
    assert _stubs(hits) == ["stub pkg"], hits


# --- one the reconstruction knows has no statements stays quiet --------------------------------------------

EMPTY = {"pkg/__init__.py": "", "pkg/core.py": CORE}
COMMENTS = {"pkg/__init__.py": "# Copyright\n\n# the package\n", "pkg/core.py": CORE}


@pytest.mark.parametrize("how", ["empty, shown", "comments, disclosed blank and withheld", "comments, shown"])
def test_guard_an_init_known_to_have_no_statements_imports_quietly(tmp_path, py, how):
    if how == "empty, shown":
        base, w = EMPTY, _world(_seen(EMPTY))
    elif how == "comments, shown":
        base, w = COMMENTS, _world(_seen(COMMENTS))
    else:  # as a footprint's layout lines are disclosed: blank, the comments' text withheld
        base = COMMENTS
        w = _world(_seen({"pkg/core.py": CORE}))
        w["lines"]["pkg/__init__.py"], w["lengths"]["pkg/__init__.py"] = {1: "", 2: "", 3: ""}, 3
        w["exists"].add("pkg/__init__.py")
        w["withheld"] = {"pkg/__init__.py": [1, 3]}
    dst = _regime(tmp_path, base, w)
    assert "pkg/__init__.py" not in (dst / ".ghost_partial").read_text().split()
    r, hits = _run(py, tmp_path, dst, RUNS["import"])
    assert r.returncode == 0 and r.stdout.split() == ["1"], r.stderr
    assert _main(hits) == [], hits


@pytest.mark.parametrize("path", ["pkg/__init__.py", "pkg/empty.py"])
def test_a_python_file_whose_length_is_known_to_be_0_is_known_empty(tmp_path, py, path):
    """A trace's window header, `(0 lines total)`, shows an empty file's length and no line of it.
    Known only to exist, an __init__.py was a package whose names are unknown (and now logs its
    import), a module a stub that raised on import; the real one defines nothing."""
    base = {"pkg/__init__.py": "", "pkg/core.py": CORE, "pkg/empty.py": ""}
    w = _world(_seen({p: t for p, t in base.items() if p != path}))
    w["lengths"][path] = 0
    w["exists"].add(path)
    g = GhostRepo.from_world(w["lines"], w["lengths"], w["exists"])
    assert (g.files[path].kind, g.files[path].text) == ("exact", "")
    dst = _regime(tmp_path, base, w)
    assert path not in (dst / ".ghost_partial").read_text().split()
    mod = path[:-3].replace("/__init__", "").replace("/", ".")
    r, hits = _run(py, tmp_path, dst, f"import {mod}\nprint(sorted(k for k in vars({mod}) if not k.startswith('_')))\n")
    assert r.returncode == 0 and r.stdout.split() == ["[]"], r.stderr
    assert _main(hits) == [], hits


# --- a patch keeps an init stub loud ------------------------------------------------------------------------

REGISTER = "REGISTERED = []\n\n\ndef register(name):\n    REGISTERED.append(name)\n"
LONG_INIT = ("from .core import register\n"
             "register('pkg')\n" + "".join(f"# note {i}\n" for i in range(8)) + "NAME = 'pkg'\n")
EDIT_INIT = ("diff --git a/pkg/__init__.py b/pkg/__init__.py\n--- a/pkg/__init__.py\n+++ b/pkg/__init__.py\n"
             "@@ -9,3 +9,4 @@ register('pkg')\n # note 6\n # note 7\n NAME = 'pkg'\n+VERSION = '1'\n")
REGISTERED = "import pkg.core\nprint(pkg.core.REGISTERED)\n"


def test_a_patch_that_edits_an_init_stub_leaves_it_loud(tmp_path, py):
    """The patch's hunk shows the end of the file only: applied by position to an empty stand-in, it
    made a fragment that ran the patch's lines and nothing of the real file's (its registration),
    with nothing logged. The stand-in stays one, whose import is logged."""
    base = {"pkg/__init__.py": LONG_INIT, "pkg/core.py": REGISTER}
    real = tmp_path / "real"
    _write(real, base)
    assert apply_patch_edits(str(real), EDIT_INIT) == ["pkg/__init__.py"]
    r, hits = _run(py, tmp_path, real, REGISTERED)
    assert r.stdout.split() == ["['pkg']"], r.stderr
    w = _world(_seen({"pkg/core.py": REGISTER}))
    w["exists"].add("pkg/__init__.py")
    dst = _regime(tmp_path, base, w)
    before = (dst / "pkg" / "__init__.py").read_text()
    assert apply_patch_edits(str(dst), EDIT_INIT) == ["pkg/__init__.py"]
    r, hits = _run(py, tmp_path, dst, REGISTERED)
    assert r.returncode == 0 and r.stdout.split() == ["[]"], r.stderr
    # on the frozen harness: the fragment ran (no registration), with nothing logged
    assert _stubs(hits) == ["stub pkg"], (r.stdout, hits)
    assert (dst / "pkg" / "__init__.py").read_text() == before


NEW_INIT = ("diff --git a/pkg/__init__.py b/pkg/__init__.py\nnew file mode 100644\n--- /dev/null\n"
            "+++ b/pkg/__init__.py\n@@ -0,0 +1 @@\n+X = 2\n")


def test_guard_a_patch_that_creates_an_init_over_an_init_stub_applies(tmp_path, py):
    """As over a stub module: the real file may be empty, so the patch may apply there."""
    w = _world(_seen({"pkg/core.py": CORE}))
    w["exists"].add("pkg/__init__.py")
    dst = _regime(tmp_path, {"pkg/__init__.py": "", "pkg/core.py": CORE}, w)
    try:
        apply_patch_edits(str(dst), NEW_INIT)
    except PatchFailed as ex:
        pytest.fail(f"the patch did not apply: {ex}")
    assert (dst / "pkg" / "__init__.py").read_text() == "X = 2\n"
    r, hits = _run(py, tmp_path, dst, "import pkg\nprint(pkg.X)\n")
    assert r.stdout.split() == ["2"] and _stubs(hits) == [], (r.stderr, hits)


# --- disclosure on demand answers the record ----------------------------------------------------------------

def test_the_record_of_an_init_stub_asks_for_the_file_and_the_answer_makes_it_quiet(tmp_path, py):
    """The record names the package; the owner's answer to it (its skeleton: the comments only, as
    blank lines) makes it a file known to have no statements, whose import logs nothing."""
    real = tmp_path / "real"
    _write(real, COMMENTS)
    w = _world(_seen({"pkg/core.py": CORE}))
    w["exists"].add("pkg/__init__.py")
    dst = _regime(tmp_path, COMMENTS, w)
    r, hits = _run(py, tmp_path, dst, RUNS["import"])
    reqs = requests_from_run(_main(hits), [], str(dst))
    # on the frozen harness: no record, so nothing to ask for
    assert reqs == [("module", "pkg")], hits
    real_lines = {p: t.split("\n")[:-1] for p, t in COMMENTS.items()}
    disclose(w, Oracle(str(real), set(COMMENTS)), reqs, real_lines, lambda p: False)
    assert w["lines"]["pkg/__init__.py"] == {1: "", 2: "", 3: ""} and w["withheld"]["pkg/__init__.py"] == {1, 3}
    shutil.rmtree(dst)
    dst = _regime(tmp_path, COMMENTS, w)
    r, hits = _run(py, tmp_path, dst, RUNS["import"])
    assert r.stdout.split() == ["1"] and _main(hits) == [], (r.stderr, hits)


# --- footprints disclose a module that runs nothing as known ------------------------------------------------

FP_FILES = {
    "pkg/__init__.py": "",
    "pkg/core.py": "X = 1\n",
    "pkg/plugins/__init__.py": "# Plugins register here.\n\n# (none yet)\n",  # comments only
    "pkg/plugins/blank.py": "",  # empty
    "pkg/plugins/a.py": "A = 1\n",  # a statement
    "pkg/extras/__init__.py": '"""Extras."""\n',  # a docstring is a statement, which runs
    "tests/test_pkg.py": "def test_x():\n    pass\n",
}
F2P = "tests/test_pkg.py::test_x"
HEAD = "diff --git a/pkg/core.py b/pkg/core.py\n--- a/pkg/core.py\n+++ b/pkg/core.py\n"
GOLD = HEAD + "@@ -1 +1 @@\n-X = 1\n+X = 2\n"
BAD = HEAD + "@@ -1 +1 @@\n-X = 1\n+X = 3\n"


class FootprintEnv(TaskEnv):
    """The audit's environment without a venv or pytest: a run passes the test iff ``pkg/core.py``
    holds the gold patch's line; a footprint's run imports ``pkg`` and ``pkg.core`` (its open log
    and its trace say so) and lists ``pkg/plugins`` and ``pkg/extras``, importing neither."""

    def install(self) -> bool:
        return True

    def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None,
                  patchfail=None) -> dict:
        if trace_out:
            with open(trace_out + ".1", "w") as fh:
                json.dump({"pkg/core.py": [1]}, fh)
        if open_log:
            with open(open_log + ".1", "w") as fh:
                fh.write("pkg/__init__.py\npkg/core.py\nD pkg/plugins\nD pkg/extras\n")
        with open(os.path.join(tree, "pkg", "core.py")) as fh:
            ok = "X = 2" in fh.read()
        return {"rc": 0, "secs": 0.0, "status": {t: "PASSED" if ok else "FAILED" for t in known}, "tail": "",
                "hits": {} if patchfail is None else {"patchfail": 1}, "hit_examples": [], "hit_lines": [],
                "missing_names": []}


@pytest.fixture
def fp_task(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    _write(repo, FP_FILES)
    git("-C", str(repo), "init", "-q")
    git("-C", str(repo), "add", "-A")
    git("-C", str(repo), "commit", "-qm", "base")
    repos = tmp_path / "repos"
    repos.mkdir()
    git("clone", "-q", "--bare", str(repo), str(repos / "acme__pkg.git"))
    monkeypatch.setattr(dyn_run, "REPOS", str(repos))
    monkeypatch.setattr(dyn_run, "TaskEnv", FootprintEnv)
    monkeypatch.setattr(dyn_run, "importable_tops", lambda py: {})
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1},
             "exists": ["pkg/__init__.py", "pkg/core.py"]}
    trajs = [dict(world, patch=GOLD, patch_hash="good", target=True, model="m", n_actions=1),
             dict(world, patch=BAD, patch_hash="bad", target=False, model="m", n_actions=1)]
    meta = {"instance_id": "acme__pkg-1", "repo": "acme/pkg", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [F2P], "PASS_TO_PASS": [], "patch": GOLD}
    return meta, trajs


def test_the_audit_s_footprint_discloses_a_module_it_listed_that_has_no_statements_as_known(
        tmp_path, py, monkeypatch, fp_task):
    meta, trajs = fp_task
    monkeypatch.setenv("GHOST_KEEP", "1")
    work, res = tmp_path / "work", {}
    dyn_run._run(meta, trajs, str(work), res, 1.0, str(tmp_path))
    assert res["stage"] == "done" and res["valid"], res.get("stage")
    with gzip.open(tmp_path / "acme__pkg-1.fp.pkl.gz", "rb") as fh:
        fps = pickle.load(fh)
    for label in ("base", "base_funcs", "gold", "gold_funcs"):
        fp = fps[label]
        # on the frozen harness: both only in files_exist, so both became stand-ins
        assert fp["lines"].get("pkg/plugins/__init__.py") == {1: "", 2: "", 3: ""}, (label, fp["lines"])
        assert fp["withheld"].get("pkg/plugins/__init__.py") == [1, 3] and fp["lengths"]["pkg/plugins/__init__.py"] == 3
        assert fp["lines"].get("pkg/plugins/blank.py") == {} and fp["lengths"]["pkg/plugins/blank.py"] == 0
        # what has a statement is not guessed: a module, and a docstring
        assert {"pkg/plugins/a.py", "pkg/extras/__init__.py"} <= fp["files_exist"], fp["files_exist"]
        assert not {"pkg/plugins/a.py", "pkg/extras/__init__.py"} & set(fp["lines"]), label
    script = ("import pkg.plugins, pkg.plugins.blank\nprint(pkg.plugins.__name__)\n"
              "import pkg.extras\nprint(pkg.extras.__name__)\n")
    for name in ("fp_base", "fp_both_funcs", "fp_gold_files"):
        dst = work / ("regime_" + name)
        kinds = res["regimes"][name]["build"]["kinds"]
        assert kinds.get("init_stub") == 1, (name, kinds)  # pkg/extras/__init__.py
        partial = (dst / ".ghost_partial").read_text().split()
        assert "pkg/plugins/__init__.py" not in partial and "pkg/extras/__init__.py" in partial, (name, partial)
        r, hits = _run(py, tmp_path, dst, script)
        assert r.stdout.split() == ["pkg.plugins", "pkg.extras"], (name, r.stderr)
        # the package known to run nothing is quiet; the one whose statements are unknown is not
        assert _main(hits) == ["stub pkg.extras"], (name, hits)


CLI_FILES = {
    "pkg/__init__.py": "",
    "pkg/core.py": ("import os\n\nHERE = os.path.dirname(__file__)\n\n\n"
                    "def names(d):\n    return sorted(os.listdir(os.path.join(HERE, d)))\n"),
    "pkg/plugins/__init__.py": "# Plugins register here.\n\n# (none yet)\n",
    "pkg/plugins/a.py": "A = 1\n",
    "pkg/extras/__init__.py": '"""Extras."""\n',
    "tests/test_core.py": ("import pkg.core\n\n\ndef test_names():\n"
                           "    assert 'a.py' in pkg.core.names('plugins') and pkg.core.names('extras')\n"),
}
CLI_CAND = ("diff --git a/pkg/core.py b/pkg/core.py\n--- a/pkg/core.py\n+++ b/pkg/core.py\n"
            "@@ -1,3 +1,4 @@\n import os\n+import pkg.{mod}  # noqa\n \n HERE = os.path.dirname(__file__)\n")


def test_ghostrepo_footprint_discloses_a_module_it_listed_that_has_no_statements_as_known(tmp_path, py):
    _needs_pytest(py)
    repo, world, ghost = _footprint_build(tmp_path, py, CLI_FILES)
    # on the frozen harness: only in files_exist
    assert world["lines"].get("pkg/plugins/__init__.py") == {"1": "", "2": "", "3": ""}, world["lines"]
    assert world["withheld"]["pkg/plugins/__init__.py"] == [1, 3] and world["lengths"]["pkg/plugins/__init__.py"] == 3
    assert {"pkg/plugins/a.py", "pkg/extras/__init__.py"} <= set(world["files_exist"]), world["files_exist"]
    assert "pkg/plugins/__init__.py" not in (ghost / ".ghost_partial").read_text().split()
    # a candidate that imports the package known to run nothing gets a verdict; one that imports the
    # package whose statements the footprint does not know (a docstring) does not
    g = _grade(tmp_path, py, ghost, CLI_CAND.format(mod="plugins"))
    assert g["verdict"] == "pass", g
    g = _grade(tmp_path, py, ghost, CLI_CAND.format(mod="extras"))
    assert g["verdict"] == "abstain" and "stub pkg.extras" in g["hit_examples"], g
    assert "module pkg.extras" in g["needs"], g


# --- a stub run under a name that is not its own is recorded by its file ------------------------------------

PLUG_CORE = "REG = []\n\n\ndef register(n):\n    REG.append(n)\n"
PLUG = {"pkg/__init__.py": "", "pkg/core.py": PLUG_CORE,
        "pkg/plugins/__init__.py": "from pkg.core import register\nregister('plugins')\n",
        "pkg/plugins/extra.py": "from pkg.core import register\nregister('extra')\n"}
BY_PATH = ("import importlib.util, runpy, pkg.core\n"
           "if {how!r} == 'spec_from_file_location':\n"
           "    s = importlib.util.spec_from_file_location('myplug', {path!r})\n"
           "    m = importlib.util.module_from_spec(s)\n"
           "    try:\n        s.loader.exec_module(m)\n    except ImportError:\n        print('ImportError')\n"
           "else:\n"
           "    try:\n        runpy.run_path({path!r})\n    except ImportError:\n        print('ImportError')\n"
           "print(pkg.core.REG)\n")


@pytest.mark.parametrize("how", ["spec_from_file_location", "runpy.run_path"])
@pytest.mark.parametrize("path", ["pkg/plugins/__init__.py", "pkg/plugins/extra.py"])
def test_a_stub_run_under_a_name_not_its_own_is_recorded_by_its_file_which_no_answer_about_names_drops(
        tmp_path, py, path, how):
    """A plugin loader runs a file known only by a listing (an init stub, a stub module) under a name
    of its own choosing. The record named that name; the owner's answer was that the repository has
    no such module, and the record was dropped (``drop_answered``): a verdict from a run that ran the
    file as nothing (or raised ImportError where the real file ran). (runpy.run_path reads the file
    first, which logs a data gap that kept such a run from a verdict; its stub's record named
    ``<run_path>``.)"""
    real = tmp_path / "real"
    _write(real, PLUG)
    script = BY_PATH.format(path=path, how=how)
    r, _ = _run(py, tmp_path, real, script)
    want = ["['plugins']"] if path.endswith("__init__.py") else ["['extra']"]
    assert r.stdout.split() == want, r.stderr
    w = _world(_seen({p: PLUG[p] for p in ("pkg/__init__.py", "pkg/core.py")}))
    w["exists"].add(path)  # an `ls pkg/plugins` named it
    dst = _regime(tmp_path, PLUG, w)
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout.split() != want, r.stdout
    # on the frozen harness an init stub logged nothing; a stub module, and since then an init stub,
    # logged "stub myplug" (or "stub <run_path>"), which the owner's answer below dropped
    assert f"stub {path}" in _stubs(hits), hits
    reqs = requests_from_run(_main(hits), [], str(dst))
    assert ("module_file", path) in reqs, reqs
    oracle = Oracle(str(real), set(PLUG))
    gone = oracle.absent_names(reqs)
    left, _ = drop_answered(_main(hits), [], gone)
    counts = {}
    for h in left:
        counts[h.split(" ", 1)[0]] = counts.get(h.split(" ", 1)[0], 0) + 1
    assert blocks_verdict(counts, left), (gone, left)
    # the answer to the request is the file's code: the next round runs it, and logs nothing
    real_lines = {p: t.split("\n")[:-1] for p, t in PLUG.items()}
    disclose(w, oracle, reqs, real_lines, lambda p: False)
    assert path in w["lines"], w["lines"]
    shutil.rmtree(dst)
    dst = _regime(tmp_path, PLUG, w)
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout.split() == want and _main(hits) == [], (r.stderr, hits)


@pytest.mark.parametrize("layout", ["", "src/"])
def test_guard_a_stub_imported_as_its_own_module_is_recorded_by_its_name(tmp_path, py, layout):
    """Imported under its own name (from the root or src/, where the owner's checkout maps it), the
    record names the module, as before: the answer "the repository has no such module" is about it."""
    base = {layout + p: t for p, t in PLUG.items()}
    w = _world(_seen({layout + p: PLUG[p] for p in ("pkg/__init__.py", "pkg/core.py")}))
    w["exists"] |= {layout + "pkg/plugins/__init__.py", layout + "pkg/plugins/extra.py"}
    dst = _regime(tmp_path, base, w)
    script = ("import sys\nsys.path.insert(0, 'src')\nimport pkg.plugins\n"
              "try:\n    import pkg.plugins.extra\nexcept ImportError:\n    print('ImportError')\n")
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout.split() == ["ImportError"], r.stderr
    assert _stubs(hits) == ["stub pkg.plugins", "stub pkg.plugins.extra"], hits
    assert set(requests_from_run(_main(hits), [], str(dst))) == {("module", "pkg.plugins"),
                                                                ("module", "pkg.plugins.extra")}



def test_guard_a_compiled_module_known_only_by_name_is_recorded_by_its_name_with_the_hooks_in_the_root(tmp_path, py):
    """The hooks load a compiled module the reconstruction knows only by name as a stub module, from
    their own code (not a stub's): the record names the module, also where ``ghostrepo build`` writes
    the hooks, inside the reconstruction (``.ghost_site``), not the hooks' file."""
    from ghostrepo.cli import write_site
    from test_fix2_rparse import _ext, _python, installed_world
    ghost = tmp_path / "ghost"
    GhostRepo.from_world(*installed_world(_ext(py))).write(str(ghost))
    site = write_site(str(ghost))
    assert _python(py, ghost, "import pkg\nprint(pkg.impl)", site) == ("pure", ["stub pkg._speed"])

E2E = {
    "pkg/__init__.py": "",
    "pkg/core.py": ("import os\n\nHERE = os.path.dirname(__file__)\nREG = []\n\n\n"
                    "def register(n):\n    REG.append(n)\n\n\n"
                    "def plugins():\n    return sorted(os.listdir(os.path.join(HERE, 'plugins')))\n\n\n"
                    "def ok():\n    return 'a.py' in plugins()\n"),
    "pkg/plugins/__init__.py": "from pkg.core import register\nregister('plugins')\n",
    "pkg/plugins/a.py": "A = 1\n",
    "tests/test_core.py": "import pkg.core\n\n\ndef test_ok():\n    assert pkg.core.ok()\n",
}
LOAD_PLUGINS = (b"    import importlib.util\n"
                b"    s = importlib.util.spec_from_file_location('myplug', os.path.join(HERE, 'plugins', '__init__.py'))\n"
                b"    m = importlib.util.module_from_spec(s)\n    s.loader.exec_module(m)\n"
                b"    return REG == ['plugins']\n")


def test_ghostrepo_disclose_answers_a_stub_run_under_another_name_until_the_verdict_is_the_real_one(tmp_path, py):
    """``ghostrepo footprint``, ``build``, ``grade``, ``disclose``: the footprint's run listed
    ``pkg/plugins`` (whose ``__init__.py`` has statements) and imported none of it; a candidate loads
    the package by path under a name of its own. The rounds of disclosure end in the real verdict
    (before: "the repository has no module myplug", then a silent "fail" where the real one passes)."""
    _needs_pytest(py)
    repo, world, ghost = _footprint_build(tmp_path, py, E2E)
    assert "pkg/plugins/__init__.py" in world["files_exist"] and "pkg/plugins/__init__.py" not in world["lines"]
    patch = _git_patch(tmp_path, E2E, _edit("pkg/core.py", b"    return 'a.py' in plugins()\n", LOAD_PLUGINS),
                       name="cand")  # (the checkout "cand" is left patched)
    real = _real(py, tmp_path / "cand")[0]
    assert real == "pass"
    g = _grade(tmp_path, py, ghost, patch)
    assert g["verdict"] == "abstain" and "stub pkg/plugins/__init__.py" in g["hit_examples"], g
    assert "module_file pkg/plugins/__init__.py" in g["needs"], g
    wpath = tmp_path / "fp.json"
    for rnd in range(4):
        if g["verdict"] != "abstain":
            break
        needs, new, ghost = tmp_path / f"g{rnd}.json", tmp_path / f"w{rnd}.json", tmp_path / f"ghost{rnd}"
        needs.write_text(json.dumps(g))
        p = _gr("disclose", str(repo), str(wpath), "--needs", str(needs), "-o", str(new))
        assert p.returncode == 0, p.stderr
        assert "mod:myplug" not in json.loads(p.stdout)["gone"], p.stdout
        p = _gr("build", str(new), str(ghost), "--verifier-from", str(repo))
        assert p.returncode == 0, p.stderr
        wpath, g = new, _grade(tmp_path, py, ghost, patch)
    assert g["verdict"] == real, g


# --- the regimes of whole files give a Python file a trace showed to be empty whole ------------------------

def test_the_whole_file_regimes_give_a_python_file_a_trace_showed_to_be_empty_whole(tmp_path, py, monkeypatch, fp_task):
    """A trace's window header shows an empty file's length, 0, and no line of it. trace_f0 and
    stitch_all build it empty (``from_world``); trace_f0_files and stitch_files, which give every
    file the trace saw whole, made it an init stub, whose import is logged."""
    meta, trajs = fp_task
    for t in trajs:
        t["lengths"] = dict(t["lengths"], **{"pkg/__init__.py": 0})
    monkeypatch.setenv("GHOST_KEEP", "1")
    work, res = tmp_path / "work", {}
    dyn_run._run(meta, trajs, str(work), res, 1.0, str(tmp_path))
    assert res["stage"] == "done" and res["valid"], res.get("stage")
    for name in ("trace_f0", "trace_f0_files", "stitch_all", "stitch_files"):
        dst = work / ("regime_" + name)
        # on the harness before this change: an init stub in trace_f0_files and stitch_files
        assert res["regimes"][name]["build"]["kinds"].get("init_stub", 0) == 0, (name, res["regimes"][name]["build"])
        assert "pkg/__init__.py" not in (dst / ".ghost_partial").read_text().split(), name
        r, hits = _run(py, tmp_path, dst, "import pkg.core\nprint(pkg.core.X)\n")
        assert r.stdout.split() == ["1"] and _main(hits) == [], (name, r.stderr, hits)
    assert res["regimes"]["trace_f0_files"]["build"]["whole_files"] == 2  # pkg/core.py and pkg/__init__.py
