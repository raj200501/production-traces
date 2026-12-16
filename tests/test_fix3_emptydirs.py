"""Regression tests for a directory that a verifier footprint knows only to exist and that the build
makes empty (left open by the review of the merge before the held-out freeze,
``test_fix3_integration.py``).

A footprint's ``dirs_exist`` holds the directories its run probed and those in a directory it
listed: the import system lists every package directory it imports from, so a package's
subpackages that the tests never imported are among them. The build made such a directory empty
and, unlike a directory an owner's listing named (``open_dirs``), did not take it for one whose
entries are unknown: imported, it was an empty namespace package, so a lookup on it (``hasattr``,
``getattr`` with a default, a caught ``from ... import``) and a caught import of a module below it
logged nothing at the main tier, where the real package may define the name or hold the module. On
the 17 development tasks of the smoke runs, 18 real packages of 4 tasks were made empty so in the
``*_funcs`` footprint regimes. Git tracks no empty directory, so the real directory holds files the
reconstruction knows nothing of: it is unmade now, as an open directory is."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.ghost import GhostRepo  # noqa: E402
from test_fix3_integration import CAUGHT, LOOKUP, REAL, SEEN, _main, _run, _world, _write  # noqa: E402


def _footprint_world(records, **kw):
    """The world of a footprint whose run left ``records`` (``runner.SITE_EXTRA``'s open log) and
    executed what a trace printed of pkg (``SEEN``)."""
    facts = access_facts(records, set(SEEN), set(REAL))
    return _world(files_exist=facts["files_exist"], dirs_exist=facts["dirs_exist"],
                  complete_dirs=facts["complete_dirs"], **kw)


@pytest.mark.parametrize("records", [["D ."], ["S plugins"]], ids=["in a directory it listed", "probed"])
def test_a_directory_a_footprint_knows_only_to_exist_is_one_whose_entries_are_unknown(tmp_path, py, records):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, REAL)
    world = _footprint_world(records)
    assert "plugins" in world["dirs_exist"] and "plugins" not in world["complete_dirs"]
    g = dyn_run.write_regime(str(dst), str(real), world, set(), [], [])
    assert "plugins" in g.unmade and (dst / "plugins").is_dir() and not os.listdir(dst / "plugins")
    assert "plugins" in (dst / ".ghost_nsdirs").read_text().split()
    # a lookup the real __init__.py answers
    r, hits = _run(py, tmp_path, real, LOOKUP)
    assert r.stdout.split() == ["True", "real", "True"], r.stderr
    r, hits = _run(py, tmp_path, dst, LOOKUP)
    assert r.stdout.split()[:2] == ["False", "None"], r.stderr
    assert {h.split()[0] for h in _main(hits)} >= {"undef", "nsinit"}, hits
    # a caught import of a module the real directory holds
    r, hits = _run(py, tmp_path, real, CAUGHT, "plugins.extra")
    assert r.stdout.split() == ["plugins.extra", "imported"], r.stderr
    r, hits = _run(py, tmp_path, dst, CAUGHT, "plugins.extra")
    assert r.stdout.split() == ["plugins.extra", "ImportError"], r.stderr
    assert "pathgap plugins" in _main(hits), hits
    # a probe of a file the real directory holds
    probe = "import os\nprint(os.path.exists(os.path.join('plugins', 'logo.png')))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["True"], r.stderr
    r, hits = _run(py, tmp_path, dst, probe)
    assert r.stdout.split() == ["False"], r.stderr
    assert _main(hits) == ["pathgap plugins"], hits


def test_a_directory_known_whole_or_with_a_known_file_below_it_is_not_unmade():
    # listed itself: its entries are known (here none but the ones given); a known file below one:
    # what is missing there is missing from the real directory (assumption A2, as before); a test
    # directory is copied whole; a cache is no part of the repository; the root is no directory
    # below which a path could be missing
    g = GhostRepo.from_world(
        {"pkg/__init__.py": {}, "pkg/core.py": {1: "def f():", 2: "    return 1"}, "lib/a.py": {1: "A = 1"}},
        {"pkg/__init__.py": 0, "pkg/core.py": 2, "lib/a.py": 1}, set(),
        dirs_exist={"pkg", "lib", "lib/sub", "listed", "tests/data", ".mypy_cache", "."},
        complete_dirs={".", "listed"})
    assert g.unmade == {"lib/sub"}, g.unmade
    assert {"listed", "tests/data", "lib/sub"} <= g.dirs


def test_the_complete_control_makes_no_directory_unmade(tmp_path):
    # the control knows every directory whole: nothing it makes is unmade
    real, dst = tmp_path / "real", tmp_path / "control"
    _write(real, REAL)
    dirs = {"pkg", "plugins"}
    world = _world(dirs_exist=dirs, complete_dirs=dirs | {"."})
    g = dyn_run.write_regime(str(dst), str(real), world, set(), [], [], complete=True)
    assert g.unmade == set(), g.unmade
