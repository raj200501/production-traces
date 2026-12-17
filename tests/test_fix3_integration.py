"""Regression tests for what the review of the merge of the last three reviews before the held-out
freeze found (the build, ``test_f2_builder_review.py``; the grading consumers,
``test_f2_consumers_review.py``; how tests are run, ``test_f2_supervision.py``; merged at 897b168).
Each test of a finding fails on the merge.

The build. A directory whose entries are unknown (one an owner's listing named, ``open_dirs``, or a
path known only to exist that a file copied in below it made) is made, and imported as an empty
namespace package: a lookup on it logged nothing, where the real package may define the name. It is
listed now as a package whose ``__init__.py`` is unknown, as one that holds Python files is. An
import that failed where the reconstruction does not know what is there (at a path known only by
name, or below a directory whose entries are unknown), which a program may catch, logged nothing at
the main tier: it logs ``pathgap`` now. A directory listed through a descriptor (``os.fwalk``,
``os.scandir(fd)``) logged nothing, and the verifier footprint did not record the listing.

The consumers. ``heldout_report.py`` listed a task whose real base or gold run the harness stopped
among the tasks that do not reproduce, and took the record of a task process that died (stage
``worker_died``) for a result, and for a harness error. ``analyze_dyn.py`` dropped a regime whose
every task it left out with nothing recorded, and failed drawing its figure when no regime had a
task to grade. ``analyze_ask.py`` dropped the records of the tasks it does not summarize.

The tests that stop processes with signals failed when the suite was started under ``nohup`` or as
a background job: it handed its ignored signals down, and dyn_run keeps a signal ignored at its
start ignored."""

import json
import os
import signal
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze_dyn as A  # noqa: E402
import dyn_run  # noqa: E402
import heldout_report as H  # noqa: E402
from ghostrepo.ghost import GhostRepo, write_unknown_inits  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, SITE_EXTRA, SITECUSTOMIZE, TaskEnv  # noqa: E402
from test_f2_supervision import F2P, scripted  # noqa: E402,F401 (scripted: dyn_run's own records)

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


def _write(root, files):
    for p, t in files.items():
        f = os.path.join(str(root), p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "wb" if isinstance(t, bytes) else "w") as fh:
            fh.write(t)


def _env(tmp_path, root, **extra):
    site = tmp_path / "site"
    if not site.exists():
        site.mkdir()
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE + SITE_EXTRA)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_", "VIRTUAL_ENV"))}
    env.update(PYTHONPATH=os.pathsep.join([str(site), str(root)]), GHOST_ROOT=str(root),
               GHOST_HIT_LOG=str(tmp_path / "hits.log"), PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def _run(py, tmp_path, root, script, *args, **extra):
    """Run ``script`` in ``root`` with the reconstruction's hooks: (the process, its hit log's records)."""
    log = tmp_path / "hits.log"
    if log.exists():
        log.unlink()
    (root / "t.py").write_text(script)
    r = subprocess.run([py, "t.py", *args], cwd=str(root), env=_env(tmp_path, root, **extra), capture_output=True,
                       text=True, timeout=600)
    return r, sorted(set(log.read_text().splitlines())) if log.exists() else []


def _main(hits):
    return [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN]


# --- a directory whose entries are unknown imports as a package whose __init__.py is unknown ------

PLUGINS = "NAME = 'real'\n\n\ndef load():\n    return 1\n"
REAL = {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n", "plugins/__init__.py": PLUGINS,
        "plugins/extra.py": "X = 1\n", "plugins/logo.png": PNG}
SEEN = {"pkg/__init__.py": {}, "pkg/core.py": {1: "def f():", 2: "    return 1"}}  # what a trace printed


def _world(exists=(), **kw):
    w = {"lines": {p: dict(d) for p, d in SEEN.items()}, "lengths": {p: len(d) for p, d in SEEN.items()},
         "exists": set(SEEN) | set(exists)}
    w.update(kw)
    return w


LOOKUP = ("import os, sys\n"
          "sys.path.insert(0, os.getcwd())\n"
          "import plugins\n"
          "print(hasattr(plugins, 'load'), getattr(plugins, 'NAME', None), getattr(plugins, '__file__', None) is not None)\n")


@pytest.mark.parametrize("how", ["named by an owner's listing", "made by a file copied below it"])
def test_a_directory_whose_entries_are_unknown_imports_as_a_package_whose_init_is_unknown(tmp_path, py, how):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, REAL)
    if how == "named by an owner's listing":
        # ask.disclose's answer to a listing of the root names the directory: made, entries unknown
        world, binary = _world(open_dirs={"plugins"}), []
    else:
        # `ls` showed the name; a binary file, which every regime has whole, lies below it
        world, binary = _world(exists={"plugins"}), ["plugins/logo.png"]
    g = dyn_run.write_regime(str(dst), str(real), world, set(), [], binary)
    assert "plugins" in g.unmade and (dst / "plugins").is_dir() and not (dst / "plugins" / "__init__.py").exists()
    assert "plugins" in (dst / ".ghost_nsdirs").read_text().split()
    r, hits = _run(py, tmp_path, real, LOOKUP)
    assert r.stdout.split() == ["True", "real", "True"], r.stderr
    r, hits = _run(py, tmp_path, dst, LOOKUP)
    assert r.stdout.split()[:2] == ["False", "None"], r.stderr
    # the reconstruction answers differently: each lookup the real __init__.py may answer is logged
    assert {h.split()[0] for h in _main(hits)} >= {"undef", "nsinit"}, hits


# --- a failed import where the reconstruction does not know what is there ---------------------

CAUGHT = ("import os, sys\n"
          "sys.path.insert(0, os.getcwd())\n"
          "for name in sys.argv[1:]:\n"
          "    try:\n"
          "        __import__(name)\n"
          "        print(name, 'imported')\n"
          "    except ImportError:\n"
          "        print(name, 'ImportError')\n")


@pytest.mark.parametrize("world, name, main", [
    (_world(exists={"plugins"}), "plugins", ["pathgap plugins"]),  # `ls` showed the name: it may be a package
    # a module of a directory an owner's listing named (importing the directory, a package whose
    # __init__.py is unknown, is logged too)
    (_world(open_dirs={"plugins"}), "plugins.extra", ["nsinit plugins", "pathgap plugins"]),
])
def test_a_caught_import_where_the_reconstruction_does_not_know_what_is_there_is_a_gap(tmp_path, py, world, name, main):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, REAL)
    dyn_run.write_regime(str(dst), str(real), world, set(), [], [])
    r, hits = _run(py, tmp_path, real, CAUGHT, name)
    assert r.stdout.split() == [name, "imported"], r.stderr
    r, hits = _run(py, tmp_path, dst, CAUGHT, name)
    assert r.stdout.split() == [name, "ImportError"], r.stderr
    assert _main(hits) == main, hits


def test_a_caught_import_of_what_the_reconstruction_knows_is_not_there_is_no_gap(tmp_path, py):
    # an optional dependency; a module missing from a directory known whole; a top-level name below
    # a directory known only by name (src), which every failed import of an optional dependency
    # would otherwise be
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, dict(REAL, **{"src/tool/__init__.py": ""}))
    dyn_run.write_regime(str(dst), str(real), _world(exists={"src"}, complete_dirs={"pkg"}), set(), [], [])
    names = ["an_optional_dependency", "pkg.speedups", "tool"]
    r, hits = _run(py, tmp_path, dst, CAUGHT, *names)
    assert r.stdout.split() == [x for n in names for x in (n, "ImportError")], r.stderr
    assert _main(hits) == [], hits


# --- a listing through a descriptor ---------------------------------------------------------------

LISTINGS = {
    "os.fwalk": "names = sorted(f for _, _, fs, _ in os.fwalk('data') for f in fs)\n",
    "os.listdir(fd)": "fd = os.open('data', os.O_RDONLY)\nnames = sorted(os.listdir(fd))\nos.close(fd)\n",
    "os.scandir(fd)": ("fd = os.open('data', os.O_RDONLY)\n"
                       "with os.scandir(fd) as it:\n    names = sorted(e.name for e in it)\nos.close(fd)\n"),
}
DATA = {"pkg/__init__.py": "", "data/a.csv": "1\n", "data/b.csv": "2\n"}


def _data_ghost(tmp_path):
    real, ghost = tmp_path / "real", tmp_path / "ghost"
    _write(real, DATA)
    # a trace saw data/a.csv and pkg listed whole: the reconstruction knows data only in part
    g = GhostRepo.from_world({"pkg/__init__.py": {}, "data/a.csv": {1: "1"}}, {"pkg/__init__.py": 0, "data/a.csv": 1},
                             {"pkg/__init__.py", "data/a.csv"}, complete_dirs={"pkg"})
    g.write(str(ghost))
    write_unknown_inits(str(ghost))
    return real, ghost


@pytest.mark.parametrize("how", sorted(LISTINGS))
def test_a_listing_through_a_descriptor_of_a_directory_known_in_part_is_a_gap(tmp_path, py, how):
    real, ghost = _data_ghost(tmp_path)
    script = "import os\n" + LISTINGS[how] + "print(names)\n"
    r, hits = _run(py, tmp_path, real, script)
    assert r.stdout.strip() == "['a.csv', 'b.csv']", r.stderr
    r, hits = _run(py, tmp_path, ghost, script)
    assert r.stdout.strip() == "['a.csv']", r.stderr
    assert _main(hits) == ["dirgap data"], hits


def test_rmtree_and_a_listing_through_a_descriptor_of_a_directory_known_whole_are_no_gap(tmp_path, py):
    # shutil.rmtree lists through a descriptor what it removes, whatever it finds: gone in the real
    # repository too
    real, ghost = _data_ghost(tmp_path)
    script = ("import os, shutil\n"
              "os.makedirs('build/x')\n"
              "open('build/x/f.txt', 'w').close()\n"
              "shutil.rmtree('build')\n"
              "shutil.rmtree('data')\n"
              "print(sorted(f for _, _, fs, _ in os.fwalk('pkg') for f in fs), os.path.exists('data'))\n")
    r, hits = _run(py, tmp_path, ghost, script)
    assert r.stdout.strip() == "['__init__.py'] False", r.stderr
    # (os.makedirs probes build first, which comes out the same either way since
    # test_fix12r2c_holes: noted; making build/x, which the real repository may hold, fails there
    # where it is: a data gap)
    assert _main(hits) == ["datagap build/x"], hits


def test_the_footprint_records_a_listing_through_a_descriptor(tmp_path, py):
    real, _ = _data_ghost(tmp_path)
    log = tmp_path / "open.log"
    r, _ = _run(py, tmp_path, real, "import os\n" + LISTINGS["os.fwalk"] + "print(names)\n", GHOST_OPEN_LOG=str(log))
    assert r.stdout.strip() == "['a.csv', 'b.csv']", r.stderr
    assert "D data" in TaskEnv.open_records(str(log))


# --- the report: stopped real runs and task processes that died ---------------------------------

def test_the_report_counts_a_stopped_real_run_and_a_dead_task_process_apart(scripted, tmp_path, monkeypatch):
    monkeypatch.setattr(dyn_run, "WORK", str(tmp_path / "work"))
    out = tmp_path / "out"
    out.mkdir()
    # dyn_run's own records: a task graded, one whose base run passes the fail-to-pass test (it does
    # not reproduce), and two whose real base or gold run the harness stopped
    for iid, script in (("acme__ok-1", {}), ("acme__norepro-1", {"base": (0, {F2P: "PASSED"})}),
                        ("acme__base-1", {"base": ("timeout", {})}),
                        ("acme__gold-1", {"gold": ("timeout", {F2P: "PASSED"})})):
        res = scripted(script)
        dyn_run.write_result(str(out / (iid + ".json")), dict(res, instance_id=iid, repo="acme/acme"))
    # a task whose process the OOM killer took
    assert dyn_run._worker_died((str(tmp_path / "acme__died-1.pkl"), str(out), 1.0), -signal.SIGKILL) \
        == "acme__died-1: worker_died (signal SIGKILL)"
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps(["acme__ok-1", "acme__norepro-1", "acme__base-1", "acme__gold-1", "acme__died-1",
                               "acme__lost-1"]))
    r = H.report(str(out), str(ids))
    tk, tl = r["tasks"], r["task_list"]
    assert (tk["done"], tk["not_reproduced"], tk["real_stopped"]) == (1, ["acme__norepro-1"],
                                                                      ["acme__base-1", "acme__gold-1"])
    assert (tk["worker_died"], tk["errors"], tk["other"]) == (["acme__died-1"], [], [])
    assert (tl["no_result"], tl["died"]) == (["acme__lost-1"], ["acme__died-1"])
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "heldout_report.py"), str(out), "--tasks",
                        str(ids)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert f"task list {ids}: 6 tasks, 4 with a result" in p.stdout
    assert ("NO RESULT for 1 more of the 6 listed tasks: their process died before the task finished (stage "
            "worker_died; the same command runs them again): ['acme__died-1']") in p.stdout
    assert ("1 did not reproduce ['acme__norepro-1'], 2 whose real base or gold run the harness stopped "
            "['acme__base-1', 'acme__gold-1']") in p.stdout
    assert "NOT FINISHED: 1 whose process died before the task finished" in p.stdout
    assert "harness error" not in p.stdout


# --- the analysis of the results ----------------------------------------------------------------

def test_analyze_dyn_records_a_regime_it_left_with_no_task_and_draws_no_figure_without_one(scripted, tmp_path):
    # as dyn_run's run_task writes it
    res = dict(scripted({"fp_base": ("timeout", {}), "fp_gold": ("timeout", {})}), instance_id="acme__acme-1",
               repo="acme/acme")
    assert {"base", "base_funcs", "gold", "gold_funcs"} <= set(res["footprint_degenerate"])
    fp = sorted(n for n in res["regimes"] if A.fp_footprints(n))
    assert fp
    out = tmp_path / "out"
    out.mkdir()
    (out / "acme__acme-1.json").write_text(json.dumps(res))
    script = os.path.join(ROOT, "scripts", "analyze_dyn.py")
    p = subprocess.run([sys.executable, script, str(out), str(tmp_path / "r.json")], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    s = json.loads((tmp_path / "r.json").read_text())
    assert s["excluded_degenerate_footprint"] == {n: 1 for n in fp}
    assert not set(fp) & set(s["regimes"])
    # no task to grade at all: no figure, and no failure
    none = tmp_path / "none"
    none.mkdir()
    (none / "o__x-1.json").write_text(json.dumps({"instance_id": "o__x-1", "repo": "o/x", "stage": "install",
                                                  "install_ok": False}))
    p = subprocess.run([sys.executable, script, str(none), str(tmp_path / "n.json"), "--fig", str(tmp_path / "fig")],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "no figure: no regime has a task to grade" in p.stderr


def test_analyze_ask_lists_the_tasks_it_does_not_summarize(tmp_path):
    out = tmp_path / "ask_out"
    out.mkdir()
    start = {"start": {"frac_bytes": 0.0}, "rounds": 1, "round_log": [], "unresolved": [], "patchfail": {},
             "stopped": {}, "coverage": 1.0, "facts_files": 0, "facts_bytes": 0, "silent": 0, "final_frac_bytes": 0.1,
             "labels": {"base": {"round": 1, "verdict": False, "real": False, "frac_bytes": 0.1, "hits": {}}}}
    records = [
        {"instance_id": "a__good-1", "repo": "a/good", "W_bytes": 1000, "not_applied": [], "real_stopped": [],
         "real_stopped_rc": {}, "starts": {"empty": start}, "secs": 1.0},
        {"instance_id": "a__died-1", "stage": "worker_died", "stopped_leftovers": 0,
         "error": "the task's process ended by signal SIGKILL before the task finished"},
        {"instance_id": "a__err-1", "repo": "a/err", "error": "install failed", "secs": 1.0},
        {"instance_id": "a__skip-1", "repo": "a/skip", "skipped": "install", "secs": 0.0},
        {"instance_id": "a__part-1", "repo": "a/part", "W_bytes": 1000, "starts": {"empty": start},
         "error": "Traceback: KeyError", "secs": 1.0},
    ]
    for d in records:
        (out / (d["instance_id"] + ".json")).write_text(json.dumps(d))
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "analyze_ask.py"), str(out),
                        str(tmp_path / "s.json")], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    s = json.loads((tmp_path / "s.json").read_text())
    assert (s["tasks"], s["tasks_attempted"]) == (2, 5)
    assert s["not_summarized"] == {"worker_died": ["a__died-1"], "errors": ["a__err-1"], "skipped": ["a__skip-1"],
                                   "other": []}
    assert s["errors_with_starts"] == ["a__part-1"]


# --- the signal tests, however the suite was started ----------------------------------------------

def test_the_tests_that_stop_processes_with_signals_pass_under_nohup_and_as_a_background_job(tmp_path):
    """nohup ignores a hangup and a non-interactive shell's background job ignores Ctrl-C; an
    ignored signal stays ignored across exec, and dyn_run keeps a signal ignored at its start
    ignored. Run so, six of these tests failed, five of them after waiting 60 s for a process that
    never got the signal."""
    code = ("import os, signal, sys\n"
            "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"
            "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
            "os.execv(sys.executable, [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--basetemp',\n"
            "                          sys.argv[2], '-k', 'Ctrl or ctrl_c or interrupted or hangup or nohup or '\n"
            "                          'default_signal_handlers', sys.argv[1]])\n")
    p = subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "tests", "test_f2_supervision.py"),
                        str(tmp_path / "base")], cwd=ROOT, capture_output=True, text=True, timeout=1200)
    assert p.returncode == 0, p.stdout[-4000:]
    assert " passed" in p.stdout and "deselected" in p.stdout
