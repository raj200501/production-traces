"""Reward-fidelity audit: grade real candidate patches in the real repository and in
reconstructions of it built from what traces witnessed or what a verifier executed.

Per task:
  1. check out the base commit, install dependencies into a venv, uninstall the project;
  2. validate the real environment: the gold patch passes the FAIL_TO_PASS tests, the base fails
     them, and candidate verdicts are compared with the recorded nebius outcomes;
  3. record the verifier footprint (lines executed + files opened) of the base and gold runs;
  4. build one environment per disclosure regime and grade base, gold and every candidate in it.

The verifier (test files, conftest, pytest configuration), the binary files and what the install
wrote into the checkout are given in full in every regime; the regimes differ only in how much of
the rest of the repository (the *world*) they contain.

Usage: python scripts/dyn_run.py TASKS_DIR OUT_DIR [--only IID ...] [--workers N] [--limit N]
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import pickle
import random
import re
import shutil
import tempfile
import sys
import time
import traceback
from multiprocessing import Pool
from typing import Iterable

from common import REPOS

from ghostrepo.footprint import access_facts, disclosed_lines, function_lines, layout_lines
from ghostrepo.ghost import (GhostRepo, PatchFailed, apply_patch_edits, line_origins, rewritten_lines,
                             split_patch_ops, through_file, write_unknown_inits)
from ghostrepo.gitrepo import is_text_path, split_lines
from ghostrepo.runner import (RepoTops, TaskEnv, copytree, importable_tops, module_tops, python_text, sh, task_python,
                              unresolved)
from ghostrepo.scope import scope_facts

WORK = os.environ.get("GHOST_WORK", os.path.join(tempfile.gettempdir(), "ghostrepo-dyn"))
TEST_RE = re.compile(r"(^|/)(tests?|testing)(/|$)")
HARNESS = {"pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", "conftest.py"}
MAX_PASS = 6
MAX_FAIL = 6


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
TREE_FACTS = ("files_exist", "dirs_exist", "complete_dirs")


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


def ghost_from_world(world: dict) -> GhostRepo:
    return GhostRepo.from_world(world["lines"], world["lengths"], set(world["exists"]),
                                files_exist=world.get("files_exist", ()), dirs_exist=world.get("dirs_exist", ()),
                                complete_dirs=world.get("complete_dirs", ()), facts=world.get("facts"),
                                withheld=world.get("withheld"))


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
    after. A path through a whole file goes too: written first, it would make the file a directory
    and the copy would land inside it. So does a file where a whole file's directory is (a dotted
    name known only to exist, ``changelog.d``): the copy could not make the directory.

    Nor anything at, through or in the install's ``outputs`` and ``output_dirs``
    (``install_outputs``), which the build also copies first: a trace saw the outputs of its own
    install (a version file, egg-info), not the real ones, and no manifest may take one for the
    reconstruction's. The directories only they populate are given whole, so they are complete;
    the reconstruction makes the empty ones (``dirs``), but not below a path the world knows only
    by name (a submodule's directory in a directory a trace saw only in a listing). There it would
    make that path exist, which the hooks take for one copied whole, so a probe of what the
    reconstruction lacks below it would no longer be a gap."""
    g = ghost_from_world(world)
    whole_dirs = tree_dirs(whole_files)
    outputs, output_dirs = set(outputs), set(output_dirs)

    def given(p: str) -> bool:
        d = p
        while d and d not in output_dirs:
            d = os.path.dirname(d)
        return bool(d) or p in outputs or through_file(p, outputs)

    def below_unmade(p: str) -> bool:
        d = os.path.dirname(p)
        while d and d not in g.unmade:
            d = os.path.dirname(d)
        return bool(d)

    for p in list(g.files):
        # binary files are copied in whole; a trace that printed one saw no lines of it
        if (is_verifier(p) or os.path.isabs(p) or p.startswith("..") or p in whole_files or p in binary
                or p in whole_dirs or through_file(p, whole_files) or given(p)):
            del g.files[p]
    g.unmade = {p for p in g.unmade if not given(p)}
    filled = tree_dirs(outputs)  # made by the copies of the outputs anyway
    shown = {d for d in output_dirs if d in filled or not below_unmade(d)}
    g.dirs = {d for d in g.dirs if not given(d)} | shown
    g.complete_dirs |= shown
    return g


def write_regime(dst: str, tree: str, world: dict, whole_files: set, verifier: Iterable[str],
                 binary: Iterable[str], outputs: Iterable[str] = (), output_dirs: Iterable[str] = (),
                 complete: bool = False, absent: Iterable[str] = ()) -> GhostRepo:
    """Build a regime in ``dst`` from the real checkout ``tree`` and return its reconstruction:
    first what every regime has whole, the ``verifier`` and ``binary`` files and what the install
    wrote (``outputs``, a link as a link, and ``output_dirs``: ``install_outputs``), then the
    reconstruction of ``world`` (``regime_ghost``), then ``whole_files``. Unless the regime is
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
        if os.path.lexists(s) and not os.path.isdir(s):
            copy(p)
    for p in outputs:
        copy(p)
    g = regime_ghost(world, whole_files, set(binary), outputs, output_dirs)
    g.write(dst)  # with the install's directories regime_ghost keeps
    for p in whole_files:
        copy(p)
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


def run_task(args) -> str:
    task_file, out_dir, timeout_scale = args
    with open(task_file, "rb") as fh:
        d = pickle.load(fh)
    meta, trajs = d["meta"], d["trajs"]
    iid = meta["instance_id"]
    out_path = os.path.join(out_dir, iid + ".json")
    if os.path.exists(out_path):
        return f"{iid}: cached"
    t_start = time.time()
    res: dict = {"instance_id": iid, "repo": meta["repo"], "stage": "start"}
    work = os.path.join(WORK, iid)
    shutil.rmtree(work, ignore_errors=True)
    try:
        _run(meta, trajs, work, res, timeout_scale, out_dir)
    except Exception:
        res["error"] = traceback.format_exc()[-3000:]
    res["secs"] = round(time.time() - t_start, 1)
    with open(out_path + ".tmp", "w") as fh:
        json.dump(res, fh)
    os.replace(out_path + ".tmp", out_path)
    if not os.environ.get("GHOST_KEEP"):
        shutil.rmtree(work, ignore_errors=True)
    return f"{iid}: {res['stage']} {res.get('valid')} {res['secs']}s"


def _run(meta: dict, trajs: list[dict], work: str, res: dict, timeout_scale: float = 1.0,
         out_dir: str = ".") -> None:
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
    # or the gold patch does not validate in it, it is rebuilt once with dependencies resolved as of
    # the task's creation date (old commits break on newer releases of their dependencies).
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
                    apply_patch_edits(run_dir, patch, skip=frozenset(tp_paths))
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

    rb, rg = validate()
    if not discriminates(rb, rg) and cutoff and env.exclude_newer != cutoff:
        res["first_resolution"] = {"exclude_newer": env.exclude_newer, "packages": list(env.installed),
                                   "gold_tail": rg["tail"][-1500:]}
        env.reset_venv(cutoff)
        res["exclude_newer"] = cutoff
        if env.install():
            rb, rg = validate()
        else:
            res["install_log"] = "\n".join(env.log)[-2000:]
    res["extra_packages"] = env.installed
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
    res["valid"] = bool(discrim) and rg["applied"]  # what was applied of a gold patch proves nothing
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
            "real": verdict(r["status"]), "secs": r["secs"], "hits": r["hits"],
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
    for label, patch in (("base", ""), ("gold", meta["patch"])):
        trace_out = os.path.join(work, f"trace_{label}.json")
        opened = os.path.join(work, f"open_{label}.log")
        r = run(tree, patch, "git", timeout * 3, trace_out=trace_out, open_log=opened)
        executed = env.trace_lines(trace_out)
        # every process's opens, directory listings and stat probes under the root
        facts = access_facts(env.open_records(opened), W_text, manifest)
        opened_files = facts["opened"]
        for grain, select in (("", disclosed_lines), ("_funcs", function_lines)):
            lines: dict[str, dict[int, str]] = {}
            held: dict[str, list[int]] = {}
            whole: set[str] = set()
            for p in W_text:
                if not p.endswith(".py"):
                    if p in opened_files:
                        whole.add(p)
                    continue
                ex = executed.get(p)
                if ex:
                    rl = real_lines[p]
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
                    lines[p] = {k: rl[k - 1] for k in sorted(keep) if 1 <= k <= len(rl)}
                    # where top-level statements end: blank/comment lines between them, as blanks
                    # (the comments' text withheld)
                    for k in layout_lines("\n".join(rl) + "\n"):
                        if 1 <= k <= len(rl) and k not in lines[p]:
                            lines[p][k] = ""
                            if rl[k - 1]:
                                held.setdefault(p, []).append(k)
                elif p in executed or p in opened_files:
                    whole.add(p)  # imported but nothing executable ran (e.g. an empty __init__.py)
            for p in whole:
                lines[p] = {k + 1: v for k, v in enumerate(real_lines[p])}
            footprints[label + grain] = {
                "lines": lines,
                "withheld": held,
                "lengths": {p: len(real_lines[p]) for p in lines},
                "exists": set(lines),
                "files": sorted(set(lines)),
                "facts": {p: static_facts[p] for p in lines if p in static_facts},
                "files_exist": {p for p in facts["files_exist"] if p not in lines},
                "dirs_exist": set(facts["dirs_exist"]),
                "complete_dirs": set(facts["complete_dirs"]),
                "verdict_matches_real": verdict(r["status"]) == verdict((rg if label == "gold" else rb)["status"]),
                "traced_files": len(executed),
                "ran_tests": any(r["status"].get(t) in ("PASSED", "FAILED") for t in REQ),
            }
    res["footprint_check"] = {k: [v["verdict_matches_real"], v["traced_files"]] for k, v in footprints.items()}
    # a run whose tests ran but whose tracer saw nothing (e.g. another tracer took over) discloses
    # nothing but the files it opened: such a footprint says nothing about what the tests need
    res["footprint_degenerate"] = sorted(k for k, v in footprints.items() if v["ran_tests"] and not v["traced_files"])
    # keep the footprints next to the result (small): what an owner would have to disclose
    with gzip.open(os.path.join(out_dir, f"{iid}.fp.pkl.gz"), "wb") as fh:
        pickle.dump({k: {kk: vv for kk, vv in v.items() if kk in ("lines", "withheld", "lengths", "files") + TREE_FACTS}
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
    for k, i in sources.items():
        w = world_part({"lines": trajs[i]["lines"], "lengths": trajs[i]["lengths"],
                        "exists": set(trajs[i]["exists"])}, keepW)
        regimes[f"trace_{k}"] = (w, set())
        if k == "f0":  # the same knowledge, with every file the trace saw disclosed whole
            regimes["trace_f0_files"] = (dict(empty, exists=set(w["exists"])),
                                         {p for p in w["lines"] if p in W_set})
            # the same lines, with the static facts of the files they come from
            regimes["trace_f0_facts"] = (dict(w, facts={p: static_facts[p] for p in w["lines"] if p in static_facts}),
                                         set())
    stitched = world_part(union_worlds([{"lines": t["lines"], "lengths": t["lengths"],
                                         "exists": set(t["exists"])} for t in trajs]), keepW)
    regimes["stitch_all"] = (stitched, set())
    regimes["stitch_files"] = (dict(empty, exists=set(stitched["exists"])),
                               {p for p in stitched["lines"] if p in W_set})
    regimes["fp_base"] = (footprints["base"], set())
    regimes["fp_gold"] = (footprints["gold"], set())
    if "trace_f0" in regimes:
        regimes["fp_base+trace_f0"] = (union_worlds([footprints["base"], regimes["trace_f0"][0]]), set())
    regimes["fp_both"] = (union_worlds([footprints["base"], footprints["gold"]]), set())
    regimes["fp_base_funcs"] = (footprints["base_funcs"], set())
    regimes["fp_both_funcs"] = (union_worlds([footprints["base_funcs"], footprints["gold_funcs"]]), set())
    # the same lines without the static facts: what the facts (names, lines, indentation) buy
    regimes["fp_both_funcs_nofacts"] = (dict(regimes["fp_both_funcs"][0], facts=None), set())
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
        g = write_regime(dst, tree, world, whole_files, V, W_bin, artifacts, artifact_dirs,
                         complete=name == "control_full")
        kinds = g.summary()
        wit = sum(gf.witnessed for gf in g.files.values() if gf.path.endswith(".py"))
        kept = sum(gf.kept for gf in g.files.values() if gf.path.endswith(".py"))
        # static facts disclosed: those of the files reconstructed in part (names and lines only)
        fx = {p: g.facts[p] for p, gf in g.files.items() if gf.module_gap and gf.kind == "filled" and p in g.facts}
        return dst, {"kinds": kinds, "py_witnessed": wit, "py_kept": kept, "whole_files": len(whole_files),
                     "facts_files": len(fx), "facts_bytes": len(json.dumps(fx)) if fx else 0}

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
            hits = dict(r["hits"])
            un = unresolved(run_dir, r["missing_names"], repo_tops, before) if (
                name != "control_full" and r["missing_names"]) else []
            if un:
                hits["undef_out"] = len(un)
            reg["runs"][label] = {
                "status": {t: r["status"].get(t, "MISSING") for t in REQ},
                "verdict": verdict(r["status"]), "applied": r["applied"], "secs": r["secs"],
                "rc": r["rc"], "tags": classify(r["tail"]), "hits": hits,
                "hit_examples": (r["hit_examples"] + [f"undef_out {x}" for x in un])[:5],
                "missing": r["missing_names"][:10],
            }
            if label == "gold" and not reg["runs"][label]["verdict"]:
                reg["gold_tail"] = r["tail"][-1500:]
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
    a = ap.parse_args()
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
    jobs = [(os.path.join(a.tasks_dir, i + ".pkl"), a.out_dir, a.timeout_scale) for i in order]
    if a.workers <= 1:
        for j in jobs:
            print(run_task(j), flush=True)
        return
    with Pool(a.workers, maxtasksperchild=1) as pool:
        for msg in pool.imap_unordered(run_task, jobs):
            print(msg, flush=True)


if __name__ == "__main__":
    main()
