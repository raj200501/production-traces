"""Command line: rebuild a repository from what traces witnessed, measure what tests execute, and
grade patches with a grader that abstains when the reconstruction is at fault.

    python -m ghostrepo world TRAJ.json [TRAJ.json ...] [--root /repo] -o WORLD.json
    python -m ghostrepo build WORLD.json OUT_DIR [--verifier-from REPO_DIR]
    python -m ghostrepo footprint REPO_DIR -o WORLD.json [--grain line|function|file]
                                  [--python PY] -- PYTEST_ARGS...
    python -m ghostrepo grade GHOST_DIR --patch P.diff [--python PY] -- PYTEST_ARGS...

A *world* is JSON: {"lines": {path: {lineno: text}}, "lengths": {path: n}, "exists": [path]}.
``world`` reads SWE-agent trajectories (lists of {"role", "text"} messages); several are stitched
into one world. ``footprint`` runs the tests of a real checkout under a line tracer and writes the
world a repository owner would disclose for the tests to run as they do there. ``build`` writes a
loud reconstruction: every unknown line raises when executed, unknown modules raise on import,
and lookups of names a partial module may lack are logged. ``grade`` applies a patch to what the
reconstruction knows, runs the tests, and answers pass, fail, or abstain (the run failed after
touching something the reconstruction does not know).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Optional

from .footprint import access_facts, disclosed_lines, function_lines, layout_lines
from .ghost import SITECUSTOMIZE, GhostRepo, apply_patch_edits, write_unknown_inits
from .runner import SIGNAL_MAIN, SITE_EXTRA, TaskEnv, missing_names, python_text, unresolved

VERIFIER_DIRS = ("tests", "test", "testing")
VERIFIER_FILES = ("conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml")


def is_verifier(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return (any(p in VERIFIER_DIRS for p in parts[:-1]) or name in VERIFIER_FILES
            or (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py"))


def _world_json(lines: dict, lengths: dict, exists) -> dict:
    return {"lines": {p: {str(k): v for k, v in sorted(d.items())} for p, d in sorted(lines.items())},
            "lengths": dict(sorted(lengths.items())), "exists": sorted(exists)}


def _ensure_parent(path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)


def load_world_extra(path: str) -> dict:
    """The optional existence facts of a world file (``files_exist``, ``dirs_exist``,
    ``complete_dirs``; see ``footprint.access_facts``)."""
    with open(path) as fh:
        w = json.load(fh)
    return {k: set(w.get(k, [])) for k in ("files_exist", "dirs_exist", "complete_dirs")}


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
    g = GhostRepo.from_world({p: d for p, d in lines.items() if not is_verifier(p)}, lengths,
                             {p for p in exists if not is_verifier(p)},
                             files_exist={p for p in extra["files_exist"] if not is_verifier(p)},
                             dirs_exist=extra["dirs_exist"], complete_dirs=extra["complete_dirs"])
    g.write(a.out_dir)
    write_unknown_inits(a.out_dir)
    write_site(a.out_dir)
    print(json.dumps({"files": g.summary(), "py_witnessed": sum(f.witnessed for f in g.files.values()),
                      "py_kept": sum(f.kept for f in g.files.values() if f.path.endswith(".py"))}))
    return 0


# -- running tests ----------------------------------------------------------------------------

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
        return -9, out + "\nTIMEOUT"
    finally:
        shutil.rmtree(os.path.dirname(site), ignore_errors=True)


def summarize(out: str) -> dict:
    res = {"passed": [], "failed": [], "errors": []}
    for ln in out.splitlines():
        for key, tag in (("passed", "PASSED "), ("failed", "FAILED "), ("errors", "ERROR ")):
            if ln.startswith(tag):
                res[key].append(ln[len(tag):].split(" - ")[0].strip())
    return res


# -- footprint --------------------------------------------------------------------------------

def cmd_footprint(a: argparse.Namespace) -> int:
    repo = os.path.abspath(a.repo)
    tmp = tempfile.mkdtemp(prefix="ghost_fp_")
    trace_out, open_log = os.path.join(tmp, "trace.json"), os.path.join(tmp, "open.log")
    rc, out = run_pytest(repo, a.python, a.pytest_args, a.timeout,
                         {"GHOST_TRACE_OUT": trace_out, "GHOST_OPEN_LOG": open_log})
    executed = TaskEnv.trace_lines(trace_out)
    records = TaskEnv.open_records(open_log)
    shutil.rmtree(tmp, ignore_errors=True)
    all_paths: set[str] = set()
    for dp, dns, fns in os.walk(repo):
        dns[:] = [x for x in dns if x not in (".git", "__pycache__", ".ghost_site", ".venv", "venv")]
        all_paths |= {os.path.relpath(os.path.join(dp, fn), repo).replace(os.sep, "/") for fn in fns}
    facts = access_facts(records, {p for p in all_paths if not is_verifier(p)}, all_paths)
    opened = facts["opened"]
    select = {"line": disclosed_lines, "function": function_lines}.get(a.grain)
    lines: dict[str, dict[int, str]] = {}
    lengths: dict[str, int] = {}
    total_bytes = disclosed = 0
    for dp, dns, fns in os.walk(repo):
        dns[:] = [x for x in dns if x not in (".git", "__pycache__", ".ghost_site", ".venv", "venv")]
        for fn in fns:
            rel = os.path.relpath(os.path.join(dp, fn), repo).replace(os.sep, "/")
            if is_verifier(rel):
                continue
            try:
                with open(os.path.join(dp, fn), encoding="utf-8") as fh:
                    src = fh.read()
            except (UnicodeDecodeError, OSError):
                continue
            rl = src.split("\n")
            if rl and rl[-1] == "":
                rl = rl[:-1]
            total_bytes += len(src.encode())
            ex = executed.get(rel)
            if rel.endswith(".py") and ex and select is not None:
                keep = {k: rl[k - 1] for k in select(src, ex) if 1 <= k <= len(rl)}
                for k in layout_lines(src):
                    if 1 <= k <= len(rl) and k not in keep:
                        keep[k] = ""
            elif ex or rel in opened or (rel in executed):
                keep = {k + 1: v for k, v in enumerate(rl)}
            else:
                continue
            lines[rel], lengths[rel] = keep, len(rl)
            disclosed += sum(len(v.encode()) + 1 for v in keep.values())
    world = _world_json(lines, lengths, set(lines))
    world.update({k: sorted(facts[k]) for k in ("files_exist", "dirs_exist", "complete_dirs")})
    _ensure_parent(a.output)
    with open(a.output, "w") as fh:
        json.dump(world, fh)
    res = summarize(out)
    print(json.dumps({"tests_passed": len(res["passed"]), "tests_failed": len(res["failed"]) + len(res["errors"]),
                      "files": len(lines), "disclosed_bytes": disclosed, "repo_bytes": total_bytes,
                      "disclosed_frac": round(disclosed / max(1, total_bytes), 4)}))
    return 0 if rc in (0, 1) else rc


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
        with open(a.patch) as fh:
            patch = fh.read()
        apply_patch_edits(tree, patch)
    hit_log = os.path.join(tmp, "hits.log")
    rc, out = run_pytest(tree, a.python, a.pytest_args, a.timeout, {"GHOST_HIT_LOG": hit_log})
    hits: dict[str, int] = {}
    examples = []
    hit_lines = open(hit_log, errors="replace").read().splitlines() if os.path.exists(hit_log) else []
    for ln in hit_lines:
        kind = ln.split(" ", 1)[0]
        hits[kind] = hits.get(kind, 0) + 1
        if len(examples) < 5:
            examples.append(ln.strip()[:200])
    tops = {p.split(os.sep)[0].removesuffix(".py") for p in os.listdir(tree)}
    un = unresolved(tree, missing_names(out), tops, before)
    if un:
        hits["undef_out"] = len(un)
        examples += [f"undef_out {x}" for x in un[:3]]
    # what the reconstruction would need for a verdict, in base line numbers (the patch may have
    # moved lines of the copy the tests ran in): the requests ghostrepo.ask answers
    from .ask import map_hits, requests_from_run

    needs = sorted({_need(r) for r in requests_from_run(map_hits(hit_lines, tree, a.ghost_dir, patch), un,
                                                           a.ghost_dir)})
    res = summarize(out)
    shutil.rmtree(tmp, ignore_errors=True)
    failed = bool(res["failed"] or res["errors"]) or rc not in (0, 5)
    # abstain whenever the run reached what the reconstruction does not know, whatever the
    # outcome: a run that swallowed a stub's ImportError can pass where the real one fails
    signal = any(hits.get(k) for k in SIGNAL_MAIN)
    verdict = "abstain" if signal else ("pass" if not failed else "fail")
    print(json.dumps({"verdict": verdict, "passed": len(res["passed"]), "failed": res["failed"][:20],
                      "errors": res["errors"][:20], "needs": needs[:20], "hits": hits,
                      "hit_examples": examples}, indent=1))
    return {"pass": 0, "fail": 1, "abstain": 3}[verdict]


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
    a = ap.parse_args(argv)
    a.pytest_args = rest
    return {"world": cmd_world, "build": cmd_build, "footprint": cmd_footprint, "grade": cmd_grade}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
