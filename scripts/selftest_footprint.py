"""Self-test: does a verifier footprint always become a ghost file that parses without repair?

For real Python files at their base commits, simulate what coverage would report (module- and
class-level statements execute at import; a random half of functions are called, taking the
first branch of each ``if`` and the body of each ``try``), turn it into disclosed lines, build
the ghost file and check that every disclosed line survives (no demotion) and that the ghost
keeps the real file's line numbering.

Usage: python scripts/selftest_footprint.py [N_FILES]
"""

from __future__ import annotations

import ast
import json
import random
import sys
import warnings

from common import REPOS

from ghostrepo.footprint import disclosed_lines
from ghostrepo.ghost import build_python_file
from ghostrepo.gitrepo import RepoStore, split_lines

warnings.filterwarnings("ignore")


def simulate(tree: ast.Module, rng: random.Random) -> set[int]:
    ex: set[int] = set()

    def first(n):
        decos = getattr(n, "decorator_list", None) or []
        return min([d.lineno for d in decos] + [n.lineno])

    def block(stmts, calling: bool):
        for n in stmts:
            if isinstance(n, (ast.Expr,)) and isinstance(n.value, ast.Constant):
                continue  # docstrings produce no line events
            if isinstance(n, (ast.Pass, ast.Global, ast.Nonlocal)):
                continue
            ex.add(first(n))
            ex.add(n.lineno)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if rng.random() < 0.5:
                    block(n.body, True)
            elif isinstance(n, ast.ClassDef):
                block(n.body, calling)
            elif isinstance(n, ast.If):
                if rng.random() < 0.5:
                    block(n.body, calling)
                else:
                    block(n.orelse, calling)
            elif isinstance(n, ast.Try):
                block(n.body, calling)
                if n.handlers and rng.random() < 0.2:
                    block(n.handlers[0].body, calling)
                else:
                    block(n.orelse, calling)
                block(n.finalbody, calling)
            elif isinstance(n, (ast.For, ast.While, ast.With, ast.AsyncFor, ast.AsyncWith)):
                block(n.body, calling)
            if isinstance(n, (ast.Return, ast.Raise)) and calling:
                return

    block(tree.body, False)
    return ex


def main() -> None:
    n_files = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    inst = json.load(open("results/instances.json"))
    store = RepoStore(REPOS)
    rng = random.Random(0)
    rng.shuffle(inst)
    stats = {"files": 0, "clean": 0, "repaired": 0, "stub": 0, "lines": 0, "kept": 0}
    bad = []
    for d in inst:
        if stats["files"] >= n_files:
            break
        if not d.get("fetched"):
            continue
        paths = [p for p in store.ls_tree(d["repo"], d["base_commit"]) if p.endswith(".py")]
        rng.shuffle(paths)
        blobs = store.read_many(d["repo"], d["base_commit"], paths[:8])
        for p, b in blobs.items():
            if b is None:
                continue
            lines = split_lines(b)
            src = "\n".join(lines) + "\n"
            try:
                tree = ast.parse(src)
            except (SyntaxError, ValueError):
                continue
            ex = simulate(tree, rng)
            keep = disclosed_lines(src, ex)
            wl = {k: lines[k - 1] for k in keep if k <= len(lines)}
            if not wl:
                continue
            out, kind = build_python_file(wl, len(lines))
            kept = build_python_file.last_kept
            stats["files"] += 1
            stats["lines"] += len(wl)
            stats["kept"] += kept
            if out is None:
                stats["stub"] += 1
                bad.append((d["repo"], p, "stub"))
            elif kept < len(wl):
                stats["repaired"] += 1
                bad.append((d["repo"], p, f"kept {kept}/{len(wl)}"))
            else:
                stats["clean"] += 1
                got = out.split("\n")
                assert all(got[k - 1] == v for k, v in wl.items()), (d["repo"], p)
    stats["clean_frac"] = stats["clean"] / max(1, stats["files"])
    stats["kept_frac"] = stats["kept"] / max(1, stats["lines"])
    print(json.dumps(stats, indent=1))
    for b in bad[:25]:
        print(b)


if __name__ == "__main__":
    main()
