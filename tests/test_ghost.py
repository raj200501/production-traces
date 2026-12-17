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


def test_gap_before_clause_header_traps_both_branches():
    """Two unwitnessed lines before a witnessed ``else`` may end the if-branch and hold a new
    ``if y: ...`` that the else belongs to. Pairing the else with the witnessed ``if`` would send
    ``f(False)`` down the else branch silently; a trap the else hangs on makes both paths loud."""
    import pytest
    lines = {1: "def f(x):", 2: "    if x:", 3: "        a = 1", 6: "    else:", 7: "        a = 2", 8: "    return a"}
    src, kind = build_python_file(lines, 8)
    assert kind == "filled" and build_python_file.last_kept == len(lines)
    assert src.split("\n")[3] == "    if __ghost_gap__(4): pass"
    ns = _exec_ghost(src)
    for x in (True, False):
        with pytest.raises(BaseException) as ei:
            ns["f"](x)
        assert type(ei.value).__name__ == "__GhostGap__"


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


def _known(src: str, drop) -> tuple[dict, int]:
    rl = src.split("\n")[:-1]
    return {k + 1: t for k, t in enumerate(rl) if k + 1 not in set(drop)}, len(rl)


def test_gap_before_deeper_line_recovers_missing_header():
    # the gap is an ``if`` header: the lines below it and the ``else`` must survive
    src = ("def f(xs):\n    t = 0\n    for x in xs:\n        if x:\n            t += 1\n"
           "        else:\n            t -= 1\n    return t\n")
    known, total = _known(src, [4])
    out, kind = build_python_file(known, total)
    assert kind == "filled" and build_python_file.last_kept == len(known)
    # one hidden line under the loop, with witnessed lines below it and an ``else`` at its own
    # level: it can only be a header there, so the trap sits in the loop body and the loop's
    # other paths (an empty ``xs``) still reach the witnessed ``return``
    assert any(ln.startswith("        while __ghost_gap__(4):") for ln in out.split("\n"))
    ns = _exec_ghost(out)
    assert ns["f"]([]) == 0


def test_blank_line_after_gap_is_not_end_of_file():
    # a known blank line after a gap inside ``try`` must not close the try with ``finally``
    src = ("try:\n    import missing_mod\n\n    c = missing_mod.C()\n\n"
           "except ImportError:\n    c = None\n")
    known, total = _known(src, [4])
    out, kind = build_python_file(known, total)
    assert "finally" not in out
    ns: dict = {}
    exec(compile(out, "g.py", "exec"), ns)
    assert ns["c"] is None


def test_patch_applied_to_knowledge_reindents_gap_under_new_header(tmp_path):
    from ghostrepo.ghost import GhostRepo, apply_patch_edits
    src = ("def f(q):\n    out = []\n    if q.ok:\n        out.append(q)\n    return out\n")
    known, total = _known(src, [3, 4])
    g = GhostRepo.from_world({"m.py": known}, {"m.py": total}, {"m.py"})
    g.write(str(tmp_path))
    patch = ("diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -2,4 +2,4 @@ def f(q):\n"
             "     out = []\n-    if q.ok:\n+    if q is not None and q.ok:\n         out.append(q)\n"
             "     return out\n")
    apply_patch_edits(str(tmp_path), patch)
    new = (tmp_path / "m.py").read_text()
    ast.parse(new)
    lines = new.split("\n")
    # the patch's context line under the new header is real base text: it is learned, re-indented
    # under the patched header as in the patched file
    assert lines[2] == "    if q is not None and q.ok:" and lines[3] == "        out.append(q)"


def test_module_with_top_level_gap_logs_undefined_names(tmp_path):
    import os
    import subprocess
    import sys
    from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/__init__.py": {1: "A = 1"},
             "pkg/mod.py": {1: "A = 1", 3: "def f():", 4: "    return B"},
             "pkg/sub.py": {1: "S = 1"}}
    g = GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/mod.py": 4, "pkg/sub.py": 1}, set(lines))
    g.write(str(root))
    assert (root / ".ghost_partial").read_text().split() == ["pkg/mod.py"]
    (root / "t.py").write_text(
        "from pkg import sub\nimport pkg.mod as m\n"
        "try:\n    from pkg.mod import Nope\nexcept ImportError:\n    pass\n"
        "try:\n    m.f()\nexcept NameError:\n    pass\n")
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]))
    subprocess.run([sys.executable, "t.py"], cwd=root, env=env, check=True)
    hits = log.read_text().split("\n")
    assert "undef pkg/mod.py.Nope" in hits and "undef pkg/mod.py:B" in hits
    assert not any("sub" in h for h in hits)


def test_layout_lines_are_module_level_blanks_and_comments():
    from ghostrepo.footprint import layout_lines
    src = "import os\n\n\ndef f():\n    return 1\n# note\n\nclass C:\n    x = 1\n"
    assert layout_lines(src) & set(range(1, 10)) == {2, 3, 6, 7}


def test_tab_indented_file_gets_tab_fills():
    src = "class A:\n\tdef f(self):\n\t\tx = 1\n\t\treturn x\n\n\tdef g(self):\n\t\treturn 2\n"
    known, total = _known(src, [3, 4, 7])
    out, kind = build_python_file(known, total)
    assert kind == "filled" and build_python_file.last_kept == len(known)
    assert "\t\traise __GhostGap__(3)" in out.split("\n")


def test_known_empty_module_stays_empty_and_patched_stub_stays_stub(tmp_path):
    from ghostrepo.ghost import STUB_SRC, GhostRepo, apply_patch_edits
    g = GhostRepo.from_world({"app/models.py": {}}, {"app/models.py": 0}, {"app/models.py", "app/x.py"})
    assert g.files["app/models.py"].text == "" and g.files["app/x.py"].text == STUB_SRC
    g.write(str(tmp_path))
    patch = ("diff --git a/app/x.py b/app/x.py\n--- a/app/x.py\n+++ b/app/x.py\n@@ -40,2 +40,3 @@\n"
             "     def f(self):\n+        return 1\n         pass\n")
    apply_patch_edits(str(tmp_path), patch)
    assert (tmp_path / "app/x.py").read_text() == STUB_SRC


def test_reads_of_partial_or_missing_data_are_logged(tmp_path):
    import os
    import subprocess
    import sys
    from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/__init__.py": {1: "A = 1"},
             "pkg/data.json": {1: "{", 3: "}"},                 # line 2 never witnessed
             "pkg/full.txt": {1: "x", 2: "y"},                  # witnessed whole
             "tests/fixture.txt": {1: "a"}}                     # verifier data: whole by assumption
    lengths = {"pkg/__init__.py": 1, "pkg/data.json": 3, "pkg/full.txt": 2, "tests/fixture.txt": 2}
    GhostRepo.from_world(lines, lengths, set(lines)).write(str(root))
    assert (root / ".ghost_partial_data").read_text().split() == ["pkg/data.json", "tests/fixture.txt"]
    (root / "t.py").write_text(
        "import os\n"
        "open('pkg/full.txt').read()\n"
        "open('pkg/data.json').read()\n"
        "try:\n    open('pkg/missing.yaml')\nexcept OSError:\n    pass\n"
        "open('tests/fixture.txt').read()\n"
        "try:\n    open('tests/nothere.txt')\nexcept OSError:\n    pass\n"
        "open('pkg/new.txt', 'w').write('created')\n"
        "os.close(os.open('pkg/full.txt', os.O_RDONLY))\n")
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]))
    subprocess.run([sys.executable, "t.py"], cwd=root, env=env, check=True)
    hits = [h for h in log.read_text().split("\n") if h]
    # pkg/missing.yaml: nothing says the real pkg/ lacks it, and a read of it would read it there
    assert hits == ["datagap pkg/data.json", "datagap pkg/missing.yaml"]


def test_patch_above_unknown_header_keeps_else_branch_loud():
    """A patch inserts ``if comment: continue`` just above an unwitnessed ``if`` header whose else
    is witnessed. The rebuilt code must not pair that else with the patch's ``if``: cases that
    reach the unknown header raise instead of silently taking the else branch."""
    import builtins
    from ghostrepo.ghost import GAP_EXC, PRELUDE_NAME, SITECUSTOMIZE, build_python_file, edit_known
    real = ["def f(xs):",                           # 1
            "    out = []",                         # 2
            "    for x in xs:",                     # 3
            "        if isinstance(x, str):",       # 4  never witnessed
            "            out.append('s')",          # 5
            "        else:",                        # 6
            "            out.append('o')",          # 7
            "    return out"]                       # 8
    known = {k: v for k, v in enumerate(real, 1) if k != 4}
    hunks = [(3, 1, [(" ", "    for x in xs:"), ("+", "        if x is None:"), ("+", "            continue")])]
    new_known, new_total = edit_known(known, len(real), hunks)
    src, kind = build_python_file(new_known, new_total)
    ns: dict = {}
    g = {}
    exec(SITECUSTOMIZE.split("def _ghost_partial_set")[0], g)  # the gap exception and prelude only
    ns.update({GAP_EXC: g[GAP_EXC], PRELUDE_NAME: g[PRELUDE_NAME]})
    exec(compile(src, "f.py", "exec"), ns)
    assert ns["f"]([None, None]) == []  # the patch's own branch runs
    try:
        r = ns["f"]([1])
    except BaseException as ex:
        assert type(ex).__name__ == GAP_EXC
    else:
        raise AssertionError(f"silently returned {r!r}:\n{src}")


def test_unseen_init_is_partial_and_star_imports_from_partial_modules_are_logged(tmp_path):
    import os
    import subprocess
    import sys
    from ghostrepo.ghost import INIT_STUB_SRC, SITECUSTOMIZE, GhostRepo
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/mod.py": {1: "class BoolVariable:", 2: "    pass"}}
    g = GhostRepo.from_world(lines, {"pkg/mod.py": 2}, {"pkg/mod.py", "pkg/__init__.py"})
    g.write(str(root))
    assert (root / "pkg" / "__init__.py").read_text() == INIT_STUB_SRC  # defines nothing; its import is logged
    assert (root / ".ghost_partial").read_text().split() == ["pkg/__init__.py"]
    (root / "t.py").write_text(
        "import pkg.mod\n"                                   # a submodule: fine
        "from pkg import mod\n"
        "from pkg import *\n"                                # star-import of an unseen __init__
        "try:\n    from pkg import BoolVariable\nexcept ImportError:\n    pass\n"
        "getattr(pkg, '__version__', None)\n")
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]))
    subprocess.run([sys.executable, "t.py"], cwd=root, env=env, check=True)
    hits = [h for h in log.read_text().split("\n") if h]
    assert set(hits) == {"stub pkg", "undef pkg/__init__.py.__all__", "undef pkg/__init__.py.BoolVariable",
                         "undef pkg/__init__.py.__version__", "nomodule pkg.BoolVariable"}, hits


def test_missing_local_module_in_output_is_unresolved(tmp_path):
    from ghostrepo.runner import missing_names, unresolved
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "here.py").write_text("")
    out = ("E   ModuleNotFoundError: No module named 'pkg.gone'\n"
           "E   ModuleNotFoundError: No module named 'pkg.here'\n"
           "E   ModuleNotFoundError: No module named 'numpy'\n")
    names = missing_names(out)
    assert names == ["nomod:numpy", "nomod:pkg.gone", "nomod:pkg.here"]
    assert unresolved(str(tmp_path), names, {"pkg"}) == ["nomod:pkg.gone"]


def test_package_dir_with_unknown_init_is_logged_as_partial(tmp_path):
    import os
    import subprocess
    import sys
    from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/mod.py": {1: "class BoolVariable:", 2: "    pass"}, "lib/known/__init__.py": {1: "A = 1"},
             "lib/known/x.py": {1: "B = 2"}}
    GhostRepo.from_world(lines, {"pkg/mod.py": 2, "lib/known/__init__.py": 1, "lib/known/x.py": 1},
                         set(lines)).write(str(root))
    (root / "tests").mkdir()
    (root / "tests" / "test_a.py").write_text("")
    (root / "src").mkdir()
    (root / "src" / "top.py").write_text("")
    assert write_unknown_inits(str(root)) == ["lib", "pkg"]
    (root / "t.py").write_text(
        "import pkg.mod\n"
        "from pkg import mod\n"
        "from pkg import *\n"
        "try:\n    from pkg import BoolVariable\nexcept ImportError:\n    pass\n"
        "import lib.known\n")
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]))
    subprocess.run([sys.executable, "t.py"], cwd=root, env=env, check=True)
    hits = {h for h in log.read_text().split("\n") if h}
    assert {"undef pkg/__init__.py.__all__", "undef pkg/__init__.py.BoolVariable"} <= hits, hits
    # importing each stand-in is logged; a submodule found is no lookup that may fail
    assert {"nsinit pkg", "nsinit lib"} <= hits, hits
    assert not any("mod" in h.split(".")[-1] or "lib" in h for h in hits - {"nsinit lib"}), hits


def _exec_ghost(src: str) -> dict:
    """Execute a built file with the ghost prelude's names, logging nothing."""
    ns: dict = {}
    exec(compile(
        "class __GhostGap__(BaseException): pass\n"
        "def __ghost_gap__(n): raise __GhostGap__(n)\n"
        "class _E(dict):\n"
        "    def __add__(self, o): return o\n"
        "    def __radd__(self, o): return o\n"
        "def __ghost_datagap__(n):\n"
        "    _seen.append(n)\n"
        "    return _E()\n"
        "_seen = []\n", "<prelude>", "exec"), ns)
    exec(compile(src, "<ghost>", "exec"), ns)
    return ns


def test_gap_inside_a_call_in_a_function_raises_instead_of_dropping_arguments():
    import pytest
    lines = {1: "def f():", 2: "    return g(", 3: "        1,", 6: "        3,", 7: "    )",
             8: "def g(*a):", 9: "    return a"}
    src, kind = build_python_file(lines, 9)
    # two unwitnessed lines may close the call and start a statement elsewhere (``2)`` then a
    # dedented ``z = h(``): the call is closed in the gap and the rest of f is guarded, so the
    # witnessed lines that continue the call are given up
    assert kind == "filled" and build_python_file.last_kept == len(lines) - 2
    ns = _exec_ghost(src)
    assert ns["g"](1, 3) == (1, 3)
    with pytest.raises(BaseException) as ei:
        ns["f"]()  # blank lines here would silently call g(1, 3)
    assert type(ei.value).__name__ == "__GhostGap__"


def test_gaps_in_dicts_strings_and_mid_expression_stay_loud_and_parse():
    import pytest
    cases = [
        {1: "def f():", 2: "    d = {", 3: "        'a': 1,", 5: "        'c': 3,", 6: "    }", 7: "    return d"},
        {1: "def f(a=1, b=2):", 2: "    return h(a", 4: "             b)", 5: "def h(*x):", 6: "    return x"},
        {1: "def f(a=1, b=2):", 2: "    return h(a=1,", 4: "             b=2)", 5: "def h(**x):", 6: "    return x"},
        {1: "def f(a=(1, 2)):", 2: "    return [", 4: "        x for x in a]"},
        {1: "def f():", 2: '    q = """select', 4: '    from t"""', 5: "    return q"},
        {1: "def f():", 2: '    q = f"""select {1}', 4: '    from t"""', 5: "    return q"},
    ]
    for i, lines in enumerate(cases):
        total = max(lines)
        src, kind = build_python_file(lines, total)
        # one-line gaps that the next lines continue keep a stand-in in place; in the
        # comprehension the only stand-in that parses sits in the element, evaluated once per
        # item (never, for an empty iterable), while the hidden text may run regardless
        # (``1] + [``): that statement joins the gap
        kept = len(lines) - 2 if i == 3 else len(lines)
        assert kind == "filled" and build_python_file.last_kept == kept, src
        ns = _exec_ghost(src)
        with pytest.raises(BaseException) as ei:
            ns["f"]()
        assert type(ei.value).__name__ == "__GhostGap__", src


def test_docstring_gap_guards_the_rest_of_the_function():
    """Unwitnessed lines inside a docstring may end it and run code (``end.\"\"\"; x = setup()``,
    then a new string the witnessed lines finish). A blank fill would make that code vanish
    silently, so the string is closed in the gap and the rest of the function is guarded."""
    import pytest
    lines = {1: "def f():", 2: '    """Doc', 4: '    """', 5: "    return 1"}
    src, kind = build_python_file(lines, 5)
    assert kind == "filled"
    with pytest.raises(BaseException) as ei:
        _exec_ghost(src)["f"]()
    assert type(ei.value).__name__ == "__GhostGap__"


def test_module_level_literal_gap_is_logged_at_import_not_silently_shortened(tmp_path):
    """A data table whose middle rows were never witnessed (nba_api's teams list under a gold
    footprint whose patch rewrote every row) must not import as a shorter table unannounced."""
    import os
    import subprocess
    import sys
    from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo
    lines = {1: "teams = [", 2: "    [1, 'ATL'],", 3: "    [2, 'BOS'],", 7: "]",
             8: "LIMITS = {", 9: "    'a': 1,", 11: "}", 12: "def n():", 13: "    return len(teams)"}
    src, kind = build_python_file(lines, 13)
    assert kind == "filled" and build_python_file.last_kept == len(lines)
    assert "*__ghost_datagap__(4)," in src and "**__ghost_datagap__(10)," in src
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world({"pkg/__init__.py": {1: ""}, "pkg/data.py": lines},
                         {"pkg/__init__.py": 1, "pkg/data.py": 13},
                         {"pkg/__init__.py", "pkg/data.py"}).write(str(root))
    (root / "t.py").write_text("from pkg import data\nassert data.n() == 2 and data.LIMITS == {'a': 1}\n")
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]))
    subprocess.run([sys.executable, "t.py"], cwd=root, env=env, check=True)
    hits = [h.split()[0] + " " + h.split()[1].rsplit("/", 2)[-1] for h in log.read_text().split("\n") if h]
    assert hits == ["datagap data.py:4", "datagap data.py:10"]


def test_unterminated_f_string_is_inside_a_string():
    from ghostrepo.ghost import _context
    assert _context('def f():\n    s = f"""abc {x}\n')[1]
    assert _context('x = rb"""abc\n')[1]


def test_literal_cut_at_unknown_end_of_file_is_closed_loudly():
    src, kind = build_python_file({1: "X = [", 2: "    1,", 3: "    2,"}, None)
    assert kind == "filled"
    ns = _exec_ghost(src)
    assert ns["X"] == [1, 2] and ns["_seen"] == [4]


def test_a_gap_after_a_nested_block_raises_on_every_path_out_of_it():
    """The unwitnessed lines after a nested block may continue it or the function around it. A
    raise only inside the nested block is skipped by an ``if`` not taken or an empty loop, or is
    dead after a ``return``: the function then fell off its end and returned None silently."""
    import pytest
    cases = [
        # (lines, length, call that must raise)
        ({1: "def f(x):", 2: "    if x:", 3: "        return 1", 5: "def g():", 6: "    return 2"}, 6, "f(False)"),
        ({1: "def f(x):", 2: "    if x:", 3: "        y = 1", 5: "def g():", 6: "    return 2"}, 6, "f(False)"),
        ({1: "def f(x):", 2: "    if x:", 3: "        y = 1", 5: "def g():", 6: "    return 2"}, 6, "f(True)"),
        ({1: "def f(xs):", 2: "    for x in xs:", 3: "        print(x)"}, 4, "f([])"),
        ({1: "def f(a):", 2: "    def inner(b):", 3: "        return b * 2"}, 4, "f(2)"),
        ({1: "def f(x):", 2: "    if x:", 3: "        return 1", 5: "    return 3"}, 5, "f(False)"),
        ({1: "def f():", 2: "    try:", 3: "        x = 1", 7: "def h():", 8: "    pass"}, 8, "f()"),
    ]
    for lines, n, call in cases:
        src, kind = build_python_file(lines, n)
        assert kind == "filled" and build_python_file.last_kept == len(lines), src
        ns = _exec_ghost(src)
        with pytest.raises(BaseException) as ei:
            eval(call, ns)
        assert type(ei.value).__name__ == "__GhostGap__", (call, src)


def test_a_gap_after_a_return_between_methods_stays_quiet():
    # nothing after ``return`` can run, and the class level gets no raise: methods stay callable
    lines = {1: "class A:", 2: "    def m(self):", 3: "        return 1", 5: "    def n(self):", 6: "        return 2"}
    src, kind = build_python_file(lines, 6)
    ns = _exec_ghost(src)
    assert ns["A"]().m() == 1 and ns["A"]().n() == 2
