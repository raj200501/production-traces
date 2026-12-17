"""Regression tests for what the review of the namespace-package fix (1710e1a) found.

That fix made the lines of setuptools' ``*-nspkg.pth`` files name the tree a run runs in, and run
only where the tree has the directory a line puts into a ``__path__``. A reconstruction may lack
that directory (one a listing showed and the trace never entered) where another installed
distribution shares the namespace package. Its line then made the package from site-packages,
before or after the project's line was skipped, so a failed import below the package reached the
hooks with no path in the tree: only ``nomodule`` (any tier), and an import the program catches
changed what it did with nothing at the main tier. The frozen harness logged ``leak`` there. Where
the project's line made the package itself (it sorts first), from a directory whose
``__init__.py`` the reconstruction does not know, the package was a plain namespace package, made
at startup before the hooks: asking it for its file logged nothing, where the real one, the regular
package of that ``__init__.py``, has one. A rewritten line of another form that failed in a
reconstruction only made site.py skip the file's later lines, with nothing logged. And the command
the LLM-fill agents run their tests with set no GHOST_ROOT, so the rewritten lines gave their
worlds no namespace portions.

The reconstructions are built with ``dyn_run.write_regime`` from the real checkout, with a
dependency's portion of the namespace packages in site-packages, as a task's install leaves them;
every run is in a copy (``work/run``), as ``dyn_run`` runs them."""

import glob
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
import llmfill_prepare  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, TaskEnv  # noqa: E402
from test_fix12_nspkg import (NODE, PKG_RESOURCES_INIT, SITEDIR, _write, install, nspkg_lines,  # noqa: E402,F401
                              site_packages, task_env)

# a module of a namespace package the project shares with a dependency, which the program imports
# under a caught ImportError (an optional feature, a guarded import a patch adds)
GUARDED = ("try:\n    from ghostns.extra import helper\n    VALUE = helper.VALUE\n"
           "except ImportError:\n    VALUE = 'fallback'\n")


def project(env: TaskEnv, files: dict, pkgs, dep_pkgs, dep_first: bool, dep_files: dict) -> None:
    """The real checkout (``files``), the project's editable namespace lines for ``pkgs`` rooted at
    it, and a dependency's wheel lines for ``dep_pkgs`` and its portion (``dep_files``) in
    site-packages, in a file that sorts before the project's or after it; then the scrub."""
    _write(env.tree, files)
    sp = site_packages(env)
    dep = ("ghostns_base" if dep_first else "zz_ghostns_base") + "-1.0-py3.9-nspkg.pth"
    _write(sp, {"ghostns_proj-1.0-nspkg.pth": nspkg_lines("current", repr(os.path.realpath(env.tree)), pkgs),
                dep: nspkg_lines("older", SITEDIR, dep_pkgs), **dep_files})
    env.scrub_editable()


def run_in(env: TaskEnv, src: str, test: str) -> dict:
    """``test`` (a file's one test, ``test_it``) run in a copy of ``src``, as dyn_run runs it."""
    run = os.path.join(env.work, "run")
    shutil.rmtree(run, ignore_errors=True)
    shutil.copytree(src, run)
    node = test + "::test_it"
    r = env.run_tests(run, [test], {node})
    r["main"] = {k: v for k, v in r["hits"].items() if k in SIGNAL_MAIN}
    r["outcome"] = r["status"].get(node)
    return r


def regime(env: TaskEnv, exists, whole) -> str:
    """A reconstruction of the checkout that knows the paths ``exists`` only by name and has the
    files ``whole`` and the tests whole (``dyn_run.write_regime``)."""
    dst = os.path.join(env.work, "regime")
    tests = [os.path.relpath(p, env.tree) for p in glob.glob(os.path.join(env.tree, "tests", "*.py"))]
    dyn_run.write_regime(dst, env.tree, {"lines": {}, "lengths": {}, "exists": set(exists)}, set(whole), tests, [])
    return dst


@pytest.mark.parametrize("known", [True, False], ids=["known by name", "unknown"])
@pytest.mark.parametrize("dep_first", [True, False], ids=["dependency's line first", "project's line first"])
def test_a_caught_import_below_a_namespace_directory_the_reconstruction_lacks_is_a_gap(task_env, dep_first, known):
    """The reconstruction lacks ghostns/extra, and the dependency holds another portion of
    ghostns.extra: whichever line makes the package, its ``__path__`` names the tree's directory,
    so the caught import below it reaches the hooks with a path in the tree. The directory is known
    to exist, from the world (a listing showed it: ``.ghost_unmade``) or else from the project's
    namespace line, which the install wrote from it: the import logs ``pathgap`` (soundness A2)."""
    env = task_env
    project(env, {"ghostns/__init__.py": PKG_RESOURCES_INIT, "ghostns/sub/__init__.py": PKG_RESOURCES_INIT,
                  "ghostns/extra/__init__.py": PKG_RESOURCES_INIT, "ghostns/extra/helper.py": "VALUE = 'real'\n",
                  "ghostns/sub/proj/__init__.py": GUARDED,
                  "tests/test_ns.py": "import ghostns.sub.proj\n\n\ndef test_it():\n"
                                      "    assert ghostns.sub.proj.VALUE == 'real'\n"},
            ("ghostns", "ghostns.extra", "ghostns.sub"), ("ghostns", "ghostns.extra"), dep_first,
            {"ghostns/extra/other.py": "X = 1\n"})
    r = run_in(env, env.tree, "tests/test_ns.py")
    assert (r["outcome"], r["main"]) == ("PASSED", {}), (r["hit_lines"], r["tail"][-1500:])
    dst = regime(env, {"ghostns/extra"} if known else set(), {"ghostns/__init__.py", "ghostns/sub/__init__.py",
                                                              "ghostns/sub/proj/__init__.py"})
    assert not os.path.exists(os.path.join(dst, "ghostns", "extra"))
    r = run_in(env, dst, "tests/test_ns.py")
    assert r["outcome"] == "FAILED", r["tail"][-1500:]  # the fallback: what the grader must not vouch for
    assert "pathgap ghostns/extra" in r["hit_lines"], r["hit_lines"]
    assert "leak" not in r["hits"] and "Error processing line" not in r["tail"], (r["hit_lines"], r["tail"][-1500:])


def test_a_namespace_package_the_projects_line_makes_over_a_missing_directory_is_the_stand_in(task_env):
    """The project's line sorts first and makes ghostns.extra: in the real checkout the regular
    package of its ``__init__.py``, which has a file. In a reconstruction that lacks the directory
    it makes a namespace package over it (the dependency's line, later, adds its portion), and
    asking that for its file is logged as for any package whose ``__init__.py`` is unknown."""
    env = task_env
    project(env, {"ghostns/__init__.py": PKG_RESOURCES_INIT, "ghostns/extra/__init__.py": PKG_RESOURCES_INIT,
                  "ghostns/extra/helper.py": "VALUE = 'real'\n", "ghostns/sub/__init__.py": PKG_RESOURCES_INIT,
                  "ghostns/sub/proj/__init__.py": "VALUE = 'real'\n",
                  "tests/test_file.py": "import os\nimport ghostns.extra.other\n\n\ndef test_it():\n"
                                        "    assert os.path.basename(ghostns.extra.__file__) == '__init__.py'\n"},
            ("ghostns", "ghostns.extra", "ghostns.sub"), ("ghostns", "ghostns.extra"), False,
            {"ghostns/extra/other.py": "X = 1\n"})
    r = run_in(env, env.tree, "tests/test_file.py")
    assert (r["outcome"], r["main"]) == ("PASSED", {}), (r["hit_lines"], r["tail"][-1500:])
    r = run_in(env, regime(env, {"ghostns/extra"}, {"ghostns/__init__.py", "ghostns/sub/__init__.py"}),
               "tests/test_file.py")
    assert "nsinit ghostns/extra" in r["hit_lines"], (r["hit_lines"], r["tail"][-1500:])


def test_a_namespace_package_the_projects_line_makes_without_its_init_is_the_stand_in(task_env):
    """The reconstruction does not know ghostns/sub/__init__.py (``.ghost_nsdirs``), and the
    project's line makes ghostns.sub from the tree: asking it for its file logs ``nsinit``, as for
    the stand-in an import makes. ghostns, which the dependency's line made from site-packages in
    the real run too (a namespace package with no file there either), is left as it is."""
    env = task_env
    project(env, {"ghostns/__init__.py": PKG_RESOURCES_INIT, "ghostns/sub/__init__.py": PKG_RESOURCES_INIT,
                  "ghostns/sub/proj/__init__.py": "VALUE = 'real'\n",
                  "tests/test_file.py": "import os\nimport ghostns.sub.proj\n\n\ndef test_it():\n"
                                        "    assert os.path.basename(getattr(ghostns.sub, '__file__', None) or '')"
                                        " == '__init__.py'\n",
                  "tests/test_top.py": "import ghostns.sub.proj\nfrom ghostns import core\n\n\ndef test_it():\n"
                                       "    assert ghostns.sub.proj.VALUE == 'real' and core.CORE == 'dependency'\n"
                                       "    assert getattr(ghostns, '__file__', None) is None\n"},
            ("ghostns", "ghostns.sub"), ("ghostns",), True, {"ghostns/core.py": "CORE = 'dependency'\n"})
    for test in ("tests/test_file.py", "tests/test_top.py"):
        r = run_in(env, env.tree, test)
        assert (r["outcome"], r["main"]) == ("PASSED", {}), (test, r["hit_lines"], r["tail"][-1500:])
    dst = regime(env, set(), {"ghostns/sub/proj/__init__.py"})
    assert sorted(open(os.path.join(dst, ".ghost_nsdirs")).read().split()) == ["ghostns", "ghostns/sub"]
    r = run_in(env, dst, "tests/test_file.py")
    assert "nsinit ghostns/sub" in r["hit_lines"], (r["hit_lines"], r["tail"][-1500:])
    r = run_in(env, dst, "tests/test_top.py")
    assert (r["outcome"], r["main"]) == ("PASSED", {}), (r["hit_lines"], r["tail"][-1500:])


def test_a_rewritten_line_that_fails_in_a_reconstruction_logs_hookfail(task_env):
    """A line of another form that names the checkout, rewritten, can fail where the tree lacks
    what it names; site.py then reports it and skips the file's later lines, and the hooks load
    all the same. The line logs its failure (``hookfail``); in the real checkout's copy it does
    not fail."""
    env = task_env
    _write(env.tree, {"plugins/a.py": "", "tests/test_plugins.py": "import os\n\n\ndef test_it():\n"
                                                                    "    assert os.environ.get('PLUGINS') == 'a.py'\n"})
    plugins = os.path.join(os.path.realpath(env.tree), "plugins")
    _write(site_packages(env), {"zz_plugins.pth": "import os;os.environ.setdefault('PLUGINS', ','.join("
                                                  f"sorted(os.listdir({plugins!r}))))\n"})
    env.scrub_editable()
    assert plugins not in open(os.path.join(site_packages(env), "zz_plugins.pth")).read()
    r = run_in(env, env.tree, "tests/test_plugins.py")
    assert (r["outcome"], r["main"]) == ("PASSED", {}), (r["hit_lines"], r["tail"][-1500:])
    copy = os.path.join(env.work, "lacking")
    shutil.copytree(env.tree, copy)
    shutil.rmtree(os.path.join(copy, "plugins"))
    r = run_in(env, copy, "tests/test_plugins.py")
    assert "hookfail pth zz_plugins.pth FileNotFoundError" in r["hit_lines"], (r["hit_lines"], r["tail"][-1500:])
    assert "Error processing line 1" in r["tail"], r["tail"][-1500:]  # site.py's handling is unchanged


def test_the_fill_agents_command_gives_their_world_the_namespace_portions(task_env):
    """As llmfill_prepare leaves a task: the project installed (its namespace lines rewritten), the
    real checkout deleted, the world in its place. The agent's own test command finds the world's
    modules of the namespace package, which the dependency's line made from site-packages."""
    env = task_env
    install(env, "current")
    env.scrub_editable()
    world = os.path.join(env.work, "world")
    shutil.copytree(env.tree, world)
    shutil.rmtree(env.tree)
    cmd = llmfill_prepare.agent_command(world, env.work, env.py, [], ["tests/test_ns.py"])
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "GHOST_"))}
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=clean)
    assert p.returncode == 0 and "1 passed" in p.stdout, (cmd, p.stdout[-2000:], p.stderr[-2000:])
    assert "Error processing line" not in p.stderr, p.stderr[-2000:]
