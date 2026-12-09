"""Grade candidate patches in LLM-completed reconstructions (see llmfill_prepare.py).

Writes OUT_DIR/<iid>.json with a regime ``llm_fill_f0`` in the same format as dyn_run.py, plus how
much of the filled code matches the real repository line for line (a memorization check).

Usage: python scripts/llmfill_grade.py TASKS_DIR DYN_OUT_DIR PKG_DIR OUT_DIR [--only IID ...]
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import shutil

from dyn_run import classify, git_apply, is_text_file, is_verifier, patch_paths, read_lines, restore_from
from ghostrepo.ghost import STUB_SRC, apply_patch_edits, build_python_file
from ghostrepo.runner import TaskEnv, copytree

from common import REPOS

GAP = "#@GAP"
UNSEEN = "#@UNSEEN"


def finalize_world(world: str, dst: str, tree: str, manifest: list[str]) -> dict:
    """Copy the filled world, reset test files to their real base versions, and make any marker
    the agent left behind loud (the same way a ghost fills a gap)."""
    copytree(world, dst)
    st = {"gap_left": 0, "unseen_left": 0, "unparsable": 0}
    for p in manifest:  # rule 5: the verifier is not the agent's to edit
        if is_verifier(p):
            restore_from(dst, tree, {p})
    for dp, dns, fns in os.walk(dst):
        for fn in fns:
            fp = os.path.join(dp, fn)
            if not fn.endswith(".py") or is_verifier(os.path.relpath(fp, dst)):
                continue
            src = open(fp, encoding="utf-8", errors="replace").read()
            if src.strip() == UNSEEN:
                st["unseen_left"] += 1
                open(fp, "w").write("" if fn == "__init__.py" else STUB_SRC)
                continue
            lines = src.split("\n")
            if lines and lines[-1] == "":
                lines = lines[:-1]
            if any(ln.strip() == GAP for ln in lines):
                st["gap_left"] += sum(1 for ln in lines if ln.strip() == GAP)
                known = {k + 1: ln for k, ln in enumerate(lines) if ln.strip() != GAP}
                out, kind = build_python_file(known, len(lines))
                open(fp, "w").write(out if out is not None else STUB_SRC)
                continue
            try:
                compile(src, fp, "exec", dont_inherit=True)
            except SyntaxError:
                st["unparsable"] += 1
    return st


def memorization(world: str, tree: str, wit: dict) -> dict:
    """Of the real non-blank lines the trace never showed, how many did the agent write verbatim
    at the same position (files with gaps), or anywhere in the file (files never shown)?"""
    same_pos = tot_pos = 0
    for p, info in wit["files"].items():
        rp, fp = os.path.join(tree, p), os.path.join(world, p)
        if not os.path.exists(rp) or not os.path.exists(fp):
            continue
        real = read_lines(rp)
        got = read_lines(fp)
        seen = {int(k) for k in info["lines"]}
        for k, ln in enumerate(real, 1):
            if k in seen or not ln.strip():
                continue
            tot_pos += 1
            if k <= len(got) and got[k - 1].strip() == ln.strip():
                same_pos += 1
    return {"gap_lines_real_nonblank": tot_pos, "gap_lines_verbatim": same_pos,
            "verbatim_frac": same_pos / max(1, tot_pos)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("dyn_out")
    ap.add_argument("pkg_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--name", default="llm_fill_f0")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    for iid in sorted(os.listdir(a.pkg_dir)):
        pkg = os.path.join(a.pkg_dir, iid)
        if not os.path.isdir(pkg) or (a.only and iid not in a.only):
            continue
        res_main = json.load(open(os.path.join(a.dyn_out, iid + ".json")))
        with open(os.path.join(a.tasks_dir, iid + ".pkl"), "rb") as fh:
            t = pickle.load(fh)
        meta = t["meta"]
        patches = {tr["patch_hash"]: tr["patch"] for tr in t["trajs"] if tr["patch_hash"]}
        env = TaskEnv(pkg, os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git"), meta["base_commit"])
        tree = env.tree
        env.scrub_editable()  # idempotent; packages built before the scrub existed get it here
        manifest = env.checkout()
        wit = json.load(open(os.path.join(pkg, ".ghost", "witnessed.json")))
        work = os.path.join(pkg, "grade")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        tp_tree = os.path.join(work, "real_tp")
        copytree(tree, tp_tree)
        git_apply(tp_tree, meta["test_patch"])
        tp_paths = patch_paths(meta["test_patch"])
        filled = os.path.join(work, "filled")
        fstats = finalize_world(os.path.join(pkg, "world"), filled, tree, manifest)
        # the same non-source assets every regime gets
        for p in manifest:
            s = os.path.join(tree, p)
            if not is_verifier(p) and os.path.isfile(s) and not is_text_file(s):
                d = os.path.join(filled, p)
                os.makedirs(os.path.dirname(d) or filled, exist_ok=True)
                shutil.copy2(s, d)
        mem = memorization(os.path.join(pkg, "world"), tree, wit)
        REQ = res_main["REQ_F2P"] + res_main["REQ_P2P"]
        known = set(meta["FAIL_TO_PASS"]) | set(meta["PASS_TO_PASS"])
        test_files = sorted({x.split("::")[0] for x in known if os.path.exists(os.path.join(tp_tree, x.split("::")[0]))})
        gold_secs = max(res_main["real_gold"]["secs"], res_main["real_base"]["secs"], 1.0)
        timeout = max(60.0, 4 * gold_secs + 30)
        run_dir = os.path.join(work, "run")
        reg = {"disclosure": res_main["regimes"]["trace_f0"]["disclosure"], "build": fstats,
               "memorization": mem, "runs": {}}
        labels = [("base", ""), ("gold", meta["patch"])] + [(c["hash"], patches[c["hash"]]) for c in res_main["candidates"]]
        for label, patch in labels:
            shutil.rmtree(run_dir, ignore_errors=True)
            copytree(filled, run_dir)
            ok = True
            if patch:
                try:
                    apply_patch_edits(run_dir, patch, skip=frozenset(tp_paths))
                except Exception:
                    ok = False
            restore_from(run_dir, tp_tree, tp_paths)
            r = env.run_tests(run_dir, test_files, known, timeout=timeout)
            reg["runs"][label] = {"status": {x: r["status"].get(x, "MISSING") for x in REQ},
                                  "verdict": all(r["status"].get(x) == "PASSED" for x in REQ),
                                  "applied": ok, "secs": r["secs"], "rc": r["rc"], "tags": classify(r["tail"]),
                                  "hits": r["hits"], "hit_examples": r["hit_examples"][:3]}
            if r["hits"].get("leak"):
                raise SystemExit(f"{iid}/{label}: the run touched the real checkout: {r['hit_examples']}")
            if label == "gold" and not reg["runs"][label]["verdict"]:
                reg["gold_tail"] = r["tail"][-1500:]
        out = {k: res_main[k] for k in ("instance_id", "repo", "REQ_F2P", "REQ_P2P", "discriminative",
                                        "candidates", "sources", "W_bytes")}
        out["stage"] = "done"
        out["regimes"] = {a.name: reg}
        with open(os.path.join(a.out_dir, iid + ".json"), "w") as fh:
            json.dump(out, fh)
        n = len(res_main["candidates"])
        fa = sum(1 for c in res_main["candidates"] if reg["runs"][c["hash"]]["verdict"] and not c["real"])
        fr = sum(1 for c in res_main["candidates"] if not reg["runs"][c["hash"]]["verdict"] and c["real"])
        print(f"{iid}: gold={reg['runs']['gold']['verdict']} base={reg['runs']['base']['verdict']} FA={fa} FR={fr} n={n} "
              f"verbatim={mem['verbatim_frac']:.2f} {fstats}", flush=True)
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(tree, ignore_errors=True)  # never leave the answer key inside a package


if __name__ == "__main__":
    main()
