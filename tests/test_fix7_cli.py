"""Regression tests for what the fourth check before the held-out freeze (of ``b3a7b85``) found. Each
case was reproduced against the real checkout, and each test fails on ``b3a7b85`` but those marked as
guards, which hold on both.

``ghostrepo footprint``, ``build`` and ``disclose``:

* ``build`` wrote every file of a reconstruction from its lines: joined with LF, a newline after the
  last one, without an execute bit. A CRLF file, or one without a newline at its end, that the
  footprint's run only probed (``os.stat``, ``os.access``) or used otherwise (``os.chmod``,
  ``os.utime``) was disclosed whole as lines since ``b3a7b85`` (before, a stand-in whose reads log
  ``datagap``), so reading it, or asking its size, answered otherwise than the checkout with nothing
  logged; so did one its run opened, or one ``disclose`` added whole. ``os.access(X_OK)`` of a script
  the run probed answered False where the checkout answers True. A world now holds what lines cannot
  say of a file (``raw``: the exact bytes of one it holds whole whose lines lose them;
  ``executable``: the files it holds that have an execute bit): ``footprint`` and ``disclose`` write
  them, and ``build`` gives the files those bytes and modes.
* ``ghostrepo footprint`` held the text of every file of the repository in memory while the tests ran
  (to disclose a file as it was before the run): it copies the files to a snapshot on disk now.

``scripts/dyn_run.py``:

* In the footprint regimes, a script the footprint's run only probed is a stub, and one it ran a
  module the reconstruction has in part, both written without an execute bit: ``os.access(X_OK)``
  answered False where the checkout answers True, with nothing logged. The footprint regimes take
  the checkout's execute bits now (``write_regime(..., modes=True)``).

The check of these fixes found three regressions, each with a guard below (they hold on ``b3a7b85``):
the snapshot dropped a link to a file it did not copy (a verifier's, one outside the checkout), so
what the run read through it was in no world; ``grade`` read the patch with newline translation,
so a line a candidate added to a CRLF file ended in LF once ``build`` gave the file its bytes; and a
footprint stopped by SIGTERM left its snapshot behind."""

import base64
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tracemalloc

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo import cli  # noqa: E402
from ghostrepo.footprint import access_facts, disclosed_lines, function_lines, layout_lines  # noqa: E402
from ghostrepo.ghost import GhostRepo, write_unknown_inits  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402
from ghostrepo.scope import scope_facts  # noqa: E402
from test_fix3_integration import _main, _run, _write  # noqa: E402
from test_fix5_prefreeze import _git_patch, _regime, _seen, _tree, _world  # noqa: E402
from test_fix6_prefreeze import STORE, STORE_TEST  # noqa: E402
from test_fix2_artifacts import task  # noqa: E402,F401 (a fixture: dyn_run._run on a fake task)

SH = "#!/bin/sh\necho hello\n"
TOOL = "#!/usr/bin/env python3\nprint('manage')\n"


def _chmod(mode, *rels):
    def pre(root):
        for rel in rels:
            os.chmod(os.path.join(str(root), rel), mode)
    return pre


def _edit(rel, old, new):
    def change(root):
        p = os.path.join(str(root), rel)
        with open(p, "rb") as fh:
            b = fh.read()
        assert old in b, (rel, old)
        with open(p, "wb") as fh:
            fh.write(b.replace(old, new))
    return change


def _bytes(t):
    return t if isinstance(t, bytes) else t.encode()


# --- the CLI: footprint, build, grade, disclose ---------------------------------------------------------

def _gr(*args):
    """``python -m ghostrepo ARGS``."""
    return subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=dict(os.environ, PYTHONPATH=ROOT),
                          capture_output=True, text=True, timeout=600)


def _needs_pytest(py):
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("no pytest for " + py)


def _footprint_build(tmp_path, py, files, pre=None):
    """The checkout ``files`` (``pre`` sets modes), its footprint (its tests run with ``py``) and
    the reconstruction built from it: (checkout, world, reconstruction)."""
    repo, world, ghost = tmp_path / "repo", tmp_path / "fp.json", tmp_path / "ghost"
    _tree(tmp_path, files, "repo", pre)
    p = _gr("footprint", str(repo), "-o", str(world), "--python", py, "--", "-q", "-p", "no:cacheprovider", "tests")
    assert p.returncode == 0, p.stdout + p.stderr
    p = _gr("build", str(world), str(ghost), "--verifier-from", str(repo))
    assert p.returncode == 0, p.stdout + p.stderr
    return repo, json.loads(world.read_text()), ghost


def _real(py, tree):
    """The verdict of the tests in a real checkout."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_", "VIRTUAL_ENV"))}
    env.update(PYTHONPATH=str(tree), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=str(tree), env=env,
                       capture_output=True, text=True, timeout=600)
    return "pass" if p.returncode == 0 else "fail", p.stdout[-1500:]


def _grade(tmp_path, py, ghost, patch=""):
    args = ["grade", str(ghost), "--python", py]
    if patch:
        (tmp_path / "cand.diff").write_text(patch)
        args += ["--patch", str(tmp_path / "cand.diff")]
    p = _gr(*args, "--", "-q", "-p", "no:cacheprovider", "tests")
    return json.loads(p.stdout)


TEST_OK = "import pkg.core\n\n\ndef test_ok():\n    assert pkg.core.ok()\n"
CRLF = b"a,b\r\n1,2\r\n"
TABLE = "import os\n\nP = os.path.join('data', 'table.csv')\n\n\ndef ok():\n"
READ_TABLE = b"    return open(P, 'rb').read() == b'a,b\\r\\n1,2\\r\\n'\n"
VERSION = "import os\n\nV = os.path.join('data', 'VERSION')\n\n\ndef ok():\n    return os.path.exists(V)\n"
SCRIPTS = ("import os\nimport subprocess\n\n"
           "S = [os.path.join('bin', 'run.sh'), os.path.join('scripts', 'manage.py')]\n\n\n"
           "def ok():\n    return all(os.access(s, os.X_OK) for s in S)\n")
SIZES = "import os\n\n\ndef sizes():\n    return os.path.getsize('data/nl.txt'), os.path.getsize('data/nonl.txt')\n"
TEST_SIZES = ("import pkg.core\n\n\ndef test_nl():\n    assert pkg.core.sizes()[0] == 6\n\n\n"
              "def test_nonl():\n    assert pkg.core.sizes()[1] == 5\n")


def _run_script(i, out):
    """A candidate that runs the ``i``-th script, and returns whether it printed ``out``."""
    return _edit("pkg/core.py", b"    return all(os.access(s, os.X_OK) for s in S)\n",
                 b"    return subprocess.run([S[%d]], capture_output=True, text=True).stdout == %r\n" % (i, out))


E2E = {
    # the checkout, its modes, candidate patches (each with the verdict the reconstruction gives:
    # None, the real checkout's), and what the footprint's world holds exactly (raw) and as executable
    "a CRLF file the run probed, read as bytes": (
        {"pkg/__init__.py": "", "pkg/core.py": TABLE + "    return os.path.isfile(P)\n", "data/table.csv": CRLF,
         "tests/test_core.py": TEST_OK},
        None, [(_edit("pkg/core.py", b"    return os.path.isfile(P)\n", READ_TABLE), None)],
        ["data/table.csv"], []),
    "a file without a final newline the run probed, compared exactly": (
        {"pkg/__init__.py": "", "pkg/core.py": VERSION, "data/VERSION": "1.2.3", "tests/test_core.py": TEST_OK},
        None, [(_edit("pkg/core.py", b"return os.path.exists(V)", b"return open(V).read() == '1.2.3'"), None)],
        ["data/VERSION"], []),
    "a CRLF file the run changed the mode and times of, read as bytes": (
        {"pkg/__init__.py": "", "pkg/core.py": TABLE + "    os.chmod(P, 0o644)\n    os.utime(P)\n    return True\n",
         "data/table.csv": CRLF, "tests/test_core.py": TEST_OK},
        None, [(_edit("pkg/core.py", b"    return True\n", READ_TABLE), None)], ["data/table.csv"], []),
    "scripts the run asked X_OK of, then run": (
        {"pkg/__init__.py": "", "pkg/core.py": SCRIPTS, "bin/run.sh": SH, "scripts/manage.py": TOOL,
         "tests/test_core.py": TEST_OK},
        # the script it has whole runs as it does in the checkout; the one known only to exist is
        # no script: running it is a gap
        _chmod(0o755, "bin/run.sh", "scripts/manage.py"),
        [(_run_script(0, "hello\n"), None), (_run_script(1, "manage\n"), "abstain")],
        [], ["bin/run.sh", "scripts/manage.py"]),
    "the sizes of files the run probed, with and without a final newline": (
        {"pkg/__init__.py": "", "pkg/core.py": SIZES, "data/nl.txt": "1.2.3\n", "data/nonl.txt": "1.2.3",
         "tests/test_core.py": TEST_SIZES},
        None, [], ["data/nonl.txt"], []),
}


@pytest.mark.parametrize("case", sorted(E2E))
def test_the_cli_reconstruction_has_the_bytes_and_modes_of_what_the_footprint_s_run_touched(tmp_path, py, case):
    _needs_pytest(py)
    files, pre, cands, raw, exe = E2E[case]
    repo, world, ghost = _footprint_build(tmp_path, py, files, pre)
    for i, (change, want) in enumerate([(None, None)] + cands):
        patch = _git_patch(tmp_path, files, change, pre=pre, name=f"cand{i}") if change else ""
        real = _real(py, tmp_path / f"cand{i}" if change else repo)
        assert real[0] == "pass", real
        g = _grade(tmp_path, py, ghost, patch)
        # on b3a7b85: fail, with nothing logged (other bytes, another size, not executable)
        assert g["verdict"] == (want or real[0]), (i, g, world)
    # what lines cannot say is in the world, for those files alone (a file whose lines say it all has
    # no raw bytes), and in the reconstruction
    got = {p: base64.b64decode(b) for p, b in world.get("raw", {}).items()}
    assert got == {p: _bytes(files[p]) for p in raw}, got
    assert sorted(world.get("executable", [])) == exe
    for p in raw:
        assert (ghost / p).read_bytes() == (repo / p).read_bytes()
    for p in files:
        if not p.startswith("tests/") and (ghost / p).exists():
            assert os.access(ghost / p, os.X_OK) == (p in exe), p


def test_the_cli_footprint_keeps_the_bytes_and_mode_a_file_had_before_its_run(tmp_path, py):
    _needs_pytest(py)
    test = STORE_TEST + "\n\ndef test_mode():\n    os.chmod('bin/tool.sh', 0o644)\n"
    files = {"pkg/__init__.py": "", "pkg/store.py": STORE, "data/state.txt": b"orig\r\n",
             "data/other.txt": "other\n", "bin/tool.sh": SH, "tests/test_store.py": test}
    repo, world, ghost = _footprint_build(tmp_path, py, files, _chmod(0o755, "bin/tool.sh"))
    # the run rewrote data/state.txt and took bin/tool.sh's execute bits
    assert (repo / "data/state.txt").read_bytes() == b"changed\n" and not os.access(repo / "bin/tool.sh", os.X_OK)
    assert world["lines"]["data/state.txt"] == {"1": "orig"}
    # on b3a7b85: b"orig\n", and not executable
    assert (ghost / "data/state.txt").read_bytes() == b"orig\r\n"
    assert os.access(ghost / "bin/tool.sh", os.X_OK) and (ghost / "bin/tool.sh").read_bytes() == SH.encode()
    held = list(world["lines"]) + world["files_exist"] + list(world["raw"]) + world["executable"]
    assert not [p for p in held if p.startswith("results")], world


def test_disclose_adds_the_bytes_and_mode_of_a_file_it_discloses(tmp_path, py):
    _needs_pytest(py)
    core = "import os\n\nS = os.path.join('bin', 'run.sh')\n\n\ndef ok():\n    return os.path.isdir('bin')\n"
    files = {"pkg/__init__.py": "", "pkg/core.py": core, "bin/run.sh": "#!/bin/sh\necho hi",
             "tests/test_core.py": TEST_OK}
    pre = _chmod(0o755, "bin/run.sh")
    repo, world, ghost = _footprint_build(tmp_path, py, files, pre)
    assert "bin/run.sh" not in world["lines"] and "bin/run.sh" not in world["files_exist"]  # bin itself, probed
    # the candidate asks whether run.sh is executable, then reads it as bytes
    change = _edit("pkg/core.py", b"return os.path.isdir('bin')",
                   b"return os.access(S, os.X_OK) and open(S, 'rb').read() == b'#!/bin/sh\\necho hi'")
    patch = _git_patch(tmp_path, files, change, pre=pre, name="cand")
    real = _real(py, tmp_path / "cand")
    assert real[0] == "pass", real
    wpath, asked = tmp_path / "fp.json", []
    g = _grade(tmp_path, py, ghost, patch)
    assert g["verdict"] == "abstain", g  # bin is known to exist, its entries are not
    for rnd in range(4):
        if g["verdict"] != "abstain":
            break
        asked += [tuple(r) for r in g["requests"]]
        needs, new, ghost = tmp_path / f"g{rnd}.json", tmp_path / f"w{rnd}.json", tmp_path / f"ghost{rnd}"
        needs.write_text(json.dumps(g))
        p = _gr("disclose", str(repo), str(wpath), "--needs", str(needs), "-o", str(new))
        assert p.returncode == 0, p.stderr
        p = _gr("build", str(new), str(ghost), "--verifier-from", str(repo))
        assert p.returncode == 0, p.stderr
        wpath, g = new, _grade(tmp_path, py, ghost, patch)
    # on b3a7b85: the listing of bin disclosed run.sh to exist, as a stand-in without an execute bit:
    # fail, with nothing logged (and disclosed whole, it would have had a final newline)
    assert g["verdict"] == real[0], (g, asked)
    assert ("file", "bin/run.sh") in asked, asked
    w = json.loads(wpath.read_text())
    assert base64.b64decode(w["raw"]["bin/run.sh"]) == b"#!/bin/sh\necho hi" and w["executable"] == ["bin/run.sh"]
    assert (ghost / "bin/run.sh").read_bytes() == b"#!/bin/sh\necho hi" and os.access(ghost / "bin/run.sh", os.X_OK)


# --- build: what a world without raw bytes and modes, or with ones it cannot use, makes -------------------

def _reference(world_path, out):
    """What ``b3a7b85``'s ``build`` makes of a world's reconstruction (``GhostRepo.write``, then the
    package directories whose __init__.py is unknown listed): every file written from its lines."""
    lines, lengths, exists = cli.load_world(str(world_path))
    extra = cli.load_world_extra(str(world_path))
    g = GhostRepo.from_world({p: d for p, d in lines.items() if not cli.is_verifier(p)}, lengths,
                             {p for p in exists if not cli.is_verifier(p)},
                             files_exist={p for p in extra["files_exist"] if not cli.is_verifier(p)},
                             dirs_exist=extra["dirs_exist"], complete_dirs=extra["complete_dirs"],
                             facts={p: f for p, f in extra["facts"].items() if not cli.is_verifier(p)},
                             withheld=extra["withheld"], open_dirs=extra["open_dirs"],
                             known_absent=extra["known_absent"])
    g.write(str(out))
    write_unknown_inits(str(out), extra["absent"])
    return g


def _files(root):
    return {os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")
            for dp, _, fns in os.walk(root) for fn in fns}


def _same_as_reference(tmp_path, world):
    """Build ``world`` with ``ghostrepo build`` and as ``_reference``: the build has each file the
    reference has, with the same bytes and mode, and besides them only the verifier's files (copied
    from the checkout as they are) and what ``build`` always adds (the hooks, the top-level names)."""
    checkout = tmp_path / "checkout"
    _write(checkout, {"tests/test_x.py": "def test_x():\n    pass\n", "tests/run.sh": SH})
    os.chmod(checkout / "tests/run.sh", 0o755)
    (tmp_path / "w.json").write_text(json.dumps(world))
    built, ref = tmp_path / "built", tmp_path / "ref"
    p = _gr("build", str(tmp_path / "w.json"), str(built), "--verifier-from", str(checkout))
    assert p.returncode == 0, p.stderr
    g = _reference(tmp_path / "w.json", ref)
    assert g.files
    for rel in _files(ref):
        assert (built / rel).read_bytes() == (ref / rel).read_bytes(), rel
        assert stat.S_IMODE(os.stat(built / rel).st_mode) == stat.S_IMODE(os.stat(ref / rel).st_mode), rel
    more = _files(built) - _files(ref)
    assert not [x for x in more if not x.startswith((".ghost_site/", "tests/")) and x != ".ghost_tops.json"], more
    assert os.access(built / "tests/run.sh", os.X_OK) and (built / "tests/run.sh").read_text() == SH
    return built, g


OLD_WORLD = {
    "lines": {"pkg/__init__.py": {}, "data/table.csv": {"1": "a,b", "2": "1,2"}, "data/VERSION": {"1": "1.2.3"},
              "bin/run.sh": {"1": "#!/bin/sh", "2": "echo hello"},
              "pkg/core.py": {"1": "import os", "2": "", "3": "", "4": "def f():", "5": "    return 1"}},
    "lengths": {"pkg/__init__.py": 0, "data/table.csv": 2, "data/VERSION": 1, "bin/run.sh": 2, "pkg/core.py": 9},
    "exists": ["pkg/__init__.py", "data/table.csv", "data/VERSION", "bin/run.sh", "pkg/core.py"],
    "withheld": {"pkg/core.py": [2]},
    "files_exist": ["scripts/manage.py", "data/blob.txt"], "dirs_exist": ["bin", "data", "pkg", "scripts"],
    "complete_dirs": ["bin"],
}


def test_an_old_world_builds_as_before(tmp_path):
    """A guard: a world written before ``raw`` and ``executable`` (a footprint's of a CRLF file, a file
    without a final newline and scripts) builds as it did: each file from its lines, none executable;
    the verifier's files copied as they are."""
    built, g = _same_as_reference(tmp_path, OLD_WORLD)
    assert (built / "data/table.csv").read_bytes() == b"a,b\n1,2\n"
    assert (built / "data/VERSION").read_bytes() == b"1.2.3\n"
    assert not [p for p in g.files if os.access(built / p, os.X_OK)]


def test_raw_bytes_and_modes_go_to_no_file_the_reconstruction_has_in_part(tmp_path):
    """A guard: ``raw`` bytes go only to a file the reconstruction makes whole whose lines they are,
    and neither they nor ``executable`` to a verifier file (copied from the checkout as it is): not
    to a data file it has in part, a module with a comment withheld, a stub, or a file whose lines
    the bytes are not (changed since)."""
    w = json.loads(json.dumps(OLD_WORLD))
    w["lines"].update({"data/part.txt": {"1": "a"}, "data/stale.txt": {"1": "x"},
                       "pkg/held.py": {"1": "", "2": "X = 1"}})
    w["lengths"].update({"data/part.txt": 3, "data/stale.txt": 1, "pkg/held.py": 2})
    w["withheld"]["pkg/held.py"] = [1]
    raw = {"data/part.txt": b"a\r\nb\r\nc\r\n", "data/stale.txt": b"y\r\n", "pkg/held.py": b"# c\r\nX = 1\r\n",
           "scripts/manage.py": b"print(1)", "tests/test_x.py": b"def test_x():\r\n    pass\r\n"}
    w["raw"] = {p: base64.b64encode(b).decode() for p, b in raw.items()}
    w["executable"] = ["tests/test_x.py"]
    built, g = _same_as_reference(tmp_path, w)
    assert g.files["data/part.txt"].kind == "nonpy" and g.files["pkg/held.py"].withheld == [1]
    assert (built / "tests/test_x.py").read_bytes() == b"def test_x():\n    pass\n"
    assert not os.access(built / "tests/test_x.py", os.X_OK)


def test_build_writes_the_raw_bytes_and_modes_of_a_world(tmp_path):
    """Each file the reconstruction makes whole gets its raw bytes, each executable file it makes (a
    stand-in known to exist, a stub) the execute bits; one an earlier build made executable that
    the world does not say is, none."""
    w = json.loads(json.dumps(OLD_WORLD))
    w["raw"] = {p: base64.b64encode(b).decode() for p, b in (("data/table.csv", CRLF), ("data/VERSION", b"1.2.3"))}
    w["executable"] = ["bin/run.sh", "scripts/manage.py", "data/blob.txt"]
    (tmp_path / "w.json").write_text(json.dumps(w))
    built = tmp_path / "built"
    (built / "pkg").mkdir(parents=True)
    (built / "pkg/core.py").write_text("")
    os.chmod(built / "pkg/core.py", 0o755)  # left by an earlier build
    p = _gr("build", str(tmp_path / "w.json"), str(built))
    assert p.returncode == 0, p.stderr
    # on b3a7b85: from their lines, without an execute bit (and pkg/core.py kept its own)
    assert (built / "data/table.csv").read_bytes() == CRLF and (built / "data/VERSION").read_bytes() == b"1.2.3"
    assert sorted(x for x in ("bin/run.sh", "scripts/manage.py", "data/blob.txt", "pkg/core.py", "data/table.csv")
                  if os.access(built / x, os.X_OK)) == ["bin/run.sh", "data/blob.txt", "scripts/manage.py"]
    partial = (built / ".ghost_partial_data").read_text().split()
    assert "data/table.csv" not in partial and "data/blob.txt" in partial and "scripts/manage.py" in partial


# --- footprint: what it holds while the tests run ----------------------------------------------------------

def test_the_cli_footprint_holds_no_file_s_text_while_its_tests_run(tmp_path, monkeypatch, capsys):
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, {"pkg/__init__.py": "X = 1\n",
                  "tests/test_a.py": "import pkg\n\n\ndef test_a():\n    assert pkg.X == 1\n"})
    chunk = ("0123456789abcdef" * 6 + "\n") * 10000
    os.makedirs(repo / "data")
    with open(repo / "data" / "big.txt", "w") as fh:
        for _ in range(42):
            fh.write(chunk)
    size = os.path.getsize(repo / "data" / "big.txt")  # 40 MiB of text the tests never touch
    tmpd = tmp_path / "tmp"
    tmpd.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmpd))
    tracemalloc.start()
    try:
        rc = cli.main(["footprint", str(repo), "-o", str(world), "--", "-q", "-p", "no:cacheprovider", "tests"])
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    stats = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 0 and stats["tests_passed"] == 1 and stats["repo_bytes"] >= size, stats
    # on b3a7b85: more than the file's size, its text held while the tests ran
    assert peak < size // 8, peak
    assert "data/big.txt" not in json.loads(world.read_text())["lines"]
    assert os.listdir(tmpd) == []  # the snapshot is gone


def test_the_cli_footprint_leaves_no_copy_of_the_repository_where_it_writes_no_world(tmp_path, monkeypatch):
    """A guard: a footprint whose run did not run its tests to the end writes no world and leaves
    nothing behind; one stopped by an exception leaves no copy of the repository."""
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, {"pkg/__init__.py": "X = 1\n", "tests/test_a.py": "def test_a():\n    pass\n"})
    tmpd = tmp_path / "tmp"
    tmpd.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmpd))
    assert cli.main(["footprint", str(repo), "-o", str(world), "--", "-q", "no_such_dir"]) not in (0, 1)
    assert not world.exists() and os.listdir(tmpd) == []

    def stop(*a, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run_pytest", stop)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["footprint", str(repo), "-o", str(world), "--", "-q", "tests"])
    assert not world.exists()
    assert not [d for d in os.listdir(tmpd) if (tmpd / d / "pkg" / "__init__.py").exists()], os.listdir(tmpd)


def test_the_cli_footprint_reads_a_link_to_a_file_of_the_repository_as_that_file(tmp_path, py):
    """A guard: what the run read through a link to a file of the repository is that file's text,
    as it was before the run."""
    _needs_pytest(py)
    test = "def test_t():\n    assert open('docs/README.md').read() == 'readme\\n'\n"
    files = {"pkg/__init__.py": "", "README.md": "readme\n", "tests/test_t.py": test}

    def link(root):
        os.makedirs(os.path.join(str(root), "docs"))
        os.symlink(os.path.join("..", "README.md"), os.path.join(str(root), "docs", "README.md"))

    _, world, ghost = _footprint_build(tmp_path, py, files, link)
    assert world["lines"]["docs/README.md"] == {"1": "readme"}, world
    assert _grade(tmp_path, py, ghost)["verdict"] == "pass"


# --- dyn_run: the footprint regimes have the checkout's execute bits ------------------------------------------

def _fp_regimes(tmp_path, py, base, script, pre=None):
    """dyn_run's footprint regimes fp_base, fp_base_funcs and fp_base_files of ``script`` run in the
    base checkout (with the open log and the line tracer), as ``dyn_run._run`` builds them: of each
    module it ran, the lines ``select`` keeps and the layout lines, with the module's static facts;
    whole, what ``footprint_whole`` picks, copied from the checkout (in fp_base_files, every file the
    footprint holds); the tree facts; and, as its ``build`` passes ``modes`` for the footprint
    regimes, the checkout's execute bits."""
    b = _tree(tmp_path, base, "base", pre)
    fp, log, trace = tmp_path / "fp", tmp_path / "open.log", tmp_path / "trace.json"
    shutil.copytree(b, fp, symlinks=True)
    r, _ = _run(py, tmp_path, fp, script, GHOST_OPEN_LOG=str(log), GHOST_TRACE_OUT=str(trace))
    assert r.returncode == 0, r.stderr
    manifest = sorted(base)
    text = [p for p in manifest if dyn_run.is_text_file(os.path.join(b, p))]
    V = [p for p in manifest if dyn_run.is_verifier(p)]
    W_text = [p for p in text if p not in V]
    real_lines = {p: dyn_run.read_lines(os.path.join(b, p)) for p in W_text}
    recs = [x for x in TaskEnv.open_records(str(log)) if x not in ("t.py", "S t.py", "U t.py")]
    executed = {p: ls for p, ls in TaskEnv.trace_lines(str(trace)).items() if p != "t.py"}
    facts = access_facts(recs, W_text, manifest)
    whole = dyn_run.footprint_whole(W_text, executed, facts)
    static_facts = {p: scope_facts("\n".join(real_lines[p]) + "\n") for p in W_text if p.endswith(".py")}
    static_facts = {p: f for p, f in static_facts.items() if f is not None}
    fps = {}
    for grain, select in (("base", disclosed_lines), ("base_funcs", function_lines)):
        lines, held = {}, {}
        for p in W_text:
            if p.endswith(".py") and executed.get(p):
                rl, src = real_lines[p], "\n".join(real_lines[p]) + "\n"
                lines[p] = {k: rl[k - 1] for k in sorted(select(src, executed[p])) if 1 <= k <= len(rl)}
                for k in layout_lines(src):
                    if 1 <= k <= len(rl) and k not in lines[p]:
                        lines[p][k] = ""
                        if rl[k - 1]:
                            held.setdefault(p, []).append(k)
        for p in whole:
            lines[p] = {k + 1: v for k, v in enumerate(real_lines[p])}
        fps[grain] = {"lines": lines, "withheld": held, "lengths": {p: len(real_lines[p]) for p in lines},
                      "exists": set(lines), "files_exist": {p for p in facts["files_exist"] if p not in lines},
                      "facts": {p: static_facts[p] for p in lines if p in static_facts},
                      **{k: set(facts[k]) for k in ("dirs_exist", "complete_dirs", "known_absent")}}
    files_world = {"lines": {}, "lengths": {}, "exists": set(), **{k: set(fps["base"][k]) for k in dyn_run.TREE_FACTS}}
    regimes = {"fp_base": (fps["base"], whole), "fp_base_funcs": (fps["base_funcs"], whole),
               "fp_base_files": (files_world, set(fps["base"]["lines"]))}
    out = {}
    for name, (world, whole_files) in regimes.items():
        out[name] = tmp_path / name
        dyn_run.write_regime(str(out[name]), str(b), world, set(whole_files), V,
                             [p for p in manifest if p not in text and p not in V], modes=name.startswith("fp_"))
    return b, out


XOK = "import os\nfor n in {names!r}:\n    print(n, os.access(n, os.X_OK))\n"


def test_a_script_a_footprint_s_run_only_probed_is_executable_in_its_regimes(tmp_path, py):
    base = {"pkg/__init__.py": "", "bin/tool.py": TOOL, "bin/run.sh": SH, "scripts/manage.py": TOOL}
    names = ("bin/tool.py", "bin/run.sh", "scripts/manage.py")
    pre = _chmod(0o755, *names)
    # the run lists bin and asks whether each script is executable (os.access)
    script = "import os\nprint(sorted(os.listdir('bin')))\n" + XOK.format(names=names)
    b, regimes = _fp_regimes(tmp_path, py, base, script, pre)
    r, hits = _run(py, tmp_path, b, script)
    assert r.stdout.split()[-6:] == ["bin/tool.py", "True", "bin/run.sh", "True", "scripts/manage.py", "True"], r.stderr
    want = r.stdout
    for name, dst in regimes.items():
        assert "scripts/manage.py" in (dst / ".ghost_partial_data").read_text().split()  # a stub
        r, hits = _run(py, tmp_path, dst, script)
        # on b3a7b85 (write_regime takes no modes; without them): the stubs bin/tool.py and
        # scripts/manage.py False, with nothing logged
        assert r.stdout == want and _main(hits) == [], (name, r.stdout, r.stderr, hits)
    # running the stub stays loud
    run = "import subprocess\ntry:\n    subprocess.run(['scripts/manage.py'])\nexcept OSError as e:\n    print(e)\n"
    r, hits = _run(py, tmp_path, regimes["fp_base"], run)
    assert "datagap scripts/manage.py" in _main(hits), (r.stdout, r.stderr, hits)


def test_a_script_a_footprint_s_run_ran_is_executable_in_its_regimes(tmp_path, py):
    tool = ("#!/usr/bin/env python3\nimport sys\n\n\ndef main():\n    print('t')\n\n\n"
            "def other():\n    return 2\n\n\nif __name__ == '__main__':\n    main()\n")
    base = {"pkg/__init__.py": "", "bin/tool.py": tool}
    # the run runs the script (a child Python), and asks whether it is executable
    script = ("import subprocess, sys\nprint(subprocess.run([sys.executable, 'bin/tool.py'], capture_output=True, "
              "text=True).stdout.strip())\n" + XOK.format(names=("bin/tool.py",)))
    b, regimes = _fp_regimes(tmp_path, py, base, script, _chmod(0o755, "bin/tool.py"))
    r, hits = _run(py, tmp_path, b, script)
    assert r.stdout.split() == ["t", "bin/tool.py", "True"], r.stderr
    for name, dst in regimes.items():
        partial = (dst / ".ghost_partial_data").read_text().split()
        assert ("bin/tool.py" in partial) == (name != "fp_base_files"), name  # a module it has in part
        r, hits = _run(py, tmp_path, dst, script)
        # on b3a7b85 (write_regime takes no modes; without them): False in fp_base and fp_base_funcs,
        # with nothing logged
        assert r.stdout.split() == ["t", "bin/tool.py", "True"], (name, r.stdout, r.stderr, hits)
        # where the regime has the module's top-level code in part (its first line and its blank
        # lines, which no line ran), running it as a program logs that (02adb88's hooks)
        top_partial = "bin/tool.py" in (dst / ".ghost_partial").read_text().split()
        assert _main(hits) == (["datagap bin/tool.py"] if top_partial else []), (name, hits)


def test_a_trace_regime_takes_no_mode_from_the_checkout(tmp_path, py):
    """A guard: a regime built without ``modes`` (a trace's) has the files the reconstruction made
    without an execute bit, whatever the checkout has: a trace shows no mode."""
    base = {"pkg/__init__.py": "", "bin/tool.py": TOOL, "bin/run.sh": SH}
    w = _world(_seen({"pkg/__init__.py": "", "bin/tool.py": TOOL}))  # a trace showed tool.py whole
    w["exists"] |= {"bin/run.sh"}  # and run.sh in a listing
    dst = _regime(tmp_path, base, w, pre=_chmod(0o755, "bin/tool.py", "bin/run.sh"))
    r, _ = _run(py, tmp_path, dst, XOK.format(names=("bin/tool.py", "bin/run.sh")))
    assert r.stdout.split() == ["bin/tool.py", "False", "bin/run.sh", "False"], (r.stdout, r.stderr)


def test_the_audit_gives_the_checkout_s_modes_to_the_footprint_regimes_alone(tmp_path, monkeypatch, task):
    """``dyn_run._run`` as the audit runs it: every regime whose name starts with ``fp_`` (with
    ``fp_base+trace_f0``, whose files a trace showed in part as well) is built with the checkout's
    execute bits, and no other (the control copies every file as it is; a trace shows no mode)."""
    meta, trajs = task
    seen = {}
    write_regime = dyn_run.write_regime

    def record(dst, *a, **k):
        seen[os.path.basename(dst)] = k.get("modes", False)
        return write_regime(dst, *a, **k)
    monkeypatch.setattr(dyn_run, "write_regime", record)
    res = {}
    dyn_run._run(meta, trajs, str(tmp_path / "work"), res, 1.0, str(tmp_path))
    assert res["stage"] == "done" and len(seen) == len(res["regimes"]) == 17, (res.get("stage"), seen)
    fp = {n for n in seen if n.startswith("regime_fp_")}
    assert {"regime_fp_base", "regime_fp_base_trace_f0", "regime_fp_both_funcs_nofacts"} <= fp and len(fp) == 9, fp
    # on b3a7b85: none
    assert {n for n, m in seen.items() if m} == fp, seen


# --- what the check of the fixes above found ---------------------------------------------------------------

LINKED = ("def load():\n    return (open('data/other.txt').read() + open('data/fixture.txt').read()\n"
          "            + open('data/outside.txt').read())\n")


def test_guard_the_cli_footprint_reads_a_file_through_a_link_as_what_it_points_to(tmp_path, py):
    """A guard: a link to a verifier's file, or to a file outside the checkout, reads in the
    reconstruction as what it pointed to when the footprint ran. (``b3a7b85`` read through links;
    the snapshot first dropped such a link, so a file the run read was in no world, and a candidate
    that left it alone failed where the checkout passes, with only ``nofile`` logged.)"""
    _needs_pytest(py)
    outside = tmp_path / "outside.txt"
    outside.write_text("far\n")
    files = {"pkg/__init__.py": "", "pkg/core.py": LINKED, "data/other.txt": "x\n", "tests/fixture.txt": "hello\n",
             "tests/test_core.py": "import pkg.core\n\n\ndef test_load():\n    assert pkg.core.load() == 'x\\nhello\\nfar\\n'\n"}

    def links(root):
        os.symlink(os.path.join("..", "tests", "fixture.txt"), os.path.join(str(root), "data", "fixture.txt"))
        os.symlink(str(outside), os.path.join(str(root), "data", "outside.txt"))
    repo, world, ghost = _footprint_build(tmp_path, py, files, links)
    assert world["lines"]["data/fixture.txt"] == {"1": "hello"} and world["lines"]["data/outside.txt"] == {"1": "far"}
    assert _real(py, repo)[0] == "pass"
    g = _grade(tmp_path, py, ghost)
    assert g["verdict"] == "pass", g


CSV_TEST = ("def test_rows():\n    b = open('data/t.csv', 'rb').read()\n"
            "    assert b.count(b'\\r\\n') == b.count(b'\\n') == 3\n")


def test_a_candidate_s_lines_in_a_crlf_file_end_as_in_the_checkout(tmp_path, py):
    """``grade`` reads the patch as ``git apply`` does, without newline translation, so a line a
    candidate adds to a CRLF file the reconstruction has whole ends in CRLF, as in the checkout. (On
    ``b3a7b85`` the file was built from its lines, all ending in LF; once ``build`` gave it its bytes,
    the patch read with translation made the line it added end in LF beside the file's CRLF lines.
    Either way the run failed where the checkout passes, with nothing logged.)"""
    _needs_pytest(py)
    files = {"pkg/__init__.py": "", "data/t.csv": b"a,b\r\n1,2\r\n", "tests/test_rows.py": CSV_TEST}
    repo, world, ghost = _footprint_build(tmp_path, py, files)
    assert "data/t.csv" in world["raw"], world
    assert _real(py, repo)[0] == "fail" and _grade(tmp_path, py, ghost)["verdict"] == "fail"
    patch = _git_patch(tmp_path, files, _edit("data/t.csv", b"1,2\r\n", b"1,2\r\n3,4\r\n"), name="cand")
    assert "+3,4\r\n" in patch
    real = _real(py, tmp_path / "cand")
    assert real[0] == "pass", real
    g = _grade(tmp_path, py, ghost, patch)
    assert g["verdict"] == "pass", g


def test_guard_a_footprint_stopped_by_sigterm_removes_its_copy_of_the_repository(tmp_path):
    """A guard: the snapshot a footprint copies the repository's files to goes, with its pytest,
    when the footprint is stopped by SIGTERM (a timeout's), as when it ends."""
    import signal
    import time
    files = {"pkg/__init__.py": "", "data/big.txt": "x\n" * 1000,
             "tests/test_slow.py": ("import os\nimport time\n\n\ndef test_slow():\n"
                                    "    open(os.environ['FP_TEST_MARK'], 'w').close()\n    time.sleep(60)\n")}
    repo = _tree(tmp_path, files, "repo")
    tmp, mark = tmp_path / "tmp", tmp_path / "running"
    tmp.mkdir()
    p = subprocess.Popen([sys.executable, "-m", "ghostrepo", "footprint", str(repo), "-o", str(tmp_path / "w.json"),
                          "--python", sys.executable, "--", "-q", "-p", "no:cacheprovider", "tests"],
                         env=dict(os.environ, PYTHONPATH=ROOT, TMPDIR=str(tmp), FP_TEST_MARK=str(mark)),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        t = time.time()
        while time.time() - t < 60 and not mark.exists():
            time.sleep(0.1)
        assert mark.exists(), sorted(os.listdir(tmp))  # its tests run
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=60)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    assert not list(tmp.glob("ghost_fp_snap_*")), sorted(os.listdir(tmp))
