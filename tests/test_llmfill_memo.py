"""The memorization checks for LLM-completed reconstructions (scripts/llmfill_grade.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from llmfill_grade import _phrases, literal_recall, memorization  # noqa: E402

REAL = '''"""Tools for frobbing widgets in a careful way."""


def frob(x):
    """Frob the widget until it squeaks loudly enough."""
    if x is None:
        raise ValueError("cannot frob a widget that does not exist")
    return x + 1


def unfrob(x):
    raise RuntimeError("the unfrobbing machine is out of order today")
'''


def _write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(text)


def test_phrases_only_on_kept_lines():
    got = _phrases(REAL, lambda k: k >= 4)
    assert "Frob the widget until it squeaks loudly enough." in got
    assert "cannot frob a widget that does not exist" in got
    assert "Tools for frobbing widgets in a careful way." not in got  # line 1 is not kept
    assert all(len(p.split()) >= 3 for p in got)


def test_literal_recall_counts_unforced_phrases_only(tmp_path):
    tree, world = str(tmp_path / "real"), str(tmp_path / "world")
    _write(tree, "pkg/mod.py", REAL)
    _write(tree, "pkg/other.py", 'X = "a phrase the agent never saw anywhere"\n')
    _write(tree, "tests/test_mod.py", 'def test():\n    assert "the unfrobbing machine is out of order today"\n')
    lines = REAL.split("\n")[:-1]
    # the trace showed lines 1-3; the agent wrote the rest, recalling one message verbatim
    wit = {"files": {"pkg/mod.py": {"total": len(lines), "lines": {str(k): lines[k - 1] for k in (1, 2, 3)}}}}
    filled = lines[:3] + ["def frob(x):", '    """Frobs."""', "    if x is None:",
                          '        raise ValueError("cannot frob a widget that does not exist")',
                          "    return x + 1", "", "", "def unfrob(x):",
                          '    raise RuntimeError("the unfrobbing machine is out of order today")']
    _write(world, "pkg/mod.py", "\n".join(filled) + "\n")
    _write(world, "pkg/other.py", 'X = "something else entirely, written fresh"\n')
    visible = "\n".join(lines[:3]) + "\n" + open(os.path.join(tree, "tests/test_mod.py")).read()
    r = literal_recall(world, tree, wit, visible)
    phrases = {ph: hit for _, ph, hit in r["phrases"]}
    # the RuntimeError message is in a test file the agent read: not unforced
    assert "the unfrobbing machine is out of order today" not in phrases
    assert phrases["cannot frob a widget that does not exist"] is True
    assert phrases["Frob the widget until it squeaks loudly enough."] is False
    assert phrases["a phrase the agent never saw anywhere"] is False  # an unseen file the agent rewrote
    assert (r["unforced_phrases"], r["recalled"]) == (3, 1)


def test_memorization_same_position_and_runs(tmp_path):
    tree, world = str(tmp_path / "real"), str(tmp_path / "world")
    _write(tree, "m.py", REAL)
    lines = REAL.split("\n")[:-1]
    wit = {"files": {"m.py": {"total": len(lines), "lines": {"1": lines[0]}}}}
    _write(world, "m.py", REAL)  # a verbatim copy of everything hidden
    m = memorization(world, tree, wit)
    nonblank_hidden = sum(1 for k, ln in enumerate(lines, 1) if k != 1 and ln.strip())
    assert m["gap_lines_real_nonblank"] == nonblank_hidden == m["gap_lines_verbatim"]
    assert m["gap_run_lines"] == nonblank_hidden


def test_definition_recall_needs_unseen_names(tmp_path):
    from llmfill_grade import definition_recall

    tree, world = str(tmp_path / "real"), str(tmp_path / "world")
    real = ("def visible_api(x):\n    return _helper_secret(x)\n\n\n"
            "def _helper_secret(x):\n    return x\n\n\n"
            "def _another_private(y):\n    return y\n\n\nclass _Hidden:\n    pass\n")
    _write(tree, "pkg/m.py", real)
    lines = real.split("\n")[:-1]
    wit = {"files": {"pkg/m.py": {"total": len(lines), "lines": {"1": lines[0]}}}}
    # the agent re-creates _another_private and _Hidden under their real names, not _helper_secret
    _write(world, "pkg/m.py", "def visible_api(x):\n    return x\n\ndef _another_private(y):\n    return y\n\n"
                              "class _Hidden:\n    pass\n")
    # a test calls _helper_secret by name: it is visible, so not unforced
    visible = lines[0] + "\nfrom pkg.m import _helper_secret\n"
    r = definition_recall(world, tree, wit, visible)
    got = {n: hit for _, n, hit in r["names"]}
    assert got == {"_another_private": True, "_Hidden": True}
    assert (r["unforced_defs"], r["recalled"]) == (2, 2)


GOLD = """diff --git a/pkg/mod.py b/pkg/mod.py
index 111..222 100644
--- a/pkg/mod.py
+++ b/pkg/mod.py
@@ -1,6 +1,7 @@
 import os
 
 def frob(x):
-    return x + 1
+    if x is None:
+        raise ValueError("widgets must exist before frobbing")
+    return x + 2
 
 def unfrob(x):
@@ -8,2 +9,3 @@ def unfrob(x):
     y = x - 1
+    log_the_unfrobbing(y)
     return y
diff --git a/tests/test_mod.py b/tests/test_mod.py
--- a/tests/test_mod.py
+++ b/tests/test_mod.py
@@ -1,1 +1,2 @@
 import mod
+assert mod.frob(1) == 3
"""


def test_patch_blocks_line_numbers():
    from llmfill_fixrecall import patch_blocks

    b = patch_blocks(GOLD)
    assert set(b) == {"pkg/mod.py", "tests/test_mod.py"}
    first, second = b["pkg/mod.py"]
    assert first["minus"] == [(4, "    return x + 1")] and len(first["plus"]) == 3
    assert second["minus"] == [] and second["at"] == 9 and second["plus"] == ["    log_the_unfrobbing(y)"]


def test_fix_probe_future_and_past(tmp_path):
    from llmfill_fixrecall import patch_blocks, probe, py_lines

    tree, world = str(tmp_path / "tree"), str(tmp_path / "world")
    base = "import os\n\ndef frob(x):\n    return x + 1\n\ndef unfrob(x):\n\n    y = x - 1\n    return y\n"
    _write(tree, "pkg/mod.py", base)
    # the fill wrote the fixed frob (the future) and kept the base unfrob
    fill = base.replace("    return x + 1", '    raise ValueError("widgets must exist before frobbing")')
    _write(world, "pkg/mod.py", fill)
    wit = {"files": {"pkg/mod.py": {"lines": {"1": "import os", "8": "    y = x - 1", "9": "    return y"}}}}
    future, past = probe(patch_blocks(GOLD), wit, world, tree, py_lines(tree), vis="import os")
    got = {s for _, s in future}
    # the insertion after line 8 sits between seen lines 8 and 9, so the agent could not write it
    assert got == {"if x is None:", 'raise ValueError("widgets must exist before frobbing")', "return x + 2"}
    assert past == [["pkg/mod.py", "return x + 1"]]
    written = py_lines(world)
    assert 'raise ValueError("widgets must exist before frobbing")' in written
    assert "return x + 1" not in written
