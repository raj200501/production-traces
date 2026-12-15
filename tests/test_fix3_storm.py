"""A run that logs core-tier records without end is stopped (runner.run_watched).

EXtra-data's reader.py has a multiprocessing pool initializer (ignore_sigint) that most
reconstructions do not witness. Run as a gap, it raises in every worker; the pool respawns the
worker for ever, each one logging the gap, and the run only ended at its timeout (ten minutes a
run, about 40 hours for the task). Its verdict is withheld anyway: the gap is core-tier.
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import time

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo
from ghostrepo.runner import SITE_EXTRA, SIGNAL_CORE, run_watched, sh


def _script(tmp, body):
    path = os.path.join(tmp, "prog.py")
    with open(path, "w") as fh:
        fh.write(textwrap.dedent(body))
    return [sys.executable, path]


def test_a_run_that_logs_core_records_without_end_is_stopped(tmp_path):
    log = str(tmp_path / "hits.log")
    cmd = _script(str(tmp_path), f"""
        import time
        print("started", flush=True)
        while True:
            with open({log!r}, "a") as fh:
                fh.write("gap /x/a.py:1\\n")
            time.sleep(0.001)
    """)
    t0 = time.monotonic()
    rc, out = run_watched(cmd, timeout=120, hit_log=log, limit=200)
    assert rc == "storm"
    assert time.monotonic() - t0 < 30
    assert "started" in out


def test_records_below_the_limit_or_of_other_tiers_do_not_stop_a_run(tmp_path):
    log = str(tmp_path / "hits.log")
    cmd = _script(str(tmp_path), f"""
        import time
        with open({log!r}, "a") as fh:
            for i in range(150):
                fh.write("gap /x/a.py:%d\\n" % i)
            for i in range(5000):
                fh.write("nofile /x/f%d\\n" % i)
                fh.write("undef /x/a.py:name%d\\n" % i)
        time.sleep(1.5)
        print("done")
    """)
    rc, out = run_watched(cmd, timeout=120, hit_log=log, limit=200)
    assert rc == 0 and "done" in out
    assert set(SIGNAL_CORE) >= {"gap", "stub"}


def test_a_record_split_across_reads_is_counted_once(tmp_path):
    log = str(tmp_path / "hits.log")
    cmd = _script(str(tmp_path), f"""
        import time
        with open({log!r}, "a") as fh:
            for i in range(99):
                fh.write("gap /x/a.py:%d\\n" % i)
                fh.flush()
            fh.write("ga")
            fh.flush()
            time.sleep(1.0)
            fh.write("p /x/a.py:99\\n")
            fh.flush()
        time.sleep(1.0)
        print("done")
    """)
    rc, out = run_watched(cmd, timeout=60, hit_log=log, limit=100)
    assert rc == "storm"
    rc, out = run_watched(cmd, timeout=60, hit_log=log + ".2", limit=100)
    assert rc == 0


def _alive(pid):
    try:
        with open(f"/proc/{pid}/status") as fh:
            state = [ln for ln in fh if ln.startswith("State:")][0]
        return "Z" not in state.split()[1]
    except (OSError, IndexError):
        return False


def test_the_timeout_stops_the_run_and_every_process_it_started(tmp_path):
    pidfile = str(tmp_path / "child.pid")
    cmd = _script(str(tmp_path), f"""
        import subprocess, sys, time
        c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
        open({pidfile!r}, "w").write(str(c.pid))
        print("child started", flush=True)
        time.sleep(300)
    """)
    t0 = time.monotonic()
    rc, out = run_watched(cmd, timeout=3, hit_log=None)
    assert rc == "timeout" and "child started" in out
    assert time.monotonic() - t0 < 30
    pid = int(open(pidfile).read())
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    assert not _alive(pid)


def test_a_process_left_behind_by_a_finished_run_is_stopped(tmp_path):
    pidfile = str(tmp_path / "daemon.pid")
    cmd = _script(str(tmp_path), f"""
        import subprocess, sys
        c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        open({pidfile!r}, "w").write(str(c.pid))
        print("bye")
    """)
    t0 = time.monotonic()
    rc, out = run_watched(cmd, timeout=60)
    assert rc == 0 and "bye" in out and time.monotonic() - t0 < 30
    pid = int(open(pidfile).read())
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    assert not _alive(pid)


def test_the_output_is_what_sh_returns(tmp_path):
    cmd = _script(str(tmp_path), """
        import sys
        print("to stdout")
        print("to stderr", file=sys.stderr)
        print("more stdout")
        sys.exit(3)
    """)
    assert run_watched(cmd, timeout=60) == sh(cmd, timeout=60)


REAL = {
    "pkg/__init__.py": "",
    "pkg/work.py": (
        "import multiprocessing\n"
        "import signal\n"
        "\n"
        "\n"
        "def init_worker():\n"
        "    signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        "\n"
        "\n"
        "def square(x):\n"
        "    return x * x\n"
        "\n"
        "\n"
        "def run():\n"
        "    with multiprocessing.get_context('fork').Pool(2, initializer=init_worker) as pool:\n"
        "        return sum(pool.map(square, range(10)))\n"),
}


@pytest.mark.skipif(sys.platform != "linux", reason="fork start method")
def test_a_pool_whose_initializer_is_a_gap_is_stopped_once_it_storms(tmp_path):
    """The EXtra-data case end to end: the real run finishes; the reconstruction, which never saw
    the initializer's body, would respawn workers until the timeout and is stopped instead."""
    real, ghost, site = (str(tmp_path / x) for x in ("real", "ghost", "site"))
    for root, files in ((real, REAL),):
        for p, t in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
            with open(os.path.join(root, p), "w") as fh:
                fh.write(t)
    os.makedirs(site)
    with open(os.path.join(site, "sitecustomize.py"), "w") as fh:
        fh.write(SITECUSTOMIZE + SITE_EXTRA)
    src = REAL["pkg/work.py"].split("\n")[:-1]
    lines = {"pkg/work.py": {i + 1: t for i, t in enumerate(src) if i + 1 != 6},
             "pkg/__init__.py": {}}
    GhostRepo.from_world(lines, {"pkg/work.py": len(src), "pkg/__init__.py": 0},
                         {"pkg/work.py", "pkg/__init__.py"}).write(ghost)
    with open(os.path.join(ghost, "pkg", "work.py")) as fh:
        assert "__GhostGap__" in fh.read()
    prog = "from pkg.work import run; print('result', run())"
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
    rc, out = run_watched([sys.executable, "-c", prog], cwd=real, timeout=120,
                          env=dict(base, PYTHONPATH=real, PYTHONDONTWRITEBYTECODE="1"))
    assert rc == 0 and "result 285" in out
    log = str(tmp_path / "hits.log")
    t0 = time.monotonic()
    rc, out = run_watched([sys.executable, "-c", prog], cwd=ghost, timeout=300, hit_log=log, limit=200,
                          env=dict(base, PYTHONPATH=os.pathsep.join([site, ghost]), GHOST_ROOT=ghost,
                                   GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
    assert rc == "storm", out[-2000:]
    assert time.monotonic() - t0 < 120
    with open(log) as fh:
        kinds = {ln.split(" ", 1)[0] for ln in fh}
    assert "gap" in kinds
