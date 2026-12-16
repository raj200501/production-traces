"""Regression tests for what a review of the build found.

A path a world knows only by name (``.ghost_unmade``) exists anyway once the build copies a file in
below it (a verifier's, a binary one, one the install wrote): the hooks took it for whole, so a probe
or read of a tracked file the reconstruction lacks there logged ``nofile`` (any tier), and the run
failed with nothing that blocks a verdict. An empty directory the install made below such a path was
not made at all. A trace's lines of its own install's metadata (an egg-info file its ``pip install
-e`` wrote) were built when the real install wrote none, and importlib.metadata read the trace's
version with nothing logged. And pytest >= 8, asking every entry of the root whether it is a virtual
environment, probed below every name known only to exist there: a main-tier record on every run,
for an answer that changes nothing."""

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from dyn_run import install_outputs, write_regime  # noqa: E402
from ghostrepo.ghost import GhostRepo, write_unknown_inits  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, SITE_EXTRA, SITECUSTOMIZE  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
CORE = ("import json, os\n"
        "HERE = os.path.dirname(__file__)\n"
        "\n"
        "\n"
        "def config():\n"
        "    with open(os.path.join(HERE, 'data', 'config.json')) as fh:\n"
        "        return json.load(fh)\n")
REAL = {"pkg/__init__.py": "", "pkg/core.py": CORE, "pkg/data/logo.png": PNG,
        "pkg/data/config.json": '{"a": 1}\n'}
# what a trace saw: pkg/core.py whole, and `ls pkg` (data: a name without an extension)
WORLD = {"lines": {"pkg/__init__.py": {}, "pkg/core.py": dict(enumerate(CORE.splitlines(), 1))},
         "lengths": {"pkg/__init__.py": 0, "pkg/core.py": len(CORE.splitlines())},
         "exists": {"pkg/__init__.py", "pkg/core.py", "pkg/data"}}
SCRIPT = ("import os, sys\n"
          "sys.path.insert(0, os.getcwd())\n"
          "from pkg import core\n"
          "print(os.path.exists('pkg/data/logo.png'), os.path.exists('pkg/data/config.json'), "
          "os.path.isdir('pkg/data/cache'))\n"
          "try:\n"
          "    core.config()\n"
          "except OSError as ex:\n"
          "    print(type(ex).__name__)\n")


def _write(root, files):
    for p, t in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "wb" if isinstance(t, bytes) else "w") as fh:
            fh.write(t)


def _run(py, tmp_path, root, args, cwd=None):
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
    r = subprocess.run([py, *args], cwd=str(cwd or root), env=env, capture_output=True, text=True, timeout=600)
    hits = sorted(set(log.read_text().splitlines())) if log.exists() else []
    return r, hits


def _build(tmp_path, output_dirs=()):
    """The real tree (with what the install made in it) and the regime dyn_run builds from WORLD."""
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(str(real), REAL)
    for d in output_dirs:
        os.makedirs(real / d, exist_ok=True)
    outputs, dirs = install_outputs(str(real), list(REAL))
    assert outputs == [] and sorted(dirs) == sorted(output_dirs)
    g = write_regime(str(dst), str(real), WORLD, set(), [], ["pkg/data/logo.png"], outputs, dirs)
    assert g.unmade == {"pkg/data"}
    return real, dst


def test_a_file_the_build_copies_below_a_path_known_only_by_name_leaves_its_other_entries_unknown(tmp_path, py):
    real, dst = _build(tmp_path, ["pkg/data/cache"])
    (dst / "t.py").write_text(SCRIPT)
    (real / "t.py").write_text(SCRIPT)
    r, hits = _run(py, tmp_path, real, ["t.py"])
    assert r.stdout.split("\n")[:1] == ["True True True"], r.stderr
    r, hits = _run(py, tmp_path, dst, ["t.py"])
    # the copy and the install's directory are there; the tracked file the trace never saw is not,
    # and its directory's other entries are unknown: a gap, not a missing file
    assert r.stdout.split() == ["True", "False", "True", "FileNotFoundError"], r.stderr
    assert hits == ["pathgap pkg/data"] and set(h.split()[0] for h in hits) <= set(SIGNAL_MAIN)


def test_a_missing_entry_of_a_complete_directory_below_such_a_path_is_missing_from_the_real_one_too(tmp_path, py):
    real, dst = _build(tmp_path, ["pkg/data/cache"])
    (dst / "t.py").write_text("import os\nprint(os.path.exists('pkg/data/cache/x.bin'))\n")
    r, hits = _run(py, tmp_path, dst, ["t.py"])
    assert r.stdout.split() == ["False"], r.stderr
    assert hits == ["nofile pkg/data/cache/x.bin"]  # the install's directory is given whole


def test_a_path_below_a_file_the_build_copied_over_a_name_known_only_by_name_is_missing_from_the_real_one_too(
        tmp_path, py):
    root = tmp_path / "ghost"
    lines = {"pkg/__init__.py": {1: "X = 1"}}
    g = GhostRepo.from_world(lines, {"pkg/__init__.py": 1}, set(lines) | {"CODEOWNERS", "docs"})
    g.write(str(root))
    assert g.unmade == {"CODEOWNERS", "docs"}
    _write(str(root), {"CODEOWNERS": "* @owner\n", "docs/logo.png": PNG})  # copied whole by the build
    (root / "t.py").write_text("import os\n"
                               "print(os.path.exists('CODEOWNERS'), os.path.exists('CODEOWNERS/x'), "
                               "os.path.exists('docs/logo.png/x'), os.path.exists('docs/index.md'))\n")
    r, hits = _run(py, tmp_path, root, ["t.py"])
    assert r.stdout.split() == ["True", "False", "False", "False"], r.stderr
    # below a regular file nothing is, in the real repository too; the directory's other entries are unknown
    assert hits == ["nofile CODEOWNERS/x", "nofile docs/logo.png/x", "pathgap docs"]


def test_a_trace_that_read_its_own_installs_metadata_does_not_build_it():
    lines = {"acme/__init__.py": {1: "X = 1"},
             "acme.egg-info/PKG-INFO": {1: "Metadata-Version: 2.1", 2: "Name: acme", 3: "Version: 1.0.1.dev3"},
             "src/acme_x.egg-info/PKG-INFO": {1: "Name: acme-x"},  # the same, in a src layout
             ".git/hooks/post-update.sample": {1: "#!/bin/sh"},
             "PKG-INFO": {1: "Metadata-Version: 1.0", 2: "Name: acme"}}  # an sdist's: some repositories track it
    g = GhostRepo.from_world(lines, {p: len(d) for p, d in lines.items()}, set(lines))
    assert set(g.files) == {"acme/__init__.py", "PKG-INFO"}


@pytest.mark.parametrize("args, expect", [
    (["tests/test_a.py"], []),  # the root's other entries are off the way to the test file
    (["."], ["pathgap README.md", "pathgap data"]),  # under the path given: pytest collects them
])
def test_pytest_asking_an_entry_off_the_way_whether_it_is_a_virtualenv_is_not_logged(tmp_path, py, args, expect):
    p = subprocess.run([py, "-c", "import pytest, sys; sys.exit(int(pytest.__version__.split('.')[0]) < 8)"],
                       capture_output=True)
    if p.returncode:
        pytest.skip("pytest >= 8 is not importable by " + py)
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
