"""Command line: rebuild a repository from what traces witnessed, measure what tests execute, and
grade patches with a grader that abstains when the reconstruction is at fault, and name what it
would need for a verdict.

    python -m ghostrepo world TRAJ.json [TRAJ.json ...] [--root /repo] -o WORLD.json
    python -m ghostrepo build WORLD.json OUT_DIR [--verifier-from REPO_DIR]
    python -m ghostrepo footprint REPO_DIR -o WORLD.json [--grain line|function|file]
                                  [--python PY] -- PYTEST_ARGS...
    python -m ghostrepo grade GHOST_DIR --patch P.diff [--python PY] -- PYTEST_ARGS... > G.json
    python -m ghostrepo disclose REPO_DIR WORLD.json --needs G.json [G.json ...] -o WORLD2.json

A *world* is JSON: {"lines": {path: {lineno: text}}, "lengths": {path: n}, "exists": [path]},
with optional parts (``load_world_extra``).
``world`` reads SWE-agent trajectories (lists of {"role", "text"} messages); several are stitched
into one world. ``footprint`` runs the tests of a real checkout under a line tracer and writes the
world a repository owner would disclose for the tests to run as they do there; a run that did not
run its tests to the end (the timeout, a signal, pytest's exit status above 1) or whose tests ran
with nothing traced writes none, and exits with a non-zero status. ``build`` writes a
loud reconstruction: every unknown line raises when executed, unknown modules raise on import,
and lookups of names a partial module may lack are logged. ``grade`` applies a patch to what the
reconstruction knows, runs the tests, and answers pass, fail, or abstain (the run reached
something the reconstruction does not know, was stopped at the timeout, or skipped a test and
logged an any-tier record: a module or file it lacks, or a program a test started; a pass needs a
test that passed and none that failed); an abstention lists what it needs (``needs``, and the same
as ``requests`` for ``disclose``; nothing for a patch the reconstruction cannot take, since no
disclosure makes it apply). ``disclose`` is the repository owner's side: from the real checkout it
answers those requests with exactly the code they name (``ghostrepo.ask``), and writes the world
grown by that much; ``build`` and ``grade`` again.
"""

from __future__ import annotations

import argparse
import base64
import codecs
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from typing import Optional

from .footprint import (AtimeReads, access_facts, disclosed_lines, function_lines, git_env, layout_lines,
                        lock_dir, no_statements, settle_git)
from .ghost import (NAME_ONLY_MANIFEST, PARTIAL_DATA_MANIFEST, PARTIAL_MANIFEST, SITECUSTOMIZE, GhostRepo,
                    PatchFailed, _parents, apply_patch_edits, through_file, write_unknown_inits)
from .runner import (SITE_EXTRA, RepoTops, TaskEnv, importable_tops, lost_records, missing_names, module_tops,
                     python_text, unresolved)

VERIFIER_DIRS = ("tests", "test", "testing")
# the test runner's own files, given whole: conftest.py, and every configuration file pytest looks
# for in each directory from the tests up (pytest 8 for .pytest.ini too, 9 for pytest.toml and
# .pytest.toml)
VERIFIER_FILES = ("conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "tox.ini",
                  "setup.cfg", "pyproject.toml")


def is_verifier(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return (any(p in VERIFIER_DIRS for p in parts[:-1]) or name in VERIFIER_FILES
            or (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py"))


def _world_json(lines: dict, lengths: dict, exists, extra: Optional[dict] = None) -> dict:
    w = {"lines": {p: {str(k): v for k, v in sorted(d.items())} for p, d in sorted(lines.items())},
         "lengths": dict(sorted(lengths.items())), "exists": sorted(exists)}
    for k, v in sorted((extra or {}).items()):
        if v:
            w[k] = ({p: sorted(x) if isinstance(x, set) else x for p, x in sorted(v.items())}
                    if isinstance(v, dict) else sorted(v))
    return w


def _ensure_parent(path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)


WORLD_SETS = ("files_exist", "dirs_exist", "complete_dirs", "open_dirs", "absent", "gone", "known_absent", "binary")
GONE_FILE = ".ghost_gone.json"  # in a reconstruction: what its owner said the repository lacks
TOPS_FILE = ".ghost_tops.json"  # in a reconstruction: the top-level module names its world shows


def load_world_extra(path: str) -> dict:
    """The optional parts of a world file: existence facts (``files_exist``, ``dirs_exist``,
    ``complete_dirs``, ``known_absent``: paths the repository lacks; see ``footprint.access_facts``;
    ``open_dirs``, directories a disclosed listing named, whose entries are unknown: see
    ``ask.disclose``), static facts per file (``facts``; see
    ``ghostrepo.scope``), what the owner said the repository does not have (``absent``:
    directories without an ``__init__.py``; ``gone``: names and modules; see ``ask.disclose``),
    and the lines disclosed blank whose text is not (``withheld``: comments, per file).

    And what lines cannot say of a file, as the owner's checkout has it (``footprint`` and
    ``disclose`` write these; a world without them builds as before): ``raw``, {path: its exact
    bytes, base64} of the files the world holds whole whose bytes are not what ``build`` writes
    from their lines (joined with LF, a newline after the last: a CR, no newline at the end, bytes
    that are not UTF-8), and of the ``binary`` files, which it holds whole as their bytes alone,
    with no lines (a binary file ``disclose`` gave); ``executable``, the files it holds (as lines,
    as bytes, or known to exist) that have an execute bit (``write_exact``)."""
    with open(path) as fh:
        w = json.load(fh)
    out: dict = {k: set(w.get(k, [])) for k in WORLD_SETS}
    out["facts"] = dict(w.get("facts", {}))
    out["withheld"] = {p: set(ks) for p, ks in w.get("withheld", {}).items()}
    out["raw"] = {p: b for p, b in (w.get("raw") or {}).items() if isinstance(b, str)}
    out["executable"] = set(w.get("executable") or [])
    return out


# -- what lines cannot say: a file's exact bytes and its mode -----------------------------------

def _lines_bytes(ls: list[str]) -> bytes:
    """What ``build`` writes for a file it has whole as the lines ``ls`` (``GhostRepo.write``):
    the lines joined with LF, a newline after the last one."""
    return ("\n".join(ls) + ("\n" if ls else "")).encode("utf-8", "surrogateescape")


def _text_lines(data: bytes, universal: bool) -> list[str]:
    """``data`` as lines: read as text (CRLF and a lone CR end a line: ``footprint``), or split at
    LF with the CRs that end a line dropped (``gitrepo.split_lines``: ``disclose``)."""
    s = data.decode("utf-8", "replace")
    if universal:
        s = s.replace("\r\n", "\n").replace("\r", "\n")
    ls = s.split("\n")
    if ls and ls[-1] == "":
        ls = ls[:-1]
    return ls if universal else [x.rstrip("\r") for x in ls]


def _is_text_of(data: bytes, ls: list[str]) -> bool:
    """Whether the bytes ``data`` are a file whose lines are ``ls``, as either reader takes them."""
    return _text_lines(data, True) == ls or _text_lines(data, False) == ls


def _raw_of(ls: list[str], data: bytes) -> Optional[str]:
    """The world's ``raw`` entry (base64) of a file it holds whole as the lines ``ls`` whose bytes
    are ``data``: None where ``build`` writes those bytes from the lines anyway, or where they are
    not those lines (the file changed since)."""
    if data == _lines_bytes(ls) or not _is_text_of(data, ls):
        return None
    return base64.b64encode(data).decode("ascii")


def _whole_lines(d: Optional[dict], n: Optional[int]) -> Optional[list[str]]:
    """The lines of a file a world holds whole (each of lines 1..n, and no other), else None."""
    if d is None or n is None or len(d) != n or any(k not in d for k in range(1, n + 1)):
        return None
    return [d[k] for k in range(1, n + 1)]


def _inside(path: str) -> bool:
    """A relative path that stays inside the directory it is relative to."""
    return bool(path) and not os.path.isabs(path) and ".." not in path.replace(os.sep, "/").split("/")


def _made_whole(gf) -> bool:
    """Whether the reconstruction made a file whole (``GhostRepo.write`` lists it in none of its
    manifests of what it has in part): an exact module, or a data file with every line known; none
    of their lines disclosed blank (``withheld``), nor known only by name."""
    if gf.withheld or gf.name_only:
        return False
    return gf.kind == "exact" or (gf.kind == "nonpy" and gf.total is not None and gf.witnessed >= gf.total)


def write_exact(out_dir: str, g: GhostRepo, lines: dict, lengths: dict, raw: dict, executable: set) -> None:
    """What lines cannot say of the files the reconstruction ``g`` made in ``out_dir`` (written by
    ``g.write``), from its world: each file it made whole whose ``raw`` bytes are known gets them
    (a CR, no newline at the end), where they are the world's lines read as text; never one it has
    in part (in a manifest of ``g.write``: ``.ghost_partial_data``, ``.ghost_partial``,
    ``.ghost_name_only``), whose reads log what it lacks. Each file it made that the world says is
    ``executable`` (an owner's checkout has an execute bit on it), a stub or a stand-in known to
    exist too, gets the execute bits, and every other file it made has none (as one written into a
    fresh directory). The verifier's files (copied from the checkout as they are) are left as they
    are."""
    part: set[str] = set()
    for name in (PARTIAL_DATA_MANIFEST, PARTIAL_MANIFEST, NAME_ONLY_MANIFEST):
        try:
            with open(os.path.join(out_dir, name)) as fh:
                part |= {ln.rstrip("\n") for ln in fh if ln.strip()}
        except OSError:
            pass
    for p, gf in sorted(g.files.items()):
        if is_verifier(p) or not _inside(p):
            continue
        dst = os.path.join(out_dir, p)
        if os.path.islink(dst) or not os.path.isfile(dst):
            continue  # not written (a path that collides with a directory)
        if p in raw and p not in part and _made_whole(gf):
            ls = _whole_lines(lines.get(p), lengths.get(p))
            try:
                data: Optional[bytes] = base64.b64decode(raw[p], validate=True)
            except ValueError:
                data = None
            if ls is not None and data is not None and _is_text_of(data, ls):
                with open(dst, "wb") as fh:
                    fh.write(data)
            else:
                print(f"ghostrepo build: the exact bytes of {p} are not its lines: built from its lines",
                      file=sys.stderr)
        mode = stat.S_IMODE(os.stat(dst).st_mode)
        want = mode | 0o111 if p in executable else mode & ~0o111
        if want != mode:
            os.chmod(dst, want)


def load_world(path: str) -> tuple[dict, dict, set]:
    with open(path) as fh:
        w = json.load(fh)
    lines = {p: {int(k): v for k, v in d.items()} for p, d in w.get("lines", {}).items()}
    return lines, {p: int(n) for p, n in w.get("lengths", {}).items()}, set(w.get("exists", []))


# -- world ------------------------------------------------------------------------------------

def cmd_world(a: argparse.Namespace) -> int:
    from .sweagent import parse_trajectory

    lines: dict[str, dict[int, str]] = {}
    lengths: dict[str, int] = {}
    exists: set[str] = set()
    conflicts = 0
    for tp in a.trajectories:
        with open(tp) as fh:
            traj = json.load(fh)
        if isinstance(traj, dict):
            traj = traj.get("trajectory") or traj.get("history") or traj.get("messages") or []
        w = parse_trajectory(traj, root=a.root).world
        for p, d in w.lines.items():
            tgt = lines.setdefault(p, {})
            for k, v in d.items():
                if k in tgt and tgt[k] != v:
                    conflicts += 1  # traces disagree about a base line: keep the first
                    continue
                tgt[k] = v
        for p, n in w.lengths.items():
            lengths.setdefault(p, n)
        exists |= w.exists
    _ensure_parent(a.output)
    with open(a.output, "w") as fh:
        json.dump(_world_json(lines, lengths, exists), fh)
    n = sum(len(d) for d in lines.values())
    print(f"{n} lines in {len(lines)} files; {len(exists)} paths known to exist; {conflicts} conflicts",
          file=sys.stderr)
    return 0


# -- build ------------------------------------------------------------------------------------

def write_site(dst: str) -> str:
    site = os.path.join(dst, ".ghost_site")
    os.makedirs(site, exist_ok=True)
    with open(os.path.join(site, "sitecustomize.py"), "w") as fh:
        fh.write(SITECUSTOMIZE + SITE_EXTRA)
    return site


def cmd_build(a: argparse.Namespace) -> int:
    lines, lengths, exists = load_world(a.world)
    os.makedirs(a.out_dir, exist_ok=True)
    if a.verifier_from:
        for dp, dns, fns in os.walk(a.verifier_from):
            dns[:] = [x for x in dns if x not in (".git", "__pycache__", ".ghost_site")]
            for fn in fns:
                rel = os.path.relpath(os.path.join(dp, fn), a.verifier_from).replace(os.sep, "/")
                if is_verifier(rel):
                    d = os.path.join(a.out_dir, rel)
                    os.makedirs(os.path.dirname(d) or a.out_dir, exist_ok=True)
                    shutil.copy2(os.path.join(dp, fn), d)
    extra = load_world_extra(a.world)
    # the files the world holds whole as their bytes alone (binary ones disclose gave): written as
    # they are, before the reconstruction, which makes nothing at, above or through them (as the
    # audit's regimes copy binary files: dyn_run.regime_ghost)
    binary = {p: extra["raw"][p] for p in extra["binary"]
              if p in extra["raw"] and p not in lines and _inside(p) and not is_verifier(p)}
    for p, b in sorted(binary.items()):
        d = os.path.join(a.out_dir, p)
        try:
            data = base64.b64decode(b, validate=True)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            with open(d, "wb") as fh:
                fh.write(data)
            mode = stat.S_IMODE(os.stat(d).st_mode)
            os.chmod(d, mode | 0o111 if p in extra["executable"] else mode & ~0o111)
        except (OSError, ValueError):
            print(f"ghostrepo build: {p} cannot be written whole", file=sys.stderr)
    g = GhostRepo.from_world({p: d for p, d in lines.items() if not is_verifier(p)}, lengths,
                             {p for p in exists if not is_verifier(p)},
                             files_exist={p for p in extra["files_exist"] if not is_verifier(p)},
                             dirs_exist=extra["dirs_exist"], complete_dirs=extra["complete_dirs"],
                             facts={p: f for p, f in extra["facts"].items() if not is_verifier(p)},
                             withheld=extra["withheld"], open_dirs=extra["open_dirs"],
                             known_absent=extra["known_absent"], whole=set(binary))
    above = {x for p in binary for x in _parents(os.path.dirname(p))}
    for p in list(g.files):
        if p in binary or p in above or through_file(p, binary):
            del g.files[p]
    g.write(a.out_dir)
    # before anything reads the tree: the exact bytes and the execute bits of what it made
    write_exact(a.out_dir, g, lines, lengths, extra["raw"], extra["executable"])
    write_unknown_inits(a.out_dir, extra["absent"])
    write_site(a.out_dir)
    gone = os.path.join(a.out_dir, GONE_FILE)
    if extra["gone"]:
        with open(gone, "w") as fh:
            json.dump(sorted(extra["gone"]), fh)
    elif os.path.exists(gone):
        os.remove(gone)
    # for grade's module check: a path the world shows need not be in the tree (an ls entry with no
    # extension is not created), and grade sees only the tree
    with open(os.path.join(a.out_dir, TOPS_FILE), "w") as fh:
        json.dump(sorted(module_tops(set(lines) | exists | extra["files_exist"] | extra["dirs_exist"]
                                     | extra["open_dirs"])), fh)
    print(json.dumps({"files": g.summary(), "py_witnessed": sum(f.witnessed for f in g.files.values()),
                      "py_kept": sum(f.kept for f in g.files.values() if f.path.endswith(".py"))}))
    return 0


# -- running tests ----------------------------------------------------------------------------

# What run_pytest appends to the output of a run it stopped at the timeout (its rc is then -9).
TIMED_OUT = "\nTIMEOUT"


def run_pytest(tree: str, python: str, pytest_args: list[str], timeout: float,
               extra_env: Optional[dict] = None) -> tuple[int, str]:
    site = write_site(tempfile.mkdtemp(prefix="ghost_site_"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
    paths = [site, tree] + ([os.path.join(tree, "src")] if os.path.isdir(os.path.join(tree, "src")) else [])
    env.update(PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE="1", GHOST_ROOT=tree)
    env.update(extra_env or {})
    cmd = [python, "-m", "pytest", "-rA", "--tb=line", "-p", "no:cacheprovider", *pytest_args]
    try:
        p = subprocess.run(cmd, cwd=tree, env=env, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or b"").decode() if isinstance(ex.stdout, bytes) else (ex.stdout or "")
        return -9, out + TIMED_OUT
    finally:
        shutil.rmtree(os.path.dirname(site), ignore_errors=True)


def summarize(out: str) -> dict:
    """The tests of pytest's short summary (``-rA``) by outcome; a skip names where it was
    skipped, not the test."""
    res = {"passed": [], "failed": [], "errors": [], "skipped": []}
    for ln in out.splitlines():
        for key, tag in (("passed", "PASSED "), ("failed", "FAILED "), ("errors", "ERROR "), ("skipped", "SKIPPED ")):
            if ln.startswith(tag):
                res[key].append(ln[len(tag):].split(" - ")[0].strip())
    return res


# -- footprint --------------------------------------------------------------------------------

# what a footprint and a disclosure do not walk: git's store, bytecode, the hooks, virtualenvs
UNWALKED = (".git", "__pycache__", ".ghost_site", ".venv", "venv")


def _snapshot_dir(repo: str) -> str:
    """A new directory for a footprint's copy of the repository, outside it (where the temporary
    directory is inside the repository, beside it: the run would find the copies)."""
    snap = tempfile.mkdtemp(prefix="ghost_fp_snap_")
    root, real = os.path.realpath(repo), os.path.realpath(snap)
    if real.startswith(root.rstrip(os.sep) + os.sep):
        os.rmdir(snap)
        snap = tempfile.mkdtemp(prefix="ghost_fp_snap_", dir=os.path.dirname(root))
    return snap


def _utf8_size(path: str) -> Optional[int]:
    """The size of a file that reads as UTF-8 text (as ``open(path, encoding="utf-8").read()``
    does), else None; read a piece at a time, never whole."""
    dec = codecs.getincrementaldecoder("utf-8")()
    n = 0
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                n += len(chunk)
                dec.decode(chunk)
        dec.decode(b"", final=True)
    except (UnicodeDecodeError, OSError):
        return None
    return n


def _no_statements(path: str) -> bool:
    """Whether a file reads as Python source with no statement (``footprint.no_statements``)."""
    try:
        with open(path, encoding="utf-8") as fh:
            return no_statements(fh.read())
    except (UnicodeDecodeError, OSError):
        return False


def _stop_on_signal(signum, frame):
    raise SystemExit(128 + signum)


def cmd_footprint(a: argparse.Namespace) -> int:
    repo = os.path.abspath(a.repo)
    # the snapshot is a copy of the repository's files: a footprint stopped by a signal (a
    # timeout's SIGTERM, a closed terminal's SIGHUP) removes it too, as it stops its pytest
    old = {}
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            old[sig] = signal.signal(sig, _stop_on_signal)
        except (ValueError, OSError):  # not the main thread
            pass
    # one footprint of a checkout at a time, from its first look at it to its last: what another one
    # reads there meanwhile (its copy of every file) and its setting of the access times would count
    # as this one's tests' reads (footprint.AtimeReads)
    lock = lock_dir(repo, lambda: print("ghostrepo footprint: another footprint of this checkout is running; "
                                        "waiting for it to end", file=sys.stderr))
    try:
        snap = _snapshot_dir(repo)
        try:
            return _footprint(a, repo, snap)
        finally:
            shutil.rmtree(snap, ignore_errors=True)
    finally:
        if lock is not None:
            os.close(lock)
        for sig, h in old.items():
            signal.signal(sig, h)


def _footprint(a: argparse.Namespace, repo: str, snap: str) -> int:
    # What the tree held before the run (which may remove files): no path in it, nor below one the
    # walk does not enter (what it skips, a link to a directory), is known to be missing from it.
    # Its files are the repository's, as they were then: what the run makes (an output it moves
    # into place, a database) is not, nor is what it writes into one of them. Its regular files
    # (not the verifier's) are copied into ``snap``, bytes and mode, and the world is read from
    # the copies after the run, a file at a time: nothing of their text is held while the tests
    # run (a large data file they never touch would be, whole). A link to a file of the
    # repository reads as that file did; one to anything else (a verifier's file, a file outside
    # the repository or below a directory the walk skips) as what it pointed to then, copied
    # through the link: what the run read through it.
    before: set[str] = set()
    pre_files: set[str] = set()
    copies: dict[str, str] = {}  # a file of the repository -> its copy in ``snap``
    links: dict[str, str] = {}
    pre_exec: set[str] = set()  # the files with an execute bit (through a link: its target's)
    for dp, dns, fns in os.walk(repo):
        rel = os.path.relpath(dp, repo)
        before |= {os.path.normpath(os.path.join(rel, x)).replace(os.sep, "/") for x in dns + fns}
        dns[:] = [x for x in dns if x not in UNWALKED]
        for fn in fns:
            rp = os.path.normpath(os.path.join(rel, fn)).replace(os.sep, "/")
            pre_files.add(rp)
            if is_verifier(rp):
                continue
            full = os.path.join(dp, fn)
            try:
                st = os.stat(full)  # what os.stat and os.access answer for it
            except OSError:
                continue  # a dangling link
            if not stat.S_ISREG(st.st_mode):
                continue  # a pipe, a device: no text
            if st.st_mode & 0o111:
                pre_exec.add(rp)
            if os.path.islink(full):
                links[rp] = full
                continue
            copy = os.path.join(snap, rp)
            try:
                os.makedirs(os.path.dirname(copy), exist_ok=True)
                shutil.copy2(full, copy)
            except OSError:
                continue
            copies[rp] = copy
    root = os.path.realpath(repo)
    for rp, full in sorted(links.items()):
        target = os.path.relpath(os.path.realpath(full), root).replace(os.sep, "/")
        if target in copies:
            copies[rp] = copies[target]
            continue
        copy = os.path.join(snap, rp)
        try:
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            shutil.copy2(full, copy)  # (through the link)
        except OSError:
            continue
        copies[rp] = copy
    tmp = tempfile.mkdtemp(prefix="ghost_fp_")
    trace_out, open_log = os.path.join(tmp, "trace.json"), os.path.join(tmp, "open.log")
    # what C code or another program reads or lists (a library that opens files itself, a shell
    # script) shows in no hook, only in access times; those of the files the run did not read are
    # set back after it, in the owner's checkout. A git that the tests start there reads no file
    # for that: it has looked at the checkout before (settle_git), and is told to leave the change
    # times that setting them moves alone (git_env; its git is made after the walk, which then does
    # not take it for one of the checkout's files where the temporary directory is in it)
    settle_git(repo, os.environ)
    reads = AtimeReads(repo, UNWALKED)
    try:
        rc, out = run_pytest(repo, a.python, a.pytest_args, a.timeout,
                             {"GHOST_TRACE_OUT": trace_out, "GHOST_OPEN_LOG": open_log,
                              **git_env(os.environ, os.path.join(tmp, "bin"))})
    finally:
        reads.log(open_log)
    if not reads.ok:
        print("ghostrepo footprint: reading a file or listing a directory here may leave its access time as it was "
              "(a noatime, nodiratime or read-only mount, another user's file): what the tests read or listed from "
              "C code or another program may be missing from the world", file=sys.stderr)
    executed = TaskEnv.trace_lines(trace_out)
    records = TaskEnv.open_records(open_log)
    shutil.rmtree(tmp, ignore_errors=True)
    res = summarize(out)
    # A run whose pytest status is not 0 or 1 did not run its tests to the end: stopped at the
    # timeout or killed (then the tracer, which writes at exit, wrote nothing), interrupted, or
    # ended by an error or by finding no tests. A run whose tests ran while the tracer saw nothing
    # (another tracer took over: pytest-cov) has no trace either, and every file it opened would be
    # disclosed whole, code the tests never ran included. Neither is what the tests execute: no world.
    why = None
    if rc not in (0, 1):
        why = ("the tests did not finish within --timeout" if out.endswith("\nTIMEOUT") else
               f"the tests did not run to the end (pytest's exit status {rc})")
    elif not executed and a.grain != "file" and (res["passed"] or res["failed"]):
        why = "the tests ran but the line tracer recorded nothing (another tracer, such as pytest-cov's, replaced it)"
    if why:
        print(f"ghostrepo footprint: {why}: no world written", file=sys.stderr)
        print(json.dumps({"error": why, "tests_passed": len(res["passed"]),
                          "tests_failed": len(res["failed"]) + len(res["errors"])}))
        return rc if isinstance(rc, int) and rc > 1 else 1
    facts = access_facts(records, {p for p in pre_files if not is_verifier(p)}, pre_files, before)
    opened = facts["opened"]
    select = {"line": disclosed_lines, "function": function_lines}.get(a.grain)
    lines: dict[str, dict[int, str]] = {}
    held: dict[str, set] = {}
    lengths: dict[str, int] = {}
    raw: dict[str, str] = {}
    total_bytes = disclosed = 0
    for rel in sorted(copies):
        path = copies[rel]
        ex = executed.get(rel)
        part = bool(rel.endswith(".py") and ex and select is not None)
        # a file it opened, or probed (its size, mode or times) or used otherwise (moved, linked,
        # changed one), whole: a stand-in that only exists would answer otherwise (a module it
        # probed only is a stub, which logs if it runs)
        if not part and not (ex or rel in executed or rel in opened or rel in facts["used_files"]
                             or (rel in facts["probed_files"] and not rel.endswith(".py"))):
            # but a module it listed or probed, and did not import, that has no statement runs
            # nothing, which is known: it is disclosed as its lines, all of them layout lines
            # (whole at --grain file)
            if not (rel.endswith(".py") and rel in facts["files_exist"] and _no_statements(path)):
                total_bytes += _utf8_size(path) or 0  # text or not, without reading it whole
                continue
            part = select is not None
        try:
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
        except (UnicodeDecodeError, OSError):
            continue
        size = os.path.getsize(path)
        rl = src.split("\n")
        if rl and rl[-1] == "":
            rl = rl[:-1]
        total_bytes += size
        if part:
            keep = {k: rl[k - 1] for k in (select(src, ex) if ex else ()) if 1 <= k <= len(rl)}
            for k in layout_lines(src):
                if 1 <= k <= len(rl) and k not in keep:
                    keep[k] = ""
                    if rl[k - 1]:  # a comment, its text withheld
                        held.setdefault(rel, set()).add(k)
        else:
            keep = {k + 1: v for k, v in enumerate(rl)}
        lines[rel], lengths[rel] = keep, len(rl)
        exact = None
        if len(keep) == len(rl) and rel not in held:
            # whole: its bytes where its lines lose them (a CR, no newline at the end)
            with open(path, "rb") as fh:
                exact = _raw_of(rl, fh.read())
        if exact is not None:
            raw[rel] = exact
            disclosed += size
        else:
            disclosed += sum(len(v.encode()) + 1 for v in keep.values())
    world = _world_json(lines, lengths, set(lines), {"withheld": held, "raw": raw})
    world.update({k: sorted(facts[k]) for k in ("files_exist", "dirs_exist", "complete_dirs", "known_absent")})
    world["files_exist"] = [p for p in world["files_exist"] if p not in lines]
    # the mode it had: a file the world holds in any form (a stand-in known to exist too) that has
    # an execute bit has one in the reconstruction (os.access(X_OK), running it)
    exe = sorted(p for p in set(lines) | set(world["files_exist"]) if p in pre_exec)
    if exe:
        world["executable"] = exe
    _ensure_parent(a.output)
    with open(a.output, "w") as fh:
        json.dump(world, fh)
    # "atime": whether the world has what the tests read or listed whatever did (AtimeReads.ok)
    print(json.dumps({"tests_passed": len(res["passed"]), "tests_failed": len(res["failed"]) + len(res["errors"]),
                      "files": len(lines), "disclosed_bytes": disclosed, "repo_bytes": total_bytes,
                      "disclosed_frac": round(disclosed / max(1, total_bytes), 4), "atime": reads.ok}))
    return 0


# -- grade ------------------------------------------------------------------------------------

def _need(r: tuple) -> str:
    """A request of ghostrepo.ask as text: ``path:line``, ``module m``, ``name n in m``, ..."""
    if r[0] == "line":
        return f"{r[1]}:{r[2]}"
    if r[0] == "name":
        return f"name {r[1]}" + (f" in {r[2]}" if r[2] else "")
    return " ".join(str(x) for x in r)


def cmd_grade(a: argparse.Namespace) -> int:
    tmp = tempfile.mkdtemp(prefix="ghost_grade_")
    tree = os.path.join(tmp, "tree")
    shutil.copytree(a.ghost_dir, tree, symlinks=True, ignore=shutil.ignore_patterns(".ghost_site"))
    before = python_text(tree)
    patch = ""
    if a.patch:
        # as git apply reads it: the carriage returns of a CRLF file's lines are part of them
        with open(a.patch, newline="") as fh:
            patch = fh.read()
        try:
            apply_patch_edits(tree, patch)
        except PatchFailed as ex:
            # what was applied of it is not the patched program, and no disclosure makes the rest
            # apply: abstain, asking for nothing (a crash would exit 1, which reads as "fail")
            shutil.rmtree(tmp, ignore_errors=True)
            print(json.dumps({"verdict": "abstain", "passed": 0, "skipped": 0, "failed": [], "errors": [], "needs": [],
                              "stopped": None, "hits": {"patchfail": 1}, "hit_examples": [f"patchfail {ex}"[:200]],
                              "requests": []}, indent=1))
            return 3
    hit_log = os.path.join(tmp, "hits.log")
    rc, out = run_pytest(tree, a.python, a.pytest_args, a.timeout, {"GHOST_HIT_LOG": hit_log})
    from .ask import blocks_verdict, drop_answered, map_hits, requests_from_run, submodules_missing

    hit_lines = open(hit_log, errors="replace").read().splitlines() if os.path.isfile(hit_log) else []
    # a gap or stub import the hooks could not log, as the output shows it (runner.lost_records)
    hit_lines += [k + " " + what for k, what in lost_records(out, {ln.split(" ", 1)[0] for ln in hit_lines})]
    tops_path = os.path.join(a.ghost_dir, TOPS_FILE)
    shown = json.load(open(tops_path)) if os.path.exists(tops_path) else []
    # every missing name the output reports: the runner's default reads the first 50 by kind, so a
    # missing module reported after 50 NameErrors went unread (ghostrepo.ask.names_capped)
    names = missing_names(out, cap=sys.maxsize)
    importable: Optional[dict] = {}  # listed only when the run missed a module
    if any(n.split(":")[0] in ("mod", "nomod") for n in names):
        try:
            importable = importable_tops(a.python)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as ex:
            # abstain rather than crash after the run: a crash exits 1, which reads as "fail"
            print(f"ghostrepo grade: {ex}; every module the run missed counts as the repository's",
                  file=sys.stderr)
            importable = None
    un = unresolved(tree, names, RepoTops(importable, a.ghost_dir, shown), before)
    # a name a package of the tree lacks where the tree has no module of that name either, nor had
    # one before the patch (from M import N of a submodule the reconstruction lacks), is a missing
    # module M.N: below the root or src, the import roots this run has (ask.submodules_missing)
    un += [e for e in submodules_missing(names, tree, a.ghost_dir, ["", "src"]) if e not in un]
    gone_path = os.path.join(a.ghost_dir, GONE_FILE)
    if os.path.exists(gone_path):  # a name or module the owner said the repository lacks is no gap
        with open(gone_path) as fh:
            hit_lines, un = drop_answered(hit_lines, un, json.load(fh))
    hits: dict[str, int] = {}
    examples = []
    for ln in hit_lines:
        kind = ln.split(" ", 1)[0]
        hits[kind] = hits.get(kind, 0) + 1
        if len(examples) < 5:
            examples.append(ln.strip()[:200])
    if un:
        hits["undef_out"] = len(un)
        examples += [f"undef_out {x}" for x in un[:3]]
    # what the reconstruction would need for a verdict, in base line numbers (the patch may have
    # moved lines of the copy the tests ran in): the requests ghostrepo.ask answers
    reqs = sorted(set(requests_from_run(map_hits(hit_lines, tree, a.ghost_dir, patch), un, a.ghost_dir)), key=str)
    res = summarize(out)
    shutil.rmtree(tmp, ignore_errors=True)
    # a test failed, or pytest did (an exit status other than 0, or 5 for nothing collected)
    broke = bool(res["failed"] or res["errors"]) or rc not in (0, 5)
    # a run stopped at the timeout may not have given every test's outcome (pytest reports them
    # when its session ends), and which tests a verdict needs is not known here: no verdict (what
    # it logged until then is still asked for)
    stopped = rc == -9 and out.endswith(TIMED_OUT)
    # a skip can be the reconstruction's doing: a test that skips when a module or a file is
    # missing skips where the reconstruction lacks it, which logs an any-tier record (nomodule,
    # nofile; extproc for a program a test started, which reads the reconstruction unmonitored)
    # that withholds no verdict by itself, and in the real repository it runs, and may fail. A run
    # that skipped a test and logged such a record gets no verdict, and asks for what it lacked
    from .runner import SIGNAL_ANY

    unvouched_skip = bool(res["skipped"]) and any(hits.get(k) for k in SIGNAL_ANY)
    # abstain whenever the run reached what the reconstruction does not know, whatever the
    # outcome: a run that swallowed a stub's ImportError can pass where the real one fails
    if stopped or blocks_verdict(hits, hit_lines):
        verdict = "abstain"
    elif broke:
        verdict = "fail"
    elif unvouched_skip:
        verdict = "abstain"
    else:
        # a pass needs a test that passed: a run in which every test was skipped, or none was
        # collected, shows nothing that passes. The audit's graders likewise require every
        # required test to pass
        verdict = "pass" if res["passed"] else "fail"
    print(json.dumps({"verdict": verdict, "passed": len(res["passed"]), "skipped": len(res["skipped"]),
                      "stopped": "timeout" if stopped else None, "failed": res["failed"][:20],
                      "errors": res["errors"][:20], "needs": sorted({_need(r) for r in reqs})[:20],
                      "hits": hits, "hit_examples": examples,
                      "requests": [list(r) for r in reqs] if verdict == "abstain" else []}, indent=1))
    return {"pass": 0, "fail": 1, "abstain": 3}[verdict]


# -- disclose ----------------------------------------------------------------------------------

def _ranges(ks: list[int]) -> str:
    out: list[str] = []
    for k in sorted(ks):
        if out and int(out[-1].split("-")[-1]) == k - 1:
            out[-1] = out[-1].split("-")[0] + f"-{k}"
        else:
            out.append(str(k))
    return ",".join(out)


def cmd_disclose(a: argparse.Namespace) -> int:
    from .ask import Oracle, disclose
    from .gitrepo import is_text_path, split_lines

    lines, lengths, exists = load_world(a.world)
    world = {"lines": lines, "lengths": lengths, "exists": exists, **load_world_extra(a.world)}
    real_lines: dict[str, list[str]] = {}  # what the owner may disclose: text files, not the verifier
    entries: set[str] = set()  # what a listing names: binary files and links too, which build does not copy
    for dp, dns, fns in os.walk(a.repo):
        dns[:] = [x for x in dns if x not in UNWALKED]
        for fn in fns:
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, a.repo).replace(os.sep, "/")
            if is_verifier(rel):
                continue
            entries.add(rel)
            if not is_text_path(rel) or os.path.islink(full):
                continue
            with open(full, "rb") as fh:
                b = fh.read()
            if b"\0" not in b[:8192]:
                real_lines[rel] = split_lines(b)
    requests: set = set()
    for path in a.needs:
        with open(path) as fh:
            requests |= {tuple(r) for r in json.load(fh).get("requests", [])}
    oracle = Oracle(a.repo, real_lines, roots=["", "src"] + list(a.import_root or []), entries=entries)
    got = disclose(world, oracle, sorted(requests, key=str), real_lines, is_verifier)
    # A file asked for (a read of it was a data gap) that the checkout has but whose lines cannot be
    # disclosed (a binary file, one that is not text): given whole, as its exact bytes (raw), which
    # build writes as they are, as the audit's regimes copy binary files. Not one the world has
    # lines of, nor a link
    whole = []
    for r in sorted(requests, key=str):
        p = os.path.normpath(r[1]).replace(os.sep, "/") if r[0] == "file" and len(r) > 1 else ""
        if p not in entries or p in real_lines or p in world["lines"] or p in world["raw"]:
            continue
        full = os.path.join(a.repo, p)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        with open(full, "rb") as fh:
            world["raw"][p] = base64.b64encode(fh.read()).decode("ascii")
        world["binary"].add(p)
        whole.append(p)
    # What lines cannot say of the files the world now holds, from the checkout (what the world had
    # of it stays): the exact bytes of each it holds whole whose lines lose them (a CR, no newline at
    # the end, bytes that are not UTF-8), and which of those it holds in any form are executable
    for p, d in world["lines"].items():
        if p in world["raw"] or is_verifier(p) or not _inside(p) or world["withheld"].get(p):
            continue
        ls = _whole_lines(d, world["lengths"].get(p))
        full = os.path.join(a.repo, p)
        if ls is None or not os.path.isfile(full):
            continue
        try:
            with open(full, "rb") as fh:
                exact = _raw_of(ls, fh.read())
        except OSError:
            continue
        if exact is not None:
            world["raw"][p] = exact
    for p in set(world["lines"]) | world["exists"] | world["files_exist"] | world["binary"]:
        if p in world["executable"] or is_verifier(p) or not _inside(p):
            continue
        try:
            st = os.stat(os.path.join(a.repo, p))
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and st.st_mode & 0o111:
            world["executable"].add(p)
    _ensure_parent(a.output)
    with open(a.output, "w") as fh:
        json.dump(_world_json(world["lines"], world["lengths"], world["exists"],
                              {k: world[k] for k in (*WORLD_SETS, "facts", "withheld", "raw", "executable")}), fh)
    print(json.dumps({"requests": len(requests), "disclosed": {p: _ranges(ks) for p, ks in got["shown"].items()},
                      "lines": got["lines"], "facts_files": got["facts"], "absent": sorted(got["absent"]),
                      "gone": sorted(got["gone"]), "known_absent": sorted(got["known_absent"]), "whole": whole},
                     indent=1))
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    rest: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, rest = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(prog="ghostrepo", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("world", help="SWE-agent trajectories -> world JSON (stitched)")
    w.add_argument("trajectories", nargs="+")
    w.add_argument("--root", help="repository root inside the agent's container, e.g. /repo")
    w.add_argument("-o", "--output", required=True)
    b = sub.add_parser("build", help="world JSON -> loud reconstruction")
    b.add_argument("world")
    b.add_argument("out_dir")
    b.add_argument("--verifier-from", help="copy test files and test config from this checkout")
    f = sub.add_parser("footprint", help="what the tests of a real checkout execute -> world JSON")
    f.add_argument("repo")
    f.add_argument("-o", "--output", required=True)
    f.add_argument("--grain", choices=("line", "function", "file"), default="function")
    f.add_argument("--python", default=sys.executable)
    f.add_argument("--timeout", type=float, default=1800)
    g = sub.add_parser("grade", help="grade a patch in a reconstruction: pass, fail or abstain")
    g.add_argument("ghost_dir")
    g.add_argument("--patch")
    g.add_argument("--python", default=sys.executable)
    g.add_argument("--timeout", type=float, default=1800)
    d = sub.add_parser("disclose", help="the owner's side: answer what grade asked for from the real checkout")
    d.add_argument("repo", help="the real checkout")
    d.add_argument("world", help="the world the reconstruction was built from")
    d.add_argument("--needs", nargs="+", required=True, help="outputs of grade (JSON) whose requests to answer")
    d.add_argument("--import-root", action="append", help="a directory modules are imported from, besides . and src")
    d.add_argument("-o", "--output", required=True, help="the world with the answer added")
    a = ap.parse_args(argv)
    a.pytest_args = rest
    return {"world": cmd_world, "build": cmd_build, "footprint": cmd_footprint, "grade": cmd_grade,
            "disclose": cmd_disclose}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
