"""Regression tests for what the check of ``b3a7b85`` found in the hooks. Each case was reproduced
against a real checkout, and each test fails on ``b3a7b85`` but those marked as guards, which hold
on both: what must stay quiet, and what must stay logged.

* Listing at or below a path the verifier footprint's run found missing was taken for listing what
  the run made: a directory copied or moved there (``cp -r``, ``tar``, a shell loop,
  ``shutil.move``, ``Path.rename``, a child Python that moves it) holds only what the
  reconstruction has of it, with nothing logged. Once a process of the run has moved a directory
  of the repository not known whole, or started a program other than a Python with the hooks,
  such a listing is a gap again (a marker beside the run's hit log).
* A file known in part, moved out of the repository, was not followed there; a module whose
  top-level code is incomplete, renamed, imported under its new name without its loader. The
  follow marked a name before the call succeeded and never cleared it: a rename or link that
  failed, an atomic write onto the file, a name the run wrote anew were logged as data gaps. What
  moved is now told by the file's identity (device, inode).
* Programs that use a name only (``rm``, ``touch``, ``chmod``, ``ls`` without sizes, ``git
  check-ignore``) were logged as reading the file. Programs that read one without naming it as a
  word were not: ``.``/``source``, a redirect (``sh < f``), a shell's ``-c`` arguments, ``env -C``,
  ``make``'s own makefile, a directory given to ``grep -r`` or ``cp -r``.
* A module whose top-level code is incomplete, run as a program (a Python first line, ``python
  f.py``, ``python -m``), runs as ``__main__``, not through its loader: its unknown module-level
  lines ran as nothing, with nothing logged."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ghostrepo.scope import scope_facts  # noqa: E402
from test_fix3_integration import _main, _run  # noqa: E402
from test_fix5_prefreeze import _regime, _seen, _world  # noqa: E402
from test_fix6_prefreeze import _fp_regime  # noqa: E402


def _go(py, tmp_path, root, script):
    """``_run``, from a clean slate: the hit log's marker (a program other than a hooked Python ran)
    is the run's, and a footprint's run or the real checkout's run in the same directory made it."""
    marker = tmp_path / "hits.log.absent_off"
    if marker.exists():
        marker.unlink()
    return _run(py, tmp_path, root, script)


def _datagaps(hits):
    return [h for h in hits if h.startswith("datagap ")]


# --- listing at or below a path the footprint's run found missing -------------------------------------

TEMPLATES = {"pkg/__init__.py": "", "pkg/templates/a.html": "<a/>\n", "pkg/templates/b.html": "<b/>\n",
             "pkg/templates/c.html": "<c/>\n"}
READ = "import os, shutil, subprocess, sys\nopen('pkg/templates/a.html').read()\n"
LS_COPY = "print(sorted(os.listdir('build/templates')))\n"
COPIES = {
    "cp -r": "os.makedirs('build', exist_ok=True)\n"
             "subprocess.run(['cp', '-r', 'pkg/templates', 'build/templates'], check=True)\n" + LS_COPY,
    "tar": "os.makedirs('build', exist_ok=True)\n"
           "subprocess.run('tar -cf - -C pkg templates | tar -xf - -C build', shell=True, check=True)\n" + LS_COPY,
    "a shell loop": "os.makedirs('build/templates', exist_ok=True)\n"
                    "subprocess.run('for f in pkg/templates/*.html; do cp \"$f\" build/templates/; done', shell=True,"
                    " check=True)\n" + LS_COPY,
    "shutil.move": "os.makedirs('build', exist_ok=True)\nshutil.move('pkg/templates', 'build/templates')\n"
                   "try:\n    " + LS_COPY + "finally:\n    shutil.move('build/templates', 'pkg/templates')\n",
    "Path.rename": "from pathlib import Path\nPath('build').mkdir(exist_ok=True)\n"
                   "Path('pkg/templates').rename('build/templates')\n"
                   "try:\n    " + LS_COPY + "finally:\n    Path('build/templates').rename('pkg/templates')\n",
    "a child Python moves it": "os.makedirs('build', exist_ok=True)\n"
                               "subprocess.run([sys.executable, '-c', \"import os; os.rename('pkg/templates', "
                               "'build/templates')\"], check=True)\n" + LS_COPY,
}


@pytest.mark.parametrize("how", sorted(COPIES))
def test_a_directory_copied_or_moved_below_a_missing_path_is_listed_as_a_gap(tmp_path, py, how):
    script = READ + COPIES[how]
    b, dst, facts, whole = _fp_regime(tmp_path, py, TEMPLATES, script)
    assert "pkg/templates/b.html" not in whole and "build" in facts["known_absent"], (facts, whole)
    r, hits = _go(py, tmp_path, b, script)
    assert r.stdout.split() == ["['a.html',", "'b.html',", "'c.html']"], (r.stdout, r.stderr)
    r, hits = _go(py, tmp_path, dst, script)
    # on b3a7b85: ['a.html'] (what the reconstruction has of the directory), nothing logged. Since
    # fix8 a copy's source is checked as it is listed (cp -r: a directory not known complete), and a
    # shell's glob is listed in the footprint's run too: the regime has the names it matched, as
    # files whose text is unknown, which the copy reads (logged)
    assert r.stdout.split() in (["['a.html']"], ["['a.html',", "'b.html',", "'c.html']"]), (r.stdout, r.stderr)
    main = set(_main(hits))
    assert ({"dirgap build/templates", "dirgap pkg/templates"} & main
            or {"datagap pkg/templates/b.html", "datagap pkg/templates/c.html"} <= main), (r.stdout, r.stderr, hits)


MAKES = {
    "this process": "os.makedirs('build/templates', exist_ok=True)\nopen('build/templates/x.html', 'w').write('x')\n",
    "a child Python": "subprocess.run([sys.executable, '-c', \"import os; os.makedirs('build/templates'); "
                      "open('build/templates/x.html', 'w').write('x')\"], check=True)\n",
    "after rm and echo": "subprocess.run(['rm', '-rf', 'build'], check=True)\n"
                         "subprocess.run('echo x', shell=True, capture_output=True)\n"
                         "os.makedirs('build/templates')\nopen('build/templates/x.html', 'w').write('x')\n",
}


@pytest.mark.parametrize("who", sorted(MAKES))
def test_guard_listing_what_the_run_made_below_a_missing_path_stays_quiet(tmp_path, py, who):
    """A guard: what the run made itself there, the real checkout has the same."""
    script = READ + MAKES[who] + LS_COPY
    b, dst, facts, whole = _fp_regime(tmp_path, py, TEMPLATES, script)
    r, hits = _go(py, tmp_path, b, script)
    assert r.stdout.split() == ["['x.html']"], (r.stdout, r.stderr)
    r, hits = _go(py, tmp_path, dst, script)
    assert r.stdout.split() == ["['x.html']"] and _main(hits) == [], (r.stdout, r.stderr, hits)


# --- a file known in part, wherever the run moves it; only what moved ---------------------------------

PART = {"pkg/__init__.py": "", "data/notes.txt": "first\nsecond\nthird\n",
        "scripts/build.sh": "#!/bin/sh\necho one\necho two\n", "Makefile": "all:\n\t@echo one\n\t@echo two\n"}


def _part_regime(tmp_path):
    seen = _seen({"pkg/__init__.py": ""})
    seen["data/notes.txt"] = {1: "first"}
    seen["scripts/build.sh"] = {1: "#!/bin/sh", 2: "echo one"}
    seen["Makefile"] = {1: "all:", 2: "\t@echo one"}
    w = _world(seen)
    w["lengths"].update({"data/notes.txt": 3, "scripts/build.sh": 3, "Makefile": 3})
    return _regime(tmp_path, PART, w)


OUT = ("import os, shutil, tempfile\nd = tempfile.mkdtemp()\n", "print(repr(open(os.path.join(d, 'n.txt')).read()))\n")
AWAY = {
    "shutil.move": "shutil.move('data/notes.txt', os.path.join(d, 'n.txt'))\n",
    "os.link": "os.link('data/notes.txt', os.path.join(d, 'n.txt'))\n",
    "its directory, renamed": "os.rename('data', os.path.join(d, 'data'))\nd = os.path.join(d, 'data')\n"
                              "os.rename(os.path.join(d, 'notes.txt'), os.path.join(d, 'n.txt'))\n",
}


@pytest.mark.parametrize("how", sorted(AWAY))
def test_a_file_known_in_part_moved_out_of_the_repository_is_a_data_gap_there(tmp_path, py, how):
    dst = _part_regime(tmp_path)
    r, hits = _go(py, tmp_path, dst, OUT[0] + AWAY[how] + OUT[1])
    assert r.returncode == 0, r.stderr
    # on b3a7b85: 'first\n' read with nothing logged
    assert _datagaps(_main(hits)), hits


MOD = "import os\nos.environ.setdefault('MODE', 'fast')\nMODE = os.environ.get('MODE', 'slow')\n"


def test_a_module_whose_top_level_code_is_incomplete_renamed_then_imported_is_a_data_gap(tmp_path, py):
    seen = _seen({"pkg/__init__.py": ""})
    seen["pkg/mod.py"] = {1: "import os", 3: "MODE = os.environ.get('MODE', 'slow')"}
    w = _world(seen, facts={"pkg/mod.py": scope_facts(MOD)})
    w["lengths"]["pkg/mod.py"] = 3
    dst = _regime(tmp_path, {"pkg/__init__.py": "", "pkg/mod.py": MOD}, w)
    r, hits = _go(py, tmp_path, dst, "import pkg.mod\nprint(pkg.mod.MODE)\n")
    assert r.stdout.split() == ["slow"] and _main(hits), (r.stdout, hits)  # in place: its loader logs
    r, hits = _go(py, tmp_path, dst, "import os\nos.rename('pkg/mod.py', 'pkg/mod2.py')\nimport pkg.mod2\n"
                  "print(pkg.mod2.MODE)\n")
    # on b3a7b85: slow (fast in the real checkout), nothing logged
    assert r.stdout.split() == ["slow"] and "datagap pkg/mod.py" in hits, (r.stdout, r.stderr, hits)


NOT_MOVED = {
    # (what the run does; what it prints)
    "a rename that fails, then a file the run makes there": (
        "try:\n    os.rename('data/notes.txt', 'nodir/n2.txt')\nexcept OSError as e:\n    print(type(e).__name__)\n"
        "os.makedirs('nodir')\nopen('nodir/n2.txt', 'w').write('mine')\nprint(open('nodir/n2.txt').read())\n",
        ["FileNotFoundError", "mine"]),
    "a link onto a file that exists": (
        "try:\n    os.link('data/notes.txt', 'pkg/__init__.py')\nexcept FileExistsError as e:\n"
        "    print(type(e).__name__)\nprint(repr(open('pkg/__init__.py').read()))\n", ["FileExistsError", "''"]),
    "an atomic write onto it": (
        "open('data/notes.tmp', 'w').write('mine')\nos.replace('data/notes.tmp', 'data/notes.txt')\n"
        "print(open('data/notes.txt').read())\n", ["mine"]),
    "its new name, written anew": (
        "os.rename('data/notes.txt', 'data/n2.txt')\nos.rename('data/n2.txt', 'data/n3.txt')\n"
        "open('data/n2.txt', 'w').write('mine')\nprint(open('data/n2.txt').read())\n", ["mine"]),
}


@pytest.mark.parametrize("case", sorted(NOT_MOVED))
def test_a_name_no_file_known_in_part_was_moved_to_is_no_data_gap(tmp_path, py, case):
    script, want = NOT_MOVED[case]
    dst = _part_regime(tmp_path)
    r, hits = _go(py, tmp_path, dst, "import os\n" + script)
    assert r.stdout.split() == want, (r.stdout, r.stderr)
    # on b3a7b85: a data gap for a file the run wrote itself (or a whole one). (Renaming into
    # nodir/, which the real repository may hold, is a data gap since test_fix12r2c_holes: there
    # the rename may succeed)
    assert _datagaps(hits) == (["datagap nodir"] if "nodir" in script else []), hits


def test_guard_a_file_known_in_part_renamed_in_the_repository_is_still_a_data_gap(tmp_path, py):
    """A guard: the move b3a7b85 followed, and one made through a second name."""
    dst = _part_regime(tmp_path)
    r, hits = _go(py, tmp_path, dst, "import os\nos.rename('data/notes.txt', 'data/n2.txt')\n"
                  "os.rename('data/n2.txt', 'data/n3.txt')\nprint(repr(open('data/n3.txt').read()))\n")
    assert r.returncode == 0 and "datagap data/n3.txt" in hits, (r.stderr, hits)


def test_following_moves_costs_little_with_many_files_known_in_part(tmp_path, py):
    # on b3a7b85 each rename scanned every file known in part, and every word given to a program
    # was resolved to a real path
    base = {"pkg/__init__.py": ""}
    base.update({f"data/d{i % 50}/f{i}.txt": "a\nb\n" for i in range(20000)})
    seen = {p: ({1: "a"} if p.endswith(".txt") else {}) for p in base}
    w = {"lines": seen, "lengths": {p: (2 if p.endswith(".txt") else 0) for p in base}, "exists": set(base)}
    dst = _regime(tmp_path, base, w)
    script = ("import os, subprocess, time\nos.makedirs('out')\nopen('out/a', 'w').close()\nt = time.perf_counter()\n"
              "for i in range(3000):\n    os.rename('out/a', 'out/b')\n    os.rename('out/b', 'out/a')\n"
              "subprocess.run(['true'] + ['w%d' % i for i in range(20000)])\n"
              "print(round(time.perf_counter() - t, 2))\n")
    r, hits = _go(py, tmp_path, dst, script)
    assert r.returncode == 0, r.stderr
    assert float(r.stdout) < 5, r.stdout


# --- programs: a name only, or a file read without its name as a word ----------------------------------

R = ("import os, subprocess, sys\ndef out(*a, **k):\n"
     "    print(repr(subprocess.run(*a, capture_output=True, text=True, **k).stdout))\n")
NAME_ONLY = {
    "rm -f": "subprocess.run(['rm', '-f', 'data/notes.txt'], check=True)\nprint(os.path.exists('data/notes.txt'))\n",
    "touch": "subprocess.run(['touch', 'data/notes.txt'], check=True)\nprint('ok')\n",
    "chmod": "subprocess.run(['chmod', 'u+w', 'data/notes.txt'], check=True)\nprint('ok')\n",
    "ls": "out(['ls', 'data/notes.txt'])\n",
    "ln -s": "subprocess.run(['ln', '-s', 'data/notes.txt', 'alias.txt'], check=True)\nprint(os.path.islink('alias.txt'))\n",
    "git check-ignore": "subprocess.run(['git', 'init', '-q'], check=True)\n"
                        "out(['git', 'check-ignore', '-v', '--no-index', 'data/notes.txt'])\n",
}


@pytest.mark.parametrize("prog", sorted(NAME_ONLY))
def test_a_program_that_uses_only_the_name_of_a_file_known_in_part_is_no_data_gap(tmp_path, py, prog):
    dst = _part_regime(tmp_path)
    r, hits = _go(py, tmp_path, dst, R + NAME_ONLY[prog])
    assert r.returncode == 0, r.stderr
    # on b3a7b85: datagap data/notes.txt. (ln's new name, which the real repository may hold, is a
    # data gap since test_fix12r2c_holes: there ln may fail)
    assert _datagaps(hits) == (["datagap alias.txt"] if prog == "ln -s" else []), hits


READS = {
    ". (source)": "out('. scripts/build.sh', shell=True)\n",
    "bash's source": "out(['bash', '-c', 'source scripts/build.sh'])\n",
    "sh < script": "out('sh < scripts/build.sh', shell=True)\n",
    "wc -l < file": "out('wc -l < data/notes.txt', shell=True)\n",
    "a shell's -c arguments": "out(['sh', '-c', 'cat \"$1\"', 'sh', 'data/notes.txt'])\n",
    "env -C": "out(['env', '-C', 'data', 'cat', 'notes.txt'])\n",
    "grep -r on its directory": "out(['grep', '-r', '.', 'data'])\n",
    "cp -r of its directory, then read": "subprocess.run(['cp', '-r', 'data', 'data_copy'], check=True)\n"
                                         "print(repr(open('data_copy/notes.txt').read()))\n",
    "make's own makefile": "out(['make', '-s'])\n",
    "make -C": "out(['make', '-s', '-C', '.'])\n",
}


@pytest.mark.parametrize("how", sorted(READS))
def test_a_program_that_reads_a_file_known_in_part_without_naming_it_is_a_data_gap(tmp_path, py, how):
    dst = _part_regime(tmp_path)
    r, hits = _go(py, tmp_path, dst, R + READS[how])
    assert r.returncode == 0, r.stderr
    # on b3a7b85: the known lines alone, nothing logged
    assert _datagaps(_main(hits)), (r.stdout, hits)


GUARD = {
    "ls -l (a size)": ("out(['ls', '-l', 'data/notes.txt'])\n", True),
    "cat": ("out(['cat', 'data/notes.txt'])\n", True),
    "make -f another makefile": ("open('other.mk', 'w').write('all:\\n\\t@echo x\\n')\nout(['make', '-s', '-f', 'other.mk'])\n",
                                 False),
    "echo and test": ("out('echo data/notes.txt; test -f data/notes.txt && echo yes', shell=True)\n", False),
    "a Python child given the name": ("out([sys.executable, '-c', 'pass', 'data/notes.txt'])\n", False),
}


@pytest.mark.parametrize("how", sorted(GUARD))
def test_guard_what_reads_a_file_known_in_part_is_logged_and_what_does_not_is_quiet(tmp_path, py, how):
    """A guard: a size and the file's text are what it holds; a makefile named, a name echoed or
    tested, a name given to a Python with the hooks (which logs what it reads itself) are not."""
    script, gap = GUARD[how]
    dst = _part_regime(tmp_path)
    r, hits = _go(py, tmp_path, dst, R + script)
    assert r.returncode == 0, r.stderr
    assert bool(_datagaps(hits)) == gap, hits


# --- a module whose top-level code is incomplete, run as a program ------------------------------------

TOOL = "#!/usr/bin/env python3\nimport os\nos.environ.setdefault('MODE', 'fast')\nprint(os.environ.get('MODE', 'slow'))\n"
RUN_AS_MAIN = {
    "its first line": "os.chmod('tools/tool.py', 0o755)\nout(['tools/tool.py'])\n",
    "python file": "out([sys.executable, 'tools/tool.py'])\n",
    "python -m": "out([sys.executable, '-m', 'tools.tool'])\n",
    "runpy.run_module": "import runpy\nrunpy.run_module('tools.tool', run_name='__main__')\n",
}


@pytest.mark.parametrize("how", sorted(RUN_AS_MAIN))
def test_a_module_whose_top_level_code_is_incomplete_run_as_a_program_is_a_data_gap(tmp_path, py, how):
    base = {"pkg/__init__.py": "", "tools/__init__.py": "", "tools/tool.py": TOOL}
    seen = _seen({"pkg/__init__.py": "", "tools/__init__.py": ""})
    seen["tools/tool.py"] = {1: "#!/usr/bin/env python3", 2: "import os", 4: "print(os.environ.get('MODE', 'slow'))"}
    w = _world(seen)
    w["lengths"]["tools/tool.py"] = 4
    dst = _regime(tmp_path, base, w)
    r, hits = _go(py, tmp_path, dst, R + RUN_AS_MAIN[how])
    assert r.returncode == 0, r.stderr
    # on b3a7b85: slow (fast in the real checkout), nothing logged
    assert "datagap tools/tool.py" in hits, (r.stdout, r.stderr, hits)
