"""Regression tests for what the third check before the held-out freeze (of ``46dd605``, docs
``46160bc``) found. Each case was reproduced against the real checkout, and each test fails on
``46160bc`` but the three marked as guards, which hold on both: what must stay quiet (a whole file,
a Python child, a directory beside a missing path) and the copy the footprint regimes now rely on.

Footprints:

* A tracked file that a verifier footprint's run moved, linked or changed the mode of, or that
  ``os.lstat`` or ``os.access`` found, was disclosed only as existing, and its regime held an empty,
  non-executable stand-in: reading it after a rename, running it after a chmod, asking whether it
  is executable or how big it is answered otherwise than the real checkout, with nothing logged. A
  footprint now discloses whole every text file its run opened, probed or used otherwise (of the
  modules, those it opened as files or used otherwise and those it ran no line of), and its regimes
  copy them from the checkout, bytes and mode as they are (``dyn_run.footprint_whole``); built from
  lines, a file opened whole also lost carriage returns and the lack of a final newline.
* ``ghostrepo footprint`` took the files the tests made (an atomic write's ``os.replace``, a
  ``sqlite3`` database) for the repository's, and read every file's text after the run.

Hooks:

* A file the reconstruction has in part stayed marked only under its own name: renamed, replaced or
  linked, then read, it logged nothing; nor did running it (after a chmod) or giving it to a program
  that is not a Python with the hooks (``sh script.sh``, ``cat``).
* Listing a directory at or below a path the footprint's run found missing logged ``dirgap``,
  although what is there now was made by the run, the patch or the test patch, as in the real
  checkout.

Patches:

* A directory known whole whose child directory a patch empties lost ``whole`` before it was itself
  emptied, and became a package whose ``__init__.py`` is unknown (``nsinit``, ``undef``)."""

import json
import os
import shutil
import stat
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.ghost import apply_patch_edits  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402
from test_fix3_integration import _main, _run, _write  # noqa: E402
from test_fix5_prefreeze import _git_patch, _regime, _seen, _tree, _world  # noqa: E402


def _chmod(rel, mode):
    def pre(root):
        os.chmod(os.path.join(str(root), rel), mode)
    return pre


# --- a verifier footprint discloses whole what its run moved, ran or probed ---------------------------

def _fp_regime(tmp_path, py, base, script, pre=None):
    """A footprint's own regime as dyn_run builds it: ``script`` run in the real base checkout with
    the open log (no line trace: a module it imported is opened, and ran no traced line); the files
    ``footprint_whole`` picks, whole, in the world and copied from the checkout; its tree facts."""
    b = _tree(tmp_path, base, "base", pre)
    fp, log = tmp_path / "fp", tmp_path / "open.log"
    shutil.copytree(b, fp, symlinks=True)
    r, _ = _run(py, tmp_path, fp, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0, r.stderr
    manifest = sorted(base)
    text = [p for p in manifest if dyn_run.is_text_file(os.path.join(b, p))]
    recs = [x for x in TaskEnv.open_records(str(log)) if x not in ("t.py", "S t.py", "U t.py")]
    facts = access_facts(recs, text, manifest)
    whole = dyn_run.footprint_whole(text, {}, facts)
    real_lines = {p: dyn_run.split_lines((b / p).read_bytes()) for p in whole}
    lines = {p: {k + 1: x for k, x in enumerate(real_lines[p])} for p in whole}
    world = {"lines": lines, "lengths": {p: len(d) for p, d in lines.items()}, "exists": set(lines),
             "withheld": {}, **{k: set(facts[k]) for k in dyn_run.TREE_FACTS}}
    world["files_exist"] -= set(lines)
    dst = tmp_path / "regime"
    dyn_run.write_regime(str(dst), str(b), world, whole, [], [p for p in manifest if p not in text])
    return b, dst, facts, whole


SH = "#!/bin/sh\necho hello\n"
FP_CASES = {
    # (the script, what the real checkout prints, the base's file modes)
    "rename, then read": (
        "import os\nimport pkg\nos.rename('data/keep.txt', 'data/moved.txt')\n"
        "try:\n    print(repr(open('data/moved.txt').read()))\nfinally:\n"
        "    os.rename('data/moved.txt', 'data/keep.txt')\n", ["'keep\\n'"], None),
    "link, then read": (
        "import os\nimport pkg\nos.link('data/keep.txt', 'data/linked.txt')\n"
        "try:\n    print(repr(open('data/linked.txt').read()))\nfinally:\n    os.remove('data/linked.txt')\n",
        ["'keep\\n'"], None),
    "chmod, then run": (
        "import os, subprocess\nimport pkg\nos.chmod('bin/run.sh', 0o755)\n"
        "try:\n    print(subprocess.run(['bin/run.sh'], capture_output=True, text=True).stdout.strip())\n"
        "except OSError as e:\n    print('failed', type(e).__name__)\n", ["hello"], _chmod("bin/run.sh", 0o644)),
    "isdir, then X_OK": (
        "import os\nimport pkg\nprint(os.path.isdir('bin'), os.access('bin/run.sh', os.X_OK))\n",
        ["True", "True"], _chmod("bin/run.sh", 0o755)),
    "lstat size and mode": (
        "import os\nimport pkg\nprint(os.lstat('data/keep.txt').st_size, oct(os.lstat('bin/run.sh').st_mode & 0o111))\n",
        ["5", "0o111"], _chmod("bin/run.sh", 0o755)),
    "exists, then getsize": (
        "import os\nimport pkg\nprint(os.path.exists('data/keep.txt'), os.path.getsize('data/keep.txt'))\n",
        ["True", "5"], None),
    "bytes without a final newline, and CRLF": (
        "import pkg\nprint(repr(open('data/tmpl.txt', 'rb').read()), repr(open('data/crlf.txt', 'rb').read()))\n",
        ["b'Hello", "{name}!'", "b'a\\r\\nb\\r\\n'"], None),
}


@pytest.mark.parametrize("case", sorted(FP_CASES))
def test_a_footprint_discloses_whole_what_its_run_moved_ran_or_probed(tmp_path, py, case):
    base = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "data/keep.txt": "keep\n", "bin/run.sh": SH,
            "data/tmpl.txt": "Hello {name}!", "data/crlf.txt": b"a\r\nb\r\n"}
    script, want, pre = FP_CASES[case]
    b, dst, facts, whole = _fp_regime(tmp_path, py, base, script, pre)
    r, hits = _run(py, tmp_path, b, script)
    assert r.stdout.split() == want, (r.stdout, r.stderr)
    # on 46160bc (built from what it opened, the rest stand-ins): '' or a failure, False, 0 and 0o0,
    # with a final newline and no CR, each with nothing logged
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout.split() == want and _main(hits) == [], (r.stdout, r.stderr, hits, facts, whole)


def test_footprint_whole_keeps_a_module_it_only_probed_as_a_stub():
    files = ["pkg/__init__.py", "pkg/run.py", "pkg/used.py", "pkg/opened.py", "pkg/ran.py", "pkg/empty.py",
             "data/a.txt", "data/b.txt", "data/c.txt", "data/d.txt"]
    facts = access_facts(["S pkg/run.py", "U pkg/used.py", "pkg/opened.py", "pkg/ran.py", "pkg/empty.py",
                          "S data/a.txt", "U data/b.txt", "data/c.txt"], files, files)
    executed = {"pkg/ran.py": {1, 2}, "pkg/empty.py": set()}
    assert dyn_run.footprint_whole(files, executed, facts) == {
        "pkg/used.py", "pkg/opened.py", "pkg/empty.py", "data/a.txt", "data/b.txt", "data/c.txt"}
    assert facts["probed_files"] == {"pkg/run.py", "data/a.txt"}
    assert facts["used_files"] == {"pkg/used.py", "data/b.txt"}


# --- a file known in part stays so where it is moved, run or read by another program ----------------

PART = {"data/notes.txt": "first\nsecond\nthird\n", "scripts/build.sh": "#!/bin/sh\necho one\necho two\n",
        "scripts/whole.sh": "#!/bin/sh\necho whole\n", "pkg/__init__.py": ""}


def _part_regime(tmp_path):
    """A trace world that saw only the first line of data/notes.txt and two of scripts/build.sh."""
    seen = _seen({"pkg/__init__.py": "", "scripts/whole.sh": PART["scripts/whole.sh"]})
    seen["data/notes.txt"] = {1: "first"}
    seen["scripts/build.sh"] = {1: "#!/bin/sh", 2: "echo one"}
    w = _world(seen)
    w["lengths"].update({"data/notes.txt": 3, "scripts/build.sh": 3})
    return _regime(tmp_path, PART, w)


MOVES = {
    "rename": "os.rename('data/notes.txt', 'data/n2.txt')\nopen('data/n2.txt').read()\n",
    "replace": "os.replace('data/notes.txt', 'data/n2.txt')\nopen('data/n2.txt').read()\n",
    "shutil.move": "import shutil\nshutil.move('data/notes.txt', 'data/n2.txt')\nopen('data/n2.txt').read()\n",
    "link": "os.link('data/notes.txt', 'data/n2.txt')\nopen('data/n2.txt').read()\n",
    "its directory renamed": "os.rename('data', 'data2')\nopen('data2/notes.txt').read()\n",
    "into a test directory": ("os.makedirs('tests', exist_ok=True)\nos.rename('data/notes.txt', 'tests/n.txt')\n"
                              "open('tests/n.txt').read()\n"),
}


@pytest.mark.parametrize("how", sorted(MOVES))
def test_a_file_known_in_part_stays_so_where_the_run_moves_it(tmp_path, py, how):
    dst = _part_regime(tmp_path)
    r, hits = _run(py, tmp_path, dst, "import os\n" + MOVES[how])
    assert r.returncode == 0, r.stderr
    # on 46160bc: the first line alone, read with nothing logged
    assert [h for h in _main(hits) if h.startswith("datagap ")], hits


RUNS = {
    "chmod, then run": "os.chmod('scripts/build.sh', 0o755)\nsubprocess.run(['scripts/build.sh'])\n",
    "sh": "subprocess.run(['sh', 'scripts/build.sh'])\n",
    "cat": "subprocess.run(['cat', 'data/notes.txt'], stdout=subprocess.DEVNULL)\n",
    "a shell's command line": "subprocess.run('cat data/notes.txt > /dev/null', shell=True)\n",
    "an option's value": "subprocess.run(['sh', '-e', '--', 'scripts/build.sh'])\n",
}


@pytest.mark.parametrize("how", sorted(RUNS))
def test_running_a_file_known_in_part_or_giving_it_to_another_program_is_a_data_gap(tmp_path, py, how):
    dst = _part_regime(tmp_path)
    r, hits = _run(py, tmp_path, dst, "import os, subprocess\n" + RUNS[how])
    assert r.returncode == 0, r.stderr
    # on 46160bc: extproc alone (not counted), the unknown lines silently missing
    assert [h for h in _main(hits) if h.startswith("datagap ")], hits


def test_a_whole_file_a_python_child_or_a_reconstructed_script_logs_no_data_gap(tmp_path, py):
    """A guard: a Python child with the hooks logs what it reads itself, and a whole script that
    runs as a program logs nothing. (Until fix7 the script here was known in part, and this guard
    took the quiet for right: run as a program, a module whose top-level code is incomplete runs
    its unknown lines as nothing. It is a data gap now: tests/test_fix7_hooks.py.)"""
    tool = "#!/usr/bin/env python3\nprint('hi')\n\n\ndef f():\n    return 1\n"
    base = dict(PART, **{"tools/tool.py": tool})
    seen = _seen({"pkg/__init__.py": "", "scripts/whole.sh": PART["scripts/whole.sh"], "tools/tool.py": tool})
    seen["data/notes.txt"] = {1: "first"}
    w = _world(seen)
    w["lengths"].update({"data/notes.txt": 3})
    dst = _regime(tmp_path, base, w)
    script = ("import os, subprocess, sys\nsubprocess.run(['sh', 'scripts/whole.sh'])\n"
              "subprocess.run([sys.executable, '-c', 'pass', 'data/notes.txt'])\n"
              "subprocess.run(['test', '-f', 'data/notes.txt'])\n"
              "os.chmod('tools/tool.py', 0o755)\nprint(subprocess.run(['tools/tool.py'], capture_output=True, "
              "text=True).stdout.strip())\n")
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout.split() == ["whole", "hi"], (r.stdout, r.stderr)
    assert not [h for h in hits if h.startswith("datagap ")], hits


# --- listing what the run made where the repository has nothing ---------------------------------------

LISTINGS = {
    "os.walk": ("import os\nos.makedirs('data/out/sub', exist_ok=True)\nopen('data/out/sub/r.json', 'w').write('1')\n"
                "print([(d, sorted(f)) for d, _, f in os.walk('data/out')])\n"),
    "glob": ("import glob, os\nos.makedirs('data/out', exist_ok=True)\nopen('data/out/r.json', 'w').write('1')\n"
             "print(sorted(glob.glob('data/out/*.json')))\n"),
    "iterdir": ("from pathlib import Path\nout = Path('data/out/sub')\nout.mkdir(parents=True, exist_ok=True)\n"
                "(out / 'r.json').write_text('1')\nprint(sorted(p.name for p in out.iterdir()))\n"),
}


@pytest.mark.parametrize("how", sorted(LISTINGS))
def test_listing_what_the_run_made_at_a_path_the_repository_lacks_is_no_gap(tmp_path, py, how):
    base = {"pkg/__init__.py": "", "data/keep.txt": "keep\n"}
    w = _world(_seen(base), known_absent={"data/out"}, dirs_exist={"data"})
    dst = _regime(tmp_path, base, w)
    b = _tree(tmp_path, base, "real")
    r, _ = _run(py, tmp_path, b, LISTINGS[how])
    want = r.stdout
    r, hits = _run(py, tmp_path, dst, LISTINGS[how])
    # on 46160bc: dirgap data/out (or data/out/sub)
    assert r.stdout == want and _main(hits) == [], (r.stdout, r.stderr, hits)


def test_a_directory_listed_beside_a_known_absent_path_is_still_a_gap(tmp_path, py):
    """A guard: only what is at or below a missing path is the run's own."""
    base = {"pkg/__init__.py": "", "data/keep.txt": "keep\n", "docs/a.txt": "a\n", "docs/b.txt": "b\n"}
    seen = _seen({"pkg/__init__.py": "", "data/keep.txt": "keep\n", "docs/a.txt": "a\n"})
    dst = _regime(tmp_path, base, _world(seen, known_absent={"data/out"}))
    r, hits = _run(py, tmp_path, dst, "import os\nprint(sorted(os.listdir('docs')))\n")
    assert "dirgap docs" in _main(hits), hits


# --- a patch that empties a directory below one known whole -------------------------------------------

def test_a_known_whole_directory_a_patch_empties_below_is_no_package_of_unknown_init(tmp_path):
    base = {"pkg/__init__.py": "", "pkg/a/b/__init__.py": "", "pkg/a/b/m.py": "M = 1\n"}
    # a trace listed pkg/a (b alone) and pkg/a/b: the real pkg/a has no __init__.py
    w = _world(_seen(base), complete_dirs={"pkg/a", "pkg/a/b"}, dirs_exist={"pkg", "pkg/a", "pkg/a/b"})
    run = _regime(tmp_path, base, w)
    patch = _git_patch(tmp_path, base, lambda r: [os.remove(r / p) for p in ("pkg/a/b/__init__.py", "pkg/a/b/m.py")])
    apply_patch_edits(str(run), patch)
    assert not (run / "pkg/a").exists()
    # on 46160bc: pkg/a listed, so a test file put there made it a package whose __init__.py is unknown
    nsdirs = (run / ".ghost_nsdirs").read_text().split() if (run / ".ghost_nsdirs").exists() else []
    assert "pkg/a" not in nsdirs, nsdirs


# --- ghostrepo footprint: the repository is what the tree held before the run -------------------------

STORE = ("import json, os, sqlite3\n\n\n"
         "def save(path, data, atomic=True):\n"
         "    os.makedirs(os.path.dirname(path), exist_ok=True)\n"
         "    tmp = path + '.tmp' if atomic else path\n"
         "    with open(tmp, 'w') as fh:\n"
         "        json.dump(data, fh)\n"
         "    if atomic:\n"
         "        os.replace(tmp, path)\n"
         "    return path\n\n\n"
         "def index(path):\n"
         "    con = sqlite3.connect(path)\n"
         "    con.execute('create table if not exists t (x)')\n"
         "    con.commit()\n"
         "    con.close()\n")
STORE_TEST = ("import os\nimport pkg.store\n\n\n"
              "def test_save():\n"
              "    assert pkg.store.save('results/run.json', {'a': 1}) == 'results/run.json'\n"
              "    assert pkg.store.save('results/plain.json', {'a': 1}, atomic=False)\n\n\n"
              "def test_index():\n"
              "    os.makedirs('results', exist_ok=True)\n"
              "    pkg.store.index('results/index.db')\n\n\n"
              "def test_state():\n"
              "    with open('data/state.txt', 'w') as fh:\n"
              "        fh.write('changed\\n')\n")


def test_the_cli_footprint_takes_no_file_its_run_made_for_the_repository(tmp_path, py):
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("no pytest for " + py)
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    _write(repo, {"pkg/__init__.py": "", "pkg/store.py": STORE, "data/state.txt": "orig\n",
                  "data/other.txt": "other\n", "tests/test_store.py": STORE_TEST})
    p = subprocess.run([sys.executable, "-m", "ghostrepo", "footprint", str(repo), "-o", str(world),
                        "--python", py, "--", "-q", "-p", "no:cacheprovider", "tests"],
                       env=dict(os.environ, PYTHONPATH=ROOT), capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    w = json.loads(world.read_text())
    made = [x for x in list(w["lines"]) + w.get("files_exist", []) if x.startswith("results")]
    # on 46160bc: results/run.json and results/index.db known to exist, results/plain.json shown
    assert made == [] and "results" in w["known_absent"], w
    # what the file held before the run, not what the run wrote there
    assert w["lines"]["data/state.txt"] == {"1": "orig"}, w["lines"].get("data/state.txt")


def test_the_cli_footprint_discloses_whole_what_its_run_probed_or_moved(tmp_path, py):
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("no pytest for " + py)
    repo, world = tmp_path / "repo", tmp_path / "fp.json"
    test = ("import os\n\n\ndef test_t():\n"
            "    assert os.access(os.path.join('bin', 'run.sh'), os.X_OK)\n"
            "    os.rename(os.path.join('data', 'keep.txt'), os.path.join('data', 'moved.txt'))\n"
            "    os.rename(os.path.join('data', 'moved.txt'), os.path.join('data', 'keep.txt'))\n")
    _write(repo, {"pkg/__init__.py": "", "bin/run.sh": SH, "data/keep.txt": "keep\n", "tests/test_t.py": test})
    os.chmod(repo / "bin/run.sh", 0o755)
    p = subprocess.run([sys.executable, "-m", "ghostrepo", "footprint", str(repo), "-o", str(world),
                        "--python", py, "--", "-q", "-p", "no:cacheprovider", "tests"],
                       env=dict(os.environ, PYTHONPATH=ROOT), capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    w = json.loads(world.read_text())
    # on 46160bc: both known only to exist (empty stand-ins)
    assert w["lines"].get("bin/run.sh") == {"1": "#!/bin/sh", "2": "echo hello"}, w
    assert w["lines"].get("data/keep.txt") == {"1": "keep"}, w
    assert not {"bin/run.sh", "data/keep.txt"} & set(w.get("files_exist", ())), w


def test_the_regimes_copy_a_footprint_s_whole_files_with_their_mode(tmp_path):
    """A guard: what dyn_run's footprint regimes now pass as whole files is copied as it is."""
    base = {"pkg/__init__.py": "", "bin/run.sh": SH, "data/tmpl.txt": "Hello {name}!"}
    b = _tree(tmp_path, base, "base", _chmod("bin/run.sh", 0o755))
    lines = {p: {k + 1: x for k, x in enumerate(dyn_run.split_lines(t.encode()))} for p, t in base.items()}
    world = {"lines": lines, "lengths": {p: len(d) for p, d in lines.items()}, "exists": set(lines)}
    dst = tmp_path / "regime"
    dyn_run.write_regime(str(dst), str(b), world, {"bin/run.sh", "data/tmpl.txt"}, [], [])
    assert (dst / "data/tmpl.txt").read_bytes() == b"Hello {name}!"
    assert stat.S_IMODE(os.stat(dst / "bin/run.sh").st_mode) & 0o111
    assert not [x for x in (dst / ".ghost_partial_data").read_text().split() if x in base]


# --- a tracked link to a directory --------------------------------------------------------------------

LINKED = {"pkg/__init__.py": "", "examples/foo.json": '{\n  "a": 1\n}\n',
          "tests/test_x.py": "def test_x():\n    pass\n"}


def _link(root):
    os.symlink(os.path.join("..", "examples"), os.path.join(str(root), "tests", "fixtures"))


def test_the_control_has_a_tracked_link_to_a_directory(tmp_path, py):
    b = _tree(tmp_path, LINKED, "base", _link)
    manifest = sorted(LINKED) + ["tests/fixtures"]
    text = [p for p in LINKED]
    dirs = dyn_run.tree_dirs(manifest)
    world = {"lines": {}, "lengths": {}, "exists": set(), "dirs_exist": dirs, "complete_dirs": dirs}
    dst = tmp_path / "control"
    dyn_run.write_regime(str(dst), str(b), world, set(text), [p for p in manifest if dyn_run.is_verifier(p)],
                         [p for p in manifest if p not in text and not dyn_run.is_verifier(p)], complete=True)
    script = "import json\nprint(json.load(open('tests/fixtures/foo.json')))\n"
    r, _ = _run(py, tmp_path, b, script)
    want = r.stdout
    # on 46160bc: the link was in no regime, the control included (FileNotFoundError, nothing logged)
    assert os.path.islink(dst / "tests/fixtures")
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout == want and _main(hits) == [], (r.stdout, r.stderr, hits)

