"""Regression tests for a hole the held-out run showed (geopandas__geopandas-1336, 27 silent false
rejects in five footprint regimes): a footprint did not disclose what its run read from C code. The
failing tests' setup read ``examples/null_geom.geojson`` with fiona/GDAL, which opens files from C,
not through Python's ``open``: the footprint's open log (Python's audit hooks) never saw the read, the
reconstruction lacked the file, GDAL's open failed there, and nothing was logged.

A footprint's run now learns what it read whatever read it (C code, another program, a mapping of
a file) from access times (``footprint.AtimeReads``): the access time of every regular file of the
tree is set to 0 before the run (its modification time kept), and every file whose access time has
changed since was read. Both footprints use it: the audit's (``TaskEnv.run_tests`` with an open log,
``scripts/dyn_run.py``) and ``ghostrepo footprint``. Where reading a file leaves its access time as
it was (a noatime mount) or it cannot be set (a read-only mount), the footprint says so
(``footprint_atime`` in the audit's result, ``atime`` in the command's) and goes on.

Each test fails on the commit before the fix."""

import errno
import json
import os
import subprocess
import sys
import time
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
import test_fix2_artifacts as A  # noqa: E402
from ghostrepo import cli, footprint, runner  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, TaskEnv  # noqa: E402
from test_f2_supervision import _task_env  # noqa: E402
from test_fix3_integration import _write  # noqa: E402
from test_fix7_cli import _gr, _grade, _needs_pytest, _real  # noqa: E402
from test_fix2_artifacts import task  # noqa: E402,F401 (a fixture: dyn_run._run on a fake task)

TABLE = "a,b\n1,2\n"
# a module that reads its data as a library that opens files itself does: libc's fopen and fread
FROM_C = """import ctypes
import os

_libc = ctypes.CDLL(None)
_libc.fopen.restype = ctypes.c_void_p
_libc.fopen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_libc.fread.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_void_p]
_libc.fclose.argtypes = [ctypes.c_void_p]


def rows():
    f = _libc.fopen(os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "table.csv").encode(), b"rb")
    if not f:
        raise OSError("the table is missing")
    buf = ctypes.create_string_buffer(4096)
    n = _libc.fread(buf, 1, 4096, f)
    _libc.fclose(f)
    return buf.raw[:n].decode().splitlines()
"""
C_REPO = {"pkg/__init__.py": "", "pkg/table.py": FROM_C, "data/table.csv": TABLE,
          "tests/test_table.py": "from pkg.table import rows\n\n\ndef test_rows():\n    assert rows() == ['a,b', '1,2']\n"}
# a child process the tests start that reads the file with os.open and os.read, without the hooks
# (-I: no PYTHONPATH, so no sitecustomize)
CHILD = ("import os\nimport subprocess\nimport sys\n\n\ndef test_child():\n"
         "    code = \"import os, sys; fd = os.open(sys.argv[1], os.O_RDONLY); print(os.read(fd, 99).decode())\"\n"
         "    p = subprocess.run([sys.executable, '-I', '-c', code, os.path.join('data', 'table.csv')],\n"
         "                       capture_output=True, text=True)\n"
         "    assert p.stdout == 'a,b\\n1,2\\n\\n', p.stderr\n")


def _noatime(monkeypatch):
    """What a noatime mount does to a read, for ``footprint``: the access times it sets are later than
    the files' modification and change times, and under relatime a read moves such a time only once it
    is a day old. Skips where the filesystem does not keep access times so."""
    real = os.utime

    def utime(path, times=None, *, ns=None, dir_fd=None, follow_symlinks=True):
        if ns is not None:
            ns = (time.time_ns() + 3600 * 10 ** 9, ns[1])
        return real(path, times, ns=ns, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(footprint, "os", types.SimpleNamespace(**dict(vars(os), utime=utime)))


def _read_only(monkeypatch):
    """What a read-only mount does, for ``footprint``: an access time cannot be set."""
    def utime(*a, **k):
        raise OSError(errno.EROFS, os.strerror(errno.EROFS))

    monkeypatch.setattr(footprint, "os", types.SimpleNamespace(**dict(vars(os), utime=utime)))


def _relatime(tmp_path):
    f = tmp_path / "probe.txt"
    f.write_text("x")
    os.utime(f, ns=(time.time_ns() + 3600 * 10 ** 9, os.lstat(f).st_mtime_ns))
    before = os.lstat(f).st_atime_ns
    f.read_text()
    moved = os.lstat(f).st_atime_ns != before
    f.unlink()
    if moved:
        pytest.skip("a read moves an access time later than the file's times here (no relatime)")


def _shows_reads(tmp_path):
    f = tmp_path / "probe.txt"
    f.write_text("x")
    os.utime(f, ns=(0, os.lstat(f).st_mtime_ns))
    f.read_text()
    shown = os.lstat(f).st_atime_ns != 0
    f.unlink()
    if not shown:
        pytest.skip("reading a file here leaves its access time as it was (a noatime mount)")


# --- the command: ghostrepo footprint --------------------------------------------------------------------

def test_the_footprint_discloses_a_file_its_tests_read_from_c_code(tmp_path, py):
    """A module reads its data with libc's fopen and fread. The footprint's world holds the data
    file, and the reconstruction built from it grades as the checkout does; before, it lacked the
    file and failed the tests with nothing logged (a silent false reject)."""
    _needs_pytest(py)
    _shows_reads(tmp_path)
    repo, world, ghost = tmp_path / "repo", tmp_path / "fp.json", tmp_path / "ghost"
    _write(repo, C_REPO)
    assert _real(py, repo)[0] == "pass"
    p = _gr("footprint", str(repo), "-o", str(world), "--python", py, "--", "-q", "-p", "no:cacheprovider", "tests")
    assert p.returncode == 0, p.stdout + p.stderr
    stats = json.loads(p.stdout.strip().splitlines()[-1])
    b = _gr("build", str(world), str(ghost), "--verifier-from", str(repo))
    assert b.returncode == 0, b.stdout + b.stderr
    g = _grade(tmp_path, py, ghost)
    assert g["verdict"] == "pass", g
    assert json.loads(world.read_text())["lines"].get("data/table.csv") == {"1": "a,b", "2": "1,2"}
    assert stats["atime"] is True, stats


def test_the_footprint_sets_back_the_access_times_of_what_its_tests_did_not_read(tmp_path):
    """A guard: the footprint runs in the owner's checkout. A file its tests did not read has the
    access time it had before the run again (not 0), and no file's modification time changes."""
    _shows_reads(tmp_path)
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, dict(C_REPO, **{"data/other.csv": "x\n", "docs/notes.txt": "notes\n"}))
    old = 1_500_000_000 * 10 ** 9
    for dp, dns, fns in os.walk(repo):
        for fn in fns:
            os.utime(os.path.join(dp, fn), ns=(old, old))
    p = _gr("footprint", str(repo), "-o", str(world), "--", "-q", "-p", "no:cacheprovider", "tests")
    assert p.returncode == 0, p.stdout + p.stderr
    for dp, dns, fns in os.walk(repo):
        for fn in fns:
            st = os.lstat(os.path.join(dp, fn))
            assert st.st_atime_ns >= old and st.st_mtime_ns == old, (fn, st)


@pytest.mark.parametrize("mount", ["noatime", "read-only"])
def test_a_footprint_that_cannot_see_reads_says_so_and_writes_its_world(tmp_path, monkeypatch, capsys, mount):
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, C_REPO)
    if mount == "noatime":
        _relatime(tmp_path)
        _noatime(monkeypatch)
    else:
        _read_only(monkeypatch)
    assert cli.main(["footprint", str(repo), "-o", str(world), "--", "-q", "-p", "no:cacheprovider", "tests"]) == 0
    out, err = capsys.readouterr()
    stats = json.loads(out.strip().splitlines()[-1])
    assert stats["atime"] is False and stats["tests_passed"] == 1, stats
    assert "access time" in err and "may be missing from the world" in err, err
    assert set(json.loads(world.read_text())["lines"]) == {"pkg/__init__.py", "pkg/table.py"}


# --- footprint.AtimeReads -----------------------------------------------------------------------------

def test_what_a_run_read_whatever_read_it(tmp_path):
    """Read from C (libc), by another program, through a mapping and through a link: read; only
    asked for (stat), opened and not read, written: not read; removed or replaced: whether the run
    read it first cannot be told, so read."""
    _shows_reads(tmp_path)
    tree = tmp_path / "tree"
    names = ("c.txt", "cat.txt", "map.txt", "data/real.txt", "stat.txt", "open.txt", "write.txt",
             "gone.txt", "replaced.txt", "empty.txt", "skipped/x.txt")
    _write(tree, {n: "" if n == "empty.txt" else n + "\n" for n in names})
    os.symlink("real.txt", tree / "data" / "link.txt")
    reads = footprint.AtimeReads(str(tree), ("skipped",))
    assert reads.ok
    code = ("import ctypes, mmap, os\n"
            "libc = ctypes.CDLL(None)\nlibc.fopen.restype = ctypes.c_void_p\n"
            "libc.fread.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_void_p]\n"
            "libc.fclose.argtypes = [ctypes.c_void_p]\n"
            "f = libc.fopen(b'c.txt', b'rb'); b = ctypes.create_string_buffer(9); libc.fread(b, 1, 9, f); libc.fclose(f)\n"
            "fd = os.open('map.txt', os.O_RDONLY); m = mmap.mmap(fd, 0, prot=mmap.PROT_READ); m.close(); os.close(fd)\n"
            "os.stat('stat.txt'); os.close(os.open('open.txt', os.O_RDONLY))\n"
            "fd = os.open('write.txt', os.O_WRONLY | os.O_APPEND); os.write(fd, b'more'); os.close(fd)\n"
            "os.remove('gone.txt')\n"
            "fd = os.open('new.tmp', os.O_WRONLY | os.O_CREAT); os.write(fd, b'new'); os.close(fd)\n"
            "os.replace('new.tmp', 'replaced.txt')\n")
    subprocess.run([sys.executable, "-I", "-c", code], cwd=str(tree), check=True)
    subprocess.run(["cat", "cat.txt", os.path.join("data", "link.txt"), os.path.join("skipped", "x.txt")],
                   cwd=str(tree), check=True, capture_output=True)
    assert reads.read() == sorted(["c.txt", "cat.txt", "map.txt", "gone.txt", "replaced.txt",
                                   os.path.join("data", "real.txt"), os.path.join("data", "link.txt")])
    log = tmp_path / "open.log"
    log.write_text("pkg/core.py\nS stat.txt\n")
    reads.log(str(log))
    assert TaskEnv.open_records(str(log)) == ["pkg/core.py", "S stat.txt"] + reads.read()


@pytest.mark.parametrize("mount", ["noatime", "read-only"])
def test_reads_that_cannot_show_are_said_not_to(tmp_path, monkeypatch, mount):
    tree = tmp_path / "tree"
    _write(tree, {"data/table.csv": TABLE, "pkg/__init__.py": ""})
    if mount == "noatime":
        _relatime(tmp_path)
        _noatime(monkeypatch)
    else:
        _read_only(monkeypatch)
    reads = footprint.AtimeReads(str(tree))
    subprocess.run(["cat", os.path.join("data", "table.csv")], cwd=str(tree), check=True, capture_output=True)
    assert reads.ok is False and reads.read() == []


# --- the audit's footprint: TaskEnv.run_tests with an open log, and dyn_run --------------------------------

def test_the_audit_s_footprint_run_has_what_a_child_process_read(tmp_path):
    """A test starts a Python without the hooks that reads a data file (os.open, os.read): the run's
    open records have the file, and the footprint discloses it whole."""
    _shows_reads(tmp_path)
    tree, log = tmp_path / "tree", str(tmp_path / "open.log")
    _write(tree, {"data/table.csv": TABLE, "tests/test_child.py": CHILD})
    env = _task_env(tmp_path)
    r = env.run_tests(str(tree), ["tests/test_child.py"], {"tests/test_child.py::test_child"}, timeout=120,
                      open_log=log)
    assert r["status"] == {"tests/test_child.py::test_child": "PASSED"}, r["tail"]
    facts = access_facts(env.open_records(log), ["data/table.csv"], ["data/table.csv", "tests/test_child.py"])
    assert "data/table.csv" in facts["opened"]
    assert dyn_run.footprint_whole(["data/table.csv"], {}, facts) == {"data/table.csv"}
    assert r["atime"] is True


NATIVE = "import os, sys; fd = os.open(sys.argv[1], os.O_RDONLY); sys.stdout.write(os.read(fd, 99).decode())"


def _tests_read_natively(cmd, cwd=None, env=None, timeout=None, hit_log=None, **kw):
    """The fake task's tests as a run of them reads (``run_watched``): their setup reads
    ``data/table.csv`` in a process without the hooks; ``test_x`` passes iff it read the table
    and ``acme/core.py`` holds the gold patch's line. It traces that line, as the tracer would."""
    p = subprocess.run([sys.executable, "-I", "-c", NATIVE, os.path.join("data", "table.csv")], cwd=cwd,
                       capture_output=True, text=True)
    core = os.path.join(cwd, "acme", "core.py")
    ok = p.stdout == TABLE and os.path.isfile(core) and b"X = 2" in A.read(core)
    if env.get("GHOST_TRACE_OUT"):
        with open(env["GHOST_TRACE_OUT"] + ".1", "w") as fh:
            json.dump({"acme/core.py": [1]}, fh)
    return (0 if ok else 1), ("PASSED " if ok else "FAILED ") + A.F2P + "\n"


class NativeEnv(A.FakeEnv):
    """The fake task's environment (no venv: its install writes its outputs) with the audit's own
    test runs, whose tests are ``_tests_read_natively``."""
    run_tests = TaskEnv.run_tests


@pytest.fixture
def native_task(request, monkeypatch):
    monkeypatch.setitem(A.TRACKED, "data/table.csv", TABLE)
    meta, trajs = request.getfixturevalue("task")
    monkeypatch.setattr(dyn_run, "TaskEnv", NativeEnv)
    monkeypatch.setattr(runner, "run_watched", _tests_read_natively)
    return meta, trajs


FP_REGIMES = ("fp_base", "fp_gold", "fp_both", "fp_base_funcs", "fp_both_funcs", "fp_both_funcs_nofacts",
              "fp_base_files", "fp_gold_files", "fp_base+trace_f0")


def test_the_audit_s_footprint_regimes_have_what_the_tests_read_natively(tmp_path, native_task):
    """``dyn_run._run`` as the audit runs it, with tests that read their data where no hook sees it
    (as GDAL does): every footprint regime has the data file, and grades every candidate as the
    checkout does. Before, none had it: each graded the passing candidate a failure with nothing
    logged (the held-out task's silent false rejects)."""
    _shows_reads(tmp_path)
    meta, trajs = native_task
    res = {}
    dyn_run._run(meta, trajs, str(tmp_path / "work"), res, 1.0, str(tmp_path))
    assert res["stage"] == "done" and res["valid"], res.get("gold_tail")
    real = {c["hash"]: c["real"] for c in res["candidates"]}
    assert real == {"good": True, "bad": False, "bad2": False}
    for name in FP_REGIMES:
        for label, run in res["regimes"][name]["runs"].items():
            abstains = any(k in SIGNAL_MAIN for k in run["hits"])
            assert abstains or run["verdict"] == real.get(label, label == "gold"), (name, label, run)
        assert not any(k in SIGNAL_MAIN for k in res["regimes"][name]["runs"]["good"]["hits"]), name
    assert res["footprint_atime"] == {"base": True, "gold": True}


def test_the_audit_records_a_footprint_that_could_not_see_reads_and_goes_on(tmp_path, monkeypatch, native_task):
    meta, trajs = native_task
    _read_only(monkeypatch)
    res = {}
    dyn_run._run(meta, trajs, str(tmp_path / "work"), res, 1.0, str(tmp_path))
    assert res["stage"] == "done" and res["footprint_atime"] == {"base": False, "gold": False}
