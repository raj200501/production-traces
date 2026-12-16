"""Regression tests for what the check of ``02adb88`` found in the hooks. Each case was reproduced
against a real checkout, and each test fails on ``02adb88`` but those marked as guards, which hold
on both: what must stay quiet, and what must stay logged.

* Below a path the verifier footprint's run found missing, listing what the run made itself was
  logged once any program but a hooked Python had run (``platform.platform()`` runs ``uname -p``,
  ``git --version``, ``cat``, ``sleep``), or once the run renamed a directory it made under a
  random name (``mkdtemp``, then a rename into place). A program the hooks know switches the
  exemption off only if it can put there what it was not named (``mv``, ``xargs``, ``cpio``, one
  they do not know); what a program lists or copies is checked as it is given it, as Python's own
  listings are, and so is a shell's glob, in the footprint's run too.
* Still silent there: a directory moved below it whose own entries are known but not those below
  them; a directory renamed through a link the run made; a missing path inside a test directory;
  a copy made in a command substitution (``$(...)``, backticks); names a pipe took from ``ls``.
* A link to a file known in part made by ``ln -s`` or ``os.symlink`` was not followed by a program
  that reads through it: ``cp -rL``, ``tar -h``, ``zip -r``, ``cat build/*``.
* The follow of files known in part: a link or a rename that failed (``EEXIST``, ``ENOTEMPTY``)
  onto a name that held one took its place; one moved aside and copied back, or rewritten, by
  another process (a child Python, a shell script) was no longer one; a file the run wrote where
  it had removed one, its inode reused, was taken for it; every directory above one, up to ``/``,
  was taken for a directory holding one (``cp f .``, ``make -C .``, ``stat /``); and a thread's
  follow could break another's (a set changed while a move was scanning it).
* Programs: separators and patterns (``cut -d /``, ``tr / .``, ``grep -c .``) were taken for
  directories, and a directory given as a destination (``cp f data/``, ``tar -x -C data``, ``git
  init .``) for one read. Not logged: ``env -C`` with a directory the hooks cannot evaluate,
  ``git check-ignore`` with ``.gitignore`` known in part, ``chmod --reference`` to a file known in
  part (its mode)."""

import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from test_fix3_integration import _main  # noqa: E402
from test_fix5_prefreeze import _regime, _seen, _world  # noqa: E402
from test_fix6_prefreeze import _fp_regime  # noqa: E402
from test_fix7_hooks import _datagaps, _go  # noqa: E402


def _part(tmp_path, files, part, known_absent=(), pre=None):
    """A regime in which the files ``part`` are known by their first line only, the rest whole."""
    seen = _seen({p: t for p, t in files.items() if p not in part})
    for p in part:
        seen[p] = {1: files[p].splitlines()[0]}
    w = _world(seen, known_absent=set(known_absent))
    w["lengths"].update({p: len(files[p].splitlines()) for p in part})
    return _regime(tmp_path, files, w, pre=pre)


def _real(py, tmp_path, script):
    """``script`` in the checkout the regime was built from (after the regime's run)."""
    r, _ = _go(py, tmp_path, tmp_path / "base", script)
    assert r.returncode == 0, r.stderr
    return r.stdout


# --- the listing exemption below a path the footprint's run found missing -----------------------------

TEMPLATES = {"pkg/__init__.py": "", "pkg/templates/a.html": "<a/>\n", "pkg/templates/b.html": "<b/>\n",
             "pkg/templates/c.html": "<c/>\n", "tests/test_x.py": "def test_x():\n    pass\n",
             "tests/data/one.txt": "1\n"}
HEAD = "import os, shutil, subprocess, sys\nopen('pkg/templates/a.html').read()\n"
MAKE_X = "os.makedirs('build/templates', exist_ok=True)\nopen('build/templates/x.html', 'w').write('x')\n"
LS = "print(sorted(os.listdir('build/templates')))\n"
QUIET = {
    "platform.platform() (uname -p)": "import platform\nplatform.platform()\n" + MAKE_X,
    "ctypes.util.find_library": "import ctypes.util\nctypes.util.find_library('c')\n" + MAKE_X,
    "git --version": "subprocess.run(['git', '--version'], capture_output=True)\n" + MAKE_X,
    "git rev-parse": "subprocess.run(['git', 'rev-parse', '--git-dir'], capture_output=True)\n" + MAKE_X,
    "cat of a test file": "subprocess.run(['cat', 'tests/data/one.txt'], capture_output=True)\n" + MAKE_X,
    "sleep": "subprocess.run(['sleep', '0'])\n" + MAKE_X,
    "a shell pipe": "subprocess.run('echo x | wc -l', shell=True, capture_output=True)\n" + MAKE_X,
    "git --version after the run made it": MAKE_X + "subprocess.run(['git', '--version'], capture_output=True)\n",
    "mkdtemp, then renamed into place": "import tempfile\nd = tempfile.mkdtemp(dir='.')\n"
                                        "open(os.path.join(d, 'x.html'), 'w').write('x')\n"
                                        "os.makedirs('build', exist_ok=True)\nos.rename(d, 'build/templates')\n",
}


@pytest.mark.parametrize("how", sorted(QUIET))
def test_a_program_that_puts_nothing_there_keeps_what_the_run_made_below_a_missing_path_quiet(tmp_path, py, how):
    script = HEAD + QUIET[how] + LS
    b, dst, facts, whole = _fp_regime(tmp_path, py, TEMPLATES, script)
    assert "build" in facts["known_absent"], facts
    r, hits = _go(py, tmp_path, b, script)
    assert r.stdout.split() == ["['x.html']"], (r.stdout, r.stderr)
    r, hits = _go(py, tmp_path, dst, script)
    # on 02adb88: dirgap build/templates
    assert r.stdout.split() == ["['x.html']"] and _main(hits) == [], (r.stdout, r.stderr, hits)


ASSETS = {"pkg/__init__.py": "", "assets/README": "readme\n", "assets/templates/a.html": "<a/>\n",
          "assets/templates/b.html": "<b/>\n", "assets/templates/c.html": "<c/>\n"}
KNOWN_DIR = ("import os, shutil\nprint(sorted(os.listdir('assets')))\nopen('assets/README').read()\n"
             "open('assets/templates/a.html').read()\nos.makedirs('build', exist_ok=True)\n"
             "{mv}('assets', 'build/assets')\n"
             "try:\n    print(sorted(os.listdir('build/assets/templates')))\n"
             "finally:\n    {mv}('build/assets', 'assets')\n")
SH = "subprocess.run({!r}, shell=True, check=True)\n"
BELOW = {
    # (the base, the script, whether the reconstruction can list it as the real checkout does)
    "a directory whose own entries are known, renamed": (ASSETS, KNOWN_DIR.format(mv="os.rename"), False),
    "a directory whose own entries are known, moved": (ASSETS, KNOWN_DIR.format(mv="shutil.move"), False),
    "renamed through a link the run made in the missing path": (
        TEMPLATES, HEAD + "os.makedirs('build', exist_ok=True)\nos.symlink(os.path.abspath('pkg'), 'build/src')\n"
        "os.rename('build/src/templates', 'build/templates')\n"
        "try:\n    " + LS + "finally:\n    os.rename('build/templates', 'pkg/templates')\n", False),
    "renamed through a link the run made in the repository": (
        TEMPLATES, HEAD + "os.makedirs('build', exist_ok=True)\nos.symlink('pkg', 'alias')\n"
        "os.rename('alias/templates', 'build/templates')\n"
        "try:\n    " + LS + "finally:\n    os.rename('build/templates', 'pkg/templates')\n", False),
    "cp -r into a missing path in a test directory": (
        TEMPLATES, HEAD + "os.makedirs('tests/out', exist_ok=True)\n"
        "subprocess.run(['cp', '-r', 'pkg/templates', 'tests/out/templates'], check=True)\n"
        "print(sorted(os.listdir('tests/out/templates')))\n", False),
    "moved into a missing path in a test directory": (
        TEMPLATES, HEAD + "os.makedirs('tests/out', exist_ok=True)\nshutil.move('pkg/templates', 'tests/out/templates')\n"
        "try:\n    print(sorted(os.listdir('tests/out/templates')))\n"
        "finally:\n    shutil.move('tests/out/templates', 'pkg/templates')\n", False),
    "cp -r in a command substitution": (
        TEMPLATES, HEAD + "os.makedirs('build', exist_ok=True)\n"
        + SH.format('echo "$(cp -r pkg/templates build/templates)"') + LS, False),
    "cp -r in backticks": (
        TEMPLATES, HEAD + "os.makedirs('build', exist_ok=True)\n"
        + SH.format("x=`cp -r pkg/templates build/templates`") + LS, False),
    "os.system and a command substitution": (
        TEMPLATES, HEAD + "os.makedirs('build', exist_ok=True)\n"
        "os.system('echo $(cp -r pkg/templates build/templates) >/dev/null')\n" + LS, False),
    "names from ls, read in a loop": (
        TEMPLATES, HEAD + "os.makedirs('build/templates', exist_ok=True)\n"
        + SH.format('ls pkg/templates | while read f; do touch "build/templates/$f"; done') + LS, False),
    "names from ls, given to xargs": (
        TEMPLATES, HEAD + "os.makedirs('build/templates', exist_ok=True)\n"
        + SH.format("ls pkg/templates | xargs -I{} touch build/templates/{}") + LS, False),
    # a shell's glob is listed in the footprint's run too: the regime has the names it matched
    "names from a glob, touched in a loop": (
        TEMPLATES, HEAD + "os.makedirs('build/templates', exist_ok=True)\n"
        + SH.format('for f in pkg/templates/*.html; do touch "build/templates/${f##*/}"; done') + LS, True),
    "names from a glob, written in a loop": (
        TEMPLATES, HEAD + "os.makedirs('build/templates', exist_ok=True)\n"
        + SH.format('for f in pkg/templates/*.html; do echo x > "build/templates/${f##*/}"; done') + LS, True),
    "a glob linked from another directory": (
        TEMPLATES, HEAD + "os.makedirs('build/templates', exist_ok=True)\n"
        + SH.format("cd build/templates && ln -s ../../pkg/templates/*.html .") + LS, True),
    "a glob under $PWD, linked": (
        TEMPLATES, HEAD + "os.makedirs('build/templates', exist_ok=True)\n"
        + SH.format('ln -s "$PWD"/pkg/templates/*.html build/templates/') + LS, True),
}


@pytest.mark.parametrize("how", sorted(BELOW))
def test_what_the_run_put_below_a_missing_path_is_listed_as_the_real_checkout_lists_it_or_as_a_gap(tmp_path, py,
                                                                                                    how):
    base, script, same = BELOW[how]
    b, dst, facts, whole = _fp_regime(tmp_path, py, base, script)
    assert facts["known_absent"] & {"build", "tests/out"}, facts
    real, _ = _go(py, tmp_path, b, script)
    assert real.returncode == 0, real.stderr
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 02adb88: what the reconstruction has of the directory (['a.html']), nothing logged
    if same:
        assert r.stdout == real.stdout and _main(hits) == [], (real.stdout, r.stdout, hits)
    else:
        assert _main(hits), (real.stdout, r.stdout, hits)


def test_guard_a_glob_given_to_rm_is_no_listing_and_one_given_to_cat_is(tmp_path, py):
    """A guard: what ``rm`` matched is gone in the real checkout as well, whatever else the
    directory holds there (a directory whose entries are not all known); a listing after it is
    still checked. (A glob is a listing in the footprint's run, ``rm``'s too: a footprint regime
    has those directories' names.)"""
    dst = _part(tmp_path, NOTES, ["data/notes.txt"])
    script = "import os, subprocess\n" + SH.format("rm -f data/*.bak")
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0 and _main(hits) == [], (r.stderr, hits)
    r, hits = _go(py, tmp_path, dst, script + "print(sorted(os.listdir('data')))\n")
    assert "dirgap data" in hits, hits


# --- a link to a file known in part, read through by a program -----------------------------------------

NOTES = {"pkg/__init__.py": "", "data/notes.txt": "first\nsecond\nthird\n",
         "tests/test_x.py": "def test_x():\n    pass\n"}
LN_HEAD = "import os, subprocess\nos.makedirs('build', exist_ok=True)\n"
LN_S = "subprocess.run(['ln', '-s', os.path.abspath('data/notes.txt'), 'build/notes.txt'], check=True)\n"
OS_SYMLINK = "os.symlink(os.path.abspath('data/notes.txt'), 'build/notes.txt')\n"
CP_RL = "subprocess.run(['cp', '-rL', 'build', 'build2'], check=True)\nprint(repr(open('build2/notes.txt').read()))\n"
THROUGH = {
    "ln -s, then cp -rL": LN_S + CP_RL,
    "os.symlink, then cp -rL": OS_SYMLINK + CP_RL,
    "ln -s, then tar -h": LN_S + "import tarfile\nsubprocess.run(['tar', '-chf', 'build2.tar', 'build'], check=True)\n"
                                 "with tarfile.open('build2.tar') as t:\n"
                                 "    print(repr(t.extractfile('build/notes.txt').read().decode()))\n",
    "ln -s, then zip -r": LN_S + "import zipfile\nsubprocess.run(['zip', '-qr', 'build2.zip', 'build'], check=True)\n"
                                 "print(repr(zipfile.ZipFile('build2.zip').read('build/notes.txt').decode()))\n",
    "ln -s, then cat build/*": LN_S + "print(repr(subprocess.run('cat build/*', shell=True, capture_output=True,"
                                      " text=True).stdout))\n",
}


@pytest.mark.parametrize("how", sorted(THROUGH))
def test_a_file_known_in_part_read_through_a_link_by_a_program_is_a_data_gap(tmp_path, py, how):
    if "zip" in how and not shutil.which("zip"):
        pytest.skip("no zip here")
    dst = _part(tmp_path, NOTES, ["data/notes.txt"], known_absent={"build", "build2"})
    r, hits = _go(py, tmp_path, dst, LN_HEAD + THROUGH[how])
    assert r.returncode == 0, r.stderr
    # on 02adb88: 'first\n\n\n', nothing logged
    assert r.stdout.split() == ["'first\\n\\n\\n'"] and _datagaps(_main(hits)), (r.stdout, hits)


# --- the follow of files known in part ------------------------------------------------------------------

TWO = {"pkg/__init__.py": "", "data/notes.txt": "first\nsecond\nthird\n", "data/other.txt": "uno\ndos\ntres\n"}
TWO_PART = ["data/notes.txt", "data/other.txt"]
LINK_FAILS = ("try:\n    os.link('data/other.txt', {0!r})\nexcept FileExistsError:\n    print('exists')\n")
HELD = {
    # (the script, the base and what is known in part if not TWO's)
    "a link onto it that fails (it exists)": (
        "os.makedirs('work')\nos.link('data/notes.txt', 'work/input.txt')\n" + LINK_FAILS.format("work/input.txt")
        + "print(repr(open('work/input.txt').read()))\n", None),
    "the same, outside the repository": (
        "import tempfile\nd = tempfile.mkdtemp()\nos.link('data/notes.txt', os.path.join(d, 'input.txt'))\n"
        "try:\n    os.link('data/other.txt', os.path.join(d, 'input.txt'))\nexcept FileExistsError:\n"
        "    print('exists')\nprint(repr(open(os.path.join(d, 'input.txt')).read()))\n", None),
    "renamed there, then a link onto it that fails": (
        "os.makedirs('work')\nos.rename('data/notes.txt', 'work/input.txt')\n" + LINK_FAILS.format("work/input.txt")
        + "print(repr(open('work/input.txt').read()))\n", None),
    "the same, read by cat": (
        "import subprocess\nos.makedirs('work')\nos.link('data/notes.txt', 'work/input.txt')\n"
        + LINK_FAILS.format("work/input.txt")
        + "print(repr(subprocess.run(['cat', 'work/input.txt'], capture_output=True, text=True).stdout))\n", None),
    "two swapped, then a link onto one that fails": (
        "os.rename('data/notes.txt', 'data/tmp')\nos.rename('data/other.txt', 'data/notes.txt')\n"
        "os.rename('data/tmp', 'data/other.txt')\n" + LINK_FAILS.format("data/notes.txt")
        + "print(repr(open('data/notes.txt').read()))\n", None),
    "a directory renamed onto one not empty": (
        "os.rename('fixtures/v1', 'work')\n"
        "try:\n    os.rename('fixtures/v2', 'work')\nexcept OSError as e:\n    print(type(e).__name__)\n"
        "print(repr(open('work/config.txt').read()))\n",
        (dict(TWO, **{"fixtures/v1/config.txt": "a=1\nb=2\nc=3\n", "fixtures/v2/config.txt": "a=9\nb=8\nc=7\n"}),
         ["fixtures/v1/config.txt", "fixtures/v2/config.txt"])),
}


@pytest.mark.parametrize("how", sorted(HELD))
def test_a_move_that_fails_onto_a_name_holding_a_file_known_in_part_leaves_it_one(tmp_path, py, how):
    script, other = HELD[how]
    base, part = other or (TWO, TWO_PART)
    dst = _part(tmp_path, base, part)
    r, hits = _go(py, tmp_path, dst, "import os\n" + script)
    assert r.returncode == 0, r.stderr
    real = _real(py, tmp_path, "import os\n" + script)
    assert r.stdout != real, (r.stdout, real)
    # on 02adb88: what the reconstruction has of it, nothing logged
    assert _datagaps(_main(hits)), (r.stdout, hits)


BACK = {
    "a child Python copies it back": (
        "import subprocess, sys\nos.rename('data/notes.txt', 'data/notes.bak')\n"
        "subprocess.run([sys.executable, '-c', \"import shutil; shutil.copy('data/notes.bak', 'data/notes.txt')\"],"
        " check=True)\nprint(repr(open('data/notes.txt').read()))\n"),
    "a shell script copies it back": (
        "import subprocess\nos.rename('data/notes.txt', 'data/notes.bak')\n"
        "subprocess.run(['sh', 'tests/restore.sh'], check=True)\nprint(repr(open('data/notes.txt').read()))\n"),
    "a child Python rewrites it where it was linked": (
        "import subprocess, sys\nos.makedirs('work')\nos.link('data/notes.txt', 'work/in.txt')\n"
        "subprocess.run([sys.executable, '-c', \"import os; s = open('work/in.txt').read().upper(); "
        "open('work/in.tmp', 'w').write(s); os.replace('work/in.tmp', 'work/in.txt')\"], check=True)\n"
        "print(repr(open('work/in.txt').read()))\n"),
}


@pytest.mark.parametrize("how", sorted(BACK))
def test_a_file_known_in_part_copied_back_or_rewritten_by_another_process_is_still_a_data_gap(tmp_path, py, how):
    base = dict(TWO, **{"tests/restore.sh": "cp data/notes.bak data/notes.txt\n"})
    dst = _part(tmp_path, base, TWO_PART)
    r, hits = _go(py, tmp_path, dst, "import os\n" + BACK[how])
    assert r.returncode == 0, r.stderr
    # on 02adb88: 'first\n\n\n' (or its upper case), nothing logged
    assert _datagaps(_main(hits)), (r.stdout, r.stderr, hits)


REUSE = ("os.rename('data/notes.txt', d + '/n.txt')\nos.remove(d + '/n.txt')\n"
         "open(d + '/n.txt', 'w').write('mine\\n')\nprint(repr(open(d + '/n.txt').read()))\n")
REMOVED = {
    "beside the repository": "d = os.path.abspath('../side')\nos.makedirs(d, exist_ok=True)\n" + REUSE
                             + "import shutil\nshutil.rmtree(d)\n",
    "in a temporary directory": "import tempfile\nd = tempfile.mkdtemp()\n" + REUSE,
    "in the repository": "d = 'data'\n" + REUSE,
}


@pytest.mark.parametrize("where", sorted(REMOVED))
def test_a_file_the_run_writes_where_it_removed_one_known_in_part_is_no_data_gap(tmp_path, py, where):
    # the file system may give the new file the removed one's inode
    dst = _part(tmp_path, TWO, TWO_PART)
    r, hits = _go(py, tmp_path, dst, "import os\n" + REMOVED[where])
    assert r.stdout.split() == ["'mine\\n'"], (r.stdout, r.stderr)
    # on 02adb88 (beside the repository, the inode reused): datagap .../side/n.txt
    assert not _datagaps(hits), hits


ABOVE = ("import os, subprocess, tempfile\ndef out(*a, **k):\n"
         "    r = subprocess.run(*a, capture_output=True, text=True, **k)\n    print(repr(r.stdout.strip()), r.returncode)\n")
NOT_HOLDING = {
    "cp of a whole file into . and /tmp": (
        "out(['cp', 'tests/fx.cfg', '.'])\nprint(open('fx.cfg').read().strip())\n"
        "d = tempfile.mkdtemp()\nout(['cp', 'tests/fx.cfg', d + '/'])\n"
        "out('cp tests/fx.cfg /tmp/fx8.cfg && echo ok && rm /tmp/fx8.cfg', shell=True)\n"),
    "make -C . with a whole makefile": "out(['make', '-s', '-C', '.', 'hello'])\n",
    "find above the repository -maxdepth 0, stat /": (
        "out(['find', os.path.dirname(os.getcwd()), '-maxdepth', '0', '-printf', 'x'])\n"
        "out(['test', '-d', '/'])\nout(['stat', '-c', '%F', '/'])\n"),
}


@pytest.mark.parametrize("how", sorted(NOT_HOLDING))
def test_a_directory_above_the_repository_or_given_as_a_destination_is_no_data_gap(tmp_path, py, how):
    base = dict(TWO, **{"tests/fx.cfg": "k = v\n", "GNUmakefile": "hello:\n\t@echo hi\n"})
    dst = _part(tmp_path, base, TWO_PART)
    r, hits = _go(py, tmp_path, dst, ABOVE + NOT_HOLDING[how])
    assert r.returncode == 0, r.stderr
    assert r.stdout == _real(py, tmp_path, ABOVE + NOT_HOLDING[how]), r.stdout
    # on 02adb88: datagap . (/, /tmp, the directory above the repository)
    assert _main(hits) == [], hits


RACE = ("import os, threading\nstop = False\ndef b():\n    i = 0\n    while not stop:\n"
        "        os.rename('other/f%d.txt' % i, 'other/f%d.txt' % (i + 1))\n        i += 1\n"
        "t = threading.Thread(target=b)\nt.start()\ncur = 'data'\nfor k in range(30):\n"
        "    nxt = 'm%d' % k\n    os.rename(cur, nxt)\n    cur = nxt\n    open(cur + '/d0/f0.txt').read()\n"
        "stop = True\nt.join()\n")


def test_a_directory_move_is_followed_while_another_thread_follows_a_file(tmp_path, py):
    # on 02adb88 a move's scan of the files known in part could meet another thread's follow adding
    # to them (a set changed while iterated): the move was not followed, and nor were the next
    base = {"pkg/__init__.py": "", "other/f0.txt": "a\nb\n"}
    base.update({f"data/d{i % 50}/f{i}.txt": "a\nb\n" for i in range(2000)})
    seen = {p: ({1: "a"} if p.endswith(".txt") else {}) for p in base}
    w = {"lines": seen, "lengths": {p: (2 if p.endswith(".txt") else 0) for p in base}, "exists": set(base)}
    dst = _regime(tmp_path, base, w)
    r, hits = _go(py, tmp_path, dst, RACE)
    assert r.returncode == 0, r.stderr
    missing = [k for k in range(30) if f"datagap m{k}/d0/f0.txt" not in hits]
    assert missing == [], missing


# --- programs -------------------------------------------------------------------------------------------

PROG = {"pkg/__init__.py": "", "data/notes.txt": "first\nsecond\nthird\n", "data/other.txt": "o\n",
        "scripts/build.sh": "#!/bin/sh\necho one\necho two\n", "scripts/whole.sh": "#!/bin/sh\necho whole\n",
        ".gitignore": "*.log\ndata/notes.txt\ndata/other.txt\n", "Makefile": "all:\n\t@echo hi\n",
        "VERSION": "1.2.3\n"}
PROG_PART = ["data/notes.txt", "scripts/build.sh", ".gitignore"]


def _exec(tree):
    for p in ("scripts/build.sh", "scripts/whole.sh"):
        os.chmod(os.path.join(str(tree), p), 0o755)


OUT = ("import os, subprocess, sys, tempfile\ndef out(*a, **k):\n"
       "    r = subprocess.run(*a, capture_output=True, text=True, **k)\n    print(repr(r.stdout), r.returncode)\n")
TAR_X = ("d = tempfile.mkdtemp()\nopen(os.path.join(d, 'y.txt'), 'w').write('y')\n"
         "subprocess.run(['tar', '-cf', os.path.join(d, 'a.tar'), '-C', d, 'y.txt'], check=True)\n"
         "subprocess.run(['tar', '-xf', os.path.join(d, 'a.tar'), '-C', 'data'], check=True)\n"
         "print(open('data/y.txt').read())\n")
NO_READ = {
    "cut -d /": "out(['cut', '-d', '/', '-f', '2'], input='a/b\\n')\n",
    "cut -d . in a pipe": "out('echo 1.2.3 | cut -d . -f 1', shell=True)\n",
    "tr / .": "out('echo pkg/mod | tr / .', shell=True)\n",
    "awk -F /": "out(['awk', '-F', '/', '{print $2}'], input='a/b\\n')\n",
    "grep -c . of a whole file": "out(['grep', '-c', '.', 'data/other.txt'])\n",
    "cut -d . of a whole file": "out(['cut', '-d', '.', '-f', '1', 'VERSION'])\n",
    "cp of a file into data/": "open('x.txt', 'w').write('x')\nsubprocess.run(['cp', 'x.txt', 'data/'], check=True)\n"
                               "print(open('data/x.txt').read())\n",
    "mv of a file into data/": "open('x.txt', 'w').write('x')\nsubprocess.run(['mv', 'x.txt', 'data/'], check=True)\n"
                               "print(open('data/x.txt').read())\n",
    "cp of a file into .": "d = tempfile.mkdtemp()\nopen(os.path.join(d, 'x.txt'), 'w').write('x')\n"
                           "subprocess.run(['cp', os.path.join(d, 'x.txt'), '.'], check=True)\nprint(open('x.txt').read())\n",
    "tar -x -C data": TAR_X,
    "git init .": "out(['git', 'init', '-q', '.'])\n",
    "make -C . with a whole makefile": "out(['make', '-s', '-C', '.'])\n",
    "mktemp -d -p (the temporary directory)": "r = subprocess.run(['mktemp', '-d', '-p', tempfile.gettempdir()],"
                                              " capture_output=True, text=True)\n"
                                              "print(os.path.isdir(r.stdout.strip()), r.returncode)\n",
    "stat -c %n data": "out(['stat', '-c', '%n', 'data'])\n",
}


@pytest.mark.parametrize("how", sorted(NO_READ))
def test_a_separator_a_pattern_or_a_destination_is_no_data_gap(tmp_path, py, how):
    dst = _part(tmp_path, PROG, PROG_PART, pre=_exec)
    r, hits = _go(py, tmp_path, dst, OUT + NO_READ[how])
    assert r.returncode == 0, r.stderr
    assert r.stdout == _real(py, tmp_path, OUT + NO_READ[how]), r.stdout
    # on 02adb88: datagap / (., data, the temporary directory)
    assert not _datagaps(hits), hits


GI = "subprocess.run(['git', 'init', '-q'], check=True)\n"
UNLOGGED = {
    # (the script, the file known in part it reads)
    "env -C \"$(pwd)\"": ("out('env -C \"$(pwd)\" cat data/notes.txt', shell=True)\n", "data/notes.txt"),
    "env -C with a variable from a command substitution": (
        "out('D=$(pwd); env -C \"$D\" cat data/notes.txt', shell=True)\n", "data/notes.txt"),
    "git check-ignore -v": (GI + "out(['git', 'check-ignore', '-v', 'data/notes.txt'])\n", ".gitignore"),
    "chmod --reference=": ("open('out.sh', 'w').write('x')\n"
                           "subprocess.run(['chmod', '--reference=scripts/build.sh', 'out.sh'], check=True)\n"
                           "print(os.access('out.sh', os.X_OK))\n", "scripts/build.sh"),
    "chmod --reference": ("open('out.sh', 'w').write('x')\n"
                          "subprocess.run(['chmod', '--reference', 'scripts/build.sh', 'out.sh'], check=True)\n"
                          "print(os.access('out.sh', os.X_OK))\n", "scripts/build.sh"),
}


@pytest.mark.parametrize("how", sorted(UNLOGGED))
def test_a_program_that_reads_a_file_known_in_part_through_a_word_it_cannot_evaluate_or_an_option_is_a_data_gap(
        tmp_path, py, how):
    script, reads = UNLOGGED[how]
    dst = _part(tmp_path, PROG, PROG_PART, pre=_exec)
    r, hits = _go(py, tmp_path, dst, OUT + script)
    assert r.returncode == 0, r.stderr
    # on 02adb88: nothing logged
    assert "datagap " + reads in hits, (r.stdout, r.stderr, hits)
