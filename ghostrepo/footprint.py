"""Verifier footprint: the smallest set of source lines a repository owner must disclose so that
the statements a test run executed are present and syntactically whole.

Coverage reports the first line of each statement that ran. Disclosing only those lines leaves
broken statements and, worse, turns the code *around* them into gaps that a ghost fills with
raising stubs. So from the executed lines we disclose, per Python file:

* the full span of every executed simple statement;
* for every executed compound statement, its header and the clause headers that hold it together
  (``elif``/``else``/``except``/``finally`` lines), but not unexecuted bodies;
* decorators, and inert statements (docstrings, ``pass``, ``...``, ``global``) inside executed
  blocks, which never produce a line event but whose absence would change what a ghost runs.
"""

from __future__ import annotations

import ast
from typing import Iterable

_BODIES = ("body", "orelse", "finalbody")


def _first_line(node: ast.AST) -> int:
    decos = getattr(node, "decorator_list", None) or []
    return min([d.lineno for d in decos] + [node.lineno])


def _children(node: ast.AST) -> list[ast.stmt]:
    out: list[ast.stmt] = []
    for name in _BODIES:
        out.extend(getattr(node, name, None) or [])
    for h in getattr(node, "handlers", None) or []:
        out.extend(h.body)
    for c in getattr(node, "cases", None) or []:  # match statements (3.10+)
        out.extend(c.body)
    return out


def _span(node: ast.AST) -> set[int]:
    return set(range(_first_line(node), node.end_lineno + 1))


def _inert(node: ast.stmt) -> bool:
    if isinstance(node, (ast.Pass, ast.Global, ast.Nonlocal)):
        return True
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def _is_elif(node: ast.If, src_lines: list[str]) -> bool:
    if len(node.orelse) != 1 or not isinstance(node.orelse[0], ast.If):
        return False
    ln = src_lines[node.orelse[0].lineno - 1].lstrip()
    return ln.startswith("elif")


def disclosed_lines(src: str, executed: Iterable[int]) -> set[int]:
    """Line numbers to disclose for one file, given the lines coverage saw execute."""
    executed = set(executed)
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return set(executed)
    src_lines = src.split("\n")
    out: set[int] = set()

    def ran(node: ast.stmt) -> bool:
        children = _children(node)
        if not children:
            return bool(executed & _span(node))
        hdr_end = max(_first_line(node), children[0].lineno - 1) if children else node.end_lineno
        first = _first_line(node)
        return bool(executed & set(range(first, hdr_end + 1))) or any(ran(c) for c in children)

    def glue(node: ast.stmt) -> set[int]:
        """Lines of a compound statement that belong to no child statement."""
        s = _span(node)
        for c in _children(node):
            s -= _span(c)
        return s

    def visit_block(stmts: list[ast.stmt], block_ran: bool) -> None:
        for node in stmts:
            visit(node, block_ran)

    def visit(node: ast.stmt, block_ran: bool) -> None:
        children = _children(node)
        if not children:
            if ran(node) or (block_ran and _inert(node)):
                out.update(_span(node))
            return
        if not ran(node):
            return
        out.update(glue(node))
        # a function or class docstring and other inert statements are part of the definition
        if isinstance(node, ast.If) and _is_elif(node, src_lines):
            elif_node = node.orelse[0]
            visit_block(node.body, True)
            # keep the elif chain's headers so an untaken branch stays a branch in the ghost
            visit_elif(elif_node)
            return
        for name in _BODIES:
            visit_block(getattr(node, name, None) or [], True)
        for h in getattr(node, "handlers", None) or []:
            visit_block(h.body, True)
        for c in getattr(node, "cases", None) or []:
            visit_block(c.body, True)

    def visit_elif(node: ast.If) -> None:
        out.update(glue(node))
        visit_block(node.body, True)
        if _is_elif(node, src_lines):
            visit_elif(node.orelse[0])
        else:
            visit_block(node.orelse, True)

    visit_block(tree.body, True)
    return {k for k in out if 1 <= k <= len(src_lines)}


def layout_lines(src: str) -> set[int]:
    """Module-level lines that belong to no statement: blank lines and comments between
    top-level definitions.

    A ghost cannot tell an unwitnessed blank line after a function's last statement from an
    unwitnessed statement, so it ends the function with a raise there. A function that simply
    falls off its end then raises in the ghost. Disclosing where top-level statements end (as
    blank lines, never the comments' text) costs nothing and removes that failure, so footprint
    regimes include it. Lines inside a compound statement's span are already disclosed as glue."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return set()
    n = len(src.split("\n"))
    covered: set[int] = set()
    for node in tree.body:
        covered |= _span(node)
    return {k for k in range(1, n + 1) if k not in covered}


def function_lines(src: str, executed: Iterable[int]) -> set[int]:
    """Function-level footprint: :func:`disclosed_lines` plus the whole span of every function
    whose body ran. A candidate patch that takes another branch of a function the tests call
    then finds that branch present; functions the tests never entered stay undisclosed."""
    executed = set(executed)
    out = disclosed_lines(src, executed)
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return out
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            if executed & set(range(node.body[0].lineno, node.end_lineno + 1)):
                out |= _span(node)
    n = len(src.split("\n"))
    return {k for k in out if 1 <= k <= n}
