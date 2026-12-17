"""Regression tests for the review of the unseen-open fix (test_fix12_unseen_open): reads of a path
the reconstruction lacks, which the real repository may hold, that still logged no main-tier gap,
so that the grader gave a verdict where the run may differ from the real one. A read through
py.path (as pytestconfig.rootdir.join(...).read()), by an external program (cat, head, a shell
running a script, a redirect from a file), through a symbolic link, or with os.open for reading
and writing; and a read below a path this process removed that a move has filled again. Also a
library module named pdb.py, which the fix took for the debugger (a tool). And a binary file such
a read asks for, which disclosure could not give: the run abstained every round."""

import json
import os
import shutil
import subprocess
import sys

import pytest

from ghostrepo.runner import SIGNAL_MAIN

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_fix12_unseen_open import HAS_PYTEST, LOAD, MISSING, ROOT, _run, _setup  # noqa: E402

# a read that fails as a missing file does, whatever it raises (py.path raises its own errors)
FAILS = ("def fails(f, *a):\n"
         "    try:\n        f(*a)\n    except OSError:\n        return\n"
         "    raise AssertionError(a)\n")


def _main(hits):
    return {h for h in hits if h.split()[0] in SIGNAL_MAIN}


def test_a_read_through_py_path_is_the_calling_codes_read(tmp_path, py):
    # py.path (pytest's own copy since 7.2, _pytest/_py, which pytestconfig.rootdir and tmpdir are)
    # carries out the read of the code that calls it, as open does: not a tool's own read. Nor is a
    # listing through it of a directory the reconstruction has in part (data/) a tool's listing
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import py\nfrom _pytest._py.path import LocalPath\n" + FAILS +
                "fails(LocalPath('LICENSE-MIT').read)\n"
                "fails(LocalPath('AUTHORS').read_binary)\n"
                "fails(py.path.local('NOTICE').readlines)\n"
                "LocalPath('data').listdir()\n")
    assert set(hits) == {"datagap LICENSE-MIT", "datagap AUTHORS", "datagap NOTICE", "dirgap data"}, hits
    # as a test does it, under pytest: a probe of it is a gap, as a read is (test_fix12r2_probes)
    os.remove(log)
    (root / "tests").mkdir()
    (root / "tests" / "test_lic.py").write_text(
        "def test_lic(pytestconfig):\n"
        "    assert not pytestconfig.rootdir.join('COPYING').check()\n"
        "    try:\n        pytestconfig.rootdir.join('COPYING').read()\n    except OSError:\n        pass\n")
    r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_lic.py"], cwd=root,
                       env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    hits = log.read_text().split("\n")[:-1]
    assert hits == ["datagap COPYING", "datagap COPYING"], hits


def test_a_library_module_named_pdb_is_not_the_debugger(tmp_path, py):
    # only the standard library's pdb is a tool (it looks for .pdbrc for itself, which stays
    # "nofile": test_fix12_unseen_open); a library's module named pdb.py (a reader of Protein Data
    # Bank files, as ase and parmed have) reads and lists for the code that calls it
    root, log, env = _setup(tmp_path)
    lib = tmp_path / "site" / "chemlib"
    lib.mkdir()
    (lib / "__init__.py").write_text("")
    (lib / "pdb.py").write_text("import os\n\n\n" + LOAD + "\n\ndef entries(d):\n    return os.listdir(d)\n")
    hits = _run(py, root, env, log,
                "from chemlib import pdb\n" + MISSING +
                "missing(pdb.load, 'structures/1abc.pdb')\n"
                "pdb.entries('data')\n")
    assert hits == ["datagap structures/1abc.pdb", "dirgap data"], hits


# (program run, the file it reads that no trace showed): each a data gap
READS = [(["cat", "LICENSE-MIT"], "LICENSE-MIT"),
         (["head", "-n", "5", "AUTHORS"], "AUTHORS"),
         (["tail", "-c", "+3", "HISTORY"], "HISTORY"),
         (["sh", "scripts/a.sh"], "scripts/a.sh"),
         (["bash", "-e", "-o", "pipefail", "scripts/b.sh"], "scripts/b.sh"),
         (["bash", "-euo", "pipefail", "scripts/c.sh"], "scripts/c.sh"),
         ("wc -l < NOTICE", "NOTICE"),
         (". ./env.sh", "env.sh"),
         (["diff", "expected.txt", "keep.txt"], "expected.txt"),
         (["sed", "-n", "1p", "CHANGES"], "CHANGES"),
         (["awk", "-v", "n=1", "{print $n}", "TODO"], "TODO"),
         (["grep", "-c", "x", "keep.txt", "README.txt"], "README.txt"),
         (["make", "-f", "ci.mk"], "ci.mk"),
         (["xargs", "-a", "list.txt", "echo"], "list.txt")]
# programs and shell lines that read nothing missing: option values, patterns, scripts and
# positional parameters are no files, and writing is not reading
QUIET = [["cut", "-d", "/", "-f", "2", "keep.txt"], ["sort", "-t", ".", "-k", "2", "keep.txt"],
         ["head", "-n", "5", "keep.txt"], ["sed", "-e", "s/x/y/", "keep.txt"],
         ["awk", "-F", ":", "-v", "n=1", "{print $n}", "keep.txt"], ["grep", "-e", "pat", "keep.txt"],
         ["diff", "-U", "3", "keep.txt", "old.cfg"], ["bash", "-c", "echo $0 $1", "zero", "one"],
         ["bash", "-euo", "pipefail", "-c", "echo hi"], ["head", "-5", "keep.txt"],
         ["tail", "-n", "+2", "keep.txt"], ["od", "-An", "-tx1", "keep.txt"], ["sort", "-o", "s.txt", "keep.txt"],
         ["uniq", "keep.txt", "u.txt"], ["dd", "if=keep.txt", "of=d.txt", "status=none"],
         ["date", "+%s"], ["uname", "-a"], ["cat", os.devnull], "cat keep.txt > out.txt",
         "tee out2.txt < keep.txt", "cat <<EOF\nx\nEOF"]


def test_a_program_that_reads_a_file_no_trace_showed_is_a_gap(tmp_path, py):
    # cat LICENSE-MIT run from a test reads what the real repository may hold, as open does; so
    # does a shell running a script, or reading a file given on its standard input. Before, only
    # "extproc" (a lower tier) was logged
    root, log, env = _setup(tmp_path)
    have = [(c, p) for c, p in READS if shutil.which(c[0] if isinstance(c, list) else "sh")]
    quiet = [c for c in QUIET if shutil.which(c[0] if isinstance(c, list) else "sh")]
    hits = _run(py, root, env, log,
                "import subprocess\n"
                f"for c in {[c for c, p in have] + quiet!r}:\n"
                "    subprocess.run(c, shell=isinstance(c, str), capture_output=True)\n")
    assert _main(hits) == {"datagap " + p for c, p in have}, hits
    assert len(have) >= 10, have


def test_a_removed_path_that_a_move_fills_again_may_hold_what_the_reconstruction_lacks(tmp_path, py):
    # build/ removed, then data/ (which the reconstruction has in part) moved there: build/x.json
    # may be there in the real run, as data/x.json may be in the real repository. A file removed,
    # then a file moved there and away again, is missing in the real run too
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import os, shutil\n" + MISSING +
                "os.makedirs('build/sub')\n"
                "shutil.rmtree('build')\n"
                "os.rename('data', 'build')\n"
                "missing(open, 'build/x.json')\n"
                "os.remove('keep.txt')\n"
                "os.rename('old.cfg', 'keep.txt')\n"
                "os.rename('keep.txt', 'old.cfg')\n"
                "missing(open, 'keep.txt')\n"
                "os.makedirs('out')\n"
                "shutil.rmtree('out')\n"
                "missing(open, 'out/x.json')\n")
    # (makedirs looks whether build is there before it makes it, which comes out the same either
    # way: noted; making build/sub and out, which the real repository may hold, fails there where
    # they are: data gaps, test_fix12r2c_holes)
    assert hits == ["nofile build", "datagap build/sub", "datagap build/x.json", "nofile keep.txt", "datagap out",
                    "nofile out/x.json"], hits


def test_a_read_through_a_link_or_for_reading_and_writing_is_a_read(tmp_path, py):
    # a link to LICENSE-MIT, which the reconstruction lacks, in the root, outside it, or in a test
    # directory (copied whole, with its links): reading it reads LICENSE-MIT; one to a missing file
    # of the test directory is missing in the real repository too. os.open for reading and writing,
    # neither making nor truncating the file, reads what is there, as open(p, "r+") does; one that
    # makes it (O_CREAT) or only writes is no read
    root, log, env = _setup(tmp_path)
    out = tmp_path / "elsewhere"
    out.mkdir()
    os.symlink(root / "AUTHORS", out / "authors")
    (root / "tests").mkdir()
    os.symlink(os.path.join("..", "HISTORY"), root / "tests" / "history")
    os.symlink("gone.json", root / "tests" / "data.json")
    hits = _run(py, root, env, log,
                "import os\n" + MISSING +
                "os.symlink('LICENSE-MIT', 'lic')\n"
                "missing(open, 'lic')\n"
                f"missing(open, {str(out / 'authors')!r})\n"
                "missing(open, 'tests/history')\n"
                "missing(open, 'tests/data.json')\n"
                "missing(os.open, 'NOTICE', os.O_RDWR)\n"
                "missing(open, 'CHANGES', 'r+')\n"
                "os.close(os.open('new1.txt', os.O_RDWR | os.O_CREAT))\n"
                "os.close(os.open('new2.txt', os.O_WRONLY | os.O_CREAT | os.O_TRUNC))\n")
    # (making the link lic, and opening new1.txt to make it if it is missing and keep it if it is
    # there, are uses of a missing path that the real repository may hold: data gaps since
    # test_fix12r2c_holes; new2.txt is made anew)
    assert hits == ["datagap lic", "datagap LICENSE-MIT", "datagap AUTHORS", "datagap HISTORY", "datagap NOTICE",
                    "datagap CHANGES", "datagap new1.txt"], hits


@pytest.mark.skipif(not HAS_PYTEST, reason="no pytest")
def test_a_binary_file_a_read_asks_for_is_given_whole(tmp_path):
    # a test reads data/blob.bin, a binary file (no lines to disclose) that no trace showed: the
    # reconstruction's run abstains, and disclosure gives the file whole (its bytes, its execute
    # bit), which build writes as it is; before, it gave nothing and the run abstained every round
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "data").mkdir()
    (repo / "mod.py").write_text("X = 1\n")
    blob = b"\x7fELF\x00\x01\xff\xfe binary\r\n\x00"
    (repo / "data" / "blob.bin").write_bytes(blob)
    os.chmod(repo / "data" / "blob.bin", 0o755)
    (repo / "tests" / "test_b.py").write_text(
        "import os\n\n\ndef test_blob():\n"
        f"    assert open('data/blob.bin', 'rb').read() == {blob!r}\n"
        "    assert os.access('data/blob.bin', os.X_OK)\n")
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"lines": {"mod.py": {"1": "X = 1"}}, "lengths": {"mod.py": 1},
                                 "exists": ["mod.py"]}))

    def gr(*args):
        p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=dict(os.environ, PYTHONPATH=ROOT),
                           capture_output=True, text=True)
        assert p.returncode in (0, 1, 3), p.stderr
        return p.returncode, p.stdout

    gr("build", str(world), str(tmp_path / "ghost"), "--verifier-from", str(repo))
    rc, out = gr("grade", str(tmp_path / "ghost"))
    r = json.loads(out)
    assert (rc, r["verdict"], r["hits"], r["requests"]) == (3, "abstain", {"datagap": 1},
                                                            [["dir", "data/blob.bin"], ["file", "data/blob.bin"]]), r
    (tmp_path / "grade.json").write_text(out)
    rc, out = gr("disclose", str(repo), str(world), "--needs", str(tmp_path / "grade.json"),
                 "-o", str(tmp_path / "world2.json"))
    whole = json.loads(out).get("whole")
    gr("build", str(tmp_path / "world2.json"), str(tmp_path / "ghost2"), "--verifier-from", str(repo))
    rc, out = gr("grade", str(tmp_path / "ghost2"))
    r = json.loads(out)
    assert (rc, r["verdict"], r["passed"], r["hits"]) == (0, "pass", 1, {}), r
    assert whole == ["data/blob.bin"] and (tmp_path / "ghost2" / "data" / "blob.bin").read_bytes() == blob
