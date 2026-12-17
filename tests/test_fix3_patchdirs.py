"""Regression tests for two findings of the check before the held-out freeze, made after the fix of
empty footprint directories (``test_fix3_emptydirs.py``).

A patch that writes in a directory whose entries are unknown. A candidate (or gold) patch that puts
a file in a directory the reconstruction makes without its entries (an open directory, one a file
copied in below it made, an empty footprint directory) or does not make at all (a name ``ls``
showed), or in a name known only to exist that it wrote as an empty file (a name with a dot),
dropped that directory from the manifest of what the reconstruction does not make
(``apply_patch_edits``). Its other entries were as unknown as before, yet after the patch a caught
import of a module the real directory holds logged only ``nomodule`` (the any tier), and a probe of
a file there nothing at the main tier. The directory stays unmade now (a name with a dot becomes
so): a path missing below it is a gap (``pathgap``), what the patch wrote there is present, and a
path it deleted or renamed away is missing from the patched repository too, which is no gap (before,
it was one where the patch did not write in the directory as well).

Disclosure on demand and a namespace stand-in. A directory whose entries are unknown imports as a
package whose ``__init__.py`` is unknown, so a lookup on it logs ``undef DIR/__init__.py.NAME``.
That record asked only for the file (``module_file``), which the owner has nothing for when the real
directory is a namespace package: no round of ``scripts/ask_run.py`` said the file was absent, the
next round built the same stand-in, and the candidate stayed unresolved. A listing of the directory
did not help either: it was known whole, but stayed open, and still imported as the stand-in. Such
a lookup asks whether the file exists now (``("init", dir)``), and a directory whose listing has no
``__init__.py`` is ``absent``; a listed directory is known whole and to be a directory, and is no
longer open."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.ask import Oracle, disclose, requests_from_run  # noqa: E402
from ghostrepo.ghost import (COMPLETE_DIRS_MANIFEST, NAME_ONLY_MANIFEST, UNKNOWN_INIT_MANIFEST,  # noqa: E402
                             UNMADE_MANIFEST, GhostRepo, apply_patch_edits)
from test_fix3_emptydirs import _footprint_world  # noqa: E402
from test_fix3_integration import CAUGHT, PLUGINS, REAL, _main, _run, _world, _write  # noqa: E402


def _new(path: str, text: str) -> str:
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\nindex 0000000..1111111\n"
            f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+{text}\n")


def _manifest(root, name) -> list[str]:
    return (root / name).read_text().split()


# --- a patch that writes in a directory whose entries are unknown -------------------------------

NEW = _new("plugins/new.py", "Z = 3")
PROBE = "import os\nprint(os.path.exists(os.path.join('plugins', 'extra.py')), os.path.exists('plugins/new.py'))\n"
UNKNOWN = {
    # an owner's listing of the root named it (ask.disclose): made, its entries unknown
    "named by an owner's listing": lambda: (_world(open_dirs={"plugins"}), []),
    # `ls` showed the name; a binary file, which every regime has whole, lies below it
    "made by a file copied below it": lambda: (_world(exists={"plugins"}), ["plugins/logo.png"]),
    # `ls` showed the name, and nothing makes it: the patch does
    "known only by name": lambda: (_world(exists={"plugins"}), []),
    # a verifier footprint's run probed it: made empty (test_fix3_emptydirs.py)
    "known to a footprint only to exist": lambda: (_footprint_world(["S plugins"]), []),
}


@pytest.mark.parametrize("how", sorted(UNKNOWN))
def test_a_patch_that_writes_in_a_directory_whose_entries_are_unknown_leaves_them_unknown(tmp_path, py, how):
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, dict(REAL, **{"plugins/new.py": "Z = 3\n"}))  # the real checkout, patched
    world, binary = UNKNOWN[how]()
    dyn_run.write_regime(str(dst), str(real), world, set(), [], binary)
    assert "plugins" in _manifest(dst, UNMADE_MANIFEST)
    apply_patch_edits(str(dst), NEW)
    r, hits = _run(py, tmp_path, real, CAUGHT, "plugins.extra", "plugins.new")
    assert r.stdout.split() == ["plugins.extra", "imported", "plugins.new", "imported"], r.stderr
    r, hits = _run(py, tmp_path, dst, CAUGHT, "plugins.extra", "plugins.new")
    # the patch's module is there; a module the real directory holds is not, which is a gap (it
    # logged only `nomodule plugins.extra`, the any tier); and importing the package, whose
    # __init__.py is unknown, is logged
    assert r.stdout.split() == ["plugins.extra", "ImportError", "plugins.new", "imported"], r.stderr
    assert _main(hits) == ["nsinit plugins", "pathgap plugins"], hits
    r, hits = _run(py, tmp_path, real, PROBE)
    assert r.stdout.split() == ["True", "True"], r.stderr
    r, hits = _run(py, tmp_path, dst, PROBE)
    assert r.stdout.split() == ["False", "True"], r.stderr
    assert _main(hits) == ["pathgap plugins"], hits  # it logged nothing
    assert "plugins" in _manifest(dst, UNMADE_MANIFEST)


def test_a_name_with_a_dot_that_a_patch_makes_a_directory_is_one_whose_entries_are_unknown(tmp_path, py):
    """tldextract-258's shape: `ls` showed a cache directory with a dot in its name, which the build
    wrote as an empty file (it may be a file); a patch adds a file to it."""
    real, dst = tmp_path / "real", tmp_path / "regime"
    d = "cache/publicsuffix.org-tlds"
    _write(real, {"pkg/__init__.py": "", d + "/old.json": "[]\n", d + "/list.json": "[1]\n"})  # patched
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/__init__.py", d}}
    dyn_run.write_regime(str(dst), str(real), world, set(), [], [])
    assert (dst / d).is_file() and _manifest(dst, NAME_ONLY_MANIFEST) == [d]
    apply_patch_edits(str(dst), _new(d + "/list.json", "[1]"))
    probe = (f"import os\nprint(os.path.exists({d + '/old.json'!r}))\n"
             f"print(open({d + '/list.json'!r}).read().strip())\n")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["True", "[1]"], r.stderr
    r, hits = _run(py, tmp_path, dst, probe)
    assert r.stdout.split() == ["False", "[1]"], r.stderr
    # a gap; it logged `nofile cache/publicsuffix.org-tlds/old.json` (the any tier) only. The file the
    # patch wrote is read whole
    assert _main(hits) == ["pathgap " + d], hits
    assert _manifest(dst, UNMADE_MANIFEST) == [d] and _manifest(dst, NAME_ONLY_MANIFEST) == []


DELETE = ("diff --git a/plugins/old.json b/plugins/old.json\ndeleted file mode 100644\nindex 1111111..0000000\n"
          "--- a/plugins/old.json\n+++ /dev/null\n@@ -1 +0,0 @@\n-[]\n")
RENAME = ("diff --git a/plugins/old.py b/plugins/moved.py\nsimilarity index 100%\n"
          "rename from plugins/old.py\nrename to plugins/moved.py\n")


@pytest.mark.parametrize("patch, removed", [(NEW + DELETE + RENAME, ["plugins/old.json", "plugins/old.py"]),
                                            (DELETE, ["plugins/old.json"])],
                         ids=["with files it writes there", "a deletion alone"])
def test_a_path_the_patch_removes_from_a_directory_whose_entries_are_unknown_is_no_gap(tmp_path, py, patch, removed):
    # the patched real repository lacks it too, so finding it missing costs no verdict. Before, a
    # deletion alone left the directory unmade and logged `pathgap plugins`, and so did the fix
    # above, which keeps it unmade where the patch writes there too
    real, dst = tmp_path / "real", tmp_path / "regime"
    patched = {"plugins/moved.py": "W = 4\n", "plugins/new.py": "Z = 3\n"} if RENAME in patch else {}
    _write(real, dict(REAL, **patched))
    dyn_run.write_regime(str(dst), str(real), _world(open_dirs={"plugins"}), set(), [], [])
    apply_patch_edits(str(dst), patch)
    gone = f"import os\nprint(*[os.path.exists(p) for p in {removed + [removed[0] + '/x']!r}])\n"
    for root in (real, dst):
        r, hits = _run(py, tmp_path, root, gone)
        assert r.stdout.split() == ["False"] * (len(removed) + 1), r.stderr
        assert _main(hits) == [], hits
    r, hits = _run(py, tmp_path, dst, PROBE)  # what else it holds is unknown, as before the patch
    assert _main(hits) == ["pathgap plugins"], hits
    from ghostrepo.ghost import REMOVED_MANIFEST  # new with the fix
    assert _manifest(dst, REMOVED_MANIFEST) == removed and "plugins" in _manifest(dst, UNMADE_MANIFEST)


def test_a_patch_that_writes_in_a_directory_known_whole_leaves_it_whole(tmp_path, py):
    # what a directory known whole lacks, the real one lacks too (the patch's new module aside):
    # no gap, as before
    real, dst = tmp_path / "real", tmp_path / "regime"
    _write(real, {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n", "pkg/new.py": "Z = 3\n"})
    dyn_run.write_regime(str(dst), str(real), _world(complete_dirs={"pkg"}), set(), [], [])
    apply_patch_edits(str(dst), _new("pkg/new.py", "Z = 3"))
    assert "pkg" in _manifest(dst, COMPLETE_DIRS_MANIFEST) and "pkg" not in _manifest(dst, UNMADE_MANIFEST)
    for root in (real, dst):
        r, hits = _run(py, tmp_path, root, CAUGHT, "pkg.speedups", "pkg.new")
        assert r.stdout.split() == ["pkg.speedups", "ImportError", "pkg.new", "imported"], r.stderr
        assert _main(hits) == [], hits


# --- disclosure on demand and a namespace stand-in -------------------------------------------

def test_a_lookup_on_a_package_whose_init_the_reconstruction_lacks_asks_whether_there_is_one(tmp_path):
    regime = tmp_path / "regime"
    (regime / "plugins").mkdir(parents=True)
    (regime / "pkg").mkdir()
    (regime / "pkg" / "__init__.py").write_text("")  # partial: a name it lacks asks for its code only
    hits = ["undef plugins/__init__.py.load", "undef pkg/__init__.py.VERSION", "undef pkg/__init__.py:CONST",
            "undef pkg/core.py.helper"]
    assert set(requests_from_run(hits, [], str(regime))) == {
        ("module_file", "plugins/__init__.py"), ("init", "plugins"), ("module_file", "pkg/__init__.py"),
        ("module_file", "pkg/core.py")}


HASATTR = "import os, sys\nsys.path.insert(0, os.getcwd())\nimport plugins\nprint(hasattr(plugins, 'load'))\n"


@pytest.mark.parametrize("init", ["", PLUGINS], ids=["a namespace package", "a package with an __init__.py"])
def test_the_owners_answer_ends_the_lookups_a_namespace_stand_in_logs(tmp_path, py, init):
    """A round of scripts/ask_run.py: build, run, ask, answer, build again."""
    real = tmp_path / "real"
    files = {"pkg/__init__.py": "", "plugins/extra.py": "Y = 2\n", **({"plugins/__init__.py": init} if init else {})}
    _write(real, files)
    oracle, real_lines = Oracle(str(real), list(files)), {p: t.splitlines() for p, t in files.items()}
    r, hits = _run(py, tmp_path, real, HASATTR)
    want = r.stdout.split()
    assert want == [str(bool(init))], r.stderr
    # an owner's listing of the root named plugins (ask.disclose): made, its entries unknown
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/__init__.py"},
             "open_dirs": {"plugins"}, "absent": set()}
    for rnd in (1, 2):
        dst = tmp_path / f"round{rnd}"
        dyn_run.write_regime(str(dst), str(real), world, set(), [], [], absent=world["absent"])
        r, hits = _run(py, tmp_path, dst, HASATTR)
        if rnd == 1:
            assert "plugins" in _manifest(dst, UNKNOWN_INIT_MANIFEST)
            assert _main(hits) == ["nsinit plugins", "undef plugins/__init__.py.load"], hits
            disclose(world, oracle, requests_from_run(hits, [], str(dst)), real_lines, lambda p: False)
    # the next round answers as the real repository does, with nothing logged: before, the owner
    # had no answer for a namespace package, and it logged the same record again
    assert r.stdout.split() == want and _main(hits) == [], (r.stdout, r.stderr, hits)
    assert world["absent"] == (set() if init else {"plugins"})


def test_a_listed_directory_is_known_whole_and_no_longer_open(tmp_path):
    real = tmp_path / "real"
    files = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "plugins/extra.py": "Y = 2\n", "plugins/sub/a.py": "",
             "changelog.d/1.md": "Fixed.\n"}
    _write(real, files)
    oracle, real_lines = Oracle(str(real), list(files)), {p: t.splitlines() for p, t in files.items()}
    # an open directory, and a name with a dot that `ls` showed, which the build writes as a file
    world = {"lines": {}, "lengths": {}, "exists": {"changelog.d"}, "open_dirs": {"plugins"}}
    reqs = requests_from_run(["pathgap plugins", "dirgap pkg", "dirgap changelog.d"], [], str(tmp_path / "regime"))
    got = disclose(world, oracle, reqs, real_lines, lambda p: False)
    assert world["open_dirs"] == {"plugins/sub"}  # plugins stayed open, so unmade
    # no __init__.py in their listings: no stand-in of one, after this round or another
    assert got["absent"] == world["absent"] == {"plugins", "changelog.d"}
    assert world["complete_dirs"] == world.get("dirs_exist") == {"plugins", "pkg", "changelog.d"}
    # the root's listing names them again: known whole, they are not opened again
    disclose(world, oracle, [("dir", ".")], real_lines, lambda p: False)
    assert world["open_dirs"] == {"plugins/sub"} and world["complete_dirs"] == {".", "plugins", "pkg", "changelog.d"}
    g = GhostRepo.from_world(world["lines"], world["lengths"], world["exists"], files_exist=world["files_exist"],
                             dirs_exist=world["dirs_exist"], complete_dirs=world["complete_dirs"],
                             open_dirs=world["open_dirs"])
    g.write(str(tmp_path / "ghost"))
    # changelog.d is a directory, with its listed file in it: as an empty file, it held none of them
    assert (tmp_path / "ghost" / "changelog.d" / "1.md").is_file()
    assert g.unmade == {"plugins/sub"}, g.unmade


def test_a_patch_that_writes_in_a_directory_an_owner_listed_leaves_it_whole(tmp_path, py):
    # the listing named every entry, so what the directory lacks after the patch the real one
    # lacks too: no gap. Still open, it was unmade, and the patch took it for one whose entries are
    # unknown (and listing it for a gap)
    real, dst = tmp_path / "real", tmp_path / "regime"
    files = {"pkg/__init__.py": "", "plugins/extra.py": "Y = 2\n"}
    _write(real, dict(files, **{"plugins/new.py": "Z = 3\n"}))  # patched
    oracle, real_lines = Oracle(str(real), list(files)), {p: t.splitlines() for p, t in files.items()}
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/__init__.py"},
             "open_dirs": {"plugins"}}
    disclose(world, oracle, requests_from_run(["pathgap plugins"], [], str(dst)), real_lines, lambda p: False)
    dyn_run.write_regime(str(dst), str(real), world, set(), [], [], absent=world["absent"])
    apply_patch_edits(str(dst), NEW)
    script = CAUGHT + "print(sorted(f for f in os.listdir('plugins') if f.endswith('.py')))\n"
    for root in (real, dst):
        r, hits = _run(py, tmp_path, root, script, "plugins.speedups", "plugins.new")
        assert r.stdout.split("\n")[:3] == ["plugins.speedups ImportError", "plugins.new imported",
                                            "['extra.py', 'new.py']"], r.stderr
        assert _main(hits) == [], hits  # it logged `dirgap plugins`
    assert "plugins" in _manifest(dst, COMPLETE_DIRS_MANIFEST) and "plugins" not in _manifest(dst, UNMADE_MANIFEST)
