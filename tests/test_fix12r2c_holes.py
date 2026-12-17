"""Regression tests for the holes the review of the probes fix left (test_fix12r2_probes,
test_fix12r2_probes_review): uses of a path the reconstruction lacks, where the real repository may
hold it, that logged no main-tier gap, so a run that goes another way there was graded.

A module the program loads by its path (importlib.util.spec_from_file_location and exec_module, a
SourceFileLoader's load_module, imp.load_source on 3.9) logged only "nofile": the read of its code
counted as the import system's whoever named the file. It is the program's now when the program
named it, and a tool's when a tool did (pytest's importlib import mode). Making, adding to,
removing, moving, linking or changing a missing path (os.mkdir, an exclusive or appending open,
os.remove, os.rename's source, os.symlink's new name, os.readlink, chmod, and the shell's mkdir, rm,
mv, ln, rmdir, chmod, touch -c, >>) comes out as what the real repository holds there decides, and
logged nothing; making anew ("w", >), and what comes out the same either way (makedirs' exist_ok,
rmtree's ignore_errors, rm -f) stay quiet. A shell line is read before any of it runs: a test after
a command that moves, links or makes something was judged on the tree before the line
("mv data out && test -f out/table.csv" logged "nofile out/table.csv"), [[ ]] was split at its &&
and ||, and readlink -e and realpath were no probes. A probe of a path outside the tree, settled once
as leading nowhere in it, stayed settled after the run linked it into the tree.

Each test fails on the commit before the fix."""

import os
import subprocess
import sys

import pytest

from ghostrepo.runner import SIGNAL_MAIN

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_fix12r2_probes import _has_pytest, _hits, _run, _setup  # noqa: E402
from test_fix12r2_probes_review import GAPS  # noqa: E402

# a module loaded by its path, three ways
LOADS = ("import importlib.util, importlib.machinery, shutil, pathlib, warnings\n"
         "def by_spec(p):\n"
         "    spec = importlib.util.spec_from_file_location('gen', p)\n"
         "    spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
         "def by_load_module(p):\n"
         "    with warnings.catch_warnings():\n"
         "        warnings.simplefilter('ignore')\n"
         "        importlib.machinery.SourceFileLoader('gen2', p).load_module()\n"
         "def by_loader_spec(p):\n"
         "    spec = importlib.util.spec_from_loader('conf', importlib.machinery.SourceFileLoader('conf', p))\n"
         "    spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
         "def records(f, *a, **k):\n"
         "    n = len(logged())\n"
         "    try:\n        f(*a, **k)\n    except OSError:\n        pass\n"
         "    return logged()[n:]\n")


def test_a_python_file_the_program_loads_by_its_path_is_the_programs_read(tmp_path, py):
    # a script or a docs/conf.py the tests load as a module by its path: no trace showed it, and
    # the real repository may hold it. The read of its code was the import system's, as for a
    # module an import names, and only "nofile" was logged. Below data/, known whole, missing is
    # missing there too; a file that is there loads quietly, and so does what an import loads;
    # imp.find_module looks for a module as the import system does (quiet), imp.load_source loads
    # the path it is given (a gap)
    root, log, env = _setup(tmp_path, complete_dirs={"data"})
    _run(py, root, env, log,
         GAPS + LOADS +
         "gap('scripts/gen.py', by_spec, 'scripts/gen.py')\n"
         "gap('scripts/gen2.py', by_load_module, 'scripts/gen2.py')\n"
         "gap('docs/conf.py', by_loader_spec, 'docs/conf.py')\n"
         "if sys.version_info < (3, 12):\n"
         "    with warnings.catch_warnings():\n"
         "        warnings.simplefilter('ignore')\n"
         "        import imp\n"
         "    gap('bin/tool.py', imp.load_source, 'tool', 'bin/tool.py')\n"
         "    quiet(imp.find_module, 'absent', ['pkg'])\n"
         "for f in (by_spec, by_load_module, by_loader_spec):\n"
         "    assert records(f, 'data/gen.py') == ['nofile data/gen.py'], f\n"
         "    quiet(f, 'pkg/core.py')\n"
         "quiet(importlib.import_module, 'pkg.core')\n")


def test_pytests_importlib_import_mode_loads_its_test_modules_as_a_tool(tmp_path, py):
    # pytest's importlib import mode loads each test module by its path, as a program would: that
    # is a tool's read of the verifier's files, and logs nothing, as the other modes do. A test's
    # own load of a script the real repository may hold is the gap
    if not _has_pytest(py):
        pytest.skip("pytest is not importable by " + py)
    root, log, env = _setup(tmp_path)
    (root / "tests" / "unit").mkdir(parents=True)
    (root / "tests" / "conftest.py").write_text("import os\n")
    (root / "tests" / "test_b.py").write_text("import pkg.core\n\n\ndef test_b():\n    assert pkg.core.probe('keep.txt')\n")
    (root / "tests" / "unit" / "test_a.py").write_text(
        "import importlib.util, os\n\n\ndef test_a():\n"
        "    spec = importlib.util.spec_from_file_location('gen', os.path.join('scripts', 'gen.py'))\n"
        "    try:\n        spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
        "    except FileNotFoundError:\n        pass\n")
    for mode in ("importlib", "prepend"):
        if log.exists():
            log.unlink()
        r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--import-mode=" + mode, "tests"],
                           cwd=root, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _hits(log) == ["datagap scripts/gen.py"], (mode, _hits(log))


USES = ("def uses(path, f, *a, **k):\n"
        # the call logs exactly these records
        "    n = len(logged())\n"
        "    try:\n        f(*a, **k)\n    except OSError:\n        pass\n"
        "    return logged()[n:]\n")


def test_a_use_of_a_missing_path_that_the_real_repository_decides_is_a_data_gap(tmp_path, py):
    # making it (it fails where something is), adding to it (what is there is kept), removing,
    # moving, linking or changing it (it fails here, and may not there), and making anything in a
    # directory missing here: where the real repository may hold what is missing, a data gap; a
    # program that goes on (a cleanup that ignores the error, a log appended to and read back) goes
    # another way there
    root, log, env = _setup(tmp_path, complete_dirs={"data"})
    hits = _run(py, root, env, log,
                GAPS + LOADS + "import sqlite3\n"
                "gap('build', os.mkdir, 'build')\n"
                "gap('dist', pathlib.Path('dist').mkdir)\n"
                "gap('NOTES', open, 'NOTES', 'x')\n"
                "gap('CHANGES', open, 'CHANGES', 'a')\n"
                "gap('HISTORY', open, 'HISTORY', 'a+')\n"
                "gap('LOCK', os.open, 'LOCK', os.O_WRONLY | os.O_CREAT | os.O_EXCL)\n"
                "gap('touched', pathlib.Path('touched').touch)\n"
                "gap('stale.txt', os.remove, 'stale.txt')\n"
                "gap('emptydir', os.rmdir, 'emptydir')\n"
                "gap('table.csv', os.rename, 'table.csv', 'moved.csv')\n"
                "gap('LINK', os.symlink, 'keep.txt', 'LINK')\n"
                "gap('current', os.readlink, 'current')\n"
                "gap('run.sh', os.chmod, 'run.sh', 0o755)\n"
                "gap('big.log', os.truncate, 'big.log', 0)\n"
                "gap('cache', shutil.rmtree, 'cache')\n"
                "gap('reports', open, 'reports/r.txt', 'w')\n"
                # what makedirs makes above the directory it makes is made either way: noted
                "assert records(os.makedirs, 'out/a') == ['nofile out', 'datagap out/a'], logged()\n"
                # below data/, known whole: missing from the real repository too
                "for f, a in ((os.mkdir, ('data/sub',)), (open, ('data/new.txt', 'x')), (open, ('data/log.txt', 'a')),\n"
                "             (os.remove, ('data/gone.txt',)), (os.rename, ('data/old.csv', 'data/new.csv')),\n"
                "             (os.symlink, ('known.txt', 'data/link')), (os.readlink, ('data/lnk',))):\n"
                "    assert records(f, *a) == ['nofile ' + a[-1 if f is os.symlink else 0]], (f, a, logged())\n"
                # made anew, or the same whatever is there: quiet, or what is above it noted
                "quiet(lambda: open('out.txt', 'w').close())\n"
                "quiet(lambda: open('data/w.txt', 'w').close())\n"
                "quiet(os.replace, 'out.txt', 'final.txt')\n"
                "quiet(pathlib.Path('out3/a').mkdir, parents=True, exist_ok=True)\n"
                "quiet(pathlib.Path('stale2.txt').unlink, missing_ok=True)\n"
                "quiet(lambda: os.close(__import__('tempfile').mkstemp(dir='.')[0]))\n"
                "quiet(sqlite3.connect, ':memory:')\n"
                "assert records(os.makedirs, 'out2/a', exist_ok=True) == ['nofile out2'], logged()\n"
                "assert records(shutil.rmtree, 'cache2', ignore_errors=True) == ['nofile cache2'], logged()\n"
                "gap('db.sqlite', sqlite3.connect, 'db.sqlite')\n")
    assert all(h.split()[0] in SIGNAL_MAIN for h in hits if h.startswith("datagap "))


def test_a_directory_the_run_made_holds_nothing_of_the_real_repository_until_one_moves_there(tmp_path, py):
    # the root known whole (a footprint's regimes): out/ is not in the real repository, so what
    # this process makes there, and finds missing below it, is the same there; makedirs made it
    # (the use of out/a/b was a data gap, as a probe of out/a/b/x was). Once another process of the
    # run moves data/, which the trace saw in part, into it, what is below may be the real
    # repository's: the run's marker tells this process
    root, log, env = _setup(tmp_path, complete_dirs={"."})
    hits = _run(py, root, env, log,
                "import os, subprocess, sys\n"
                "os.makedirs('out/a/b')\n"
                "assert not os.path.exists('out/a/b/x')\n"
                "subprocess.run([sys.executable, '-c', \"import os; os.rename('data', 'out/data')\"], check=True)\n"
                "assert not os.path.exists('out/data/table.csv') and not os.path.exists('out/a/b/y')\n")
    assert hits[:4] == ["nofile out/a", "nofile out", "nofile out/a/b", "nofile out/a/b/x"], hits
    assert "datagap out/data/table.csv" in hits[4:] and "datagap out/a/b/y" in hits[4:], hits


def test_a_shell_programs_use_of_a_missing_path_is_a_gap_as_a_pythons_is(tmp_path, py):
    # mkdir without -p, rm without -f, rmdir, mv's source and where it puts it (a directory there
    # takes it in), ln's (and a hard link's) names, chmod, touch -c, a file added to with >> or
    # opened with <>, and one written in a directory missing here (>& too): where the real
    # repository may hold the path, a data gap. Quiet: what the line itself removed or made first
    # (rm -f x; mkdir x), what it writes anew (>, >& a file), mkdir -p, rm -f, and a test of what a
    # command before it made
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import subprocess\n"
                "subprocess.run(['bash', '-c', 'mkdir build; rm stale; rmdir edir; mv olddir newdir; ln hard1 hard2; '\n"
                "                'ln -s keep.txt LINK; chmod +x run.sh; touch -c stamp; echo x >> app.log'])\n"
                "subprocess.run(['bash', '-c', 'rm -f x1; mkdir x1; mkdir -p out/a; rm -f gone; echo hi > o.txt && '\n"
                "                'test -f o.txt && test -d out/a; touch t1 && test -f t1'])\n"
                "subprocess.run(['bash', '-c', 'echo a >& o2.txt; test -f o2.txt; echo b 2>&1 >&2; cat <> rw.txt; '\n"
                "                'echo d >& nodir/x.log'], capture_output=True)\n"
                "subprocess.run(['rm', 'stale2'])\n")
    assert sorted(hits) == sorted(["datagap build", "datagap stale", "datagap edir", "datagap olddir",
                                   "datagap newdir", "datagap hard1", "datagap hard2", "datagap LINK", "datagap run.sh",
                                   "datagap stamp", "datagap app.log", "datagap t1", "datagap rw.txt",
                                   "datagap nodir", "datagap stale2"]), hits


def test_a_shell_test_after_a_command_that_moves_links_or_makes_is_judged_after_it(tmp_path, py):
    # the line is read before any of it runs: a test after mv, ln or cp finds there what was at
    # the old name (data/table.csv, which the real repository may hold: data/ is known in part),
    # not what is missing at the new one now (out/table.csv, under a root known whole); where they
    # put it is a use (out, k2, pkg2: known missing). After a program that changes the tree in ways
    # not followed (make, tar, an unknown one), what is missing may be there: a data gap. A command
    # that may not run (after ||, or after && past its chain) leaves what it makes as the line found
    # it (out4/y: missing there too), and what it moves may be at the new name (out5, out6)
    root, log, env = _setup(tmp_path, complete_dirs={".", "pkg"})
    hits = _run(py, root, env, log,
                "import subprocess\n"
                "for line in ('mv data out && test -f out/table.csv', 'ln -s keep.txt k2 && test -f k2',\n"
                "             'cp -r pkg pkg2 && test -f pkg2/extra.py', '[ -d out4 ] || mkdir out4; test -f out4/y',\n"
                "             '[ -d out5 ] || mv out out5; test -f out5/table.csv',\n"
                "             'test -d cond && mv out5 out6 && test -f out6/x; test -f out6/table.csv',\n"
                "             'tar xf a.tar 2>/dev/null; test -f tx'):\n"
                "    subprocess.run(['bash', '-c', line])\n")
    assert hits == ["nofile out", "datagap data/table.csv", "nofile k2", "nofile pkg2", "nofile pkg/extra.py",
                    "nofile out4", "nofile out4", "nofile out4/y", "nofile out5", "nofile out5",
                    "datagap out5/table.csv", "nofile cond", "nofile out6", "datagap out5/x",
                    "datagap out6/table.csv", "nofile a.tar", "datagap tx"], hits


def test_a_change_that_may_not_be_made_here_is_not_taken_as_made(tmp_path, py):
    # a move whose source is missing fails (gone.txt: missing there too, under a root known whole),
    # and one behind && (past its chain) or in a subshell after && may not run: the new name then
    # holds what the real repository has there (data/ is known in part), not what was moved. One
    # after || may run: what it moved may be at the new name, and a listing of it is a data gap
    root, log, env = _setup(tmp_path, complete_dirs={"."})
    hits = _run(py, root, env, log,
                "import subprocess\n"
                "for line in ('mv gone.txt data/; cat data/gone.txt', 'test -d cond && mv keep.txt data/; cat data/keep.txt',\n"
                "             'test -d cond && (mv old.cfg data/); cat data/old.cfg', 'test -d cond || mv data d7; ls -R d7'):\n"
                "    subprocess.run(['bash', '-c', line])\n")
    assert hits == ["nofile gone.txt", "datagap data/gone.txt", "nofile cond", "datagap data/keep.txt",
                    "nofile cond", "datagap data/old.cfg", "nofile cond", "nofile d7", "datagap d7"], hits


def test_a_shells_own_tests_and_readlink_and_realpath_are_probes(tmp_path, py):
    # [[ ]] holds && and || as its words, not between commands: its tests probe both operands.
    # readlink -e and -f, realpath (but -m) and plain readlink look at what is there
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import subprocess\n"
                "subprocess.run(['bash', '-c', '[[ -f keep.txt && -f NOTICE ]] && :; [[ -f keep.txt || -d docs ]];'\n"
                "                '[[ a < b ]] && [[ ( -f keep.txt ) ]]'])\n"
                "for args in (['readlink', '-e', 'LINK1'], ['readlink', '-f', 'dir1/LINK2'], ['realpath', '-e', 'REAL1'],\n"
                "             ['realpath', 'dir2/REAL2'], ['readlink', 'LINK3'], ['realpath', '-m', 'REAL3']):\n"
                "    subprocess.run(args, capture_output=True)\n")
    assert hits == ["datagap NOTICE", "datagap docs", "datagap LINK1", "datagap dir1/LINK2", "datagap REAL1",
                    "datagap dir2/REAL2", "datagap LINK3"], hits


def test_a_probe_outside_the_tree_is_asked_again_once_the_run_links_it_into_the_tree(tmp_path, py):
    # a polling loop's probe of a path outside the tree is settled where it leads nowhere in it;
    # once the run links it (os.symlink, os.rename, ln -s, mv) to data/, which the trace saw in
    # part, it leads there, and the real repository's data/table.csv would be found. (A link that
    # another process makes, not started by this one, is not seen.)
    root, log, env = _setup(tmp_path)
    out = tmp_path / "elsewhere"
    out.mkdir()
    hits = _run(py, root, env, log,
                "import os, subprocess\n"
                f"out = {str(out)!r}\n"
                "for name, link in (('a', lambda d: os.symlink(os.path.abspath('data'), d)),\n"
                "                   ('b', lambda d: subprocess.run(['ln', '-s', os.path.abspath('data'), d])),\n"
                "                   ('c', lambda d: os.rename(os.path.join(out, 'a'), d))):\n"
                "    d = os.path.join(out, name)\n"
                "    for i in range(3):\n"
                "        assert not os.path.exists(os.path.join(d, name + '.csv'))\n"
                "    link(d)\n"
                "    assert not os.path.exists(os.path.join(d, name + '.csv'))\n")
    assert hits == ["datagap data/a.csv", "datagap data/b.csv", "datagap data/c.csv"], hits
