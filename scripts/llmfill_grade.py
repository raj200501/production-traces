"""Grade candidate patches in LLM-completed reconstructions (see llmfill_prepare.py).

Writes OUT_DIR/<iid>.json with a regime ``llm_fill_f0`` in the same format as dyn_run.py, plus how
much of the filled code matches the real repository line for line (a memorization check).

Usage: python scripts/llmfill_grade.py TASKS_DIR DYN_OUT_DIR PKG_DIR OUT_DIR [--only IID ...]
"""

from __future__ import annotations

import argparse
import ast
import difflib
import glob
import io
import json
import os
import pickle
import re
import shutil
import subprocess
import sys
import tokenize

from dyn_run import (classify, git_apply, is_text_file, is_verifier, leak_records, patch_paths, read_lines,
                     restore_from, tp_skip)
from ghostrepo.ghost import INIT_STUB_SRC, STUB_SRC, PatchFailed, apply_patch_edits, build_python_file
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
                open(fp, "w").write(INIT_STUB_SRC if fn == "__init__.py" else STUB_SRC)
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


def _distinctive(s: str) -> bool:
    """A stripped line long enough that writing it verbatim by chance is unlikely."""
    return len(s) >= 12 and not s.startswith("#")


def _runs(real: list[str], got: list[str]) -> int:
    """Real lines inside verbatim runs of at least 3 consecutive lines (2 of them distinctive) that
    the agent's file reproduces in order: recall rather than inference."""
    sm = difflib.SequenceMatcher(None, real, got, autojunk=False)
    return sum(b.size for b in sm.get_matching_blocks()
               if b.size >= 3 and sum(_distinctive(x) for x in real[b.a:b.a + b.size]) >= 2)


def memorization(world: str, tree: str, wit: dict) -> dict:
    """How much of the code the trace never showed did the agent write verbatim?

    Files with gaps: hidden non-blank real lines written at the same position; distinctive hidden
    lines found anywhere in the agent's file but not among the lines the trace showed (copying a
    visible line is not recall); hidden lines inside verbatim runs. Files the trace never showed
    (stubs the agent rewrote, files it created): distinctive real lines found anywhere in the
    agent's file, and lines inside verbatim runs."""
    same_pos = tot_pos = dist = dist_any = run_gap = 0
    for p, info in wit["files"].items():
        rp, fp = os.path.join(tree, p), os.path.join(world, p)
        if not os.path.exists(rp) or not os.path.exists(fp):
            continue
        real = read_lines(rp)
        got = read_lines(fp)
        seen = {int(k) for k in info["lines"]}
        shown = {ln.strip() for k, ln in enumerate(real, 1) if k in seen}
        got_set = {ln.strip() for ln in got}
        hidden = []
        for k, ln in enumerate(real, 1):
            s = ln.strip()
            if k in seen or not s:
                continue
            hidden.append(s)
            tot_pos += 1
            if k <= len(got) and got[k - 1].strip() == s:
                same_pos += 1
            if _distinctive(s) and s not in shown:
                dist += 1
                dist_any += s in got_set
        run_gap += _runs(hidden, [ln.strip() for ln in got if ln.strip()])
    un_files = un_dist = un_dist_any = un_lines = run_un = 0
    for dp, dns, fns in os.walk(world):
        for fn in fns:
            fp = os.path.join(dp, fn)
            p = os.path.relpath(fp, world)
            if not fn.endswith(".py") or p in wit["files"] or is_verifier(p):
                continue
            rp = os.path.join(tree, p)
            if not os.path.isfile(rp):
                continue  # a file the real repository does not have
            real = [ln.strip() for ln in read_lines(rp) if ln.strip()]
            got = [ln.strip() for ln in read_lines(fp) if ln.strip()]
            got_set = set(got)
            un_files += 1
            un_lines += len(real)
            for s in real:
                if _distinctive(s):
                    un_dist += 1
                    un_dist_any += s in got_set
            run_un += _runs(real, got)
    return {"gap_lines_real_nonblank": tot_pos, "gap_lines_verbatim": same_pos,
            "verbatim_frac": same_pos / max(1, tot_pos),
            "gap_distinctive": dist, "gap_distinctive_anywhere": dist_any, "gap_run_lines": run_gap,
            "unseen_files": un_files, "unseen_lines_real_nonblank": un_lines, "unseen_distinctive": un_dist,
            "unseen_distinctive_anywhere": un_dist_any, "unseen_run_lines": run_un}


def _phrases(src: str, keep_line) -> set[str]:
    """Natural-language phrases inside the string literals of ``src`` that start on a line
    ``keep_line`` accepts: each line of a literal with at least 3 words and 15 characters."""
    out = set()
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return out
    for tok in toks:
        if tok.type != tokenize.STRING or not keep_line(tok.start[0]):
            continue
        body = tok.string.lstrip("rRbBuUfF")
        q = body[:3] if body[:3] in ('"""', "'''") else body[:1]
        body = body[len(q):-len(q)] if len(body) >= 2 * len(q) else ""
        for ln in body.split("\\n" if "\n" not in body else "\n"):
            s = " ".join(ln.split())
            if len(s) >= 15 and len(s.split()) >= 3:
                out.add(s)
    return out


def _hidden_files(world: str, tree: str, wit: dict):
    """(path, real source, line filter) for every non-test Python file of the real tree that the
    agent had reason to write: files with gaps (their hidden lines) and files the trace knew of but
    never showed, or that the agent created (all lines)."""
    for dp, dns, fns in os.walk(tree):
        dns[:] = [x for x in dns if x not in (".git", "__pycache__")]
        for fn in fns:
            fp = os.path.join(dp, fn)
            p = os.path.relpath(fp, tree)
            if not fn.endswith(".py") or is_verifier(p):
                continue
            if p in wit["files"]:
                seen = {int(k) for k in wit["files"][p]["lines"]}
                keep = lambda k, seen=seen: k not in seen
            elif os.path.exists(os.path.join(world, p)):
                keep = lambda k: True
            else:
                continue
            yield p, open(fp, encoding="utf-8", errors="replace").read(), keep


def literal_recall(world: str, tree: str, wit: dict, visible_text: str) -> dict:
    """Memorization test that inference cannot pass: phrases in string literals (messages,
    docstrings) on lines the trace never showed, that appear nowhere the agent could have read
    them (the lines the trace showed, the test files, the task text), and that the agent's files
    nonetheless contain verbatim."""
    vis = " ".join(visible_text.split())
    agent = []
    for dp, dns, fns in os.walk(world):
        for fn in fns:
            if fn.endswith(".py"):
                agent.append(" ".join(open(os.path.join(dp, fn), encoding="utf-8", errors="replace").read().split()))
    agent_text = "\n".join(agent)
    unforced, recalled, examples, phrases = 0, 0, [], []
    for p, src, keep in _hidden_files(world, tree, wit):
        for ph in _phrases(src, keep):
            if ph in vis:
                continue
            unforced += 1
            hit = ph in agent_text
            phrases.append([p, ph, hit])
            if hit:
                recalled += 1
                if len(examples) < 5:
                    examples.append(f"{p}: {ph[:80]}")
    return {"unforced_phrases": unforced, "recalled": recalled, "recall_frac": recalled / max(1, unforced),
            "examples": examples, "phrases": phrases}


def definition_recall(world: str, tree: str, wit: dict, visible_text: str) -> dict:
    """Memorization test on code structure: functions and classes defined on lines the trace never
    showed, whose names appear nowhere the agent could read them (so no test or visible line calls
    them), and which the agent's files define under the same name. Dunder names are left out."""
    agent = []
    for dp, dns, fns in os.walk(world):
        for fn in fns:
            if fn.endswith(".py"):
                agent.append(open(os.path.join(dp, fn), encoding="utf-8", errors="replace").read())
    agent_defs = set(re.findall(r"(?m)^\s*(?:async\s+def|def|class)\s+([A-Za-z_]\w*)", "\n".join(agent)))
    vis_words = set(re.findall(r"[A-Za-z_]\w*", visible_text))
    names, hits = [], 0
    for p, src, keep in _hidden_files(world, tree, wit):
        try:
            tree_ast = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree_ast):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            n = node.name
            if not keep(node.lineno) or n in vis_words or (n.startswith("__") and n.endswith("__")):
                continue
            hit = n in agent_defs
            names.append([p, n, hit])
            hits += hit
    return {"unforced_defs": len(names), "recalled": hits, "recall_frac": hits / max(1, len(names)),
            "names": names}


def visible_material(pkg: str, tree: str, wit: dict, manifest: list[str]) -> str:
    """Everything the fill agent was shown: the lines the trace showed, the test files whole,
    the task text, and the project's own metadata in its environment (a README can sit there)."""
    parts = [ln for info in wit["files"].values() for ln in info["lines"].values()]
    for p in manifest:
        fp = os.path.join(tree, p)
        if is_verifier(p) and os.path.isfile(fp) and is_text_file(fp):
            parts.append(open(fp, encoding="utf-8", errors="replace").read())
    task = os.path.join(pkg, "TASK.md")
    if os.path.exists(task):
        parts.append(open(task, encoding="utf-8", errors="replace").read())
    for md in glob.glob(os.path.join(pkg, "venv", "lib", "python*", "site-packages", "*.dist-info", "METADATA")):
        txt = open(md, encoding="utf-8", errors="replace").read()
        if "Home-page" in txt or "Project-URL" in txt:
            parts.append(txt)
    return "\n".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("dyn_out")
    ap.add_argument("pkg_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--name", default="llm_fill_f0")
    ap.add_argument("--allow-partial", action="store_true",
                    help="grade fills that left markers (they become ghost fills); skipped by default")
    ap.add_argument("--memo-only", action="store_true",
                    help="only the memorization checks (no tests, no audit result needed)")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    for iid in sorted(os.listdir(a.pkg_dir)):
        pkg = os.path.join(a.pkg_dir, iid)
        if not os.path.isdir(os.path.join(pkg, "world")) or (a.only and iid not in a.only):
            continue
        if a.memo_only:
            with open(os.path.join(a.tasks_dir, iid + ".pkl"), "rb") as fh:
                meta = pickle.load(fh)["meta"]
            work = os.path.join(a.out_dir, "_memo_" + iid)
            shutil.rmtree(work, ignore_errors=True)
            env = TaskEnv(work, os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git"), meta["base_commit"])
            manifest = env.checkout()
            wit = json.load(open(os.path.join(pkg, ".ghost", "witnessed.json")))
            world = os.path.join(pkg, "world")
            mem = memorization(world, env.tree, wit)
            vis = visible_material(pkg, env.tree, wit, manifest)
            mem["literal"] = literal_recall(world, env.tree, wit, vis)
            mem["defs"] = definition_recall(world, env.tree, wit, vis)
            with open(os.path.join(a.out_dir, iid + ".memo.json"), "w") as fh:
                json.dump(mem, fh)
            lit = mem["literal"]
            print(f"{iid}: verbatim={mem['verbatim_frac']:.2f} gap_any={mem['gap_distinctive_anywhere']}/"
                  f"{mem['gap_distinctive']} unseen_any={mem['unseen_distinctive_anywhere']}/{mem['unseen_distinctive']} "
                  f"literal={lit['recalled']}/{lit['unforced_phrases']} "
                  f"defs={mem['defs']['recalled']}/{mem['defs']['unforced_defs']}", flush=True)
            shutil.rmtree(work, ignore_errors=True)
            continue
        res_path = os.path.join(a.dyn_out, iid + ".json")
        if not os.path.exists(res_path):
            print(f"{iid}: skipped, no audit result", flush=True)
            continue
        res_main = json.load(open(res_path))
        if not res_main.get("candidates"):
            print(f"{iid}: skipped, the audit graded no candidates (stage {res_main.get('stage')})", flush=True)
            continue
        # the agent's own rule check: visible lines untouched, line counts kept, nothing left unfilled
        chk = subprocess.run([sys.executable, "-I", os.path.join(pkg, "check.py")], capture_output=True,
                             text=True, timeout=300)
        rules = {"ok": chk.returncode == 0, "report": chk.stdout[-1500:]}
        unfinished = "markers left" in chk.stdout or "still '#@UNSEEN'" in chk.stdout
        if unfinished and not a.allow_partial:
            print(f"{iid}: skipped, the fill is unfinished: {chk.stdout.strip().splitlines()[-1]}", flush=True)
            continue
        with open(os.path.join(a.tasks_dir, iid + ".pkl"), "rb") as fh:
            t = pickle.load(fh)
        meta = t["meta"]
        patches = {tr["patch_hash"]: tr["patch"] for tr in t["trajs"] if tr["patch_hash"]}
        env = TaskEnv(pkg, os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git"), meta["base_commit"])
        tree = env.tree
        manifest = env.checkout()
        # The same dependency set the audit graded in: its resolution date and the packages it
        # added after a failed run. The agent's venv was built before the audit chose either.
        venv_log = []
        ex = res_main.get("exclude_newer")
        if ex and env.exclude_newer != ex:
            env.reset_venv(ex)
            venv_log.append(f"rebuilt as of {ex}")
            if not env.install():
                print(f"{iid}: skipped, cannot rebuild the audit's environment", flush=True)
                shutil.rmtree(tree, ignore_errors=True)
                continue
        extra = [d for d in res_main.get("extra_packages") or [] if d]
        if extra:
            env.add_packages(extra)
            venv_log.append("added " + " ".join(extra))
        env.scrub_editable()  # idempotent; packages built before the scrub existed get it here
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
        vis = visible_material(pkg, tree, wit, manifest)
        mem["literal"] = literal_recall(os.path.join(pkg, "world"), tree, wit, vis)
        mem["defs"] = definition_recall(os.path.join(pkg, "world"), tree, wit, vis)
        REQ = res_main["REQ_F2P"] + res_main["REQ_P2P"]
        known = set(meta["FAIL_TO_PASS"]) | set(meta["PASS_TO_PASS"])
        test_files = sorted({x.split("::")[0] for x in known if os.path.exists(os.path.join(tp_tree, x.split("::")[0]))})
        gold_secs = max(res_main["real_gold"]["secs"], res_main["real_base"]["secs"], 1.0)
        timeout = max(60.0, 4 * gold_secs + 30)
        run_dir = os.path.join(work, "run")
        # Does this environment reproduce the audit's real verdicts? If not, a disagreement below
        # could come from the environment rather than from the fill.
        real_check = {}
        for label, patch in (("base", ""), ("gold", meta["patch"])):
            shutil.rmtree(run_dir, ignore_errors=True)
            copytree(tree, run_dir)
            if patch:
                git_apply(run_dir, patch)
            restore_from(run_dir, tp_tree, tp_paths)
            r = env.run_tests(run_dir, test_files, known, timeout=timeout)
            want = res_main["real_" + label]["status"]
            diff = [x for x in REQ if r["status"].get(x, "MISSING") != want.get(x, "MISSING")]
            # a run that read the real checkout (a leak) does not show what this environment gives
            real_check[label] = {"match": not diff and not r["hits"].get("leak"), "differs": diff[:10],
                                 "leak": leak_records(r)}
        reg = {"disclosure": res_main["regimes"]["trace_f0"]["disclosure"], "build": fstats,
               "memorization": mem, "rules": rules, "venv": venv_log, "real_check": real_check, "runs": {}}
        labels = [("base", ""), ("gold", meta["patch"])] + [(c["hash"], patches[c["hash"]]) for c in res_main["candidates"]]
        for label, patch in labels:
            shutil.rmtree(run_dir, ignore_errors=True)
            copytree(filled, run_dir)
            failed = None
            if patch:
                try:
                    apply_patch_edits(run_dir, patch, skip=tp_skip(tp_tree, tp_paths))
                except PatchFailed as ex:
                    failed = str(ex)
            restore_from(run_dir, tp_tree, tp_paths)
            r = env.run_tests(run_dir, test_files, known, timeout=timeout, patchfail=failed)
            reg["runs"][label] = {"status": {x: r["status"].get(x, "MISSING") for x in REQ},
                                  "verdict": all(r["status"].get(x) == "PASSED" for x in REQ),
                                  "applied": failed is None, "secs": r["secs"], "rc": r["rc"],
                                  "tags": classify(r["tail"]),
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
        rc_ok = all(v["match"] for v in real_check.values())
        print(f"{iid}: gold={reg['runs']['gold']['verdict']} base={reg['runs']['base']['verdict']} FA={fa} FR={fr} n={n} "
              f"real_env_match={rc_ok} rules_ok={rules['ok']} verbatim={mem['verbatim_frac']:.2f} "
              f"gap_any={mem['gap_distinctive_anywhere']}/{mem['gap_distinctive']} "
              f"unseen_any={mem['unseen_distinctive_anywhere']}/{mem['unseen_distinctive']} {fstats}", flush=True)
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(tree, ignore_errors=True)  # never leave the answer key inside a package


if __name__ == "__main__":
    main()
