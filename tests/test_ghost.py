import ast

from ghostrepo.footprint import disclosed_lines
from ghostrepo.ghost import (
    _closers,
    apply_edits,
    build_python_file,
    line_origins,
    split_patch_ops,
)

PATCH = """diff --git a/f.py b/f.py
--- a/f.py
+++ b/f.py
@@ -2,3 +2,4 @@
 b
-c
+C
+C2
 d
@@ -5,0 +7,1 @@
+f
"""


def test_apply_edits_keeps_target_context():
    hunks = split_patch_ops(PATCH)["f.py"]["hunks"]
    assert apply_edits("a\nb\nc\nd\ne\n", hunks) == "a\nb\nC\nC2\nd\ne\nf\n"
    # context lines come from the target, never from the patch
    assert apply_edits("a\nB?\nc\nD?\ne\n", hunks) == "a\nB?\nC\nC2\nD?\ne\nf\n"


def test_line_origins():
    hunks = split_patch_ops(PATCH)["f.py"]["hunks"]
    assert line_origins(5, hunks) == [1, 2, None, None, 4, 5, None]


def test_closers():
    assert _closers('def f():\n    """doc\n') == '"""'
    assert _closers("x = foo(1,\n  [2,\n") == "])"


def test_gap_before_clause_header_stays_in_branch():
    lines = {1: "def f(x):", 2: "    if x:", 3: "        a = 1", 6: "    else:", 7: "        a = 2", 8: "    return a"}
    src, kind = build_python_file(lines, 8)
    assert kind == "filled" and build_python_file.last_kept == len(lines)
    out = src.split("\n")
    assert out[3].startswith("        raise __GhostGap__")  # inside the if-branch, not at its level
    ast.parse(src)


def test_unwitnessed_function_tail_raises():
    lines = {1: "def f(x):", 2: '    """doc', 3: "    more", 10: "def g():", 11: "    return 1"}
    src, kind = build_python_file(lines, 11)
    assert kind == "filled" and build_python_file.last_kept == len(lines)
    ns = {}
    exec(compile("class __GhostGap__(BaseException): pass\n" + "\n" * 0, "<p>", "exec"), ns)
    exec(compile(src, "<ghost>", "exec"), ns)
    try:
        ns["f"](1)
        raised = False
    except BaseException as ex:  # noqa: B902
        raised = type(ex).__name__ == "__GhostGap__"
    assert raised, "a function whose body was never witnessed must not return silently"
    assert ns["g"]() == 1


def test_comment_after_colon_opens_block():
    lines = {1: "try:", 2: "    import yaml", 3: "except ImportError:  # pragma: no cover", 5: "else:", 6: "    ok = True"}
    src, kind = build_python_file(lines, 6)
    assert kind == "filled" and build_python_file.last_kept == len(lines)


def test_footprint_keeps_glue_and_docstrings():
    src = '''def f(x):
    """doc"""
    if x:
        return 1
    elif x is None:
        return 2
    else:
        return 3
'''
    keep = disclosed_lines(src, {1, 3, 4})
    # def header, docstring, if header, taken branch, and the elif/else headers that hold it together
    assert {1, 2, 3, 4, 5, 7} <= keep
    assert 6 not in keep and 8 not in keep
    lines = src.split("\n")
    ghost, kind = build_python_file({k: lines[k - 1] for k in keep}, len(lines) - 1)
    assert build_python_file.last_kept == len(keep)
    ast.parse(ghost)
