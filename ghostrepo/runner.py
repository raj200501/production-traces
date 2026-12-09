"""Real and reconstructed Python environments for grading candidate patches.

One virtualenv per task holds the task's third-party dependencies; the project itself is
uninstalled after its dependencies resolve, so every test run imports the repository code from
the tree it runs in. The same interpreter then grades a patch in the real checkout and in any
reconstruction of it, and the only thing that differs between the two runs is the repository
content.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from typing import Optional

from .ghost import SITECUSTOMIZE

UV = shutil.which("uv") or "/root/.local/bin/uv"
PY = os.environ.get("GHOST_PY", "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9")
# The nebius evaluation logs are dated September 2024: resolve dependencies as of then.
EXCLUDE_NEWER = os.environ.get("GHOST_EXCLUDE_NEWER", "2024-09-01T00:00:00Z")

STATUS_RE = re.compile(r"^(PASSED|FAILED|ERROR|XFAIL|XPASS|SKIPPED) (.+)$")

SITE_EXTRA = r'''
import os as _os, sys as _sys
_root = _os.environ.get("GHOST_ROOT")
_log = _os.environ.get("GHOST_OPEN_LOG")
_trace = _os.environ.get("GHOST_TRACE_OUT")
if _root:
    _roots = tuple({_os.path.abspath(_root) + _os.sep, _os.path.realpath(_root) + _os.sep})
if _log and _root:
    _fh = open(_log, "a")
    def _hook(ev, args):
        if ev == "open" and args and isinstance(args[0], (str, bytes, _os.PathLike)):
            try:
                p = _os.path.abspath(_os.fsdecode(_os.fspath(args[0])))
            except Exception:
                return
            for r in _roots:
                if p.startswith(r):
                    _fh.write(p[len(r):] + "\n")
                    _fh.flush()
                    return
    _sys.addaudithook(_hook)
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
        with open(_trace, "w") as fh:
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


def sh(cmd, cwd=None, env=None, timeout=None, input=None) -> tuple:
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout, input=input)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or b"") + (ex.stderr or b"")
        return "timeout", out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out)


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
]
_BUILTIN_TYPES = {"NoneType", "str", "int", "float", "bool", "bytes", "dict", "list", "tuple", "set",
                  "frozenset", "object", "type", "function", "method", "module", "generator"}


def missing_names(out: str, cap: int = 50) -> list[str]:
    """Names a failing run looked up and did not find, from the error messages in its output:
    ``name:N``, ``mod:M:N`` (module M lacks N), ``type:T:N`` / ``obj:T:N`` (class T lacks N)."""
    found: set[str] = set()
    for kind, rx in _MISSING_RES:
        for m in rx.findall(out):
            if kind == "name":
                found.add(f"name:{m}")
            elif kind == "mod":
                name, mod = (m[0], m[1]) if rx.pattern.startswith("ImportError") else (m[1], m[0])
                found.add(f"mod:{mod}:{name}")
            elif m[0] not in _BUILTIN_TYPES:
                found.add(f"{kind}:{m[0]}:{m[1]}")
        if len(found) >= cap:
            break
    return sorted(found)[:cap]


def unresolved(tree: str, names: list[str], local_tops: set[str]) -> list[str]:
    """The missing names (see runner.missing_names) that no Python file in ``tree`` defines.

    In a reconstruction, a lookup that fails for a name the reconstruction defines nowhere points
    at the reconstruction (an unwitnessed definition, a star-import from a partial module), not
    necessarily at the patch. Module attributes count only for modules of the repository."""
    wanted: dict[str, str] = {}
    for e in names:
        parts = e.split(":")
        if parts[0] == "mod" and parts[1].split(".")[0] not in local_tops:
            continue
        wanted[e] = parts[-1]
    if not wanted:
        return []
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
    blob = "\n".join(texts)
    out = []
    for e, n in wanted.items():
        n = re.escape(n)
        # imports do not count: ``from m import N`` defines N only if m has it
        rx = re.compile(rf"(?m)^\s*(?:async\s+)?def\s+{n}\b|^\s*class\s+{n}\b"
                        rf"|^\s*(?:[\w.]+\s*,\s*)*{n}\s*(?:,\s*[\w.]+\s*)*(?::[^=\n]*)?=(?!=)"
                        rf"|\.{n}\s*=(?!=)")
        if not rx.search(blob):
            out.append(e)
    return out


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
        rc, out = sh(["git", f"--git-dir={self.repo_git}", "ls-files", "-s"], env=env)
        manifest = []
        for ln in out.splitlines():
            parts = ln.split("\t", 1)
            if len(parts) == 2 and not parts[0].startswith("160000"):  # skip submodules
                manifest.append(parts[1])
        return manifest

    # -- dependencies -----------------------------------------------------------------------
    def _uv_install(self, args: list[str], timeout=900) -> tuple:
        cmd = [UV, "pip", "install", "-q", "--python", self.py, "--exclude-newer", EXCLUDE_NEWER, *args]
        rc, out = sh(cmd, cwd=self.tree, timeout=timeout,
                     env=dict(os.environ, UV_HTTP_TIMEOUT="120"))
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

    def install(self) -> bool:
        if not os.path.exists(self.py):
            rc, out = sh([UV, "venv", "-q", "-p", PY, self.venv])
            if rc != 0:
                self.log.append("venv failed: " + out)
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
        # uninstall the project itself: tests must import the code in the tree they run in
        rc, out = sh([UV, "pip", "list", "--python", self.py, "--editable", "--format", "json"])
        try:
            names = [d["name"] for d in json.loads(out.strip().splitlines()[-1])] if rc == 0 else []
        except (ValueError, IndexError):
            names = []
        if names:
            sh([UV, "pip", "uninstall", "-q", "--python", self.py, *names])
            self.log.append("uninstalled " + " ".join(names))
        return True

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
        return sorted(set(need))

    # -- test runs ----------------------------------------------------------------------------
    def run_tests(self, tree: str, test_files: list[str], known: set[str], timeout=300,
                  trace_out: Optional[str] = None, open_log: Optional[str] = None) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "COV_"))}
        paths = [self.site, tree] + ([os.path.join(tree, "src")] if os.path.isdir(os.path.join(tree, "src")) else [])
        env.update(PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONHASHSEED="0", VIRTUAL_ENV=self.venv, GHOST_ROOT=tree,
                   PATH=os.path.join(self.venv, "bin") + os.pathsep + os.environ.get("PATH", ""))
        if open_log:
            env["GHOST_OPEN_LOG"] = open_log
        if trace_out:
            env["GHOST_TRACE_OUT"] = trace_out
        hit_log = os.path.join(self.work, "ghost_hits.log")
        if os.path.exists(hit_log):
            os.remove(hit_log)
        env["GHOST_HIT_LOG"] = hit_log
        pytest_args = ["-m", "pytest", "--no-header", "-rA", "--tb=line", "-p", "no:cacheprovider",
                       "-W", "ignore::DeprecationWarning", *test_files]
        cmd = [self.py, *pytest_args]
        t0 = time.time()
        rc, out = sh(cmd, cwd=tree, env=env, timeout=timeout)
        st = parse_statuses(out, known)
        hits: dict[str, int] = {}
        examples: list[str] = []
        if os.path.exists(hit_log):
            with open(hit_log, errors="replace") as fh:
                for ln in fh:
                    kind = ln.split(" ", 1)[0]
                    hits[kind] = hits.get(kind, 0) + 1
                    if len(examples) < 5 and ln.strip() not in examples:
                        examples.append(ln.strip()[:200])
            os.remove(hit_log)
        return {"rc": rc, "secs": round(time.time() - t0, 2), "status": st, "tail": out[-3000:],
                "hits": hits, "hit_examples": examples, "missing_names": missing_names(out)}

    @staticmethod
    def trace_lines(trace_out: str) -> dict[str, list[int]]:
        if not os.path.exists(trace_out):
            return {}
        with open(trace_out) as fh:
            return json.load(fh)
