"""Regression tests for the check of the fix in ``test_fix3_patchdirs.py`` (a patch that writes in
a directory whose entries are unknown; the ask flow and a namespace stand-in), before the freeze.

* An owner's answer that a directory has no ``__init__.py`` (``absent``) held for the build only. A
  candidate or gold patch that put a module in that directory listed it as a package whose
  ``__init__.py`` is unknown again (``apply_patch_edits``), so the run logged the same lookup, the
  owner had nothing new to say, and ``scripts/ask_run.py`` stopped with the candidate unresolved.
  The answer is kept with the reconstruction (``NOINIT_MANIFEST``) and a patch honours it.
* A directory the reconstruction does not make (a name ``ls`` showed) that a patch filled with data
  files only imported as an empty namespace package, and a lookup on it (``hasattr``) logged
  nothing where the real package's ``__init__.py`` defines the name. A directory the patch writes in
  whose entries are unknown is now listed whatever the patch put there, as ``write_unknown_inits``
  lists one.
* A directory known whole that a patch wrote in was dropped from the directories known whole while
  it stayed unmade, so a file missing there became a gap (``pathgap``) where the real one lacks it
  too. It stays whole.
* A patch that deletes the last file of a directory leaves it empty, and git apply removes it; the
  reconstruction kept it, which then existed where the real one did not and imported as an empty
  namespace package, with no record. It is removed now, and unmade: whether the real one is there
  is a gap. (This fix first took a directory known whole for gone; bytecode the install compiled
  there can keep the real one, see ``test_fix4_prefreeze.py``.)
* A binary part of a patch (``GIT binary patch``) that deletes a file left it in the reconstruction,
  and one that creates a file did not make it: an existence check disagreed with the real checkout,
  with no record. (This fix first made such a file with unknown bytes; git apply writes the part's
  bytes, which are not decoded here, so the patch is not applied now: ``patchfail``. The parts with
  no data that GNU patch takes are in ``test_fix4_prefreeze.py``.)"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.ask import Oracle, disclose, requests_from_run  # noqa: E402
from ghostrepo.ghost import (COMPLETE_DIRS_MANIFEST, NOINIT_MANIFEST, REMOVED_MANIFEST,  # noqa: E402
                             UNKNOWN_INIT_MANIFEST, UNMADE_MANIFEST, PatchFailed, apply_patch_edits,
                             write_unknown_inits)
from test_fix3_integration import PLUGINS, PNG, REAL, _main, _run, _world, _write  # noqa: E402
from test_fix3_patchdirs import HASATTR, NEW, _manifest, _new  # noqa: E402


def _lines(root, name) -> list[str]:
    p = root / name
    return p.read_text().split() if p.exists() else []


# --- an owner's answer that a directory has no __init__.py survives a patch ----------------------

def test_the_owners_answer_that_a_directory_has_no_init_holds_for_a_patched_run(tmp_path, py):
    """A round of scripts/ask_run.py grades a candidate in a copy of the build with the patch
    applied (apply_patch_edits). The candidate puts a module in the namespace directory."""
    real, patched = tmp_path / "real", tmp_path / "patched"
    files = {"pkg/__init__.py": "", "plugins/extra.py": "Y = 2\n"}
    _write(real, files)
    _write(patched, dict(files, **{"plugins/new.py": "Z = 3\n"}))
    oracle, real_lines = Oracle(str(real), list(files)), {p: t.splitlines() for p, t in files.items()}
    r, hits = _run(py, tmp_path, patched, HASATTR)
    assert r.stdout.split() == ["False"] and _main(hits) == [], (r.stderr, hits)
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/__init__.py"},
             "open_dirs": {"plugins"}, "absent": set()}
    for rnd in (1, 2):
        dst = tmp_path / f"round{rnd}"
        dyn_run.write_regime(str(dst), str(real), world, set(), [], [], absent=world["absent"])
        apply_patch_edits(str(dst), NEW)
        r, hits = _run(py, tmp_path, dst, HASATTR)
        if rnd == 1:
            assert _main(hits) == ["nsinit plugins", "undef plugins/__init__.py.load"], hits
            disclose(world, oracle, requests_from_run(hits, [], str(dst)), real_lines, lambda p: False)
            assert world["absent"] == {"plugins"}
    # before, the patch listed plugins again, the run logged the same record, and the round loop
    # stopped with nothing new disclosed
    assert _lines(dst, NOINIT_MANIFEST) == ["plugins"] and "plugins" not in _lines(dst, UNKNOWN_INIT_MANIFEST)
    assert r.stdout.split() == ["False"] and _main(hits) == [], (r.stdout, r.stderr, hits)


def test_the_directories_known_to_have_no_init_are_kept_with_the_reconstruction(tmp_path):
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins" / "a.py").write_text("")
    assert write_unknown_inits(str(tmp_path), {"plugins/"}) == []
    assert _lines(tmp_path, NOINIT_MANIFEST) == ["plugins"]
    assert write_unknown_inits(str(tmp_path)) == ["plugins"]
    assert not (tmp_path / NOINIT_MANIFEST).exists()


# --- a directory the patch writes in is listed whatever the patch put there ----------------------

@pytest.mark.parametrize("world, binary", [
    (_world(exists={"plugins"}), []),  # `ls` showed the name, and nothing makes it: the patch does
    (_world(open_dirs={"plugins"}), []),  # an owner's listing named it: made, its entries unknown
    (_world(exists={"plugins"}), ["plugins/logo.png"]),  # made by a binary file copied below it
], ids=["known only by name", "named by an owner's listing", "made by a file copied below it"])
def test_a_directory_a_patch_puts_only_data_in_is_a_package_whose_init_is_unknown(tmp_path, py, world, binary):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, dict(REAL, **{"plugins/data.json": "{}\n"}))  # patched
    dyn_run.write_regime(str(dst), str(real), world, set(), [], binary)
    apply_patch_edits(str(dst), _new("plugins/data.json", "{}"))
    assert "plugins" in _lines(dst, UNKNOWN_INIT_MANIFEST)
    r, hits = _run(py, tmp_path, real, HASATTR)
    assert r.stdout.split() == ["True"], r.stderr
    r, hits = _run(py, tmp_path, dst, HASATTR)
    # the reconstruction lacks the name, and says so (and that importing the package ran a file it
    # does not know); known only by name, plugins imported as an empty namespace package and logged
    # nothing
    assert r.stdout.split() == ["False"], r.stderr
    assert _main(hits) == ["nsinit plugins", "undef plugins/__init__.py.load"], hits


# --- a directory known whole stays whole ----------------------------------------------------------

def test_a_patch_that_writes_in_a_directory_known_whole_and_unmade_leaves_it_whole(tmp_path, py):
    """A union of worlds (fp_base+trace_f0, cli build): a footprint's listing knows the directory
    whole, and a trace's `ls` named it, which the build does not make; a binary file copied below it
    makes it."""
    real, dst = tmp_path / "real", tmp_path / "regime"
    # what the listing found there: the binary file (and, patched, the new module)
    _write(real, {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n", "plugins/logo.png": PNG,
                  "plugins/new.py": "Z = 3\n"})
    world = _world(exists={"plugins"}, complete_dirs={"plugins"})
    dyn_run.write_regime(str(dst), str(real), world, set(), [], ["plugins/logo.png"])
    probe = "import os\nprint(os.path.exists('plugins/other.json'), os.path.exists('plugins/new.py'))\n"
    for patched in (False, True):
        if patched:
            apply_patch_edits(str(dst), NEW)
        r, hits = _run(py, tmp_path, dst, probe)
        assert r.stdout.split() == ["False", str(patched)], r.stderr
        assert _main(hits) == [], hits  # after the patch it logged `pathgap plugins`
    assert "plugins" in _lines(dst, COMPLETE_DIRS_MANIFEST) and "plugins" not in _lines(dst, UNMADE_MANIFEST)


# --- a directory the patch empties ----------------------------------------------------------------

EMPTY = ("diff --git a/pkg/old/__init__.py b/pkg/old/__init__.py\ndeleted file mode 100644\n"
         "index 1111111..0000000\n--- a/pkg/old/__init__.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-OLD = 1\n")
GONE = ("import os, sys\nsys.path.insert(0, os.getcwd())\nprint(os.path.isdir('pkg/old'))\n"
        "try:\n    import pkg.old\n    print('imported')\nexcept ImportError:\n    print('ImportError')\n")


@pytest.mark.parametrize("whole", [False, True], ids=["entries unknown", "known whole"])
def test_a_directory_the_patch_empties_is_removed_and_unmade(tmp_path, py, whole):
    real, dst = tmp_path / "real", tmp_path / "regime"
    # the real checkout after git apply, which removes the directory the deletion left empty
    _write(real, {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n"})
    seen = {"pkg/__init__.py": {}, "pkg/core.py": {1: "def f():", 2: "    return 1"}, "pkg/old/__init__.py": {1: "OLD = 1"}}
    world = {"lines": seen, "lengths": {p: len(d) for p, d in seen.items()}, "exists": set(seen),
             "complete_dirs": {"pkg/old"} if whole else set()}
    dyn_run.write_regime(str(dst), str(real), world, set(), [], [])
    assert (dst / "pkg/old/__init__.py").is_file()
    apply_patch_edits(str(dst), EMPTY)
    assert not (dst / "pkg/old").exists()
    r, hits = _run(py, tmp_path, real, GONE)
    assert r.stdout.split() == ["False", "ImportError"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, GONE)
    # left in place it said `True imported`, with no record
    assert r.stdout.split() == ["False", "ImportError"], r.stderr
    # the real one may hold files the reconstruction never saw, or, known whole, bytecode the
    # install compiled there (no regime copies it), which keeps it: whether it is there is a gap
    assert _main(hits) == ["pathgap pkg/old"], hits
    assert "pkg/old" in _lines(dst, UNMADE_MANIFEST) and _lines(dst, REMOVED_MANIFEST) == ["pkg/old/__init__.py"]


def test_a_directory_the_patch_empties_of_what_the_reconstruction_has_is_unmade_if_more_is_known_there(tmp_path, py):
    # a name known to exist below it that the build does not make (a name without an extension):
    # the real directory is not empty, so git apply keeps it. This fix first kept it here; but a
    # patch that also deletes below that name may empty it (test_fix4_prefreeze.py), so a directory
    # emptied of all the reconstruction made is unmade, whatever is known below it: a gap where
    # the real one is there, as here, never a wrong answer
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, {"pkg/__init__.py": "", "pkg/old/data/x.txt": "1\n"})
    seen = {"pkg/__init__.py": {}, "pkg/old/__init__.py": {1: "OLD = 1"}}
    world = {"lines": seen, "lengths": {p: len(d) for p, d in seen.items()}, "exists": set(seen) | {"pkg/old/data"}}
    dyn_run.write_regime(str(dst), str(real), world, set(), [], [])
    apply_patch_edits(str(dst), EMPTY)
    assert not (dst / "pkg/old").exists() and "pkg/old" in _lines(dst, UNMADE_MANIFEST)
    r, hits = _run(py, tmp_path, dst, "import os\nprint(os.path.isdir('pkg/old'))\n")
    assert r.stdout.split() == ["False"] and _main(hits) == ["pathgap pkg/old"], (r.stderr, hits)


# --- a binary part of a patch -----------------------------------------------------------------------

BIN_DELETE = ("diff --git a/plugins/logo.png b/plugins/logo.png\ndeleted file mode 100644\n"
              "index 1111111111111111111111111111111111111111..0000000000000000000000000000000000000000\n"
              "GIT binary patch\nliteral 0\nHcmV?d00001\n\nliteral 4\nLcmZ?wbhEPc00001\n\n")
BIN_NEW = ("diff --git a/pkg/icon.png b/pkg/icon.png\nnew file mode 100644\n"
           "index 0000000000000000000000000000000000000000..1111111111111111111111111111111111111111\n"
           "GIT binary patch\nliteral 4\nLcmZ?wbhEPc00001\n\nliteral 0\nHcmV?d00001\n\n")


def test_a_binary_part_with_data_is_not_applied(tmp_path):
    """Before, the deletion left the file and the new file was not made, with no record; this fix
    then made the new one with unknown bytes. git apply writes the part's bytes (a delta needs the
    old file's), which are not decoded here: the patch is not applied (``patchfail``), and the run
    abstains. Nothing is changed before the part is reached."""
    base, dst = tmp_path / "base", tmp_path / "regime"
    _write(base, REAL)  # the regime copies the binary file from the base checkout
    dyn_run.write_regime(str(dst), str(base), _world(), set(), [], ["plugins/logo.png"])
    for patch in (BIN_DELETE, BIN_NEW, BIN_DELETE + BIN_NEW):
        with pytest.raises(PatchFailed):
            apply_patch_edits(str(dst), patch)
        assert (dst / "plugins/logo.png").read_bytes() == PNG and not (dst / "pkg/icon.png").exists()
