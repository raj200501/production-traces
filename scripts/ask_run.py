"""Disclosure on demand: grade candidates in a reconstruction, and answer every abstention with
exactly the code it names, until every candidate has a verdict (see ghostrepo/ask.py).

For each task the reward-fidelity audit finished (AUDIT_OUT/<iid>.json gives the required tests,
the candidates and the dependency cutoff), this rebuilds the task's environment, grades base, gold
and every candidate in the real checkout (the ground truth), and then, from each starting world,
runs rounds: build the reconstruction; grade every candidate that has no verdict yet; a run that
logged no main signal gives its verdict, which is final; the signals of the runs that abstained
become requests, the oracle answers them from the real checkout, and the next round starts with
the answers added. It stops when every candidate has a verdict, when a round discloses nothing new,
or after MAX_ROUNDS.

Starting worlds: ``empty`` (only the verifier, which every regime has whole), ``trace_f0`` (the
lines one failed trace witnessed) and ``stitch_all`` (all traces of the task). The difference
between them is what the traces are worth to an environment builder: code nobody has to ask for.

Usage: python scripts/ask_run.py TASKS_DIR AUDIT_OUT ASK_OUT [--only IID ...] [--workers N] [--shuffle SEED]
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import random
import re
import shutil
import sys
import time
import traceback
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPOS  # noqa: E402
from dyn_run import (ghost_from_world, git_apply, is_text_file, is_verifier, patch_paths,  # noqa: E402
                     pick_sources, read_lines, restore_from, union_worlds, world_part)

from ghostrepo.ask import Oracle, map_hits, requests_from_run  # noqa: E402
from ghostrepo.ghost import GhostRepo, apply_patch_edits, write_unknown_inits  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, TaskEnv, copytree, python_text, unresolved  # noqa: E402
from ghostrepo.scope import scope_facts  # noqa: E402

WORK = os.environ.get("GHOST_ASK_WORK", "/tmp/claude-0/s/682167816027/scratchpad/ask/work")
MAX_ROUNDS = int(os.environ.get("GHOST_ASK_ROUNDS", "12"))
DEBUG = bool(os.environ.get("GHOST_ASK_DEBUG"))
STARTS = ("empty", "trace_f0", "stitch_all")


def ask_task(args) -> str:
    task_file, audit_dir, out_dir, timeout_scale = args
    with open(task_file, "rb") as fh:
        d = pickle.load(fh)
    meta, trajs = d["meta"], d["trajs"]
    iid = meta["instance_id"]
    out_path = os.path.join(out_dir, iid + ".json")
    if os.path.exists(out_path):
        return f"{iid}: cached"
    res: dict = {"instance_id": iid, "repo": meta["repo"]}
    t0 = time.time()
    audit_path = os.path.join(audit_dir, iid + ".json")
    audit = json.load(open(audit_path)) if os.path.exists(audit_path) else {}
    if audit.get("stage") != "done":
        res["skipped"] = audit.get("stage", "no audit")
    else:
        work = os.path.join(WORK, iid)
        shutil.rmtree(work, ignore_errors=True)
        try:
            _ask(meta, trajs, audit, work, res, timeout_scale)
        except Exception:
            res["error"] = traceback.format_exc()[-3000:]
        if not os.environ.get("GHOST_KEEP"):
            shutil.rmtree(work, ignore_errors=True)
    res["secs"] = round(time.time() - t0, 1)
    with open(out_path + ".tmp", "w") as fh:
        json.dump(res, fh)
    os.replace(out_path + ".tmp", out_path)
    summ = {k: (v.get("coverage"), v.get("silent"), v.get("rounds")) for k, v in res.get("starts", {}).items()}
    return f"{iid}: {res.get('skipped') or ('error' if 'error' in res else 'done')} {summ} {res['secs']}s"


def _ask(meta: dict, trajs: list[dict], audit: dict, work: str, res: dict, timeout_scale: float) -> None:
    iid = meta["instance_id"]
    repo_git = os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git")
    env = TaskEnv(work, repo_git, meta["base_commit"])
    manifest = env.checkout()
    tree = env.tree
    text = [p for p in manifest if is_text_file(os.path.join(tree, p))]
    text_set = set(text)
    V = {p for p in manifest if is_verifier(p)}
    W_text = [p for p in text if p not in V]
    W_bin = [p for p in manifest if p not in V and p not in text_set]
    W_bin_set = set(W_bin)
    real_lines = {p: read_lines(os.path.join(tree, p)) for p in W_text}
    W_bytes = sum(os.path.getsize(os.path.join(tree, p)) for p in W_text)

    # -- the audit's environment -------------------------------------------------------------
    if audit.get("exclude_newer"):
        env.exclude_newer = audit["exclude_newer"]
    if not env.install():
        res["error"] = "install failed: " + "\n".join(env.log)[-1500:]
        return
    if audit.get("extra_packages"):
        env.add_packages(audit["extra_packages"])
    manifest_set = set(manifest)
    artifacts = []
    for dp, dns, fns in os.walk(tree):
        dns[:] = [x for x in dns if x not in (".git", "__pycache__")]
        for fn in fns:
            rp = os.path.relpath(os.path.join(dp, fn), tree)
            if rp not in manifest_set:
                artifacts.append(rp)
    tp_tree = os.path.join(work, "real_tp")
    copytree(tree, tp_tree)
    if not git_apply(tp_tree, meta["test_patch"]):
        res["error"] = "test patch"
        return
    tp_paths = patch_paths(meta["test_patch"])
    F2P, P2P = meta["FAIL_TO_PASS"], meta["PASS_TO_PASS"]
    known = set(F2P) | set(P2P)
    test_files = sorted({t.split("::")[0] for t in known if os.path.exists(os.path.join(tp_tree, t.split("::")[0]))})
    local_tops = {p.split("/")[0] for p in manifest} | {p.split("/")[1] for p in manifest if p.startswith("src/") and "/" in p[4:]}
    local_tops = {x[:-3] if x.endswith(".py") else x for x in local_tops}
    run_dir = os.path.join(work, "run")

    def run(src_tree: str, patch: str, mode: str, timeout: float) -> dict:
        shutil.rmtree(run_dir, ignore_errors=True)
        copytree(src_tree, run_dir)
        applied = True
        if patch:
            if mode == "git":
                applied = git_apply(run_dir, patch)
            else:
                try:
                    apply_patch_edits(run_dir, patch, skip=frozenset(tp_paths))
                except Exception:
                    applied = False
        restore_from(run_dir, tp_tree, tp_paths)
        r = env.run_tests(run_dir, test_files, known, timeout=timeout)
        r["applied"] = applied
        return r

    REQ = audit["REQ_F2P"] + audit["REQ_P2P"]

    def verdict(status: dict) -> bool:
        return all(status.get(t) == "PASSED" for t in REQ)

    gold_secs = max(audit["real_gold"]["secs"], audit["real_base"]["secs"], 1.0)
    timeout = max(60.0, 4 * gold_secs + 30) * timeout_scale
    by_hash = {tr["patch_hash"]: tr["patch"] for tr in trajs if tr["patch_hash"]}
    patches = {"base": "", "gold": meta["patch"]}
    for c in audit["candidates"]:
        patches[c["hash"]] = by_hash[c["hash"]]

    # -- ground truth, graded again in this environment ----------------------------------------
    real: dict[str, bool] = {}
    for lab, patch in patches.items():
        real[lab] = verdict(run(tree, patch, "git", timeout)["status"])
    audit_real = {"base": verdict(audit["real_base"]["status"]), "gold": verdict(audit["real_gold"]["status"]),
                  **{c["hash"]: c["real"] for c in audit["candidates"]}}
    res["real"] = real
    res["real_agrees_with_audit"] = sum(real[k] == audit_real[k] for k in real) / max(1, len(real))

    # -- starting worlds ------------------------------------------------------------------------
    keepW = lambda p: not is_verifier(p)
    rng, sources = pick_sources(iid, trajs)
    empty = {"lines": {}, "lengths": {}, "exists": set()}
    starts = {"empty": empty}
    if "f0" in sources:
        t = trajs[sources["f0"]]
        starts["trace_f0"] = world_part({"lines": t["lines"], "lengths": t["lengths"], "exists": set(t["exists"])}, keepW)
    starts["stitch_all"] = world_part(union_worlds([{"lines": t["lines"], "lengths": t["lengths"],
                                                     "exists": set(t["exists"])} for t in trajs]), keepW)
    roots = ["", "src"] + [r for r in env.import_roots if r not in ("", "src")]
    oracle = Oracle(tree, W_text, roots=roots)

    def disclosed(world: dict) -> dict:
        b = f = n = 0
        for p, d in world["lines"].items():
            rl = real_lines.get(p)
            if rl is None:
                continue
            got = [k for k in d if 1 <= k <= len(rl)]
            n += len(got)
            if any(d[k].strip() for k in got):
                f += 1
            b += sum(len(d[k].encode("utf-8", "replace")) + 1 for k in got)
        return {"bytes": b, "lines": n, "files": f, "frac_bytes": b / max(1, W_bytes)}

    def build(world: dict, absent: set, tag: str) -> str:
        dst = os.path.join(work, "ask_" + re.sub(r"[^\w]+", "_", tag))
        shutil.rmtree(dst, ignore_errors=True)
        os.makedirs(dst)
        for p in sorted(V) + W_bin + artifacts:
            s = os.path.join(tree, p)
            if os.path.lexists(s) and not os.path.isdir(s):
                dd = os.path.join(dst, p)
                os.makedirs(os.path.dirname(dd) or dst, exist_ok=True)
                shutil.copy2(s, dd, follow_symlinks=False)
        g = ghost_from_world(world)
        for p in list(g.files):
            if is_verifier(p) or os.path.isabs(p) or p.startswith("..") or p in W_bin_set:
                del g.files[p]
        g.write(dst)
        write_unknown_inits(dst, absent)
        return dst

    res["W_bytes"] = W_bytes
    res["starts"] = {}
    facts_cache: dict = {}
    for name in STARTS:
        if name not in starts:
            continue
        w0 = starts[name]
        world = {"lines": {p: dict(ls) for p, ls in w0["lines"].items()}, "lengths": dict(w0["lengths"]),
                 "exists": set(w0["exists"]), "files_exist": set(w0.get("files_exist", ())),
                 "dirs_exist": set(w0.get("dirs_exist", ())), "complete_dirs": set(w0.get("complete_dirs", ())),
                 "facts": {}}
        absent: set[str] = set()
        gone: set[str] = set()  # names and modules the oracle says the repository does not have
        pending = list(patches)
        labels: dict[str, dict] = {}
        rounds = []
        for rnd in range(1, MAX_ROUNDS + 1):
            t1 = time.time()
            dst = build(world, absent, f"{name}_{rnd}")
            before = python_text(dst)
            disc = disclosed(world)
            reqs: list[tuple] = []
            n_ran = len(pending)
            kinds: dict[str, int] = {}
            for lab in list(pending):
                r = run(dst, patches[lab], "edits", timeout)
                hits = dict(r["hits"])
                un = unresolved(run_dir, r["missing_names"], local_tops, before) if r["missing_names"] else []
                un = [e for e in un if e.split(":")[-1] not in gone and ("mod:" + e.split(":")[-1]) not in gone]
                hits.pop("undef_out", None)
                if un:
                    hits["undef_out"] = len(un)
                # a stub or missing module the oracle says the repository does not have is no gap
                hit_lines = [h for h in r.get("hit_lines", [])
                             if not (h.startswith(("stub ", "nomodule ")) and "mod:" + h.split(" ", 1)[1] in gone)]
                if DEBUG:
                    print(f"[{iid} {name} r{rnd}] {lab[:8]} hits={hits} missing={r['missing_names'][:6]} "
                          f"un={un[:6]} lines={hit_lines[:6]}", file=sys.stderr, flush=True)
                if not any(hits.get(k) for k in SIGNAL_MAIN if k != "stub") and not any(
                        h.startswith("stub ") for h in hit_lines):
                    v = verdict(r["status"])
                    labels[lab] = {"round": rnd, "verdict": v, "real": real[lab], "frac_bytes": disc["frac_bytes"],
                                   "hits": hits}
                    pending.remove(lab)
                else:
                    # the run's gap locations are lines of the patched copy it ran in
                    rq = requests_from_run(map_hits(hit_lines, run_dir, dst, patches[lab]), un, dst)
                    reqs.extend(rq)
                    for q in rq:
                        kinds[q[0]] = kinds.get(q[0], 0) + 1
            new_lines = 0
            new_facts = 0
            new_absent: set[str] = set()
            if pending:
                answer = oracle.texts(oracle.answer(reqs))
                for p, ls in answer.items():
                    if is_verifier(p) or p not in real_lines:
                        continue
                    # with its code, a file's static facts (names and line numbers): which hidden
                    # lines bind which names, where each definition ends. Without them a module
                    # whose import-time code is all disclosed still counts as partial (a hidden
                    # line after a def header might be dedented), and every lookup of a name it
                    # does not have stays a signal no further disclosure can answer
                    if p.endswith(".py") and p not in world["facts"]:
                        if p not in facts_cache:
                            facts_cache[p] = scope_facts("\n".join(real_lines[p]) + "\n")
                        if facts_cache[p] is not None:
                            world["facts"][p] = facts_cache[p]
                            new_facts += 1
                    cur = world["lines"].setdefault(p, {})
                    for k, v in ls.items():
                        if k not in cur:  # what the traces witnessed stays as witnessed
                            cur[k] = v
                            new_lines += 1
                    world["lengths"][p] = len(real_lines[p])
                    world["exists"].add(p)
                # a directory listing: every file in it exists (contents still unknown)
                for d, fs in oracle.listings(reqs).items():
                    if d not in world["complete_dirs"]:
                        world["complete_dirs"].add(d)
                        new_lines += 1
                    world["files_exist"].update(f for f in fs if not is_verifier(f))
                new_absent = oracle.absent_inits(reqs) - absent
                absent |= new_absent
                new_gone = oracle.absent_names(reqs) - gone
                gone |= new_gone
                new_absent |= new_gone
            rounds.append({"round": rnd, "frac_bytes": disc["frac_bytes"], "lines": disc["lines"],
                           "files": disc["files"], "ran": n_ran, "resolved": n_ran - len(pending),
                           "pending": len(pending), "requests": len(set(reqs)), "request_kinds": kinds,
                           "request_sample": sorted({str(q) for q in reqs})[:8],
                           "new_lines": new_lines, "new_absent": len(new_absent), "new_facts": new_facts,
                           "secs": round(time.time() - t1, 1)})
            shutil.rmtree(dst, ignore_errors=True)
            if not pending or (new_lines == 0 and not new_absent and not new_facts):
                break
        given = [v for v in labels.values()]
        res["starts"][name] = {
            "start": disclosed({"lines": w0["lines"]}),
            "rounds": len(rounds),
            "round_log": rounds,
            "labels": labels,
            "unresolved": pending,
            "coverage": len(given) / max(1, len(patches)),
            "facts_files": len(world["facts"]),
            "silent": sum(1 for v in given if v["verdict"] != v["real"]),
            "final_frac_bytes": max([v["frac_bytes"] for v in given], default=rounds[0]["frac_bytes"] if rounds else 0.0),
        }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("audit_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--timeout-scale", type=float, default=2.0)
    ap.add_argument("--shuffle", type=int, default=None,
                    help="take the tasks in a random order drawn with this seed, so that a run stopped "
                         "early has done a random sample of them (the default order favours some tasks)")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    order = json.load(open(os.path.join(a.tasks_dir, "order.json")))
    if a.only:
        order = [i for i in order if i in set(a.only)]
    if a.shuffle is not None:
        random.Random(a.shuffle).shuffle(order)
    jobs = [(os.path.join(a.tasks_dir, i + ".pkl"), a.audit_dir, a.out_dir, a.timeout_scale) for i in order]
    if a.workers <= 1:
        for j in jobs:
            print(ask_task(j), flush=True)
        return
    with Pool(a.workers, maxtasksperchild=1) as pool:
        for msg in pool.imap_unordered(ask_task, jobs):
            print(msg, flush=True)


if __name__ == "__main__":
    main()
