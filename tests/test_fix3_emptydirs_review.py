"""Regression tests for the review of the change that unmakes a directory a verifier footprint knows
only to exist (``test_fix3_emptydirs.py``). Each test of a finding fails on that change.

False gaps it made, where the real run cannot differ. In a footprint regime the run of the
footprint's own program (the base or gold checkout's) logged ``pathgap`` for a path the real
directory lacks too: an optional file it probed, a file it wrote, a directory it made (a build's
output). The footprint records the paths its run touches that the tree lacked when the run began
(``known_absent``), and nothing at or below one is a gap: what a run finds there, it, the patch or
the test patch made, in the real checkout as in the reconstruction. A directory such a run put on
sys.path logged ``nsinit`` at the next import of anything, where no import searched it: it is a
gap once one does. The whole-file regimes took a directory whose known files are given whole
(copied after the build) for one with nothing known below it.

Holes it left open. A patch that wrote a file into such a directory took it out of the unmade
paths, so finding another of its entries missing, or failing to import one, logged nothing again.
Removing the directory, or renaming another onto it, succeeded silently where the real one, not
empty, fails, and moving it moved nothing. A caught import below one named ``test_*`` (a package
of test helpers, ``pkg/test_support``) logged nothing: names that start so were taken for test
modules, which every reconstruction has whole."""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.ghost import GhostRepo, apply_patch_edits, write_unknown_inits  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402
from test_fix3_integration import PNG, _main, _run, _write  # noqa: E402

PLUGINS = "NAME = 'real'\n\n\ndef load():\n    return 1\n"
REAL = {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n", "plugins/__init__.py": PLUGINS,
        "plugins/extra.py": "X = 1\n", "plugins/data.txt": "d\n", "plugins/logo.png": PNG,
        "docs/index.rst": "T\n=\n"}
TEXT = sorted(p for p in REAL if not p.endswith(".png"))
EMPTY = {"lines": {}, "lengths": {}, "exists": set()}


def _regime(tmp_path, world, real=REAL, whole=(), binary=(), verifier=()):
    """The real tree and a regime built from ``world`` (``dyn_run.write_regime``)."""
    src, dst = tmp_path / "real", tmp_path / "regime"
    _write(src, real)
    g = dyn_run.write_regime(str(dst), str(src), world, set(whole), list(verifier), list(binary))
    return src, dst, g


def _footprint(py, tmp_path, script, real=REAL):
    """Run ``script`` in a copy of the real tree with the verifier footprint's open log, as
    dyn_run's footprint runs do: the run, its records, and what ``access_facts`` learns from them
    (``t.py``, the script, is tracked, as a test file is)."""
    fp = tmp_path / "fp"
    _write(fp, real)
    log = tmp_path / "open.log"
    r, _ = _run(py, tmp_path, fp, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0, r.stderr
    records = TaskEnv.open_records(str(log))
    return r, records, access_facts(records, [p for p in real if not p.endswith(".png")], list(real) + ["t.py"])


# --- a path the footprint's run found missing is no gap ------------------------------------------

BUILD = ("import os\n"
         "from pathlib import Path\n"
         "print(os.path.isdir('plugins'), os.path.isdir('docs'))\n"
         "print(os.path.exists(os.path.join('plugins', 'local.yaml')))\n"   # optional configuration
         "with open(os.path.join('plugins', 'cache.json'), 'w') as fh:\n"   # a file the run writes
         "    fh.write('{}')\n"
         "os.makedirs(os.path.join('docs', '_build', 'html'))\n"           # a build's output
         "os.mkdir(os.path.join('docs', 'out'))\n"
         "Path('docs', 'p').mkdir()\n"
         "print(os.path.lexists(os.path.join('docs', '_static')),\n"
         "      os.access(os.path.join('docs', 'conf.py'), os.R_OK))\n"
         "print('ok')\n")


def test_what_the_footprint_run_found_missing_is_no_gap_in_its_own_run(tmp_path, py):
    _, records, facts = _footprint(py, tmp_path, BUILD)
    assert facts["dirs_exist"] >= {"plugins", "docs"}
    world = dict(EMPTY, **{k: facts.get(k, set()) for k in dyn_run.TREE_FACTS})
    real, dst, g = _regime(tmp_path, world)
    assert {"plugins", "docs"} <= g.unmade
    r0, _ = _run(py, tmp_path, real, BUILD)
    r, hits = _run(py, tmp_path, dst, BUILD)
    assert r.stdout == r0.stdout == "True True\nFalse\nFalse False\nok\n", (r0.stderr, r.stderr)
    assert _main(hits) == [], hits  # it logged pathgap plugins and pathgap docs
    assert {"U docs/_build", "U docs/out", "U docs/p", "U docs/_static", "U docs/conf.py",
            "plugins/cache.json", "S plugins/local.yaml"} <= set(records), records
    assert facts["known_absent"] == {"plugins/local.yaml", "plugins/cache.json", "docs/_build", "docs/out",
                                     "docs/p", "docs/_static", "docs/conf.py"}, facts["known_absent"]
    assert "plugins/local.yaml" in (dst / ".ghost_known_absent").read_text().split()
    # what the real directories hold that the footprint never touched is still a gap
    probe = ("import os\nprint(os.path.exists(os.path.join('plugins', 'data.txt')),\n"
             "      os.path.exists(os.path.join('docs', '_build', 'x')))\n")
    r0, _ = _run(py, tmp_path, real, probe)
    r, hits = _run(py, tmp_path, dst, probe)
    assert (r0.stdout, r.stdout) == ("True False\n", "False False\n"), (r0.stderr, r.stderr)
    assert _main(hits) == ["pathgap plugins"], hits


def test_known_absent_is_what_the_tree_lacked_when_the_run_began():
    records = ["D .", "U .", "S docs", "S docs/_build", "U docs/_build", "U docs/_build/html", "plugins/cache.json",
               "S pkg/__init__.py", "S pkg/missing.py", "U pkg/core.py/x", "S pkg.egg-info/PKG-INFO",
               "S build/lib/pkg/new.py", "U gen", "S gen/a.txt", "pkg/__pycache__/core.cpython-39.pyc"]
    tracked = ["pkg/__init__.py", "pkg/core.py", "docs/index.rst", "plugins/__init__.py"]
    present = ["pkg.egg-info", "pkg.egg-info/PKG-INFO", "build/lib/pkg/x.py", "build", "build/lib", "build/lib/pkg"]
    facts = access_facts(records, tracked, tracked, present)
    # not the root nor a tracked directory, nor what the install wrote, nor through a file, nor a
    # bytecode cache; the topmost only (what is below one is missing too); below a directory the
    # install wrote, what it did not write
    assert facts["known_absent"] == {"docs/_build", "plugins/cache.json", "pkg/missing.py", "gen",
                                     "build/lib/pkg/new.py"}, facts["known_absent"]
    assert facts["complete_dirs"] == {"."} and facts["dirs_exist"] == {"docs", "pkg", "plugins"}  # as before
    assert facts["files_exist"] == {"pkg/__init__.py"}
    # a union of footprints holds both runs' facts
    assert "known_absent" in dyn_run.TREE_FACTS
    u = dyn_run.union_worlds([dict(EMPTY, withheld={}, known_absent={"a"}), dict(EMPTY, known_absent={"b"})])
    assert u["known_absent"] == {"a", "b"}
    # nothing the world shows may be at or below one (a trace's own run made it), nor through a file
    g = GhostRepo.from_world({"gen/out.py": {1: "X = 1"}, "pkg/core.py": {1: "def f():", 2: "    return 1"}},
                             {"gen/out.py": 1, "pkg/core.py": 2}, set(), dirs_exist={"docs"},
                             known_absent={"gen", "docs/_build", "docs/_build/html", "pkg/core.py/x", ".", "../up"})
    assert g.known_absent == {"docs/_build"}, g.known_absent


CLI_TEST = ("import os\n\n\n"
            "def test_t():\n"
            "    os.remove(os.path.join('calc', 'data.txt'))\n"
            "    assert not os.path.exists(os.path.join('calc', 'data.txt'))\n"
            "    assert not os.path.exists(os.path.join('calc', 'missing.txt'))\n"
            "    assert not os.path.exists(os.path.join('tools', 'venv', 'lib', 'y.py'))\n")


def test_the_cli_footprint_knows_missing_only_what_the_tree_lacked_before_its_run(tmp_path, py):
    """``ghostrepo footprint`` runs the tests in the owner's checkout, which they may change: a file
    the run removed is not known to be missing, nor anything below a directory its walk skips."""
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("no pytest for " + py)
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, {"calc/__init__.py": "", "calc/data.txt": "d\n", "tools/venv/lib/x.py": "",
                  "tests/test_t.py": CLI_TEST})
    p = subprocess.run([sys.executable, "-m", "ghostrepo", "footprint", str(repo), "-o", str(world),
                        "--python", py, "--", "-q", "tests"], env=dict(os.environ, PYTHONPATH=ROOT),
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    absent = json.loads(world.read_text())["known_absent"]
    assert "calc/missing.txt" in absent and "tests/conftest.py" in absent  # (pytest looks for one)
    assert "calc/data.txt" not in absent and not [x for x in absent if x.startswith("tools/venv")], absent


def test_a_directory_whose_init_is_known_absent_is_no_package_whose_init_is_unknown(tmp_path):
    g = GhostRepo.from_world({}, {}, set(), dirs_exist={"docs", "plugins"}, known_absent={"docs/__init__.py"})
    assert g.unmade == {"docs", "plugins"}
    g.write(str(tmp_path))
    assert write_unknown_inits(str(tmp_path)) == ["plugins"]
    # nor is one a patch writes a module into
    patch = ("diff --git a/docs/conf.py b/docs/conf.py\nnew file mode 100644\nindex 0000000..1111111\n"
             "--- /dev/null\n+++ b/docs/conf.py\n@@ -0,0 +1 @@\n+X = 1\n")
    apply_patch_edits(str(tmp_path), patch)
    assert (tmp_path / ".ghost_nsdirs").read_text().split() == ["plugins"]


FOOTPRINT = r'''
import json, os, shutil
out = {}
def probe(name, fn):
    try:
        out[name] = repr(fn())
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__
probe("supports", lambda: (os.lstat in os.supports_dir_fd, os.lstat in os.supports_follow_symlinks,
                           os.access in os.supports_dir_fd, os.access in os.supports_effective_ids,
                           os.access in os.supports_follow_symlinks))
class Cache:
    lstat, access = os.lstat, os.access  # builtins do not bind as methods
probe("in a class body", lambda: (Cache().lstat("pkg/core.py").st_size, Cache().access("pkg/core.py", os.R_OK)))
probe("lstat", lambda: os.lstat("nope.cfg"))
probe("access", lambda: os.access("nope.ini", os.R_OK))
probe("mkdir", lambda: os.mkdir("made"))
probe("rename", lambda: os.rename("made", "moved"))
probe("rmtree", lambda: shutil.rmtree("moved"))
print(json.dumps(out))
'''


def test_the_footprint_records_what_the_run_touched_and_changes_nothing_it_does(tmp_path, py):
    bare = tmp_path / "bare"
    _write(bare, REAL)
    r0, _ = _run(py, tmp_path, bare, FOOTPRINT)
    r, records, facts = _footprint(py, tmp_path, FOOTPRINT)
    assert r0.returncode == 0 and r.stdout == r0.stdout, (r0.stdout, r0.stderr, r.stdout, r.stderr)
    assert "EXC" not in r0.stdout.split('"in a class body"')[1].split(",")[0], r0.stdout
    assert {"U nope.cfg", "U nope.ini", "U made", "U moved"} <= set(records), records
    assert facts["known_absent"] == {"nope.cfg", "nope.ini", "made", "moved"}, facts["known_absent"]


# --- a directory put on sys.path is a gap once an import searches it -------------------------------

APPEND = "import os, sys\nsys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))\n"
SYS_PATH = {"pkg/__init__.py": APPEND, "scripts/tool.py": "X = 1\n"}


@pytest.mark.parametrize("script, real_out, ghost_out, main", [
    # stdlib modules come from entries before it: it is never searched
    ("import pkg\nimport colorsys, wave\nprint('ok')\n", "ok", "ok", []),
    # a module it holds, which the reconstruction lacks: searched, and missing there
    ("import pkg\ntry:\n    import tool\n    print('imported')\nexcept ImportError:\n    print('ImportError')\n",
     "imported", "ImportError", ["nsinit scripts"]),
    # a module no entry holds: every entry was searched
    ("import pkg\ntry:\n    import no_such_module_x\nexcept ImportError:\n    print('ImportError')\n",
     "ImportError", "ImportError", ["nsinit scripts"]),
], ids=["not searched", "found there in the real tree", "found nowhere"])
def test_a_directory_on_sys_path_is_a_gap_once_an_import_searches_it(tmp_path, py, script, real_out, ghost_out, main):
    lines = {"pkg/__init__.py": {i + 1: t for i, t in enumerate(APPEND.splitlines())}}
    world = {"lines": lines, "lengths": {"pkg/__init__.py": 2}, "exists": {"pkg/__init__.py"},
             "dirs_exist": {"pkg", "scripts"}}
    real, dst, g = _regime(tmp_path, world, real=SYS_PATH)
    assert "scripts" in g.unmade and "scripts" in (dst / ".ghost_nsdirs").read_text().split()
    r0, _ = _run(py, tmp_path, real, script)
    r, hits = _run(py, tmp_path, dst, script)
    assert (r0.stdout.split(), r.stdout.split()) == ([real_out], [ghost_out]), (r0.stderr, r.stderr)
    assert _main(hits) == main, hits


# --- the whole-file regimes: a directory with a file given whole below it --------------------------

THEMES = {"pkg/__init__.py": "import os\nHERE = os.path.dirname(__file__)\n"
                             "def theme():\n    d = os.path.join(HERE, 'themes', 'basic')\n"
                             "    with open(os.path.join(d, 'theme.yml')) as fh:\n        t = fh.read()\n"
                             "    return t.strip(), os.path.exists(os.path.join(d, 'custom.css'))\n",
          "pkg/themes/basic/theme.yml": "name: basic\n", "pkg/themes/basic/base.html": "<html/>\n",
          "pkg/themes/other/theme.yml": "name: other\n"}


def test_a_directory_whose_known_files_are_given_whole_is_not_unmade(tmp_path, py):
    # fp_*_files: no lines, the footprint's files whole (copied after the build), its tree facts
    # (what its run probed and found missing too: a probe of it is no gap, test_fix12r2_probes)
    whole = {"pkg/__init__.py", "pkg/themes/basic/theme.yml"}
    world = dict(EMPTY, dirs_exist={"pkg", "pkg/themes", "pkg/themes/basic", "pkg/themes/other"},
                 known_absent={"pkg/themes/basic/custom.css"})
    real, dst, g = _regime(tmp_path, world, real=THEMES, whole=whole)
    # as the same knowledge in lines makes it; one with nothing known below it is still unmade
    assert g.unmade == {"pkg/themes/other"}, g.unmade
    lines = {p: {i + 1: t for i, t in enumerate(THEMES[p].splitlines())} for p in whole}
    g2 = GhostRepo.from_world(lines, {p: len(d) for p, d in lines.items()}, set(), dirs_exist=world["dirs_exist"])
    assert g2.unmade == g.unmade
    script = "import os, sys\nsys.path.insert(0, os.getcwd())\nimport pkg\nprint(pkg.theme())\n"
    r0, _ = _run(py, tmp_path, real, script)
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout == r0.stdout == "('name: basic', False)\n", (r0.stderr, r.stderr)
    assert _main(hits) == [], hits  # it logged pathgap pkg


# --- a patch that writes into a directory whose entries are unknown --------------------------------

CAUGHT = ("import os, sys\n"
          "sys.path.insert(0, os.getcwd())\n"
          "for name in sys.argv[1:]:\n"
          "    try:\n"
          "        __import__(name)\n"
          "        print(name, 'imported')\n"
          "    except ImportError:\n"
          "        print(name, 'ImportError')\n")


def test_a_patch_that_writes_into_a_directory_whose_entries_are_unknown_leaves_them_unknown(tmp_path, py):
    real, dst, g = _regime(tmp_path, dict(EMPTY, dirs_exist={"plugins"}))
    assert "plugins" in g.unmade
    patch = ("diff --git a/plugins/new.py b/plugins/new.py\nnew file mode 100644\nindex 0000000..1111111\n"
             "--- /dev/null\n+++ b/plugins/new.py\n@@ -0,0 +1 @@\n+Y = 2\n")
    apply_patch_edits(str(dst), patch)
    assert "plugins" in (dst / ".ghost_unmade").read_text().split()
    assert "plugins" in (dst / ".ghost_nsdirs").read_text().split()
    r, hits = _run(py, tmp_path, dst, CAUGHT, "plugins.new")
    assert r.stdout.split() == ["plugins.new", "imported"], r.stderr
    # what the patch wrote is there; the package's __init__.py, which its import runs, is unknown
    assert _main(hits) == ["nsinit plugins"], hits
    r, hits = _run(py, tmp_path, dst, CAUGHT, "plugins.extra")
    assert r.stdout.split() == ["plugins.extra", "ImportError"], r.stderr
    assert _main(hits) == ["nsinit plugins", "pathgap plugins"], hits
    r, hits = _run(py, tmp_path, dst, "import os\nprint(os.path.exists(os.path.join('plugins', 'data.txt')))\n")
    assert r.stdout.split() == ["False"], r.stderr
    assert _main(hits) == ["pathgap plugins"], hits


# --- removing, replacing or moving such a directory ------------------------------------------------

TRY = ("import os, shutil\n"
       "try:\n"
       "    {}\n"
       "    print('done')\n"
       "except OSError as ex:\n"
       "    print(type(ex).__name__)\n")


@pytest.mark.parametrize("op, real_out, ghost_out, main", [
    ("os.rmdir('plugins')", "OSError", "done", ["pathgap plugins"]),
    ("os.removedirs('plugins')", "OSError", "done", ["pathgap plugins"]),
    # (making other, and renaming a directory onto moved, which the real repository may hold, are
    # data gaps too since test_fix12r2c_holes)
    ("os.mkdir('other'); os.rename('other', 'plugins')", "OSError", "done", ["datagap other", "pathgap plugins"]),
    # what it held moves with it: below the new name nothing is unknown any more, but a probe
    # there finds missing what the real directory may hold (a data gap: test_fix12r2_probes_review)
    ("os.rename('plugins', 'moved'); print(os.path.exists(os.path.join('moved', '__init__.py')))",
     "True", "False", ["datagap moved", "datagap moved/__init__.py", "pathgap plugins"]),
    # rmtree removes what it holds first, in the real tree too
    ("shutil.rmtree('plugins')", "done", "done", []),
], ids=["rmdir", "removedirs", "rename onto it", "rename it", "rmtree"])
def test_removing_or_replacing_a_directory_whose_entries_are_unknown_is_a_gap(tmp_path, py, op, real_out, ghost_out, main):
    real, dst, g = _regime(tmp_path, dict(EMPTY, dirs_exist={"plugins"}))
    assert "plugins" in g.unmade
    script = TRY.format(op)
    r0, _ = _run(py, tmp_path, real, script)
    r, hits = _run(py, tmp_path, dst, script)
    assert r0.stdout.split()[0] == real_out and r.stdout.split()[0] == ghost_out, (r0.stdout, r0.stderr, r.stdout, r.stderr)
    assert _main(hits) == main, hits


# --- a caught import below a directory named test_* -----------------------------------------------

def test_a_caught_import_below_a_test_named_package_whose_entries_are_unknown_is_a_gap(tmp_path, py):
    tests = ["pkg/test_support/tests/__init__.py", "pkg/test_support/tests/test_a.py"]
    real_files = {"pkg/__init__.py": "", "pkg/test_support/__init__.py": "", "pkg/test_support/helpers.py": "X = 1\n",
                  "pkg/test_support/test_pkg/__init__.py": "", **{p: "" for p in tests}}
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/__init__.py"},
             "dirs_exist": {"pkg", "pkg/test_support"}}
    real, dst, g = _regime(tmp_path, world, real=real_files, verifier=tests)
    assert "pkg/test_support" in g.unmade
    # a module below it, and one named as a test module is that is not one (a package)
    for name in ("pkg.test_support.helpers", "pkg.test_support.test_pkg"):
        r0, _ = _run(py, tmp_path, real, CAUGHT, name)
        r, hits = _run(py, tmp_path, dst, CAUGHT, name)
        assert (r0.stdout.split()[1], r.stdout.split()[1]) == ("imported", "ImportError"), (r0.stderr, r.stderr)
        # (and importing the package, whose __init__.py is unknown, is logged)
        assert _main(hits) == ["nsinit pkg/test_support", "pathgap pkg/test_support"], (name, hits)
    # every file a module below a test directory could be is a verifier file, which every
    # reconstruction has whole: missing there is missing
    r0, _ = _run(py, tmp_path, real, CAUGHT, "pkg.test_support.tests.gone")
    r, hits = _run(py, tmp_path, dst, CAUGHT, "pkg.test_support.tests.gone")
    assert (r0.stdout.split()[1], r.stdout.split()[1]) == ("ImportError", "ImportError"), (r0.stderr, r.stderr)
    assert _main(hits) == ["nsinit pkg/test_support"], hits  # (only the import of the package above it)
