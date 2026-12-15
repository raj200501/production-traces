"""The startup hooks are one module assembled from several parts. A function defined twice in it is
silently replaced by the later definition, with whatever that one means: two fixes merged side by
side once both defined ``_ghost_rel`` (one cut a path to the root's prefix, the other called
``realpath``), and the probe of a missing path then recursed through the wrapped ``os.lstat``."""

import ast

from ghostrepo.ghost import SITECUSTOMIZE


def _defs(body, out):
    for n in body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.setdefault(n.name, []).append(n.lineno)
        for field in ("body", "orelse", "finalbody"):
            if isinstance(n, (ast.If, ast.Try, ast.With)) and getattr(n, field, None):
                _defs(getattr(n, field), out)
        for h in getattr(n, "handlers", None) or ():
            _defs(h.body, out)
    return out


def test_no_function_or_class_of_the_hooks_is_defined_twice():
    defs = _defs(ast.parse(SITECUSTOMIZE).body, {})
    assert {k: v for k, v in defs.items() if len(v) > 1} == {}
