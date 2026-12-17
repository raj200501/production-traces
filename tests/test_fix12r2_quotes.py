"""Regression tests for a filler that a reader quotes (round 1's compiled-gap change, its review's
findings 3 and 4). An exception pytest reports that quotes a filler logs a gap
(ghost._ghost_quoted), and the runner reads one the output shows (runner.lost_records, "gap_out").

The quote pattern knew only the fillers whose name holds no underscore and whose one argument is
the line: the stand-in for a definition the build gave up (``__ghost_gap_at__(__file__, n)``), the
one for a decorator or class it gave up (``__ghost_deco__(__file__, n)``), and the names the build
makes up (a chain's or a waiting decorator's ``def __ghost_fn_n__``, a parameter ``__ghost_pn__``)
went unlogged when a reader that refused them quoted them, and the runner's scan of the output
knew only ``__GhostGap__``. And a quote was logged in every file known in part whose line n holds
its text, whatever file the message named or the traceback passed through: a filler of the same
number elsewhere, which the run never reached, was asked for, and where a patch had moved the one
quoted, only the other one was."""

import os
import re
import subprocess

import pytest

from ghostrepo.runner import lost_records
from test_fix12_compiled_gap import PYTEST, _main, _run  # noqa: E402
from test_fix12_compiled_gap_review import _ghost  # noqa: E402

# Readers that read code as text and run none of it. jit compiles a function from its bytecode at
# its first call, as numba does, and refuses a global it cannot type (a function or class of
# another module than the function's and the builtins'), quoting the line in numba's format, or as
# FASTCHECK_STYLE says: a traceback's line ("traceback"), a linter's path:line ("lint"), a
# SyntaxError that names the file in its attributes only ("syntax"), the text alone ("bare"). lint
# reads what runs at import (a module's lines at column 0) and refuses a name it does not know, in
# flake8's format with the line shown. command takes a function's parameters for a command line's
# options, as click or typer do, where an option's name cannot start with an underscore. The
# source each reads is the one linecache holds, as source display reads it.
FASTCHECK = {"fastcheck/__init__.py": (
    "import builtins, dis, inspect, linecache, os, re, types\n"
    "KNOWN = {'__name__', '__file__', '__doc__', '__all__', '__init__'}\n"
    "class TypingError(Exception):\n"
    "    pass\n"
    "class LintError(Exception):\n"
    "    pass\n"
    "def _refuse(name, path, line, func):\n"
    "    text = linecache.getline(path, line).rstrip()\n"
    "    style = os.environ.get('FASTCHECK_STYLE', 'numba')\n"
    "    head = 'Failed in nopython mode pipeline (step: nopython frontend)\\nUntyped global name %r' % name\n"
    "    if style == 'syntax':\n"
    "        raise SyntaxError('untyped global name %r' % name, (path, line, 1, text))\n"
    "    where = {'numba': 'File \"%s\", line %d:\\n%s' % (os.path.relpath(path), line, text),\n"
    "             'traceback': '  File \"%s\", line %d, in %s\\n    %s' % (path, line, func, text.strip()),\n"
    "             'lint': '%s:%d:1: %s' % (os.path.relpath(path), line, text),\n"
    "             'bare': text}[style]\n"
    "    raise TypingError(head + '\\n\\n' + where)\n"
    "def jit(f):\n"
    "    def compiled(*args):\n"
    "        co = f.__code__\n"
    "        line = co.co_firstlineno\n"
    "        for ins in dis.get_instructions(co):\n"
    "            k = getattr(ins, 'line_number', ins.starts_line)  # 3.13 made starts_line a flag\n"
    "            line = line if k is None else k\n"
    "            if ins.opname != 'LOAD_GLOBAL':\n"
    "                continue\n"
    "            v = f.__globals__.get(ins.argval, getattr(builtins, ins.argval, None))\n"
    "            if isinstance(v, (types.FunctionType, type)) and v.__module__ not in (f.__module__, 'builtins'):\n"
    "                _refuse(ins.argval, co.co_filename, line, co.co_name)\n"
    "        return f(*args)\n"
    "    return compiled\n"
    "def lint(mod):\n"
    "    path = mod.__file__\n"
    "    for k, s in enumerate(linecache.getlines(path), 1):\n"
    "        if s[:1].isspace():\n"
    "            continue\n"
    "        for m in re.finditer(r'\\b__[A-Za-z]\\w*?__(?!\\w)', s):\n"
    "            if m.group(0) not in KNOWN:\n"
    "                raise LintError('%s:%d:%d: F821 undefined name %r\\n%s'\n"
    "                                % (os.path.relpath(path), k, m.start() + 1, m.group(0), s.rstrip()))\n"
    "def command(f):\n"
    "    for name in inspect.signature(f).parameters:\n"
    "        if name.startswith('_'):\n"
    "            raise ValueError('parameter %r of %s: an option name cannot start with an underscore'\n"
    "                             % (name, f.__name__))\n"
    "    return f\n")}

JIT_TEST = "from pkg import m\n\ndef test_it():\n    assert m.{call}\n"
LINT_TEST = "import fastcheck\nfrom pkg import m\n\ndef test_it():\n    fastcheck.lint(m)\n"

# Every filler the build writes (ghostrepo.ghost), in pkg/m.py of a world whose only filler is that
# one (or comes first): the real source, the lines never witnessed, the lines seen as an older
# version had them, the line the build writes the filler at, its text there and what of it a
# reader quotes, the test that reads it, and the main records of the run. A module-level stand-in
# in a literal (datagap, param) logs its evaluation at import too.
FORMS = {
    # a statement in a function: the compiler refuses the exception class
    "GhostGap": ("from fastcheck import jit\n"
                 "@jit\n"
                 "def f(x):\n"
                 "    y = x * 2\n"  # 4 (hidden)
                 "    return y\n", {4}, None, 4, "    raise __GhostGap__(4)", "__GhostGap__(4)",
                 JIT_TEST.format(call="f(2) == 4"), ["gap pkg/m.py:4"]),
    # part of a call in a function: the compiler refuses the stand-in's function
    "gap": ("from fastcheck import jit\n"
            "@jit\n"
            "def f(x):\n"
            "    return max(1,\n"
            "               2,\n"  # 5 (hidden)
            "               x)\n", {5}, None, 5, "*__ghost_gap__(5),", "__ghost_gap__(5)",
            JIT_TEST.format(call="f(3) == 3"), ["gap pkg/m.py:5"]),
    # part of a literal outside functions
    "datagap": ("X = [1,\n"
                "     2,\n"  # 2 (hidden)
                "     3]\n", {2}, None, 2, "*__ghost_datagap__(2),", "__ghost_datagap__(2)",
                LINT_TEST, ["datagap pkg/m.py:2", "gap pkg/m.py:2"]),
    # the handlers of a module-level try
    "reraise": ("try:\n"
                "    import json\n"
                "except ImportError:\n"  # 3 (hidden)
                "    json = None\n"  # 4 (hidden)
                "Y = 1\n", {3, 4}, None, 3, "except BaseException: __ghost_reraise__(3)", "__ghost_reraise__(3)",
                LINT_TEST, ["gap pkg/m.py:3"]),
    # the handlers of a try in a function (the first global the compiler meets)
    "tryexit": ("from fastcheck import jit\n"
                "@jit\n"
                "def f(x):\n"
                "    try:\n"
                "        return int(x)\n"
                "    except ValueError:\n"  # 6 (hidden)
                "        return 0\n", {6, 7}, None, 6, "    finally: __ghost_tryexit__(6)", "__ghost_tryexit__(6)",
                JIT_TEST.format(call="f('3') == 3"), ["gap pkg/m.py:6"]),
    # a definition the build gave up (its line seen as an older version had it, which does not
    # parse) under the decorator it keeps
    "gap_at": ("from fastcheck import jit\n"
               "\n"  # 2 (hidden)
               "@jit\n"
               "def h(x):\n"  # 4 (stale)
               "    return x * 2\n"
               "y = 1\n", {2}, {4: "def h(x): +"}, 4, "def h(*a, **k): __ghost_gap_at__(__file__, 4)",
               "__ghost_gap_at__(__file__, 4)",
               JIT_TEST.format(call="h(2) == 4"), ["gap pkg/m.py:4"]),
    # a decorator the build gave up before a definition it keeps
    "deco": ("import functools\n"
             "\n"  # 2 (hidden)
             "@functools.lru_cache()\n"  # 3 (stale)
             "def h(x):\n"
             "    return x * 2\n", {2}, {3: "@functools.lru_cache( +"}, 3, "@__ghost_deco__(__file__, 3)",
             "__ghost_deco__(__file__, 3)",
             LINT_TEST, ["gap pkg/m.py:3"]),
    # the header of a block outside functions: the witnessed lines below it go into a function
    # that is never called
    "fn": ("import os\n"
           "if os.sep:\n"  # 2 (hidden)
           "    X = 1\n"
           "    Y = 2\n"
           "Z = 3\n", {2}, None, 2, "def __ghost_fn_2__():", "__ghost_fn_2__",
           LINT_TEST, ["gap pkg/m.py:2"]),
    # a parameter of a definition outside functions
    "param": ("def f(a,\n"
              "      b=1,\n"  # 2 (hidden)
              "      c=2):\n"
              "    return a + b + c\n", {2}, None, 2, "__ghost_p2__=__ghost_datagap__(2),", "__ghost_p2__",
              "import fastcheck\nfrom pkg import m\n\ndef test_it():\n    fastcheck.command(m.f)\n",
              ["datagap pkg/m.py:2", "gap pkg/m.py:2"]),
}


def _form(tmp_path, name):
    src, hidden, stale, at, text, _, test, _ = FORMS[name]
    root, log, env = _ghost(tmp_path, {"pkg/__init__.py": "\n", "pkg/m.py": src}, {"pkg/m.py": hidden}, FASTCHECK,
                            {"test_q.py": test}, stale={"pkg/m.py": stale or {}})
    assert (root / "pkg" / "m.py").read_text().split("\n")[at - 1] == text
    return root, log, env


def test_the_quote_pattern_knows_every_filler_the_build_writes():
    # the forms as the build writes them (each test below checks the text in its reconstruction),
    # and the line each names; a name alone (a listing of builtins, a function's repr, the hooks'
    # own definitions) is no quote
    from ghostrepo.ghost import FILLER_QUOTE

    for name, (_, _, _, at, text, quote, _, _) in FORMS.items():
        m = re.search(FILLER_QUOTE, text)
        assert m and m.group(0) == quote and int(m.group(2) or m.group(3)) == at, name
    for text in ("['__GhostGap__', '__ghost_gap__', '__ghost_gap_at__']", "<function __ghost_deco__ at 0x7f>",
                 "def __ghost_gap_at__(path, line):", "__ghost_missing__(__name__)"):
        assert not re.search(FILLER_QUOTE, text) and lost_records(text, set()) == [], text


def test_the_real_tree_passes_every_form(tmp_path, py):
    # what a reconstruction's run below fails on is the filler, read where the real code is
    tree = tmp_path / "real"
    for p, text in FASTCHECK.items():
        (tree / p).parent.mkdir(parents=True, exist_ok=True)
        (tree / p).write_text(text)
    for name, (src, _, _, _, _, _, test, _) in FORMS.items():
        (tree / name / "pkg").mkdir(parents=True)
        (tree / name / "pkg" / "__init__.py").write_text("\n")
        (tree / name / "pkg" / "m.py").write_text(src)
        (tree / name / "test_q.py").write_text(test)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "PYTEST_", "GHOST_"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in FORMS:
        env["PYTHONPATH"] = os.pathsep.join([str(tree / name), str(tree)])
        p = subprocess.run([py, *PYTEST, "test_q.py"], cwd=tree / name, env=env, capture_output=True, text=True,
                           timeout=600)
        assert "PASSED test_q.py::test_it" in p.stdout, (name, p.stdout + p.stderr)


@pytest.mark.parametrize("name", list(FORMS))
def test_a_reader_that_quotes_a_filler_logs_its_gap(tmp_path, py, name):
    # with --tb=no pytest prints nothing of the exception: the hooks' check is the record
    root, log, env = _form(tmp_path, name)
    out, recs = _run(py, root, log, env, "--tb=no", "test_q.py")
    assert "FAILED test_q.py::test_it" in out, out
    assert _main(recs) == FORMS[name][7], (recs, out)


@pytest.mark.parametrize("name", list(FORMS))
def test_a_quoted_filler_whose_record_was_lost_is_read_from_the_output(tmp_path, py, name):
    # no log to write to (as with no descriptor left, or a full disk): the record is what the
    # runner reads from the output, which shows the quote (and nothing else of the reconstruction)
    root, log, env = _form(tmp_path, name)
    del env["GHOST_HIT_LOG"]
    out, recs = _run(py, root, log, env, "--tb=short", "test_q.py")
    assert "FAILED test_q.py::test_it" in out, out
    assert len(recs) == 1 and recs[0].startswith("gap_out ") and FORMS[name][5] in recs[0], (recs, out)


# --- which file a quote names ------------------------------------------------------------------------

# pkg/k.py and pkg/j.py hold the same filler at the same line, raise __GhostGap__(6). The compiled
# function is k's; j's helper never runs.
K_SRC = ("from fastcheck import jit\n"       # 1
         "\n"                                # 2
         "\n"                                # 3
         "@jit\n"                            # 4
         "def scale(x):\n"                   # 5
         "    y = x * 2\n"                   # 6 (hidden)
         "    return y\n"                    # 7
         "\n"                                # 8
         "\n"                                # 9
         "def twice(x):\n"                   # 10
         "    return scale(x) + scale(x)\n")  # 11
J_SRC = ("def helper(x):\n"     # 1
         "    \"\"\"doc\"\"\"\n"  # 2
         "    a = 1\n"          # 3
         "    b = 2\n"          # 4
         "    c = 3\n"          # 5
         "    y = x + a\n"      # 6 (hidden)
         "    return y\n")      # 7
TWO_TEST = ("from pkg import j, k\n\n"
            "def test_scale():\n    assert k.scale(2) == 4\n\n"
            "def test_twice():\n    assert k.twice(2) == 8\n\n"
            "def test_wrapped():\n"
            "    try:\n"
            "        k.twice(2)\n"
            "    except Exception as ex:\n"
            "        raise RuntimeError('compile failed: %s' % ex) from None\n")


def _two(tmp_path, style):
    real = {"pkg/__init__.py": "\n", "pkg/k.py": K_SRC, "pkg/j.py": J_SRC}
    root, log, env = _ghost(tmp_path, real, {"pkg/k.py": {6}, "pkg/j.py": {6}}, FASTCHECK, {"test_k.py": TWO_TEST})
    for p in ("k", "j"):
        assert (root / "pkg" / (p + ".py")).read_text().split("\n")[5] == "    raise __GhostGap__(6)"
    env["FASTCHECK_STYLE"] = style
    return root, log, env


@pytest.mark.parametrize("style", ["numba", "traceback", "lint", "syntax"])
def test_a_quote_is_logged_in_the_file_its_message_names(tmp_path, py, style):
    # the test calls the compiled function itself: no frame of either file is in the traceback
    root, log, env = _two(tmp_path, style)
    out, recs = _run(py, root, log, env, "--tb=no", "test_k.py::test_scale")
    assert "FAILED test_k.py::test_scale" in out, out
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out)


@pytest.mark.parametrize("test", ["test_twice", "test_wrapped"])
def test_a_quote_that_names_no_file_is_logged_in_one_its_traceback_passes_through(tmp_path, py, test):
    # k.twice calls the compiled function: its frame is in the compile error's traceback. Wrapped by
    # the test in an error of its own, the quote's traceback has only the test's frame; the error it
    # wraps, reported with it, passed through k
    root, log, env = _two(tmp_path, "bare")
    out, recs = _run(py, root, log, env, "--tb=no", "test_k.py::" + test)
    assert "FAILED test_k.py::" + test in out, out
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out)


def test_a_quote_that_names_no_file_and_passes_through_none_is_logged_wherever_its_text_is(tmp_path, py):
    # nothing tells the two apart: both are asked for (as before)
    root, log, env = _two(tmp_path, "bare")
    out, recs = _run(py, root, log, env, "--tb=no", "test_k.py::test_scale")
    assert "FAILED test_k.py::test_scale" in out, out
    assert _main(recs) == ["gap pkg/j.py:6", "gap pkg/k.py:6"], (recs, out)


def test_a_quote_of_a_filler_a_patch_moved_is_logged_where_its_message_names_it(tmp_path, py):
    # a candidate patch added two lines at the top of k.py: its filler, still numbered 6, stands
    # at line 8, and line 6 of j.py holds the same text
    root, log, env = _two(tmp_path, "numba")
    k = root / "pkg" / "k.py"
    k.write_text("import os\nimport sys\n" + k.read_text())
    out, recs = _run(py, root, log, env, "--tb=no", "test_k.py::test_scale")
    assert "FAILED test_k.py::test_scale" in out, out
    assert _main(recs) == ["gap pkg/k.py:8"], (recs, out)


# pkg/m.py: the gap at line 6 takes the lines after it for its fill, and h's definition (line 7,
# seen as an older version had it) with them. h's stand-in is bound after the class, at the end of
# the module (line 10), and names h's line.
DISPLACED = ("class C:\n"                  # 1
             "    def g(self):\n"          # 2
             "        try:\n"              # 3
             "            return 1\n"      # 4
             "        except ValueError:\n"  # 5
             "            return 2\n"      # 6 (hidden)
             "    def h(self):\n"          # 7 (stale)
             "        return 3\n"          # 8
             "    z = 1\n")                # 9


@pytest.mark.parametrize("test", ["lint", "use"])
def test_a_quoted_stand_in_is_logged_at_the_line_it_names_as_running_it_logs(tmp_path, py, test):
    files = {"test_q.py": LINT_TEST if test == "lint" else "from pkg import m\n\ndef test_it():\n    assert m.C().h() == 3\n"}
    root, log, env = _ghost(tmp_path, {"pkg/__init__.py": "\n", "pkg/m.py": DISPLACED}, {"pkg/m.py": {6}}, FASTCHECK,
                            files, stale={"pkg/m.py": {7: "    def h(self): +"}})
    assert (root / "pkg" / "m.py").read_text().split("\n")[9] == "try: C.h = __ghost_deco__(__file__, 7)(None)"
    out, recs = _run(py, root, log, env, "--tb=no", "test_q.py")
    assert "FAILED test_q.py::test_it" in out, out
    assert _main(recs) == ["gap pkg/m.py:7"], (recs, out)
