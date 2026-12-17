"""Reward-fidelity audit: grade real candidate patches in the real repository and in
reconstructions of it built from what traces witnessed or what a verifier executed.

Per task:
  1. check out the base commit, install dependencies into a venv, uninstall the project;
  2. validate the real environment: the gold patch passes the FAIL_TO_PASS tests, the base fails
     them (a run the harness stopped shows neither, nor does one that read the real checkout while
     it ran in a copy of it), and candidate verdicts are compared with the recorded nebius outcomes;
  3. record the verifier footprint (lines executed + files opened) of the base and gold runs;
  4. build one environment per disclosure regime and grade base, gold and every candidate in it.

A test whose outcome varies from run to run decides nothing on one run. A base and gold pair that
does not tell base from gold is run twice more before the environment is rebuilt or the task found
not to reproduce (step 2), and a candidate's run in a regime whose verdict differs from its real one
with no main-tier record is made again, with the real run, ``--recheck`` more times (step 4): the
analysis counts it as a silent error unless most runs of the reconstruction gave the verdict most
real runs gave, and leaves out a candidate whose real runs did not mostly give the graded one.

The verifier (test files, conftest, pytest configuration), the binary files and what the install
wrote into the checkout are given in full in every regime; the regimes differ only in how much of
the rest of the repository (the *world*) they contain.

Each task runs in a process of its own, up to N at a time, in a work directory of its own
(GHOST_WORK/<iid>, one directory per attempt below it). Stopping dyn_run stops its tasks and their
test runs, and a stopped task records no result, so the next dyn_run runs it: SIGTERM, Ctrl-C, a
hangup (SIGHUP; nohup makes dyn_run ignore it), or SIGKILL (its task processes get SIGTERM when
it dies). A task whose process dies without finishing it (the OOM killer) gets the result stage
"worker_died", with the error that ended it, and runs again the next time dyn_run is started.
Two dyn_runs never run one task at once (a lock beside its work directory): the second skips it.

Usage: python scripts/dyn_run.py TASKS_DIR OUT_DIR [--only IID ...] [--workers N] [--limit N] [--recheck K]
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import multiprocessing
import os
import pickle
import random
import re
import shutil
import signal
import stat
import tempfile
import sys
import time
import traceback
from multiprocessing.connection import wait
from typing import Iterable, Optional

import analyze_dyn
from common import REPOS

from ghostrepo.footprint import access_facts, disclosed_lines, function_lines, layout_lines, no_statements
from ghostrepo.ghost import (GhostRepo, PatchFailed, apply_patch_edits, line_origins, rewritten_lines,
                             split_patch_ops, through_file, write_unknown_inits)
from ghostrepo.gitrepo import is_text_path, split_lines
from ghostrepo.runner import (SIGNAL_MAIN, RepoTops, TaskEnv, copytree, importable_tops, module_tops, python_text,
                              remove_tree, run_tmpdirs, sh, stop_processes, task_python, unresolved)
from ghostrepo.scope import scope_facts

WORK = os.path.abspath(os.environ.get("GHOST_WORK", os.path.join(tempfile.gettempdir(), "ghostrepo-dyn")))
TEST_RE = re.compile(r"(^|/)(tests?|testing)(/|$)")
# (as cli.VERIFIER_FILES: conftest.py and every configuration file pytest looks for)
HARNESS = {"pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "tox.ini", "setup.cfg", "pyproject.toml",
           "conftest.py"}
MAX_PASS = 6
MAX_FAIL = 6
# how many more times a quiet disagreement's two runs are made (--recheck; 0: none)
RECHECK = 3


def is_verifier(p: str) -> bool:
    b = os.path.basename(p)
    return bool(TEST_RE.search(p)) or b.startswith("test_") or b.endswith("_test.py") or b in HARNESS


def is_text_file(path: str) -> bool:
    if not is_text_path(path) or os.path.islink(path) or not os.path.isfile(path):
        return False
    with open(path, "rb") as fh:
        return b"\0" not in fh.read(8192)


def read_lines(path: str) -> list[str]:
    with open(path, "rb") as fh:
        return split_lines(fh.read())


def patch_paths(patch: str) -> set[str]:
    out = set()
    for old, info in split_patch_ops(patch).items():
        out.add(old)
        out.add(info["path"])
    return out


def tp_skip(tp_tree: str, tp_paths: set[str]) -> frozenset:
    """The test patch's paths whose parts in a candidate are not applied to a reconstruction: the
    run puts them back from the test-patched tree (``restore_from``) whatever the candidate does.
    Not one the test patch deletes: the candidate's part is applied (a directory it leaves empty
    goes, as git apply removes it from the real checkout), and the run then removes the path."""
    return frozenset(x for x in tp_paths if os.path.lexists(os.path.join(tp_tree, x)))


def git_apply(tree: str, patch: str) -> bool:
    if not patch.strip():
        return True
    data = patch if patch.endswith("\n") else patch + "\n"
    rc, out = sh(["git", "apply", "--whitespace=nowarn", "-"], cwd=tree, input=data.encode())
    if rc == 0:
        return True
    if not shutil.which("patch"):
        raise RuntimeError("git apply refused a patch, and GNU patch, which may still take it, is not installed")
    rc, out = sh(["patch", "-p1", "-F3", "--no-backup-if-mismatch", "-s", "-f"], cwd=tree, input=data.encode())
    return rc == 0


def restore_from(dst: str, ref: str, paths: set[str]) -> None:
    """Make ``paths`` in ``dst`` identical to ``ref`` (the base tree with the test patch applied)."""
    for p in paths:
        s, d = os.path.join(ref, p), os.path.join(dst, p)
        if os.path.lexists(d):
            if os.path.isdir(d) and not os.path.islink(d):
                shutil.rmtree(d)
            else:
                os.remove(d)
        if os.path.lexists(s):
            os.makedirs(os.path.dirname(d) or dst, exist_ok=True)
            shutil.copy2(s, d, follow_symlinks=False)


def leak_records(r: dict) -> list[str]:
    """What a run (``TaskEnv.run_tests``' result) read of the real checkout while it ran in a copy
    of it: a few of its ``leak`` records (none kept if the run logged too many others first)."""
    return [x for x in r.get("hit_lines", ()) if x.startswith("leak ")][:5]


def classify(tail: str) -> list[str]:
    tags = []
    for tag, pat in (("ghostgap", "__GhostGap__"), ("ghost_import", "never witnessed in the trace"),
                     ("modnotfound", "ModuleNotFoundError"), ("importerror", "ImportError"),
                     ("syntax", "SyntaxError"), ("indent", "IndentationError"), ("nameerror", "NameError"),
                     ("attributeerror", "AttributeError"), ("collect_error", "ERROR collecting"),
                     ("filenotfound", "FileNotFoundError")):
        if pat in tail:
            tags.append(tag)
    return tags


# what a footprint knows about the file tree besides contents (see footprint.access_facts)
TREE_FACTS = ("files_exist", "dirs_exist", "complete_dirs", "known_absent")


def tree_dirs(paths) -> set[str]:
    """Every directory holding one of ``paths`` (relative), the root as ``"."``: the directories a
    reconstruction that holds all of ``paths`` lists exactly as the real tree does."""
    out = {"."}
    for p in paths:
        d = os.path.dirname(p)
        while d:
            out.add(d)
            d = os.path.dirname(d)
    return out


def union_worlds(ws: list[dict]) -> dict:
    lines: dict[str, dict[int, str]] = {}
    held: dict[str, set] = {}  # lines the union has only as a blank stand-in for a comment
    lengths: dict[str, int] = {}
    exists: set[str] = set()
    facts: dict[str, set] = {k: set() for k in TREE_FACTS}
    static: dict = {}
    for w in ws:
        static.update(w.get("facts") or {})
        for p, d in w["lines"].items():
            tgt = lines.setdefault(p, {})
            h, wh = held.setdefault(p, set()), set((w.get("withheld") or {}).get(p, ()))
            for k, v in d.items():
                if k in wh:
                    if k not in tgt:
                        tgt[k] = v
                        h.add(k)
                elif k not in tgt or k in h:  # a world that shows the text wins over a stand-in
                    tgt[k] = v
                    h.discard(k)
        for p, n in w["lengths"].items():
            lengths.setdefault(p, n)
        exists.update(w["exists"])
        for k in TREE_FACTS:
            facts[k].update(w.get(k, ()))
    return {"lines": lines, "withheld": {p: h for p, h in held.items() if h}, "lengths": lengths,
            "exists": exists, **facts, "facts": static or None}


def world_part(w: dict, keep) -> dict:
    return {
        "lines": {p: d for p, d in w["lines"].items() if keep(p)},
        "withheld": {p: h for p, h in (w.get("withheld") or {}).items() if keep(p)},
        "lengths": {p: n for p, n in w["lengths"].items() if keep(p)},
        "exists": {p for p in w["exists"] if keep(p)},
        "files_exist": {p for p in w.get("files_exist", ()) if keep(p)},
        "dirs_exist": set(w.get("dirs_exist", ())),
        "complete_dirs": set(w.get("complete_dirs", ())),
        "facts": {p: f for p, f in (w.get("facts") or {}).items() if keep(p)} or None,
    }


def footprint_whole(text_files: Iterable[str], executed: dict, facts: dict) -> set[str]:
    """The files a verifier footprint discloses whole (``facts``: ``access_facts`` of its run;
    ``executed``: the lines it ran, by file): every text file it opened, probed (its size, mode or
    times) or used otherwise (moved, linked, changed or removed one), but of the modules only those
    it ran no line of (an empty ``__init__.py``) and those it opened as files or used otherwise.
    A stand-in that only exists would answer such a probe or use otherwise, silently (an empty,
    non-executable file, moved and then read or run); a module it only probed is a stub, which
    logs if it runs. The regimes copy these from the checkout: bytes and mode as they are."""
    touched = facts["opened"] | facts["probed_files"] | facts["used_files"]
    out = set()
    for p in text_files:
        if not p.endswith(".py"):
            if p in touched:
                out.add(p)
        elif not executed.get(p) and (p in executed or p in facts["opened"] or p in facts["used_files"]):
            out.add(p)
    return out


def ghost_from_world(world: dict, whole: Iterable[str] = ()) -> GhostRepo:
    """``whole``: the files the build copies in whole after the reconstruction (``from_world``)."""
    return GhostRepo.from_world(world["lines"], world["lengths"], set(world["exists"]),
                                files_exist=world.get("files_exist", ()), dirs_exist=world.get("dirs_exist", ()),
                                complete_dirs=world.get("complete_dirs", ()), facts=world.get("facts"),
                                withheld=world.get("withheld"), open_dirs=world.get("open_dirs", ()),
                                known_absent=world.get("known_absent", ()), whole=whole)


def install_outputs(tree: str, manifest) -> tuple[list[str], list[str]]:
    """What the checkout ``tree`` holds after the install besides what git tracks, mostly what the
    install wrote (egg-info, a ``_version.py`` that setuptools_scm writes, compiled extensions):
    every file git does not track (a link to a directory too, which the walk does not enter), and
    every directory under which it tracks nothing, empty ones too (a submodule's, which the checkout
    leaves empty). Every regime has them whole (see ``regime_ghost``). No cache can be among them:
    tests never run in the checkout but in copies of it, with pytest's cache off and no bytecode
    written, so the only cache there is the bytecode of what the install imported, which is not
    walked."""
    tracked = set(manifest)
    tracked_dirs = tree_dirs(tracked)
    files: list[str] = []
    dirs: list[str] = []
    for dp, dns, fns in os.walk(tree):
        rel = os.path.relpath(dp, tree)
        if rel not in tracked_dirs:
            dirs.append(rel)
        links = [x for x in dns if os.path.islink(os.path.join(dp, x))]
        dns[:] = sorted(x for x in dns if x not in (".git", "__pycache__") and x not in links)
        for fn in sorted(fns + links):
            rp = os.path.normpath(os.path.join(rel, fn))
            if rp not in tracked:
                files.append(rp)
    return files, dirs


def regime_ghost(world: dict, whole_files: set, binary: set, outputs: Iterable[str] = (),
                 output_dirs: Iterable[str] = ()) -> GhostRepo:
    """The reconstruction a regime's build writes from ``world``: without the verifier and
    ``binary`` files, copied from the real tree before it is written, nor ``whole_files``, copied
    after (known as a world's lines are: a directory one is in is not one whose entries are all
    unknown, ``from_world``'s ``whole``). A path through a whole file goes too: written first, it
    would make the file a directory and the copy would land inside it. So does a file where a whole file's directory is (a dotted
    name known only to exist, ``changelog.d``): the copy could not make the directory.

    Nor anything at, through or in the install's ``outputs`` and ``output_dirs``
    (``install_outputs``), which the build also copies first: a trace saw the outputs of its own
    install (a version file, egg-info), not the real ones, and no manifest may take one for the
    reconstruction's. The directories only they populate are given whole, so they are complete,
    and the reconstruction makes the empty ones (``dirs``), also below a path the world knows only
    by name (a submodule's directory in a directory a trace saw only in a listing). That makes the
    path exist, as a verifier or binary file copied below it does; the hooks take such a path for
    whole only where it is complete, so a probe of what the reconstruction lacks below it is still
    a gap (``pathgap``)."""
    g = ghost_from_world(world, whole_files)
    whole_dirs = tree_dirs(whole_files)
    outputs, output_dirs = set(outputs), set(output_dirs)

    def given(p: str) -> bool:
        d = p
        while d and d not in output_dirs:
            d = os.path.dirname(d)
        return bool(d) or p in outputs or through_file(p, outputs)

    for p in list(g.files):
        # binary files are copied in whole; a trace that printed one saw no lines of it
        if (is_verifier(p) or os.path.isabs(p) or p.startswith("..") or p in whole_files or p in binary
                or p in whole_dirs or through_file(p, whole_files) or given(p)):
            del g.files[p]
    g.unmade = {p for p in g.unmade if not given(p)}
    g.dirs = {d for d in g.dirs if not given(d)} | output_dirs
    g.complete_dirs |= output_dirs
    return g


def take_modes(dst: str, tree: str) -> None:
    """Give every file in ``dst`` (a regime's tree; not its manifests, nor a link) the execute bits
    the same path has in the checkout ``tree``, where that is a regular file (not a link) with
    any: what the reconstruction made of it (a stub, a module it has in part, a stand-in known to
    exist) is written without them. Copies have them already."""
    for dp, dns, fns in os.walk(dst):
        dns[:] = [x for x in dns if x not in (".ghost_site", "__pycache__")]
        for fn in fns:
            d = os.path.join(dp, fn)
            if fn.startswith(".ghost_") or os.path.islink(d):
                continue
            try:
                st = os.lstat(os.path.join(tree, os.path.relpath(d, dst)))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_mode & 0o111:
                os.chmod(d, os.stat(d).st_mode | (st.st_mode & 0o111))


def write_regime(dst: str, tree: str, world: dict, whole_files: set, verifier: Iterable[str],
                 binary: Iterable[str], outputs: Iterable[str] = (), output_dirs: Iterable[str] = (),
                 complete: bool = False, absent: Iterable[str] = (), modes: bool = False) -> GhostRepo:
    """Build a regime in ``dst`` from the real checkout ``tree`` and return its reconstruction:
    first what every regime has whole, the ``verifier`` and ``binary`` files (a link to a directory
    among them only in the ``complete`` control) and what the install wrote (``outputs``, a link as
    a link, and ``output_dirs``: ``install_outputs``), then the
    reconstruction of ``world`` (``regime_ghost``), then ``whole_files``. With ``modes``, every file
    it made then has the execute bits the checkout's has (``take_modes``): a footprint's owner
    discloses a file's mode with it, a trace shows none. Unless the regime is
    ``complete`` (with every file present, a package directory without an ``__init__.py`` has
    none), the package directories whose ``__init__.py`` is unknown are listed
    (``write_unknown_inits``): not the install's, nor those known to be ``absent``."""
    binary, outputs, output_dirs = list(binary), list(outputs), list(output_dirs)

    def copy(p: str) -> None:
        d = os.path.join(dst, p)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(os.path.join(tree, p), d, follow_symlinks=False)

    os.makedirs(dst, exist_ok=True)
    for p in sorted(verifier) + binary:
        s = os.path.join(tree, p)
        # A link to a directory (tests/fixtures -> ../examples) only in the control, which writes no
        # reconstruction through it: elsewhere what a world knows below the link's path would be
        # written into what it points to, and a footprint discloses nothing through it
        if (os.path.lexists(s) and not os.path.isdir(s)) or (complete and os.path.islink(s)):
            copy(p)
    for p in outputs:
        copy(p)
    g = regime_ghost(world, whole_files, set(binary), outputs, output_dirs)
    g.write(dst)  # with the install's directories regime_ghost keeps
    for p in whole_files:
        copy(p)
    if modes:
        take_modes(dst, tree)
    if not complete:
        write_unknown_inits(dst, set(absent) | set(output_dirs))  # the install's are as it left them
    return g


def pick_sources(iid: str, trajs: list[dict]) -> tuple[random.Random, dict]:
    """The trajectories whose traces seed the trace regimes: up to two that failed (f0, f1) and one
    that resolved the task (s0), drawn by a generator seeded with the instance id. Returns the
    generator too, in the state the candidate draw continues from."""
    rng = random.Random(iid)
    failed_tr = [i for i, tr in enumerate(trajs) if tr["patch_hash"] and not tr["target"]]
    passed_tr = [i for i, tr in enumerate(trajs) if tr["patch_hash"] and tr["target"]]
    sources = {}
    for k, i in enumerate(rng.sample(failed_tr, min(2, len(failed_tr)))):
        sources[f"f{k}"] = i
    for k, i in enumerate(rng.sample(passed_tr, min(1, len(passed_tr)))):
        sources[f"s{k}"] = i
    return rng, sources


def task_cutoff(meta: dict):
    """The task's creation time as an --exclude-newer cutoff, if it is older than the default one."""
    from datetime import datetime, timezone

    from ghostrepo.runner import EXCLUDE_NEWER

    raw = meta.get("created_at")
    if not raw:
        return None
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    if t >= datetime.fromisoformat(EXCLUDE_NEWER.replace("Z", "+00:00")):
        return None
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def finished(out_path: str) -> bool:
    """Whether a task has its result: the record of a task process that died does not count."""
    if not os.path.exists(out_path):
        return False
    try:
        with open(out_path) as fh:
            return json.load(fh).get("stage") != "worker_died"
    except (OSError, ValueError):
        return True


def task_dir(iid: str, work: Optional[str] = None) -> str:
    """The work directory of task ``iid``: below ``work``, by default GHOST_WORK."""
    return os.path.join(os.path.abspath(work or WORK), iid)


def task_runs(iid: str, work: Optional[str] = None) -> list[bytes]:
    """What the environment of every test run of a task holds (its hit log is below the task's
    work directory): stop_processes finds an attempt's runs by it."""
    return [b"GHOST_HIT_LOG=" + os.fsencode(task_dir(iid, work) + os.sep)]


def task_lock(path: str) -> Optional[int]:
    """An exclusive lock (held until this process ends, however it ends), or None if another
    process holds it."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def write_result(out_path: str, res: dict) -> None:
    with open(out_path + ".tmp", "w") as fh:
        json.dump(res, fh)
    os.replace(out_path + ".tmp", out_path)


def attempt(iid: str, out_path: str, res: dict, body, work: Optional[str] = None) -> Optional[str]:
    """One attempt at task ``iid``: ``body(directory)`` fills ``res``, which is saved at ``out_path``.
    Returns None, or why there was no attempt: the task has its result ("cached"), or another
    process holds the task's lock (another dyn_run, or ask_run, with the same work directory).

    The attempt holds the lock (beside the task's work directory, below ``work``) throughout. It
    first stops what earlier attempts left running and removes what they left (sweep_task), then
    runs in a directory of its own below the task's work directory, removed afterwards (unless
    GHOST_KEEP). An exception of ``body`` is recorded in ``res["error"]``; when the task process
    is stopped (SystemExit, KeyboardInterrupt) nothing is saved."""
    if finished(out_path):
        return "cached"
    tdir = task_dir(iid, work)
    os.makedirs(tdir, exist_ok=True)
    lock = task_lock(tdir + ".lock")
    if lock is None:
        return "skipped, another process is running it"
    try:
        if finished(out_path):  # another process finished it since the check above
            return "cached"
        t_start = time.time()
        # an earlier attempt's runs still going (its dyn_run was killed mid-task): stopped, else
        # they load the machine and write into what they left
        left = sweep_task(iid, work)
        if left:
            res["stopped_leftovers"] = left
        remove_tree(tdir)
        os.makedirs(tdir)
        # a directory of its own for this attempt: nothing an earlier one left can write into it
        here = tempfile.mkdtemp(prefix="a", dir=tdir)
        try:
            body(here)
        except Exception:
            res["error"] = traceback.format_exc()[-3000:]
        res["secs"] = round(time.time() - t_start, 1)
        write_result(out_path, res)
        if not os.environ.get("GHOST_KEEP"):
            remove_tree(tdir)
        return None
    finally:
        os.close(lock)


def run_task(args) -> str:
    # TASKS_DIR/<iid>.pkl, OUT_DIR, the timeout scale and, if given, --recheck
    task_file, out_dir, timeout_scale = args[:3]
    recheck = args[3] if len(args) > 3 else RECHECK
    with open(task_file, "rb") as fh:
        d = pickle.load(fh)
    meta, trajs = d["meta"], d["trajs"]
    iid = meta["instance_id"]
    res: dict = {"instance_id": iid, "repo": meta["repo"], "stage": "start"}
    why = attempt(iid, os.path.join(out_dir, iid + ".json"), res,
                  lambda work: _run(meta, trajs, work, res, timeout_scale, out_dir, recheck))
    if why:
        return f"{iid}: {why}"
    return f"{iid}: {res['stage']} {res.get('valid')} {res['secs']}s"


def _run(meta: dict, trajs: list[dict], work: str, res: dict, timeout_scale: float = 1.0,
         out_dir: str = ".", recheck: int = RECHECK) -> None:
    iid = meta["instance_id"]
    rng, sources = pick_sources(iid, trajs)
    repo_git = os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git")
    env = TaskEnv(work, repo_git, meta["base_commit"])
    manifest = env.checkout()
    tree = env.tree
    res["stage"] = "checkout"

    text = [p for p in manifest if is_text_file(os.path.join(tree, p))]
    text_set = set(text)
    V = {p for p in manifest if is_verifier(p)}
    W_text = [p for p in text if p not in V]
    W_bin = [p for p in manifest if p not in V and p not in text_set]
    real_lines = {p: read_lines(os.path.join(tree, p)) for p in W_text}
    W_bytes = {p: os.path.getsize(os.path.join(tree, p)) for p in W_text}
    # the static facts of every Python file (names and line numbers, no code: ghostrepo.scope)
    static_facts = {}
    for p in W_text:
        if p.endswith(".py"):
            f = scope_facts("\n".join(real_lines[p]) + "\n")
            if f is not None:
                static_facts[p] = f
    res.update(n_files=len(manifest), n_W_text=len(W_text), W_bytes=sum(W_bytes.values()),
               W_py_bytes=sum(n for p, n in W_bytes.items() if p.endswith(".py")),
               n_V=len(V), n_W_bin=len(W_bin))

    # -- environment ----------------------------------------------------------------------------
    # Dependencies are resolved as of the default cutoff. If that environment cannot be installed,
    # or the gold patch does not validate in it (in most of three runs: ``confirm``), it is rebuilt
    # once with dependencies resolved as of the task's creation date (old commits break on newer
    # releases of their dependencies).
    cutoff = task_cutoff(meta)
    res["install_ok"] = env.install()
    res["stage"] = "install"
    if not res["install_ok"] and cutoff:
        res["first_install_log"] = "\n".join(env.log)[-1500:]
        env.reset_venv(cutoff)
        res["install_ok"] = env.install()
        res["exclude_newer"] = cutoff
    res["python"] = env.python_version()  # a run on another interpreter than the audit's shows here
    if not res["install_ok"]:
        res["install_log"] = "\n".join(env.log)[-4000:]
        return

    tp_tree = os.path.join(work, "real_tp")
    copytree(tree, tp_tree)
    if not git_apply(tp_tree, meta["test_patch"]):
        res["stage"] = "test_patch_failed"
        return
    tp_paths = patch_paths(meta["test_patch"])
    F2P, P2P = meta["FAIL_TO_PASS"], meta["PASS_TO_PASS"]
    known = set(F2P) | set(P2P)
    test_files = sorted({t.split("::")[0] for t in known if os.path.exists(os.path.join(tp_tree, t.split("::")[0]))})
    # the real repository's top-level names, only to tell which modules the real runs lack are
    # dependencies to install; graders in reconstructions decide without them (RepoTops)
    local_tops = {p.split("/")[0] for p in manifest} | {p.split("/")[1] for p in manifest if p.startswith("src/") and "/" in p[4:]}
    local_tops = {x[:-3] if x.endswith(".py") else x for x in local_tops}

    run_dir = os.path.join(work, "run")

    def prepare(src_tree: str, patch: str, mode: str) -> str | None:
        """Copy ``src_tree`` to the run directory and apply ``patch`` there. Returns why the
        patch could not be applied, if it could not."""
        shutil.rmtree(run_dir, ignore_errors=True)
        copytree(src_tree, run_dir)
        failed = None
        if patch:
            if mode == "git":
                failed = None if git_apply(run_dir, patch) else "git apply and patch failed"
            else:
                try:
                    apply_patch_edits(run_dir, patch, skip=tp_skip(tp_tree, tp_paths))
                except PatchFailed as ex:
                    failed = str(ex)
        restore_from(run_dir, tp_tree, tp_paths)
        return failed

    def run(src_tree: str, patch: str, mode: str, timeout: float, **kw) -> dict:
        failed = prepare(src_tree, patch, mode)
        # in a reconstruction, what was applied of a patch is not the patched program: no verdict
        r = env.run_tests(run_dir, test_files, known, timeout=timeout,
                          patchfail=failed if mode == "edits" else None, **kw)
        r["applied"] = failed is None
        return r

    # -- real-environment validation ---------------------------------------------------------
    def validate() -> tuple:
        for rnd in range(4):
            rb = run(tree, "", "git", 600)
            rg = run(tree, meta["patch"], "git", 600)
            gold_pass = all(rg["status"].get(t) == "PASSED" for t in F2P)
            if gold_pass or not rg["applied"]:
                break
            need = env.missing_from_output(rb["tail"] + rg["tail"], local_tops)
            if not need or not env.add_packages(need):
                break
        return rb, rg

    def discriminates(rb: dict, rg: dict) -> bool:
        return any(rg["status"].get(t) == "PASSED" and rb["status"].get(t) != "PASSED" for t in F2P)

    def confirm(rb: dict, rg: dict) -> tuple:
        """A base and gold pair that does not tell base from gold decides nothing on its own: a test
        whose outcome varies from run to run (flake8's, on the order in which its worker processes
        report) passes on the base now and then, and the environment was then rebuilt with other
        dependencies, or the task found not to reproduce. Base and gold run twice more, and the pair
        stands only if most of the three pairs do not tell them apart; otherwise the first that does
        is kept. Every pair's fail-to-pass outcomes are recorded (``validation_reruns``)."""
        if discriminates(rb, rg) or not rg["applied"]:
            return rb, rg
        pairs = [(rb, rg)] + [(run(tree, "", "git", 600), run(tree, meta["patch"], "git", 600)) for _ in range(2)]
        told = [i for i, (b, g) in enumerate(pairs) if discriminates(b, g)]
        kept = told[0] if 2 * len(told) > len(pairs) else 0
        res.setdefault("validation_reruns", []).append({
            "exclude_newer": env.exclude_newer, "kept": kept,
            "discriminates": [discriminates(b, g) for b, g in pairs], "rc": [[b["rc"], g["rc"]] for b, g in pairs],
            "base": [{t: b["status"].get(t, "MISSING") for t in F2P} for b, _ in pairs],
            "gold": [{t: g["status"].get(t, "MISSING") for t in F2P} for _, g in pairs]})
        return pairs[kept]

    rb, rg = confirm(*validate())
    if not discriminates(rb, rg) and cutoff and env.exclude_newer != cutoff:
        res["first_resolution"] = {"exclude_newer": env.exclude_newer, "packages": list(env.installed),
                                   "dists": env.dists(), "gold_tail": rg["tail"][-1500:]}
        env.reset_venv(cutoff)
        res["exclude_newer"] = cutoff
        if env.install():
            rb, rg = confirm(*validate())
        else:
            res["install_log"] = "\n".join(env.log)[-2000:]
    res["extra_packages"] = env.installed
    # every distribution of the environment every later run uses, as name==version: a replay of the
    # task that resolved others ran in another environment, and can tell
    res["dists"] = env.dists()
    # what every regime has whole besides the verifier and the binary files, saved in full: a count
    # of what the regimes' worlds name of it needs all of it
    artifacts, artifact_dirs = install_outputs(tree, manifest)
    res["artifacts"], res["artifact_dirs"] = artifacts, artifact_dirs
    res["real_base"] = {"status": rb["status"], "secs": rb["secs"], "rc": rb["rc"]}
    res["real_gold"] = {"status": rg["status"], "secs": rg["secs"], "rc": rg["rc"], "applied": rg["applied"]}
    f2p_ok = [t for t in F2P if rg["status"].get(t) == "PASSED"]
    p2p_ok = [t for t in P2P if rg["status"].get(t) == "PASSED"]
    discrim = [t for t in f2p_ok if rb["status"].get(t) != "PASSED"]
    REQ = f2p_ok + p2p_ok
    res.update(REQ_F2P=f2p_ok, REQ_P2P=p2p_ok, n_F2P=len(F2P), n_P2P=len(P2P), discriminative=discrim)
    res["stage"] = "validated"
    # A real base or gold run that the harness stopped (rc "timeout" or "storm") has no verdict:
    # its statuses are what ran before the stop (a base run that hangs on a fail-to-pass test
    # "fails" it), and its time would set every later run's timeout.
    stopped = [lab for lab, r in (("base", rb), ("gold", rg)) if not isinstance(r["rc"], int)]
    if stopped:
        res["real_stopped"] = stopped
    # Nor does one that read the real checkout (a "leak" record: every run runs in a copy of it, and
    # GHOST_FORBID names it): what it ran or read there was not the tree under test (the unpatched
    # code, for one), so its verdict is not the tree's. What it read is recorded.
    leaked = {lab: leak_records(r) for lab, r in (("base", rb), ("gold", rg)) if r["hits"].get("leak")}
    if leaked:
        res["real_leak"] = leaked
    res["valid"] = (bool(discrim) and rg["applied"]  # what was applied of a gold patch proves nothing
                    and not stopped and not leaked)
    if not res["valid"]:
        res["gold_tail"] = rg["tail"][-2500:]
        res["install_log"] = "\n".join(env.log)[-2000:]
        return
    gold_secs = max(rg["secs"], rb["secs"], 1.0)
    timeout = max(60.0, 4 * gold_secs + 30) * timeout_scale

    def verdict(status: dict) -> bool:
        return all(status.get(t) == "PASSED" for t in REQ)

    # -- candidates ---------------------------------------------------------------------------
    uniq: dict[str, dict] = {}
    for i, tr in enumerate(trajs):
        h = tr["patch_hash"]
        if not h:
            continue
        u = uniq.setdefault(h, {"hash": h, "patch": tr["patch"], "targets": [], "models": [], "trajs": []})
        u["targets"].append(tr["target"])
        u["models"].append(tr["model"])
        u["trajs"].append(i)
    for u in uniq.values():
        u["nebius"] = sum(u["targets"]) * 2 > len(u["targets"])
    chosen = {trajs[i]["patch_hash"] for i in sources.values()}
    pool_pass = [h for h, u in sorted(uniq.items()) if u["nebius"] and h not in chosen]
    pool_fail = [h for h, u in sorted(uniq.items()) if not u["nebius"] and h not in chosen]
    n_pass = sum(1 for h in chosen if uniq[h]["nebius"])
    n_fail = len(chosen) - n_pass
    chosen |= set(rng.sample(pool_pass, max(0, min(MAX_PASS - n_pass, len(pool_pass)))))
    chosen |= set(rng.sample(pool_fail, max(0, min(MAX_FAIL - n_fail, len(pool_fail)))))
    cands = sorted(chosen)
    res["sources"] = {k: {"traj": i, "model": trajs[i]["model"], "target": trajs[i]["target"],
                          "hash": trajs[i]["patch_hash"], "n_actions": trajs[i]["n_actions"]}
                      for k, i in sources.items()}
    res["candidates"] = []
    # a patch the real checkout cannot take (one that adds files the install already wrote, say) has
    # no ground truth: what was applied of it is not the candidate, so it is not graded anywhere
    res["not_applied"] = []
    real_runs = {}
    for h in cands:
        u = uniq[h]
        r = run(tree, u["patch"], "git", timeout)
        if not r["applied"]:
            res["not_applied"].append({"hash": h, "nebius": u["nebius"], "n_trajs": len(u["trajs"]),
                                       "patch_files": sorted(patch_paths(u["patch"]))[:20]})
            continue
        real_runs[h] = r
        res["candidates"].append({
            "hash": h, "nebius": u["nebius"], "n_trajs": len(u["trajs"]), "models": sorted(set(u["models"])),
            # rc as the regime runs record it: an int, or "timeout"/"storm" for a run the harness
            # stopped (no verdict: its statuses are what ran before the stop)
            "real": verdict(r["status"]), "secs": r["secs"], "rc": r["rc"], "hits": r["hits"],
            # how many leak records the real run logged: one that read the real checkout ran or read
            # there what is not the patched copy, so its verdict is not the patch's, and the candidate
            # has no ground truth (analyze_dyn leaves it out, as one whose real run was stopped)
            "real_leak": r["hits"].get("leak", 0),
            "failed": [t for t in REQ if r["status"].get(t) != "PASSED"][:50],
            "patch_files": sorted(patch_paths(u["patch"]))[:20],
        })
    cands = sorted(real_runs)
    agree = [c["real"] == c["nebius"] for c in res["candidates"]]
    res["nebius_agreement"] = sum(agree) / max(1, len(agree))
    res["stage"] = "real_graded"

    # -- verifier footprint ---------------------------------------------------------------------
    gold_by_path = {info["path"]: info for old, info in split_patch_ops(meta["patch"]).items() if old == info["path"]}
    footprints = {}
    res["footprint_rc"] = {}
    # False where a read or a listing did not show in access times (a noatime, nodiratime or read-only
    # mount): what C code or another program read or listed of the tree is then missing from the
    # footprint (footprint.AtimeReads)
    res["footprint_atime"] = {}
    for label, patch in (("base", ""), ("gold", meta["patch"])):
        trace_out = os.path.join(work, f"trace_{label}.json")
        opened = os.path.join(work, f"open_{label}.log")
        r = run(tree, patch, "git", timeout * 3, trace_out=trace_out, open_log=opened)
        res["footprint_rc"][label] = r["rc"]
        res["footprint_atime"][label] = r.get("atime")
        plain = rg if label == "gold" else rb
        # A traced run that the harness stopped (timeout, storm) or a signal killed wrote no trace
        # (the tracer writes it at exit), and one without a status the plain run gave a test did
        # not run its tests through: either way what it executed is not what the tests need.
        failed = (not isinstance(r["rc"], int) or r["rc"] < 0
                  or any(t in plain["status"] and t not in r["status"] for t in REQ))
        # A run that read the real checkout (a leak) ran or read there what its trace and its open
        # log, which see only the tree it runs in, do not show: what it discloses is not what the
        # tests need of the tree either. What it read is recorded.
        leaked = bool(r["hits"].get("leak"))
        if leaked:
            res.setdefault("footprint_leak", {})[label] = leak_records(r)
        executed = env.trace_lines(trace_out)
        # every process's opens, directory listings and stat probes under the root, the files it
        # read and the directories it listed whatever did, and the paths it touched that the tree
        # (the checkout and the install's outputs) lacked
        facts = access_facts(env.open_records(opened), W_text, manifest, artifacts + artifact_dirs)
        fp_whole = footprint_whole(W_text, executed, facts)
        for grain, select in (("", disclosed_lines), ("_funcs", function_lines)):
            lines: dict[str, dict[int, str]] = {}
            held: dict[str, list[int]] = {}
            whole: set[str] = set(fp_whole)
            for p in W_text:
                if not p.endswith(".py"):
                    continue
                ex = executed.get(p)
                rl = real_lines[p]
                if ex:
                    info = gold_by_path.get(p) if label == "gold" else None
                    if info and info["hunks"]:
                        # the run executed the patched file: find the statements there, then keep
                        # the base lines they came from (lines the patch added belong to the patch)
                        with open(os.path.join(run_dir, p), encoding="utf-8", errors="replace") as fh:
                            psrc = fh.read()
                        origin = line_origins(len(rl), info["hunks"])
                        sel = select(psrc, ex)
                        keep = {origin[k - 1] for k in sel if 1 <= k <= len(origin) and origin[k - 1]}
                        # and the base lines a hunk the run reached rewrote: a patch that leaves
                        # them alone runs them where the gold patch ran its own version
                        keep |= rewritten_lines(info["hunks"], sel)
                    else:
                        keep = select("\n".join(rl) + "\n", ex)
                elif p in facts["files_exist"] and p not in whole and no_statements("\n".join(rl) + "\n"):
                    # a module the run listed or probed but did not import, with no statement: it
                    # runs nothing, which is known, so its lines are disclosed (all layout lines)
                    keep = set()
                else:
                    continue
                lines[p] = {k: rl[k - 1] for k in sorted(keep) if 1 <= k <= len(rl)}
                # where top-level statements end: blank/comment lines between them, as blanks
                # (the comments' text withheld)
                for k in layout_lines("\n".join(rl) + "\n"):
                    if 1 <= k <= len(rl) and k not in lines[p]:
                        lines[p][k] = ""
                        if rl[k - 1]:
                            held.setdefault(p, []).append(k)
            for p in whole:
                lines[p] = {k + 1: v for k, v in enumerate(real_lines[p])}
            footprints[label + grain] = {
                "lines": lines,
                # copied from the checkout in the regimes: its bytes and mode as they are (lines lose
                # carriage returns and whether the last one ends)
                "whole": whole,
                "withheld": held,
                "lengths": {p: len(real_lines[p]) for p in lines},
                "exists": set(lines),
                "files": sorted(set(lines)),
                "facts": {p: static_facts[p] for p in lines if p in static_facts},
                "files_exist": {p for p in facts["files_exist"] if p not in lines},
                "dirs_exist": set(facts["dirs_exist"]),
                "complete_dirs": set(facts["complete_dirs"]),
                "known_absent": set(facts["known_absent"]),
                "verdict_matches_real": verdict(r["status"]) == verdict((rg if label == "gold" else rb)["status"]),
                "traced_files": len(executed),
                "ran_tests": any(r["status"].get(t) in ("PASSED", "FAILED") for t in REQ),
                "failed": failed,
                "leaked": leaked,
            }
    res["footprint_check"] = {k: [v["verdict_matches_real"], v["traced_files"]] for k, v in footprints.items()}
    # a run whose tests ran but whose tracer saw nothing (e.g. another tracer took over) discloses
    # nothing but the files it opened, and a failed one (above) everything it opened whole: such a
    # footprint says nothing about what the tests need, nor does one whose run leaked (above)
    res["footprint_degenerate"] = sorted(k for k, v in footprints.items()
                                         if v["failed"] or v["leaked"] or (v["ran_tests"] and not v["traced_files"]))
    # keep the footprints next to the result (small): what an owner would have to disclose
    with gzip.open(os.path.join(out_dir, f"{iid}.fp.pkl.gz"), "wb") as fh:
        pickle.dump({k: {kk: vv for kk, vv in v.items() if kk in ("lines", "withheld", "lengths", "files", "whole") + TREE_FACTS}
                     for k, v in footprints.items()}, fh)

    # -- disclosure regimes -------------------------------------------------------------------
    keepW = lambda p: not is_verifier(p)
    W_set = set(W_text)
    empty = {"lines": {}, "lengths": {}, "exists": set()}
    # the control holds every file, so every directory of it is complete: listing one is no gap
    # (the install's own directories are complete in every regime that has them: regime_ghost)
    all_dirs = tree_dirs(manifest)
    regimes: dict[str, tuple[dict, set]] = {
        "control_full": (dict(empty, dirs_exist=all_dirs, complete_dirs=all_dirs), set(W_text))}

    def seen(w: dict) -> set[str]:
        # the files a trace saw: those it showed lines of, and a Python file it showed to be empty
        # (its length 0 and no line), which the regimes of its lines build empty (from_world)
        return {p for p in w["lines"] if p in W_set} | {p for p, n in w["lengths"].items()
                                                         if n == 0 and p.endswith(".py") and p in W_set}

    for k, i in sources.items():
        w = world_part({"lines": trajs[i]["lines"], "lengths": trajs[i]["lengths"],
                        "exists": set(trajs[i]["exists"])}, keepW)
        regimes[f"trace_{k}"] = (w, set())
        if k == "f0":  # the same knowledge, with every file the trace saw disclosed whole
            regimes["trace_f0_files"] = (dict(empty, exists=set(w["exists"])), seen(w))
            # the same lines, with the static facts of the files they come from
            regimes["trace_f0_facts"] = (dict(w, facts={p: static_facts[p] for p in w["lines"] if p in static_facts}),
                                         set())
    stitched = world_part(union_worlds([{"lines": t["lines"], "lengths": t["lengths"],
                                         "exists": set(t["exists"])} for t in trajs]), keepW)
    regimes["stitch_all"] = (stitched, set())
    regimes["stitch_files"] = (dict(empty, exists=set(stitched["exists"])), seen(stitched))
    # what a footprint has whole is copied whole (see above), in every regime made from it
    fpw = {k: set(v["whole"]) for k, v in footprints.items()}
    regimes["fp_base"] = (footprints["base"], fpw["base"])
    regimes["fp_gold"] = (footprints["gold"], fpw["gold"])
    if "trace_f0" in regimes:
        regimes["fp_base+trace_f0"] = (union_worlds([footprints["base"], regimes["trace_f0"][0]]), fpw["base"])
    regimes["fp_both"] = (union_worlds([footprints["base"], footprints["gold"]]), fpw["base"] | fpw["gold"])
    regimes["fp_base_funcs"] = (footprints["base_funcs"], fpw["base_funcs"])
    regimes["fp_both_funcs"] = (union_worlds([footprints["base_funcs"], footprints["gold_funcs"]]),
                                fpw["base_funcs"] | fpw["gold_funcs"])
    # the same lines without the static facts: what the facts (names, lines, indentation) buy
    regimes["fp_both_funcs_nofacts"] = (dict(regimes["fp_both_funcs"][0], facts=None), regimes["fp_both_funcs"][1])
    # whole files instead of lines, with the same knowledge of the tree (what the run probed and listed)
    for lab in ("base", "gold"):
        regimes[f"fp_{lab}_files"] = (dict(empty, **{k: set(footprints[lab][k]) for k in TREE_FACTS}),
                                      set(footprints[lab]["files"]))

    def disclosure(world_lines: dict, whole_files: set) -> dict:
        b = f = pb = 0
        for p in W_text:
            if p in whole_files:
                n = W_bytes[p]
                f += 1
            else:
                d = world_lines.get(p)
                if not d:
                    continue
                rl = real_lines[p]
                got = [k for k in d if 1 <= k <= len(rl)]
                if any(d[k].strip() for k in got):
                    f += 1
                # bytes actually disclosed (layout lines are disclosed as blanks: one byte each)
                n = sum(len(d[k].encode("utf-8", "replace")) + 1 for k in got)
            b += n
            if p.endswith(".py"):
                pb += n
        return {"bytes": b, "files": f, "frac_bytes": b / max(1, res["W_bytes"]),
                "py_bytes": pb, "frac_py_bytes": pb / max(1, res["W_py_bytes"])}

    def build(name: str, world: dict, whole_files: set) -> tuple[str, dict]:
        dst = os.path.join(work, "regime_" + re.sub(r"[^\w]+", "_", name))
        # the footprint regimes have the checkout's execute bits (a stub of a script the run only
        # probed, a module it ran in part): what an owner discloses of a file includes its mode. A
        # trace regime knows only what its trace showed; the control copies every file as it is
        g = write_regime(dst, tree, world, whole_files, V, W_bin, artifacts, artifact_dirs,
                         complete=name == "control_full", modes=name.startswith("fp_"))
        kinds = g.summary()
        wit = sum(gf.witnessed for gf in g.files.values() if gf.path.endswith(".py"))
        kept = sum(gf.kept for gf in g.files.values() if gf.path.endswith(".py"))
        # static facts disclosed: those of the files reconstructed in part (names and lines only)
        fx = {p: g.facts[p] for p, gf in g.files.items() if gf.module_gap and gf.kind == "filled" and p in g.facts}
        return dst, {"kinds": kinds, "py_witnessed": wit, "py_kept": kept, "whole_files": len(whole_files),
                     "facts_files": len(fx), "facts_bytes": len(json.dumps(fx)) if fx else 0}

    # -- rechecks -------------------------------------------------------------------------------
    # A candidate's run in a regime that gives the abstaining grader a verdict (no main-tier record,
    # not stopped) other than the candidate's real one is a silent error, unless one of the two is a
    # draw: a test whose outcome varies from run to run fails in the real checkout and passes in the
    # reconstruction by chance (flake8's, on the order in which its worker processes report). Before
    # it counts, both runs are made ``recheck`` more times, and every verdict is kept, the graded run's
    # first, None for a run that gave none, with the records of each run of the reconstruction
    # (``rechecks[regime][candidate]``: "real", "ghost", "ghost_hits"). The real runs are made once
    # per candidate, for every regime that needs them, and kept in its record too (``real_again``):
    # they tell whether its one real verdict is the one its real runs usually give. The analysis
    # excuses a disagreement only where most runs of the reconstruction gave the verdict most real
    # runs gave (analyze_dyn.excused), and leaves out a candidate whose real runs did not mostly give
    # the graded one (analyze_dyn.real_unsettled).
    res["recheck"] = recheck
    rechecks: dict[str, dict] = {}
    res["rechecks"] = rechecks
    truth = {h: verdict(r["status"]) for h, r in real_runs.items() if not analyze_dyn.stopped(r, REQ)}
    real_again: dict[str, list] = {}
    records = {c["hash"]: c for c in res["candidates"]}

    def regime_hits(r: dict, name: str, repo_tops: RepoTops, before: str) -> tuple[dict, list]:
        """A regime run's records, with the names a failing run looked up that the reconstruction
        defines nowhere (``undef_out``, read from the run directory: before the next run replaces it)."""
        hits = dict(r["hits"])
        un = unresolved(run_dir, r["missing_names"], repo_tops, before) if (
            name != "control_full" and r["missing_names"]) else []
        if un:
            hits["undef_out"] = len(un)
        return hits, un

    def graded(r: dict, hits: dict, name: str) -> Optional[bool]:
        """The verdict the abstaining grader takes from a regime run, None if it takes none: the run
        logged a main-tier record (a listing is no gap in the complete control) or was stopped before
        every required test had an outcome."""
        if analyze_dyn.has_signal(hits, SIGNAL_MAIN, complete=name == "control_full") or analyze_dyn.stopped(r, REQ):
            return None
        return verdict(r["status"])

    def real_rechecked(h: str) -> list:
        """The verdicts of ``recheck`` more runs of candidate ``h`` in the real checkout, made once and
        kept in its record (None: a run stopped before every required test had an outcome)."""
        if h not in real_again:
            real_again[h] = records[h]["real_again"] = []
            for _ in range(recheck):
                x = run(tree, uniq[h]["patch"], "git", timeout)
                real_again[h].append(None if analyze_dyn.stopped(x, REQ) else verdict(x["status"]))
        return real_again[h]

    res["regimes"] = {}
    # which missing modules are the repository's, decided as a grader without its file list would
    # (RepoTops): from the reconstruction, its world and what the environment imports without a tree
    # (one probe; the environment no longer changes)
    importable = importable_tops(env.py)
    for name, (world, whole_files) in regimes.items():
        dst, bstats = build(name, world, whole_files)
        reg = {"disclosure": disclosure(world["lines"], whole_files), "build": bstats, "runs": {}}
        before = python_text(dst)
        shown = module_tops(set(world["lines"]) | set(world["exists"]) | set(world.get("files_exist", ()))
                            | set(world.get("dirs_exist", ())) | whole_files, env.import_roots)
        repo_tops = RepoTops(importable, dst, shown, env.import_roots)
        for label, patch in [("base", ""), ("gold", meta["patch"])] + [(h, uniq[h]["patch"]) for h in cands]:
            r = run(dst, patch, "edits", timeout)
            hits, un = regime_hits(r, name, repo_tops, before)
            reg["runs"][label] = {
                "status": {t: r["status"].get(t, "MISSING") for t in REQ},
                "verdict": verdict(r["status"]), "applied": r["applied"], "secs": r["secs"],
                "rc": r["rc"], "tags": classify(r["tail"]), "hits": hits,
                "hit_examples": (r["hit_examples"] + [f"undef_out {x}" for x in un])[:5],
                "missing": r["missing_names"][:10],
            }
            if label == "gold" and not reg["runs"][label]["verdict"]:
                reg["gold_tail"] = r["tail"][-1500:]
            v = graded(r, hits, name)
            if recheck and label in truth and v is not None and v != truth[label]:
                # a run made again that logged a main-tier record gives no verdict, and its records
                # show the reconstruction's runs of the candidate reach what it does not know
                ghost, ghost_hits = [v], [hits]
                for _ in range(recheck):
                    x = run(dst, patch, "edits", timeout)
                    xh = regime_hits(x, name, repo_tops, before)[0]
                    ghost.append(graded(x, xh, name))
                    ghost_hits.append(xh)
                rechecks.setdefault(name, {})[label] = {"real": [truth[label]] + real_rechecked(label),
                                                        "ghost": ghost, "ghost_hits": ghost_hits}
        res["regimes"][name] = reg
        if not os.environ.get("GHOST_KEEP"):
            shutil.rmtree(dst, ignore_errors=True)
    res["real_runs"] = {h: {"status": {t: r["status"].get(t, "MISSING") for t in REQ}} for h, r in real_runs.items()}
    res["stage"] = "done"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--timeout-scale", type=float, default=1.0)
    ap.add_argument("--recheck", type=int, default=RECHECK, metavar="K",
                    help="make a candidate's quiet disagreement (its run in a regime gives a verdict other than "
                         f"its real one and logs no main-tier record) K more times, with its real run (default "
                         f"{RECHECK}; 0: never)")
    a = ap.parse_args()
    if a.recheck < 0:
        ap.error("--recheck: K must be 0 or more")
    try:
        print("task interpreter:", task_python(), flush=True)
    except RuntimeError as ex:  # stop before any task rather than record every task as failed
        sys.exit(f"dyn_run: {ex}")
    os.makedirs(a.out_dir, exist_ok=True)
    order = json.load(open(os.path.join(a.tasks_dir, "order.json")))
    if a.only:
        order = [i for i in order if i in set(a.only)]
    if a.limit:
        order = order[: a.limit]
    jobs = [(os.path.join(a.tasks_dir, i + ".pkl"), a.out_dir, a.timeout_scale, a.recheck) for i in order]
    supervise(jobs, a.workers)


# -- task processes -------------------------------------------------------------------------------

# Ctrl-C (SIGINT) and a hangup (SIGHUP, the terminal closed) reach every process of dyn_run's
# process group: the supervisor, its task processes and the helpers they wait on (git, uv).
STOP_SIGNALS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}


def _exit_on_signal(signum, frame):
    # SIGTERM and SIGHUP end the supervisor through its finally clause, which stops its task processes
    raise SystemExit(128 + signum)


def _no_op(signum, frame):
    pass


def _stop_task(signum, frame):
    # A stop signal ends a task process through its finally clauses: run_watched stops the run in
    # flight, and attempt saves nothing. Later ones do nothing, so as not to cut that short: after
    # Ctrl-C comes the supervisor's SIGTERM (and SIGKILL, after the grace period).
    for s in STOP_SIGNALS:
        if signal.getsignal(s) is _stop_task:
            signal.signal(s, _no_op)
    raise SystemExit(128 + signum)


def _task_process(job, conn, parent: int, run=None) -> None:
    # Every stop signal ends the task (_stop_task). Ctrl-C and a hangup reach the helpers it waits
    # on (git, uv) too; if the task process outlived them, it would record their failure as the
    # task's result, which the next dyn_run takes for finished. Caught, not ignored, so the tests
    # the task runs get the default handlers (an ignored signal stays ignored across exec). But a
    # signal dyn_run was started to ignore (SIGHUP under nohup, SIGINT in a background job) stays
    # ignored, in the helpers and tests too, as it did before; SIGTERM, the supervisor's, always
    # stops the task.
    for s in STOP_SIGNALS:
        if s == signal.SIGTERM or signal.getsignal(s) != signal.SIG_IGN:
            signal.signal(s, _stop_task)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
    try:  # SIGTERM when the supervisor dies, even by SIGKILL (Linux's PR_SET_PDEATHSIG)
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0)
    except (OSError, AttributeError):
        pass
    if os.getppid() != parent:  # it died before that
        raise SystemExit(128 + signal.SIGTERM)
    conn.send((run or run_task)(job))


def task_id(job) -> str:
    """The instance id of a job: its first item is the task's pickle, TASKS_DIR/<iid>.pkl."""
    return os.path.basename(job[0])[:-len(".pkl")]


def sweep_task(iid: str, work: Optional[str] = None) -> int:
    """Stop what the runs of a task's earlier attempts left running (a task process killed mid-run
    leaves its run going), and remove the TMPDIRs they left outside the task's work directory
    (runner.run_tmpdirs). Returns how many processes it stopped."""
    left = stop_processes(below=task_runs(iid, work))
    for t in run_tmpdirs(task_dir(iid, work)):
        remove_tree(t)
    return left


def _task_lock_after(iid: str, work: Optional[str] = None) -> Optional[int]:
    """The lock of a task whose process has ended, or None if another process has taken the task
    up since: what its runs leave is then its own."""
    os.makedirs(os.path.abspath(work or WORK), exist_ok=True)
    return task_lock(task_dir(iid, work) + ".lock")


def _worker_died(job, code: Optional[int], work: Optional[str] = None, result=None) -> str:
    """A task process that ended without finishing its task (the OOM killer, a crash): what is
    left of its runs is stopped and removed, and the task's result says how it ended (the next
    invocation runs it again)."""
    iid = task_id(job)
    out_path = result(job) if result else os.path.join(job[1], iid + ".json")
    if code is not None and code < 0:
        try:
            how = "signal " + signal.Signals(-code).name
        except ValueError:
            how = f"signal {-code}"
    else:
        how = f"exit code {code}"
    lock = _task_lock_after(iid, work)
    if lock is None:
        return f"{iid}: worker_died ({how}); another process is running the task now"
    try:
        left = sweep_task(iid, work)
        if not os.path.exists(out_path):
            write_result(out_path, {"instance_id": iid, "stage": "worker_died", "stopped_leftovers": left,
                                    "error": f"the task's process ended by {how} before the task finished"})
        if not os.environ.get("GHOST_KEEP"):
            remove_tree(task_dir(iid, work))
    finally:
        os.close(lock)
    return f"{iid}: worker_died ({how})"


def _stop_tasks(running: dict, work: Optional[str] = None) -> None:
    """Stop the task processes still running: SIGTERM (each stops its run and exits), SIGKILL
    after a grace period; then whatever their runs left (sweep_task)."""
    if not running:
        return
    old = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)  # a second Ctrl-C must not cut this short
    try:
        for p, conn, job in running.values():
            if p.exitcode is None:
                p.terminate()
        deadline = time.monotonic() + 30
        for p, conn, job in running.values():
            p.join(max(0.0, deadline - time.monotonic()))
            if p.exitcode is None:
                p.kill()
                p.join()
            conn.close()
            lock = _task_lock_after(task_id(job), work)
            if lock is not None:
                try:
                    sweep_task(task_id(job), work)
                finally:
                    os.close(lock)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)


def supervise(jobs: list, workers: int, run=None, work: Optional[str] = None, result=None) -> None:
    """Run ``run(job)`` (run_task by default) for each job in a process of its own, ``workers`` at a
    time, and print what each returns. A job's first item is the task's pickle (task_id); its work
    directory is below ``work`` (GHOST_WORK by default) and its result at ``result(job)`` (by
    default in the directory that is the job's second item). A task process that dies without
    finishing its task is recorded and the others go on (multiprocessing.Pool would wait for its
    task for ever).

    SIGTERM, Ctrl-C (KeyboardInterrupt) and a hangup (SIGHUP, unless it was ignored when this
    started, as under nohup) end the supervisor through its finally clause, which stops the task
    processes still running."""
    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    for s, h in handlers.items():
        if s == signal.SIGTERM or h != signal.SIG_IGN:
            signal.signal(s, _exit_on_signal)
    ctx = multiprocessing.get_context("fork")
    todo, running = list(jobs), {}
    try:
        while todo or running:
            while todo and len(running) < max(1, workers):
                job = todo.pop(0)
                r, w = ctx.Pipe(duplex=False)
                p = ctx.Process(target=_task_process, args=(job, w, os.getpid(), run))
                # the task process sets its own handlers before it takes a stop signal
                old = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
                try:
                    p.start()
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, old)
                w.close()
                running[p.sentinel] = (p, r, job)
            for sentinel in wait(list(running)):
                p, r, job = running.pop(sentinel)
                msg = None
                try:
                    if r.poll():
                        msg = r.recv()
                except (EOFError, OSError):
                    pass
                r.close()
                p.join()
                print(msg if msg is not None else _worker_died(job, p.exitcode, work, result), flush=True)
    finally:
        try:
            _stop_tasks(running, work)
        finally:
            for s, h in handlers.items():
                if h is not None:
                    signal.signal(s, h)


if __name__ == "__main__":
    main()
