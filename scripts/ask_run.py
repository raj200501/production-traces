"""Disclosure on demand: grade candidates in a reconstruction, and answer every abstention with
exactly the code it names, until every candidate has a verdict (see ghostrepo/ask.py).

For each task the reward-fidelity audit finished (AUDIT_OUT/<iid>.json gives the required tests,
the candidates and the dependency cutoff), this rebuilds the task's environment, grades base, gold
and every candidate in the real checkout (the ground truth; a patch the checkout cannot take has
none and is left out), and then, from each starting world, runs rounds: build the reconstruction;
grade every candidate that has no verdict yet; a run that logged no main signal gives its verdict,
which is final, unless an import it made failed for a module the world knows the repository has and
the reconstruction lacks (``ask.unbuilt_modules``: the builder makes nothing a listing named below a
name it takes for the checkout's own state, as a package named ``venv``, and such an import logs
only ``nomodule``, at the any tier); the signals of the runs that abstained become requests, the oracle answers them
from the real checkout, and the next round starts with the answers added. A patch the
reconstruction cannot take stays unresolved without asking, and so does a run stopped by the
timeout or the storm guard before every required test had an outcome that logged no main signal
(``stopped``; one that logged a main signal abstains as any other does). A label whose run in the
real checkout was stopped that way has no ground truth: it is left out, as one the checkout cannot
take is (``real_stopped`` lists such labels, as dyn_run.py's does a task's stopped real base or gold
run, and ``real_stopped_rc`` gives each one's rc). So does a label whose real run read the real
checkout while it ran in a copy of it (``real_leak``: each such label, with a few of its ``leak``
records). A candidate the held-out run's analysis gives no real verdict (``analyze_dyn.has_truth``:
its real run there was stopped or read the real checkout, or its real runs made again did not
mostly give the graded verdict) is left out before any run and listed (``no_heldout_truth``).

The environment is rebuilt as the held-out run left it: its dependency cutoff, and the packages it
added that its environment held (its distributions, ``dists``: dyn_run records every package it
asked for, installed or not); ``packages_ok`` is False if one of those is not here after the
install (``packages_missing``; None, and ``packages_ok`` what the install said, if the
distributions here cannot be listed). Each task records its interpreter (``python``), its distributions
(``dists``), the packages added (``extra_packages``) and how they differ from the held-out run's
(``env_vs_audit``). A task this environment does not reproduce has no ground truth: if such a
package is missing, or the gold patch has no real verdict that passes, or the base has none that
fails a required fail-to-pass test (the held-out run's own condition: a base that fails only a
pass-to-pass test tells nothing of what the fix changes), the task is left out, with why
(``not_reproduced``: "packages", "gold", "base"), and none of its candidates is graded (base and
gold are graded first).

A round that discloses only what the repository lacks (paths known absent, names it defines
nowhere) changes what the hooks log, not what a run does, so the runs of the round after it do what
its runs did, as far as a run does the same with the same reconstruction: a missing path they ask
about anew is a name the runs made up anew (drawn from uuid4, a temporary name), and in that round
the owner also lists the directory above it, so that the next such name is known absent
(``disclose``'s ``list_above_missing``). A probe of a path the owner said is missing, which the hooks
log at the any tier, asks nothing again (``drop_answered``). The rounds end (``ended``) when no run
is left to ask about, every run having a verdict or being one that is not run again (``verdicts``),
when a round discloses nothing new (``nothing_new``), when a round after one that disclosed nothing a
run can act on discloses nothing a run can act on either (``absent_only``: the next round's runs
would do the same again; that assumes a run does the same in the same reconstruction, so a run whose
names or outcome vary from run to run, with the time, a random draw or a temporary name, can be
stopped where a later round would have given it a verdict), or after MAX_ROUNDS (GHOST_ASK_ROUNDS,
60 unless set; ``capped``). Each round's entry in ``round_log`` records, besides counts, the requests
of every run (``requests``, ``request_kinds``, ``request_sample``: the first eight) and those of the
candidates' runs apart (``candidate_requests``, ``candidate_request_kinds``,
``candidate_request_sample``), each request counted once however many runs made it; whether the
directories above missing paths were asked for (``list_above_missing``, only in a round that asked
the owner), those listed (``new_listed``), every directory a listing made whole (``new_complete``),
the files asked for whole because the patched copy gave up a line the reconstruction kept
(``whole_file_requests``), and the runs whose every record came of a directory their patch emptied
in the copy (``emptied_dir_stalls``: ``ask.emptied_dir_stall``; the builder leaves such a directory
unknown, so no answer ends what they ask, and they stay without a verdict).

Starting worlds: ``empty`` (only what every regime has whole: the verifier, the binary files and
what the install wrote), ``trace_f0`` (the lines one failed trace witnessed) and ``stitch_all`` (all
traces of the task). The difference between them is what the traces are worth to an environment
builder: code nobody has to ask for.

Tasks run as dyn_run.py runs its own (dyn_run.supervise, dyn_run.attempt): each in a process of
its own, under a lock, in a directory of its own for each attempt below GHOST_ASK_WORK/<iid>.
Stopping ask_run stops its tasks and their test runs, and a stopped task records no result. A result
in ASK_OUT that does not parse (a file written as the machine stopped can come back empty) would be
taken for a result and never run again (``dyn_run.finished``): ask_run starts no task while there is
one, and names them, to be deleted first. With ``--check-sha256 FILE`` it starts no task either
unless every file a line of FILE names (``<sha256>  <path>``, the format of ``sha256sum``, paths
relative to the current directory) has that hash: the freeze record's inputs and harness.

Usage: python scripts/ask_run.py TASKS_DIR AUDIT_OUT ASK_OUT [--only IID ...] [--workers N] [--shuffle SEED]
           [--timeout-scale X] [--check-sha256 FILE]
"""

from __future__ import annotations

import argparse
import glob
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPOS  # noqa: E402
from dyn_run import (attempt, finished, git_apply, install_outputs, is_text_file, is_verifier,  # noqa: E402
                     leak_records, patch_paths, pick_sources, read_lines, restore_from, supervise, task_id,
                     tp_skip, union_worlds, world_part, write_regime, write_result)

from analyze_dyn import has_truth, stopped  # noqa: E402
from ghostrepo.ask import (Oracle, blocks_verdict, disclose, drop_answered, emptied_dir_stall,  # noqa: E402
                           map_hits, requests_from_run, unbuilt_modules)
from ghostrepo.ghost import PatchFailed, apply_patch_edits  # noqa: E402
from ghostrepo.runner import TaskEnv, copytree, python_text, task_python, unresolved  # noqa: E402

WORK = os.environ.get("GHOST_ASK_WORK", os.path.join(tempfile.gettempdir(), "ghostrepo-ask"))
# A start that discloses something new every round goes on until this many rounds. In the pilot
# run with 60, 9 of the 15 starts gave every candidate a verdict only after round 12, the last in
# round 37 (planet-client-python-768)
MAX_ROUNDS = int(os.environ.get("GHOST_ASK_ROUNDS", "60"))
DEBUG = bool(os.environ.get("GHOST_ASK_DEBUG"))
STARTS = ("empty", "trace_f0", "stitch_all")


def _kinds(reqs) -> dict[str, int]:
    """How many of ``reqs`` (a set of requests) are of each kind (``line``, ``module``, ...)."""
    return {k: sum(1 for q in reqs if q[0] == k) for k in sorted({q[0] for q in reqs})}


def dist_name(spec: str) -> str:
    """A requirement's distribution name as ``TaskEnv.dists`` writes names (as pip compares them):
    without extras, a version or a marker, in lower case, each run of ``-``, ``_`` and ``.`` one
    ``-``."""
    return re.sub(r"[-_.]+", "-", re.split(r"[\s\[<>=!~;@(]", spec.strip(), maxsplit=1)[0]).lower()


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
    how = res.get("skipped") or ("error" if "error" in res else "not_reproduced" if res.get("not_reproduced") else "done")
    return f"{iid}: {how} {summ} {res['secs']}s"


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
    # The packages the held-out run added (dyn_run's validate). It records every package it asked for,
    # installed or not (TaskEnv.add_packages adds each to ``installed`` either way, and returns True
    # if any one installed), so what its environment held is what its distributions say (``dists``):
    # the packages it added that its environment holds are installed here, and only those (one that
    # did not install there was never part of it). This environment is that run's only if each of
    # them is here after the install (``packages_missing``: those that are not; the task is then left
    # out below). A result that records no distributions: every package it names. Distributions that
    # cannot be listed here: what the install said (``packages_missing`` None)
    extra = [d for d in audit.get("extra_packages") or () if d]
    held = {d.split("==")[0] for d in audit.get("dists") or ()}
    want = [p for p in extra if not held or dist_name(p) in held]
    installed_ok = env.add_packages(want) if want else True
    # the interpreter and the distributions every run below uses, against the held-out run's (a
    # resolution that differs is another environment, which may grade otherwise)
    res["python"], res["dists"], res["extra_packages"] = env.python_version(), env.dists(), list(env.installed)
    if res["dists"] or not want:
        here = {d.split("==")[0] for d in res["dists"]}
        res["packages_missing"] = [p for p in want if dist_name(p) not in here]
        res["packages_ok"] = not res["packages_missing"]
    else:
        res["packages_missing"], res["packages_ok"] = None, installed_ok
    if not res["packages_ok"]:
        res["install_log"] = "\n".join(env.log)[-3000:]  # a failed download, a full disk (machine failures)
    res["env_vs_audit"] = {}  # what the held-out result records of them (a result from before it did: nothing)
    if "python" in audit:
        res["env_vs_audit"]["python_same"] = res["python"] == audit["python"]
    if "dists" in audit:
        res["env_vs_audit"]["dists_only_here"] = sorted(set(res["dists"]) - set(audit["dists"] or ()))
        res["env_vs_audit"]["dists_only_audit"] = sorted(set(audit["dists"] or ()) - set(res["dists"]))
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
    # a candidate the held-out run's analysis gives no real verdict (its real run was stopped or read
    # the real checkout, or its real runs made again did not mostly give the graded verdict) is not
    # one of its graded candidates: left out here too, and listed
    res["no_heldout_truth"] = []
    for c in audit["candidates"]:
        if has_truth(audit, c):
            patches[c["hash"]] = by_hash[c["hash"]]
        else:
            res["no_heldout_truth"].append(c["hash"])

    # -- ground truth, graded again in this environment ----------------------------------------
    real: dict[str, bool] = {}
    real_status: dict[str, dict] = {}  # base's and gold's test outcomes in the real checkout
    res["not_applied"] = []  # the real checkout could not take the patch: no ground truth
    # stopped by the timeout or the storm guard before every required test had an outcome: none either
    # (labels, as dyn_run lists them; the rc of each run beside them)
    res["real_stopped"], res["real_stopped_rc"] = [], {}
    # a run that read the real checkout while it ran in a copy of it (a leak) ran or read there what
    # is not the patched copy: none either (each label, with a few of its leak records)
    res["real_leak"] = {}

    def real_run(lab: str) -> None:
        r = run(tree, patches[lab], "git", timeout)
        if not r["applied"]:
            res["not_applied"].append(lab)
        elif stopped(r, REQ):
            res["real_stopped"].append(lab)
            res["real_stopped_rc"][lab] = r["rc"]
        elif r["hits"].get("leak"):
            res["real_leak"][lab] = leak_records(r)
        else:
            real[lab] = verdict(r["status"])
            if lab in ("base", "gold"):
                real_status[lab] = r["status"]
            return
        del patches[lab]

    audit_real = {"base": verdict(audit["real_base"]["status"]), "gold": verdict(audit["real_gold"]["status"]),
                  **{c["hash"]: c["real"] for c in audit["candidates"]}}
    res["real"] = real
    for lab in ("base", "gold"):
        real_run(lab)
    # The task reproduces in this environment only if the held-out run's packages are here, the gold
    # patch passes (every required test) and the base fails a required fail-to-pass test (the held-out
    # run's own condition, dyn_run's discriminates: a base that fails only a pass-to-pass test here
    # tells nothing of what the fix changes), each run with a real verdict: otherwise nothing here is
    # ground truth for its candidates, and the task is left out (listed by analyze_ask), as the
    # held-out run left out a task that did not reproduce
    base_fails_f2p = "base" in real and any(real_status["base"].get(t) != "PASSED" for t in audit["REQ_F2P"])
    why_not = [w for w, bad in (("packages", not res["packages_ok"]), ("gold", real.get("gold") is not True),
                                ("base", not base_fails_f2p)) if bad]
    if why_not:
        res["not_reproduced"] = why_not
        res["real_agrees_with_audit"] = sum(real[k] == audit_real[k] for k in real) / max(1, len(real))
        return
    for lab in [x for x in patches if x not in ("base", "gold")]:
        real_run(lab)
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
    # what the install wrote every build copies as the checkout has it (its egg-info, say): a
    # directory that holds it may be known whole (Oracle.holds_unlisted)
    oracle = Oracle(tree, W_text, roots=roots, copied=set(artifacts) | set(artifact_dirs))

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
                 "facts": {}, "absent": set(), "gone": set(), "known_absent": set()}
        pending = list(patches)
        labels: dict[str, dict] = {}
        patchfail: dict[str, str] = {}  # label: why the reconstruction could not take its patch
        # label: the rc of a run stopped before every required test had an outcome, with no main
        # signal logged: nothing says what its tests give, and nothing names what to ask for
        cut: dict[str, str] = {}
        rounds = []
        # why the rounds ended: "verdicts" (no run left to ask about: each has a verdict, or is a
        # patchfail or a stopped run, which is not run again), "nothing_new", "absent_only" (this
        # round and the one before disclosed nothing a run can act on) or "capped" (MAX_ROUNDS)
        ended = "capped"
        # Whether the round before disclosed something a run can act on (None before round 1): lines,
        # facts, a listing, a directory known to have no __init__.py. What the repository lacks
        # (known_absent paths, gone names) changes what the hooks log, not what a run does, so after a
        # round that disclosed only that, every missing path a run asks about anew is one the runs
        # made up anew: the owner then lists the directory above it too (list_above_missing)
        acted_before = None
        for rnd in range(1, MAX_ROUNDS + 1):
            t1 = time.time()
            dst = build(world, world["absent"], f"{name}_{rnd}")
            before = python_text(dst)
            disc = disclosed(world)
            reqs: list[tuple] = []
            cand_reqs: set[tuple] = set()  # those of the candidates' runs (not base's or gold's)
            n_ran = len(pending)
            n_patchfail = n_cut = 0
            gave_up: set[str] = set()  # files asked for whole: a line the patched copy gave up (map_hits)
            # runs blocked only by a directory their patch emptied in the copy (ask.emptied_dir_stall)
            emptied: list[str] = []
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
                # a name or module the oracle says the repository does not have is no gap, and a probe
                # of a path it said is missing (logged at the any tier) asks nothing again
                hit_lines, un = drop_answered(r.get("hit_lines", []), un, world["gone"], world["known_absent"])
                hits.pop("undef_out", None)
                if un:
                    hits["undef_out"] = len(un)
                # a failed import (nomodule, any tier) of a module the world knows the repository has
                # and the reconstruction lacks (one a listing named below a name the builder takes
                # for checkout state, as a package named venv): no verdict, and its record asks for it
                unbuilt = unbuilt_modules(hit_lines, world, dst, roots)
                if DEBUG:
                    print(f"[{iid} {name} r{rnd}] {lab[:8]} hits={hits} missing={r['missing_names'][:6]} "
                          f"un={un[:6]} unbuilt={unbuilt[:6]} lines={hit_lines[:6]}", file=sys.stderr, flush=True)
                blocked = blocks_verdict(hits, hit_lines) or bool(unbuilt)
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
                    rq = requests_from_run(map_hits(hit_lines, run_dir, dst, patches[lab], gave_up), un, dst)
                    reqs.extend(rq)
                    if lab not in ("base", "gold"):
                        cand_reqs.update(rq)
                    if patches[lab] and not un and not unbuilt and emptied_dir_stall(hit_lines, run_dir, dst):
                        emptied.append(lab)
            new_lines = new_facts = 0
            new_absent: set[str] = set()
            new_listed: set[str] = set()  # directories listed above a missing path (disclose)
            new_complete: set[str] = set()  # every directory made whole, by any listing
            acted = False
            # (the owner is asked only while a run is pending)
            list_above = acted_before is False and bool(pending)
            if pending:
                got = disclose(world, oracle, reqs, real_lines, is_verifier, facts_cache,
                               list_above_missing=list_above)
                new_lines, new_facts = got["lines"], got["facts"]
                new_absent = got["absent"] | got["gone"] | got["known_absent"]
                new_listed, new_complete = got["listed"], got["complete"]
                acted = bool(new_lines or new_facts or new_listed or got["absent"])
            resolved = sum(1 for v in labels.values() if v["round"] == rnd)  # given a verdict
            rounds.append({"round": rnd, "frac_bytes": disc["frac_bytes"], "lines": disc["lines"],
                           "files": disc["files"], "ran": n_ran, "resolved": resolved,
                           "patchfail": n_patchfail, "stopped": n_cut, "pending": len(pending),
                           # every run's requests, each counted once however many runs made it
                           "requests": len(set(reqs)), "request_kinds": _kinds(set(reqs)),
                           "request_sample": sorted({str(q) for q in reqs})[:8],
                           # those the candidates' runs made (not base's or gold's), each counted once
                           "candidate_requests": len(cand_reqs), "candidate_request_kinds": _kinds(cand_reqs),
                           "candidate_request_sample": sorted({str(q) for q in cand_reqs})[:8],
                           "whole_file_requests": sorted(gave_up), "emptied_dir_stalls": sorted(emptied),
                           "new_lines": new_lines, "new_absent": len(new_absent), "new_facts": new_facts,
                           "list_above_missing": list_above, "new_listed": sorted(new_listed),
                           "new_complete": sorted(new_complete), "acted": acted,
                           "secs": round(time.time() - t1, 1)})
            shutil.rmtree(dst, ignore_errors=True)
            if not pending:
                ended = "verdicts"
            elif new_lines == 0 and not new_absent and not new_facts and not new_listed:
                ended = "nothing_new"
            elif not acted and acted_before is False:
                # the next round's runs would do what this round's did, and ask again only about
                # names made up anew, which this round's answer did not end (the directory above them
                # is whole already, or holds what no listing names)
                ended = "absent_only"
            else:
                acted_before = acted
                continue
            break
        given = [v for v in labels.values()]
        res["starts"][name] = {
            "start": disclosed({"lines": w0["lines"]}),
            "rounds": len(rounds),
            "ended": ended,
            "capped": ended == "capped",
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
            # what the world held when the rounds ended, with the last round's answer, whether or not
            # every run had a verdict (final_frac_bytes: when the last verdict was given)
            "end": disclosed(world),
        }


def unparseable_results(out_dir: str) -> list[str]:
    """The results in ``out_dir`` that do not parse as a record (a file written as the machine
    stopped can come back empty), which ``dyn_run.finished`` takes for a result all the same: a
    restart would never run their tasks again."""
    bad = []
    for f in sorted(glob.glob(os.path.join(out_dir, "*.json"))):
        try:
            with open(f) as fh:
                ok = isinstance(json.load(fh), dict)
        except (OSError, ValueError):
            ok = False
        if not ok:
            bad.append(f)
    return bad


_SHA256_LINE = re.compile(r"^\s*([0-9a-f]{64})\s+\*?(\S.*?)\s*$")


def sha256_mismatches(listing: str) -> list[str]:
    """What differs from ``listing``'s hashes: every line ``<sha256>  <path>`` in it (as ``sha256sum``
    writes them; other lines are skipped) names a file, relative to the current directory, that must
    have that hash. Each file missing or with another hash is returned with why; a listing with no
    such line is returned as one that checks nothing."""
    out, n = [], 0
    with open(listing, encoding="utf-8") as fh:
        for ln in fh:
            m = _SHA256_LINE.match(ln)
            if not m:
                continue
            n += 1
            want, path = m.groups()
            try:
                with open(path, "rb") as f:
                    got = hashlib.sha256(f.read()).hexdigest()
            except OSError as ex:
                out.append(f"{path}: {ex.strerror or ex}")
                continue
            if got != want:
                out.append(f"{path}: sha256 {got}, not {want}")
    return out if n else [f"{listing}: no line names a file and its sha256"]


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
    ap.add_argument("--check-sha256", metavar="FILE", default=None,
                    help="start no task unless every file a line '<sha256>  <path>' of FILE names has "
                         "that hash (the freeze record: the run's inputs and harness)")
    a = ap.parse_args()
    if a.check_sha256:
        bad = sha256_mismatches(a.check_sha256)
        if bad:
            sys.exit("ask_run: not started, the files differ from " + a.check_sha256 + ":\n  " + "\n  ".join(bad))
        print(f"ask_run: every file {a.check_sha256} names has its sha256", flush=True)
    bad = unparseable_results(a.out_dir) if os.path.isdir(a.out_dir) else []
    if bad:
        sys.exit("ask_run: not started, these results do not parse and would never be run again; delete "
                 "them first:\n  " + "\n  ".join(bad))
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
