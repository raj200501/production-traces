"""Regression tests for what a review of the build's last fixes (``test_f2_builder.py``) found.

The build left out every line a trace showed below a ``*.egg-info``, ``*.dist-info``, ``.git``,
``.hg`` or ``.svn``, to keep out the metadata a trace's own install wrote. A repository can track
such a file (a vendored package's ``*.dist-info``), and the hooks log no read of a missing path below
package metadata, so a program that read one failed with nothing logged. Only ``.git``, where git
tracks nothing, and a ``<name>.egg-info`` directly in the root or in ``src/``, where a setuptools
install writes one, are left out now, and below other package metadata a file shown in part (a read
of it there logs nothing either).

An owner's answer to a request for a directory's listing (``ask.disclose``, which
``scripts/ask_run.py`` and ``python -m ghostrepo disclose`` use) named the text files directly in it,
and the directory was then taken for whole: the directories in it were missing from its listing, and
a file below one of them that no trace saw was taken for missing from the real repository too
(``nofile``, any tier). The answer names those directories now; they are made, and what they hold
is unknown (``open_dirs``: a path missing below one logs ``pathgap``). Where the build copies no
binary file (``python -m ghostrepo build``), the answer names the binary files too.

The test of pytest's look-aside (``test_f2_builder.py``) was skipped on the task Python, which had no
pytest: the 3.9 cases now run in a virtual environment with pytest made from it (``conftest.py``),
and here also on pytest 8.0.0, which looks for activate scripts in an entry's ``bin/`` instead of a
``pyvenv.cfg``, where uv's cache has it."""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from _pythons import find_python39, with_pytest  # noqa: E402
from dyn_run import install_outputs, write_regime  # noqa: E402
from ghostrepo.ask import Oracle, disclose, requests_from_run  # noqa: E402
from ghostrepo.ghost import GhostRepo, write_unknown_inits  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, SITE_EXTRA, SITECUSTOMIZE  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


def _write(root, files):
    for p, t in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "wb" if isinstance(t, bytes) else "w") as fh:
            fh.write(t)


def _run(py, tmp_path, root, args):
    site = tmp_path / "site"
    if not site.exists():
        site.mkdir()
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE + SITE_EXTRA)
    log = tmp_path / "hits.log"
    if log.exists():
        log.unlink()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_", "VIRTUAL_ENV"))}
    env.update(PYTHONPATH=os.pathsep.join([str(site), str(root)]), GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([py, *args], cwd=str(root), env=env, capture_output=True, text=True, timeout=600)
    hits = sorted(set(log.read_text().splitlines())) if log.exists() else []
    return r, hits


def _ghostrepo(*args):
    env = dict(os.environ, PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=env, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


# -- a trace's lines of package metadata ---------------------------------------------------------

def test_what_a_trace_showed_of_package_metadata_is_built_where_a_repository_may_track_it():
    built = {"pkg/__init__.py": {1: "X = 1"},
             # a vendored package's metadata, which the repository tracks
             "pkg/_vendor/foo-1.2.dist-info/METADATA": {1: "Metadata-Version: 2.1", 2: "Name: foo",
                                                        3: "Version: 1.2"},
             "pkg/_vendor/bar.egg-info/PKG-INFO": {1: "Name: bar"},
             "src/pkg/baz.egg-info/PKG-INFO": {1: "Name: baz"},
             # no install writes a dist-info into the checkout; a git repository can track .hg
             "acme_x-1.0.dist-info/METADATA": {1: "Name: acme-x"},
             ".hg/hgrc": {1: "[paths]"},
             "PKG-INFO": {1: "Metadata-Version: 1.0"}}  # an sdist's: some repositories track it
    left_out = {"acme.egg-info/PKG-INFO": {1: "Name: acme", 2: "Version: 1.0.1.dev3"},  # pip install -e .
                "src/acme.egg-info/SOURCES.txt": {1: "setup.py"},  # the same, in a src layout
                ".git/hooks/post-update.sample": {1: "#!/bin/sh"},
                "vendor/lib/.git": {1: "gitdir: ../../.git/modules/lib"}}  # a submodule's checkout
    # shown in part: below package metadata a read logs nothing, so such a file is not built
    part = {"pkg/_vendor/foo-1.2.dist-info/RECORD": {1: "foo/__init__.py,,"},
            "pkg/_vendor/bar.egg-info/SOURCES.txt": {2: "bar/__init__.py"}, ".hg/store/fncache": {1: "data/x"}}
    lines = {**built, **left_out, **part}
    lengths = {**{p: len(d) for p, d in lines.items()}, "pkg/_vendor/foo-1.2.dist-info/RECORD": 3,
               "pkg/_vendor/bar.egg-info/SOURCES.txt": 2, ".hg/store/fncache": 2}
    g = GhostRepo.from_world(lines, lengths, set(lines))
    assert set(g.files) == set(built) | {".hg/store/fncache"}  # a read of it logs a datagap


VENDORED = ("import os\n"
            "try:\n"
            "    import importlib.metadata as md\n"
            "except ImportError:\n"
            "    import importlib_metadata as md\n"
            "VENDOR = os.path.join(os.path.dirname(__file__), '_vendor')\n"
            "\n"
            "\n"
            "def versions():\n"
            "    with open(os.path.join(VENDOR, 'foo-1.2.dist-info', 'METADATA')) as fh:\n"
            "        read = [ln.split(': ', 1)[1].strip() for ln in fh if ln.startswith('Version: ')]\n"
            "    return read + [d.version for d in md.distributions(path=[VENDOR]) if d.metadata['Name'] == 'foo']\n")
REAL_V = {"pkg/__init__.py": "", "pkg/vendored.py": VENDORED, "pkg/_vendor/foo/__init__.py": "",
          "pkg/_vendor/foo-1.2.dist-info/METADATA": "Metadata-Version: 2.1\nName: foo\nVersion: 1.2\n"}


def test_a_vendored_packages_metadata_a_trace_printed_reads_as_in_the_real_repository(tmp_path, py):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(str(real), REAL_V)
    # a trace printed the module and the vendored metadata, and listed pkg/_vendor
    shown = {p: dict(enumerate(REAL_V[p].splitlines(), 1))
             for p in ("pkg/__init__.py", "pkg/vendored.py", "pkg/_vendor/foo-1.2.dist-info/METADATA")}
    world = {"lines": shown, "lengths": {p: len(d) for p, d in shown.items()},
             "exists": set(shown) | {"pkg/_vendor/foo", "pkg/_vendor/foo-1.2.dist-info"}}
    outputs, dirs = install_outputs(str(real), list(REAL_V))
    write_regime(str(dst), str(real), world, set(), [], [], outputs, dirs)
    for root in (real, dst):
        (root / "t.py").write_text("from pkg.vendored import versions\nprint(versions())\n")
    r, hits = _run(py, tmp_path, real, ["t.py"])
    assert r.stdout.split("\n")[0] == "['1.2', '1.2']", r.stderr
    r, hits = _run(py, tmp_path, dst, ["t.py"])
    assert r.stdout.split("\n")[0] == "['1.2', '1.2']", r.stderr
    assert [h for h in hits if h.split()[0] in SIGNAL_MAIN] == []


# -- an owner's listing of a directory -----------------------------------------------------------

def test_an_owners_listing_names_the_directories_in_it_and_where_asked_its_binary_files(tmp_path):
    files = {"pkg/__init__.py": "", "pkg/data/a.txt": "a\n", "pkg/data/logo.png": PNG,
             "pkg/data/sub/config.json": "{}\n", "pkg/data/imgs/x.png": PNG}
    text = [p for p, t in files.items() if not isinstance(t, bytes)]
    reqs = [("dir", "pkg/data")]
    o = Oracle(str(tmp_path), text)  # as scripts/ask_run.py asks: its builds copy every binary file
    assert o.listings(reqs) == {"pkg/data": ["pkg/data/a.txt"]}
    assert o.subdirs(reqs) == {"pkg/data": ["pkg/data/sub"]}  # imgs holds binary files only
    o = Oracle(str(tmp_path), text, entries=list(files))  # as python -m ghostrepo disclose asks
    assert o.listings(reqs) == {"pkg/data": ["pkg/data/a.txt", "pkg/data/logo.png"]}
    assert o.subdirs(reqs) == {"pkg/data": ["pkg/data/imgs", "pkg/data/sub"]}
    assert o.listings([("dir", "nowhere")]) == {} == o.subdirs([("dir", "nowhere")])
    world = {"lines": {}, "lengths": {}, "exists": {"pkg/data"}}
    got = disclose(world, o, reqs, {p: files[p].splitlines() for p in text}, lambda p: False)
    assert world["complete_dirs"] == {"pkg/data"} and got["lines"] == 1 + 2
    assert world["files_exist"] == {"pkg/data/a.txt", "pkg/data/logo.png"}
    assert world["open_dirs"] == {"pkg/data/imgs", "pkg/data/sub"}
    g = GhostRepo.from_world({}, {}, world["exists"], files_exist=world["files_exist"],
                             complete_dirs=world["complete_dirs"], open_dirs=world["open_dirs"])
    assert {"pkg/data/imgs", "pkg/data/sub"} <= g.dirs and g.unmade == {"pkg/data/imgs", "pkg/data/sub"}
    # an owner's checkout has caches and package metadata it does not track: they are not made
    g = GhostRepo.from_world({}, {}, set(), open_dirs={"acme.egg-info", ".tox", "pkg/__pycache__"})
    assert g.dirs == set() == g.unmade


CORE = ("import json, os\n"
        "HERE = os.path.dirname(__file__)\n"
        "\n"
        "\n"
        "def limit():\n"
        "    with open(os.path.join(HERE, 'data', 'sub', 'config.json')) as fh:\n"
        "        return json.load(fh)['limit']\n")
REAL = {"pkg/__init__.py": "", "pkg/core.py": CORE, "pkg/data/logo.png": PNG,
        "pkg/data/sub/config.json": '{"limit": 3}\n'}
# what a trace saw: pkg/core.py whole, and `ls pkg` (data: a name without an extension)
WORLD = {"lines": {"pkg/__init__.py": {}, "pkg/core.py": dict(enumerate(CORE.splitlines(), 1))},
         "lengths": {"pkg/__init__.py": 0, "pkg/core.py": len(CORE.splitlines())},
         "exists": {"pkg/__init__.py", "pkg/core.py", "pkg/data"}}
SCRIPT = ("import os, sys\n"
          "sys.path.insert(0, os.getcwd())\n"
          "from pkg import core\n"
          "print(sorted(os.listdir('pkg/data')))\n"
          "try:\n"
          "    print(core.limit())\n"
          "except OSError as ex:\n"
          "    print(type(ex).__name__)\n")


def test_a_file_below_a_directory_an_owners_listing_named_is_a_gap_not_a_missing_file(tmp_path, py):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(str(real), REAL)
    text = [p for p, t in REAL.items() if not isinstance(t, bytes)]
    world = {"lines": {p: dict(d) for p, d in WORLD["lines"].items()}, "lengths": dict(WORLD["lengths"]),
             "exists": set(WORLD["exists"])}
    # the first build's run logged `pathgap pkg/data` (see test_f2_builder.py); the owner answers it
    reqs = requests_from_run(["pathgap pkg/data"], [], str(dst))
    disclose(world, Oracle(str(real), text), reqs, {p: REAL[p].splitlines() for p in text}, lambda p: False)
    assert world["complete_dirs"] == {"pkg/data"} and world["open_dirs"] == {"pkg/data/sub"}
    g = write_regime(str(dst), str(real), world, set(), [], ["pkg/data/logo.png"])
    assert g.unmade == {"pkg/data/sub"}
    for root in (real, dst):
        (root / "t.py").write_text(SCRIPT)
    r, hits = _run(py, tmp_path, real, ["t.py"])
    assert r.stdout.split("\n")[:2] == ["['logo.png', 'sub']", "3"], r.stderr
    r, hits = _run(py, tmp_path, dst, ["t.py"])
    # the directory lists as the real one does; what the directory in it holds is unknown: a gap
    assert r.stdout.split("\n")[:2] == ["['logo.png', 'sub']", "FileNotFoundError"], r.stderr
    assert hits == ["pathgap pkg/data/sub"]


def test_the_clis_disclose_names_the_binary_files_and_directories_its_build_then_makes(tmp_path):
    repo, ghost = tmp_path / "repo", tmp_path / "ghost"
    _write(str(repo), REAL)
    world, needs, out = tmp_path / "w.json", tmp_path / "needs.json", tmp_path / "w2.json"
    world.write_text(json.dumps({"lines": {p: {str(k): v for k, v in d.items()} for p, d in WORLD["lines"].items()},
                                 "lengths": WORLD["lengths"], "exists": sorted(WORLD["exists"])}))
    needs.write_text(json.dumps({"requests": [["file", "pkg/data"], ["dir", "pkg/data"]]}))
    rc, o, e = _ghostrepo("disclose", str(repo), str(world), "--needs", str(needs), "-o", str(out))
    assert rc == 0, e
    w = json.loads(out.read_text())
    assert (w["complete_dirs"], w["open_dirs"], w["files_exist"]) == (["pkg/data"], ["pkg/data/sub"],
                                                                     ["pkg/data/logo.png"])
    rc, o, e = _ghostrepo("build", str(out), str(ghost))
    assert rc == 0, e
    assert (ghost / "pkg" / "data" / "sub").is_dir() and (ghost / "pkg" / "data" / "logo.png").is_file()
    assert (ghost / ".ghost_unmade").read_text().split() == ["pkg/data/sub"]
    assert "pkg/data/logo.png" in (ghost / ".ghost_partial_data").read_text().split()  # written empty: a read is a gap


# -- pytest 8.0's probe for a virtual environment, on the task Python -----------------------------

@pytest.mark.parametrize("args, expect", [
    (["tests/test_a.py"], []),  # the root's other entries are off the way to the test file
    (["."], ["pathgap README.md", "pathgap data"]),  # under the path given: pytest collects them
])
def test_pytest_80_asking_an_entry_off_the_way_for_its_bin_directory_is_not_logged_on_the_task_python(
        tmp_path, args, expect):
    py39, why = find_python39()
    if not py39:
        pytest.skip(why)
    py, why = with_pytest(py39, str(tmp_path), "pytest==8.0.0")
    if why:
        pytest.skip(why)
    root = tmp_path / "ghost"
    lines = {"pkg/__init__.py": {1: "X = 1"}, "tests/test_a.py": {1: "def test_a():", 2: "    assert True"}}
    # an ls of the root: README.md (a dotted name, written empty: it may be a directory), data (not made)
    g = GhostRepo.from_world(lines, {p: len(d) for p, d in lines.items()}, set(lines) | {"README.md", "data"})
    g.write(str(root))
    _write(str(root), {"data/logo.png": PNG})  # a binary file the build copied in
    write_unknown_inits(str(root))
    r, hits = _run(py, tmp_path, root, ["-m", "pytest", "-q", "-p", "no:cacheprovider", *args])
    assert "1 passed" in r.stdout, r.stdout + r.stderr
    assert [h for h in hits if h.split()[0] in SIGNAL_MAIN] == sorted(expect)
