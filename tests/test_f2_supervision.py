"""How the harness runs tests: the review of run supervision before the held-out freeze.

S1 an interrupted dyn_run left its runs in flight running unsupervised, and the task's next attempt
   read their records from the same hit log; S2 processes that left a run's process group outlived
   it and logged into the task's later runs; S3 a footprint run stopped by the timeout lost its trace
   and its regimes were built from what it opened; S4 a child Python that inherits an environment the
   test changed ran without the hooks and logged nothing; S5 the real candidate runs' rc was not
   recorded, and a task whose real base run timed out was graded; S6 a worker that died mid-task hung
   dyn_run and left no trace of the task; S7 runs shared /tmp, and opens relative to a directory
   descriptor were logged against the reconstruction's root; S8 a record the hooks could not write
   was dropped with nothing to show for it.
"""
import json
import os
import pickle
import signal
import subprocess
import sys
import tempfile
import textwrap
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo  # noqa: E402
from ghostrepo.runner import SIGNAL_CORE, SIGNAL_MAIN, SITE_EXTRA, TaskEnv, run_watched  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="process supervision reads /proc")


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(") ", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, IndexError):
        return False


def _gone(pid: int, secs: float = 10.0) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def _session(pid: int) -> int:
    with open(f"/proc/{pid}/stat") as fh:
        return int(fh.read().rsplit(") ", 1)[1].split()[3])


def _kill_session(sid: int) -> None:
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if _session(int(d)) == sid:
                    os.kill(int(d), signal.SIGKILL)
            except (OSError, ValueError, IndexError):
                pass


def _wait_for(path: str, secs: float = 60.0) -> None:
    t0 = time.monotonic()
    while not os.path.exists(path):
        assert time.monotonic() - t0 < secs, f"{path} never appeared"
        time.sleep(0.05)
    time.sleep(0.1)  # written whole


def _write(root, files: dict) -> None:
    for p, text in files.items():
        f = os.path.join(str(root), p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write(text)


# a module whose line 2 no trace showed: f() reaches a gap
GAP_WORLD = ({"pkg/__init__.py": {1: ""}, "pkg/mod.py": {1: "def f():", 3: "    return x + 2"}},
             {"pkg/__init__.py": 1, "pkg/mod.py": 3})


def _hooked(tmp_path, exists=(), extra=False):
    """A reconstruction with GAP_WORLD (and paths known only to exist), the hooks on its path, and
    the environment of a run in it."""
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE + (SITE_EXTRA if extra else ""))
    lines, lengths = GAP_WORLD
    GhostRepo.from_world(lines, lengths, set(lines) | set(exists)).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _hits(log) -> list:
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


def _task_env(tmp_path) -> TaskEnv:
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    env.py = sys.executable  # this Python has pytest
    return env


# --- S1: an interrupted run, and the task's next attempt -------------------------------------------

STAND_IN_WORKER = """
import os, signal, sys
sys.path.insert(0, {root!r})
from ghostrepo.runner import run_watched
if {term}:  # as dyn_run's task processes do: SIGTERM ends the process through its finally clauses
    def stop(signum, frame):
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stop)
run_watched([sys.executable, "-c", {cmd!r}], timeout=600)
"""


@pytest.mark.parametrize("sig", ["SIGINT", "SIGTERM"])
def test_a_run_watched_that_is_interrupted_stops_its_command(tmp_path, sig):
    """Ctrl-C (SIGINT to the job's process group) or SIGTERM reached the process waiting on a run:
    its kill was skipped, and the command, in a session of its own, ran on with no timeout."""
    pidfile = str(tmp_path / "test.pid")
    cmd = f"import os, time; open({pidfile!r}, 'w').write(str(os.getpid())); time.sleep(120)"
    worker = subprocess.Popen([sys.executable, "-c", STAND_IN_WORKER.format(
        root=ROOT, term=sig == "SIGTERM", cmd=cmd)], start_new_session=True)
    pid = None
    try:
        _wait_for(pidfile)
        pid = int(open(pidfile).read())
        if sig == "SIGINT":
            os.killpg(worker.pid, signal.SIGINT)  # what the terminal does on Ctrl-C
        else:
            worker.send_signal(signal.SIGTERM)
        worker.wait(timeout=60)
        assert _gone(pid), "the run's command outlived the process that ran it"
    finally:
        worker.kill()
        if pid:
            _kill_session(_session(pid)) if _alive(pid) else None


LOGGER = """import os, subprocess, sys, time

def test_pool():
    # what EXtra-data's pool does in a reconstruction: workers respawned for ever, each logging a gap
    code = ("import os, time\\n"
            "open(os.environ['F2_PIDS'], 'w').write(str(os.getpid()))\\n"
            "for i in range(3000):\\n"
            "    with open(os.environ['GHOST_HIT_LOG'], 'a') as fh:\\n"
            "        fh.write('gap /elsewhere/pool.py:6\\\\n')\\n"
            "    time.sleep(0.02)\\n")
    subprocess.Popen([sys.executable, "-c", code])
    time.sleep(120)
"""
QUIET = "def test_ok():\n    assert 1 + 1 == 2\n"


def test_the_next_attempt_of_a_task_does_not_read_the_records_of_a_run_left_in_flight(tmp_path, monkeypatch):
    """A worker killed mid-run (no clean-up at all) leaves its run going; the task's next attempt in
    the same work directory read that run's records from the hit log every run of the task shared,
    so its runs abstained (or, in the real checkout, were stopped as storms)."""
    pids = str(tmp_path / "logger.pid")
    monkeypatch.setenv("F2_PIDS", pids)
    first, second = tmp_path / "first", tmp_path / "second"
    _write(first, {"tests/test_pool.py": LOGGER})
    _write(second, {"tests/test_ok.py": QUIET})
    work = str(tmp_path / "work")
    TaskEnv(work, "unused.git", "HEAD")
    worker = subprocess.Popen([sys.executable, "-c", f"""
import sys; sys.path.insert(0, {ROOT!r})
from ghostrepo.runner import TaskEnv
env = TaskEnv({work!r}, "unused.git", "HEAD")
env.py = sys.executable
env.run_tests({str(first)!r}, ["tests/test_pool.py"], {{"tests/test_pool.py::test_pool"}}, timeout=600)
"""])
    sid = None
    try:
        _wait_for(pids)
        sid = _session(int(open(pids).read()))
        worker.kill()  # the OOM killer, or kill -9: nothing of the worker runs any more
        worker.wait()
        time.sleep(0.3)
        env = _task_env(tmp_path)
        r = env.run_tests(str(second), ["tests/test_ok.py"], {"tests/test_ok.py::test_ok"}, timeout=120)
        assert r["status"] == {"tests/test_ok.py::test_ok": "PASSED"} and r["rc"] == 0
        assert not [k for k in r["hits"] if k in SIGNAL_MAIN], r["hit_lines"][:5]
    finally:
        worker.kill()
        if sid:
            _kill_session(sid)


def _task_pickle(tmp_path, iid="acme__acme-1") -> str:
    path = str(tmp_path / (iid + ".pkl"))
    meta = {"instance_id": iid, "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "", "patch": "",
            "FAIL_TO_PASS": ["t::a"], "PASS_TO_PASS": []}
    with open(path, "wb") as fh:
        pickle.dump({"meta": meta, "trajs": []}, fh)
    return path


def test_a_task_started_again_first_stops_what_an_earlier_attempt_left_running(tmp_path, monkeypatch):
    """Before a task starts, the processes of its earlier attempts' runs (their environment names a
    hit log in the task's work directory) are stopped: left running, they load the machine, and
    under a shared hit log they logged into the new attempt."""
    work = tmp_path / "work"
    monkeypatch.setattr(dyn_run, "WORK", str(work))
    monkeypatch.setattr(dyn_run, "REPOS", str(tmp_path / "no-repos"))  # the attempt stops at its checkout
    old_log = work / "acme__acme-1" / "4242-1" / "runs" / "r1" / "hits.log"
    old_log.parent.mkdir(parents=True)
    left = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True,
                            env=dict(os.environ, GHOST_HIT_LOG=str(old_log)))
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True,
                             env=dict(os.environ, GHOST_HIT_LOG=str(work / "acme__acme-10" / "1-1" / "hits.log")))
    try:
        out = tmp_path / "out"
        out.mkdir()
        dyn_run.run_task((_task_pickle(tmp_path), str(out), 1.0))
        assert left.wait(timeout=10) is not None
        assert other.poll() is None  # another task's run (a prefix of its name is no match)
        res = json.load(open(out / "acme__acme-1.json"))
        assert "error" in res and res.get("stopped_leftovers") == 1
    finally:
        left.kill()
        other.kill()


STUB_MAIN = """
import os, signal, sys, time
sys.path.insert(0, {root!r})
sys.path.insert(0, {scripts!r})
import dyn_run


def run_task(args):
    task_file, out_dir, scale = args
    iid = os.path.basename(task_file)[:-4]
    with open(os.path.join(out_dir, iid + ".started"), "w") as fh:
        fh.write(str(os.getpid()))
    if iid == {dies!r}:
        os.kill(os.getpid(), signal.SIGKILL)  # the OOM killer
    time.sleep({secs})
    with open(os.path.join(out_dir, iid + ".json"), "w") as fh:
        fh.write('{{"instance_id": "%s", "stage": "done"}}' % iid)
    return iid + ": done"


dyn_run.run_task = run_task
dyn_run.task_python = lambda: "stub"
dyn_run.WORK = {work!r}
sys.argv = ["dyn_run.py", {tasks!r}, {out!r}, "--workers", "2"]
dyn_run.main()
"""


def _stub_main(tmp_path, dies="", secs=3.0):
    tasks, out = tmp_path / "tasks", tmp_path / "out"
    tasks.mkdir()
    out.mkdir()
    (tasks / "order.json").write_text(json.dumps(["t0", "t1", "t2", "t3"]))
    script = STUB_MAIN.format(root=ROOT, scripts=os.path.join(ROOT, "scripts"), tasks=str(tasks), out=str(out),
                              dies=dies, secs=secs, work=str(tmp_path / "work"))
    return [sys.executable, "-c", script], out


@pytest.mark.parametrize("how", ["SIGTERM", "SIGKILL", "Ctrl-C"])
def test_stopping_dyn_run_stops_the_tasks_it_runs(tmp_path, how):
    """dyn_run stopped (kill, a scheduler, the OOM killer) left its pool workers running: they
    finished their tasks, unsupervised, while a relaunch could start the same tasks. Ctrl-C reaches
    every process of the terminal's process group, so its case passed before this change too; it
    guards that the task processes, which ignore SIGINT, still stop with dyn_run."""
    cmd, out = _stub_main(tmp_path)
    main = subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL)
    started = []
    try:
        t0 = time.monotonic()
        while len(started) < 2:
            assert time.monotonic() - t0 < 60, "no task started"
            started = sorted(f for f in os.listdir(out) if f.endswith(".started"))
            time.sleep(0.05)
        time.sleep(0.3)
        {"SIGTERM": lambda: main.send_signal(signal.SIGTERM), "SIGKILL": main.kill,
         "Ctrl-C": lambda: os.killpg(main.pid, signal.SIGINT)}[how]()
        main.wait(timeout=60)
        time.sleep(4.0)  # longer than a task takes
        assert not [f for f in os.listdir(out) if f.endswith(".json")]
        for f in started:
            assert _gone(int(open(out / f).read()), 5)
    finally:
        main.kill()
        for f in started:
            try:
                os.kill(int(open(out / f).read()), signal.SIGKILL)
            except (OSError, ValueError):
                pass


def test_the_runs_of_a_task_process_get_the_default_signal_handlers(tmp_path, monkeypatch, capsys):
    """A task process takes no Ctrl-C (its supervisor stops it) and turns SIGTERM into an exit; the
    tests it runs must not inherit either. An ignored signal stays ignored across exec, and a test
    of a program's Ctrl-C handling would then fail in the real checkout and the reconstruction
    alike."""
    code = ("import signal; print(signal.getsignal(signal.SIGINT) is signal.default_int_handler, "
            "signal.getsignal(signal.SIGTERM) == signal.SIG_DFL)")
    monkeypatch.setattr(dyn_run, "run_task", lambda job: run_watched([sys.executable, "-c", code], timeout=60)[1])
    term = signal.getsignal(signal.SIGTERM)
    try:
        dyn_run.supervise([(str(tmp_path / "t0.pkl"), str(tmp_path), 1.0)], 1)
    finally:
        assert signal.getsignal(signal.SIGTERM) is term
        signal.signal(signal.SIGTERM, term)
    assert capsys.readouterr().out.split() == ["True", "True"]


# --- S2: processes that leave the run's process group ---------------------------------------------

def test_processes_that_leave_the_runs_process_group_are_stopped_with_it(tmp_path):
    """run_watched killed the command's process group only: a child started in a session of its own
    (toil's batch system starts every job so) or in a process group of its own outlived the run."""
    pidfile = str(tmp_path / "pids")
    cmd = [sys.executable, "-c", textwrap.dedent(f"""
        import os, subprocess, sys
        sleep = [sys.executable, "-c", "import time; time.sleep(120)"]
        a = subprocess.Popen(sleep, start_new_session=True)
        b = subprocess.Popen(sleep, preexec_fn=os.setpgrp, env={{"PATH": os.environ["PATH"]}})
        open({pidfile!r}, "w").write("%d %d" % (a.pid, b.pid))
    """)]
    log = str(tmp_path / "run" / "hits.log")
    try:
        rc, out = run_watched(cmd, timeout=60, hit_log=log, env=dict(os.environ, GHOST_HIT_LOG=log))
        assert rc == 0, out
        a, b = map(int, open(pidfile).read().split())
        assert _gone(a), "a child in a session of its own (its environment names the run's hit log) lived on"
        assert _gone(b), "a child in a process group of its own, in the run's session, lived on"
    finally:
        if os.path.exists(pidfile):
            for pid in map(int, open(pidfile).read().split()):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass


HELPER = """import os, subprocess, sys

def test_a():
    # a helper in a session of its own that logs a gap once the next run has started
    code = ("import os, time\\n"
            "while not os.path.exists(os.environ['F2_MARK']):\\n"
            "    time.sleep(0.05)\\n"
            "with open(os.environ['GHOST_HIT_LOG'], 'a') as fh:\\n"
            "    fh.write('gap /elsewhere/poll.py:5\\\\n')\\n")
    p = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
    open(os.environ["F2_PIDS"], "w").write(str(p.pid))
"""
MARKER = """import os, time

def test_b():
    open(os.environ["F2_MARK"], "w").close()
    time.sleep(2)
"""


def test_a_helper_left_by_one_run_does_not_log_into_the_next(tmp_path, monkeypatch):
    """A helper that outlived its run kept the hit log every run of the task shared, and its record
    landed in a later run's verdict."""
    mark, pids = str(tmp_path / "mark"), str(tmp_path / "helper.pid")
    monkeypatch.setenv("F2_MARK", mark)
    monkeypatch.setenv("F2_PIDS", pids)
    tree = tmp_path / "tree"
    _write(tree, {"tests/test_a.py": HELPER, "tests/test_b.py": MARKER})
    env = _task_env(tmp_path)
    try:
        r1 = env.run_tests(str(tree), ["tests/test_a.py"], {"tests/test_a.py::test_a"}, timeout=120)
        assert r1["status"] == {"tests/test_a.py::test_a": "PASSED"}, r1["tail"][-2000:]
        r2 = env.run_tests(str(tree), ["tests/test_b.py"], {"tests/test_b.py::test_b"}, timeout=120)
        assert r2["status"] == {"tests/test_b.py::test_b": "PASSED"}, r2["tail"][-2000:]
        assert "gap" not in r2["hits"], r2["hit_lines"]
        assert _gone(int(open(pids).read()), 1)
    finally:
        if os.path.exists(pids):
            try:
                os.kill(int(open(pids).read()), signal.SIGKILL)
            except OSError:
                pass


# --- S3, S5: dyn_run's footprint and real runs ----------------------------------------------------

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
TRACKED = {"setup.py": "", "acme/__init__.py": "", "acme/core.py": "X = 1\n", "acme/extra.py": "Y = 1\n",
           "tests/test_acme.py": ""}
HEAD = "diff --git a/acme/core.py b/acme/core.py\n--- a/acme/core.py\n+++ b/acme/core.py\n"
GOLD = HEAD + "@@ -1 +1 @@\n-X = 1\n+X = 2\n"
GOOD = HEAD + "@@ -1 +1,2 @@\n-X = 1\n+X = 2\n+Y = 3\n"
BAD = HEAD + "@@ -1 +1 @@\n-X = 1\n+X = 3\n"
F2P = "tests/test_acme.py::test_x"


class ScriptedEnv(TaskEnv):
    """The audit's environment without a venv or pytest: a run passes the test iff ``acme/core.py``
    holds the gold patch's line. ``script`` says how a kind of run ends: {kind: (rc, statuses or
    None)}, kind one of "base", "gold", "candidate" (real runs), "fp_base", "fp_gold" (footprint
    runs); statuses None means the run's own."""
    script: dict = {}

    def install(self) -> bool:
        return True

    def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
        with open(os.path.join(tree, "acme", "core.py")) as fh:
            core = fh.read()
        status = {t: "PASSED" if "X = 2" in core else "FAILED" for t in known}
        real = not os.path.exists(os.path.join(tree, ".ghost_unmade"))
        kind = ("base" if core == "X = 1\n" else "gold" if core == "X = 2\n" else "candidate") if real else "ghost"
        if trace_out:
            kind = "fp_" + kind
            with open(open_log + ".1", "w") as fh:  # what the run opened under the root
                fh.write("acme/__init__.py\nacme/core.py\n")
        rc, st = self.script.get(kind, (0 if "X = 2" in core else 1, None))
        status = status if st is None else st
        if trace_out and isinstance(rc, int) and rc >= 0:
            with open(trace_out + ".1", "w") as fh:  # the tracer's dump at exit
                json.dump({"acme/core.py": [1], "acme/__init__.py": []}, fh)
        return {"rc": rc, "secs": 0.0, "status": status, "tail": "", "hits": {}, "hit_examples": [],
                "hit_lines": [], "missing_names": []}


@pytest.fixture
def scripted(tmp_path, monkeypatch):
    repo, repos = tmp_path / "repo", tmp_path / "repos"
    _write(repo, TRACKED)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(GIT + ["-C", str(repo)] + args, env=GIT_ENV, check=True, capture_output=True)
    repos.mkdir()
    subprocess.run(GIT + ["clone", "-q", "--bare", str(repo), str(repos / "acme__acme.git")], env=GIT_ENV,
                   check=True, capture_output=True)
    monkeypatch.setattr(dyn_run, "REPOS", str(repos))
    monkeypatch.setattr(dyn_run, "TaskEnv", ScriptedEnv)
    monkeypatch.setattr(dyn_run, "importable_tops", lambda py: {})
    monkeypatch.setattr(ScriptedEnv, "script", {})
    world = {"lines": {"acme/core.py": {1: "X = 1"}}, "lengths": {"acme/core.py": 1}, "exists": ["acme/core.py"]}
    trajs = [dict(world, patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((GOOD, "good", True), (BAD, "bad", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [F2P], "PASS_TO_PASS": [], "patch": GOLD}

    def run(script):
        ScriptedEnv.script = script
        res = {}
        dyn_run._run(meta, trajs, tempfile.mkdtemp(prefix="work", dir=tmp_path), res, 1.0, str(tmp_path))
        return res

    return run


@pytest.mark.parametrize("how", ["timeout", "storm", "killed", "no statuses"])
def test_a_footprint_run_that_did_not_finish_is_a_failed_footprint(scripted, how):
    """A footprint run stopped by the timeout (the line tracer slows the repository's Python code
    down) loses its trace: its tracer writes at exit. dyn_run then disclosed every Python file the
    run opened whole, and footprint_degenerate did not flag it."""
    end = {"timeout": ("timeout", {}), "storm": ("storm", {}), "killed": (-9, {}), "no statuses": (2, {})}[how]
    res = scripted({"fp_gold": end})
    assert res["stage"] == "done"
    assert {"gold", "gold_funcs"} <= set(res["footprint_degenerate"]), res["footprint_degenerate"]
    assert not {"base", "base_funcs"} & set(res["footprint_degenerate"])
    assert res["footprint_rc"] == {"base": 1, "gold": end[0]}


def test_a_footprint_run_that_finished_is_kept(scripted):
    res = scripted({})
    assert res["stage"] == "done" and res["footprint_degenerate"] == []
    assert res["footprint_check"]["gold"] == [True, 2]


def test_every_real_candidate_run_records_how_it_ended(scripted):
    """The grading side needs the real run's rc to tell a candidate stopped by the timeout (no ground
    truth) from one that failed."""
    res = scripted({"candidate": ("timeout", {})})
    assert res["stage"] == "done"
    rcs = {c["hash"]: c["rc"] for c in res["candidates"]}
    assert rcs == {"good": "timeout", "bad": "timeout"}
    res = scripted({})
    assert {c["hash"]: c["rc"] for c in res["candidates"]} == {"good": 0, "bad": 1}


@pytest.mark.parametrize("kind", ["base", "gold"])
def test_a_task_whose_real_base_or_gold_run_was_stopped_does_not_reproduce(scripted, kind):
    """A base run that hangs on the fail-to-pass test passes for discriminating, and its 600 s set
    every later run's timeout to (4 x 600 + 30) x scale."""
    res = scripted({kind: ("timeout", {}) if kind == "base" else ("timeout", {F2P: "PASSED"})})
    assert res["stage"] == "validated" and res["valid"] is False
    assert res[f"real_{kind}"]["rc"] == "timeout"


# --- S4: a child Python that inherits a changed environment -----------------------------------------

CHILD_CASES = {
    # (code, a child Python runs without the hooks)
    "setenv": ("os.environ['PYTHONPATH'] = os.getcwd()\n"
               "subprocess.run([sys.executable, '-c', 'pass'])\n", True),
    "cleared": ("from unittest import mock\n"
                "with mock.patch.dict(os.environ, {'LC_ALL': 'C'}, clear=True):\n"
                "    subprocess.run([sys.executable, '-c', 'pass'])\n", True),
    "log dropped": ("del os.environ['GHOST_HIT_LOG']\n"
                    "subprocess.run([sys.executable, '-c', 'pass'])\n", True),
    "spawnv": ("os.environ['PYTHONPATH'] = os.getcwd()\n"
               "os.spawnv(os.P_WAIT, sys.executable, [sys.executable, '-c', 'pass'])\n", True),
    "spawn context": ("import multiprocessing\n"
                      "os.environ['PYTHONPATH'] = os.getcwd()\n"
                      "p = multiprocessing.get_context('spawn').Process(target=print)\n"
                      "p.start()\n"
                      "p.join(60)\n", True),
    "shell, env given": ("subprocess.run(sys.executable + ' -c pass', shell=True,\n"
                         "               env={'PATH': os.environ['PATH']})\n", True),
    "os.system": ("os.environ['PYTHONPATH'] = os.getcwd()\n"
                  "os.system(sys.executable + ' -c pass')\n", True),
    "assignment on the line": ("subprocess.run('PYTHONPATH=. ' + sys.executable + ' -c pass', shell=True)\n", True),
    "env -i": ("subprocess.run(['env', '-i', sys.executable, '-c', 'pass'])\n", True),
    "sh -c in a line": ("os.system('cd . && sh -c \"' + sys.executable + ' -S -c pass\"')\n", True),
    # the same children with the hooks passed on
    "inherited": ("subprocess.run([sys.executable, '-c', 'pass'])\n", False),
    "spawn context, unchanged": ("import multiprocessing\n"
                                 "p = multiprocessing.get_context('spawn').Process(target=print)\n"
                                 "p.start()\n"
                                 "p.join(60)\n", False),
    "os.system, unchanged": ("os.system(sys.executable + ' -c pass > /dev/null 2>&1')\n", False),
    "shell, env copied": ("subprocess.run(sys.executable + ' -c pass', shell=True, env=dict(os.environ))\n", False),
    "path extended on the line": ("subprocess.run('PYTHONPATH=$PYTHONPATH:x ' + sys.executable + ' -c pass',\n"
                                  "               shell=True)\n", False),
    "other programs": ("os.environ['PYTHONPATH'] = os.getcwd()\n"
                       "os.system('true; echo python > /dev/null')\n"
                       "subprocess.run('ls -d . > /dev/null', shell=True, env={'PATH': os.environ['PATH']})\n", False),
}


@pytest.mark.parametrize("case", list(CHILD_CASES))
def test_a_child_python_without_the_hooks_is_logged_however_its_environment_came(tmp_path, py, case):
    """A child that inherits os.environ (env=None, os.system, a shell, multiprocessing's spawn) after
    the test changed or cleared it runs the reconstruction without the hooks: a gap there is a
    NameError nobody logs. Only an environment passed as env= was checked."""
    code, blind = CHILD_CASES[case]
    root, log, env = _hooked(tmp_path)
    (root / "t.py").write_text("import os, subprocess, sys\n\n\nif __name__ == '__main__':\n"
                               + textwrap.indent(code, "    "))
    p = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    kinds = [h.split(" ", 1)[0] for h in _hits(log)]
    assert ("child" in kinds) == blind, _hits(log)
    assert set(kinds) <= {"child", "extproc"}, _hits(log)


# --- S6: a worker that dies mid-task --------------------------------------------------------------

def test_a_worker_that_dies_mid_task_neither_hangs_dyn_run_nor_loses_the_task(tmp_path):
    """multiprocessing.Pool replaces a worker the OOM killer took and waits for its task for ever."""
    cmd, out = _stub_main(tmp_path, dies="t1", secs=0.2)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    got = {f[:-5]: json.load(open(out / f)) for f in os.listdir(out) if f.endswith(".json")}
    assert sorted(got) == ["t0", "t1", "t2", "t3"]
    assert got["t1"]["stage"] == "worker_died" and "SIGKILL" in got["t1"]["error"], got["t1"]
    assert all(got[t]["stage"] == "done" for t in ("t0", "t2", "t3"))
    assert "t1: worker_died" in p.stdout


def test_a_dead_task_process_leaves_a_task_another_dyn_run_took_up_alone(tmp_path, monkeypatch):
    """Its lock went with it, so another dyn_run may have started the task again: its runs are not
    what the dead process left."""
    monkeypatch.setattr(dyn_run, "WORK", str(tmp_path / "work"))
    out = tmp_path / "out"
    out.mkdir()
    os.makedirs(dyn_run.task_dir("t1"))
    held = dyn_run.task_lock(dyn_run.task_dir("t1") + ".lock")  # the other dyn_run's task process
    run = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True,
                           env=dict(os.environ, GHOST_HIT_LOG=os.path.join(dyn_run.task_dir("t1"), "a1", "hits.log")))
    try:
        msg = dyn_run._worker_died((str(tmp_path / "t1.pkl"), str(out), 1.0), -signal.SIGKILL)
        assert "another dyn_run" in msg and run.poll() is None
        assert not os.listdir(out) and os.path.isdir(dyn_run.task_dir("t1"))
        os.close(held)
        msg = dyn_run._worker_died((str(tmp_path / "t1.pkl"), str(out), 1.0), -signal.SIGKILL)
        assert msg == "t1: worker_died (signal SIGKILL)" and run.wait(timeout=10) is not None
        assert json.load(open(out / "t1.json"))["stage"] == "worker_died"
    finally:
        run.kill()


def test_a_task_whose_worker_died_is_run_again(tmp_path, monkeypatch):
    monkeypatch.setattr(dyn_run, "WORK", str(tmp_path / "work"))
    monkeypatch.setattr(dyn_run, "REPOS", str(tmp_path / "no-repos"))
    out = tmp_path / "out"
    out.mkdir()
    (out / "acme__acme-1.json").write_text(json.dumps({"instance_id": "acme__acme-1", "stage": "worker_died",
                                                       "error": "worker ended by SIGKILL"}))
    msg = dyn_run.run_task((_task_pickle(tmp_path), str(out), 1.0))
    assert "cached" not in msg
    res = json.load(open(out / "acme__acme-1.json"))
    assert res["stage"] == "start" and "read-tree failed" in res["error"]
    (out / "acme__acme-1.json").write_text(json.dumps(dict(res, stage="done")))
    assert "cached" in dyn_run.run_task((_task_pickle(tmp_path), str(out), 1.0))


# --- S7: temporary directories, and opens relative to a directory descriptor -----------------------

RMTREE = ("import os, shutil, tempfile\n"
          "d = tempfile.mkdtemp()\n"
          "os.makedirs(os.path.join(d, 'old', 'templates'))\n"
          "shutil.rmtree(d)\n")


def test_opens_relative_to_a_directory_descriptor_are_resolved_against_it(tmp_path, py):
    """shutil.rmtree opens each subdirectory by name relative to a directory descriptor, and the
    "open" audit event carries no dir_fd: a temporary directory's 'templates' was taken for the
    reconstruction's (a path known only to exist) and logged as a gap the run never had. Relative to
    a descriptor of the reconstruction's own root, the same open is a probe of its path."""
    root, log, env = _hooked(tmp_path, exists={"templates"})
    (root / "t.py").write_text(RMTREE + "fd = os.open('.', os.O_RDONLY)\n"
                               "try:\n    os.open('templates', os.O_RDONLY, dir_fd=fd)\nexcept OSError:\n    pass\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True, timeout=120)
    assert _hits(log) == ["pathgap templates"]


def test_an_open_relative_to_a_descriptor_whose_path_cannot_be_read_is_a_hook_failure(tmp_path, py):
    """Without /proc the hooks cannot tell where such an open goes: they say so, once, rather than
    take it for an open outside the reconstruction. A descriptor that is not open fails the open
    itself, so nothing is logged for it."""
    root, log, env = _hooked(tmp_path, exists={"templates"})
    (root / "t.py").write_text(
        "import os, sitecustomize\n\n\n"
        "def no_proc(path, *a, **k):\n"
        "    raise FileNotFoundError(2, 'No such file or directory', path)\n\n\n"
        "sitecustomize._gosn.readlink = no_proc\n"
        "fd = os.open('.', os.O_RDONLY)\n"
        "os.close(fd)\n"
        "try:\n    os.open('templates', os.O_RDONLY, dir_fd=fd)\nexcept OSError:\n    pass\n"
        "assert os.path.getsize(os.environ['GHOST_HIT_LOG']) == 0\n"
        "fd = os.open('.', os.O_RDONLY)\n"
        "for name in ('templates', 'other'):\n"
        "    try:\n        os.open(name, os.O_RDONLY, dir_fd=fd)\n    except OSError:\n        pass\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True, timeout=120)
    assert _hits(log) == ["hookfail open relative to a directory descriptor FileNotFoundError"]


def test_a_footprint_records_no_open_relative_to_another_directory(tmp_path, py):
    real, site = tmp_path / "real", tmp_path / "site"
    _write(real, {"pkg/__init__.py": "", "old": "x\n"})
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE + SITE_EXTRA)
    (real / "t.py").write_text(RMTREE + "open('pkg/__init__.py').close()\n")
    opened = tmp_path / "open.log"
    env = dict(os.environ, GHOST_ROOT=str(real), GHOST_HIT_LOG=str(tmp_path / "hits.log"),
               GHOST_OPEN_LOG=str(opened), PYTHONPATH=os.pathsep.join([str(site), str(real)]),
               PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([py, "t.py"], cwd=real, env=env, check=True, timeout=120)
    recs = TaskEnv.open_records(str(opened))
    assert "pkg/__init__.py" in recs and not {"old", "templates", "old/templates"} & set(recs), recs


TMP_TEST = """import os, tempfile

def test_tmp(tmp_path):
    with open(os.environ["F2_TMP_OUT"], "a") as fh:
        fh.write("%s %s\\n" % (tempfile.gettempdir(), tmp_path))
"""


def test_every_run_has_a_temporary_directory_of_its_own(tmp_path, monkeypatch):
    """Runs shared /tmp and pytest's /tmp/pytest-of-<user>, whose old numbered directories every
    session cleans: one run's hit log held records about other runs' temporary directories."""
    record = tmp_path / "tmp_seen"
    monkeypatch.setenv("F2_TMP_OUT", str(record))
    tree = tmp_path / "tree"
    _write(tree, {"tests/test_tmp.py": TMP_TEST})
    env = _task_env(tmp_path)
    for _ in range(2):
        r = env.run_tests(str(tree), ["tests/test_tmp.py"], {"tests/test_tmp.py::test_tmp"}, timeout=120)
        assert r["status"] == {"tests/test_tmp.py::test_tmp": "PASSED"}, r["tail"][-2000:]
    seen = [ln.split() for ln in record.read_text().splitlines()]
    tmps = [t for t, _ in seen]
    assert len(set(tmps)) == 2 and tempfile.gettempdir() not in tmps
    for t, tp in seen:
        assert tp.startswith(t + os.sep) and not os.path.exists(t)
        assert len(t) <= len(tempfile.gettempdir()) + 12  # socket paths below it stay short


# --- S8: a record the hooks cannot write -------------------------------------------------------------

EXHAUST = ("import os, resource\n"
           "soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)\n"
           "resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard))\n"
           "held = []\n"
           "try:\n"
           "    while True:\n"
           "        held.append(open(os.devnull))\n"
           "except OSError:\n"
           "    pass\n")


def test_a_gap_reached_with_no_descriptor_left_is_logged(tmp_path, py):
    """The hooks open the log anew for each record; with every descriptor in use the record was
    dropped, and the run's verdict came with nothing logged."""
    root, log, env = _hooked(tmp_path)
    (root / "t.py").write_text("from pkg.mod import f\n" + EXHAUST +
                               "try:\n    f()\nexcept BaseException as ex:\n"
                               "    assert type(ex).__name__ == '__GhostGap__', ex\n"
                               "for fh in held:\n    fh.close()\n"
                               "open(os.devnull).close()\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True, timeout=120)
    hits = _hits(log)
    assert len(hits) == 1 and hits[0].startswith("gap ") and hits[0].endswith("pkg/mod.py:2"), hits


def test_a_gap_or_stub_whose_record_was_lost_is_read_from_the_output(tmp_path):
    """With the log out of reach too (a test that closed the hooks' descriptor, a full disk), the gap
    still shows in the output (__GhostGap__, or a stub's "never witnessed in the trace"): it is a
    core-tier record of the run."""
    lines, lengths = GAP_WORLD
    tree = tmp_path / "tree"
    GhostRepo.from_world(lines, lengths, set(lines) | {"pkg/hidden.py"}).write(str(tree))
    test = ("import os, resource\n"
            "from pkg.mod import f\n\n\n"
            "def close_the_log():\n"
            "    for fd in map(int, os.listdir('/proc/self/fd')):\n"
            "        try:\n"
            "            if os.readlink('/proc/self/fd/%d' % fd) == os.environ['GHOST_HIT_LOG']:\n"
            "                os.close(fd)\n"
            "        except OSError:\n"
            "            pass\n\n\n"
            "def test_gap():\n"
            "    close_the_log()\n"
            + textwrap.indent(EXHAUST, "    ") +
            "    try:\n"
            "        assert f() == 42\n"
            "    finally:\n"
            "        for fh in held:\n"
            "            fh.close()\n"
            "        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))\n\n\n"
            "def test_stub():\n"
            "    # a stub module, run with no descriptor left (its source read before: so would a\n"
            "    # full disk leave it)\n"
            "    code = compile(open('pkg/hidden.py').read(), 'pkg/hidden.py', 'exec')\n"
            "    close_the_log()\n"
            + textwrap.indent(EXHAUST, "    ") +
            "    try:\n"
            "        exec(code, {'__name__': 'pkg.hidden'})\n"
            "    finally:\n"
            "        for fh in held:\n"
            "            fh.close()\n"
            "        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))\n")
    _write(tree, {"tests/test_fd.py": test})
    env = _task_env(tmp_path)
    known = {"tests/test_fd.py::test_gap", "tests/test_fd.py::test_stub"}
    r = env.run_tests(str(tree), ["tests/test_fd.py"], known, timeout=120)
    assert r["status"] == dict.fromkeys(known, "FAILED"), r["tail"][-3000:]
    assert "gap" not in r["hits"] and "stub" not in r["hits"]  # the records were lost
    assert r["hits"].get("gap_out") and r["hits"].get("stub_out"), r["hits"]
    assert {"gap_out", "stub_out"} <= set(SIGNAL_CORE) <= set(SIGNAL_MAIN)
    # with the records in the log, the output adds nothing
    good = tmp_path / "good"
    GhostRepo.from_world(lines, lengths, set(lines)).write(str(good))
    _write(good, {"tests/test_g.py": "from pkg.mod import f\n\n\ndef test_g():\n    assert f() == 42\n"})
    r = env.run_tests(str(good), ["tests/test_g.py"], {"tests/test_g.py::test_g"}, timeout=120)
    assert r["hits"] == {"gap": 1}, r["hits"]
