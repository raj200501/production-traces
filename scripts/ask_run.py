"""Disclosure on demand: grade candidates in a reconstruction, and answer every abstention with
exactly the code it names, until every candidate has a verdict (see ghostrepo/ask.py).

For each task the reward-fidelity audit finished (AUDIT_OUT/<iid>.json gives the required tests,
the candidates and the dependency cutoff), this rebuilds the task's environment, grades base, gold
and every candidate in the real checkout (the ground truth; a patch the checkout cannot take has
none and is left out), and then, from each starting world, runs rounds: build the reconstruction,
ask the owner for every path the world knows exist that a run can import and the build lacks and
build it again, until it lacks none or no answer makes more (``ask.ask_unbuilt``, ``unbuilt_known``:
the builder makes nothing of a module a listing named below a name it takes for the checkout's own
state, as a package named ``venv``, nor of a name without an extension, and a failed import of
such a module is logged only for some imports, or not at all); grade every candidate that has no
verdict yet; a run that logged no main signal gives its verdict, which is final, unless the round's
build still lacks such a path (``unbuilt_left``: no run of that round gets a verdict); the signals
of the runs that abstained become requests, the oracle answers them from the real checkout, and the
next round starts with the answers added. Where a run's records reach the 5,000 the runner keeps,
a stub import or failed import counted past them withholds the verdict too (``blocks_verdict``),
and so does a run whose missing names reach the 50 the runner reads from its output
(``ask.names_capped``: the runner stops reading at 50, and a missing module of the repository may
come after them; each round lists such runs, ``names_capped``). Which missing modules are the
repository's is decided as dyn_run.py decides it (``RepoTops``, with the environment's import
roots), and with every top-level name the checkout has below an import root; a missing module the
patched copy holds below any import root is no gap, and a name a package of the copy lacks where
neither the copy nor the reconstruction it was made from has a module of that name (``from M
import N``) is a missing module, ``M.N`` (``unresolved_here``, ``ask.submodules_missing``). A patch
the reconstruction cannot take stays unresolved without asking, and so does a run stopped by the
timeout or the storm guard before every required test had an outcome that logged no main signal
(``stopped``; one that logged a main signal abstains as any other does).
A candidate whose run in the real checkout was stopped that way has no ground truth: it is left
out, as one the checkout cannot take is, and so is a base or gold run stopped at all (an rc that is
not an int, as dyn_run.py takes it: its statuses are what ran before the stop); ``real_stopped``
lists such labels, and ``real_stopped_rc`` gives each one's rc. So is a label whose real run read
the real checkout while it ran in a copy of it (``real_leak``: each such label, with a few of its
``leak`` records). A candidate the held-out run's analysis gives no real verdict
(``analyze_dyn.has_truth``: its real run there was stopped or read the real checkout, or its real
runs made again did not mostly give the graded verdict) is left out before any run and listed
(``no_heldout_truth``).

The environment is rebuilt as the held-out run left it: its dependency cutoff, and the packages it
added that its environment held (its distributions, ``dists``: dyn_run records every package it
asked for, installed or not); ``packages_ok`` is False if one of those is not here after the
install (``packages_missing``; where the distributions here cannot be listed, those that do not
install on their own, rc 0). Each task records its interpreter (``python``), its distributions
(``dists``), the packages added (``extra_packages``) and how they differ from the held-out run's
(``env_vs_audit``). A task this environment does not reproduce has no ground truth: if such a
package is missing, or the gold patch has no real verdict that passes, or the base has none that
fails a required fail-to-pass test (the held-out run's own condition: a base that fails only a
pass-to-pass test tells nothing of what the fix changes), the task is left out, with why
(``not_reproduced``: "packages", "gold", "base"), and none of its candidates is graded (base and
gold are graded first). As dyn_run.py confirms its pair (its ``confirm``), a base and gold pair
whose outcomes do not tell them apart (no required fail-to-pass test passes on gold and not on
base: ``discriminates``), where the packages are here and the checkout takes the gold patch, is run
twice more, and the first pair whose outcomes tell them apart is kept if most of the three do, the
first pair otherwise (every pair recorded in ``validation_reruns``: its outcomes, rc and why a run
of it gives no ground truth). As in dyn_run.py, only the outcomes decide which pair is kept: the
pair kept then gives ground truth, and reproduces the task, or not.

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
(``whole_file_requests``), the paths asked for before the runs (``unbuilt_requests``,
``unbuilt_sample``, the builds it took, what the answers disclosed) and those the build still
lacked (``unbuilt_left``), and the runs whose every record came of a directory their patch emptied
in the copy that the reconstruction had whole or an earlier answer listed (``emptied_dir_stalls``:
``ask.emptied_dir_stall``; ``apply_patch_edits`` leaves such a directory unknown, so no answer ends
what they ask, and they stay without a verdict), listed only where the run has no other record: no
missing name read from the output, no path the build lacks, no record past the 5,000 the runner
keeps and no missing name past the 50 it reads. A directory a patch (a candidate's, or the gold
patch) emptied that neither holds is asked for (``ask.emptied_unlisted``): its listing may keep it
in the next round's copy.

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
unless every file a line of FILE's sha256 blocks names (each from a line ``sha256:`` to the next
empty line, a carriage return part of a line, as the protocol's ``sed`` check reads the freeze
record; each line read as GNU ``sha256sum -c`` reads one, ``  <sha256>  <path>`` in its usual form,
paths relative to the current directory) has that hash: the run's inputs and harness
(``sha256_mismatches``).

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
from ghostrepo.ask import (RUNNER_KEPT, Oracle, ask_unbuilt, blocks_verdict, disclose,  # noqa: E402
                           drop_answered, emptied_dir_stall, emptied_unlisted, map_hits, names_capped,
                           requests_from_run, submodules_missing)
from ghostrepo.ghost import PatchFailed, apply_patch_edits  # noqa: E402
from ghostrepo.runner import (RepoTops, TaskEnv, copytree, importable_tops,  # noqa: E402
                              module_tops, python_text, task_python, unresolved)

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


def unresolved_here(tree: str, names: list[str], tops, before: str, roots,
                    recon: str | None = None) -> list[str]:
    """``runner.unresolved`` with ``tops`` (a ``RepoTops``), less each missing module (``nomod:``)
    that ``tree`` holds below an import root (``roots``): ``unresolved`` looks for the module's file
    only at the root and in ``src/``, where a module of another import root is never found. With
    each module ``M.N`` a run did not find as a name of a package M of ``tree`` that has no such
    module, nor had one in the reconstruction ``recon`` it was copied from (``from M import N`` of
    a submodule the reconstruction lacks: ``ask.submodules_missing``), as ``nomod:M.N``:
    ``unresolved`` takes a definition of the name anywhere in the tree for an answer, and the owner
    says a name defined nowhere is gone."""
    out = unresolved(tree, names, tops, before)

    def held(e: str) -> bool:
        if not e.startswith("nomod:"):
            return False
        rel = e.split(":", 1)[1].replace(".", os.sep)
        return any(os.path.exists(os.path.join(tree, r, rel + ext))
                   for r in roots for ext in (".py", os.sep + "__init__.py", ""))
    out = [e for e in out if not held(e)]
    return out + [e for e in submodules_missing(names, tree, recon, roots) if e not in out]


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
    # cannot be listed here: each of those packages must install on its own (below)
    extra = [d for d in audit.get("extra_packages") or () if d]
    held = {d.split("==")[0] for d in audit.get("dists") or ()}
    want = [p for p in extra if not held or dist_name(p) in held]
    if want:
        env.add_packages(want)
    # the interpreter and the distributions every run below uses, against the held-out run's (a
    # resolution that differs is another environment, which may grade otherwise)
    res["python"], res["dists"], res["extra_packages"] = env.python_version(), env.dists(), list(env.installed)
    if res["dists"] or not want:
        here = {d.split("==")[0] for d in res["dists"]}
        res["packages_missing"] = [p for p in want if dist_name(p) not in here]
    else:
        # the distributions cannot be listed: add_packages says True if any one of several
        # installed, so each one must install on its own (add_packages of it alone: rc 0), or it
        # counts as missing
        def installs_alone(p: str) -> bool:
            while p in env.installed:  # (add_packages skips a package it was given before)
                env.installed.remove(p)
            return env.add_packages([p])
        res["packages_missing"] = [p for p in want if not installs_alone(p)]
    res["packages_ok"] = not res["packages_missing"]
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
    # which missing modules are the repository's (runner.unresolved), decided as dyn_run decides it
    # (RepoTops: the reconstruction's import roots, env.import_roots among them, and the world), and
    # with every top-level name the checkout has below an import root: one probe of what the
    # environment imports without a tree (None if it cannot be listed: every name not known to be
    # elsewhere is then taken for the repository's)
    try:
        importable = importable_tops(env.py)
    except Exception as ex:  # (an interpreter that cannot list them: the stricter rule)
        importable = None
        res["importable_tops_error"] = str(ex)[-300:]
    manifest_tops = module_tops(manifest, env.import_roots)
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

    def no_truth(lab: str, r: dict) -> str:
        """Why the real run ``r`` of ``lab`` gives no ground truth, "" if it gives one: the checkout
        could not take the patch ("not_applied"), it was stopped by the timeout or the storm guard
        ("stopped": for base and gold, any rc that is not an int, as dyn_run.py takes them, whose
        statuses are what ran before the stop; for a candidate, before every required test had an
        outcome, analyze_dyn.stopped), or it read the real checkout ("leak")."""
        if not r["applied"]:
            return "not_applied"
        if (not isinstance(r["rc"], int)) if lab in ("base", "gold") else stopped(r, REQ):
            return "stopped"
        return "leak" if r["hits"].get("leak") else ""

    def keep(lab: str, r: dict) -> None:
        why = no_truth(lab, r)
        if not why:
            real[lab] = verdict(r["status"])
            if lab in ("base", "gold"):
                real_status[lab] = r["status"]
            return
        if why == "not_applied":
            res["not_applied"].append(lab)
        elif why == "stopped":
            res["real_stopped"].append(lab)
            res["real_stopped_rc"][lab] = r["rc"]
        else:
            res["real_leak"][lab] = leak_records(r)
        del patches[lab]

    def real_run(lab: str) -> None:
        keep(lab, run(tree, patches[lab], "git", timeout))

    def discriminates(rb: dict, rg: dict) -> bool:
        """dyn_run.py's ``discriminates``, over the required fail-to-pass tests (dyn_run.py reads
        the task's whole list, before it knows which gold passes): whether the outcomes of a base
        and gold pair tell them apart, a test passing on gold and not on base. Only the outcomes
        count, as in dyn_run.py's ``confirm``: whether the pair kept gives ground truth
        (``no_truth``) and reproduces the task is decided after it is kept."""
        return any(rg["status"].get(t) == "PASSED" and rb["status"].get(t) != "PASSED" for t in audit["REQ_F2P"])

    audit_real = {"base": verdict(audit["real_base"]["status"]), "gold": verdict(audit["real_gold"]["status"]),
                  **{c["hash"]: c["real"] for c in audit["candidates"]}}
    res["real"] = real
    # Base and gold, with dyn_run's confirm rule: a pair whose outcomes do not tell base from gold
    # decides nothing on its own (a test whose outcome varies from run to run passes on the base now
    # and then), so where the packages are here and the checkout takes the gold patch, base and gold
    # run twice more, and the first pair whose outcomes tell them apart is kept if most of the three
    # do; otherwise the first pair is. Only the outcomes decide, as in dyn_run.py: the pair kept may
    # still give no ground truth (stopped, a leak) or not reproduce the task, and the task is then
    # left out below. Every pair is recorded (validation_reruns), with why each run of it gives no
    # ground truth ("" where it gives one)
    rb, rg = run(tree, "", "git", timeout), run(tree, patches["gold"], "git", timeout)
    if res["packages_ok"] and rg["applied"] and not discriminates(rb, rg):
        pairs = [(rb, rg)] + [(run(tree, "", "git", timeout), run(tree, patches["gold"], "git", timeout))
                              for _ in range(2)]
        told = [i for i, (b, g) in enumerate(pairs) if discriminates(b, g)]
        kept = told[0] if 2 * len(told) > len(pairs) else 0
        res["validation_reruns"] = {
            "kept": kept, "discriminates": [discriminates(b, g) for b, g in pairs],
            "rc": [[b["rc"], g["rc"]] for b, g in pairs],
            "no_truth": [[no_truth("base", b), no_truth("gold", g)] for b, g in pairs],
            "base": [{t: b["status"].get(t, "MISSING") for t in audit["REQ_F2P"]} for b, _ in pairs],
            "gold": [{t: g["status"].get(t, "MISSING") for t in REQ} for _, g in pairs]}
        rb, rg = pairs[kept]
    keep("base", rb)
    keep("gold", rg)
    # The task reproduces in this environment only if the held-out run's packages are here and the
    # kept pair reproduces it (gold's real verdict passes, base's fails a required fail-to-pass
    # test, each with ground truth): otherwise nothing here is ground truth for its
    # candidates, and the task is left out (listed by analyze_ask), as the held-out run left out a
    # task that did not reproduce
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
        asked_unbuilt: set[str] = set()  # the paths asked for before a round's runs (ask_unbuilt)
        named: set[str] = set()  # every directory an answer listed (disclose's named)
        for rnd in range(1, MAX_ROUNDS + 1):
            t1 = time.time()
            # Every path the world knows exist that a run can import and the build lacks
            # (ask.unbuilt_known: what the builder makes nothing of, as a module a listing named
            # below a package named venv, or a name without an extension below an import root) is
            # asked for before the runs, and the build made again, until it has them all or no
            # answer makes more: an import of one fails in the reconstruction alone, and the hooks
            # log it only for some imports. A round that leaves one gives no verdict
            dst, pre, unbuilt_left = ask_unbuilt(world, oracle, lambda w: build(w, w["absent"], f"{name}_{rnd}"),
                                                 real_lines, is_verifier, asked_unbuilt, facts_cache)
            named |= pre["named"]
            before = python_text(dst)
            disc = disclosed(world)
            shown = module_tops(set(world["lines"]) | set(world["exists"]) | set(world["files_exist"])
                                | set(world["dirs_exist"]) | set(world.get("open_dirs", ()))
                                | set(world["complete_dirs"]), env.import_roots)
            tops = RepoTops(importable, dst, shown | manifest_tops, env.import_roots)
            reqs: list[tuple] = []
            cand_reqs: set[tuple] = set()  # those of the candidates' runs (not base's or gold's)
            n_ran = len(pending)
            n_patchfail = n_cut = 0
            gave_up: set[str] = set()  # files asked for whole: a line the patched copy gave up (map_hits)
            # runs blocked only by a directory their patch emptied in the copy (ask.emptied_dir_stall)
            emptied: list[str] = []
            # runs whose missing names reach the 50 the runner reads (ask.names_capped)
            capped_names: list[str] = []
            for lab in list(pending):
                r = run(dst, patches[lab], "edits", timeout)
                if not r["applied"]:
                    # it contradicts what the reconstruction knows, which no disclosure takes back
                    patchfail[lab] = next(h for h in r["hit_lines"] if h.startswith("patchfail "))
                    pending.remove(lab)
                    n_patchfail += 1
                    continue
                hits = dict(r["hits"])
                un = (unresolved_here(run_dir, r["missing_names"], tops, before, roots, dst)
                      if r["missing_names"] else [])
                # a name or module the oracle says the repository does not have is no gap, and a probe
                # of a path it said is missing (logged at the any tier) asks nothing again
                kept = r.get("hit_lines", [])
                hit_lines, un = drop_answered(kept, un, world["gone"], world["known_absent"])
                hits.pop("undef_out", None)
                if un:
                    hits["undef_out"] = len(un)
                if DEBUG:
                    print(f"[{iid} {name} r{rnd}] {lab[:8]} hits={hits} missing={r['missing_names'][:6]} "
                          f"un={un[:6]} unbuilt={unbuilt_left[:6]} lines={hit_lines[:6]}", file=sys.stderr, flush=True)
                # (blocks_verdict also counts the stub imports and failed imports past the records
                # the runner kept, which drop_answered never saw; a run whose missing names reach
                # the 50 the runner reads may lack a missing module it reported after them)
                capped = names_capped(r["missing_names"])
                if capped:
                    capped_names.append(lab)
                blocked = blocks_verdict(hits, hit_lines, kept) or bool(unbuilt_left) or capped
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
                    # and a directory its patch emptied there whose listing no answer gave: whether
                    # the patch empties the real one too is unknown until it is listed
                    if patches[lab]:
                        rq += [("dir", e) for e in sorted(emptied_unlisted(run_dir, dst, named))]
                    reqs.extend(rq)
                    if lab not in ("base", "gold"):
                        cand_reqs.update(rq)
                    if (patches[lab] and not un and not unbuilt_left and len(kept) < RUNNER_KEPT and not capped
                            and emptied_dir_stall(hit_lines, run_dir, dst, named)):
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
                named |= got["named"]
                acted = bool(new_lines or new_facts or new_listed or got["absent"])
            resolved = sum(1 for v in labels.values() if v["round"] == rnd)  # given a verdict
            rounds.append({"round": rnd, "frac_bytes": disc["frac_bytes"], "lines": disc["lines"],
                           "files": disc["files"], "ran": n_ran, "resolved": resolved,
                           # asked before the runs (ask_unbuilt): the paths, the builds it took,
                           # what the answers disclosed, and the paths the round's build still
                           # lacked
                           "unbuilt_requests": len(pre["asked"]), "unbuilt_sample": pre["asked"][:8],
                           "unbuilt_builds": pre["builds"], "unbuilt_new_lines": pre["lines"],
                           "unbuilt_new_facts": pre["facts"], "unbuilt_known_absent": pre["known_absent"],
                           "unbuilt_left": len(unbuilt_left), "unbuilt_left_sample": unbuilt_left[:8],
                           "patchfail": n_patchfail, "stopped": n_cut, "pending": len(pending),
                           # every run's requests, each counted once however many runs made it
                           "requests": len(set(reqs)), "request_kinds": _kinds(set(reqs)),
                           "request_sample": sorted({str(q) for q in reqs})[:8],
                           # those the candidates' runs made (not base's or gold's), each counted once
                           "candidate_requests": len(cand_reqs), "candidate_request_kinds": _kinds(cand_reqs),
                           "candidate_request_sample": sorted({str(q) for q in cand_reqs})[:8],
                           "whole_file_requests": sorted(gave_up), "emptied_dir_stalls": sorted(emptied),
                           # the runs without a verdict whose missing names reached the runner's 50
                           "names_capped": sorted(capped_names),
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


def _sed_block(raw: bytes) -> list[bytes]:
    """The lines the protocol's ``sed -n '/^sha256:$/,/^$/p' FILE | sed '1d;/^$/d;s/^  //'`` passes
    on: every block from a line ``sha256:`` to the next empty line (or the end of the file), less
    the first line printed (the first block's header), the empty lines, and two leading spaces.
    sed splits on newlines alone, so a carriage return is part of a line: in a record with CRLF
    line ends no line is ``sha256:``, and none is empty."""
    lines = raw.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    printed, inside = [], False
    for ln in lines:
        if inside:
            printed.append(ln)
            inside = ln != b""
        elif ln == b"sha256:":
            printed.append(ln)
            inside = True
    return [ln[2:] if ln.startswith(b"  ") else ln for ln in printed[1:] if ln != b""]


def _unescape(name: bytes) -> bytes | None:
    """A file name of an escaped line as ``sha256sum`` reads it: ``\\\\``, ``\\n`` and ``\\r``
    stand for a backslash, a newline and a carriage return; any other escape, a backslash at the
    end and a NUL make the line one it does not read."""
    out, i = bytearray(), 0
    while i < len(name):
        c = name[i:i + 1]
        if c == b"\0":
            return None
        if c == b"\\":
            nxt = name[i + 1:i + 2]
            if nxt not in (b"\\", b"n", b"r"):
                return None
            out += {b"\\": b"\\", b"n": b"\n", b"r": b"\r"}[nxt]
            i += 2
            continue
        out += c
        i += 1
    return bytes(out)


def _hex64(d: bytes) -> bool:
    return len(d) == 64 and all(c in b"0123456789abcdefABCDEF" for c in d)


def _sha256_entry(s: bytes, bsd: int) -> tuple[tuple[bytes, bytes] | None, int]:
    """The digest and the file name of a line as GNU ``sha256sum -c`` (coreutils 9.4, its
    ``split_3``) reads one, None for one it does not read (it warns and goes on), and its state:
    ``bsd`` is -1 until a line of the usual form is read, then 0 if that line had the type mark (a
    space or ``*``) after the digest's blank, 1 if not (BSD's reversed form, ``<sha256> <name>``,
    whose name then begins at once on every later line, so ``<sha256>  <name>`` names `` <name>``;
    a line of the reversed form after one with the mark is not read). The tagged form is
    ``SHA256 (<name>) = <sha256>``; a backslash first marks an escaped name (``_unescape``)."""
    white = (b" ", b"\t")
    i, n = 0, len(s)
    while s[i:i + 1] in white and i < n:
        i += 1
    escaped = s[i:i + 1] == b"\\"
    i += escaped
    if s.startswith(b"SHA256", i):
        i += 6
        i += s[i:i + 1] == b" "
        if s[i:i + 1] != b"(":
            return None, bsd
        rest = s[i + 1:]
        j = rest.rfind(b")")
        if j < 0:
            return None, bsd
        name = _unescape(rest[:j]) if escaped else rest[:j].split(b"\0", 1)[0]
        if name is None:
            return None, bsd
        k = j + 1
        while rest[k:k + 1] in white and k < len(rest):
            k += 1
        if rest[k:k + 1] != b"=":
            return None, bsd
        k += 1
        while rest[k:k + 1] in white and k < len(rest):
            k += 1
        return ((rest[k:], name) if _hex64(rest[k:]) else None), bsd
    if n - i < 64 + 2 + (s[i:i + 1] == b"\\"):
        return None, bsd
    digest, i = s[i:i + 64], i + 64
    if s[i:i + 1] not in white:
        return None, bsd
    i += 1
    if not _hex64(digest):
        return None, bsd
    if n - i == 1 or s[i:i + 1] not in (b" ", b"*"):
        if bsd == 0:
            return None, bsd
        bsd = 1
    elif bsd != 1:
        bsd = 0
        i += 1
    name = _unescape(s[i:]) if escaped else s[i:].split(b"\0", 1)[0]
    return ((digest, name) if name is not None else None), bsd


def sha256_mismatches(listing: str) -> list[str]:
    """What differs from ``listing``'s hashes, read as the protocol's check reads the freeze record
    (``sed -n '/^sha256:$/,/^$/p' FILE | sed '1d;/^$/d;s/^  //' | sha256sum -c``): the lines of each
    block that starts at a line ``sha256:`` and ends at the next empty line (or at the end of the
    file), less two leading spaces (``_sed_block``; a line outside every block is not read), each
    read as GNU ``sha256sum -c`` reads a line of its standard input (``_sha256_entry``; usually
    ``<sha256>  <path>``): a line that begins with ``#`` is a comment, a carriage return that ends
    a line is dropped, an empty line is skipped, and a line of no form it reads is skipped (with a
    warning, there) but may set the form the later lines are read in, as there. Each file a line
    names, relative to the current directory, must have that hash (in either case); each file
    missing or with another hash is returned with why. A listing with no line read is returned as
    one that checks nothing. The tests check this against ``sed`` and ``sha256sum`` (GNU coreutils
    9.4) on records of many forms; a form they do not cover may be read otherwise."""
    with open(listing, "rb") as fh:
        lines = _sed_block(fh.read())
    out, n, bsd = [], 0, -1
    for ln in lines:
        if ln.startswith(b"#"):
            continue
        ln = ln[:-1] if ln.endswith(b"\r") else ln
        if not ln:
            continue
        entry, bsd = _sha256_entry(ln, bsd)
        if entry is None or entry[1] == b"-":  # ("-" names standard input, which holds the lines)
            continue
        n += 1
        want, path = entry[0].decode().lower(), entry[1]
        shown = path.decode("utf-8", "replace")
        try:
            with open(path, "rb") as f:
                got = hashlib.sha256(f.read()).hexdigest()
        except OSError as ex:
            out.append(f"{shown}: {ex.strerror or ex}")
            continue
        if got != want:
            out.append(f"{shown}: sha256 {got}, not {want}")
    return out if n else [f"{listing}: no line of a sha256 block names a file and its sha256"]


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
                    help="start no task unless every file a line of FILE's sha256 blocks names has "
                         "that hash (each block from a line 'sha256:' to the next empty line, as the "
                         "protocol's sed check reads the freeze record, each line '  <sha256>  <path>' "
                         "read as GNU 'sha256sum -c' reads it)")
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
