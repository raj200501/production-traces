"""A candidate patch that a reconstruction could not take was graded anyway. ``dyn_run`` caught the
error, recorded ``applied=False``, which nothing read, and ran the tests on the part applied before
it: 13 audit runs. In 12 (tldextract-258) the patch added files under a directory the agent had
made, which the builder wrote as an empty file (a name with a dot known only to exist), so making
the directory failed and the rest of the patch was skipped; in one (ipopo-120) the reconstruction
had a directory where the patch edits a file. Such a name now becomes the directory the patch
needs; a patch that still cannot be applied logs ``patchfail``, a core signal, and asks for
nothing."""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ghostrepo.ask import blocks_verdict, requests_from_run  # noqa: E402
from ghostrepo.ghost import (COMPLETE_DIRS_MANIFEST, KNOWN_SIDECAR, NAME_ONLY_MANIFEST,  # noqa: E402
                             PARTIAL_DATA_MANIFEST, SITECUSTOMIZE, UNMADE_MANIFEST, GhostRepo, PatchFailed,
                             apply_patch_edits)
from ghostrepo.runner import SIGNAL_ANY, SIGNAL_CORE, SIGNAL_MAIN, TaskEnv  # noqa: E402

# the task environments run Python 3.9: the hooks must work there as well as here
_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

MOD = {1: "def f():", 2: "    return 1"}


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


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
    # each manifest drops the paths that became directories, and only those
    assert _manifest(root, NAME_ONLY_MANIFEST) == ["NEWS.rst"]
    assert _manifest(root, UNMADE_MANIFEST) == []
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
