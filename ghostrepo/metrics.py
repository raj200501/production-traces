"""Coverage, disclosure and counterfactual-sufficiency metrics for witnessed worlds.

All metrics compare a set of witnessed base lines ``W = {(path, lineno)}`` with ground truth
taken from the real repository at the base commit (used only for scoring).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Iterable, Optional

from .patches import FilePatch

Key = tuple[str, int]


# ------------------------------------------------------------------ task regions
def _py_nodes(src: str):
    tree = ast.parse(src)
    funcs, classes, stmts = [], [], []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            funcs.append((start, node.end_lineno))
        elif isinstance(node, ast.ClassDef):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            classes.append((start, node.end_lineno, node))
    for node in tree.body:
        stmts.append((node.lineno, node.end_lineno))
    return funcs, classes, stmts


def scope_lines(base: list[str], touched: Iterable[int], path: str) -> set[int]:
    """Lines one must read to write a change at ``touched``: the innermost enclosing function
    (with decorators); else the enclosing class-level or module-level statement; else +-2 lines.
    Non-Python files (or unparseable ones) use +-3 lines."""
    n = len(base)
    touched = [t for t in touched if 1 <= t <= max(n, 1)]
    out: set[int] = set()
    nodes = None
    if path.endswith(".py"):
        try:
            nodes = _py_nodes("\n".join(base) + "\n")
        except (SyntaxError, ValueError, RecursionError):
            nodes = None
    for t in touched:
        if nodes is None:
            out.update(range(max(1, t - 3), min(n, t + 3) + 1))
            continue
        funcs, classes, stmts = nodes
        best = None
        for a, b in funcs:
            if a <= t <= b and (best is None or b - a < best[1] - best[0]):
                best = (a, b)
        if best is None:
            for a, b, cnode in classes:
                if a <= t <= b:
                    # a class-level statement inside the class body
                    for st in cnode.body:
                        if st.lineno <= t <= st.end_lineno:
                            best = (st.lineno, st.end_lineno)
                    if best is None:
                        best = (max(1, t - 2), min(n, t + 2))
        if best is None:
            for a, b in stmts:
                if a <= t <= b:
                    best = (a, b)
        if best is None:
            best = (max(1, t - 2), min(n, t + 2))
        out.update(range(best[0], best[1] + 1))
    return out


def hunk_lines(fp: FilePatch, n: int) -> set[int]:
    out: set[int] = set()
    for start, length in fp.hunks:
        if length == 0:
            out.update(range(max(1, start - 2), min(n, start + 3) + 1))
        else:
            out.update(range(start, min(n, start + length - 1) + 1))
    return out


@dataclass
class Region:
    """A set of base lines that a task needs, by tier."""

    files: set[str]
    edit: set[Key]
    hunk: set[Key]
    scope: set[Key]


def task_region(patches: dict[str, FilePatch], base: dict[str, Optional[list[str]]]) -> Region:
    files, edit, hunk, scope = set(), set(), set(), set()
    for path, fp in patches.items():
        if fp.is_new:
            continue
        lines = base.get(path)
        if lines is None:
            continue
        files.add(path)
        n = len(lines)
        tch = {t for t in fp.touched if 1 <= t <= n} or ({n} if n else set())
        edit |= {(path, t) for t in tch}
        hunk |= {(path, t) for t in hunk_lines(fp, n)}
        scope |= {(path, t) for t in scope_lines(lines, tch, path)}
    return Region(files, edit, hunk, scope)


# ------------------------------------------------------------------ metrics
def frac(a: set, b: set) -> Optional[float]:
    if not b:
        return None
    return len(a & b) / len(b)


def coverage(W: set[Key], R: Region, W_files: set[str]) -> dict:
    return {
        "gold_files_any": (len(R.files & W_files) / len(R.files)) if R.files else None,
        "edit_cov": frac(W, R.edit),
        "hunk_cov": frac(W, R.hunk),
        "scope_cov": frac(W, R.scope),
        "edit_full": (R.edit <= W) if R.edit else None,
        "hunk_full": (R.hunk <= W) if R.hunk else None,
        "scope_full": (R.scope <= W) if R.scope else None,
    }


def steps_from_timeline(timeline: list[tuple[int, str, int]]) -> list[set[Key]]:
    """Group a trajectory's witnessed base lines by observation step, in order."""
    steps: dict[int, set[Key]] = {}
    for step, path, ln in timeline:
        steps.setdefault(step, set()).add((path, ln))
    return [steps[s] for s in sorted(steps)]


def prefix_sufficiency(W_src: set[Key], steps_tgt: list[set[Key]]) -> Optional[float]:
    """Fraction of the target trajectory's fact-bearing steps it completes in the source ghost
    before its first observation of a line the ghost does not contain."""
    if not steps_tgt:
        return None
    for k, s in enumerate(steps_tgt):
        if not s <= W_src:
            return k / len(steps_tgt)
    return 1.0
