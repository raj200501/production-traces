"""Real and reconstructed Python environments for grading candidate patches.

One virtualenv per task holds the task's third-party dependencies. The project is installed
editable so that its dependencies resolve, then the import hooks of that install are scrubbed
(its metadata stays), so every test run imports the repository code from the tree it runs in and
can never fall back to the real checkout. The same interpreter then grades a patch in the real
checkout and in any reconstruction of it, and the only thing that differs between the two runs is
the repository content. Runs outside the real checkout log any access to it as a ``leak`` hit.
"""

from __future__ import annotations

import ast
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Container, Iterable, Mapping, Optional

from .footprint import AtimeReads
from .ghost import COMPLETE_DIRS_MANIFEST, FILLER_QUOTE, SITECUSTOMIZE

# The interpreter of every task environment (GHOST_PY): a path, used as given, or a version request
# that uv resolves among the Python builds it manages, downloading one if none is installed. Never a
# python3.9 that happens to be on PATH: uv prefers that to a download by default, and another build
# of 3.9 is another interpreter. The default names the audit's interpreter, uv's CPython 3.9.25: a
# bare "3.9" takes whichever 3.9 uv already has. Each task's result records the version it ran
# (TaskEnv.python_version), so a run on another one shows.
PY = os.environ.get("GHOST_PY", "cpython@3.9.25")
# uv's own settings for which Pythons a version request may take. For a task environment
# --managed-python decides that, and uv refuses the flag beside some of them, so `uv venv` runs
# without them.
UV_PYTHON_SETTINGS = ("UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON", "UV_PYTHON_PREFERENCE")
# The nebius evaluation logs are dated September 2024: resolve dependencies as of then.
EXCLUDE_NEWER = os.environ.get("GHOST_EXCLUDE_NEWER", "2024-09-01T00:00:00Z")
# With an older cutoff, setuptools still comes from mid-2023 (68.x). Editable builds need 64+, and
# 71+ prefers an installed `packaging` to its own copy, which breaks against an old `packaging`.
SETUPTOOLS_FLOOR = "2023-06-30T00:00:00Z"

STATUS_RE = re.compile(r"^(PASSED|FAILED|ERROR|XFAIL|XPASS|SKIPPED) (.+)$")

# What a run in a reconstruction logs about reaching what the reconstruction does not know, in
# tiers. Core: it executed a filled gap or imported a stub module, or the hooks did not load
# ("hookfail"), or the candidate patch could not be applied to the reconstruction ("patchfail":
# what was applied before the failure is not the patched program). Main, the abstaining grader's
# signal: core, or it looked up a name a partial module lacks, or a failing run looked up a name the
# reconstruction defines nowhere, or it read a data file the reconstruction has only in part, or it
# found missing, or used otherwise, a path known to exist that the reconstruction lacks or a path
# below one or below a name it knows only to exist (written empty, it may be a directory), or could
# not run a file of the repository ("pathgap"), or it looked for the
# __init__.py of a package whose own file the reconstruction does not know, or asked the package
# for what that file gives ("nsinit"). Any: also failed imports under a package the
# reconstruction has and probes or reads of paths it does not have, which real repositories
# produce too (optional dependencies, probing for files), and other programs a test started (which
# may read the reconstruction's files unmonitored). A child Python that runs without the hooks
# ("child") is main: a gap there is an unlogged NameError. So is a run that touched the real
# checkout ("leak", logged only where GHOST_FORBID names one, as in the audit): what it read is
# not the reconstruction's, so its verdict may be the real repository's. A gap or a stub import
# whose record the hooks could not write (no descriptor left, a full disk, a test that closed the
# log) but whose exception shows in the run's output is read from there ("gap_out", "stub_out"):
# core, as the records it stands for.
SIGNAL_CORE = ("gap", "stub", "hookfail", "patchfail", "gap_out", "stub_out")
SIGNAL_MAIN = SIGNAL_CORE + ("undef", "undef_out", "datagap", "nsinit", "tryexit", "child", "dirgap",
                             "pathgap", "leak")
SIGNAL_ANY = SIGNAL_MAIN + ("nomodule", "nofile", "extproc")
HOOKFAIL_MARK = "Error in sitecustomize"

SITE_EXTRA = r'''
import os as _os, sys as _sys
_root = _os.environ.get("GHOST_ROOT")
_forbid = _os.environ.get("GHOST_FORBID")
if _forbid:
    # a run in a reconstruction must never touch the real checkout: log every module loaded from it
    # and every file opened under it
    import atexit as _atexit0
    _forbid_roots = tuple({_os.path.abspath(_forbid) + _os.sep, _os.path.realpath(_forbid) + _os.sep})
    _ghost_track_open_at()
    _forbid_bases = tuple(r[:-len(_os.sep)] for r in _forbid_roots)
    def _leak_names(w):
        # a word of a command line that names the real checkout or a path below it (not another
        # directory whose name only begins the same)
        for b in _forbid_bases:
            i = w.find(b)
            while i >= 0:
                j = i + len(b)
                if ((i == 0 or not (w[i - 1].isalnum() or w[i - 1] in "._-"))
                        and (j == len(w) or not (w[j].isalnum() or w[j] in "._-"))):
                    return True
                i = w.find(b, i + 1)
        return False
    def _leak_child(ev, args):
        # A program a test starts reads what no hook of this process sees: one given the real
        # checkout, as a word of its command line or as the directory it starts in, reads it.
        try:
            cwd = None
            if ev == "subprocess.Popen":
                exe, argv, cwd = args[0], args[1], args[2]
            elif ev == "os.spawn":
                exe, argv = args[1], args[2]
            elif ev == "os.system":
                exe, argv = None, [args[0]]
            else:  # os.exec, os.posix_spawn
                exe, argv = args[0], args[1]
            if isinstance(argv, (str, bytes, _os.PathLike)):
                argv = [argv]
            words = [exe, cwd if cwd is not None else _gosn.getcwd()] + list(argv or ())
            for w in words:
                if w is None:
                    continue
                w = _gosn.fsdecode(w) if isinstance(w, (bytes, _os.PathLike)) else str(w)
                if _leak_names(w):
                    _ghost_note("leak", "child:" + w[:200])
                    return
        except Exception:
            pass
    def _leak_open(ev, args):
        # (os and os.path as the hooks bound them at startup: a test's mock sees none of this)
        if ev == "open" and args and isinstance(args[0], (str, bytes, _os.PathLike)):
            try:
                p = _ghost_opened(args[0])
            except Exception:
                return
            if p is not None and p.startswith(_forbid_roots):
                _ghost_note("leak", "open:" + p)
        elif ev in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system"):
            _leak_child(ev, args)
        elif ev == "os.chdir" and args:
            # (a program started from there reads the real checkout through relative names)
            try:
                d = args[0]
                p = (_gosn.readlink("/proc/self/fd/%d" % d) if isinstance(d, int)
                     else _ghost_opened(d))
                if p is not None and (p + _os.sep).startswith(_forbid_roots):
                    _ghost_note("leak", "chdir:" + p)
            except Exception:
                pass
    _sys.addaudithook(_leak_open)
    def _leak_modules():
        for _n, _m in list(_sys.modules.items()):
            _f = getattr(_m, "__file__", None)
            try:
                if _f and _gp.realpath(_f).startswith(_forbid_roots):
                    _ghost_note("leak", "module:" + _n)
            except Exception:
                pass
    _atexit0.register(_leak_modules)
_log = _os.environ.get("GHOST_OPEN_LOG")
_trace = _os.environ.get("GHOST_TRACE_OUT")
if _root:
    _roots = tuple({_os.path.abspath(_root) + _os.sep, _os.path.realpath(_root) + _os.sep})
if _log and _root:
    # what a run reads from the repository besides executing it: files opened ("path"), directories
    # listed ("D path") and paths probed for existence ("S path"; os.path.exists and friends raise
    # no audit event, so os.stat is wrapped). And, only to tell what the repository lacks
    # (footprint.access_facts' known_absent), the other paths it touches ("U path"): one it makes,
    # removes, moves, links, changes or enters (the events of _ghost_path_args), one os.lstat or
    # os.access does not find, and the __init__.py of a namespace package it imported (below). One
    # file per process, merged by the reader. Nothing
    # here may change what the run does: names are written as os.fsdecode gives them (bytes that
    # are no UTF-8 as surrogates), nothing raises into the program, and os.stat stays a builtin to
    # it (_GhostOsFunc: in os.supports_*, not bound as a method in a class body), as do os.lstat
    # and os.access.
    _fh = open("%s.%d" % (_log, _os.getpid()), "a", encoding="utf-8", errors="surrogateescape")
    _seen_paths = set()
    _ghost_track_open_at()
    def _note_path(tag, p, dir_fd=None):
        # (a name opened or probed relative to a directory descriptor is resolved through it)
        try:
            p = _ghost_opened(p, dir_fd)
            if p is None:
                return
            for r in _roots:
                if p.startswith(r) or p + _os.sep == r:
                    rec = tag + p[len(r):]
                    if rec not in _seen_paths:
                        _seen_paths.add(rec)
                        _fh.write(rec + "\n")
                        _fh.flush()
                    return
        except Exception:
            pass
    def _hook(ev, args):
        if not args:
            return
        if ev == "open" and isinstance(args[0], (str, bytes, _os.PathLike)):
            _note_path("", args[0])
        elif ev in ("os.listdir", "os.scandir") and isinstance(args[0], (str, bytes, _os.PathLike)):
            _note_path("D ", args[0])
        elif ev in ("os.listdir", "os.scandir") and isinstance(args[0], int):
            _note_path("D ", ".", args[0])  # through a descriptor (os.fwalk): the directory it is open on
        elif ev in _ghost_path_args:
            try:
                for i, d in _ghost_path_args[ev]:
                    if isinstance(args[i], (str, bytes, _os.PathLike)):
                        _note_path("U ", args[i], None if d is None or args[d] == -1 else args[d])
            except Exception:
                pass
        elif ev == "import" and isinstance(args[0], str):
            try:
                n = args[0]
                while n:  # the module and each package above it
                    if n not in _ns_done:
                        _ns_wait[n] = None
                    n = n.rpartition(".")[0]
            except Exception:
                pass
        if _ns_wait and ev in _NS_LOOK:
            _ns_look()
    # A namespace package of the repository that the run imported: the import system found no
    # __init__.py in its directory (a stat that no hook here sees), and listed the directory only if
    # it imported a module from it. Each directory of it in the repository that lacks that file
    # gets a "U" record, so the footprint knows so (known_absent) and its reconstruction makes no
    # stand-in there whose import is logged (write_unknown_inits). Looked for in every module left
    # at exit, and, for a run that ends without exit handlers (os._exit: a forked child, a
    # timeout), in each module an import names: it raises its event for the module, then for each
    # package above it not imported yet, before it imports the first of them, so each is looked at
    # once it is there, at the events that follow (the import system lists the directories it
    # searches, opens a module's file, runs its code; a package imported alone, last, is seen at
    # exit only). A plain module only (another kind may load itself when asked). A directory that
    # has the file is no record: a .pth line (setuptools' namespace lines) may have added it to the
    # path of a namespace package made elsewhere, without running the file, and the run used
    # nothing there (a "U" record of a file that exists would disclose it whole).
    _ns_done = set()
    _ns_wait = {}  # (in order; one whose import failed never is there: only the last 64 wait)
    _NS_LOOK = frozenset(("import", "open", "os.listdir", "os.scandir", "exec"))
    def _ns_look():
        try:
            for n in list(_ns_wait):
                m = _sys.modules.get(n)
                if m is not None:
                    _ns_wait.pop(n, None)
                    _ns_done.add(n)
                    _note_ns(m)
            while len(_ns_wait) > 64:
                _ns_wait.pop(next(iter(_ns_wait)), None)
        except Exception:
            pass
    def _note_ns(m):
        try:
            if type(m) is not type(_sys):
                return
            spec = m.__dict__.get("__spec__")
            if spec is None or spec.origin not in (None, "namespace") or spec.submodule_search_locations is None:
                return
            p = m.__dict__.get("__path__")
            if type(p) is _gfxp._NamespacePath:
                p = vars(p).get("_path")  # (its own list: reading it searches nothing)
            for loc in list(p) if type(p) is list else ():
                if isinstance(loc, str):
                    f = _os.path.join(loc, "__init__.py")
                    try:
                        _g_lstat(f)  # (unwrapped: no record of its own)
                    except (FileNotFoundError, NotADirectoryError):
                        _note_path("U ", f)
        except Exception:
            pass
    def _ns_left():
        for m in list(_sys.modules.values()):
            _note_ns(m)
    import atexit as _atexit1
    _atexit1.register(_ns_left)
    _sys.addaudithook(_hook)
    class _FootprintStat(_GhostOsFunc):
        __slots__ = ()
        def __call__(self, *a, **k):
            p = a[0] if a else k.get("path")
            if isinstance(p, (str, bytes, _os.PathLike)):
                _note_path("S ", p, k.get("dir_fd"))
            return self._f(*a, **k)
    _ghost_wrap_os("stat", _FootprintStat)
    class _FootprintMiss(_GhostOsFunc):
        # os.lstat and os.access (os.path.lexists, islink, a glob of a literal path): what they find
        # is probed ("S "), what they miss is used ("U ")
        __slots__ = ()
        def __call__(self, *a, **k):
            try:
                r = self._f(*a, **k)
            except (FileNotFoundError, NotADirectoryError):
                p = a[0] if a else k.get("path")
                if isinstance(p, (str, bytes, _os.PathLike)):
                    _note_path("U ", p, k.get("dir_fd"))
                raise
            p = a[0] if a else k.get("path")
            if isinstance(p, (str, bytes, _os.PathLike)):
                # os.access answers False instead of raising
                _note_path("U " if r is False else "S ", p, k.get("dir_fd"))
            return r
    for _n in ("lstat", "access"):
        _ghost_wrap_os(_n, _FootprintMiss)
if _trace and _root:
    # a minimal line tracer (no third-party dependency): every line executed in files under the
    # root, keyed by repository-relative path
    import atexit as _atexit, json as _json, threading as _threading
    _hits = {}
    def _local(frame, event, arg):
        if event == "line":
            _hits.setdefault(frame.f_code.co_filename, set()).add(frame.f_lineno)
        return _local
    def _global(frame, event, arg):
        fn = frame.f_code.co_filename
        if fn.startswith(_roots):
            return _local
        return None
    def _dump():
        out = {}
        for fn, ls in _hits.items():
            for r in _roots:
                if fn.startswith(r):
                    out.setdefault(fn[len(r):], set()).update(ls)
        # one file per process (subprocesses and xdist workers run code too); the reader merges
        with open("%s.%d" % (_trace, _os.getpid()), "w") as fh:
            _json.dump({k: sorted(v) for k, v in out.items()}, fh)
    _atexit.register(_dump)
    _sys.settrace(_global)
    _threading.settrace(_global)
'''

# module name -> PyPI distribution, for test-time imports missing from declared dependencies
MODULE_TO_DIST = {
    "yaml": "pyyaml", "dateutil": "python-dateutil", "PIL": "pillow", "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4", "attr": "attrs", "git": "gitpython", "jwt": "pyjwt",
    "Crypto": "pycryptodome", "OpenSSL": "pyopenssl", "magic": "python-magic",
    "dotenv": "python-dotenv", "docx": "python-docx", "serial": "pyserial", "cv2": "opencv-python-headless",
    "skimage": "scikit-image", "ruamel": "ruamel.yaml", "pkg_resources": "setuptools",
    "google": "protobuf", "jose": "python-jose", "multipart": "python-multipart", "slugify": "python-slugify",
    "Levenshtein": "python-Levenshtein", "socks": "pysocks", "lxml": "lxml", "toml": "toml",
    "nacl": "pynacl", "zmq": "pyzmq", "usb": "pyusb", "markdown": "markdown", "freezegun": "freezegun",
    "responses": "responses", "requests_mock": "requests-mock", "hypothesis": "hypothesis",
    "mock": "mock", "testfixtures": "testfixtures", "parameterized": "parameterized",
    "pytest_mock": "pytest-mock", "aioresponses": "aioresponses", "httpretty": "httpretty",
    "moto": "moto", "faker": "faker", "factory": "factory-boy", "ddt": "ddt", "nose": "nose",
    "typing_extensions": "typing-extensions", "importlib_metadata": "importlib-metadata",
}
FIXTURE_TO_DIST = {
    "mocker": "pytest-mock", "requests_mock": "requests-mock", "httpx_mock": "pytest-httpx",
    "freezer": "pytest-freezegun", "benchmark": "pytest-benchmark", "event_loop": "pytest-asyncio",
    "aiohttp_client": "pytest-aiohttp", "loop": "pytest-aiohttp", "datadir": "pytest-datadir",
    "shared_datadir": "pytest-datadir", "httpserver": "pytest-httpserver", "respx_mock": "respx",
    "snapshot": "syrupy", "capture_logs": "structlog", "caplog": None, "subtests": "pytest-subtests",
    "fs": "pyfakefs", "time_machine": "time-machine", "lazy_fixture": "pytest-lazy-fixture",
}
# pytest options that plugins define. A project whose configuration passes one (addopts) cannot
# start pytest without the plugin: the run ends at argument parsing, before any test is collected.
# An option matches a key exactly or extends it with "-" (--cov-branch is --cov's).
PYTEST_OPTION_TO_DIST = {
    "--cov": "pytest-cov", "--no-cov": "pytest-cov", "-n": "pytest-xdist", "--numprocesses": "pytest-xdist",
    "--dist": "pytest-xdist", "--maxprocesses": "pytest-xdist", "--forked": "pytest-forked",
    "--timeout": "pytest-timeout", "--timeout_method": "pytest-timeout", "--doctest-plus": "pytest-doctestplus",
    "--doctest-rst": "pytest-doctestplus", "--mypy": "pytest-mypy", "--asyncio-mode": "pytest-asyncio",
    "--reruns": "pytest-rerunfailures", "--only-rerun": "pytest-rerunfailures", "--benchmark": "pytest-benchmark",
    "--flake8": "pytest-flake8", "--black": "pytest-black", "--isort": "pytest-isort", "--pylint": "pytest-pylint",
    "--pycodestyle": "pytest-pycodestyle", "--pydocstyle": "pytest-pydocstyle", "--ruff": "pytest-ruff",
    "--mpl": "pytest-mpl", "--remote-data": "pytest-remotedata", "--hypothesis": "hypothesis",
    "--html": "pytest-html", "--randomly": "pytest-randomly",
    "--random-order": "pytest-random-order", "--snapshot-update": "syrupy", "--instafail": "pytest-instafail",
    "--nbval": "nbval", "--disable-socket": "pytest-socket", "--allow-hosts": "pytest-socket",
    "--record-mode": "pytest-recording", "--block-network": "pytest-recording", "--vcr-record": "pytest-vcr",
    "--count": "pytest-repeat", "--reuse-db": "pytest-django", "--ds": "pytest-django",
    "--nomigrations": "pytest-django", "--create-db": "pytest-django", "--md-report": "pytest-md-report",
    "--codeblocks": "pytest-codeblocks", "--testmon": "pytest-testmon", "--memray": "pytest-memray",
}


def plugin_for_option(opt: str) -> Optional[str]:
    """The distribution that defines a pytest command-line option, if known."""
    opt = opt.split("=", 1)[0]
    if re.fullmatch(r"-n\w*", opt):  # -n auto, -n4, -nauto
        return "pytest-xdist"
    best = None
    for key, dist in PYTEST_OPTION_TO_DIST.items():
        if dist and (opt == key or opt.startswith(key + "-")) and (best is None or len(key) > len(best[0])):
            best = (key, dist)
    return best[1] if best else None


def uv() -> str:
    """The uv that builds task environments: GHOST_UV (a path or a command), else ``uv`` on PATH. Made
    absolute: installs run in the checkout."""
    named = os.environ.get("GHOST_UV")
    path = shutil.which(named or "uv")
    if path:
        return os.path.abspath(path)
    if named:
        raise RuntimeError(f"GHOST_UV={named} is not an executable: set it to uv's path, or unset it to use "
                           "the uv on PATH.")
    raise RuntimeError("uv not found: task environments are built with uv. Install it "
                       "(https://docs.astral.sh/uv/getting-started/installation/) or set GHOST_UV to its path.")


def task_python() -> str:
    """The version of the interpreter task environments get, from a throwaway one made as
    ``TaskEnv.install`` makes them. Raises when none can be made (no uv, no CPython for GHOST_PY), so
    that a script stops before its first task instead of recording every task as failed."""
    with tempfile.TemporaryDirectory(prefix="ghost_venv_") as work:
        env = TaskEnv(work, "", "")
        if not env.make_venv():
            raise RuntimeError(f"cannot make a task environment with GHOST_PY={PY}: " + "\n".join(env.log))
        return env.python_version()


def sh(cmd, cwd=None, env=None, timeout=None, input=None) -> tuple:
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout, input=input)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or b"") + (ex.stderr or b"")
        return "timeout", out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out)


# A test run that has logged this many core-tier records is stopped. Its verdict is withheld by the
# abstaining grader already, and a gap a program retries without end runs until the timeout: a
# multiprocessing pool whose initializer is a gap respawns its workers for ever (EXtra-data's
# ignore_sigint, about 47 workers a second, each logging the gap). In the audit's 24,276 runs and
# the 3,808 runs of the first re-run, no run logged more than 76 core-tier records.
STORM_LIMIT = 1000


def _proc_state(pid: int) -> Optional[tuple]:
    """``(state, session)`` of a process, from /proc; None once it is gone."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as fh:
            f = fh.read().rsplit(b") ", 1)[1].split()
        return f[0].decode("ascii", "replace"), int(f[3])
    except (OSError, IndexError, ValueError):
        return None


def _proc_environ(pid: int) -> list:
    try:
        with open(f"/proc/{pid}/environ", "rb") as fh:
            return fh.read().split(b"\0")
    except OSError:
        return []


def _own_line() -> set:
    """This process and its ancestors: never stopped by stop_processes."""
    out, pid = set(), os.getpid()
    while pid > 1 and pid not in out:
        out.add(pid)
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:
                pid = int(fh.read().rsplit(b") ", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return out


def stop_processes(session: Optional[int] = None, environ: Iterable[bytes] = (),
                   below: Iterable[bytes] = ()) -> int:
    """Kill (SIGKILL) every process of ``session``, and every process whose environment holds one
    of the entries ``environ`` (``b"NAME=value"``) or an entry that starts with one of ``below``,
    again until none is left (one may be starting others). Processes inherit the environment, so a
    test's process that left the run's session (``setsid``, a double fork) still names the run's
    hit log in it. This process and its ancestors are spared. Linux only (it reads /proc):
    elsewhere it stops nothing. Returns how many processes it killed."""
    environ, below = set(environ), tuple(below)
    if not os.path.isdir("/proc/self"):
        return 0
    spared, killed = _own_line(), set()
    for _ in range(50):
        found = []
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) in spared:
                continue
            pid = int(d)
            st = _proc_state(pid)
            if st is None or st[0] in ("Z", "X"):
                continue
            if session is not None and st[1] == session:
                found.append(pid)
            elif (environ or below) and any(e in environ or (below and e.startswith(below))
                                            for e in _proc_environ(pid)):
                found.append(pid)
        if not found:
            break
        for pid in found:
            try:
                os.kill(pid, signal.SIGKILL)
                killed.add(pid)
            except OSError:
                pass
        time.sleep(0.02)
    return len(killed)


def _exited(p: subprocess.Popen) -> bool:
    """Whether ``p`` has exited, without reaping it: while it is not reaped its pid, and so its
    process group and session id, cannot be taken by another process."""
    if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
        try:
            return os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
        except ChildProcessError:
            return True
    return p.poll() is not None


def _stop_run(p: subprocess.Popen, env: Optional[Mapping[str, str]]) -> None:
    """Stop what is left of a run: its process group, the rest of its session, and every process
    whose environment names the run's hit log; then reap the command."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    log = (env or {}).get("GHOST_HIT_LOG")
    mine = log and log != os.environ.get("GHOST_HIT_LOG")
    stop_processes(session=p.pid, environ=[b"GHOST_HIT_LOG=" + os.fsencode(log)] if mine else ())
    p.wait()


def run_watched(cmd, cwd=None, env=None, timeout=None, hit_log: Optional[str] = None,
                limit: int = STORM_LIMIT, poll: float = 0.25) -> tuple:
    """Run a test command and return ``(rc, output)`` as ``sh`` does (stdout, then stderr).

    The command runs in a session of its own. It is stopped at the timeout (rc ``"timeout"``) or
    once ``hit_log`` holds ``limit`` core-tier records (rc ``"storm"``); what it printed until then
    is returned. However the run ends, and also when this function is interrupted (KeyboardInterrupt,
    or SystemExit from a signal handler), every process of the command's session is stopped with
    it, and so is every process whose environment names the run's hit log (``env``'s
    GHOST_HIT_LOG): servers a test left behind, and processes that left the session."""
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        try:
            t0 = time.monotonic()
            off, core, rest, why = 0, 0, b"", None
            nap, last = 0.0005, t0
            while why is None:
                if _exited(p):
                    break
                time.sleep(nap)
                nap = min(2 * nap, 0.05)
                now = time.monotonic()
                if now - last < poll:
                    continue
                last = now
                if timeout is not None and now - t0 > timeout:
                    why = "timeout"
                elif hit_log:
                    try:
                        with open(hit_log, "rb") as fh:
                            fh.seek(off)
                            data = fh.read()
                    except OSError:
                        data = b""
                    if data:
                        off += len(data)
                        lines = (rest + data).split(b"\n")
                        rest = lines.pop()
                        core += sum(1 for ln in lines if ln.split(b" ", 1)[0].decode("ascii", "replace") in SIGNAL_CORE)
                        if core >= limit:
                            why = "storm"
        finally:
            _stop_run(p, env)
        fo.seek(0)
        fe.seek(0)
        out = (fo.read() + fe.read()).decode("utf-8", "replace")
    return (why if why else p.returncode), out


def parse_statuses(out: str, known: set[str]) -> dict[str, str]:
    """Per-test statuses from ``pytest -rA`` short-summary lines, for the test ids in ``known``."""
    st: dict[str, str] = {}
    for line in out.splitlines():
        m = STATUS_RE.match(line.rstrip())
        if not m:
            continue
        status, rest = m.group(1), m.group(2)
        if rest in known:
            st.setdefault(rest, status)
            continue
        i = rest.find(" - ")
        while i != -1:
            if rest[:i] in known:
                st.setdefault(rest[:i], status)
                break
            i = rest.find(" - ", i + 1)
    return st


def copytree(src: str, dst: str) -> None:
    shutil.copytree(src, dst, symlinks=True)


_MISSING_RES = [
    ("name", re.compile(r"NameError: name '(\w+)' is not defined")),
    ("mod", re.compile(r"ImportError: cannot import name '(\w+)' from '([\w.]+)'")),
    ("mod", re.compile(r"AttributeError: module '([\w.]+)' has no attribute '(\w+)'")),
    ("type", re.compile(r"AttributeError: type object '(\w+)' has no attribute '(\w+)'")),
    ("obj", re.compile(r"AttributeError: '(\w+)' object has no attribute '(\w+)'")),
    ("nomod", re.compile(r"No module named '([\w.]+)'")),
]
_BUILTIN_TYPES = {"NoneType", "str", "int", "float", "bool", "bytes", "dict", "list", "tuple", "set",
                  "frozenset", "object", "type", "function", "method", "module", "generator"}


def missing_names(out: str, cap: int = 50) -> list[str]:
    """Names a failing run looked up and did not find, from the error messages in its output:
    ``name:N``, ``mod:M:N`` (module M lacks N), ``type:T:N`` / ``obj:T:N`` (class T lacks N),
    ``nomod:M`` (module M could not be imported)."""
    found: set[str] = set()
    for kind, rx in _MISSING_RES:
        for m in rx.findall(out):
            if kind == "name":
                found.add(f"name:{m}")
            elif kind == "nomod":
                found.add(f"nomod:{m}")
            elif kind == "mod":
                name, mod = (m[0], m[1]) if rx.pattern.startswith("ImportError") else (m[1], m[0])
                found.add(f"mod:{mod}:{name}")
            elif m[0] not in _BUILTIN_TYPES:
                found.add(f"{kind}:{m[0]}:{m[1]}")
        if len(found) >= cap:
            break
    return sorted(found)[:cap]


# a gap's exception as a traceback, pytest's report or a repr shows it (not the name alone: a
# listing of builtins holds that too), any filler as a reader that read it without running it
# quotes it (ghost.FILLER_QUOTE: a compiler that refused it, a linter), and a stub module's
# ImportError (ghost.SITECUSTOMIZE)
_GAP_OUT_RE = re.compile(r"^.*(?:__GhostGap__(?::|\(|$)|" + FILLER_QUOTE + r").*$", re.M)
_STUB_OUT_RE = re.compile(r"ghost repo: module (\S+) was never witnessed in the trace")


def lost_records(out: str, kinds: Container[str]) -> list[tuple[str, str]]:
    """``(kind, what)`` records that a run's output shows and its hit log (whose kinds are
    ``kinds``) lacks: a gap's exception or a quoted filler without a "gap" record ("gap_out", with
    the output line), a stub module's ImportError without a "stub" record ("stub_out", with the
    module). The hooks log either before raising it, and a quote an exception pytest reports holds,
    so the record is missing only when they could not write it (no descriptor left, a full disk, a
    test that closed the log's descriptor) or the quote reached no such exception (a child's output,
    a warning)."""
    recs = []
    if "gap" not in kinds:
        m = _GAP_OUT_RE.search(out)
        if m:
            recs.append(("gap_out", m.group(0).strip()[:200]))
    if "stub" not in kinds:
        recs += [("stub_out", mod) for mod in dict.fromkeys(_STUB_OUT_RE.findall(out))]
    return recs


def remove_tree(path: str) -> None:
    """Remove a directory a run used, with whatever the run left in it (directories it took the
    write or search permission from included). A link is removed, never followed: chmod would
    change its target, outside the directory."""
    shutil.rmtree(path, ignore_errors=True)
    if os.path.lexists(path) and not os.path.islink(path):
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
        for dp, dns, _ in os.walk(path):  # top down: each directory is opened up before it is entered
            for d in dns:
                p = os.path.join(dp, d)
                if os.path.islink(p):  # os.walk lists links to directories here, and does not enter them
                    continue
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
        shutil.rmtree(path, ignore_errors=True)


# A run's directory (TaskEnv.run_tests) holds the path of its TMPDIR, which is outside the work
# directory: a sweep after the process that ran it was killed finds it there (run_tmpdirs).
TMP_RECORD = "tmpdir"
_TMP_NAME = re.compile(r"g[a-z0-9_]{8}")  # what mkdtemp(prefix="g") names, and nothing else


def run_tmpdirs(work: str) -> list[str]:
    """The TMPDIRs that runs in ``work`` (a TaskEnv's work directory, or a directory of them) made
    outside it and did not remove: their process was killed. Only a directory that run_tests could
    have made counts (named by mkdtemp, in this process's temporary directory, not a link): a test
    can write the record."""
    base = os.path.abspath(tempfile.gettempdir())
    w = glob.escape(work)
    out = []
    for rec in sorted(glob.glob(os.path.join(w, "runs", "*", TMP_RECORD))
                      + glob.glob(os.path.join(w, "*", "runs", "*", TMP_RECORD))):
        try:
            with open(rec, encoding="utf-8", errors="replace") as fh:
                t = fh.read()
        except OSError:
            continue
        if (os.path.isabs(t) and os.path.dirname(t) == base and _TMP_NAME.fullmatch(os.path.basename(t))
                and os.path.isdir(t) and not os.path.islink(t)):
            out.append(t)
    return out


def python_text(tree: str) -> str:
    """All Python source under ``tree``, concatenated (for ``unresolved``'s ``before``)."""
    texts = []
    for dp, dns, fns in os.walk(tree):
        dns[:] = [x for x in dns if x not in (".git", "__pycache__")]
        for fn in fns:
            if fn.endswith(".py"):
                try:
                    with open(os.path.join(dp, fn), encoding="utf-8", errors="replace") as fh:
                        texts.append(fh.read())
                except OSError:
                    pass
    return "\n".join(texts)


# Run by an environment's interpreter from an empty directory, with the path of a file to write: what
# it imports with no tree on sys.path, as {name: kind}. Kinds: "module", "stdlib" (a module of the
# standard library that is not a package), "package" (a regular one) and "namespace": a directory
# with no __init__.py on sys.path, or a package that extends its path over sys.path the old way
# (pkgutil, pkg_resources). A repository may hold a portion of a namespace package, so what the
# portions hold is listed too (three levels deep), read off the file system: importing a package
# runs its code, while find_spec finds a top-level name without importing it.
_IMPORTABLE_PROBE = r"""
import importlib.util, json, os, pkgutil, re, sys, sysconfig
sys.path[:] = [p for p in sys.path if p]  # -c puts the working directory first
STD = os.path.realpath(sysconfig.get_paths()["stdlib"]) + os.sep
OLD_NS = re.compile(r"extend_path\(\s*__path__|declare_namespace\(\s*__name__")


def old_namespace(init):
    try:
        with open(init, errors="replace") as fh:
            return bool(OLD_NS.search(fh.read()))
    except OSError:
        return False


def kind(name):
    try:
        spec = importlib.util.find_spec(name)
    except Exception:  # a module that a .pth line made at startup with no spec
        mod = sys.modules.get(name)
        return None if mod is None else "namespace" if hasattr(mod, "__path__") else "module"
    if spec is None:
        return None
    if spec.submodule_search_locations is None:
        where = os.path.realpath(spec.origin or "")
        std = spec.origin in ("built-in", "frozen") or (
            where.startswith(STD) and not {"site-packages", "dist-packages"} & set(where.split(os.sep)))
        return "stdlib" if std else "module"
    return "namespace" if spec.origin in (None, "namespace") or old_namespace(spec.origin) else "package"


def dirs(path):
    try:
        return {e for e in os.listdir(path)
                if e.isidentifier() and e != "__pycache__" and os.path.isdir(os.path.join(path, e))}
    except OSError:  # a zip archive, or a path that does not exist
        return set()


names = set(sys.builtin_module_names) | set(getattr(sys, "stdlib_module_names", ()))
names |= {n.split(".")[0] for n in sys.modules} | {m.name for m in pkgutil.iter_modules()}
names |= {e for p in sys.path for e in dirs(p)}
out = {n: k for n, k in ((n, kind(n)) for n in names) if k}
todo = [(n, [os.path.join(p, n) for p in sys.path]) for n, k in out.items() if k == "namespace"]
while todo:
    name, locs = todo.pop()
    for m in pkgutil.iter_modules(locs):  # a module or a regular package in any portion comes first
        init = os.path.join(getattr(m.module_finder, "path", ""), m.name, "__init__.py")
        out.setdefault(name + "." + m.name,
                       "namespace" if m.ispkg and old_namespace(init) else "package" if m.ispkg else "module")
    for e in {e for d in locs for e in dirs(d)}:
        if out.setdefault(name + "." + e, "namespace") == "namespace" and name.count(".") < 2:
            todo.append((name + "." + e, [os.path.join(d, e) for d in locs]))
with open(sys.argv[1], "w") as fh:
    json.dump(out, fh)
"""


def importable_tops(python: str) -> dict[str, str]:
    """The modules ``python`` imports without any repository tree, the standard library and what
    is installed, with their kinds (see ``_IMPORTABLE_PROBE``): top-level names, and the names
    below namespace packages. One run of the interpreter, from an empty directory and with no
    PYTHONPATH; it writes to a file, so what the interpreter prints at startup does not matter. An
    installed copy of the project would make the project importable; the audit's environments have
    the hooks of its editable install scrubbed (``TaskEnv.scrub_editable``)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "GHOST_"))}
    with tempfile.TemporaryDirectory(prefix="ghost_tops_") as cwd:
        listing = os.path.join(cwd, "modules.json")
        p = subprocess.run([python, "-c", _IMPORTABLE_PROBE, listing], cwd=cwd, env=env, capture_output=True,
                           text=True, errors="replace", timeout=600)
        if p.returncode != 0 or not os.path.exists(listing):
            raise RuntimeError(f"{python} could not list its importable modules: {p.stderr[-1000:]}")
        with open(listing) as fh:
            return json.load(fh)


def module_tops(paths: Iterable[str], roots: Iterable[str] = ()) -> set[str]:
    """The top-level module names that repository-relative ``paths`` show: each path's first part
    and, under an import root (``src/`` and ``roots``), the part after it (``src/pkg/a.py`` shows
    ``src`` and ``pkg``), without ``.py``."""
    prefixes = {os.path.normpath(r).replace(os.sep, "/") + "/" for r in ("src", *roots)} - {"./"}
    out = set()
    for p in paths:
        p = p.replace(os.sep, "/")
        for x in [p] + [p[len(r):] for r in prefixes if p.startswith(r)]:
            x = x.split("/")[0]
            x = x[:-3] if x.endswith(".py") else x
            if x.isidentifier():
                out.add(x)
    return out


class RepoTops:
    """Which modules are the repository's, for a grader without its file list: ``unresolved``'s
    ``local_tops``, asked about whole module names (``"pkg.sub" in tops``).

    A module whose top-level name the reconstruction ``tree`` has at an import root (its root,
    ``src/`` and ``roots``), or that the trace ``shown`` (``module_tops``), is the repository's.
    Otherwise, when the tree knows each import root whole (or knows it absent) from
    ``.ghost_complete_dirs``, it is not. Otherwise it is unless the environment provides it
    (``importable``, from ``importable_tops``; None if the environment could not be listed): the
    first part of its name that is not a namespace package there decides, since the repository may
    hold a portion of a namespace package. A module or a regular package provides what is below
    it, but a submodule of a standard-library module ("'calendar' is not a package") can only be
    the repository's. The standard-library names of the grader's own Python count as provided: on
    an older interpreter the real repository lacks tomllib too. Without whole import roots this
    errs toward the repository: an optional dependency that is not installed counts, so a run that
    reports it missing gets no verdict."""

    def __init__(self, importable: Optional[Mapping[str, str]], tree: str, shown: Iterable[str] = (),
                 roots: Iterable[str] = ()):
        roots = sorted({"src"} | {os.path.normpath(r) for r in roots} - {"."})
        try:
            with open(os.path.join(tree, COMPLETE_DIRS_MANIFEST)) as fh:
                whole = {os.path.normpath(ln.strip()) for ln in fh if ln.strip()}
        except OSError:
            whole = set()
        listed = os.listdir(tree)
        self.complete = "." in whole
        for r in roots:
            if os.path.isdir(os.path.join(tree, r)):
                listed += [r + "/" + x for x in os.listdir(os.path.join(tree, r))]
                self.complete &= r in whole
            else:  # absent: the repository lacks it too if the directory above it is known whole
                up = os.path.dirname(r)
                while up and not os.path.isdir(os.path.join(tree, up)):
                    up = os.path.dirname(up)
                self.complete &= (up or ".") in whole
        self.known = module_tops(listed, roots) | set(shown)
        self.provided = {} if importable is None else {
            **dict.fromkeys(getattr(sys, "stdlib_module_names", ()), "stdlib"), **importable}

    def __contains__(self, module: object) -> bool:
        parts = str(module).split(".")
        if parts[0] in self.known:
            return True
        if self.complete:
            return False  # no import root of the repository holds it
        for k in range(1, len(parts) + 1):
            kind = self.provided.get(".".join(parts[:k]))
            if kind != "namespace":
                return kind is None or (kind == "stdlib" and k < len(parts))
        return True  # a namespace package in the environment: the repository may hold a portion


def unresolved(tree: str, names: list[str], local_tops: Container[str], before: str = "") -> list[str]:
    """The missing names (see runner.missing_names) that no Python file in ``tree`` defines.

    In a reconstruction, a lookup that fails for a name the reconstruction defines nowhere points
    at the reconstruction (an unwitnessed definition, a star-import from a partial module), not
    necessarily at the patch. Module attributes and missing modules count only for modules of the
    repository: those whose top-level name is in ``local_tops``, or, when the grader does not have
    the repository, those a ``RepoTops`` takes for the repository's.

    ``before``: the Python source of the reconstruction before the patch was applied
    (``python_text``). A name it defines was witnessed with its definition; if the patched tree
    lacks it, the patch deleted it, and the real repository fails the same way."""
    wanted: dict[str, str] = {}
    out_mods = []
    whole = isinstance(local_tops, RepoTops)  # it decides on whole module names, a set on top-level ones
    for e in names:
        parts = e.split(":")
        if parts[0] in ("mod", "nomod") and (parts[1] if whole else parts[1].split(".")[0]) not in local_tops:
            continue
        if parts[0] == "nomod":  # a module of the repository that the reconstruction lacks
            rel = parts[1].replace(".", os.sep)
            if not any(os.path.exists(os.path.join(tree, base, rel + ext))
                       for base in ("", "src") for ext in (".py", os.sep + "__init__.py", "")):
                out_mods.append(e)
            continue
        wanted[e] = parts[-1]
    if not wanted:
        return out_mods
    blob = python_text(tree) + "\n" + before
    out = []
    for e, n in wanted.items():
        n = re.escape(n)
        # imports do not count: ``from m import N`` defines N only if m has it
        rx = re.compile(rf"(?m)^\s*(?:async\s+)?def\s+{n}\b|^\s*class\s+{n}\b"
                        rf"|^\s*(?:[\w.]+\s*,\s*)*{n}\s*(?:,\s*[\w.]+\s*)*(?::[^=\n]*)?=(?!=)"
                        rf"|\.{n}\s*=(?!=)")
        if not rx.search(blob):
            out.append(e)
    return out_mods + out


# the tree a run runs in, to a line of a .pth file (TaskEnv._run_tests sets GHOST_ROOT, as cli does)
_PTH_TREE = "os.path.abspath(os.environ['GHOST_ROOT'])"
# around a namespace line's search for its package in the tree: what it finds, or where the tree
# lacks the directory a namespace package's spec (whose __path__ the line then gives the tree's
# directory), tagged for the hooks (ghost._PARTIAL_HOOKS, _ghost_pth_standins)
_PTH_SPEC = ("(lambda s: vars(s).update(_ghost_pth=1) or s)(",
             " or __import__('importlib.machinery').machinery.ModuleSpec(%r, None, is_package=True))")


def _retargeted_pth_line(line: str, rel_of, name: str) -> Optional[str]:
    """``line``, an import line of the .pth file ``name``, with every string in it that names the
    real checkout or a path below it (``rel_of`` gives such a path relative to the checkout, and
    None for any other) made to name the same path below the tree a run runs in; None if it names
    none.

    An editable install of a project with setuptools namespace packages (``namespace_packages``,
    pkg_resources style) writes such lines (``*-nspkg.pth``): at interpreter start each one makes
    its namespace package from the checkout's directory (the regular package of its
    ``__init__.py``, which is not run), or takes the one another distribution's line made from
    site-packages, and puts the checkout's directory into its ``__path__``, so in a run in any
    other tree the namespace package's modules came from the real checkout. Leaving the line out
    is no fix: the namespace package another distribution's line made has only site-packages in
    its ``__path__``, and PYTHONPATH is not searched for its modules.

    Rewritten, the line runs only in a run. Where the tree lacks the directory, the line makes a
    namespace package over it instead of failing (a line that fails makes site.py skip the file's
    later lines, the other namespace packages'), so that the package's ``__path__`` names the
    tree's directory whichever distribution's line makes the package: an import below it that
    fails then reaches the hooks with a path in the tree (``pathgap`` where the directory is known
    to exist). The spec the line makes its package from is tagged: where that package is not the
    real one (the tree lacks the directory, or its ``__init__.py``), the hooks make it the stand-in
    that logs what is asked of the file (``nsinit``). A line that fails all the same, one of
    another form, logs ``hookfail``: what it would have done is missing from the run."""
    try:
        nodes = list(ast.walk(ast.parse(line)))
    except (SyntaxError, ValueError):
        return None  # not Python: site.py cannot run it either
    in_fstring = {id(v) for n in nodes if isinstance(n, ast.JoinedStr) for v in n.values}
    edits = []
    for node in nodes:
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and os.path.isabs(node.value)
                and id(node) not in in_fstring):
            rel = rel_of(node.value)
            if rel is not None:
                edits.append((node.col_offset, node.end_col_offset,
                              _PTH_TREE if rel == "." else f"os.path.join({_PTH_TREE}, {rel!r})"))
    if not edits:
        return None
    for node in nodes:
        # the namespace line's importlib.util.module_from_spec(importlib.machinery.PathFinder.find_spec(
        # 'google.cloud', [os.path.dirname(p)])): None, and module_from_spec fails, where the tree
        # lacks the directory
        f = node.args[0] if isinstance(node, ast.Call) and len(node.args) == 1 else None
        if (isinstance(f, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "module_from_spec"
                and isinstance(f.func, ast.Attribute) and f.func.attr == "find_spec" and f.args
                and isinstance(f.args[0], ast.Constant) and isinstance(f.args[0].value, str)):
            edits += [(f.col_offset, f.col_offset, _PTH_SPEC[0]),
                      (f.end_col_offset, f.end_col_offset, _PTH_SPEC[1] % f.args[0].value)]
    text = line.encode("utf-8")  # ast's offsets count bytes
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new.encode("utf-8") + text[end:]
    # a failure stays one (site.py reports it and skips the file's later lines), and is logged
    code = ("try:\n    %s\nexcept BaseException as e:\n    h = os.environ.get('GHOST_HIT_LOG')\n"
            "    if h:\n        with open(h, 'a') as fh:\n            fh.write(%r + type(e).__name__ + '\\n')\n"
            "    raise\n") % (text.decode("utf-8"), "hookfail pth " + name + " ")
    return "import os;os.environ.get('GHOST_ROOT') and exec(%r)" % code


def _finder_mapping(src: str) -> dict[str, str]:
    """The ``MAPPING`` of a setuptools editable finder (``__editable___*_finder.py``, the source
    ``src``): the path of every package or module the finder resolves, by its name, as the finder
    reads it ({} if it holds no such literal). Its other strings are no import roots: ``NAMESPACES``
    names the directories of the namespace packages below the project's packages (a directory with
    no ``__init__.py``, ``google/cloud/datastore_v1/proto``), and a placeholder names no path."""
    try:
        body = ast.parse(src).body
    except (SyntaxError, ValueError):
        return {}
    for node in body:
        # MAPPING = {...}, or MAPPING: dict[str, str] = {...} (newer setuptools)
        targets = (node.targets if isinstance(node, ast.Assign)
                   else [node.target] if isinstance(node, ast.AnnAssign) else [])
        if any(isinstance(t, ast.Name) and t.id == "MAPPING" for t in targets) and node.value is not None:
            try:
                m = ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                return {}
            if not isinstance(m, dict):
                return {}
            return {k: v for k, v in m.items() if isinstance(k, str) and isinstance(v, str)}
    return {}


class TaskEnv:
    def __init__(self, work: str, repo_git: str, base_commit: str):
        self.work = work
        self.repo_git = repo_git
        self.base_commit = base_commit
        self.tree = os.path.join(work, "real_base")
        self.venv = os.path.join(work, "venv")
        self.py = os.path.join(self.venv, "bin", "python")
        self.site = os.path.join(work, "site")
        self.log: list[str] = []
        self.installed: list[str] = []
        self.exclude_newer = EXCLUDE_NEWER  # packages uploaded after this are not candidates
        os.makedirs(work, exist_ok=True)
        os.makedirs(self.site, exist_ok=True)
        with open(os.path.join(self.site, "sitecustomize.py"), "w") as fh:
            fh.write(SITECUSTOMIZE + SITE_EXTRA)

    # -- checkout -------------------------------------------------------------------------
    def checkout(self) -> list[str]:
        """Materialize the base commit; returns the tracked file list (the manifest)."""
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(self.work, "git-index"))
        os.makedirs(self.tree, exist_ok=True)
        rc, out = sh(["git", f"--git-dir={self.repo_git}", "read-tree", self.base_commit], env=env)
        if rc != 0:
            raise RuntimeError("read-tree failed: " + out[-500:])
        rc, out = sh(["git", f"--git-dir={self.repo_git}", f"--work-tree={self.tree}",
                      "checkout-index", "-a", "-f"], env=env)
        if rc != 0:
            raise RuntimeError("checkout-index failed: " + out[-500:])
        # -z: paths as checked out (git quotes one with a byte outside ASCII otherwise, and the
        # file under its real name would count as one the install wrote)
        rc, out = sh(["git", f"--git-dir={self.repo_git}", "ls-files", "-s", "-z"], env=env)
        manifest = []
        for ln in out.split("\0"):
            parts = ln.split("\t", 1)
            if len(parts) == 2 and not parts[0].startswith("160000"):  # skip submodules
                manifest.append(parts[1])
        return manifest

    # -- dependencies -----------------------------------------------------------------------
    def _uv_install(self, args: list[str], timeout=900) -> tuple:
        cmd = [uv(), "pip", "install", "-q", "--python", self.py, "--exclude-newer", self.exclude_newer]
        if self.exclude_newer < SETUPTOOLS_FLOOR:
            cmd += ["--exclude-newer-package", f"setuptools={SETUPTOOLS_FLOOR}"]
        cmd += args
        # a checkout has no .git: give setuptools-scm style builds a version instead of failing
        env = dict(os.environ, UV_HTTP_TIMEOUT="120")
        env.setdefault("SETUPTOOLS_SCM_PRETEND_VERSION", "0.0.0")
        rc, out = sh(cmd, cwd=self.tree, timeout=timeout, env=env)
        self.log.append(f"$ uv pip install {' '.join(args)}\n-> {rc}\n{out[-1500:]}")
        return rc, out

    def requirement_files(self) -> list[str]:
        out = []
        for name in sorted(os.listdir(self.tree)):
            p = os.path.join(self.tree, name)
            if os.path.isfile(p) and re.search(r"req", name, re.I) and name.endswith((".txt", ".in")) \
                    and not re.search(r"doc", name, re.I):
                out.append(name)
            if os.path.isdir(p) and name.lower() in ("requirements", "reqs", "requirement"):
                for sub in sorted(os.listdir(p)):
                    if sub.endswith((".txt", ".in")) and not re.search(r"doc", sub, re.I):
                        out.append(os.path.join(name, sub))
        return out

    def make_venv(self) -> bool:
        """Create the virtualenv with the interpreter PY names (only uv's own builds for a version,
        whatever uv's settings prefer)."""
        env = {k: v for k, v in os.environ.items() if k not in UV_PYTHON_SETTINGS}
        rc, out = sh([uv(), "venv", "-q", "--managed-python", "-p", PY, self.venv], env=env)
        if rc != 0:
            self.log.append("venv failed: " + out)
        return rc == 0

    def python_version(self) -> str:
        """The environment interpreter's ``sys.version`` on one line, "" without one."""
        try:
            p = subprocess.run([self.py, "-I", "-c", "import sys; print(' '.join(sys.version.split()))"],
                               capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ""
        out = p.stdout.strip().splitlines()  # the last line: a .pth file may print at startup
        return out[-1] if p.returncode == 0 and out else ""

    def dists(self) -> list[str]:
        """Every distribution the environment holds, as ``name==version`` (the name normalized as pip
        compares names; ``name==?`` for one without a version), sorted, [] if they cannot be listed:
        what its dependencies resolved to. Another set is
        another environment (a resolution as of another date runs another pytest), so a replay of a
        task compares its own with the one its result records."""
        # (one entry at a time: a dist-info without a version, or with no metadata, as a failed
        # install can leave, is listed as name==? or left out, and does not empty the list)
        code = ("import importlib.metadata as m, json, re\n"
                "out = set()\n"
                "for d in m.distributions():\n"
                "    try:\n"
                "        n = d.metadata['Name']\n"
                "    except Exception:\n"
                "        n = None\n"
                "    if not n:\n"
                "        continue\n"
                "    try:\n"
                "        v = d.version\n"
                "    except Exception:\n"
                "        v = None\n"
                "    out.add(re.sub(r'[-_.]+', '-', n).lower() + '==' + (v or '?'))\n"
                "print(json.dumps(sorted(out)))\n")
        try:
            p = subprocess.run([self.py, "-I", "-c", code], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return []
        out = p.stdout.strip().splitlines()  # the last line: a .pth file may print at startup
        try:
            return json.loads(out[-1]) if p.returncode == 0 and out else []
        except ValueError:
            return []

    def install(self) -> bool:
        if not os.path.exists(self.py) and not self.make_venv():
            return False
        installable = any(os.path.exists(os.path.join(self.tree, f)) for f in ("setup.py", "pyproject.toml", "setup.cfg"))
        reqs = self.requirement_files()
        req_args = [x for r in reqs for x in ("-r", r)]
        proj = [f"-e", f".[test,tests,testing,dev]"] if installable else []
        attempts = [proj + req_args + ["pytest"]]
        if req_args:
            attempts.append(proj + ["pytest"])
        if installable:
            attempts.append(["-e", ".", "pytest"])
        ok = False
        for a in attempts:
            rc, out = self._uv_install(a)
            if rc == 0:
                ok = True
                break
        if not ok:
            return False
        removed = self.scrub_editable()
        if removed:
            self.log.append("scrubbed editable hooks: " + " ".join(removed))
        return True

    def reset_venv(self, exclude_newer: str) -> None:
        """Delete the environment so that the next install resolves dependencies as of another date
        (an old commit can need the versions that were current when it was written)."""
        shutil.rmtree(self.venv, ignore_errors=True)
        self.exclude_newer = exclude_newer
        self.installed = []
        self._import_roots = None
        self.log.append(f"reset venv: dependencies as of {exclude_newer}")

    def scrub_editable(self) -> list[str]:
        """Remove the import hooks of the project's editable install, keeping its metadata.

        An editable install leaves a finder (or a path line in a .pth file) that resolves the
        project's modules to the real checkout. In a reconstruction that lacks a module, Python
        would fall back to it and silently load the real code. The directories those hooks pointed
        at (relative to the checkout) are kept in ``import_roots`` and put on the path of every
        run, in whatever tree it runs: a path line's directory, and of a finder's mapping
        (``_finder_mapping``) the directory that holds each top-level package or module. Not the
        directory above a dotted name (a namespace package of setuptools', ``google.cloud``), which
        the import reaches through its top-level package, nor one above a directory the finder
        maps under another name: on the path, what that directory holds would be top-level names
        that the real install does not make (a package ``types`` in ``google/cloud/datastore_v1``
        hid the standard library's, and every run failed at startup). A line that names the
        checkout in code (setuptools' namespace packages, ``*-nspkg.pth``) is made to name the tree
        a run runs in instead (``_retargeted_pth_line``). Returns the hook files and lines removed
        or rewritten."""
        tree = os.path.realpath(self.tree)
        roots: set[str] = set()
        removed: list[str] = []

        def under(path: str):
            rp = os.path.realpath(path)
            if rp == tree or rp.startswith(tree + os.sep):
                return os.path.relpath(rp, tree)
            return None

        for sp in glob.glob(os.path.join(self.venv, "lib", "python*", "site-packages")):
            for fn in sorted(os.listdir(sp)):
                fp = os.path.join(sp, fn)
                if fn.startswith("__editable__") and fn.endswith("_finder.py"):
                    src = open(fp, encoding="utf-8", errors="replace").read()
                    for name, path in _finder_mapping(src).items():
                        rel = under(path) if os.path.isabs(path) else None
                        # a top-level package or module, under its own name (a module's path may
                        # lack its suffix): the directory that holds it goes on the path
                        if rel is not None and "." not in name and os.path.basename(rel).split(".")[0] == name:
                            roots.add(os.path.dirname(rel))
                    os.remove(fp)
                    removed.append(fn)
                elif fn.endswith(".pth"):
                    lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
                    keep = []
                    for ln in lines:
                        t = ln.strip()
                        if t.startswith(("import ", "import\t")):
                            mods = re.findall(r"import\s+([\w.]+)", t)
                            bad = False
                            for mname in mods:
                                mp = os.path.join(sp, mname.split(".")[0] + ".py")
                                if os.path.exists(mp) and tree in open(mp, errors="replace").read():
                                    bad = True  # a hook module that points into the checkout
                            if bad or "__editable__" in t:
                                removed.append(fn + ":" + t[:80])
                                continue
                            # (site.py runs a line as code only if it starts with the import)
                            new = _retargeted_pth_line(t, under, fn) if ln.startswith(("import ", "import\t")) else None
                            if new is not None:
                                removed.append(fn + ":" + t[:80])
                                keep.append(new)
                                continue
                        elif t and not t.startswith("#"):
                            rel = under(t if os.path.isabs(t) else os.path.join(sp, t))
                            if rel is not None:
                                roots.add(rel)
                                removed.append(fn + ":" + t[:80])
                                continue
                        keep.append(ln)
                    if keep != lines:
                        if any(x.strip() for x in keep):
                            with open(fp, "w", encoding="utf-8") as fh:
                                fh.write("\n".join(keep) + "\n")
                        else:
                            os.remove(fp)
        roots.discard(".")
        roots.discard("")
        roots |= set(self.import_roots)  # idempotent: a second scrub finds no hooks but keeps the roots
        if os.path.isdir(self.venv):
            with open(os.path.join(self.venv, "ghost_import_roots.json"), "w") as fh:
                json.dump(sorted(roots), fh)
        self._import_roots = sorted(roots)
        return removed

    @property
    def import_roots(self) -> list[str]:
        if getattr(self, "_import_roots", None) is None:
            fp = os.path.join(self.venv, "ghost_import_roots.json")
            self._import_roots = json.load(open(fp)) if os.path.exists(fp) else []
        return self._import_roots

    def add_packages(self, dists: list[str]) -> bool:
        dists = [d for d in dists if d and d not in self.installed]
        if not dists:
            return False
        rc, out = self._uv_install(dists, timeout=600)
        if rc != 0 and len(dists) > 1:  # install what can be installed
            ok = False
            for d in dists:
                rc1, _ = self._uv_install([d], timeout=600)
                ok = ok or rc1 == 0
            self.installed.extend(dists)
            return ok
        self.installed.extend(dists)
        return rc == 0

    def missing_from_output(self, out: str, local_tops: set[str]) -> list[str]:
        """Third-party packages that a failed run reports missing."""
        need = []
        for m in re.finditer(r"No module named '([\w\.]+)'", out):
            top = m.group(1).split(".")[0]
            if top in local_tops or top.startswith("_"):
                continue
            need.append(MODULE_TO_DIST.get(top, top.replace("_", "-")))
        for m in re.finditer(r"fixture '(\w+)' not found", out):
            d = FIXTURE_TO_DIST.get(m.group(1))
            if d:
                need.append(d)
        if "async def functions are not natively supported" in out or "coroutine '" in out and "was never awaited" in out:
            need.append("pytest-asyncio")
        if re.search(r"Unknown pytest\.mark\.asyncio|PytestUnknownMarkWarning: Unknown pytest.mark.asyncio", out):
            need.append("pytest-asyncio")
        for m in re.finditer(r"error: unrecognized arguments: (.+)", out):
            for tok in m.group(1).split():
                d = plugin_for_option(tok) if tok.startswith("-") else None
                if d:
                    need.append(d)
        for m in re.finditer(r"Missing required plugins: (.+)", out):
            for spec in m.group(1).split(","):
                name = re.split(r"[<>=!~;\s\[]", spec.strip(), maxsplit=1)[0]
                if name:
                    need.append(name)
        return sorted(set(need))

    # -- test runs ----------------------------------------------------------------------------
    def run_tests(self, tree: str, test_files: list[str], known: set[str], timeout=300,
                  trace_out: Optional[str] = None, open_log: Optional[str] = None,
                  patchfail: Optional[str] = None) -> dict:
        """``patchfail``: why the candidate patch could not be applied to ``tree`` (a
        ``ghost.PatchFailed``), if it could not. The run is logged with it.

        Every run has a hit log of its own (in a directory of its own under the work directory)
        and a temporary directory of its own (TMPDIR, where pytest makes its basetemp): no run
        reads another's records or cleans another's temporary files. Both are removed after the
        run; if this process is killed first, the run's directory names the TMPDIR (run_tmpdirs)."""
        runs = os.path.join(os.path.abspath(self.work), "runs")
        os.makedirs(runs, exist_ok=True)
        run_dir = tempfile.mkdtemp(prefix="run", dir=runs)
        # beside the harness's own temporary files, not in the work directory: a test's socket
        # path (at most 107 bytes) below it stays as short as under /tmp
        tmp = tempfile.mkdtemp(prefix="g")
        try:
            with open(os.path.join(run_dir, TMP_RECORD), "w", encoding="utf-8") as fh:
                fh.write(tmp)
            return self._run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail,
                                   os.path.join(run_dir, "hits.log"), tmp)
        finally:
            remove_tree(tmp)
            remove_tree(run_dir)

    def _run_tests(self, tree, test_files, known, timeout, trace_out, open_log, patchfail, hit_log, tmp) -> dict:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("PYTHON", "VIRTUAL_ENV", "COV_")) and k != "PYTEST_DEBUG_TEMPROOT"}
        paths = [self.site, tree] + ([os.path.join(tree, "src")] if os.path.isdir(os.path.join(tree, "src")) else [])
        for r in self.import_roots:
            if os.path.join(tree, r) not in paths:
                paths.append(os.path.join(tree, r))
        env.update(PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONHASHSEED="0", VIRTUAL_ENV=self.venv, GHOST_ROOT=tree,
                   PATH=os.path.join(self.venv, "bin") + os.pathsep + os.environ.get("PATH", ""))
        if os.path.realpath(tree) != os.path.realpath(self.tree):
            env["GHOST_FORBID"] = self.tree  # any use of the real checkout is logged as a leak
        if open_log:
            env["GHOST_OPEN_LOG"] = open_log
        if trace_out:
            env["GHOST_TRACE_OUT"] = trace_out
        env["GHOST_HIT_LOG"] = hit_log
        env["TMPDIR"] = tmp
        pytest_args = ["-m", "pytest", "--no-header", "-rA", "--tb=line", "-p", "no:cacheprovider",
                       "-W", "ignore::DeprecationWarning", *test_files]
        if trace_out and self.has_pytest_cov():
            # coverage's tracer would replace the footprint tracer and leave the trace empty
            pytest_args.insert(1 + pytest_args.index("pytest"), "--no-cov")
        cmd = [self.py, *pytest_args]
        # a footprint's run (one with an open log): what C code or another program reads or lists
        # of the tree shows in no hook, only in access times
        reads = AtimeReads(tree) if open_log else None
        t0 = time.time()
        try:
            rc, out = run_watched(cmd, cwd=tree, env=env, timeout=timeout, hit_log=hit_log)
        finally:
            if reads is not None:
                reads.log(open_log)
        st = parse_statuses(out, known)
        hits: dict[str, int] = {}
        examples: list[str] = []
        distinct: dict[str, None] = {}  # every distinct record, in order (what a run would ask for)
        if HOOKFAIL_MARK in out:
            # site.py skips a sitecustomize that raises and only prints this line: without the
            # hooks nothing is logged, so every verdict of the run is unvouched for
            hits["hookfail"] = out.count(HOOKFAIL_MARK)
            examples.append("hookfail " + HOOKFAIL_MARK)
            distinct.setdefault("hookfail", None)
        if patchfail is not None:
            hits["patchfail"] = 1
            examples.append(("patchfail " + patchfail)[:200])
            distinct.setdefault("patchfail " + patchfail, None)
        lines = []
        if os.path.isfile(hit_log):
            with open(hit_log, errors="replace") as fh:
                lines = list(fh)
        kinds = {ln.split(" ", 1)[0] for ln in lines}
        for ln in lines + [k + " " + what for k, what in lost_records(out, kinds)]:
            kind = ln.split(" ", 1)[0]
            hits[kind] = hits.get(kind, 0) + 1
            if len(examples) < 5 and ln.strip() not in examples:
                examples.append(ln.strip()[:200])
            if len(distinct) < 5000:
                distinct.setdefault(ln.strip(), None)
        # "atime": whether the open log has what the run read or listed whatever did (AtimeReads.ok)
        return {"rc": rc, "secs": round(time.time() - t0, 2), "status": st, "tail": out[-3000:],
                "hits": hits, "hit_examples": examples, "hit_lines": list(distinct),
                "missing_names": missing_names(out), "atime": None if reads is None else reads.ok}

    @staticmethod
    def trace_lines(trace_out: str) -> dict[str, list[int]]:
        """Lines executed under the root, merged over every process of the run."""
        out: dict[str, set] = {}
        for fp in [trace_out] + sorted(glob.glob(glob.escape(trace_out) + ".*")):
            if not os.path.isfile(fp):
                continue
            try:
                with open(fp) as fh:
                    d = json.load(fh)
            except (OSError, ValueError):
                continue
            for k, v in d.items():
                out.setdefault(k, set()).update(v)
        return {k: sorted(v) for k, v in out.items()}

    @staticmethod
    def open_records(open_log: str) -> list[str]:
        """The open log's records (see SITE_EXTRA), merged over every process of the run, and the
        files the run read and the directories it listed, whatever did (``footprint.AtimeReads.log``)."""
        recs: dict[str, None] = {}
        for fp in [open_log] + sorted(glob.glob(glob.escape(open_log) + ".*")):
            if os.path.isfile(fp):
                with open(fp, encoding="utf-8", errors="surrogateescape") as fh:
                    for ln in fh:
                        if ln.strip():
                            recs.setdefault(ln.rstrip("\n"), None)
        return list(recs)

    def has_pytest_cov(self) -> bool:
        return bool(glob.glob(os.path.join(self.venv, "lib", "python*", "site-packages", "pytest_cov")))
