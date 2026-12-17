"""Regression tests for what the check of ``0e8d716`` found in the hooks. Each case was reproduced
against a real checkout, and each test fails on ``0e8d716`` but those marked as guards, which hold
on both: what must stay quiet, and what must stay logged.

* Silent: a path built from a variable the hooks cannot evaluate (set by ``read``, or by a ``for``
  loop over ``$(...)``) was not checked (``cat "data/$f"``); nor was a file named by an option
  (``git config -f``, ``git am``, ``git tag -F``, ``tar -X``, ``du -X``, ``git grep -f``); nor a
  directory given ``patch -d`` or ``gcc -I``; nor a directory above the root, or above where the run
  moved or linked a file known in part, given a program that reads all below it (``grep -r ..``,
  ``tar -C "$d" .``, ``cp -rL``); nor a command substitution after a ``cd`` or an assignment, or in
  a loop's body; nor a loop's variable as the program or in a redirection. Silent before
  ``0e8d716`` too: what a subshell's ``cd`` left behind it (``(cd data && ...); cat
  data/notes.txt``), ``xargs -a`` and ``gcc -Iinc``.
* Silent too: a name this process wrote or removed, where another process then put the original
  back; a write through a directory descriptor (an ``opener``), which cleared the same relative
  name in the working directory; and a directory the run made with ``exist_ok=True`` where the
  real checkout has one, then moved below a path the footprint's run found missing.
* False gaps: a ``cd`` or ``env -C`` into a directory made anew (``$(mktemp -d)``) or into ``~``;
  ``git status`` and ``git diff`` where no repository is; ``rg --version``; ``nice rm -f *.tmp``;
  a program that only tells its version, or ``find -exec rm``, before a listing below a missing
  path. And a test's spy on ``os.scandir`` saw the hooks' own listings."""

import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from test_fix3_integration import _main  # noqa: E402
from test_fix5_prefreeze import _regime, _seen, _world  # noqa: E402
from test_fix6_prefreeze import _fp_regime  # noqa: E402
from test_fix7_hooks import _datagaps, _go  # noqa: E402


def _dirs(paths):
    out = set()
    for p in paths:
        d = os.path.dirname(p)
        while d:
            out.add(d)
            d = os.path.dirname(d)
    return out


def _pw(tmp_path, base, part, complete=(".",), extra=None, pre=None):
    """A regime in which the files ``part`` are known by their first line only, the rest whole, the
    directories ``complete`` known complete (all the others exist)."""
    seen = _seen({p: t for p, t in base.items() if p not in part})
    for p in part:
        seen[p] = {1: base[p].splitlines()[0]}
    w = _world(seen, files_exist=set(base), dirs_exist=_dirs(base), complete_dirs=set(complete), **(extra or {}))
    w["lengths"].update({p: len(base[p].splitlines()) for p in part})
    return _regime(tmp_path, base, w, pre=pre)


def _real(py, tmp_path, script):
    r, _ = _go(py, tmp_path, tmp_path / "base", script)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _need(*progs):
    for p in progs:
        if shutil.which(p) is None:
            pytest.skip(p + " is not installed")


OUT = ("import os, subprocess, sys, tempfile\ndef out(*a, **k):\n"
       "    r = subprocess.run(*a, capture_output=True, text=True, **k)\n    print(repr(r.stdout), r.returncode)\n")
GENV = ("genv = dict(os.environ, GIT_AUTHOR_NAME='n', GIT_AUTHOR_EMAIL='a@b', GIT_COMMITTER_NAME='n', "
        "GIT_COMMITTER_EMAIL='a@b', GIT_CONFIG_GLOBAL=os.devnull)\n")
GIT_REPO = (GENV + "d = tempfile.mkdtemp()\n"
            "g = lambda *a: subprocess.run(['git', *a], cwd=d, env=genv, capture_output=True, text=True)\n"
            "g('init', '-q'); open(d + '/f.txt', 'w').write('old\\n'); g('add', '-A'); g('commit', '-qm', 'b')\n")
PATCH = ("From 1111111111111111111111111111111111111111 Mon Sep 17 00:00:00 2001\nFrom: n <a@b>\n"
         "Date: Mon, 1 Jan 2024 00:00:00 +0000\nSubject: [PATCH] change\n\n---\n f.txt | 2 +-\n"
         " 1 file changed, 1 insertion(+), 1 deletion(-)\n\ndiff --git a/f.txt b/f.txt\n"
         "index 0000000..1111111 100644\n--- a/f.txt\n+++ b/f.txt\n@@ -1 +1 @@\n-old\n+new\n--\n2.43.0\n\n")
FIX = "--- notes.txt\n+++ notes.txt\n@@ -1,3 +1,3 @@\n first\n-second\n+SECOND\n third\n"
BASE = {"pkg/__init__.py": "", "data/notes.txt": "first\nsecond\nthird\n", "data/other.txt": "o\n",
        "list.txt": "notes.txt\nother.txt\n", "src/a.txt": "a\n", "src/b.txt": "b\n",
        "excl/excl.txt": "*.log\nb.txt\n", "conf/mod.cfg": "[x]\n\ty = 1\n\tz = 2\n",
        "patches/0001.patch": PATCH, "msg/m.txt": "subject\n\nbody line\n", "fix.patch": FIX,
        "inc/h.h": "#define A 1\n#define B 2\n", "csrc/main.c": "#include \"h.h\"\nint main(void) { return B; }\n"}
PART = ["data/notes.txt", "excl/excl.txt", "conf/mod.cfg", "patches/0001.patch", "msg/m.txt", "inc/h.h"]
ALL = (".", "pkg", "data", "src", "excl", "conf", "patches", "msg", "inc", "csrc")


def _base(tmp_path):
    return _pw(tmp_path, BASE, PART, complete=ALL)


# --- words the hooks cannot evaluate, and option values -------------------------------------------------

READS = {
    # (the script, the record it must give)
    "a variable set by read, from a file": ("out('while read f; do cat \"data/$f\"; done < list.txt', shell=True)\n",
                                            "datagap data"),
    "a variable set by read, from ls": ("out('ls data | while read f; do cat \"data/$f\"; done', shell=True)\n",
                                        "datagap data"),
    "a loop over $(ls)": ("out('for f in $(ls data); do cat \"data/$f\"; done', shell=True)\n", "datagap data"),
    "a loop over backticks": ("out('for f in `cat list.txt`; do cat \"data/$f\"; done', shell=True)\n",
                              "datagap data"),
    "git config -f": ("out(['git', 'config', '-f', 'conf/mod.cfg', '--get', 'x.z'])\n", "datagap conf/mod.cfg"),
    "git config --file=": ("out(['git', 'config', '--file=conf/mod.cfg', 'x.z'])\n", "datagap conf/mod.cfg"),
    "git am": (GIT_REPO + "subprocess.run(['git', '-C', d, 'am', '-q', os.path.abspath('patches/0001.patch')], "
               "env=genv, capture_output=True)\nout(['cat', d + '/f.txt'])\n", "datagap patches/0001.patch"),
    "git tag -F": (GIT_REPO + "subprocess.run(['git', '-C', d, 'tag', '-a', 'v1', '-F', os.path.abspath('msg/m.txt')],"
                   " env=genv)\nout(['git', '-C', d, 'tag', '-n9'])\n", "datagap msg/m.txt"),
    "tar -X": ("d = tempfile.mkdtemp()\nsubprocess.run(['tar', '-cf', d + '/a.tar', '-X', 'excl/excl.txt', 'src'],"
               " check=True)\nout(['tar', '-tf', d + '/a.tar'])\n", "datagap excl/excl.txt"),
    "tar --exclude-from=": ("d = tempfile.mkdtemp()\nsubprocess.run(['tar', '-cf', d + '/a.tar', "
                            "'--exclude-from=excl/excl.txt', 'src'], check=True)\nout(['tar', '-tf', d + '/a.tar'])\n",
                            "datagap excl/excl.txt"),
    "du -X": ("out(['du', '-ab', '-X', 'excl/excl.txt', 'src'])\n", "datagap excl/excl.txt"),
    "du --exclude-from=": ("out(['du', '-ab', '--exclude-from=excl/excl.txt', 'src'])\n", "datagap excl/excl.txt"),
    "git grep -f": ("out(['git', 'grep', '--no-index', '-h', '-f', 'data/notes.txt', '--', 'src'])\n",
                    "datagap data/notes.txt"),
    "patch -d": ("out(['patch', '-s', '-d', 'data', '-p0', '-i', os.path.abspath('fix.patch')])\n", "datagap data"),
    "gcc -I": ("d = tempfile.mkdtemp()\nout(['gcc', '-I', 'inc', '-o', d + '/m', 'csrc/main.c'])\n", "datagap inc"),
    "gcc -Iinc": ("d = tempfile.mkdtemp()\nout(['gcc', '-Iinc', '-o', d + '/m', 'csrc/main.c'])\n", "datagap inc"),
    "cc -I in a shell": ("d = tempfile.mkdtemp()\nout('cc -I inc -o ' + d + '/m csrc/main.c 2>/dev/null', shell=True)\n",
                         "datagap inc"),
    "xargs -a": ("out(['xargs', '-a', 'data/notes.txt', 'echo'])\n", "datagap data/notes.txt"),
    "xargs --arg-file=": ("out(['xargs', '--arg-file=data/notes.txt', 'echo'])\n", "datagap data/notes.txt"),
}


@pytest.mark.parametrize("how", sorted(READS))
def test_a_file_known_in_part_read_through_a_variable_or_an_option_is_a_data_gap(tmp_path, py, how):
    script, rec = READS[how]
    _need(*{"patch -d": ["patch"], "gcc -I": ["gcc"], "gcc -Iinc": ["gcc"], "cc -I in a shell": ["cc"]}.get(how, []))
    dst = _base(tmp_path)
    r, hits = _go(py, tmp_path, dst, OUT + script)
    assert r.returncode == 0, r.stderr
    # on 0e8d716: nothing logged
    assert rec in _main(hits), (r.stdout, r.stderr, hits)


SHELL = {
    "a loop's variable as the program": "for c in cat; do $c data/notes.txt; done",
    "a loop's variable in a redirection": "for f in data/notes.txt; do grep -c second < \"$f\"; done",
    "a substitution after cd": "cd data && x=$(cat notes.txt) && echo \"$x\"",
    "a substitution after an assignment": "F=data/notes.txt; echo \"$(cat $F)\"",
    "a substitution in a loop's body": "for f in data/*.txt; do echo \"$(cat $f)\"; done",
    "a read after a subshell's cd": "(cd data && true); cat data/notes.txt",
}


@pytest.mark.parametrize("how", sorted(SHELL))
def test_a_shell_line_that_reads_a_file_known_in_part_is_a_data_gap(tmp_path, py, how):
    dst = _base(tmp_path)
    script = OUT + "out({!r}, shell=True)\n".format(SHELL[how])
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout != _real(py, tmp_path, script), r.stdout
    # on 0e8d716: nothing logged
    assert _datagaps(_main(hits)), (r.stdout, r.stderr, hits)


# --- a directory above the root, or above where a run moved or linked a file known in part -------------

MOVED = "d = tempfile.mkdtemp()\nos.makedirs(d + '/in')\n"
ABOVE = {
    "grep -r ..": "out(['grep', '-rlq', 'second', '..'])\n",
    "tar -C of the directory above a rename's": (
        MOVED + "os.rename('data/notes.txt', d + '/in/notes.txt')\n"
        "try:\n    subprocess.run(['tar', '-cf', d + '.tar', '-C', d, '.'], check=True)\n"
        "finally:\n    os.rename(d + '/in/notes.txt', 'data/notes.txt')\nout(['tar', '-xOf', d + '.tar', './in/notes.txt'])\n"),
    "cp -r of the directory above a link's": (
        MOVED + "os.link('data/notes.txt', d + '/in/notes.txt')\n"
        "subprocess.run(['cp', '-r', d, d + '2'], check=True)\nout(['cat', d + '2/in/notes.txt'])\n"),
    "cp -rL of the directory above a symbolic link's": (
        MOVED + "os.symlink(os.path.abspath('data/notes.txt'), d + '/in/notes.txt')\n"
        "subprocess.run(['cp', '-rL', d, d + '2'], check=True)\nout(['cat', d + '2/in/notes.txt'])\n"),
}


@pytest.mark.parametrize("how", sorted(ABOVE))
def test_a_program_that_reads_all_below_a_directory_above_one_known_in_part_is_a_data_gap(tmp_path, py, how):
    dst = _base(tmp_path)
    r, hits = _go(py, tmp_path, dst, OUT + ABOVE[how])
    assert r.returncode == 0, r.stderr
    # on 0e8d716: nothing logged
    assert _datagaps(_main(hits)), (r.stdout, r.stderr, hits)


def test_guard_a_program_not_known_given_the_directory_above_the_root_is_no_data_gap(tmp_path, py):
    # it may take its words for anything (pathchk, getopt, perl -e): only a program known to read
    # all below a directory reads one above the root
    _need("pathchk")
    dst = _base(tmp_path)
    r, hits = _go(py, tmp_path, dst, OUT + "out(['pathchk', '..'])\n")
    assert r.returncode == 0, r.stderr
    assert not _datagaps(hits), hits


# --- the follow ------------------------------------------------------------------------------------------

CHILD_REPLACE = ("subprocess.run([sys.executable, '-c', \"import os; os.replace('data/notes.bak', 'data/notes.txt')\"],"
                 " check=True)\n")
BACK = {
    "renamed aside, written anew, renamed back by a child": (
        "os.rename('data/notes.txt', 'data/notes.bak')\nopen('data/notes.txt', 'w').write('test\\n')\n" + CHILD_REPLACE),
    "linked aside, removed, renamed back by a child": (
        "os.link('data/notes.txt', 'data/notes.bak')\nos.remove('data/notes.txt')\n" + CHILD_REPLACE),
    "renamed aside, made and removed, renamed back by a child": (
        "os.rename('data/notes.txt', 'data/notes.bak')\nopen('data/notes.txt', 'w').close()\n"
        "os.remove('data/notes.txt')\n" + CHILD_REPLACE),
    "renamed aside, written anew, moved back by mv": (
        "os.rename('data/notes.txt', 'data/notes.bak')\nopen('data/notes.txt', 'w').write('test\\n')\n"
        "subprocess.run('mv data/notes.bak data/notes.txt', shell=True, check=True)\n"),
}


@pytest.mark.parametrize("how", sorted(BACK))
def test_a_file_known_in_part_put_back_by_another_process_where_this_one_wrote_is_a_data_gap(tmp_path, py, how):
    dst = _base(tmp_path)
    script = "import os, subprocess, sys\n" + BACK[how] + "print(repr(open('data/notes.txt').read()))\n"
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["'first\\n\\n\\n'"], r.stdout
    # on 0e8d716: nothing logged
    assert "datagap data/notes.txt" in _main(hits), hits


def test_a_write_through_a_directory_descriptor_leaves_the_same_name_here_known_in_part(tmp_path, py):
    dst = _base(tmp_path)
    script = ("import os, tempfile, functools\nd = tempfile.mkdtemp()\nos.makedirs(os.path.join(d, 'data'))\n"
              "fd = os.open(d, os.O_RDONLY)\n"
              "with open('data/notes.txt', 'w', opener=functools.partial(os.open, dir_fd=fd)) as fh:\n"
              "    fh.write('out\\n')\nos.close(fd)\n"
              "print(repr(open(os.path.join(d, 'data/notes.txt')).read()))\nprint(repr(open('data/notes.txt').read()))\n")
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 0e8d716: nothing logged
    assert "datagap data/notes.txt" in _main(hits), (r.stdout, hits)


MADE = {"pkg/__init__.py": "", "pkg/mod.py": "X = 1\n", "pkg/extra/a.txt": "a\n", "pkg/extra/b.txt": "b\n",
        "output/r1.json": "{}\n", "output/r2.json": "{}\n", "tests/test_x.py": "def test_x():\n    pass\n"}
MOVE_LS = ("os.makedirs('build', exist_ok=True)\nos.rename({src!r}, 'build/x')\n"
           "try:\n    print(sorted(os.listdir('build/x')))\nfinally:\n    os.rename('build/x', {src!r})\n")


@pytest.mark.parametrize("src", ["pkg/extra", "output"])
def test_a_directory_made_with_exist_ok_where_the_checkout_has_one_is_no_directory_of_the_run(tmp_path, py, src):
    seen = _seen({p: MADE[p] for p in ("pkg/__init__.py", "pkg/mod.py", "tests/test_x.py")})
    dst = _regime(tmp_path, MADE, _world(seen, known_absent={"build"}))
    script = "import os\nos.makedirs({!r}, exist_ok=True)\n".format(src) + MOVE_LS.format(src=src)
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout != _real(py, tmp_path, script), r.stdout
    # on 0e8d716: nothing logged (the run's own directory, moved below a missing path)
    assert _main(hits), (r.stdout, hits)


# --- false gaps ----------------------------------------------------------------------------------------

QUIET = {
    "cd into $(mktemp -d)": "cd \"$(mktemp -d)\" && cat data/notes.txt 2>/dev/null; echo rc=$?",
    "cd into a variable set to $(mktemp -d)": "T=$(mktemp -d); cd \"$T\" && cat data/notes.txt 2>/dev/null; echo rc=$?",
    "cd into backticks of mktemp -d": "cd `mktemp -d` && cat data/notes.txt 2>/dev/null; echo rc=$?",
    "env -C $(mktemp -d)": "env -C \"$(mktemp -d)\" cat data/notes.txt 2>/dev/null; echo rc=$?",
    "cd ~ with a known HOME": "cd ~ && grep -r zzzzqqq . 2>/dev/null; echo ok",
    "git init in $(mktemp -d)": ("cd \"$(mktemp -d)\" && git init -q && echo x > f && git add -A && "
                                 "git commit -qm m && git log --format=%s"),
    "git status where no repository is": "git status --porcelain 2>/dev/null; echo rc=$?",
    "git diff where no repository is": "git diff --stat 2>/dev/null; echo rc=$?",
    "rg --version": "rg --version >/dev/null; echo rc=$?",
    "rg --type-list": "rg --type-list >/dev/null; echo rc=$?",
    "nice rm -f *.tmp": "nice rm -f *.tmp; echo done",
    "timeout rm -f *.tmp": "timeout 5 rm -f *.tmp; echo done",
}


@pytest.mark.parametrize("how", sorted(QUIET))
def test_a_line_that_reads_nothing_known_in_part_logs_nothing(tmp_path, py, how):
    if how.startswith("rg"):
        _need("rg")
    # the root not known complete: a listing of it is a gap
    dst = _pw(tmp_path, BASE, PART, complete=tuple(d for d in ALL if d != "."))
    script = (OUT + GENV + "genv['HOME'] = tempfile.mkdtemp()\n"
              "out({!r}, shell=True, env=genv)\n".format(QUIET[how]))
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout == _real(py, tmp_path, script), r.stdout
    # on 0e8d716: datagap data/notes.txt (., the temporary directory), dirgap .
    assert _main(hits) == [], hits


LOGGED = {
    "cd into a directory from $(pwd)": "D=$(pwd); cd \"$D\" && cat data/notes.txt",
    "a subshell's cd into $(mktemp -d)": "(cd \"$(mktemp -d)\" && true); cat data/notes.txt",
    "cd - back from $(mktemp -d)": "cd \"$(mktemp -d)\" && cd - >/dev/null && cat data/notes.txt",
    "git diff of two paths where no repository is": "git diff data/notes.txt data/other.txt | grep -c second",
    "git diff of a path from $(...) where no repository is":
        "git diff data/other.txt \"$(echo data/notes.txt)\" | grep -c second",
    "git init, then git status": "git init -q && git status --porcelain --untracked-files=all | sort",
}


@pytest.mark.parametrize("how", sorted(LOGGED))
def test_guard_a_line_that_reads_a_file_known_in_part_stays_logged(tmp_path, py, how):
    dst = _pw(tmp_path, BASE, PART, complete=tuple(d for d in ALL if d != "."))
    script = OUT + GENV + "out({!r}, shell=True, env=genv)\n".format(LOGGED[how])
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert _main(hits), (r.stdout, hits)


TEMPLATES = {"pkg/__init__.py": "", "pkg/templates/a.html": "<a/>\n", "pkg/templates/b.html": "<b/>\n",
             "tests/test_x.py": "def test_x():\n    pass\n"}
HEAD = "import os, subprocess, tempfile\nopen('pkg/templates/a.html').read()\n"
MAKE_X = "os.makedirs('build/templates', exist_ok=True)\nopen('build/templates/x.html', 'w').write('x')\n"
LS = "print(sorted(os.listdir('build/templates')))\n"
NO_TAINT = {
    "a program not known, asked its version": "subprocess.run(['openssl', 'version'], capture_output=True)\n",
    "node --version": "subprocess.run(['node', '--version'], capture_output=True)\n",
    "find -exec rm outside the repository": (
        "d = tempfile.mkdtemp()\nopen(d + '/x.pyc', 'w').close()\n"
        "subprocess.run(['find', d, '-name', '*.pyc', '-exec', 'rm', '-f', '{}', '+'], check=True)\n"),
}


@pytest.mark.parametrize("how", sorted(NO_TAINT))
def test_a_program_that_moves_nothing_keeps_what_the_run_made_below_a_missing_path_quiet(tmp_path, py, how):
    _need({"a program not known, asked its version": "openssl", "node --version": "node"}.get(how, "find"))
    script = HEAD + NO_TAINT[how] + MAKE_X + LS
    b, dst, facts, whole = _fp_regime(tmp_path, py, TEMPLATES, script)
    assert "build" in facts["known_absent"], facts
    r, hits = _go(py, tmp_path, dst, script)
    # on 0e8d716: dirgap build/templates
    assert r.stdout.split() == ["['x.html']"] and _main(hits) == [], (r.stdout, r.stderr, hits)


def test_guard_a_name_known_only_to_exist_listed_by_a_program_stays_a_gap(tmp_path, py):
    # changelog.d is written as an empty file, but it is a directory of the repository: a listing
    # of it is a gap even though it is a file here
    base = {"pkg/__init__.py": "", "changelog.d/1.feature.rst": "one\n", "data/notes.txt": "first\nsecond\n"}
    seen = _seen({"pkg/__init__.py": ""})
    seen["data/notes.txt"] = {1: "first"}
    w = _world(seen, files_exist={"pkg/__init__.py", "data/notes.txt"}, dirs_exist={"pkg", "data"},
               complete_dirs={".", "pkg", "data"})
    w["exists"] = set(w["exists"]) | {"changelog.d"}
    w["lengths"]["data/notes.txt"] = 2
    dst = _regime(tmp_path, base, w)
    r, hits = _go(py, tmp_path, dst, OUT + "out(['ls', 'changelog.d', 'data/notes.txt'])\n")
    assert r.returncode == 0, r.stderr
    assert "dirgap changelog.d" in _main(hits), hits


SPY = ("from unittest import mock\nreal_scandir = os.scandir\ncalls = []\n"
       "def spy(p='.'):\n    calls.append(str(p))\n    return real_scandir(p)\n")


@pytest.mark.parametrize("cmd", [["find", "data", "-name", "zz"], ["grep", "-rq", "zz", "src"]])
def test_a_spy_on_os_scandir_sees_no_listing_of_the_hooks(tmp_path, py, cmd):
    dst = _base(tmp_path)
    script = (OUT + SPY + "with mock.patch('os.scandir', spy):\n"
              "    subprocess.run({!r}, capture_output=True)\nprint(len(calls))\n".format(cmd))
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 0e8d716: 1 (the hooks' own scan below the directory)
    assert r.stdout.split() == ["0"], (r.stdout, hits)
