"""A candidate patch that a reconstruction could not take was graded anyway. ``dyn_run`` caught the
error, recorded ``applied=False``, which nothing read, and ran the tests on the part applied before
it: 13 audit runs. In 12 (tldextract-258) the patch added files under a directory the agent had
made, which the builder wrote as an empty file (a name with a dot known only to exist), so making
the directory failed and the rest of the patch was skipped; in one (ipopo-120) the reconstruction
had a directory where the patch edits a file. Such a name now becomes the directory the patch
needs; a patch that still cannot be applied logs ``patchfail``, a core signal, and asks for
nothing.

Then, from the review: a file a patch creates over one the reconstruction holds with its text fails
the patch, as in the real checkout (six candidates that add the egg-info files the install wrote had
verdicts in every reconstruction); a module the patch puts in a directory known only to exist
lists the package's unknown __init__.py; the validated pipeline keeps no test from a gold patch the
reconstruction could not take."""

import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ghostrepo.ask import blocks_verdict, requests_from_run  # noqa: E402
from ghostrepo.ghost import (COMPLETE_DIRS_MANIFEST, KNOWN_SIDECAR, NAME_ONLY_MANIFEST,  # noqa: E402
                             PARTIAL_DATA_MANIFEST, SITECUSTOMIZE, STUB_SRC, UNKNOWN_INIT_MANIFEST,
                             UNMADE_MANIFEST, GhostRepo, PatchFailed, apply_patch_edits, write_unknown_inits)
from ghostrepo.runner import SIGNAL_ANY, SIGNAL_CORE, SIGNAL_MAIN, TaskEnv  # noqa: E402

MOD = {1: "def f():", 2: "    return 1"}


def _new(path: str, text: str) -> str:
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\nindex 0000000..1111111\n"
            f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+{text}\n")


def _edit(path: str, line: int, old: str, new: str) -> str:
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -{line} +{line} @@\n-{old}\n+{new}\n")


def _manifest(root, name) -> list[str]:
    return (root / name).read_text().split()


def _ghost(tmp_path, **kw):
    """tldextract-258's shape: a module, a cache directory the agent made (``ls`` showed its name,
    which has a dot), a name without one (not made), and one more name known only to exist."""
    root = tmp_path / "ghost"
    exists = {"pkg/mod.py", "cache/publicsuffix.org-tlds", "urls", "NEWS.rst"} | kw.pop("exists", set())
    GhostRepo.from_world({"pkg/mod.py": MOD}, {"pkg/mod.py": 2}, exists, **kw).write(str(root))
    return root


def test_a_name_known_only_to_exist_becomes_the_directory_the_patch_writes_in(tmp_path):
    root = _ghost(tmp_path)
    assert (root / "cache" / "publicsuffix.org-tlds").is_file()
    assert _manifest(root, NAME_ONLY_MANIFEST) == ["NEWS.rst", "cache/publicsuffix.org-tlds"]
    assert _manifest(root, UNMADE_MANIFEST) == ["urls"]
    # the file under the name comes first: the error used to skip the rest of the patch
    patch = (_new("cache/publicsuffix.org-tlds/list.json", '{"tlds": ["com"]}') + _new("urls/a.txt", "x")
             + _edit("pkg/mod.py", 2, "    return 1", "    return 2"))
    apply_patch_edits(str(root), patch)
    assert (root / "cache" / "publicsuffix.org-tlds" / "list.json").read_text() == '{"tlds": ["com"]}\n'
    assert (root / "urls" / "a.txt").read_text() == "x\n"
    assert (root / "pkg" / "mod.py").read_text() == "def f():\n    return 2\n"
    # the paths that became directories are names known only to exist no more, and are not read as
    # data; their other entries are unknown, so they are unmade, as an open directory is: this
    # asserted UNMADE_MANIFEST == [] until the patch-into-unmade fix, and a missing entry below
    # them (a caught import, a probe) then logged nothing at the main tier (test_fix3_patchdirs.py)
    assert _manifest(root, NAME_ONLY_MANIFEST) == ["NEWS.rst"]
    assert _manifest(root, UNMADE_MANIFEST) == ["cache/publicsuffix.org-tlds", "urls"]
    assert _manifest(root, PARTIAL_DATA_MANIFEST) == ["NEWS.rst"]


def test_a_patch_that_writes_or_deletes_a_name_known_only_to_exist_settles_it_as_a_file(tmp_path):
    root = _ghost(tmp_path, exists={"CHANGES.txt"})
    apply_patch_edits(str(root), _edit("NEWS.rst", 3, "old", "new") + _edit("urls", 1, "a", "b")
                      + "diff --git a/CHANGES.txt b/CHANGES.txt\ndeleted file mode 100644\n--- a/CHANGES.txt\n"
                        "+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")
    assert not (root / "CHANGES.txt").exists()
    assert (root / "urls").is_file()
    # known to be files now, but their text only in part: reading them is still a data gap
    assert _manifest(root, NAME_ONLY_MANIFEST) == ["cache/publicsuffix.org-tlds"]
    assert _manifest(root, UNMADE_MANIFEST) == []
    assert _manifest(root, PARTIAL_DATA_MANIFEST) == ["NEWS.rst", "cache/publicsuffix.org-tlds", "urls"]


def test_a_directory_listed_whole_that_the_patch_makes_is_no_longer_whole(tmp_path):
    """An answered listing can mark a name known only to exist complete while what it holds is
    never written there (it was a file): made a directory, what it holds is unknown again."""
    root = _ghost(tmp_path, exists={"changelog.d"}, files_exist={"changelog.d/1.md"},
                  complete_dirs={"changelog.d", "pkg"})
    assert (root / "changelog.d").is_file()
    apply_patch_edits(str(root), _new("changelog.d/2.md", "Fixed."))
    assert sorted(os.listdir(root / "changelog.d")) == ["2.md"]
    assert _manifest(root, COMPLETE_DIRS_MANIFEST) == ["pkg"]
    assert "changelog.d" not in _manifest(root, NAME_ONLY_MANIFEST)
    assert json.loads((root / KNOWN_SIDECAR).read_text()) == {}  # no file's lines moved


def test_the_directory_a_patch_made_lists_as_a_gap_and_its_new_file_reads_whole(tmp_path, py):
    root, site, log = _ghost(tmp_path), tmp_path / "site", tmp_path / "hits.log"
    apply_patch_edits(str(root), _new("cache/publicsuffix.org-tlds/list.json", "[]"))
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    (root / "t.py").write_text("import os\n"
                               "d = 'cache/publicsuffix.org-tlds'\n"
                               "assert os.listdir(d) == ['list.json']\n"
                               "assert open(d + '/list.json').read() == '[]\\n'\n")
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert log.read_text().splitlines() == ["dirgap cache/publicsuffix.org-tlds"]


def test_a_file_the_reconstruction_knows_in_the_way_fails_the_patch_with_its_path(tmp_path):
    root = _ghost(tmp_path, files_exist={"setup.cfg"})
    with pytest.raises(PatchFailed) as ex:
        apply_patch_edits(str(root), _new("pkg/mod.py/x.txt", "x"))
    assert ex.value.path == "pkg/mod.py/x.txt" and "pkg/mod.py is a file" in str(ex.value)
    with pytest.raises(PatchFailed) as ex:  # known to be a file, its text unknown
        apply_patch_edits(str(root), _new("setup.cfg/x.txt", "x"))
    assert ex.value.path == "setup.cfg/x.txt"
    # a directory where the patch edits a file
    with pytest.raises(PatchFailed) as ex:
        apply_patch_edits(str(root), _edit("pkg/mod.py", 2, "    return 1", "    return 3") + _new("pkg", "x"))
    assert ex.value.path == "pkg" and "IsADirectoryError" in str(ex.value)


def test_a_patch_that_failed_withholds_the_verdict_and_asks_for_nothing(tmp_path):
    assert "patchfail" in SIGNAL_CORE and set(SIGNAL_CORE) <= set(SIGNAL_MAIN) <= set(SIGNAL_ANY)
    line = "patchfail pkg/mod.py/x.txt: pkg/mod.py is a file"
    assert blocks_verdict({"patchfail": 1}, [line])
    assert requests_from_run([line], [], str(tmp_path)) == []


def test_run_tests_logs_why_the_patch_failed(tmp_path):
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")  # writes the ghost runtime
    env.py = sys.executable
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "test_x.py").write_text("def test_x():\n    pass\n")
    r = env.run_tests(str(tree), ["test_x.py"], {"test_x.py::test_x"}, timeout=120, patchfail="a/b: a is a file")
    assert r["status"] == {"test_x.py::test_x": "PASSED"}
    assert r["hits"] == {"patchfail": 1}
    assert r["hit_lines"] == r["hit_examples"] == ["patchfail a/b: a is a file"]
    assert "patchfail" not in env.run_tests(str(tree), ["test_x.py"], {"test_x.py::test_x"}, timeout=120)["hits"]


def test_the_audit_analysis_gives_no_verdict_on_a_run_whose_patch_failed():
    from analyze_dyn import grade

    req = ["t::a"]
    passed, failed = {"t::a": "PASSED"}, {"t::a": "FAILED"}
    task = {"REQ_F2P": req, "REQ_P2P": [], "discriminative": req,
            "real_gold": {"status": passed}, "real_base": {"status": failed},
            "candidates": [{"hash": "c", "real": True}], "real_runs": {"c": {"status": passed}}}
    runs = {"gold": {"status": passed, "verdict": True, "hits": {}},
            "base": {"status": failed, "verdict": False, "hits": {}},
            "c": {"status": failed, "verdict": False, "hits": {"patchfail": 1}}}
    c = grade(task, {"runs": runs})
    assert (c["abst_P"], c["abst_skip_P"], c["strict_FN"]) == (0, 1, 1)


def _ghostrepo(*args):
    p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=dict(os.environ, PYTHONPATH=ROOT),
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def test_grade_abstains_on_a_patch_it_cannot_apply_and_needs_nothing(tmp_path):
    world = tmp_path / "w.json"
    lines = {"pkg/__init__.py": {"1": ""}, "pkg/mod.py": {str(k): v for k, v in MOD.items()}}
    world.write_text(json.dumps({"lines": lines, "lengths": {"pkg/__init__.py": 1, "pkg/mod.py": 2},
                                 "exists": ["pkg/__init__.py", "pkg/mod.py", "cache/publicsuffix.org-tlds"]}))
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_mod.py").write_text("from pkg.mod import f\n\n\ndef test_f():\n    assert f() == 2\n")
    ghost = tmp_path / "ghost"
    rc, out, err = _ghostrepo("build", str(world), str(ghost), "--verifier-from", str(repo))
    assert rc == 0, err

    def grade(patch):
        pf = tmp_path / "p.diff"
        pf.write_text(patch)
        rc, out, err = _ghostrepo("grade", str(ghost), "--patch", str(pf), "--", "-q", "tests")
        return rc, json.loads(out) if out else err

    fix = _edit("pkg/mod.py", 2, "    return 1", "    return 2")
    rc, g = grade(_new("cache/publicsuffix.org-tlds/list.json", "[]") + fix)
    assert (rc, g["verdict"]) == (0, "pass"), g  # it used to crash (exit 1: read as "fail")
    rc, g = grade(_new("pkg/mod.py/x.txt", "x") + fix)
    assert (rc, g["verdict"], g["needs"], g["requests"]) == (3, "abstain", [], [])
    assert g["hits"] == {"patchfail": 1} and g["hit_examples"] == ["patchfail pkg/mod.py/x.txt: pkg/mod.py is a file"]


@pytest.mark.skipif(not (shutil.which("git") and shutil.which("patch")), reason="needs git and GNU patch")
def test_a_file_the_patch_creates_is_taken_only_where_the_real_checkout_takes_it(tmp_path):
    """sensorhub-4 and nmrglue-216: six candidates add the egg-info files the install had already
    written. The real checkout refuses them (git apply any file there, patch any but an empty one),
    so they were left out; every reconstruction, which holds those files, took them."""
    from dyn_run import git_apply

    patch = _new("pkg.egg-info/PKG-INFO", "Name: pkg")
    for i, there in enumerate(["Name: other\n", "Name: pkg\n", ""]):
        real = tmp_path / f"real{i}"
        subprocess.run(["git", "init", "-q", str(real)], check=True)
        root = _ghost(tmp_path / f"r{i}")
        for tree in (real, root):  # the install writes it; the build copies it
            (tree / "pkg.egg-info").mkdir()
            (tree / "pkg.egg-info" / "PKG-INFO").write_text(there)
        try:
            apply_patch_edits(str(root), patch)
            taken = True
        except PatchFailed as ex:
            assert ex.path == "pkg.egg-info/PKG-INFO" and "not empty" in str(ex)
            taken = False
        assert taken == git_apply(str(real), patch) == (there == ""), there


def test_a_file_known_only_to_exist_is_replaced_by_the_one_the_patch_creates(tmp_path):
    """Written empty, or as a stub, it is not a file the real checkout has with some text (one an
    agent made, say): what the patch creates is all of it."""
    root = _ghost(tmp_path, exists={"pkg/other.py"})
    assert (root / "pkg" / "other.py").read_text() == STUB_SRC
    apply_patch_edits(str(root), _new("NEWS.rst", "News.") + _new("pkg/other.py", "X = 1"))
    assert (root / "NEWS.rst").read_text() == "News.\n"
    assert (root / "pkg" / "other.py").read_text() == "X = 1\n"
    assert _manifest(root, NAME_ONLY_MANIFEST) == ["cache/publicsuffix.org-tlds"]
    assert _manifest(root, PARTIAL_DATA_MANIFEST) == ["cache/publicsuffix.org-tlds"]  # neither is in part


def test_a_file_the_patch_creates_over_a_module_a_trace_showed_or_a_link_fails_the_patch(tmp_path):
    root = _ghost(tmp_path)
    with pytest.raises(PatchFailed) as ex:
        apply_patch_edits(str(root), _new("pkg/mod.py", "x = 1"))
    assert ex.value.path == "pkg/mod.py" and "not empty" in str(ex.value)
    assert (root / "pkg" / "mod.py").read_text() == "def f():\n    return 1\n"
    os.symlink("NEWS.rst", root / "NEWS.txt")  # patch refuses what is not a regular file
    with pytest.raises(PatchFailed) as ex:
        apply_patch_edits(str(root), _new("NEWS.txt", "x"))
    assert ex.value.path == "NEWS.txt" and "link" in str(ex.value)
    # a binary part with data is not applied here (git apply writes its bytes: test_fix4_prefreeze.py);
    # GNU patch takes one with none over any file, leaving a file that is there as it is
    (root / "logo.png").write_bytes(b"\x89PNG")
    with pytest.raises(PatchFailed):
        apply_patch_edits(str(root), "diff --git a/logo.png b/logo.png\nnew file mode 100644\n"
                                     "index 0000000..1111111\nGIT binary patch\nliteral 0\nHcmV?d00001\n\n")
    apply_patch_edits(str(root), "diff --git a/logo.png b/logo.png\nnew file mode 100644\n"
                                 "index 0000000..1111111\nBinary files /dev/null and b/logo.png differ\n")
    assert (root / "logo.png").read_bytes() == b"\x89PNG" and "logo.png" not in _manifest(root, PARTIAL_DATA_MANIFEST)


def test_a_module_the_patch_puts_where_entries_are_unknown_lists_its_package(tmp_path, py):
    """A directory known only to exist that the patch writes a module in may be a package whose
    __init__.py the reconstruction never saw. Listed, it imports as the namespace stand-in, which
    logs the names it lacks; unlisted, a name of that __init__.py was missing with nothing logged
    but ``nomodule`` (the any tier)."""
    root, site, log = tmp_path / "ghost", tmp_path / "site", tmp_path / "hits.log"
    lines = {"pkg/__init__.py": {1: ""}, "pkg/mod.py": {1: "x = 1"}}
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/mod.py": 1},
                         set(lines) | {"pkg/plugins", "docs"}).write(str(root))
    write_unknown_inits(str(root))
    assert _manifest(root, UNKNOWN_INIT_MANIFEST) == []
    apply_patch_edits(str(root), _new("pkg/plugins/new.py", "Y = 2") + _new("docs/tests/test_x.py", "Z = 3"))
    # docs, a directory the patch writes in whose entries are unknown, is listed as an unmade
    # directory is, whatever the patch put there (a test module); tests are copied whole
    assert _manifest(root, UNKNOWN_INIT_MANIFEST) == ["docs", "pkg/plugins"]
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    (root / "t.py").write_text("from pkg.plugins.new import Y\n"
                               "try:\n    from pkg.plugins import X\nexcept ImportError:\n    pass\n")
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert "undef pkg/plugins/__init__.py.X" in log.read_text().splitlines()


def test_the_validated_pipeline_keeps_no_test_from_a_gold_patch_the_reconstruction_could_not_take():
    from analyze_dyn import grade

    req = ["t::a"]
    passed, failed = {"t::a": "PASSED"}, {"t::a": "FAILED"}
    task = {"REQ_F2P": req, "REQ_P2P": [], "discriminative": req,
            "real_gold": {"status": passed}, "real_base": {"status": failed},
            "candidates": [{"hash": "c", "real": False}], "real_runs": {"c": {"status": failed}}}
    for hits, kept in (({}, 1), ({"patchfail": 1}, 0)):
        runs = {"gold": {"status": passed, "verdict": True, "hits": hits},
                "base": {"status": failed, "verdict": False, "hits": {}},
                "c": {"status": passed, "verdict": True, "hits": {}}}
        c = grade(task, {"runs": runs})
        # kept, the environment accepts the wrong candidate; discarded, it grades nothing
        assert (c["valid_validated"], c["kept_tests"], c["val_N"], c["val_FP"]) == (kept,) * 4


def test_the_held_out_report_counts_the_candidates_the_real_checkout_could_not_take(tmp_path):
    import heldout_report

    (tmp_path / "a.json").write_text(json.dumps({
        "instance_id": "a", "repo": "o/a", "stage": "done", "regimes": {},
        "candidates": [{"hash": "c", "real": True, "nebius": True}], "not_applied": [{"hash": "d"}]}))
    assert heldout_report.report(str(tmp_path))["tasks"]["candidates_not_applied"] == 1


def test_git_apply_says_so_when_gnu_patch_is_missing(tmp_path, monkeypatch):
    import dyn_run

    monkeypatch.setattr(dyn_run.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="GNU patch"):  # git apply refuses an edit to a missing file
        dyn_run.git_apply(str(tmp_path), _edit("missing.py", 1, "a", "b"))
