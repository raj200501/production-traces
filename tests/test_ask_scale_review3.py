"""Regression tests for the third review of disclosure on demand at scale (the frozen commit
f2310ba). Each test names the finding it covers and is built from the reviewer's reproduction. Each
fails on the code and text of f2310ba and passes after the fix, but for the tests that pin a hole
that dyn_run.py's grader leaves open (no harness change; docs/soundness.md, Known holes), which pass
on both. A case that runs a reconstruction runs it on this Python and on CPython 3.9, the task
environments' version (skipped, with the reason, where there is none).

* F1: a module a trace or a listing named below a name the builder takes for the checkout's own
  state (``venv``), below an import root other than the checkout's root and ``src``: its caught
  import failed in the reconstruction alone with nothing logged, and the run got a verdict.
* F2: the runner counts every record of a run (``hits``) and keeps the first 5,000 distinct
  (``hit_lines``): a stub import or a failed import logged after 5,000 others went unseen.
* F3: the repository's top-level names were the manifest's and ``src``'s, not those below the
  environment's import roots, so a missing module below one was taken for a third-party one.
* F4: a finder called directly (``PathFinder.find_spec``, ``FileFinder.find_spec``,
  ``imp.find_module``) logs nothing when it finds nothing.
* F5: the owner took the deepest import root first, and answered a namespace package with one of
  its portions.
* F6: a top-level package below another import root, known only by name, failed to import with
  nothing logged.
* F7: a run was counted as stalled by a directory its patch emptied where the reconstruction did not
  have that directory whole and no answer had listed it.
* M1 to M8: the Tasks program's renames, the freeze check, the confirmation of base and gold, the
  packages, a stopped base or gold, ``.gitignore``, the frozen commit's name and the recount.

Two verifiers then checked these fixes. Their findings, each with a test below named for it, fail on
the code and text the fixes above left and pass after (but for the tests of dyn_run.py's grader):

* V3-C1: the runner reads at most 50 missing names, by kind, and stops before "No module named"
  once it holds 50: a missing module reported after 50 NameErrors went unread, and the run got a
  verdict (``ask.names_capped``; ``ghostrepo grade`` reads every name).
* V3-C7: ``from M import N`` of a submodule the reconstruction lacks reports a missing name; the
  owner said the name is gone, or a definition of N elsewhere in the tree was taken for an answer,
  and the run got a verdict (``ask.submodules_missing``; ``drop_answered`` matches each kind).
* V3-C4: a path through a directory whose name has a dot was taken for none a run can import, so
  a module known there and not built was not asked for (``ask.importable_path``).
* V3-M1, V3-N1, M3-rule-not-dyn_run, reruns-not-counted, tasks-stop-windows, sha256-forms,
  interrupted-docstring, emptied-unlisted-gold, gitignore-partials, opening-rule-without-run,
  step2-list-incomplete: the answers before the runs, a function no flow calls, dyn_run.py's
  confirmation rule, the reruns' reader, the Tasks program's stop windows, the freeze check's
  forms, and texts.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze_dyn  # noqa: E402
import ask_run  # noqa: E402
from _pythons import find_python39  # noqa: E402
from dyn_run import install_outputs, is_verifier, write_regime  # noqa: E402
from ghostrepo import ask  # noqa: E402
from ghostrepo.ask import Oracle, blocks_verdict, disclose, emptied_dir_stall  # noqa: E402
from ghostrepo.ghost import SITECUSTOMIZE, apply_patch_edits  # noqa: E402
from ghostrepo.runner import (SIGNAL_MAIN, RepoTops, importable_tops, lost_records, missing_names,  # noqa: E402
                              module_tops, python_text, unresolved)

from test_ask_scale_review import _flat, _lay_out, _program, _text  # noqa: E402

PY39, NO_PY39 = find_python39()
TESTS = {"tests/test_x.py": "def test_x():\n    pass\n"}


@pytest.fixture(params=[pytest.param(sys.executable, id="python"),
                        pytest.param(PY39, id="python3.9", marks=[] if PY39 else [pytest.mark.skip(reason=NO_PY39)])])
def py(request):
    """This Python, and the bare CPython 3.9 the task environments run (no pytest is needed: the
    cases run a script)."""
    return request.param


def _write(base, files):
    for p, text in files.items():
        full = Path(base) / p
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)


def _checkout(base, files, roots=("", "src")):
    """A real checkout of ``files``, the owner (``Oracle`` with the run's import roots) and the
    lines of its text files outside the verifier."""
    _write(base, files)
    manifest = sorted(files)
    W = [p for p in manifest if not is_verifier(p)]
    V = [p for p in manifest if is_verifier(p)]
    lines = {p: (Path(base) / p).read_text().split("\n")[:-1] for p in W}
    return Oracle(str(base), W, roots=list(roots)), lines, V


def _run(tmp_path, tree, code, tag, py=sys.executable, roots=(), ghost=True, site=None):
    """``code`` run in ``tree`` from a script outside it, as a test file is run: the tree, its
    ``src`` and each import root on the path, with the hooks (``ghost``, from ``site``) or without
    them. Returns what it printed (and the last line of an uncaught exception), every record in the
    order logged, and the whole output."""
    tree, scratch = Path(tree), Path(tmp_path) / "scripts"
    scratch.mkdir(exist_ok=True)
    if site is None:
        site = scratch / "site"
        site.mkdir(exist_ok=True)
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    log = scratch / f"hits_{tag}.log"
    if log.exists():
        log.unlink()
    paths = [str(tree)] + ([str(tree / "src")] if (tree / "src").is_dir() else [])
    paths += [str(tree / r) for r in roots if str(tree / r) not in paths]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_", "VIRTUAL_ENV"))}
    if ghost:
        env.update(GHOST_ROOT=str(tree), GHOST_HIT_LOG=str(log))
        paths.insert(0, str(site))
    env.update(PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0")
    script = scratch / f"{tag}_t.py"
    script.write_text(code)
    r = subprocess.run([py, str(script)], cwd=str(tree), env=env, capture_output=True, text=True, timeout=120)
    out = r.stdout.strip()
    if r.returncode:
        out += ("\n" if out else "") + "EXC " + r.stderr.strip().split("\n")[-1]
    hits = [h for h in log.read_text().split("\n") if h] if ghost and log.exists() else []
    return out, hits, r.stdout + r.stderr


def _counted(hits, output):
    """A run's records as runner.TaskEnv._run_tests counts them: every record in the counts, the
    first 5,000 distinct kept."""
    kinds = {h.split(" ", 1)[0] for h in hits}
    counts, kept = {}, {}
    for ln in hits + [k + " " + what for k, what in lost_records(output, kinds)]:
        kind = ln.split(" ", 1)[0]
        counts[kind] = counts.get(kind, 0) + 1
        if len(kept) < 5000:
            kept.setdefault(ln.strip(), None)
    return counts, list(kept)


# --- ask_run's rounds with the real hooks ---------------------------------------------------------


def _hooks_task(tmp_path, monkeypatch, py, tracked, world, code, roots=()):
    """test_fix2_artifacts' task with ``tracked`` added to its repository, whose test runs run
    ``code`` as a test file would (the hooks in a reconstruction, none in the real checkout; the
    tree, ``src`` and the environment's import roots ``roots`` on the path), a test passing iff the
    tree holds the gold patch's line and ``code`` printed ``import ok``; each run's records counted
    as the runner counts them. The trajectories' worlds are ``world``; ask_run grades from the two
    starts that hold them (``trace_f0``, ``stitch_all``: ``empty`` knows no module, and a caught
    import of a module the world does not know is assumed absent, A2)."""
    import test_fix2_artifacts as T

    monkeypatch.setattr(T, "TRACKED", dict(T.TRACKED, **tracked))
    scratch = tmp_path / "hooks"
    scratch.mkdir()

    class HooksEnv(T.FakeEnv):
        import_roots = list(roots)
        n = 0

        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            if patchfail is not None:
                return r
            HooksEnv.n += 1
            ghost = os.path.exists(os.path.join(tree, ".ghost_unmade"))
            out, hits, full = _run(scratch, tree, code, f"r{HooksEnv.n}", py, self.import_roots, ghost, self.site)
            counts, kept = _counted(hits, full)
            if "import ok" not in out:
                r["status"] = {t: "FAILED" for t in known}
            r.update(hits=dict(r["hits"], **counts), hit_lines=kept, missing_names=missing_names(full),
                     hit_examples=kept[:5])
            return r

    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", HooksEnv)
    monkeypatch.setattr(ask_run, "MAX_ROUNDS", 8)
    monkeypatch.setattr(ask_run, "STARTS", ("trace_f0", "stitch_all"))
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    w = {"lines": dict(world["lines"], **{"acme/core.py": {1: "X = 1"}}),
         "lengths": dict(world["lengths"], **{"acme/core.py": 1}),
         "exists": sorted(set(world["exists"]) | {"acme/core.py"})}
    trajs = [dict(copy.deepcopy(w), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h == "good"} for h in ("good", "bad")]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    return res


def _no_silent_verdict(res, asked=()):
    """Every label of every start has a verdict, the real one; ``asked`` were asked for before the
    runs (ask.ask_unbuilt)."""
    assert res["real"] == {"base": False, "gold": True, "good": True, "bad": False}, res.get("real")
    assert set(res["starts"]) == {"trace_f0", "stitch_all"}
    for name, s in res["starts"].items():
        wrong = {lab: (v["verdict"], v["real"]) for lab, v in s["labels"].items() if v["verdict"] != v["real"]}
        assert not wrong, (name, wrong, s["round_log"])
        assert set(s["labels"]) == {"base", "gold", "good", "bad"}, (name, s["unresolved"], s["round_log"])
        got = [q for r in s["round_log"] for q in r.get("unbuilt_sample", [])]
        assert set(asked) <= set(got), (name, got)


LIB = {"lib/README.txt": "lib\n", "lib/mypkg/__init__.py": "X = 1\n", "lib/mypkg/core.py": "C = 1\n",
       "lib/mypkg/venv/__init__.py": "", "lib/mypkg/venv/utils.py": "U = 1\n"}
CAUGHT_VENV = ("try:\n    import mypkg.venv.utils as u\n    print('import ok', u.U)\n"
               "except ImportError:\n    print('import failed')\n")


def test_f1_a_caught_import_below_venv_in_another_import_root_gets_no_silent_verdict(tmp_path, monkeypatch, py):
    # F1 (e1, lib layout): a trace showed mypkg's files and named mypkg/venv's (an ls); the builder
    # makes nothing known only by name below "venv", and the hooks log a failed import only for a
    # package directly in the checkout's root or src: the caught import of mypkg.venv.utils failed
    # with nothing logged, and gold and good got "fail" in both starts (real: pass)
    world = {"lines": {"lib/mypkg/__init__.py": {1: "X = 1"}, "lib/mypkg/core.py": {1: "C = 1"}},
             "lengths": {"lib/mypkg/__init__.py": 1, "lib/mypkg/core.py": 1},
             "exists": {"lib/mypkg/venv/__init__.py", "lib/mypkg/venv/utils.py"}}
    res = _hooks_task(tmp_path, monkeypatch, py, LIB, world, CAUGHT_VENV, roots=["lib"])
    _no_silent_verdict(res, asked=["lib/mypkg/venv/utils.py"])


def test_f6_a_top_level_package_known_only_by_name_in_another_import_root_gets_no_silent_verdict(
        tmp_path, monkeypatch, py):
    # F6 (e1b, case a): an ls of lib named mypkg, a name without an extension, which the builder
    # does not make; its import failed with nothing logged (no hook watches lib)
    code = "try:\n    import mypkg\n    print('import ok', mypkg.X)\nexcept ImportError:\n    print('import failed')\n"
    world = {"lines": {}, "lengths": {}, "exists": {"lib/mypkg", "lib/README.txt"}}
    res = _hooks_task(tmp_path, monkeypatch, py, LIB, world, code, roots=["lib"])
    _no_silent_verdict(res, asked=["lib/mypkg"])


VENV = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/venv/__init__.py": "", "pkg/venv/utils.py": "U = 1\n"}
FINDERS = {
    "PathFinder": ("import importlib.machinery, pkg.venv\n"
                   "spec = importlib.machinery.PathFinder.find_spec('pkg.venv.utils', pkg.venv.__path__)\n"
                   "print('import ok' if spec else 'missing')\n"),
    "FileFinder": ("import importlib.machinery as m, pkg.venv\n"
                   "ff = m.FileFinder(pkg.venv.__path__[0], (m.SourceFileLoader, m.SOURCE_SUFFIXES))\n"
                   "print('import ok' if ff.find_spec('pkg.venv.utils') else 'missing')\n"),
    "imp": ("import warnings\nwarnings.simplefilter('ignore')\nimport imp, pkg.venv\ntry:\n"
            "    imp.find_module('utils', pkg.venv.__path__)\n    print('import ok')\nexcept ImportError:\n"
            "    print('missing')\n"),
}


def _needs_imp(py, style):
    if style != "imp":
        return
    p = subprocess.run([py, "-c", "import sys; sys.exit(sys.version_info >= (3, 12))"])
    if p.returncode:
        pytest.skip("imp was removed in Python 3.12: this case runs on CPython 3.9")


@pytest.mark.parametrize("style", sorted(FINDERS))
def test_f4_a_finder_called_directly_gets_no_silent_verdict(tmp_path, monkeypatch, py, style):
    # F4 (e2: PathFinder, FileFinder, imp): pkg/venv/utils.py is known by name only (an ls of
    # pkg/venv), so not made; a finder called directly finds nothing and logs nothing, and the
    # run's "missing" got a verdict
    _needs_imp(py, style)
    world = {"lines": {"pkg/__init__.py": {}, "pkg/venv/__init__.py": {}},
             "lengths": {"pkg/__init__.py": 0, "pkg/venv/__init__.py": 0},
             "exists": {"pkg/core.py", "pkg/venv/utils.py"}}
    res = _hooks_task(tmp_path, monkeypatch, py, VENV, world, FINDERS[style])
    _no_silent_verdict(res, asked=["pkg/venv/utils.py"])


def test_f4_a_finder_called_directly_for_a_name_known_without_an_extension(tmp_path, monkeypatch, py):
    # F4 (e2b, PathFinder): pkg/sub known only by name (an ls of pkg), which the builder skips
    code = ("import importlib.machinery, pkg\n"
            "print('import ok' if importlib.machinery.PathFinder.find_spec('pkg.sub', pkg.__path__) else 'missing')\n")
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/core.py", "pkg/sub"}}
    res = _hooks_task(tmp_path, monkeypatch, py, {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n",
                                                  "pkg/sub/__init__.py": "S = 1\n"}, world, code)
    _no_silent_verdict(res, asked=["pkg/sub"])


def test_f3_a_missing_module_below_another_import_root_is_the_repositorys(tmp_path, monkeypatch, py):
    # F3 (e1d): mypkg is below lib; its module extra, which no trace showed, is imported uncaught.
    # The repository's names were the manifest's top names and src's ("lib", "acme", ...), so
    # "No module named 'mypkg.extra'" was taken for a third-party module, and the run got a verdict
    code = "import mypkg.extra as e\nprint('import ok', e.E)\n"
    world = {"lines": {"lib/mypkg/__init__.py": {1: "X = 1"}}, "lengths": {"lib/mypkg/__init__.py": 1},
             "exists": set()}
    res = _hooks_task(tmp_path, monkeypatch, py, dict(LIB, **{"lib/mypkg/extra.py": "E = 1\n"}), world, code,
                      roots=["lib"])
    _no_silent_verdict(res)
    kinds = {k for s in res["starts"].values() for r in s["round_log"] for k in r.get("request_kinds", {})}
    assert "module" in kinds, kinds


def test_f3_the_repositorys_names_are_found_below_every_import_root(tmp_path):
    # F3 (e1c, e1d), as ask_run decides it: RepoTops with the environment's import roots, as dyn_run
    # does, and a missing module the tree holds below any import root is no gap
    tree = tmp_path / "tree"
    _write(tree, {"lib/mypkg/__init__.py": "", "lib/mypkg/extra.py": "E = 1\n", "setup.py": "", **TESTS})
    tops = RepoTops({}, str(tree), module_tops({"lib/mypkg/__init__.py", "setup.py"}, ["lib"]), ["lib"])
    before = python_text(str(tree))
    assert "mypkg" in tops
    assert unresolved(str(tree), ["nomod:mypkg.missing"], tops, before) == ["nomod:mypkg.missing"]
    # runner.unresolved looks in the root and src alone, so a module below lib stays unresolved
    assert unresolved(str(tree), ["nomod:mypkg.extra"], tops, before) == ["nomod:mypkg.extra"]
    assert ask_run.unresolved_here(str(tree), ["nomod:mypkg.extra", "nomod:mypkg.missing"], tops, before,
                                   ["", "src", "lib"]) == ["nomod:mypkg.missing"]


# --- F2: the records past the 5,000 the runner keeps ----------------------------------------------


def test_f2_the_runner_keeps_5000_records_and_counts_them_all():
    src = _text("ghostrepo/runner.py")
    assert "if len(distinct) < 5000:" in src and "hits[kind] = hits.get(kind, 0) + 1" in src
    assert ask.RUNNER_KEPT == 5000


@pytest.mark.parametrize("module, n", [("helper", 5001), ("helper", 10), ("venv", 5001), ("venv", 10)])
def test_f2_a_stub_or_failed_import_counted_past_the_kept_records_withholds_the_verdict(tmp_path, py, module, n):
    # F2 (e7, e7b; 10 the control): n missing files of data/, which the reconstruction has whole
    # (nofile, any tier), then a caught import of pkg/helper.py (a stub: a name only) or of
    # pkg/venv/utils.py (not made: below venv; nomodule, any tier). Past 5,000 records the stub or
    # the failed import is counted but not kept, and blocks_verdict saw neither
    files = {"README.md": "# r\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/helper.py": "H = 1\n",
             "pkg/venv/__init__.py": "", "pkg/venv/utils.py": "H = 1\n", "data/a.csv": "a\n", **TESTS}
    imported = "pkg.helper" if module == "helper" else "pkg.venv.utils"
    code = (f"import os\nfor i in range({n}):\n    os.path.exists('data/missing_%d.txt' % i)\n"
            f"try:\n    import {imported} as h\n    print('helper', h.H)\nexcept ImportError:\n    print('no helper')\n")
    real = tmp_path / "real"
    oracle, lines, V = _checkout(real, files)
    named = "pkg/helper.py" if module == "helper" else "pkg/venv/utils.py"
    world = {"lines": {"pkg/__init__.py": {}, "pkg/core.py": {1: "X = 1"}, "data/a.csv": {1: "a"},
                       "pkg/venv/__init__.py": {}},
             "lengths": {"pkg/__init__.py": 0, "pkg/core.py": 1, "data/a.csv": 1, "pkg/venv/__init__.py": 0},
             "exists": {"pkg/__init__.py", "pkg/core.py", "data/a.csv", named},
             "complete_dirs": {"data"}, "files_exist": {"data/a.csv"}, "dirs_exist": {"data"}}
    dst = tmp_path / "recon"
    write_regime(str(dst), str(real), world, set(), V, [], [], [])
    out, hits, full = _run(tmp_path, dst, code, "r", py)
    assert out == "no helper"  # (the real run prints "helper 1")
    counts, kept = _counted(hits, full)
    assert counts.get("nofile") == n
    assert counts.get("stub" if module == "helper" else "nomodule") == 1
    assert len(kept) == min(n + 1, 5000)
    if module == "helper":
        # a stub import withholds the verdict, however many records came before it
        assert blocks_verdict(counts, kept)
    elif n > 5000:
        # a failed import past the kept records: whether the build has the module is not known
        assert blocks_verdict(counts, kept)
    else:
        # one the kept records show is not a signal (any tier); what decides is whether the build
        # lacks a module the world knows (ask.ask_unbuilt, asked before the runs)
        assert not blocks_verdict(counts, kept)
        assert ask.unbuilt_known(world, str(dst), is_verifier) == ["pkg/venv/utils.py"]


def test_f2_records_the_owner_answered_stay_answered_below_the_cap():
    # drop_answered takes out what the owner answered from the kept lines; below the cap that holds,
    # at the cap a stub or failed import the kept lines do not show still counts
    assert not ask.blocks_verdict({"stub": 1}, [], ["stub pkg.helper"])
    assert not ask.blocks_verdict({"nomodule": 2}, [], ["nomodule a", "nomodule b"])
    full = [f"nofile data/m{i}" for i in range(4999)] + ["stub pkg.helper"]
    assert not ask.blocks_verdict({"nofile": 4999, "stub": 1}, full[:-1], full)
    assert ask.blocks_verdict({"nofile": 5000, "stub": 2}, full[:-1], full)
    assert ask.blocks_verdict({"nofile": 5000, "nomodule": 1}, full[:-1], full)
    assert ask.blocks_verdict({"stub": 1}, ["stub pkg.helper"])


# --- F5: the order of the import roots, and every portion -----------------------------------------


E8 = {"ns_top_file_src": {"pkg/sub/a.py": "A = 1\n", "src/pkg/sub.py": "V = 'src'\n", "src/pkg/other.py": "O = 1\n"},
      "file_both": {"pkg/sub.py": "V = 'top'\n", "src/pkg/sub.py": "V = 'src'\n"},
      "ns_both": {"pkg/sub/a.py": "A = 1\n", "src/pkg/sub/b.py": "B = 1\n"}}


def test_f5_the_owner_finds_a_module_as_the_runs_path_orders_the_roots(tmp_path):
    # F5 (e8): the owner took the deepest root first: src/pkg/sub.py for a run that imports
    # pkg/sub.py (the checkout's root comes first on its path), and src/pkg/sub alone for a
    # namespace package with a portion in each root
    got = {}
    for name, files in E8.items():
        oracle, _, _ = _checkout(tmp_path / name, {"README.md": "# r\n", "setup.py": "x = 1\n", **TESTS, **files})
        got[name] = (oracle.module_file("pkg.sub"), oracle.module_dir("pkg.sub"))
    assert got["file_both"] == ("pkg/sub.py", None)
    assert got["ns_top_file_src"] == ("src/pkg/sub.py", None)  # a module file in any root shadows portions
    assert got["ns_both"][0] is None and got["ns_both"][1] == "pkg/sub"
    oracle, lines, V = _checkout(tmp_path / "ns_both2", {"README.md": "# r\n", **TESTS, **E8["ns_both"]})
    assert oracle.module_dirs("pkg.sub") == ["pkg/sub", "src/pkg/sub"]
    # a request for it lists every portion, from which the next build makes them
    world = {"lines": {}, "lengths": {}, "exists": set()}
    disclose(world, oracle, [("module", "pkg.sub")], lines, is_verifier)
    assert {"pkg/sub/a.py", "src/pkg/sub/b.py"} <= world["files_exist"]


def test_f5_the_reconstruction_built_from_the_answer_imports_what_the_real_run_imports(tmp_path, py):
    # F5 (e8, file_both): the last verdict ran src's module, where the real run runs the root's
    code = "import pkg.sub\nprint(getattr(pkg.sub, 'V', 'namespace'))\n"
    files = {"README.md": "# r\n", "setup.py": "x = 1\n", **TESTS, **E8["file_both"]}
    real = tmp_path / "real"
    oracle, lines, V = _checkout(real, files)
    want = _run(tmp_path, real, code, "real", py, ghost=False)[0]
    assert want == "top"
    world = {"lines": {}, "lengths": {}, "exists": set()}
    disclose(world, oracle, [("module", "pkg"), ("module", "pkg.sub")], lines, is_verifier)
    dst = tmp_path / "recon"
    write_regime(str(dst), str(real), world, set(), V, [], [], [])
    out, hits, _ = _run(tmp_path, dst, code, "recon", py)
    assert (out, [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN]) == ("top", [])


# --- F7: a directory a patch emptied that no answer listed ---------------------------------------


DEL = ("diff --git a/data/sub/only.txt b/data/sub/only.txt\ndeleted file mode 100644\n"
       "--- a/data/sub/only.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")
E3 = {"README.md": "# r\n", "data/a.csv": "a\n", "data/sub/only.txt": "x\n", "data/sub/other.txt": "y\n",
      "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", **TESTS}


def test_f7_a_directory_the_patch_emptied_that_no_answer_listed_is_asked_for_not_counted_a_stall(tmp_path, py):
    # F7 (e3): the trace showed data/sub/only.txt, not other.txt: data/sub is neither whole nor
    # listed. The patch deletes only.txt, so data/sub is emptied in the copy, and a probe of it
    # (pathgap) was counted as a stall, which the next round's listing resolved
    code = "import os\nprint(os.path.isdir('data/sub'))\n"
    real = tmp_path / "real"
    oracle, lines, V = _checkout(real, E3)
    world = {"lines": {"pkg/core.py": {1: "X = 1"}, "data/sub/only.txt": {1: "x"}, "data/a.csv": {1: "a"}},
             "lengths": {"pkg/core.py": 1, "data/sub/only.txt": 1, "data/a.csv": 1},
             "exists": {"pkg/core.py", "data/sub/only.txt", "data/a.csv"}}

    def copy_run(tag):
        dst = tmp_path / f"recon_{tag}"
        write_regime(str(dst), str(real), world, set(), V, [], [], [])
        where = tmp_path / f"copy_{tag}"
        shutil.copytree(dst, where, symlinks=True)
        apply_patch_edits(str(where), DEL)
        out, hits, _ = _run(tmp_path, where, code, tag, py)
        return dst, where, out, hits

    dst, where, out, hits = copy_run("r1")
    assert (out, hits) == ("False", ["pathgap data/sub"])
    assert not emptied_dir_stall(hits, str(where), str(dst))
    assert ask.emptied_unlisted(str(where), str(dst)) == {"data/sub"}
    # the owner's listing of it: the copy keeps data/sub (other.txt), and the run gets its verdict
    got = disclose(world, oracle, [("dir", "data/sub")], lines, is_verifier)
    assert "data/sub" in got["named"]
    dst, where, out, hits = copy_run("r2")
    assert (out, hits) == ("True", [])
    # where the listing had it whole, the same run is a stall: no answer gives more
    real2 = tmp_path / "real2"
    oracle2, lines2, V2 = _checkout(real2, dict(E3, **{"data/sub/other.txt": None}) if False else
                                    {k: v for k, v in E3.items() if k != "data/sub/other.txt"})
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
    disclose(world, oracle2, [("dir", "data"), ("dir", "data/sub")], lines2, is_verifier)
    real, V = real2, V2
    dst, where, out, hits = copy_run("r3")
    assert (out, hits) == ("False", ["pathgap data/sub"])
    assert emptied_dir_stall(hits, str(where), str(dst)) and ask.emptied_unlisted(str(where), str(dst)) == set()


def test_f7_the_texts_say_what_the_stall_rule_checks():
    for rel in ("ghostrepo/ask.py", "scripts/ask_run.py", "scripts/analyze_ask.py", "docs/method.md",
                "results/ask_protocol.md"):
        t = _flat(_text(rel))
        assert "had whole or an earlier answer listed" in t or "has whole (``ghost.COMPLETE_DIRS_MANIFEST``) or an earlier answer listed" in t \
            or "had that directory whole or an earlier answer listed it" in t, rel


# --- dyn_run's grader: the same holes, open (no harness change; docs/soundness.md) ----------------


def _dyn_grade(tmp_path, py, files, world, code, roots=(), whole=()):
    """A regime of ``world`` built and run as dyn_run.py builds and grades one (write_regime; the
    run's records, ``undef_out`` from RepoTops with the import roots and ``unresolved``, and
    analyze_dyn.has_signal at the main tier): the real run's output, the regime run's, and whether
    the grader gives the run its verdict."""
    real = tmp_path / "real"
    _, lines, V = _checkout(real, {"README.md": "# r\n", "setup.py": "", **TESTS, **files}, ["", "src", *roots])
    want = _run(tmp_path, real, code, "real", py, roots, ghost=False)[0]
    dst = tmp_path / "regime"
    write_regime(str(dst), str(real), world, set(whole), V, [], [], [])
    before = python_text(str(dst))
    out, hits, full = _run(tmp_path, dst, code, "regime", py, roots)
    counts, _ = _counted(hits, full)
    shown = module_tops(set(world["lines"]) | set(world["exists"]) | set(world.get("files_exist", ()))
                        | set(world.get("dirs_exist", ())) | set(whole), list(roots))
    tops = RepoTops(importable_tops(py), str(dst), shown, list(roots))
    names = missing_names(full)
    un = unresolved(str(dst), names, tops, before) if names else []
    if un:
        counts["undef_out"] = len(un)
    return want, out, hits, not analyze_dyn.has_signal(counts, SIGNAL_MAIN)


@pytest.mark.parametrize("layout", ["lib", "root"])
def test_dyn_runs_grader_gives_a_verdict_on_a_failed_import_of_a_module_named_below_venv(tmp_path, py, layout):
    # F1 in dyn_run (open): a footprint whose run imported mypkg (the import system lists the
    # directories it searches: lib, lib/mypkg) and listed mypkg/venv without importing from it (its
    # names in files_exist, as dyn_run's footprints hold a file listed or probed but not read), and
    # a candidate's run that imports one, caught. Below lib nothing is logged; in the root the
    # failed import is logged at the any tier alone: either way the grader gives the run its verdict
    pre = "lib/" if layout == "lib" else ""
    files = {pre + k[4:]: v for k, v in LIB.items() if k.startswith("lib/mypkg/")}
    whole = {pre + "mypkg/__init__.py", pre + "mypkg/core.py"}
    listed = {pre + "mypkg", pre + "mypkg/venv"} | ({"lib"} if pre else set())
    world = {"lines": {p: {1: files[p].rstrip("\n")} for p in whole}, "lengths": {p: 1 for p in whole},
             "exists": set(whole), "files_exist": {pre + "mypkg/venv/__init__.py", pre + "mypkg/venv/utils.py"},
             "dirs_exist": set(listed), "complete_dirs": set(listed), "known_absent": set()}
    want, out, hits, verdict = _dyn_grade(tmp_path, py, files, world, CAUGHT_VENV, ["lib"] if pre else [], whole)
    assert want == "import ok 1" and out == "import failed" and verdict
    assert hits == ([] if pre else ["nomodule mypkg.venv.utils"])


@pytest.mark.parametrize("style", sorted(FINDERS))
def test_dyn_runs_grader_gives_a_verdict_on_a_finder_called_directly(tmp_path, py, style):
    # F4 in dyn_run (open): the same footprint in the root; a finder called directly logs nothing
    _needs_imp(py, style)
    world = {"lines": {"pkg/__init__.py": {}, "pkg/venv/__init__.py": {}},
             "lengths": {"pkg/__init__.py": 0, "pkg/venv/__init__.py": 0},
             "exists": {"pkg/__init__.py", "pkg/venv/__init__.py"}, "files_exist": {"pkg/venv/utils.py", "pkg/core.py"},
             "dirs_exist": {"pkg", "pkg/venv"}, "complete_dirs": {"pkg", "pkg/venv"}, "known_absent": set()}
    want, out, hits, verdict = _dyn_grade(tmp_path, py, VENV, world, FINDERS[style])
    assert (want, out, hits, verdict) == ("import ok", "missing", [], True)


def test_dyn_runs_grader_gives_a_verdict_on_a_top_level_package_known_only_by_name(tmp_path, py):
    # F6 in dyn_run (open): a trace regime whose trace listed lib (mypkg, a name only), as trace_f0
    # and stitch_all hold one; the import of mypkg fails with nothing logged
    code = "try:\n    import mypkg\n    print('import ok', mypkg.X)\nexcept ImportError:\n    print('import failed')\n"
    world = {"lines": {}, "lengths": {}, "exists": {"lib/mypkg", "lib/README.txt"}}
    want, out, hits, verdict = _dyn_grade(tmp_path, py, LIB, world, code, ["lib"])
    assert (want, out, hits, verdict) == ("import ok 1", "import failed", [], True)


# --- M1: the Tasks program ------------------------------------------------------------------------


WRAPPER = '''"""Run the program, raising at the Nth rename (os.rename or os.replace: ERR_AT=rename, N in
ERR_N), just after it (ERR_AT=after: the rename done, as an interrupt that comes before the next
line) or while the list is written (ERR_AT=list); ERR_KIND=interrupt raises KeyboardInterrupt."""
import builtins, os, sys
prog, at, k = sys.argv[1], os.environ.get("ERR_AT", "rename"), int(os.environ.get("ERR_N", "2"))
exc = KeyboardInterrupt if os.environ.get("ERR_KIND") == "interrupt" else OSError
n = [0]
_rename, _replace, _open = os.rename, os.replace, builtins.open
def count(f):
    def g(a, b, *x, **kw):
        n[0] += 1
        if at == "rename" and n[0] == k:
            raise exc("injected at rename %d" % k)
        got = f(a, b, *x, **kw)
        if at == "after" and n[0] == k:
            raise exc("injected after rename %d" % k)
        return got
    return g
os.rename, os.replace = count(_rename), count(_replace)
def bad_open(f, mode="r", *a, **kw):
    fh = _open(f, mode, *a, **kw)
    if at == "list" and "ask_tasks.json" in str(f) and "w" in mode:
        fh.write("[\\n")
        fh.flush()
        raise exc("injected while the list is written")
    return fh
builtins.open = bad_open
sys.argv = [prog]
exec(compile(_open(prog).read(), prog, "exec"), {"__name__": "__main__"})
'''


def _left(base):
    out = {n: sorted(os.listdir(base / n)) if (base / n).is_dir() else None
           for n in ("TASKS_ASK", "AUDIT_ASK", "TASKS_ASK.partial", "AUDIT_ASK.partial")}
    for f in ("ask_tasks.json", "ask_tasks.json.partial"):
        out[f] = (base / "results" / f).read_text() if (base / "results" / f).exists() else None
    return out


@pytest.mark.parametrize("at, n, kind", [("rename", 2, "error"), ("rename", 2, "interrupt"), ("rename", 3, "error"),
                                         ("list", 0, "error"), ("after", 1, "interrupt"), ("after", 2, "interrupt"),
                                         ("after", 3, "interrupt")])
def test_m1_a_stop_during_the_renames_or_the_list_leaves_nothing_and_the_next_run_builds(tmp_path, at, n, kind):
    # M1 (the reviewer's err_rename2, int_rename2, int_list): the program renamed TASKS_ASK and
    # AUDIT_ASK before it wrote the list, so a stop at the second rename or while the list was
    # written left TASKS_ASK (and AUDIT_ASK, and a broken list), and the next run refused to build.
    # tasks-stop-windows (the check of the fixes): an interrupt just after a rename, before the
    # program noted it, left that directory, and one just after the list's os.replace, before
    # made.clear(), left the list alone
    prog, wrap = tmp_path / "prog.py", tmp_path / "wrap.py"
    prog.write_text(_program("written by this program"))
    wrap.write_text(WRAPPER)
    base = tmp_path / "root"
    base.mkdir()
    _lay_out(base)
    env = dict(os.environ, ERR_AT=at, ERR_N=str(n), ERR_KIND=kind)
    p = subprocess.run([sys.executable, "-I", str(wrap), str(prog)], cwd=base, env=env, capture_output=True, text=True)
    assert p.returncode != 0 and "injected" in p.stderr, p.stderr
    assert _left(base) == {k: None for k in _left(base)}, _left(base)
    p = subprocess.run([sys.executable, "-I", str(prog)], cwd=base, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    ids = json.loads((base / "results" / "ask_tasks.json").read_text())
    assert len(ids) == 31 and json.loads((base / "TASKS_ASK" / "order.json").read_text()) == ids
    assert len(os.listdir(base / "AUDIT_ASK")) == 31
    # given the three, it builds nothing and leaves them
    p = subprocess.run([sys.executable, "-I", str(prog)], cwd=base, capture_output=True, text=True)
    assert p.returncode != 0 and "TASKS_ASK or AUDIT_ASK exists" in p.stderr
    assert len(json.loads((base / "results" / "ask_tasks.json").read_text())) == 31


@pytest.mark.parametrize("state", ["no_list", "broken_list", "other_list", "one_dir"])
def test_m1_what_a_killed_run_left_is_removed_and_the_next_run_builds(tmp_path, state):
    # M1: a run killed between its renames (SIGKILL: no except block runs) left TASKS_ASK, and
    # AUDIT_ASK, without the list that names their tasks; the next run refused to build
    prog = tmp_path / "prog.py"
    prog.write_text(_program("written by this program"))
    base = tmp_path / "root"
    base.mkdir()
    _lay_out(base)
    for d in ("TASKS_ASK", "AUDIT_ASK"):
        (base / d).mkdir()
        (base / d / "stale.pkl").write_bytes(b"x")
    (base / "TASKS_ASK" / "order.json").write_text(json.dumps(["stale"]))
    if state == "broken_list":
        (base / "results" / "ask_tasks.json").write_text("[\n")
    elif state == "other_list":
        (base / "results" / "ask_tasks.json").write_text(json.dumps(["other"]))
    elif state == "one_dir":
        (base / "results" / "ask_tasks.json").write_text(json.dumps(["stale"]))
        shutil.rmtree(base / "AUDIT_ASK")
    p = subprocess.run([sys.executable, "-I", str(prog)], cwd=base, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "stale.pkl" not in os.listdir(base / "TASKS_ASK") and len(os.listdir(base / "AUDIT_ASK")) == 31
    assert len(json.loads((base / "results" / "ask_tasks.json").read_text())) == 31


def test_m1_the_protocol_says_what_the_program_leaves():
    t = _flat(_text("results/ask_protocol.md"))
    assert "writes `results/ask_tasks.json` last, so a stop (or an error) leaves none of the three" not in t
    assert ("A run killed outright, which removes nothing, and an interrupt while that removal runs, can leave "
            "`TASKS_ASK/` or `AUDIT_ASK/` without the other, or without `results/ask_tasks.json` beside them equal to "
            "`TASKS_ASK/order.json`: the next run takes that for an interrupted build and removes them first") in t
    # interrupted-docstring (the check of the fixes): the docstring said "the list that names their
    # tasks beside them (TASKS_ASK/order.json)", where the list is results/ask_tasks.json
    assert ("TASKS_ASK or AUDIT_ASK without the other, or without results/ask_tasks.json beside them equal to "
            "TASKS_ASK/order.json") in _flat(_program("written by this program"))
    assert "made: the directories it renamed too, each noted before its rename, and the list once it is in place" in t


# --- M2: the freeze check reads the hash block alone ----------------------------------------------


def _sed_check(cwd, freeze):
    """The protocol's check of the freeze record (sed and sha256sum): its exit status."""
    cmd = f"sed -n '/^sha256:$/,/^$/p' {freeze} | sed '1d;/^$/d;s/^  //' | sha256sum -c"
    return subprocess.run(["bash", "-c", cmd], cwd=cwd, capture_output=True, text=True).returncode


@pytest.mark.skipif(not (shutil.which("sha256sum") and shutil.which("sed") and shutil.which("bash")),
                    reason="the protocol's check needs bash, sed and sha256sum")
def test_m2_the_freeze_check_reads_the_hash_block_as_the_sed_check_does(tmp_path):
    # M2: sha256_mismatches read every hash-shaped line of the file, so the step-1 line that step 2
    # keeps outside the block beside its reason made it refuse a record that the sed check passes
    import hashlib

    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / "b.txt").write_text("b2\n")
    h = {p: hashlib.sha256((tmp_path / p).read_bytes()).hexdigest() for p in ("a.txt", "b.txt")}
    stale = hashlib.sha256(b"b\n").hexdigest()
    cases = {
        "stale_outside": f"step 1\n\nsha256:\n  {h['a.txt']}  a.txt\n  {h['b.txt']}  b.txt\n\n"
                         f"changes:\n  b.txt: a reason (step 1):\n{stale}  b.txt\n",
        "wrong_inside": f"sha256:\n  {h['a.txt']}  a.txt\n  {stale}  b.txt\n\nend\n",
        "malformed_inside": f"sha256:\n  {h['a.txt']}  a.txt\n  not a hash line\n\n",
        "no_block": f"{h['a.txt']}  a.txt\n",
    }
    got = {}
    for name, text in cases.items():
        (tmp_path / f"{name}.txt").write_text(text)
        cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            mism = ask_run.sha256_mismatches(f"{name}.txt")
        finally:
            os.chdir(cwd)
        got[name] = (_sed_check(tmp_path, f"{name}.txt") == 0, mism)
    assert got["stale_outside"] == (True, [])
    assert got["wrong_inside"][0] is False and got["wrong_inside"][1] and "b.txt" in got["wrong_inside"][1][0]
    assert got["malformed_inside"] == (True, [])  # sha256sum -c skips such a line with a warning
    assert got["no_block"][0] is False and "no line of a sha256 block" in got["no_block"][1][0]


@pytest.mark.skipif(not (shutil.which("sha256sum") and shutil.which("sed") and shutil.which("bash")),
                    reason="the protocol's check needs bash, sed and sha256sum")
def test_m2_each_line_of_the_block_is_read_as_sha256sum_reads_it(tmp_path):
    # M2: the check is the protocol's sed and sha256sum -c; ask_run's must agree on each line
    import hashlib

    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / "b\\c.txt").write_text("b\n")
    h = hashlib.sha256(b"a\n").hexdigest()
    hb = hashlib.sha256(b"b\n").hexdigest()
    forms = [f"{h}  a.txt", f"{h} a.txt", f"{h} *a.txt", f"{h.upper()}  a.txt", f" {h}  a.txt", f"{h}\ta.txt",
             f"SHA256 (a.txt) = {h}", f"\\{hb}  b\\\\c.txt", f"{h}  a.txt ", f"{h}   a.txt", f"{h}0  a.txt", h,
             f"x{h}  a.txt", f"{h}  missing.txt"]
    cwd = os.getcwd()
    got = []
    for k, line in enumerate(forms):
        (tmp_path / f"f{k}.txt").write_text(f"sha256:\n  {line}\n\n")
        os.chdir(tmp_path)
        try:
            ours = not ask_run.sha256_mismatches(f"f{k}.txt")
        finally:
            os.chdir(cwd)
        got.append((line, ours, _sed_check(tmp_path, f"f{k}.txt") == 0))
    assert [g for g in got if g[1] != g[2]] == [], got
    assert [g[1] for g in got] == [True] * 8 + [False] * 6


# --- M3, M4, M5: base and gold as dyn_run.py takes them; the packages -----------------------------


def _flaky_base(passes_on):
    """test_fix2_artifacts' environment whose real runs of a tree without the gold line pass on the
    runs numbered in ``passes_on`` (the reviewer's flaky_base_env)."""
    import test_fix2_artifacts as T

    count = {"n": 0}

    class Flaky(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            core = os.path.join(tree, "acme", "core.py")
            if not os.path.exists(os.path.join(tree, ".ghost_unmade")) and \
                    not (os.path.isfile(core) and b"X = 2" in open(core, "rb").read()):
                count["n"] += 1
                if count["n"] in passes_on:
                    r["status"] = {t: "PASSED" for t in known}
            return r
    return Flaky


@pytest.mark.parametrize("passes_on, kept", [({1}, True), ({1, 2}, False), (set(), True)])
def test_m3_a_pair_that_does_not_reproduce_the_task_is_confirmed_as_dyn_run_confirms_it(tmp_path, monkeypatch,
                                                                                    passes_on, kept):
    # M3 (the reviewer's measure): a base that passed once (a flaky test) was left out by ask_run,
    # while dyn_run ran the pair twice more and kept the task on the majority
    from test_ask_scale_review import _fake_task

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, _flaky_base(passes_on))
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    if not passes_on:
        assert "validation_reruns" not in res and "not_reproduced" not in res
        return
    v = res["validation_reruns"]
    assert v["discriminates"] == ([False, True, True] if kept else [False, False, True]), v
    assert v["no_truth"] == [["", ""]] * 3, v
    assert v["kept"] == (1 if kept else 0)
    assert ("not_reproduced" not in res and res["starts"]) if kept else res["not_reproduced"] == ["base"]


def test_m3_the_confirmation_is_dyn_runs_rule():
    src = _text("scripts/dyn_run.py")
    assert "2 * len(told) > len(pairs)" in src or "2 * len(told) > len(pair" in src
    assert "2 * len(told) > len(pairs)" in _text("scripts/ask_run.py")


def test_m4_where_the_distributions_cannot_be_listed_each_package_must_install_on_its_own(tmp_path, monkeypatch):
    # M4 (the reviewer's measure): add_packages installs the two together, then each alone, and says
    # True if any one installed: with no distributions to read, ask_run took pkg-b, which never
    # installs, for here, and graded the task
    import test_fix2_artifacts as T
    from test_ask_scale_review import _fake_task

    calls = []

    class OnePkgFails(T.FakeEnv):
        def _uv_install(self, args, timeout=900):
            calls.append(list(args))
            return (1, "error") if "pkg-b" in args else (0, "")

        def dists(self):
            return []

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, OnePkgFails)
    audit["extra_packages"], audit["dists"] = ["pkg-a", "pkg-b"], ["acme==1.0", "pkg-a==1.0", "pkg-b==1.0"]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert calls[:3] == [["pkg-a", "pkg-b"], ["pkg-a"], ["pkg-b"]] and ["pkg-b"] in calls[3:]
    assert res["packages_missing"] == ["pkg-b"] and res["packages_ok"] is False
    assert res["not_reproduced"] == ["packages"] and "starts" not in res


def test_m5_a_real_base_run_stopped_after_its_outcomes_is_stopped(tmp_path, monkeypatch):
    # M5 (the reviewer's measure): the base's real run timed out after every test had its outcome;
    # dyn_run takes such a run for stopped (rc not an int) and the task as invalid, ask_run took its
    # statuses and graded the task
    import test_fix2_artifacts as T
    from test_ask_scale_review import _fake_task

    class StoppedBase(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            core = os.path.join(tree, "acme", "core.py")
            if not os.path.exists(os.path.join(tree, ".ghost_unmade")) and os.path.isfile(core) \
                    and open(core).read() == "X = 1\n":
                r["rc"] = "timeout"
            return r

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, StoppedBase)
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert res["real_stopped"] == ["base"] and res["not_reproduced"] == ["base"] and "starts" not in res
    assert 'not isinstance(r["rc"], int)' in _text("scripts/dyn_run.py")


# --- M6, M7, M8 -----------------------------------------------------------------------------------


def test_m6_the_runs_list_is_committed_and_its_inputs_are_pinned_by_hash():
    # M6 reversed before the run: the list is committed, the inputs are not (results/ask_freeze.txt
    # gives the sha256 of each of their files, which --check-sha256 checks), as for the earlier sets
    if not os.path.isdir(os.path.join(ROOT, ".git")) and not os.path.isfile(os.path.join(ROOT, ".git")):
        pytest.skip("not a git checkout")
    p = subprocess.run(["git", "check-ignore", "--no-index", "results/ask_tasks.json"], cwd=ROOT,
                       capture_output=True, text=True)
    assert p.returncode == 1 and p.stdout == "", p.stdout  # 1: not ignored
    paths = ["TASKS_ASK/x.pkl", "TASKS_ASK/order.json", "AUDIT_ASK/x.json", "TASKS_ASK.partial/x.pkl",
             "AUDIT_ASK.partial/x.json", "results/ask_tasks.json.partial", "ASK_OUT/x.json"]
    p = subprocess.run(["git", "check-ignore", "--no-index", *paths], cwd=ROOT, capture_output=True, text=True)
    assert p.stdout.split() == paths
    assert "The list is committed before the run; the inputs are not" in _flat(_text("results/ask_protocol.md"))


def test_m7_the_protocol_names_the_frozen_commit_and_its_parent():
    t = _flat(_text("results/ask_protocol.md"))
    assert "`ghostrepo/` at the parent (`0136a69`) of the frozen commit (`f2310ba`, step 1 below) is `23638ed`'s" in t
    assert "8002183" not in t and "(`ask/scale`)" not in t
    assert "f2310ba" in _text("results/ask_freeze.txt")


def test_m8_the_recount_marks_a_task_whose_record_stopped_on_an_error_before_any_start(tmp_path):
    # M8 (the reviewer's tD): a record with an error and no starts whose real verdict differs from
    # the held-out run's was listed unmarked, where analyze_ask lists the task under not_summarized
    out, audit = tmp_path / "out", tmp_path / "audit"
    out.mkdir()
    audit.mkdir()
    (out / "tD.json").write_text(json.dumps({"instance_id": "tD", "error": "Traceback ... KeyError",
                                             "real": {"base": False, "gold": True, "c9": False}}))
    (audit / "tD.json").write_text(json.dumps({"stage": "done", "REQ_F2P": ["t"], "REQ_P2P": [],
                                               "real_base": {"status": {"t": "FAILED"}},
                                               "real_gold": {"status": {"t": "PASSED"}},
                                               "candidates": [{"hash": "c9", "real": True}]}))
    (tmp_path / "recount.py").write_text(_program("Recount."))
    p = subprocess.run([sys.executable, "-I", str(tmp_path / "recount.py"), str(out), str(audit)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "real verdict differs tD c9 held-out True here False (error, no starts)" in p.stdout
    t = _flat(_text("results/ask_protocol.md"))
    assert ("and those of a task whose record stopped on an error before any start, marked so too "
            "(`(error, no starts)`), which it lists under `not_summarized`") in t


def test_the_protocol_lists_the_changes_for_step_2():
    t = _flat(_text("results/ask_protocol.md"))
    assert "### Changes after step 1" in _text("results/ask_protocol.md")
    for f in ("(F1:", "(F2:", "(F3:", "(F4:", "(F5:", "(F6)", "(F7:", "(M1:", "(M2:", "(M3)", "(M4:", "(M5)", "(M6)",
              "(M7)", "(M8)"):
        assert f in t, f


# --- the check of these fixes: silent verdicts (V3-C1, V3-C7, V3-C4) ------------------------------


def _names(n):
    """Code that prints ``n`` NameErrors, of names defined nowhere."""
    return (f"for i in range({n}):\n    try:\n        eval('undefined_%02d' % i)\n"
            "    except NameError as e:\n        print('NameError: %s' % e)\n")


def _has_pytest(py):
    return subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode == 0


def _grade_cli(ghost, py):
    """``python -m ghostrepo grade`` of the reconstruction ``ghost``, its tests run with ``py``."""
    p = subprocess.run([sys.executable, "-m", "ghostrepo", "grade", str(ghost), "--python", py, "--", "-q", "-p",
                        "no:cacheprovider", "tests"], env=dict(os.environ, PYTHONPATH=ROOT), capture_output=True,
                       text=True, timeout=300)
    return p.returncode, json.loads(p.stdout)


EXTRA = {"lib/mypkg/__init__.py": "X = 1\n", "lib/mypkg/extra.py": "E = 1\n"}
EXTRA_WORLD = {"lines": {"lib/mypkg/__init__.py": {1: "X = 1"}}, "lengths": {"lib/mypkg/__init__.py": 1},
               "exists": {"lib/mypkg/__init__.py"}}


def test_v3_c1_the_runner_reads_50_missing_names_and_ask_run_knows_where_it_stops():
    out = "".join(f"NameError: name 'v{i:02d}' is not defined\n" for i in range(60))
    out += "ModuleNotFoundError: No module named 'helpers'\n"
    assert len(missing_names(out)) == ask.NAMES_KEPT == 50 and "nomod:helpers" not in missing_names(out)
    assert "nomod:helpers" in missing_names(out, cap=sys.maxsize)
    assert ask.names_capped(missing_names(out)) and not ask.names_capped(missing_names(out)[:49])
    import inspect
    assert inspect.signature(missing_names).parameters["cap"].default == ask.NAMES_KEPT


@pytest.mark.parametrize("n", [0, 48, 60])
def test_v3_c1_a_missing_module_reported_after_50_names_gets_no_silent_verdict(tmp_path, monkeypatch, py, n):
    # V3-C1: the runner reads at most 50 missing names, by kind, and stops before "No module named"
    # once it holds 50: a run that printed 60 NameErrors before its import of mypkg.extra failed
    # (below lib, which no hook watches) lost the missing module, and gold and good got "fail"
    # (real: pass) in both starts. Below 50 the list is whole and the module is asked for; at 50
    # the run gets no verdict (names_capped)
    code = _names(n) + "import mypkg.extra\nprint('import ok', mypkg.extra.E)\n"
    res = _hooks_task(tmp_path, monkeypatch, py, EXTRA, EXTRA_WORLD, code, roots=["lib"])
    if n < 50:
        _no_silent_verdict(res)
        return
    assert res["real"] == {"base": False, "gold": True, "good": True, "bad": False}, res.get("real")
    for name, s in res["starts"].items():
        assert s["labels"] == {} and set(s["unresolved"]) == {"base", "gold", "good", "bad"}, (name, s["labels"])
        assert set(s["round_log"][0]["names_capped"]) == {"base", "gold", "good", "bad"}, s["round_log"]


NAMES60 = "".join("v%02d = %d\n" % (i, i) for i in range(60))
PRINT60 = "    for i in range(60):\n        print(\"NameError: name 'v%02d' is not defined\" % i)\n"


def test_v3_c1_grade_reads_every_missing_name():
    # V3-C1 in python -m ghostrepo grade, which has the whole output: 60 names a file of the
    # reconstruction defines (no gap), then the import of a module it lacks. The runner's 50 held
    # the names alone, and grade gave "fail" where the real run passes
    py = sys.executable
    if not _has_pytest(py):
        pytest.skip("no pytest for " + py)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        ghost = Path(d) / "ghost"
        _write(ghost, {"tests/names.py": NAMES60,
                       "tests/test_x.py": "def test_x():\n" + PRINT60 + "    import c1helpers\n    assert c1helpers.E\n"})
        rc, got = _grade_cli(ghost, py)
        assert (rc, got["verdict"]) == (3, "abstain"), got
        assert "undef_out nomod:c1helpers" in got["hit_examples"] and "module c1helpers" in got["needs"], got
        _write(ghost, {"c1helpers.py": "E = 1\n"})
        assert _grade_cli(ghost, py)[1]["verdict"] == "pass"


def test_dyn_runs_grader_gives_a_verdict_on_a_run_whose_missing_module_comes_after_50_names(tmp_path, py):
    # V3-C1 in dyn_run (open): its grader reads the runner's 50 names, which 60 names the regime
    # defines (none unresolved) fill, and the missing module after them goes unread; without them
    # the same run gets no verdict
    files = {"helpers.py": "E = 1\n", "tests/names.py": NAMES60}
    world = {"lines": {}, "lengths": {}, "exists": set()}
    noise = "for i in range(60):\n    print(\"NameError: name 'v%02d' is not defined\" % i)\n"
    code = "import helpers\nprint('import ok', helpers.E)\n"
    want, out, hits, verdict = _dyn_grade(tmp_path / "a", py, files, world, code)
    assert want == "import ok 1" and not verdict
    want, out, hits, verdict = _dyn_grade(tmp_path / "b", py, files, world, noise + code)
    assert want.endswith("import ok 1") and "No module named 'helpers'" in out and verdict


FROM_EXTRA = "from mypkg import extra\nprint('import ok', extra.E)\n"
# a module of the trace that defines a name ``extra`` (runner.unresolved takes it for an answer)
TOOLS = "def extra():\n    return 0\n"


def _from_extra(layout, defined):
    pre = "lib/" if layout == "lib" else ""
    tracked = {pre + "mypkg/__init__.py": "X = 1\n", pre + "mypkg/extra.py": "E = 1\n"}
    lines = {pre + "mypkg/__init__.py": {1: "X = 1"}}
    if defined:
        tracked[pre + "mypkg/tools.py"] = TOOLS
        lines[pre + "mypkg/tools.py"] = {1: "def extra():", 2: "    return 0"}
    world = {"lines": lines, "lengths": {p: len(v) for p, v in lines.items()}, "exists": set(lines)}
    if pre:  # lib listed (it holds mypkg alone), as the import system lists it; mypkg not
        world.update(dirs_exist={"lib", "lib/mypkg"}, complete_dirs={"lib"}, known_absent=set())
    return tracked, world, ["lib"] if pre else []


@pytest.mark.parametrize("layout, defined", [("lib", False), ("lib", True), ("root", True)])
def test_v3_c7_from_import_of_a_submodule_the_reconstruction_lacks_gets_no_silent_verdict(tmp_path, monkeypatch, py,
                                                                                         layout, defined):
    # V3-C7: from mypkg import extra, of a submodule no trace showed, fails with "cannot import name
    # 'extra' from 'mypkg'": ask_run asked for the name alone, the owner found no definition of it
    # and said it is gone, and with nothing logged below lib the next round gave "fail" (real:
    # pass). Where a module of the trace defines a name extra, runner.unresolved took that for an
    # answer and nothing was asked, in any layout (the root's nomodule record is of the any tier)
    tracked, world, roots = _from_extra(layout, defined)
    res = _hooks_task(tmp_path, monkeypatch, py, tracked, world, FROM_EXTRA, roots=roots)
    _no_silent_verdict(res)
    asked = {q for s in res["starts"].values() for r in s["round_log"] for q in r["request_sample"]}
    assert "('module', 'mypkg.extra')" in asked, asked


def test_v3_c7_a_name_a_package_of_the_tree_lacks_is_a_missing_module_where_no_module_has_it(tmp_path):
    _write(tmp_path / "t", {"lib/mypkg/__init__.py": "", "lib/plain.py": "", "lib/ns/a.py": "", "lib/mypkg/there.py": ""})
    _write(tmp_path / "r", {"lib/mypkg/__init__.py": "", "lib/mypkg/removed.py": ""})
    t, r = str(tmp_path / "t"), str(tmp_path / "r")
    names = ["mod:mypkg:extra", "mod:mypkg:there", "mod:plain:extra", "mod:ns:sub", "mod:mypkg:removed",
             "name:extra", "nomod:other", "mod:absent:extra", "mod:mypkg:extra"]
    # a package's (or a namespace package's) name with no module of it in the tree, nor in the
    # reconstruction before the patch (removed.py: the patch removed it, as the real run's does)
    assert ask.submodules_missing(names, t, r, ["lib"]) == ["nomod:mypkg.extra", "nomod:ns.sub"]
    assert ask.submodules_missing(names, t, None, ["lib"]) == ["nomod:mypkg.extra", "nomod:ns.sub",
                                                                "nomod:mypkg.removed"]
    assert ask.submodules_missing(names, t, r, []) == []  # (lib not on the path)


def test_v3_c7_each_answer_drops_only_its_own_kind():
    # a module said to be gone answers no name, and a name said to be defined nowhere answers no
    # module: a top-level module extra.py defines no name extra (before, each answered the other)
    un = ["nomod:extra", "mod:mypkg:extra", "name:extra", "nomod:mypkg.extra", "obj:T:extra"]
    assert ask.drop_answered([], un, {"mod:extra"})[1] == un[1:]
    assert ask.drop_answered([], un, {"extra"})[1] == ["nomod:extra", "nomod:mypkg.extra"]
    assert ask.drop_answered([], un, {"mod:mypkg.extra"})[1] == un[:3] + un[4:]


def test_v3_c7_grade_asks_for_the_submodule():
    # V3-C7 in python -m ghostrepo grade: the root's nomodule record is of the any tier, and the
    # name extra that tools.py defines took the place of the module: grade gave "fail"
    py = sys.executable
    if not _has_pytest(py):
        pytest.skip("no pytest for " + py)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        ghost = Path(d) / "ghost"
        _write(ghost, {"mypkg/__init__.py": "X = 1\n", "mypkg/tools.py": TOOLS,
                       "tests/test_x.py": "def test_x():\n    from mypkg import extra\n    assert extra.E\n"})
        rc, got = _grade_cli(ghost, py)
        assert (rc, got["verdict"]) == (3, "abstain") and "module mypkg.extra" in got["needs"], got
        _write(ghost, {"mypkg/extra.py": "E = 1\n"})
        assert _grade_cli(ghost, py)[1]["verdict"] == "pass"


@pytest.mark.parametrize("layout", ["lib", "root"])
def test_dyn_runs_grader_gives_a_verdict_on_from_import_of_a_submodule_whose_name_is_defined(tmp_path, py, layout):
    # V3-C7 in dyn_run (open): a regime whose world has mypkg and a module that defines a name
    # extra, and a run that imports the submodule mypkg.extra with from-import. runner.unresolved
    # takes the definition for an answer, and the root's nomodule record is of the any tier: the
    # grader gives the run its verdict. Where no module defines extra, it gives none
    tracked, world, roots = _from_extra(layout, True)
    want, out, hits, verdict = _dyn_grade(tmp_path / "a", py, tracked, world, FROM_EXTRA, roots)
    assert want == "import ok 1" and "cannot import name 'extra'" in out and verdict
    tracked, world, roots = _from_extra(layout, False)
    assert not _dyn_grade(tmp_path / "b", py, tracked, world, FROM_EXTRA, roots)[3]


VENDOR = {"vendor/attrs-21.4.0/vattr/__init__.py": "X = 1\n", "vendor/attrs-21.4.0/LICENSE": "MIT\n"}
VENDOR_CODE = ("import sys\nsys.path.insert(0, 'vendor/attrs-21.4.0')\n"
               "try:\n    import vattr\n    print('import ok', vattr.X)\nexcept ImportError:\n    print('import failed')\n")
PLUGINS = {"pkg/__init__.py": "", "pkg/venv/__init__.py": "", "pkg/venv/plugins.d/plug.py": "P = 1\n"}
PLUGINS_CODE = ("import sys\nsys.path.insert(0, 'pkg/venv/plugins.d')\n"
                "try:\n    import plug\n    print('import ok', plug.P)\nexcept ImportError:\n    print('import failed')\n")


@pytest.mark.parametrize("case", ["vendor", "plugins"])
def test_v3_c4_a_module_below_a_dotted_directory_a_test_puts_on_the_path_gets_no_silent_verdict(tmp_path, monkeypatch,
                                                                                               py, case):
    # V3-C4: importable_path took no path through a directory whose name has a dot for one a run can
    # import, so a package a trace listed in vendor/attrs-21.4.0 (vattr: a name no environment
    # here provides, as attr is), or a module known by name in
    # pkg/venv/plugins.d, was not asked for before the runs, and its caught import failed with
    # nothing logged: gold and good got "fail" (real: pass)
    if case == "vendor":
        world = {"lines": {}, "lengths": {}, "exists": {"vendor/attrs-21.4.0/vattr", "vendor/attrs-21.4.0/LICENSE"}}
        res = _hooks_task(tmp_path, monkeypatch, py, VENDOR, world, VENDOR_CODE)
        _no_silent_verdict(res, asked=["vendor/attrs-21.4.0/vattr"])
    else:
        world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0},
                 "exists": {"pkg/__init__.py", "pkg/venv/plugins.d/plug.py"}}
        res = _hooks_task(tmp_path, monkeypatch, py, PLUGINS, world, PLUGINS_CODE)
        _no_silent_verdict(res, asked=["pkg/venv/plugins.d/plug.py"])


def test_v3_c4_a_path_is_importable_where_its_last_part_is_a_modules_name():
    imp = ask.importable_path
    assert imp("vendor/attrs-21.4.0/attr") and imp("pkg/venv/plugins.d/plug.py") and imp("src/pkg/mod.py")
    assert imp("lib/mypkg") and imp("a.b/c/__init__.py")
    assert not imp("data/table.csv") and not imp("pkg/mod.pyc") and not imp("pkg/__pycache__/mod.py")
    assert not imp("vendor/attrs-21.4.0") and not imp("docs/conf.d")


# --- the check of these fixes: measures and texts -------------------------------------------------


def _round(k, builds=1, capped=()):
    return {"round": k, "unbuilt_builds": builds, "names_capped": list(capped)}


def _start(rounds, verdict_rounds, unresolved=(), start=0.0):
    labels = {lab: {"verdict": True, "real": True, "frac_bytes": start + 0.1, "round": k}
              for lab, k in verdict_rounds.items()}
    return {"start": {"frac_bytes": start}, "rounds": len(rounds), "final_frac_bytes": start + 0.1,
            "unresolved": list(unresolved), "labels": labels, "round_log": rounds}


def test_v3_m1_the_owners_answers_count_those_before_the_runs():
    # V3-M1: answers taken before a round's runs (ask_unbuilt) are in no round, so rounds_saved
    # credited the trace start with them. The empty start gave its verdict in round 2 after one
    # answer after the runs; the trace start in round 1, after 3 answers before them (4 builds)
    import analyze_ask

    empty = _start([_round(1), _round(2)], {"base": 2, "c1": 2})
    trace = _start([_round(1, builds=4)], {"base": 1, "c1": 1}, start=0.05)
    assert (analyze_ask.last_answers(empty), analyze_ask.last_answers(trace)) == (1, 3)
    # (no builds recorded)
    assert analyze_ask.last_answers(_start([{"round": 1}], {"c1": 1})) is None
    tv = analyze_ask.summarize([{"instance_id": "a", "starts": {"empty": empty, "trace_f0": trace}}])["trace_vs_empty"]
    assert (tv["rounds_saved_median"], tv["tasks_trace_needs_fewer_rounds"]) == (1, 1)
    assert (tv["answers_saved_median"], tv["tasks_trace_needs_fewer_answers"]) == (-2, 0)
    assert tv["tasks_answers_unrecorded"] == 0
    t = _flat(_text("results/ask_protocol.md"))
    assert "A round counts the rounds of runs" in t and "(`answers_saved_median`, `tasks_trace_needs_fewer_answers`" in t


def test_v3_c1_the_starts_a_capped_run_left_without_a_verdict_are_counted():
    import analyze_ask

    s = _start([_round(1, capped=["c1", "base"]), _round(2, capped=["c1"])], {"base": 1}, unresolved=["c1"])
    cs = analyze_ask.candidate_summary([("a", s, "empty")])
    assert cs["names_capped_starts"] == 1 and cs["not_full_starts"][0]["last_names_capped"] == ["c1"]
    t = _flat(_text("results/ask_protocol.md"))
    assert "(`names_capped_starts`)" in t and "(`last_names_capped`)" in t


def test_reruns_not_counted_the_reruns_are_counted_by_pair_kept_and_by_outcome():
    # reruns-not-counted: validation_reruns had no reader
    import analyze_ask

    def rec(iid, kept, starts):
        d = {"instance_id": iid, "validation_reruns": {"kept": kept, "discriminates": [False, kept > 0, kept > 0],
                                                       "rc": [[1, 0]] * 3, "no_truth": [["", "stopped"]] + [["", ""]] * 2}}
        return dict(d, starts={"empty": {}}) if starts else dict(d, not_reproduced=["base"])

    got = analyze_ask.reruns_summary([rec("a", 1, True), rec("b", 0, False), {"instance_id": "c"}])
    assert (got["tasks"], got["by_kept"], got["graded"], got["left_out"]) == (2, {"0": 1, "1": 1}, 1, 1)
    assert got["by_task"]["a"]["no_truth"][0] == ["", "stopped"] and got["by_task"]["b"]["not_reproduced"] == ["base"]
    assert "(`validation_reruns`" in _flat(_text("results/ask_protocol.md"))


def test_m3_a_first_pair_whose_outcomes_tell_base_from_gold_is_kept_as_dyn_run_keeps_it(tmp_path, monkeypatch):
    # M3-rule-not-dyn_run: ask_run took a pair whose gold run was stopped for one that does not tell
    # base from gold and ran the pair twice more; dyn_run confirms on the outcomes alone, keeps
    # that pair, and leaves the task out on its stopped gold run
    import test_fix2_artifacts as T
    from test_ask_scale_review import _fake_task

    seen = {"gold": 0}

    class StoppedGoldOnce(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            core = os.path.join(tree, "acme", "core.py")
            if not os.path.exists(os.path.join(tree, ".ghost_unmade")) and os.path.isfile(core) \
                    and b"X = 2" in open(core, "rb").read() and patchfail is None:
                seen["gold"] += 1
                if seen["gold"] == 1:
                    r["rc"] = "timeout"
            return r

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, StoppedGoldOnce)
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert "validation_reruns" not in res and res["real_stopped"] == ["gold"], res
    assert res["not_reproduced"] == ["gold"] and "starts" not in res


def test_emptied_unlisted_gold_and_the_stall_texts_name_every_condition():
    # emptied-unlisted-gold: ask_run asks for the listings of directories the gold patch empties
    # too; step2-list-incomplete: a run is listed as stalled only with no record past the 5,000
    # kept
    assert "(a candidate's, or the gold patch)" in _flat(ask.emptied_unlisted.__doc__)
    assert "(a candidate's, or the gold patch)" in _flat(_text("scripts/ask_run.py"))
    for rel in ("scripts/ask_run.py", "docs/method.md", "results/ask_protocol.md"):
        t = _flat(_text(rel))
        assert "past the 5,000" in t and "past the 50" in t, rel


def test_v3_n1_unbuilt_modules_says_who_uses_it():
    assert "kept for them" in _flat(ask.unbuilt_modules.__doc__)


def test_gitignore_partials_the_partial_inputs_are_ignored():
    if not os.path.isdir(os.path.join(ROOT, ".git")) and not os.path.isfile(os.path.join(ROOT, ".git")):
        pytest.skip("not a git checkout")
    paths = ["AUDIT_ASK.partial/x.json", "results/ask_tasks.json.partial", "TASKS_ASK.partial/x.pkl"]
    p = subprocess.run(["git", "check-ignore", "--no-index", *paths], cwd=ROOT, capture_output=True, text=True)
    assert p.stdout.split() == paths


@pytest.mark.skipif(not (shutil.which("sha256sum") and shutil.which("sed") and shutil.which("bash")),
                    reason="the protocol's check needs bash, sed and sha256sum")
def test_sha256_forms_the_freeze_check_reads_a_record_as_sed_and_sha256sum_read_it(tmp_path):
    # sha256-forms: three of 34 records the check read otherwise than sed and sha256sum -c: CRLF
    # line ends (sed finds no line "sha256:"), a line of one space before one of two (the reversed
    # form, whose name then starts at once), and an escaped name with an escape it does not know
    # (\q).
    # The rest: records drawn at random, with a fixed seed, from the forms these take
    import hashlib
    import random

    files = {"a.txt": b"a\n", " a.txt": b"sp\n", "a\\q.txt": b"q\n", "*a.txt": b"st\n", "c\rd": b"cr\n"}
    for f, b in files.items():
        (tmp_path / f).write_bytes(b)
    h = {f: hashlib.sha256(b).hexdigest() for f, b in files.items()}
    fixed = [f"sha256:\r\n  {h['a.txt']}  a.txt\r\n\r\n".encode(),
             f"sha256:\n  {h['a.txt']} a.txt\n  {h['a.txt']}  a.txt\n\n".encode(),
             f"sha256:\n  \\{h['a.txt']}  a\\q.txt\n  {h['a.txt']}  a.txt\n\n".encode(),
             f"sha256:\n  {h['a.txt']}  a.txt\r\n\n".encode()]
    rng = random.Random(20261223)

    def line():
        f = rng.choice(sorted(files))
        d = rng.choice([h[f], h[f], h[f].upper(), "0" * 64, h[f] + "0"])
        lead = rng.choice(["  ", "  ", " ", "\t", "   ", ""])
        k = rng.randrange(6)
        if k == 0:
            body = f"SHA256 ({f}) = {d}"
        elif k == 1:
            body = "\\" + d + rng.choice(["  ", " ", " *"]) + f.replace("\\", "\\\\").replace("\r", "\\r")
        elif k == 2:
            body = "# " + d
        else:
            body = d + rng.choice(["  ", " ", " *", "\t", "   "]) + f
        return lead + body + rng.choice(["", "", "\r", " "])

    def record():
        out = ["Freeze", ""]
        for _ in range(rng.randrange(1, 3)):
            out.append(rng.choice(["sha256:", "sha256:", "sha256:\r", " sha256:"]))
            out += [line() for _ in range(rng.randrange(0, 4))]
            out.append(rng.choice(["", "", "\r"]))
        nl = rng.choice(["\n", "\n", "\r\n"])
        return (nl.join(out) + nl).encode()

    cwd = os.getcwd()
    got = []
    for k, text in enumerate(fixed + [record() for _ in range(80)]):
        (tmp_path / f"f{k}.txt").write_bytes(text)
        os.chdir(tmp_path)
        try:
            ours = not ask_run.sha256_mismatches(f"f{k}.txt")
        finally:
            os.chdir(cwd)
        got.append((text, ours, _sed_check(tmp_path, f"f{k}.txt") == 0))
    assert [g for g in got if g[1] != g[2]] == []
    assert [g[1] for g in got[:4]] == [False, False, True, True]
    assert {g[1] for g in got[4:]} == {True, False}  # (the draw holds records of each outcome)


def test_opening_rule_without_run_the_second_set_is_run_without_the_changes_too():
    # opening-rule-without-run: the protocol said the second set is reported with and without a
    # change made after the frozen commit, and not how the run without it is made
    t = _flat(_text("results/ask_protocol.md"))
    assert "`ASK_OUT2_STEP1/`" in t and "git worktree add" in t and "f2310ba" in t
    assert "python scripts/analyze_ask.py ASK_OUT2_STEP1/ ask2_step1.json OUT_HELDOUT2/" in t


def test_the_protocol_lists_the_changes_after_the_check_of_the_fixes():
    t = _flat(_text("results/ask_protocol.md"))
    for f in ("(V3-C1:", "(V3-C7:", "(V3-C4:", "(V3-M1:", "(V3-N1)", "(M3-rule-not-dyn_run:",
              "(opening-rule-without-run:", "(step2-list-incomplete:", "(reruns-not-counted:", "(tasks-stop-windows:",
              "(sha256-forms:", "(interrupted-docstring)", "(emptied-unlisted-gold)", "(gitignore-partials)"):
        assert f in t, f
    assert "(`unbuilt`, item 4) and the starts whose last round's build still lacked a path (`unbuilt_left`" in t
    assert "no record past the 5,000 the runner keeps); else its listing is asked for (F7:" in t
    assert "(`Oracle.absent_names`, `Oracle._locate`)" in t


def test_dyn_runs_grader_gives_a_verdict_on_a_package_below_a_dotted_directory_on_the_path(tmp_path, py):
    # V3-C4 in dyn_run (open): a trace regime whose trace listed vendor/attrs-21.4.0 (vattr known
    # only by name), and a test that puts that directory on sys.path; the caught import fails
    # with nothing logged, and the grader gives the run its verdict
    world = {"lines": {}, "lengths": {}, "exists": {"vendor/attrs-21.4.0/vattr", "vendor/attrs-21.4.0/LICENSE"}}
    want, out, hits, verdict = _dyn_grade(tmp_path, py, VENDOR, world, VENDOR_CODE)
    assert (want, out, hits, verdict) == ("import ok 1", "import failed", [], True)


def test_v3_c1_a_run_whose_names_reach_50_is_no_emptied_dir_stall(tmp_path, monkeypatch):
    # V3-C1: a run whose missing names reach the 50 the runner reads may lack a missing module it
    # reported after them, which an answer reaches: it is not listed as stalled by a directory its
    # patch emptied (emptied_dir_stalls), even where every record it kept came of that directory.
    # Every run in a reconstruction reports 50 names acme/names.py defines (answered: no request),
    # and the copy of gooddel, whose patch empties data/sub, lists data (review 2's NEW-R1)
    import analyze_ask
    import test_fix2_artifacts as T

    from test_ask_scale_review2 import DEL

    names_py = "".join("v%02d = %d\n" % (i, i) for i in range(50))
    monkeypatch.setattr(T, "TRACKED", dict(T.TRACKED, **{"data/a.csv": "a\n", "data/sub/only.txt": "x\n",
                                                          "acme/names.py": names_py}))

    class ListEnv(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            if os.path.exists(os.path.join(tree, ".ghost_unmade")) and patchfail is None:
                complete = set(open(os.path.join(tree, ".ghost_complete_dirs")).read().split()) \
                    if os.path.exists(os.path.join(tree, ".ghost_complete_dirs")) else set()
                if "data" not in complete:
                    r["hit_lines"] = ["dirgap data"]
                    r["hits"] = {"dirgap": 1}
                r["missing_names"] = ["name:v%02d" % i for i in range(50)]
            return r

    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", ListEnv)
    monkeypatch.setattr(ask_run, "MAX_ROUNDS", 6)
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    lines = {i + 1: ln for i, ln in enumerate(names_py.splitlines())}
    world = {"lines": {"acme/core.py": {1: "X = 1"}, "data/sub/only.txt": {1: "x"}, "data/a.csv": {1: "a"},
                       "acme/names.py": lines},
             "lengths": {"acme/core.py": 1, "data/sub/only.txt": 1, "data/a.csv": 1, "acme/names.py": 50},
             "exists": ["acme/core.py", "data/sub/only.txt", "data/a.csv", "acme/names.py"]}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False), (T.GOLD + DEL, "gooddel", True))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h != "bad"} for h in ("good", "bad", "gooddel")]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    s = res["starts"]["trace_f0"]
    assert s["labels"] == {} and "gooddel" in s["unresolved"], (s["labels"], s["round_log"])
    last = s["round_log"][-1]
    assert last["emptied_dir_stalls"] == [] and "gooddel" in last["names_capped"], last
    c = analyze_ask.candidate_summary([("acme__acme-1", s, "trace_f0")])
    assert (c["emptied_dir_starts"], c["names_capped_starts"]) == (0, 1), c
    (e,) = c["not_full_starts"]
    assert e["last_emptied_dir_stalls"] == [] and "gooddel" in e["last_names_capped"], e
