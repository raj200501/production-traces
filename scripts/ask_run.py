"""Disclosure on demand: grade candidates in a reconstruction, and answer every abstention with
exactly the code it names, until every candidate has a verdict (see ghostrepo/ask.py).

For each task the reward-fidelity audit finished (AUDIT_OUT/<iid>.json gives the required tests,
the candidates and the dependency cutoff), this rebuilds the task's environment, grades base, gold
and every candidate in the real checkout (the ground truth; a patch the checkout cannot take has
none and is left out), and then, from each starting world, runs rounds: build the reconstruction;
grade every candidate that has no verdict yet; a run that logged no main signal gives its verdict,
which is final; the signals of the runs that abstained become requests, the oracle answers them
from the real checkout, and the next round starts with the answers added. A patch the
reconstruction cannot take stays unresolved without asking, and so does a run stopped by the
timeout or the storm guard before every required test had an outcome that logged no main signal
(``stopped``; one that logged a main signal abstains as any other does). A label whose run in the
real checkout was stopped that way has no ground truth: it is left out, as one the checkout cannot
take is (``real_stopped`` lists such labels, as dyn_run.py's does a task's stopped real base or gold
run, and ``real_stopped_rc`` gives each one's rc). So does a label whose real run read the real
checkout while it ran in a copy of it (``real_leak``: each such label, with a few of its ``leak``
records). It stops when every candidate has a verdict, when a round discloses nothing new, or after
MAX_ROUNDS.

Starting worlds: ``empty`` (only what every regime has whole: the verifier, the binary files and
what the install wrote), ``trace_f0`` (the lines one failed trace witnessed) and ``stitch_all`` (all
traces of the task). The difference between them is what the traces are worth to an environment
builder: code nobody has to ask for.

Tasks run as dyn_run.py runs its own (dyn_run.supervise, dyn_run.attempt): each in a process of
its own, under a lock, in a directory of its own for each attempt below GHOST_ASK_WORK/<iid>.
Stopping ask_run stops its tasks and their test runs, and a stopped task records no result.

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
import tempfile
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPOS  # noqa: E402
from dyn_run import (attempt, finished, git_apply, install_outputs, is_text_file, is_verifier,  # noqa: E402
                     leak_records, patch_paths, pick_sources, read_lines, restore_from, supervise, task_id,
                     tp_skip, union_worlds, world_part, write_regime, write_result)

from analyze_dyn import stopped  # noqa: E402
from ghostrepo.ask import Oracle, blocks_verdict, disclose, drop_answered, map_hits, requests_from_run  # noqa: E402
from ghostrepo.ghost import PatchFailed, apply_patch_edits  # noqa: E402
from ghostrepo.runner import TaskEnv, copytree, python_text, task_python, unresolved  # noqa: E402

WORK = os.environ.get("GHOST_ASK_WORK", os.path.join(tempfile.gettempdir(), "ghostrepo-ask"))
MAX_ROUNDS = int(os.environ.get("GHOST_ASK_ROUNDS", "12"))
DEBUG = bool(os.environ.get("GHOST_ASK_DEBUG"))
STARTS = ("empty", "trace_f0", "stitch_all")


def ask_task(args) -> str:
    """One task, run as dyn_run runs its tasks (dyn_run.attempt): under the task's lock, after
    stopping what earlier attempts left running, in a directory of its own below GHOST_ASK_WORK."""
    task_file, audit_dir, out_dir, timeout_scale = args
    with open(task_file, "rb") as fh:
        d = pickle.load(fh)
    meta, trajs = d["meta"], d["trajs"]
    iid = meta["instance_id"]
    out_path = os.path.join(out_dir, iid + ".json")
    if finished(out_path):
        return f"{iid}: cached"
    res: dict = {"instance_id": iid, "repo": meta["repo"]}
    audit_path = os.path.join(audit_dir, iid + ".json")
    audit = json.load(open(audit_path)) if os.path.exists(audit_path) else {}
    if audit.get("stage") != "done":
        res.update(skipped=audit.get("stage", "no audit"), secs=0.0)
        write_result(out_path, res)
    else:
        why = attempt(iid, out_path, res, lambda work: _ask(meta, trajs, audit, work, res, timeout_scale), WORK)
        if why:
            return f"{iid}: {why}"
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
    artifacts, artifact_dirs = install_outputs(tree, manifest)  # given whole, as in the audit's regimes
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
        r = env.run_tests(run_dir, test_files, known, timeout=timeout,
                          patchfail=failed if mode == "edits" else None)
        r["applied"] = failed is None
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
    res["not_applied"] = []  # the real checkout could not take the patch: no ground truth
    # stopped by the timeout or the storm guard before every required test had an outcome: none either
    # (labels, as dyn_run lists them; the rc of each run beside them)
    res["real_stopped"], res["real_stopped_rc"] = [], {}
    # a run that read the real checkout while it ran in a copy of it (a leak) ran or read there what
    # is not the patched copy: none either (each label, with a few of its leak records)
    res["real_leak"] = {}
    for lab, patch in list(patches.items()):
        r = run(tree, patch, "git", timeout)
        if not r["applied"]:
            res["not_applied"].append(lab)
            del patches[lab]
            continue
        if stopped(r, REQ):
            res["real_stopped"].append(lab)
            res["real_stopped_rc"][lab] = r["rc"]
            del patches[lab]
            continue
        if r["hits"].get("leak"):
            res["real_leak"][lab] = leak_records(r)
            del patches[lab]
            continue
        real[lab] = verdict(r["status"])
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
        write_regime(dst, tree, world, set(), V, W_bin, artifacts, artifact_dirs, absent=absent)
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
                 "facts": {}, "absent": set(), "gone": set()}
        pending = list(patches)
        labels: dict[str, dict] = {}
        patchfail: dict[str, str] = {}  # label: why the reconstruction could not take its patch
        # label: the rc of a run stopped before every required test had an outcome, with no main
        # signal logged: nothing says what its tests give, and nothing names what to ask for
        cut: dict[str, str] = {}
        rounds = []
        for rnd in range(1, MAX_ROUNDS + 1):
            t1 = time.time()
            dst = build(world, world["absent"], f"{name}_{rnd}")
            before = python_text(dst)
            disc = disclosed(world)
            reqs: list[tuple] = []
            n_ran = len(pending)
            n_patchfail = n_cut = 0
            kinds: dict[str, int] = {}
            for lab in list(pending):
                r = run(dst, patches[lab], "edits", timeout)
                if not r["applied"]:
                    # it contradicts what the reconstruction knows, which no disclosure takes back
                    patchfail[lab] = next(h for h in r["hit_lines"] if h.startswith("patchfail "))
                    pending.remove(lab)
                    n_patchfail += 1
                    continue
                hits = dict(r["hits"])
                un = unresolved(run_dir, r["missing_names"], local_tops, before) if r["missing_names"] else []
                # a name or module the oracle says the repository does not have is no gap
                hit_lines, un = drop_answered(r.get("hit_lines", []), un, world["gone"])
                hits.pop("undef_out", None)
                if un:
                    hits["undef_out"] = len(un)
                if DEBUG:
                    print(f"[{iid} {name} r{rnd}] {lab[:8]} hits={hits} missing={r['missing_names'][:6]} "
                          f"un={un[:6]} lines={hit_lines[:6]}", file=sys.stderr, flush=True)
                blocked = blocks_verdict(hits, hit_lines)
                if not blocked and stopped(r, REQ):
                    # no verdict, and no record to ask about: unresolved, as a patchfail is
                    cut[lab] = r["rc"]
                    pending.remove(lab)
                    n_cut += 1
                elif not blocked:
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
            new_lines = new_facts = 0
            new_absent: set[str] = set()
            if pending:
                got = disclose(world, oracle, reqs, real_lines, is_verifier, facts_cache)
                new_lines, new_facts = got["lines"], got["facts"]
                new_absent = got["absent"] | got["gone"] | got["known_absent"]
            resolved = sum(1 for v in labels.values() if v["round"] == rnd)  # given a verdict
            rounds.append({"round": rnd, "frac_bytes": disc["frac_bytes"], "lines": disc["lines"],
                           "files": disc["files"], "ran": n_ran, "resolved": resolved,
                           "patchfail": n_patchfail, "stopped": n_cut, "pending": len(pending),
                           "requests": len(set(reqs)), "request_kinds": kinds,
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
            "unresolved": pending + sorted(patchfail) + sorted(cut),
            "patchfail": patchfail,
            "stopped": cut,
            "coverage": len(given) / max(1, len(patches)),
            "facts_files": len(world["facts"]),
            # static facts disclosed with the code: names and line numbers, no code, but disclosure
            "facts_bytes": len(json.dumps(world["facts"], sort_keys=True)) if world["facts"] else 0,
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
    try:
        print("task interpreter:", task_python(), flush=True)
    except RuntimeError as ex:  # stop before any task rather than record every task as failed
        sys.exit(f"ask_run: {ex}")
    os.makedirs(a.out_dir, exist_ok=True)
    order = json.load(open(os.path.join(a.tasks_dir, "order.json")))
    if a.only:
        order = [i for i in order if i in set(a.only)]
    if a.shuffle is not None:
        random.Random(a.shuffle).shuffle(order)
    jobs = [(os.path.join(a.tasks_dir, i + ".pkl"), a.audit_dir, a.out_dir, a.timeout_scale) for i in order]
    # supervised as dyn_run's tasks are: each in a process of its own, stopped with ask_run
    supervise(jobs, a.workers, run=ask_task, work=WORK,
              result=lambda job: os.path.join(job[2], task_id(job) + ".json"))


if __name__ == "__main__":
    main()
