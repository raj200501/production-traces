"""Regression tests for what the check of ``636c8d6`` found in the hooks. Each case was reproduced
against a real checkout, and each test fails on ``636c8d6`` but those marked as guards, which hold
on both: what must stay quiet, and what must stay logged.

* False gaps: where a directory is known to exist with nothing in it known (every footprint's
  regime), a write of a file known in part was undone before the write took place: the hooks ask
  for the caller's frame, and that is an audit event of its own, which settled the write. So a
  test that writes a file and reads it back logged a data gap. A file known in part that the run
  removed and then made again without truncating it (opened to append, ``Path.touch``, a
  ``logging.FileHandler``, ``os.open`` with ``O_CREAT``) was taken for the original. ``find -exec
  rm`` (and ``chmod``, ``echo``) read all below its start points; a loop over words all known,
  a program behind a wrapper that takes only names (``nice rm``, ``command echo``), and a Python,
  read all below the literal directory of a word that used the loop's variable.
* Silent: after ``cd "$(mktemp -d)"``, a way back that the hooks could not evaluate (``cd
  "$orig"`` with ``orig=$(pwd)``, ``cd -`` after ``.`` or ``eval``, ``cd ~-``) left the working
  directory unknown; ``cd -`` after a ``cd`` whose target was not known went to the ``OLDPWD`` the
  shell had inherited; a command substitution after a ``cd`` that may not take place (one that
  fails, in an ``if`` or a function's body, after ``||`` or ``&&``, run in the background) was
  read only where that ``cd`` leads; ``git status`` after a repository made earlier in the line
  by a program the hooks follow (a Python's ``git init``, ``cp -r`` of a ``.git``) took no
  repository to be there; and a ``case`` pattern's ``)`` inside a subshell ended the subshell.
  Silent before ``636c8d6`` too: ``tar -t`` and ``tar -x`` with ``-X`` of a file known in part;
  a word whose directory comes from a variable (``"$D/$f"``, ``"$PWD/data/$f"``) or that is a
  redirection's file (``cat < "data/$f"``) with a variable set by ``read``; a helper named
  ``mkdtemp`` in a module named ``tempfile.py`` that made a directory where the checkout has one.

The guards also keep logged a loop whose words the shell splits or expands further than the hooks
do (an unquoted variable holding several names, a brace) or that has more values than the hooks
keep: the first form of the fix took such a loop's values for all it runs over."""

import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from test_fix3_integration import _main  # noqa: E402
from test_fix5_prefreeze import _regime, _seen, _world  # noqa: E402
from test_fix7_hooks import _datagaps, _go  # noqa: E402
from test_fix9_hooks import BASE, GENV, OUT, PART, _base, _need, _pw, _real  # noqa: E402

NOT_ROOT = ("pkg", "data", "src", "excl", "conf", "patches", "msg", "inc", "csrc")


def _open_root(tmp_path):
    # the root not known complete: a whole-tree read, or a name in it the reconstruction lacks, is a gap
    return _pw(tmp_path, BASE, PART, complete=NOT_ROOT)


# --- the follow ------------------------------------------------------------------------------------------

BASE_U = {"pkg/__init__.py": "", "data/notes.txt": "first\nsecond\nthird\n", "data/other.txt": "uno\n",
          "docs/index.rst": "Title\n=====\n"}


def _unmade(tmp_path):
    """A regime with a directory known to exist and nothing in it known (as every footprint's regime
    has one): data/notes.txt known by its first line."""
    seen = _seen({"pkg/__init__.py": "", "data/other.txt": "uno\n"})
    seen["data/notes.txt"] = {1: "first"}
    w = _world(seen, files_exist={"pkg/__init__.py", "data/notes.txt", "data/other.txt"},
               dirs_exist={"pkg", "data", "docs"}, complete_dirs={".", "pkg", "data"})
    w["lengths"]["data/notes.txt"] = 3
    dst = _regime(tmp_path, BASE_U, w)
    assert (dst / ".ghost_unmade").read_text().strip(), "no directory of the regime is unmade"
    return dst


READ = "print(repr(open('data/notes.txt').read()))\n"
WRITE_READ = {
    "open w": "open('data/notes.txt', 'w').write('mine\\n')\n" + READ,
    "pathlib write_text, read_text": ("import pathlib\np = pathlib.Path('data/notes.txt')\np.write_text('mine\\n')\n"
                                      "print(repr(p.read_text()))\n"),
    "json dump, load": ("import json\njson.dump({'a': 1}, open('data/notes.txt', 'w'))\n"
                        "print(repr(open('data/notes.txt').read()))\n"),
    "os.open O_TRUNC": ("import os\nfd = os.open('data/notes.txt', os.O_WRONLY | os.O_TRUNC)\nos.write(fd, b'mine\\n')\n"
                        "os.close(fd)\n" + READ),
    "shutil.copyfile onto it": "import shutil\nshutil.copyfile('data/other.txt', 'data/notes.txt')\n" + READ,
}


@pytest.mark.parametrize("how", sorted(WRITE_READ))
def test_a_file_known_in_part_written_then_read_is_no_data_gap_where_a_directory_is_unmade(tmp_path, py, how):
    dst = _unmade(tmp_path)
    r, hits = _go(py, tmp_path, dst, WRITE_READ[how])
    assert r.returncode == 0, r.stderr
    # on 636c8d6: datagap data/notes.txt
    assert _main(hits) == [], (r.stdout, hits)


REMADE = {
    "opened to append": "open('data/notes.txt', 'a').write('mine\\n')\n",
    "Path.touch": "import pathlib\npathlib.Path('data/notes.txt').touch()\n",
    "logging.FileHandler": ("import logging\nh = logging.FileHandler('data/notes.txt')\n"
                            "h.emit(logging.makeLogRecord({'msg': 'mine'}))\nh.close()\n"),
    "os.open O_CREAT": ("fd = os.open('data/notes.txt', os.O_WRONLY | os.O_CREAT)\nos.write(fd, b'mine\\n')\n"
                        "os.close(fd)\n"),
}


@pytest.mark.parametrize("how", sorted(REMADE))
def test_a_file_known_in_part_removed_then_made_again_without_truncating_is_no_data_gap(tmp_path, py, how):
    dst = _base(tmp_path)
    script = "import os\nos.remove('data/notes.txt')\n" + REMADE[how] + READ
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout == _real(py, tmp_path, script), r.stdout
    # on 636c8d6: datagap data/notes.txt
    assert _main(hits) == [], (r.stdout, hits)


STAYS = {
    "a read": READ,
    "a read after a write of another file": "open('data/other.txt', 'w').write('x\\n')\n" + READ,
    "a read through a hard link": ("os.makedirs('work')\nos.link('data/notes.txt', 'work/in.txt')\n"
                                   "print(repr(open('work/in.txt').read()))\n"),
    "a read after an append": "open('data/notes.txt', 'a').write('more\\n')\n" + READ,
    "a read after a write that failed": ("try:\n    open('data/notes.txt/x', 'w')\nexcept OSError:\n    pass\n" + READ),
}


@pytest.mark.parametrize("how", sorted(STAYS))
def test_guard_a_file_known_in_part_read_as_it_is_stays_a_data_gap_where_a_directory_is_unmade(tmp_path, py, how):
    dst = _unmade(tmp_path)
    r, hits = _go(py, tmp_path, dst, "import os\n" + STAYS[how])
    assert r.returncode == 0, r.stderr
    assert _datagaps(_main(hits)), (r.stdout, hits)


TEMPFILE = "import os\ndef mkdtemp(name):\n    os.makedirs(name, exist_ok=True)\n    return name\n"
MADE = {"pkg/__init__.py": "", "pkg/mod.py": "X = 1\n", "pkg/tempfile.py": TEMPFILE,
        "output/r1.json": "{}\n", "output/r2.json": "{}\n", "tests/test_x.py": "def test_x():\n    pass\n"}


def test_a_function_named_mkdtemp_in_a_module_named_tempfile_makes_no_directory_of_the_run(tmp_path, py):
    seen = _seen({p: MADE[p] for p in ("pkg/__init__.py", "pkg/mod.py", "pkg/tempfile.py", "tests/test_x.py")})
    dst = _regime(tmp_path, MADE, _world(seen, known_absent={"build"}))
    script = ("import os\nfrom pkg.tempfile import mkdtemp\nmkdtemp('output')\n"
              "os.makedirs('build', exist_ok=True)\nos.rename('output', 'build/x')\n"
              "try:\n    print(sorted(os.listdir('build/x')))\nfinally:\n    os.rename('build/x', 'output')\n")
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout != _real(py, tmp_path, script), r.stdout
    # on 636c8d6: nothing logged (output is the checkout's, with what it holds not known)
    assert _main(hits), (r.stdout, hits)


# --- the shell -------------------------------------------------------------------------------------------

LOGGED = {
    # a way back from a directory made anew that the hooks cannot evaluate
    "cd \"$orig\" with orig=$(pwd)": "orig=$(pwd); cd \"$(mktemp -d)\"; touch x; cd \"$orig\"; cat data/notes.txt",
    "cd \"$orig\" after &&": "orig=$(pwd) && cd \"$(mktemp -d)\" && touch x && cd \"$orig\" && cat data/notes.txt",
    "cd - after .": ". /dev/null; cd $(mktemp -d); cd - >/dev/null; cat data/notes.txt",
    "cd \"$OLDPWD\" after eval": "cd $(mktemp -d); eval true; cd \"$OLDPWD\"; cat data/notes.txt",
    "cd \"$(dirname ...)\"": "cd $(mktemp -d) && cd \"$(dirname \"$(realpath -e \"$OLDPWD/list.txt\")\")\" && cat data/notes.txt",
    "cp -r \"$here/data\" into it": "here=$(pwd); cd \"$(mktemp -d)\"; cp -r \"$here/data\" .; cat data/notes.txt",
    "tar -C \"$here\" into it": ("here=$(pwd); cd \"$(mktemp -d)\"; tar -C \"$here\" -cf - data | tar -xf -; "
                                 "cat data/notes.txt"),
    # a substitution after a cd that may not take place
    "after a cd that fails": "cd build 2>/dev/null; echo \"$(cat data/notes.txt)\"",
    "after a cd in an if not taken": "if false; then cd data; fi; echo \"$(cat data/notes.txt)\"",
    "after a cd in a function's body": "f() { cd data; }; echo \"$(cat data/notes.txt)\"",
    "after || cd": "true || cd data; echo \"$(cat data/notes.txt)\"",
    "after cd &": "cd data & wait; echo \"$(cat data/notes.txt)\"",
    "after a test && cd": "[ -d build ] && cd build; v=$(cat data/notes.txt); echo \"$v\"",
    # a case in a subshell
    "a case body after a subshell's cd": "(cd data && case x in x) cat notes.txt;; esac)",
    "after esac in a subshell": "(cd data; case x in a) true;; b) true;; esac; cat notes.txt)",
    "a case body's cd in a subshell": "(case x in x) cd data;; esac); cat data/notes.txt",
    "an assignment in a subshell, used in a case body": "(f=data/notes.txt; case x in x) cat \"$f\";; esac)",
    # a word's directory from a variable, a redirection's file (silent before 636c8d6 too)
    "\"$D/$f\" with f set by read": "D=data; while read f; do cat \"$D/$f\"; done < list.txt",
    "\"$PWD/data/$f\" with f set by read": "while read f; do cat \"$PWD/data/$f\"; done < list.txt",
    "< \"data/$f\" with f set by read": "while read f; do cat < \"data/$f\"; done < list.txt",
    "< \"data/$f\" with f from a loop over $(...)": "for f in $(cat list.txt); do cat < \"data/$f\"; done",
}
TAR_X = {
    "tar -t -X": "d = tempfile.mkdtemp()\nsubprocess.run(['tar', '-cf', d + '/a.tar', 'src'], check=True)\n"
                 "out(['tar', '-tf', d + '/a.tar', '-X', 'excl/excl.txt'])\n",
    "tar -x -X": "d = tempfile.mkdtemp()\ne = tempfile.mkdtemp()\n"
                 "subprocess.run(['tar', '-cf', d + '/a.tar', 'src'], check=True)\n"
                 "out(['tar', '-xf', d + '/a.tar', '-C', e, '-X', os.path.abspath('excl/excl.txt')])\n"
                 "out(['ls', '-R', e])\n",
}


@pytest.mark.parametrize("how", sorted(LOGGED))
def test_a_shell_line_that_reads_a_file_known_in_part_is_a_data_gap(tmp_path, py, how):
    dst = _base(tmp_path)
    script = OUT + "out({!r}, shell=True)\n".format(LOGGED[how])
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 636c8d6: nothing logged
    assert _datagaps(_main(hits)), (r.stdout, r.stderr, hits)


def test_cd_tilde_dash_back_from_a_directory_made_anew_is_followed(tmp_path, py):
    _need("bash")
    dst = _base(tmp_path)
    script = OUT + "out(['bash', '-c', 'cd $(mktemp -d); cd ~-; cat data/notes.txt'])\n"
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 636c8d6: nothing logged
    assert "datagap data/notes.txt" in _main(hits), (r.stdout, hits)


@pytest.mark.parametrize("line", ["cd \"${D:-data}\" && cat notes.txt >/dev/null; cd - >/dev/null; cat data/notes.txt",
                                  "cd \"$(echo data)\"; cd - >/dev/null; cat data/notes.txt"])
def test_cd_dash_after_a_cd_not_known_comes_back_where_the_line_was(tmp_path, py, line):
    dst = _base(tmp_path)
    script = OUT + "out({!r}, shell=True, env=dict(os.environ, OLDPWD='/'))\n".format(line)
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 636c8d6: nothing logged (cd - went to the inherited OLDPWD, /)
    assert "datagap data/notes.txt" in _main(hits), (r.stdout, hits)


@pytest.mark.parametrize("how", sorted(TAR_X))
def test_tar_listing_or_extracting_with_an_exclude_file_known_in_part_is_a_data_gap(tmp_path, py, how):
    _need("tar")
    dst = _base(tmp_path)
    r, hits = _go(py, tmp_path, dst, OUT + TAR_X[how])
    assert r.returncode == 0, r.stderr
    # on 636c8d6 (and before): nothing logged
    assert "datagap excl/excl.txt" in _main(hits), (r.stdout, hits)


def test_git_status_after_a_repository_made_earlier_in_the_line_reads_the_tree(tmp_path, py):
    _need("git")
    dst = _open_root(tmp_path)
    line = sys.executable + " -c \"import subprocess; subprocess.run(['git', 'init', '-q'])\" && git status --porcelain"
    script = OUT + GENV + "out({!r} + ' | grep -v ghost_ | sort', shell=True, env=genv)\n".format(line)
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 636c8d6: nothing logged (git status was taken to find no repository)
    assert _main(hits), (r.stdout, hits)


def test_git_status_after_a_copy_of_a_repository_into_the_line_reads_the_tree(tmp_path, py):
    _need("git")
    dst = _open_root(tmp_path)
    # (the repository made by a Python child: this process's hooks see no git init)
    script = (OUT + GENV + "t = tempfile.mkdtemp()\nsubprocess.run([sys.executable, '-c', 'import subprocess, sys; "
              "subprocess.run([\"git\", \"init\", \"-q\", sys.argv[1]])', t], env=genv, check=True)\n"
              "out('cp -r ' + t + '/.git .git && git status --porcelain | grep -v ghost_ | sort', shell=True, env=genv)\n")
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 636c8d6: nothing logged
    assert _main(hits), (r.stdout, hits)


QUIET = {
    "a loop over words all known": "for f in other.txt; do cat \"data/$f\"; done",
    "a loop over words all known, to diff": "for f in other.txt; do diff \"data/$f\" \"data/$f\"; done; echo rc=$?",
    "a loop over words all known, to wc": "for f in other.txt; do wc -l \"data/$f\"; done",
    "nice rm of a word from read": "while read f; do nice rm -f \"data/zz$f\"; done < list.txt; echo ok",
    "command echo of a word from read": "while read f; do command echo \"data/$f\"; done < list.txt",
    "find -exec rm": "find . -name 'zz_nomatch_zz' -exec rm -f {} +; echo ok",
    "find -exec rm above the root": "find .. -maxdepth 3 -name 'zz_nomatch_zz' -exec rm -f {} +; echo ok",
    "find -exec chmod": "find data -name 'zz_nomatch_zz' -exec chmod 644 {} +; echo ok",
    "find -exec echo": "find data -name '*.txt' -exec echo {} + | sort",
}


@pytest.mark.parametrize("how", sorted(QUIET))
def test_a_line_that_reads_nothing_known_in_part_logs_nothing(tmp_path, py, how):
    dst = _base(tmp_path)
    script = OUT + "out({!r}, shell=True)\n".format(QUIET[how])
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout == _real(py, tmp_path, script), r.stdout
    # on 636c8d6: datagap data (the loop's literal directory), or of the start points' trees
    assert _main(hits) == [], (r.stdout, hits)


def test_a_python_given_a_loop_word_logs_only_what_it_reads(tmp_path, py):
    dst = _base(tmp_path)
    line = sys.executable + " -c 'import sys; print(open(sys.argv[1]).read())' \"data/$f\""
    script = OUT + "out({!r}, shell=True)\n".format("for f in other.txt; do " + line + "; done")
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    # on 636c8d6: datagap data
    assert _main(hits) == [], (r.stdout, hits)


GUARDS_QUIET = {
    "a substitution after a cd that takes place": "cd data && x=$(cat other.txt) && echo \"$x\"",
    "git status after cd where no repository is": "cd data && git status --porcelain 2>/dev/null; echo rc=$?",
    "a case that reads a whole file": "case x in x) cat data/other.txt;; esac",
    # (a shell started in a directory not known has no PWD known: $(pwd) is not the line's directory)
    "$(pwd) in a shell started in a directory made fresh":
        "env -C \"$(mktemp -d)\" sh -c 'cat \"$(pwd)/data/notes.txt\" 2>/dev/null; echo done'",
}


@pytest.mark.parametrize("how", sorted(GUARDS_QUIET))
def test_guard_a_line_that_reads_nothing_known_in_part_stays_quiet(tmp_path, py, how):
    dst = _open_root(tmp_path)
    script = OUT + GENV + "out({!r}, shell=True, env=genv)\n".format(GUARDS_QUIET[how])
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert r.stdout == _real(py, tmp_path, script), r.stdout
    assert _main(hits) == [], (r.stdout, hits)


GUARDS_LOGGED = {
    "find -exec cat above the root": "find .. -maxdepth 3 -name 'notes.txt' -exec cat {} + | wc -l",
    "a loop over $(ls)": "for f in $(ls data); do cat \"data/$f\"; done",
    "a substitution after a cd that takes place": "cd data && x=$(cat notes.txt) && echo \"$x\"",
    "a case body after esac outside a subshell": "case x in a) true;; esac; cat data/notes.txt",
    "cd \"$orig\" back to a known directory": "orig=$(pwd); cd \"$orig\" && cat data/notes.txt",
    # (a pattern's names are held as full paths: the loop's word is not known, and its directory is read)
    "a loop over a pattern's names, from another directory": "cd data && for f in *.txt; do cat \"../data/$f\"; done",
    # (the hooks neither split a variable's value nor expand a brace, and keep at most 256 values: such
    # a loop's word is not known as the shell takes it, and its directory is read)
    "a loop over an unquoted variable holding two names":
        "FILES=\"notes.txt other.txt\"; for f in $FILES; do cat \"data/$f\"; done",
    "a loop over a variable from the environment":
        "env NAMES='notes.txt other.txt' sh -c 'for f in $NAMES; do cat \"data/$f\"; done'",
    "a loop over more words than the hooks keep":
        "for f in " + " ".join("w%d" % i for i in range(299)) + " notes.txt; do cat \"data/$f\" 2>/dev/null; done",
    "nested loops over more pairs than the hooks keep":
        "for a in " + " ".join("x%d" % i for i in range(16)) + " no; do for b in "
        + " ".join("y%d" % i for i in range(16)) + " tes.txt; do cat \"data/$a$b\" 2>/dev/null; done; done",
}


@pytest.mark.parametrize("how", sorted(GUARDS_LOGGED))
def test_guard_a_line_that_reads_a_file_known_in_part_stays_logged(tmp_path, py, how):
    dst = _base(tmp_path)
    script = OUT + "out({!r}, shell=True)\n".format(GUARDS_LOGGED[how])
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert _datagaps(_main(hits)), (r.stdout, hits)


def test_guard_a_bash_loop_over_a_brace_stays_logged(tmp_path, py):
    _need("bash")
    dst = _base(tmp_path)
    script = OUT + "out(['bash', '-c', 'for f in {notes,other}.txt; do cat \"data/$f\"; done'])\n"
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert "first" in r.stdout, r.stdout  # (bash expanded the brace: notes.txt was read)
    assert _datagaps(_main(hits)), (r.stdout, hits)
