"""The example in examples/own_traces runs as documented: to_world.py turns a tool-calling agent's
trace into a world of the base commit (every line the base's, none the agent wrote, a line the edit
moved at its base number, nothing after a command that may have written files), and the README's
commands give the verdicts and exit statuses it states. Small traces check each case in which the
script leaves something out: an edit it cannot follow (OLD not seen once in lines seen one after
another, OLD through the newline after the last of them or overlapping itself, an edit that joins
two lines, an output that is neither success nor failure), an edit that the lines seen of the whole
file contradict (events out of order), an edit it cannot place, of a path that is not the
repository's or through a link listed before or after it, a read it cannot number, two texts of a
line or two counts of a file, a grep match outside the path searched, carriage returns, links,
paths through "..", checkout state, a command (as the shell reads its words) or a tool that may have
written any file. Others check how it places paths (--root, ./), maps lines through several edits,
and records a file of which a read shows no line, or that the tool edited."""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "own_traces")
REPO = os.path.join(ROOT, "examples", "quickstart", "repo")


def _run(*args):
    env = dict(os.environ, PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, *args], cwd=EX, env=env, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def _events():
    with open(os.path.join(EX, "trace.jsonl")) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _convert(tmp_path, trace, *args):
    """The world to_world.py writes for a trace, and what it prints after its first line."""
    src, world = tmp_path / "t.jsonl", str(tmp_path / "w.json")
    src.write_text("".join(json.dumps(e) + "\n" for e in trace))
    rc, out, err = _run("to_world.py", str(src), "-o", world, *args)
    assert rc == 0, err
    with open(world) as fh:
        return json.load(fh), err.splitlines()[1:]


def _numbered(lines):
    return {str(n): t for n, t in enumerate(lines, 1)}


def _read(path, lines, total, start=1):
    """A read_file event that shows `lines` as lines start, start+1, ... of a file of `total` lines."""
    rows = [f"{start + i:6d}\t{t}" for i, t in enumerate(lines)]
    return {"tool": "read_file", "path": path, "offset": start, "limit": len(lines),
            "output": "\n".join(rows + [f"(lines {start}-{start + len(lines) - 1} of {total})"])}


def _edit(path, old, new, output=None):
    """An edit_file event that replaces `old` with `new`, by default with the tool's success message."""
    return {"tool": "edit_file", "path": path, "old_str": old, "new_str": new,
            "output": "Edited " + path if output is None else output}


def test_world(tmp_path):
    # as in the example's README, the output directory does not exist yet
    world = str(tmp_path / "ot" / "world.json")
    rc, out, err = _run("to_world.py", "trace.jsonl", "-o", world)
    assert rc == 0, err
    assert err.splitlines() == [
        "13 lines in 2 files; 2 directories listed whole, naming 2 files and 2 directories",
        "event 11 (shell: ruff format calc/stats.py) may have written any file; the rest left out"]
    w = json.load(open(world))
    base = {}
    for p in ("calc/__init__.py", "calc/stats.py"):
        with open(os.path.join(REPO, p)) as fh:
            base[p] = fh.read().split("\n")[:-1]
    # every line is the base's, at its base number; median's body, which event 12 showed after the
    # formatter ran, is not there
    assert sorted(w["lines"]) == sorted(base)
    for p, d in w["lines"].items():
        assert all(base[p][int(n) - 1] == text for n, text in d.items()), p
    assert sorted(map(int, w["lines"]["calc/stats.py"])) == list(range(1, 13))
    assert w["lines"]["calc/__init__.py"] == {"1": "from .stats import mean, median"}
    assert w["lengths"] == {p: len(ls) for p, ls in base.items()} == {"calc/__init__.py": 1, "calc/stats.py": 21}
    # no line the agent wrote, at any number
    ev = _events()
    edit = next(e for e in ev if e["tool"] == "edit_file")
    written = set(edit["new_str"].split("\n")) - set(edit["old_str"].split("\n")) - {""}
    assert written == {"    if not xs:", "        return 0.0"}
    assert not written & {t for d in w["lines"].values() for t in d.values()}
    # the read after the edit (event 8) shows median at line 14; the world has it at line 12
    assert "    14\tdef median(xs):" in ev[7]["output"].split("\n")
    assert w["lines"]["calc/stats.py"]["12"] == "def median(xs):" == base["calc/stats.py"][11]
    assert "14" not in w["lines"]["calc/stats.py"]
    assert w["exists"] == w["files_exist"] == ["calc/__init__.py", "calc/stats.py"]
    assert (w["dirs_exist"], w["complete_dirs"]) == (["calc", "tests"], [".", "calc"])
    assert ".git" not in json.dumps(w)


def test_rules(tmp_path):
    # a file whose edit it cannot follow, two texts for one line, and a command that may write
    trace = [
        {"tool": "read_file", "path": "a.py", "offset": 1, "limit": 3,
         "output": "     1\tx = 1\n     2\ty = 2\n     3\tz = 3\n(lines 1-3 of 3)"},
        {"tool": "edit_file", "path": "a.py", "old_str": "y = 2", "new_str": "y = 20\ny = 21", "output": "Edited a.py"},
        {"tool": "read_file", "path": "a.py", "offset": 1, "limit": 4,
         "output": "     1\tx = 1\n     2\ty = 20\n     3\ty = 21\n     4\tz = 3\n(lines 1-4 of 4)"},
        {"tool": "grep", "pattern": "x", "path": ".", "output": "a.py:1:x = 100"},
        {"tool": "edit_file", "path": "b.py", "old_str": "unseen", "new_str": "", "output": "Edited b.py"},
        {"tool": "read_file", "path": "b.py", "offset": 1, "limit": 1, "output": "     1\tb = 1\n(lines 1-1 of 1)"},
        {"tool": "shell", "command": "sed -i s/c/d/ c.py", "output": ""},
        {"tool": "read_file", "path": "c.py", "offset": 1, "limit": 1, "output": "     1\tc = 1\n(lines 1-1 of 1)"},
    ]
    src, world = tmp_path / "t.jsonl", str(tmp_path / "w.json")
    src.write_text("".join(json.dumps(e) + "\n" for e in trace))
    rc, out, err = _run("to_world.py", str(src), "-o", world)
    assert rc == 0, err
    w = json.load(open(world))
    # line 2 as the base has it (read before the edit), line 3 read again at 4, line 1 disputed;
    # nothing of b.py but that it exists (the tool found OLD in it), nothing after the command
    assert (w["lines"], w["lengths"], w["exists"]) == ({"a.py": {"2": "y = 2", "3": "z = 3"}}, {"a.py": 3},
                                                       ["a.py", "b.py"])
    assert err.splitlines()[1:] == ["a.py:1: shown with two texts; left out",
                                    "b.py: an edit it could not follow; the rest of the file left out",
                                    "event 7 (shell: sed -i s/c/d/ c.py) may have written any file; the rest left out"]


def test_edit_of_a_path_it_cannot_place(tmp_path):
    # an edit of an absolute path with no --root, or of a path through "..", may have written a.py:
    # the read after it is not recorded, where its lines 3-6 (base lines 2-5) would be taken as is.
    # (docs/../a.py is a.py only if docs is no link: test_paths_through_dotdot)
    base = ["def f():", "    return 1", "", "def g():", "    return 2"]
    for path in ("/repo/a.py", "../repo/a.py", "docs/../a.py"):
        trace = [_read("a.py", base[:2], 5),
                 {"tool": "edit_file", "path": path, "old_str": "def f():\n", "new_str": "def f():\n    # note\n",
                  "output": "Edited " + path},
                 _read("a.py", base[:1] + ["    # note"] + base[1:], 6)]
        w, notes = _convert(tmp_path, trace)
        assert (w["lines"], w["lengths"]) == ({"a.py": {"1": "def f():", "2": "    return 1"}}, {"a.py": 5})
        assert notes == [f"event 2 (edit_file: {path}) may have written any file; the rest left out"]
    # below --root the edit is followed, and the read after it maps to the base's numbers
    trace[1] = dict(trace[1], path="/repo/a.py", output="Edited /repo/a.py")
    w, notes = _convert(tmp_path, trace, "--root", "/repo")
    assert (w["lines"], w["lengths"], notes) == ({"a.py": _numbered(base)}, {"a.py": 5}, [])
    # an edit that failed changed nothing, wherever its path is
    trace[1] = dict(trace[1], output="Error: no match")
    trace[2] = _read("a.py", base, 5)
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"], notes) == ({"a.py": _numbered(base)}, {"a.py": 5}, [])


def test_edit_whose_output_is_neither(tmp_path):
    # the tool refused the edit with "ERROR: ...", which the script does not take for a failure: it
    # does not replay the edit (which would put r = 4 at base line 5), and records nothing more of m.py
    base = ["x = 0", "y = 1", "x = 0", "z = 2", "q = 3", "r = 4"]
    edit = {"tool": "edit_file", "path": "m.py", "old_str": "x = 0\n", "new_str": "x = 0\nw = 9\n",
            "output": "ERROR: old_str occurs 2 times in m.py; no change made"}
    trace = [_read("m.py", base[2:4], 6, start=3), edit, _read("m.py", base, 6)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"m.py": {"3": "x = 0", "4": "z = 2"}}, {"m.py": 6})
    assert notes == ["m.py: an edit it could not follow; the rest of the file left out"]
    # a message that starts with "Error" is a failure, which changed nothing
    edit["output"] = "Error: old_str occurs 2 times in m.py; no change made"
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], notes) == ({"m.py": _numbered(base)}, [])


def test_grep_match_outside_the_path_searched(tmp_path):
    # over one file grep prints LINE:TEXT, so "3:8080:80" is line 3 of ports.yml, not line 8080 of a
    # file named 3; and a grep of calc that prints paths relative to calc does not name stats.py at
    # the root. Only the match at or below the path searched is recorded
    trace = [{"tool": "list_dir", "path": ".", "output": ["ports.yml", "calc/"]},
             {"tool": "grep", "pattern": "80", "path": "ports.yml", "output": "3:8080:80"},
             {"tool": "grep", "pattern": "def", "path": "calc", "output": "stats.py:4:def mean(xs):"},
             {"tool": "grep", "pattern": "def", "path": ".", "output": "calc/stats.py:4:def mean(xs):"}]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["exists"]) == ({"calc/stats.py": {"4": "def mean(xs):"}}, ["calc/stats.py"])
    assert (w["files_exist"], w["complete_dirs"], notes) == (["ports.yml"], ["."], [])


def test_carriage_returns(tmp_path):
    # a CR at the end of a line: the build writes LF, so the length is left out, and reads of the file
    # are logged; a CR inside a line, where Python ends a line: the file is left out. A file that is not
    # Python has no length, since the view does not show whether its last line ends in a newline
    trace = [_read("a.py", ["x = 1\r", "y = 2\r"], 2), _read("b.py", ["x = 1", "s = 'a\rb'"], 2),
             _read("c.csv", ["a,b", "1,2"], 2), _read("d.py", ["x = 1", "y = 2"], 2)]
    w, notes = _convert(tmp_path, trace)
    assert w["lines"] == {"a.py": {"1": "x = 1", "2": "y = 2"}, "c.csv": {"1": "a,b", "2": "1,2"},
                          "d.py": {"1": "x = 1", "2": "y = 2"}}
    assert (w["lengths"], w["exists"]) == ({"d.py": 2}, ["a.py", "b.py", "c.csv", "d.py"])
    assert notes == ["a.py: a CR at the end of a line; the length left out",
                     "b.py: a CR inside a line; the file left out"]


def test_links(tmp_path):
    # list_dir marks a link with "@": it goes to exists, not to files_exist, and its directory is not
    # taken as whole. Nothing is recorded through it, and an edit through it may have written the file
    # it points to, realdir/x.py: nothing is recorded after it
    trace = [{"tool": "list_dir", "path": ".", "output": ["docs@", "realdir/", "run.sh"]},
             {"tool": "list_dir", "path": "realdir", "output": ["x.py"]},
             {"tool": "list_dir", "path": "docs", "output": ["x.py"]},
             _read("docs/x.py", ["X = 1"], 1),
             {"tool": "grep", "pattern": "X", "path": ".", "output": "docs/x.py:1:X = 1\nrealdir/x.py:1:X = 1"},
             {"tool": "edit_file", "path": "docs/x.py", "old_str": "X = 1\n", "new_str": "X = 2\n",
              "output": "Edited docs/x.py"},
             _read("realdir/x.py", ["X = 2"], 1)]
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {"realdir/x.py": {"1": "X = 1"}}, "lengths": {}, "exists": ["docs", "realdir/x.py"],
                 "files_exist": ["realdir/x.py", "run.sh"], "dirs_exist": ["realdir"], "complete_dirs": ["realdir"]}
    assert notes == ["event 6 (edit_file: docs/x.py) may have written any file; the rest left out"]


def test_a_link_listed_after_it_is_used(tmp_path):
    # A link is one from the start, so the script knows every link a listing shows before it replays
    # the trace. lnk is a link to pkg. The agent edits pkg/core.py through it, then reads pkg/core.py,
    # which shows the edit, and only then lists the root, which shows lnk@. Taken for an edit of a
    # file lnk/core.py, the edit would leave the read to be recorded, with the agent's return 99 at
    # base line 2 and the length 2, so that the build holds the file whole. It may have written any
    # file: nothing is recorded after it
    trace = [_edit("lnk/core.py", "    return 10\n", "    return 99\n"),
             _read("pkg/core.py", ["def limit():", "    return 99"], 2),
             {"tool": "list_dir", "path": ".", "output": [".git/", "lnk@", "pkg/", "tests/"]}]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"], w["exists"]) == ({}, {}, [])
    assert notes == ["event 1 (edit_file: lnk/core.py) may have written any file; the rest left out"]
    # a listing and a read through the link before the listing that shows it record nothing: lnk is
    # not a whole directory holding a file core.py
    trace = [{"tool": "list_dir", "path": "lnk", "output": ["__init__.py", "core.py"]},
             _read("lnk/core.py", ["def limit():", "    return 10"], 2),
             {"tool": "list_dir", "path": ".", "output": [".git/", "lnk@", "pkg/", "tests/"]}]
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {}, "lengths": {}, "exists": ["lnk"], "files_exist": [], "dirs_exist": ["pkg", "tests"],
                 "complete_dirs": []}
    assert notes == []
    # a listing through "..", which records nothing (test_paths_through_dotdot), still shows the link:
    # taken for a link that is none, a name only makes the script record less
    trace[2] = dict(trace[2], path="tests/..")
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {}, "lengths": {}, "exists": [], "files_exist": [], "dirs_exist": [], "complete_dirs": []}
    assert notes == []


def test_paths_through_dotdot(tmp_path):
    # docs is a link to vendor/lib, so docs/../a.py is vendor/a.py, not a.py, though normpath drops
    # "docs/.." as text: a path through ".." is not placed. The read, the grep and the listing through
    # it would put vendor/a.py's line at a.py and vendor's entries at the root; nothing of them is
    # recorded, and the edit through it may have written any file
    trace = [{"tool": "list_dir", "path": ".", "output": ["a.py", "docs@", "vendor/"]},
             _read("docs/../a.py", ["X = 'vendor'"], 1),
             {"tool": "grep", "pattern": "X", "path": "docs/..", "output": "docs/../a.py:1:X = 'vendor'"},
             {"tool": "list_dir", "path": "docs/..", "output": ["a.py", "lib/"]},
             _edit("docs/../a.py", "X = 'vendor'", "X = 'v'"),
             _read("a.py", ["X = 'root'"], 1)]
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {}, "lengths": {}, "exists": ["docs"], "files_exist": ["a.py"], "dirs_exist": ["vendor"],
                 "complete_dirs": []}
    assert notes == ["event 5 (edit_file: docs/../a.py) may have written any file; the rest left out"]


def test_edit_of_a_path_that_is_not_the_repositorys(tmp_path):
    # .venv/lib/site-packages/calc is a link to the repository's calc (an install that links the
    # package), which the script cannot see: it records nothing below .venv. The edit there wrote
    # calc/stats.py, and the read after it shows LIMIT = 20 at base line 4. Such an edit may have
    # written any file: nothing is recorded after it
    trace = [{"tool": "list_dir", "path": ".", "output": [".git/", ".venv/", "calc/", "tests/"]},
             {"tool": "list_dir", "path": "calc", "output": ["__init__.py", "stats.py"]},
             _read("calc/__init__.py", [], 0),
             _edit(".venv/lib/site-packages/calc/stats.py", "LIMIT = 10", "LIMIT = 20"),
             _read("calc/stats.py", ['"""Stats."""', "", "", "LIMIT = 20"], 4)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"], w["exists"]) == ({}, {"calc/__init__.py": 0}, ["calc/__init__.py"])
    assert notes == ["event 4 (edit_file: .venv/lib/site-packages/calc/stats.py) may have written any file; "
                     "the rest left out"]
    # one that failed changed nothing
    trace[3] = dict(trace[3], output="Error: old_str not found in .venv/lib/site-packages/calc/stats.py")
    trace[4] = _read("calc/stats.py", ['"""Stats."""', "", "", "LIMIT = 10"], 4)
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"]["calc/stats.py"], notes) == (_numbered(['"""Stats."""', "", "", "LIMIT = 10"]), [])


def test_a_file_the_tool_edited_exists(tmp_path):
    # The tool prints "Edited P" only where it found OLD in P, so P was there before the edit, and
    # nothing before it could have made P. Left out of exists, the module calc/extra.py would not be
    # built, and a test that imports it in try/except ImportError would fail with nothing logged that
    # withholds a verdict (docs/own-traces.md). The script cannot follow the edit (it saw no line of
    # the file), so it records no line of it. A failed edit does not show that its file exists
    trace = [_read("calc/__init__.py", [], 0),
             _edit("calc/extra.py", "    return x * 2\n", "    return x * 3\n"),
             _read("calc/extra.py", ["def boost(x):", "    return x * 3"], 2),
             _edit("calc/missing.py", "x", "y", output="Error: calc/missing.py: No such file")]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({}, {"calc/__init__.py": 0})
    assert w["exists"] == ["calc/__init__.py", "calc/extra.py"]
    assert notes == ["calc/extra.py: an edit it could not follow; the rest of the file left out"]


def test_events_out_of_order(tmp_path):
    # The harness ran one turn's two calls at once and logged them in the order they were issued: the
    # read, which ran after the edit and shows LIMIT = 20, comes first. The script saw every line of
    # the file, and OLD is in none of them, although the tool found it: the lines it saw are not the
    # file the tool edited. It leaves out what it recorded of the file, not only the rest of it
    # (LIMIT = 20 at base line 4, and the length, would build the agent's file whole)
    stats = ['"""Stats."""', "", "", "LIMIT = 20", ""]
    trace = [_read("calc/__init__.py", [], 0), _read("calc/stats.py", stats, 5),
             _edit("calc/stats.py", "LIMIT = 10", "LIMIT = 20")]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({}, {"calc/__init__.py": 0})
    assert w["exists"] == ["calc/__init__.py", "calc/stats.py"]
    assert notes == ["calc/stats.py: an edit's old_str is not in the file as the trace shows it whole; "
                     "the file left out"]
    # OLD through the newline after the file's last line, which it may have: no contradiction, only
    # an edit it cannot follow (test_old_str_through_the_newline_after_the_last_line_seen)
    trace = [_read("m.py", ["x = 1", "y = 2"], 2), _edit("m.py", "y = 2\n", "y = 3\n")]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"m.py": {"1": "x = 1", "2": "y = 2"}}, {"m.py": 2})
    assert notes == ["m.py: an edit it could not follow; the rest of the file left out"]


def test_tool_it_does_not_know(tmp_path):
    trace = [{"tool": "write_file", "path": "a.py", "content": "x = 2\n", "output": "Wrote a.py"},
             _read("a.py", ["x = 2"], 1)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], notes) == ({}, ["event 1 (tool write_file) may have written any file; the rest left out"])


def test_absolute_and_dot_paths(tmp_path):
    # With --root /repo, an absolute path below /repo (listed, read, searched by grep, in grep's matches)
    # and a path that starts with ./ are the path relative to the root, as a world names it, with no ./.
    # calc/stats.py under three spellings is one file: its lines agree, and the read after the edit
    # (made through ./) maps through it, giving base line 5. /repo.orig is not below /repo, though its
    # name starts with it: nothing of it is recorded, and an edit of a file in it may have written any
    # file, so the read of calc/util.py after that edit is not recorded either. Without --root an
    # absolute path is not placed: nothing of the absolute events is recorded, so the edit's OLD, seen
    # only through them, is not seen
    base = ['"""Statistics."""', "", "def mean(xs):", "    return sum(xs) / len(xs)", "",
            "def median(xs):", "    return sorted(xs)[len(xs) // 2]"]
    trace = [{"tool": "list_dir", "path": "/repo", "output": [".git/", "calc/", "setup.py"]},
             {"tool": "list_dir", "path": "./calc/", "output": ["__init__.py", "stats.py"]},
             _read("/repo/calc/stats.py", base[:3], 7),
             {"tool": "grep", "pattern": "def ", "path": "/repo",
              "output": f"/repo/calc/stats.py:3:{base[2]}\n/repo/calc/stats.py:6:{base[5]}"},
             _read("./calc/__init__.py", ["from .stats import mean, median"], 1),
             {"tool": "grep", "pattern": "return", "path": "./calc",
              "output": f"./calc/stats.py:4:{base[3]}\n./calc/stats.py:7:{base[6]}"},
             _edit("./calc/stats.py", "def mean(xs):\n", "def mean(xs):\n    if not xs:\n        return 0.0\n"),
             _read("/repo/calc/stats.py", base[:3] + ["    if not xs:", "        return 0.0"] + base[3:], 9),
             {"tool": "list_dir", "path": "/repo.orig", "output": ["calc/", "NOTES"]},
             _read("/repo.orig/calc/stats.py", ['"""Old statistics."""'], 5),
             {"tool": "grep", "pattern": "def ", "path": "/repo.orig",
              "output": "/repo.orig/calc/stats.py:3:def mean(v):"},
             _edit("/repo.orig/calc/stats.py", "def mean(v):\n", "def mean(v, w):\n"),
             _read("calc/util.py", ["X = 1"], 1)]
    stop = "event 12 (edit_file: /repo.orig/calc/stats.py) may have written any file; the rest left out"
    init, both = {"1": "from .stats import mean, median"}, ["calc/__init__.py", "calc/stats.py"]
    for root in ("/repo", "/repo/"):
        w, notes = _convert(tmp_path, trace, "--root", root)
        assert w == {"lines": {"calc/__init__.py": init, "calc/stats.py": _numbered(base)},
                     "lengths": {"calc/__init__.py": 1, "calc/stats.py": 7}, "exists": both,
                     "files_exist": both + ["setup.py"], "dirs_exist": ["calc"], "complete_dirs": [".", "calc"]}, root
        assert notes == [stop], root
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {"calc/__init__.py": init, "calc/stats.py": {"4": base[3], "7": base[6]}},
                 "lengths": {"calc/__init__.py": 1}, "exists": both, "files_exist": both, "dirs_exist": [],
                 "complete_dirs": ["calc"]}
    assert notes == ["calc/stats.py: an edit it could not follow; the rest of the file left out", stop]


def test_checkout_state_in_a_listing(tmp_path):
    # A listing names the checkout's version control, caches, virtual environment and install metadata
    # (.git, .pytest_cache, .venv, __pycache__, x.egg-info). They are not the repository's, and the build
    # makes none of them from a name known only to exist (_CHECKOUT_STATE in ghostrepo/ghost.py): they
    # are dropped, and the directory is still whole. Nothing below them is recorded, from a listing, a
    # read or a grep (the build would write a file below most of them whose lines a world has). A
    # listing that failed, whose output is a message and not a list of names, records nothing
    trace = [{"tool": "list_dir", "path": ".",
              "output": [".git/", ".pytest_cache/", ".venv/", "__pycache__/", "calc/", "setup.py", "x.egg-info/"]},
             {"tool": "list_dir", "path": "calc", "output": ["__init__.py", "__pycache__/", "stats.py"]},
             {"tool": "list_dir", "path": "x.egg-info", "output": ["PKG-INFO", "SOURCES.txt", "top_level.txt"]},
             _read("x.egg-info/top_level.txt", ["calc"], 1),
             {"tool": "grep", "pattern": "def mean", "path": ".",
              "output": "calc/stats.py:1:def mean(xs):\n.venv/lib/python3.12/site-packages/numpy/x.py:9:def mean(a):"},
             {"tool": "list_dir", "path": "docs", "output": "Error: docs: No such file or directory"}]
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {"calc/stats.py": {"1": "def mean(xs):"}}, "lengths": {}, "exists": ["calc/stats.py"],
                 "files_exist": ["calc/__init__.py", "calc/stats.py", "setup.py"], "dirs_exist": ["calc"],
                 "complete_dirs": [".", "calc"]}
    assert notes == []
    # ./ and ../ (as ls -a lists them) name no entry of the directory listed
    w, notes = _convert(tmp_path, [{"tool": "list_dir", "path": "calc/sub", "output": ["./", "../", "x.py"]}])
    assert (w["files_exist"], w["dirs_exist"], w["complete_dirs"]) == (["calc/sub/x.py"], [], ["calc/sub"])
    # only the last character of a listed name is a mark: "v@/" is a directory named v@, "w@@" a link
    # named w@ (which keeps calc from being whole)
    trace = [{"tool": "list_dir", "path": "calc", "output": ["v@/", "w@@", "x.py"]},
             {"tool": "list_dir", "path": "calc/v@", "output": ["y.py"]}]
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {}, "lengths": {}, "exists": ["calc/w@"], "files_exist": ["calc/v@/y.py", "calc/x.py"],
                 "dirs_exist": ["calc/v@"], "complete_dirs": ["calc/v@"]}


def test_old_str_that_overlaps_itself(tmp_path):
    # "aa" over a seen 'aaa': str.count finds one occurrence, so a tool that counts so replaces the first,
    # and a tool that counts overlapping occurrences finds two and refuses. The script cannot tell which
    # tool it has, and gives up on the file. (Its search finds both occurrences, so within one line it
    # would give up without the rule.) The rule is needed where the occurrence the script finds overlaps
    # one in lines it has not seen: OLD below occurs at lines 1-3 and 3-5 of m.py, a tool that counts
    # with str.count finds one and replaces lines 1-3, and the script, which saw lines 3-6, finds one at
    # lines 3-5. Mapped there, the read after the edit would put the agent's z = 0 at base line 1
    trace = [_read("s.py", ['s = "aaa"', "t = 1"], 2), _edit("s.py", "aa", "b"),
             _read("s.py", ['s = "ba"', "t = 1"], 2)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"s.py": {"1": 's = "aaa"', "2": "t = 1"}}, {"s.py": 2})
    assert notes == ["s.py: an edit it could not follow; the rest of the file left out"]
    base = ["a = 1", "b = 2", "a = 1", "b = 2", "a = 1", "c = 3"]
    old, text = "a = 1\nb = 2\na = 1\n", "".join(t + "\n" for t in base)
    assert text.count(old) == 1 and text.find(old, 1) == len("a = 1\nb = 2\n")
    trace = [_read("m.py", base[2:], 6, start=3), _edit("m.py", old, "z = 0\n"),
             _read("m.py", ["z = 0", "b = 2", "a = 1", "c = 3"], 4)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"m.py": {str(n): base[n - 1] for n in range(3, 7)}}, {"m.py": 6})
    assert notes == ["m.py: an edit it could not follow; the rest of the file left out"]


def test_old_str_through_the_newline_after_the_last_line_seen(tmp_path):
    # The agent saw lines 4-5 of m.py, whose last line, z = 3, has no newline after it; the view does not
    # show that. OLD "z = 3\n" then occurs only at line 2, which the agent has not seen, and the tool
    # replaces it there. The script does not look for OLD through the newline after the last line of a
    # run of lines it saw, so it gives up on the file; mapped at line 5, the read after the edit would
    # put the agent's lines at base lines 2 and 3
    text, old, new = "a = 1\nz = 3\nb = 2\nc = 4\nz = 3", "z = 3\n", "z = 30\nz = 31\n"
    assert text.count(old) == 1
    trace = [_read("m.py", text.split("\n")[3:], 5, start=4), _edit("m.py", old, new),
             _read("m.py", text.replace(old, new).split("\n"), 6)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"m.py": {"4": "c = 4", "5": "z = 3"}}, {"m.py": 5})
    assert notes == ["m.py: an edit it could not follow; the rest of the file left out"]


def test_edit_that_joins_a_line_to_the_next(tmp_path):
    # OLD ends with the newline after line 1 and NEW does not, so the edit joins line 1 to line 2. The
    # script maps an edit only over the lines OLD covers, so it gives up on the file; taken as a change
    # of line 1 alone, the read after the edit would put base line 4, w = 4, at line 3
    base = ["x = 1", "y = 2", "z = 3", "w = 4"]
    trace = [_read("m.py", base[:2], 4), _edit("m.py", "x = 1\n", "x = 1; "),
             _read("m.py", ["x = 1; y = 2", "z = 3", "w = 4"], 3)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"m.py": {"1": "x = 1", "2": "y = 2"}}, {"m.py": 4})
    assert notes == ["m.py: an edit it could not follow; the rest of the file left out"]


def test_old_str_not_seen_once_in_a_run_of_lines(tmp_path):
    # The agent saw lines 1-2 and 4-5 of p.py, not line 3. OLD "b = 2\nd = 4\n" occurs once in the file,
    # at lines 6-7, and the tool replaces it there, though lines 2 and 4 read as OLD when put together.
    # The script looks for OLD only in lines seen one after another, does not find it, and gives up on
    # the file (with the lines seen put together, the read after the edit would put the agent's bd = 24
    # at base line 8). In q.py it sees OLD twice, yet the tool says it edited the file, as a tool that
    # replaces every occurrence would: it cannot tell which occurrences changed, and gives up on q.py too
    # (with the first taken, the read after the edit would put z = 2 at base line 5)
    base = ["a = 1", "b = 2", "c = 3", "d = 4", "e = 5", "b = 2", "d = 4", "f = 6"]
    q = ["x = 0", "y = 1", "x = 0", "z = 2", "v = 3"]
    trace = [_read("p.py", base[:2], 8), _read("p.py", base[3:5], 8, start=4),
             _edit("p.py", "b = 2\nd = 4\n", "bd = 24\n"), _read("p.py", base[:5] + ["bd = 24", "f = 6"], 7),
             _read("q.py", q[:4], 5), _edit("q.py", "x = 0\n", "x = 0\nw = 9\n"),
             _read("q.py", ["x = 0", "w = 9", "y = 1", "x = 0", "w = 9", "z = 2", "v = 3"], 7)]
    w, notes = _convert(tmp_path, trace)
    assert w["lines"] == {"p.py": {"1": "a = 1", "2": "b = 2", "4": "d = 4", "5": "e = 5"}, "q.py": _numbered(q[:4])}
    assert w["lengths"] == {"p.py": 8, "q.py": 5}
    assert notes == ["p.py: an edit it could not follow; the rest of the file left out",
                     "q.py: an edit it could not follow; the rest of the file left out"]


def test_lines_mapped_through_each_edit(tmp_path):
    # Four edits of m.py: the second above the first, the third of a line the first wrote, the fourth a
    # deletion of lines 1-2 (NEW is empty). Each edit's OLD is looked for in the lines as the edits
    # before it left them, those after an edit moved by the change in line count. The read after the
    # edits maps each line back through every edit, the latest first, to its base number or to none:
    # base lines 5, 9 and 10 come from that read alone, and no line the agent wrote is recorded. A count
    # read after an edit is not the base's length: n.py, which the agent saw first through grep, has none
    base = ["import os", "", "def f():", "    return 1", "", "def g():", "    return 2", "", "def h():",
            "    return 3"]
    text, trace = "".join(t + "\n" for t in base), [_read("m.py", base[:4], 10), _read("m.py", base[5:8], 10, start=6)]
    for old, new in [("def g():\n    return 2\n", "def g():\n    x = 2\n    return x\n"),
                     ("def f():\n    return 1", "def f():\n    # one\n    # two\n    return 1"),
                     ("    x = 2\n", "    x = 2\n    y = 3\n"), ("import os\n\n", "")]:
        assert text.count(old) == 1
        text = text.replace(old, new)
        trace.append(_edit("m.py", old, new))
    after = text.split("\n")[:-1]
    trace += [_read("m.py", after, len(after)), {"tool": "grep", "pattern": "y", "path": ".", "output": "n.py:2:y = 2"},
              _edit("n.py", "y = 2", "y = 2\ny2 = 4"), _read("n.py", ["x = 1", "y = 2", "y2 = 4", "z = 3"], 4)]
    w, notes = _convert(tmp_path, trace)
    assert w["lines"] == {"m.py": _numbered(base), "n.py": {"1": "x = 1", "2": "y = 2", "3": "z = 3"}}
    assert (w["lengths"], notes) == ({"m.py": 10}, [])


def test_reads_it_cannot_number(tmp_path):
    # A read is left out whole where the script cannot be sure of its lines' numbers: rows numbered 1-2
    # under "(lines 1-3 of 3)", so that a line is missing and the numbers after it may have drifted (nl
    # numbers no blank line); output cut off before that last line; a long line wrapped onto a row of its
    # own; an error message. The output is split at "\n" only: a form feed, \x1c, \x85 or \u2028, at
    # which str.splitlines() splits too but which ends no line of a Python file, stays in its line
    wrapped = "x = '" + "a" * 120 + "'"
    shown = ["x = 1", "\x0c", "s = 'a\x1cb'", "t = 'c\x85d'", "u = 'e\u2028f'"]
    trace = [{"tool": "read_file", "path": "a.py", "offset": 1, "limit": 3,
              "output": "     1\tx = 1\n     2\ty = 2\n(lines 1-3 of 3)"},
             {"tool": "read_file", "path": "b.py", "offset": 1, "limit": 3,
              "output": "     1\tx = 1\n     2\ty = 2\n     3\ts = 'cut o"},
             {"tool": "read_file", "path": "c.py", "offset": 1, "limit": 2,
              "output": f"     1\t{wrapped[:72]}\n{wrapped[72:]}\n     2\ty = 2\n(lines 1-2 of 2)"},
             {"tool": "read_file", "path": "d.py", "offset": 1, "limit": 2, "output": "Error: d.py: No such file"},
             _read("e.py", shown, 5)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"], w["exists"], notes) == ({"e.py": _numbered(shown)}, {"e.py": 5}, ["e.py"], [])


def test_two_counts_and_a_third_text(tmp_path):
    # Two reads of a file the agent has not edited count its lines differently: neither count is the
    # length. A line shown with two texts stays out when a third showing agrees with the first
    trace = [_read("a.py", ["x = 1", "y = 2"], 3), _read("a.py", ["x = 1"], 4),
             {"tool": "grep", "pattern": "y", "path": ".", "output": "a.py:2:y = 20"},
             {"tool": "grep", "pattern": "y", "path": ".", "output": "a.py:2:y = 2"},
             _read("a.py", ["z = 3"], 3, start=3)]
    w, notes = _convert(tmp_path, trace)
    assert (w["lines"], w["lengths"]) == ({"a.py": {"1": "x = 1", "3": "z = 3"}}, {})
    assert notes == ["a.py:2: shown with two texts; left out", "a.py: two line counts; the length left out"]


def test_shell_commands(tmp_path):
    # Only a command READ_ONLY allows, with no option but QUIET_OPTIONS, is taken to write no file. A test
    # run with an option that writes files (--basetemp, --junitxml), git diff --output, a redirection, a
    # pipe, a second command (;, &&, a newline), a substitution ($( ), ` `) and a command READ_ONLY does
    # not list (git checkout, which starts as git diff does) may each have written any file: nothing
    # after one is recorded. The options are read as the shell passes them on: quoted or escaped, made
    # by brace expansion, or by a glob at the start of a word (pytest * with a file named
    # --junitxml=glob.xml there), or read by pytest from a file of arguments (@args.txt). In bash each of
    # these wrote a file, and "--basetemp=calc" removed calc/stats.py. A command whose quotes do not
    # close is not read at all. Quotes around a word that is no option change nothing
    read = _read("a.py", ["x = 1"], 1)
    for cmd in ("python -m pytest -q -x -k mean --tb=short tests/test_stats.py", "pytest -v -- tests",
                "git diff --stat -- calc", "git status",
                'python -m pytest -q -k "mean and not median" tests/test_stats.py',
                'pytest -q "tests/test_x.py::test_y[1-2]"'):
        w, notes = _convert(tmp_path, [{"tool": "shell", "command": cmd, "output": ""}, read])
        assert (w["lines"], notes) == ({"a.py": {"1": "x = 1"}}, []), cmd
    for cmd in ("python -m pytest -q --basetemp=tmp", "pytest --junitxml=report.xml", "git diff --output=fix.diff",
                "git diff > fix.diff", "python -m pytest -q | tee log.txt", "git status; git stash",
                "git diff && git checkout .", "pytest $(git diff --name-only)", "pytest `cat tests.txt`",
                "git status\ngit stash", "git checkout -- calc/stats.py", "python setup.py develop", "black .",
                'python -m pytest -q "--junitxml=report.xml"', "pytest \\--junitxml=esc.xml",
                "pytest {--junitxml=brace.xml,}", "pytest @args.txt", 'git diff "--output=fix.diff"',
                "git diff '--output=calc/stats.py'", 'python -m pytest -q "--basetemp=calc"', "pytest *",
                'pytest -q "tests'):
        w, notes = _convert(tmp_path, [{"tool": "shell", "command": cmd, "output": ""}, read])
        assert w["lines"] == {}, cmd
        assert "\n".join(notes) == f"event 1 (shell: {cmd}) may have written any file; the rest left out"


def test_a_read_that_shows_no_line(tmp_path):
    # A read that shows no line, of an empty file or past the end of one, still shows that the file
    # exists. A module the world does not show is taken not to exist, and a failed import of it is
    # logged only at the any tier (docs/own-traces.md): left out of exists, calc/extra.py is not built,
    # and a test that imports it in try/except ImportError fails with nothing logged that withholds a
    # verdict, where the real repository passes it. An empty Python file's length is 0
    trace = [_read("calc/__init__.py", [], 0), _read("calc/extra.py", [], 12, start=40), _read("calc/py.typed", [], 0)]
    assert trace[1]["output"] == "(lines 40-39 of 12)"
    w, notes = _convert(tmp_path, trace)
    assert w == {"lines": {}, "lengths": {"calc/__init__.py": 0, "calc/extra.py": 12},
                 "exists": ["calc/__init__.py", "calc/extra.py", "calc/py.typed"],
                 "files_exist": [], "dirs_exist": [], "complete_dirs": []}
    assert notes == []


@pytest.mark.skipif(subprocess.run([sys.executable, "-c", "import pytest"]).returncode != 0, reason="no pytest")
def test_readme_flow(tmp_path):
    ot = tmp_path / "ot"
    world, ghost, world2, ghost2 = (str(ot / x) for x in ("world.json", "ghost", "world2.json", "ghost2"))
    assert _run("to_world.py", "trace.jsonl", "-o", world)[0] == 0
    rc, out, err = _run("-m", "ghostrepo", "build", world, ghost, "--verifier-from", "../quickstart/repo")
    assert (rc, json.loads(out)) == (0, {"files": {"exact": 1, "filled": 1}, "py_witnessed": 13, "py_kept": 13}), err
    with open(os.path.join(ghost, "calc", "stats.py")) as fh:
        assert fh.read().split("\n")[11:13] == ["def median(xs):", "    raise __GhostGap__(13)"]

    def grade(g, patch, *pytest_args):
        rc, out, err = _run("-m", "ghostrepo", "grade", g, "--patch", "../quickstart/" + patch, "--", *pytest_args)
        return rc, json.loads(out), out

    rc, r, _ = grade(ghost, "fix.diff", "-k", "mean")
    assert (rc, r["verdict"], r["passed"]) == (0, "pass", 2)
    rc, r, _ = grade(ghost, "wrong.diff", "-k", "mean")
    assert (rc, r["verdict"], r["failed"]) == (1, "fail", ["tests/test_stats.py::test_mean_empty"])
    rc, r, out = grade(ghost, "fix.diff")
    assert (rc, r["verdict"], r["hits"]) == (3, "abstain", {"gap": 1})
    assert r["needs"] == ["calc/stats.py:13"] and r["requests"] == [["line", "calc/stats.py", 13]]

    # the owner answers from the real checkout (the README saves grade's output with `>`)
    needs = ot / "grade.json"
    needs.write_text(out)
    rc, out, err = _run("-m", "ghostrepo", "disclose", "../quickstart/repo", world, "--needs", str(needs), "-o", world2)
    assert rc == 0, err
    d = json.loads(out)
    assert (d["disclosed"], d["lines"]) == ({"calc/stats.py": "13-21"}, 9)
    rc, out, err = _run("-m", "ghostrepo", "build", world2, ghost2, "--verifier-from", "../quickstart/repo")
    assert (rc, json.loads(out)) == (0, {"files": {"exact": 2}, "py_witnessed": 22, "py_kept": 22}), err
    rc, r, _ = grade(ghost2, "fix.diff")
    assert (rc, r["verdict"], r["passed"]) == (0, "pass", 3)
    rc, r, _ = grade(ghost2, "wrong.diff")
    assert (rc, r["verdict"], r["failed"]) == (1, "fail", ["tests/test_stats.py::test_mean_empty"])
