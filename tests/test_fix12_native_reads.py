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

A review of that fix found four things, three closed here (each test of them fails on the fix's
first commit): setting an access time moves the file's change time, which git compares, so a git
that the tests start in the owner's checkout (versioneer's ``git describe --dirty`` at import)
read every tracked file again, and the footprint disclosed them all (``settle_git``, ``git_env``);
a reader that sets the access time back after reading (``tar --atime-preserve``), or a second
footprint of the same tree, hid a read (the change time moved: read; footprints of a checkout
take turns); and a directory listed from C code or by another program was not disclosed as listed
(directories' access times too: ``listed()``, ``D`` records). The fourth, a module that the tests
both run and read from C, stays open: its import reads it too, and access times cannot tell the
two reads apart.

Each test fails on the commit before the fix."""

import errno
import json
import os
import shutil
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


def _nodiratime(monkeypatch):
    """What a nodiratime mount does, for ``footprint``: as ``_noatime``, for directories alone (a
    file's read shows, a directory's listing does not)."""
    real = os.utime

    def utime(path, times=None, *, ns=None, dir_fd=None, follow_symlinks=True):
        if ns is not None and os.path.isdir(path):
            ns = (time.time_ns() + 3600 * 10 ** 9, ns[1])
        return real(path, times, ns=ns, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(footprint, "os", types.SimpleNamespace(**dict(vars(os), utime=utime)))


def _read_only(monkeypatch):
    """What a read-only mount does, for ``footprint``: an access time cannot be set."""
    def utime(*a, **k):
        raise OSError(errno.EROFS, os.strerror(errno.EROFS))

    monkeypatch.setattr(footprint, "os", types.SimpleNamespace(**dict(vars(os), utime=utime)))


def _unlistable(monkeypatch):
    """A directory that cannot be listed (another user's, without read permission), for
    ``footprint``: ``data``, which the walk then does not enter."""
    real = os.walk

    def walk(top, onerror=None, **kw):
        for dp, dns, fns in real(top, onerror=onerror, **kw):
            if "data" in dns:
                dns.remove("data")
                if onerror is not None:
                    onerror(PermissionError(errno.EACCES, os.strerror(errno.EACCES), os.path.join(dp, "data")))
            yield dp, dns, fns

    monkeypatch.setattr(footprint, "os", types.SimpleNamespace(**dict(vars(os), walk=walk)))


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
    dirs = {dp: os.lstat(dp).st_mtime_ns for dp, dns, fns in os.walk(repo)}
    p = _gr("footprint", str(repo), "-o", str(world), "--", "-q", "-p", "no:cacheprovider", "tests")
    assert p.returncode == 0, p.stdout + p.stderr
    for dp, dns, fns in os.walk(repo):
        assert os.lstat(dp).st_mtime_ns == dirs[dp], dp
        for fn in fns:
            st = os.lstat(os.path.join(dp, fn))
            assert st.st_atime_ns >= old and st.st_mtime_ns == old, (fn, st)


@pytest.mark.parametrize("mount", ["noatime", "read-only", "nodiratime"])
def test_a_footprint_that_cannot_see_reads_says_so_and_writes_its_world(tmp_path, monkeypatch, capsys, mount):
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, C_REPO)
    if mount == "read-only":
        _read_only(monkeypatch)
    else:
        _relatime(tmp_path)
        (_noatime if mount == "noatime" else _nodiratime)(monkeypatch)
    assert cli.main(["footprint", str(repo), "-o", str(world), "--", "-q", "-p", "no:cacheprovider", "tests"]) == 0
    out, err = capsys.readouterr()
    stats = json.loads(out.strip().splitlines()[-1])
    assert stats["atime"] is False and stats["tests_passed"] == 1, stats
    assert "access time" in err and "may be missing from the world" in err, err
    table = {"data/table.csv"} if mount == "nodiratime" else set()  # (a read shows there, a listing not)
    assert set(json.loads(world.read_text())["lines"]) == {"pkg/__init__.py", "pkg/table.py"} | table


# --- footprint.AtimeReads -----------------------------------------------------------------------------

def test_what_a_run_read_whatever_read_it(tmp_path):
    """Read from C (libc), by another program, through a mapping and through a link: read; written:
    its change time moved, as a reader's that sets the access time back does: read; only asked for
    (stat), opened and not read, a file with two names that nothing read: not read; removed or
    replaced: whether the run read it first cannot be told, so read. Nothing listed a directory."""
    _shows_reads(tmp_path)
    tree = tmp_path / "tree"
    names = ("c.txt", "cat.txt", "map.txt", "data/real.txt", "stat.txt", "open.txt", "write.txt",
             "gone.txt", "replaced.txt", "empty.txt", "skipped/x.txt", "hard.txt")
    _write(tree, {n: "" if n == "empty.txt" else n + "\n" for n in names})
    os.symlink("real.txt", tree / "data" / "link.txt")
    os.link(tree / "hard.txt", tree / "data" / "hard.txt")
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
    assert reads.read() == sorted(["c.txt", "cat.txt", "map.txt", "write.txt", "gone.txt", "replaced.txt",
                                   os.path.join("data", "real.txt"), os.path.join("data", "link.txt")])
    assert reads.listed() == []
    log = tmp_path / "open.log"
    log.write_text("pkg/core.py\nS stat.txt\n")
    reads.log(str(log))
    assert TaskEnv.open_records(str(log)) == ["pkg/core.py", "S stat.txt"] + reads.read()


@pytest.mark.parametrize("mount", ["noatime", "read-only", "unlistable"])
def test_reads_that_cannot_show_are_said_not_to(tmp_path, monkeypatch, mount):
    tree = tmp_path / "tree"
    _write(tree, {"data/table.csv": TABLE, "pkg/__init__.py": ""})
    if mount == "noatime":
        _relatime(tmp_path)
        _noatime(monkeypatch)
    elif mount == "unlistable":
        _unlistable(monkeypatch)
    else:
        _read_only(monkeypatch)
    reads = footprint.AtimeReads(str(tree))
    subprocess.run(["cat", os.path.join("data", "table.csv")], cwd=str(tree), check=True, capture_output=True)
    assert reads.ok is False and reads.read() == []


def test_listings_that_cannot_show_are_said_not_to(tmp_path, monkeypatch):
    """A nodiratime mount: a file's read shows, a directory's listing does not, and ``ok`` says so."""
    tree = tmp_path / "tree"
    _write(tree, {"data/table.csv": TABLE, "pkg/__init__.py": ""})
    _shows_reads(tmp_path)
    _relatime(tmp_path)
    _nodiratime(monkeypatch)
    reads = footprint.AtimeReads(str(tree))
    subprocess.run("cat data/table.csv; ls data", shell=True, cwd=str(tree), check=True, capture_output=True)
    assert reads.ok is False
    assert reads.read() == [os.path.join("data", "table.csv")] and reads.listed() == []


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


# --- the review: git in the owner's checkout ---------------------------------------------------------------

# a package whose import asks git for its version, as versioneer's does (``git describe --dirty``),
# or as setuptools_scm does, with every GIT_ variable dropped
VERSIONED = """import os
import subprocess

_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} if %r else None
__version__ = subprocess.run(["git", "describe", "--tags", "--dirty", "--always", "--long"],
                             cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             capture_output=True, text=True, env=_ENV).stdout.strip()
"""


def _git_checkout(monkeypatch, tmp_path, root, files):
    """``files`` committed and tagged in a new git repository ``root``, with git's defaults (no
    configuration of this machine's: core.trustctime is true) for this test's git and the runs',
    and a second later: the files are not changed in the second git last looked (racily clean)."""
    if not shutil.which("git"):
        pytest.skip("no git")
    for d in ("home", "xdg"):
        (tmp_path / d).mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    for k in ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(k, raising=False)
    _write(root, files)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c"],
                 ["tag", "v1.0"]):
        subprocess.run(["git", *args], cwd=str(root), check=True, capture_output=True)
    time.sleep(1.05 - time.time() % 1)


@pytest.mark.parametrize("dropped", [False, True], ids=["versioneer", "setuptools_scm"])
def test_git_that_the_tests_start_reads_nothing_of_the_checkout_again(tmp_path, monkeypatch, capsys, dropped):
    """The package's import runs ``git describe --dirty`` in the owner's checkout. Setting the
    access times moved every file's change time, which git compares, and git read every tracked file
    again: the world held all of them whole, data the tests never read and modules they never ran
    too. It holds what the tests ran; a git started without the GIT_ variables too."""
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _git_checkout(monkeypatch, tmp_path, repo, {
        "mypkg/__init__.py": VERSIONED % dropped, "mypkg/unused.py": "X = 1\n", "data/private.csv": "a,b\n",
        "tests/test_version.py": "import mypkg\n\n\ndef test_version():\n    assert mypkg.__version__.startswith('v1.0')\n"})
    assert cli.main(["footprint", str(repo), "-o", str(world), "--", "-q", "-p", "no:cacheprovider", "tests"]) == 0
    stats = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert stats["tests_passed"] == 1 and stats["atime"] is True, stats
    assert set(json.loads(world.read_text())["lines"]) == {"mypkg/__init__.py"}


def test_the_run_s_git_leaves_change_times_alone(tmp_path):
    """``git_env``: git, started with the run's variables or with every GIT_ variable dropped, does
    not compare change times; what the owner's GIT_CONFIG_PARAMETERS sets still holds."""
    if not shutil.which("git"):
        pytest.skip("no git")
    # (no configuration of this machine's: git's default holds, and so does this test's)
    env = dict(os.environ, HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path), GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_PARAMETERS="'user.name=Owner'")
    ask = ["git", "config", "core.trustctime"]
    assert subprocess.run(ask, env=env, capture_output=True, text=True).stdout == ""
    env.update(footprint.git_env(env, str(tmp_path / "bin")))
    assert subprocess.run(ask, env=env, capture_output=True, text=True).stdout == "false\n"
    assert subprocess.run(["git", "config", "user.name"], env=env, capture_output=True, text=True).stdout == "Owner\n"
    dropped = {k: v for k, v in env.items() if not k.startswith("GIT_")}
    assert subprocess.run(ask, env=dropped, capture_output=True, text=True).stdout == "false\n"


# --- the review: a read whose access time was set back, two footprints of one tree ---------------------------

def test_a_read_whose_access_time_was_set_back_is_read(tmp_path):
    """A reader that sets the access time back after reading (``tar --atime-preserve``), or another
    footprint's setting after the read: the access time is the one set again, but the change time
    moved. Before, the read was lost (and the reconstruction lacked the file, with nothing logged)."""
    _shows_reads(tmp_path)
    tree = tmp_path / "tree"
    _write(tree, {"data/a.csv": TABLE, "data/b.csv": TABLE, "data/c.csv": TABLE})
    reads = footprint.AtimeReads(str(tree))
    a = tree / "data" / "a.csv"
    subprocess.run(["cat", str(a)], check=True, capture_output=True)
    os.utime(a, ns=(0, os.lstat(a).st_mtime_ns))
    tar = b"GNU tar" in subprocess.run(["tar", "--version"], capture_output=True).stdout if shutil.which("tar") else False
    if tar:
        subprocess.run(["tar", "--atime-preserve", "-cf", "-", os.path.join("data", "b.csv")], cwd=str(tree),
                       check=True, capture_output=True)
        assert os.lstat(tree / "data" / "b.csv").st_atime_ns == os.lstat(tree / "data" / "c.csv").st_atime_ns
    assert reads.read() == [os.path.join("data", "a.csv")] + ([os.path.join("data", "b.csv")] if tar else [])


# a test that reads a file of the checkout with another program, says so, and waits for the outside
TURN = """import os
import subprocess
import time


def test_read():
    subprocess.run(["cat", os.environ["READ"]], check=True)
    open(os.environ["IN_RUN"], "w").close()
    while not os.path.exists(os.environ["GO"]):
        time.sleep(0.05)
"""


def test_two_footprints_of_one_checkout_take_turns(tmp_path):
    """A second ``ghostrepo footprint`` of a checkout, started while the first one's tests run, says
    so and waits for the first to end. Before, its copy of every file and its setting of the access
    times were the first one's tests' reads (the first one's world held every file), and the first
    one's setting back after its run would have been the second's."""
    _shows_reads(tmp_path)
    repo, go, gone = tmp_path / "repo", tmp_path / "go", tmp_path / "gone"
    _write(repo, {"data/a.csv": TABLE, "data/b.csv": TABLE, "data/c.csv": TABLE, "tests/test_turn.py": TURN})
    gone.touch()  # (the second's tests do not wait)
    procs = {}

    def start(name, read, wait_for):
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONUNBUFFERED="1", READ=os.path.join("data", read),
                   IN_RUN=str(tmp_path / name), GO=str(wait_for))
        with open(tmp_path / (name + ".err"), "w") as err:
            procs[name] = subprocess.Popen(
                [sys.executable, "-m", "ghostrepo", "footprint", str(repo), "-o", str(tmp_path / (name + ".json")),
                 "--", "-q", "-p", "no:cacheprovider", "tests"],
                env=env, stdout=subprocess.DEVNULL, stderr=err)

    def until(done, secs=120):
        end = time.time() + secs
        while not done() and time.time() < end:
            time.sleep(0.05)
        return done()

    try:
        start("first", "a.csv", go)
        assert until(lambda: (tmp_path / "first").exists() or procs["first"].poll() is not None)
        start("second", "b.csv", gone)
        until(lambda: "waiting for it to end" in (tmp_path / "second.err").read_text()
              or procs["second"].poll() is not None)
        waited = "waiting for it to end" in (tmp_path / "second.err").read_text()
        ran = (tmp_path / "second").exists()
    finally:
        go.touch()
        for p in procs.values():
            try:
                p.wait(300)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
    for name, p in procs.items():
        assert p.returncode == 0, (tmp_path / (name + ".err")).read_text()
    assert waited and not ran
    worlds = {n: set(json.loads((tmp_path / (n + ".json")).read_text())["lines"]) for n in procs}
    assert worlds == {"first": {"data/a.csv"}, "second": {"data/b.csv"}}


# --- the review: directories listed from C code or by another program ------------------------------------------

def test_what_a_run_lists_whatever_lists_it(tmp_path):
    """Listed by another program (``ls``, ``find``, a shell's pattern): listed, as ``D`` records
    beside the open log; a name looked up there (a file read or probed, the directory entered) or
    made there: not listed."""
    _shows_reads(tmp_path)
    tree = tmp_path / "tree"
    _write(tree, {"data/a.csv": TABLE, "data/sub/b.csv": TABLE, "docs/r.txt": "r\n", "pkg/__init__.py": "",
                  "out/keep.txt": "", "skipped/x.txt": "x\n"})
    reads = footprint.AtimeReads(str(tree), ("skipped",))
    script = ("ls data; find docs; for f in pkg/*; do :; done; cat data/sub/b.csv; test -f data/a.csv; ls skipped; "
              "echo x > out/new.txt; cd data/sub")
    subprocess.run(script, shell=True, cwd=str(tree), check=True, capture_output=True)
    assert reads.listed() == ["data", "docs", "pkg"]
    assert reads.read() == [os.path.join("data", "sub", "b.csv")]
    log = tmp_path / "open.log"
    reads.log(str(log))
    assert TaskEnv.open_records(str(log)) == [os.path.join("data", "sub", "b.csv"), "D data", "D docs", "D pkg"]
    root = footprint.AtimeReads(str(tree))
    subprocess.run(["ls"], cwd=str(tree), check=True, capture_output=True)
    root.log(str(log))
    assert root.listed() == ["."] and TaskEnv.open_records(str(log)) == ["D "]


# a module that counts the entries of ``data`` as a library that looks at a file's siblings does:
# libc's opendir and readdir ("." and ".." are two of them)
C_LIST = """import ctypes

_libc = ctypes.CDLL(None)
_libc.opendir.restype = ctypes.c_void_p
_libc.opendir.argtypes = [ctypes.c_char_p]
_libc.readdir.restype = ctypes.c_void_p
_libc.readdir.argtypes = [ctypes.c_void_p]
_libc.closedir.argtypes = [ctypes.c_void_p]


def entries():
    d = _libc.opendir(b"data")
    if not d:
        return -1
    n = 0
    while _libc.readdir(d):
        n += 1
    _libc.closedir(d)
    return n - 2
"""


def test_the_footprint_discloses_a_directory_its_tests_list_from_c_code(tmp_path, py):
    """The tests count the entries of ``data`` from C. The footprint's world has the directory as
    listed (its names: none of its files is read), and the reconstruction built from it grades as
    the checkout does; before, it lacked the directory, and failed the test with nothing logged."""
    _needs_pytest(py)
    _shows_reads(tmp_path)
    repo, world, ghost = tmp_path / "repo", tmp_path / "fp.json", tmp_path / "ghost"
    _write(repo, {"pkg/__init__.py": "", "pkg/count.py": C_LIST, "data/a.csv": TABLE, "data/b.csv": TABLE,
                  "data/c.csv": TABLE,
                  "tests/test_count.py": "from pkg.count import entries\n\n\ndef test_entries():\n"
                                         "    assert entries() == 3\n"})
    assert _real(py, repo)[0] == "pass"
    p = _gr("footprint", str(repo), "-o", str(world), "--python", py, "--", "-q", "-p", "no:cacheprovider", "tests")
    assert p.returncode == 0, p.stdout + p.stderr
    w = json.loads(world.read_text())
    assert "data" in w["complete_dirs"] and not any(k.startswith("data/") for k in w["lines"]), w
    b = _gr("build", str(world), str(ghost), "--verifier-from", str(repo))
    assert b.returncode == 0, b.stdout + b.stderr
    g = _grade(tmp_path, py, ghost)
    assert g["verdict"] == "pass", g


LIST = "import os, sys; sys.stdout.write(str(len(os.listdir(sys.argv[1]))))"


def _tests_list_natively(cmd, cwd=None, env=None, timeout=None, hit_log=None, **kw):
    """As ``_tests_read_natively``, where the tests' setup counts the entries of ``data`` in a
    process without the hooks: ``test_x`` passes iff it finds both (the table and notes, which no
    run reads)."""
    p = subprocess.run([sys.executable, "-I", "-c", LIST, "data"], cwd=cwd, capture_output=True, text=True)
    core = os.path.join(cwd, "acme", "core.py")
    ok = p.stdout == "2" and os.path.isfile(core) and b"X = 2" in A.read(core)
    if env.get("GHOST_TRACE_OUT"):
        with open(env["GHOST_TRACE_OUT"] + ".1", "w") as fh:
            json.dump({"acme/core.py": [1]}, fh)
    return (0 if ok else 1), ("PASSED " if ok else "FAILED ") + A.F2P + "\n"


def test_the_audit_s_footprint_regimes_have_what_the_tests_list_natively(tmp_path, request, monkeypatch):
    """``dyn_run._run`` with tests that list a directory where no hook sees it: every footprint
    regime has it as listed, and grades every candidate as the checkout does. Before, none had it:
    each graded the passing candidate a failure with nothing logged."""
    _shows_reads(tmp_path)
    monkeypatch.setitem(A.TRACKED, "data/table.csv", TABLE)
    monkeypatch.setitem(A.TRACKED, "data/notes.csv", "n\n")
    meta, trajs = request.getfixturevalue("task")
    monkeypatch.setattr(dyn_run, "TaskEnv", NativeEnv)
    monkeypatch.setattr(runner, "run_watched", _tests_list_natively)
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
