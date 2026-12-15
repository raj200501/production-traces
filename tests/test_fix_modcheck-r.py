"""The module check without the real repository (runner.RepoTops), after its review: a module
below a namespace package the environment shares, a submodule of a standard-library module, import
roots the reconstruction knows whole, and an interpreter whose listing is noisy or fails."""

import json
import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import COMPLETE_DIRS_MANIFEST
from ghostrepo.runner import RepoTops, importable_tops, missing_names, module_tops, unresolved

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATTY_PTH = "import sys; print('a .pth line that prints at startup')\n"


def _tree(root, files):
    for p, text in files.items():
        f = root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return str(root)


@pytest.fixture(scope="module")
def kinds(tmp_path_factory):
    """What an environment made with the running interpreter imports, with: a portion of a
    namespace package (acme.gadgets), an old-style namespace package (oldns, with oldns.inner), a
    plain module, and a .pth file that prints at startup and makes modules with no spec."""
    d = tmp_path_factory.mktemp("env")
    try:
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(d / "venv")], check=True,
                       capture_output=True)
    except subprocess.CalledProcessError:
        pytest.skip("no venv module")
    _tree(next((d / "venv" / "lib").glob("python*/site-packages")), {
        "acme/gadgets/__init__.py": "",
        "oldns/__init__.py": "__path__ = __import__('pkgutil').extend_path(__path__, __name__)\n",
        "oldns/inner/__init__.py": "",
        "instmod.py": "",
        "chatty.pth": CHATTY_PTH + "import sys; m = sys.modules['ghostpthns'] = type(sys)('ghostpthns'); "
                                   "m.__path__ = []; sys.modules['ghostpthmod'] = type(sys)('ghostpthmod')\n"})
    return importable_tops(str(d / "venv" / "bin" / "python"))


def test_the_listing_tells_namespace_packages_apart_whatever_startup_prints(kinds):
    names = ("acme", "acme.gadgets", "oldns", "oldns.inner", "instmod", "ghostpthns", "ghostpthmod",
             "calendar", "sys", "json")
    assert {n: kinds.get(n) for n in names} == {
        "acme": "namespace", "acme.gadgets": "package", "oldns": "namespace", "oldns.inner": "package",
        "instmod": "module", "ghostpthns": "namespace", "ghostpthmod": "module",
        "calendar": "stdlib", "sys": "stdlib", "json": "package"}


def test_a_module_below_a_shared_namespace_package_is_the_repositorys_unless_a_portion_has_it(kinds, tmp_path):
    tree = _tree(tmp_path / "tree", {"repopkg/__init__.py": "", "tests/test_x.py": ""})
    out = ("E   ModuleNotFoundError: No module named 'acme.widgets'\n"  # the repository's portion of acme
           "E   ModuleNotFoundError: No module named 'acme.gadgets.nothere'\n"  # below an installed portion
           "E   ModuleNotFoundError: No module named 'oldns.widgets'\n"
           "E   ModuleNotFoundError: No module named 'oldns.inner.nothere'\n"
           "E   ModuleNotFoundError: No module named 'ghostpthns.widgets'\n")
    assert unresolved(tree, missing_names(out), RepoTops(kinds, tree)) == [
        "nomod:acme.widgets", "nomod:ghostpthns.widgets", "nomod:oldns.widgets"]


def test_a_submodule_of_a_standard_library_module_can_only_be_the_repositorys(kinds, tmp_path):
    # a package of the repository named like a module of the standard library shadows it
    tree = _tree(tmp_path / "tree", {"tests/test_x.py": ""})
    out = ("E   ModuleNotFoundError: No module named 'calendar.events'; 'calendar' is not a package\n"
           "E   ModuleNotFoundError: No module named 'json.nothere'\n")
    assert unresolved(tree, missing_names(out), RepoTops(kinds, tree)) == ["nomod:calendar.events"]


@pytest.mark.skipif("tomllib" not in getattr(sys, "stdlib_module_names", ()), reason="needs Python 3.11+")
def test_the_graders_standard_library_counts_for_an_older_environment(tmp_path):
    tree = _tree(tmp_path / "tree", {"tests/test_x.py": ""})
    older = {"os": "stdlib", "json": "package"}  # an environment that predates tomllib
    assert "tomllib" not in RepoTops(older, tree) and "ujson" in RepoTops(older, tree)
    # an environment that could not be listed: every module counts as the repository's
    assert "tomllib" in RepoTops(None, tree) and "json.nothere" in RepoTops(None, tree)


def test_a_module_no_import_root_known_whole_holds_is_not_the_repositorys(tmp_path):
    # the environment provides nothing here: what the reconstruction knows whole decides
    cases = [  # files, directories known whole, extra import roots, a module they show, is ujson theirs
        ({"mypkg/__init__.py": ""}, [], [], "mypkg.sub", True),
        ({"mypkg/__init__.py": ""}, ["."], [], "mypkg.sub", False),
        ({"src/other/__init__.py": ""}, ["."], [], "other.sub", True),  # src/ may hold it
        ({"src/other/__init__.py": ""}, [".", "src"], [], "other.sub", False),
        ({"lib/pkg/__init__.py": ""}, ["."], ["lib"], "pkg.sub", True),
        ({"lib/pkg/__init__.py": ""}, [".", "lib"], ["lib"], "pkg.sub", False),
        ({"lib/x.txt": ""}, [".", "lib"], ["lib/py"], "lib.sub", False),  # lib/ is whole and holds no py/
        ({"lib/x.txt": ""}, ["."], ["lib/py"], "lib.sub", True),
    ]
    for i, (files, whole, roots, shown, theirs) in enumerate(cases):
        manifest = "".join(d + "\n" for d in whole)
        tree = _tree(tmp_path / str(i), dict(files, **{"tests/test_x.py": "", COMPLETE_DIRS_MANIFEST: manifest}))
        tops = RepoTops({}, tree, roots=roots)
        assert ("ujson" in tops, shown in tops, "tests.helpers" in tops) == (theirs, True, True), cases[i]
    assert module_tops(["lib/py/pkg/a.py", "src/mod.py", "setup.py"], ["lib/py"]) == {"lib", "pkg", "src", "mod",
                                                                                      "setup"}


def _build_and_grade(tmp_path, repo_files, world, pythons=(sys.executable,)):
    """``ghostrepo build`` of ``world`` with the tests of ``repo_files``, then ``grade`` with each
    of ``pythons``: [(exit code, verdict JSON, stderr)]."""
    repo = _tree(tmp_path / "repo", repo_files)
    (tmp_path / "world.json").write_text(json.dumps(world))
    env = dict(os.environ, PYTHONPATH=ROOT)
    ghost = str(tmp_path / "ghost")
    subprocess.run([sys.executable, "-m", "ghostrepo", "build", str(tmp_path / "world.json"), ghost,
                    "--verifier-from", repo], env=env, check=True, capture_output=True)
    out = []
    for py in pythons:
        p = subprocess.run([sys.executable, "-m", "ghostrepo", "grade", ghost, "--python", py, "--", "-q", "tests"],
                           env=env, capture_output=True, text=True)
        out.append((p.returncode, json.loads(p.stdout), p.stderr))
    return out


@pytest.mark.parametrize("test, real", [
    ("import pytest\n\n\ndef test_display():\n    pytest.importorskip('ghostmc_nowhere')\n", "pass"),
    ("import ghostmc_nowhere\n\n\ndef test_it():\n    assert ghostmc_nowhere\n", "fail"),
    # a module of the repository's own package, which the reconstruction lacks: no verdict either way
    ("from mypkg.extra import X\n\n\ndef test_x():\n    assert X == 1\n", None),
], ids=["optional_dependency", "installed_nowhere", "repository_module"])
def test_grade_decides_a_module_installed_nowhere_when_the_root_is_known_whole(tmp_path, test, real):
    """The review's cases: an optional dependency that is not installed, and a module installed
    nowhere. A world that knows the root whole (a footprint's: the run listed it) shows that the
    repository has no such module; a world that does not still gets no verdict."""
    files = {"mypkg/__init__.py": "def add(a, b):\n    return a + b\n", "mypkg/extra.py": "X = 1\n",
             "tests/test_add.py": "from mypkg import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
             "tests/test_new.py": test}
    world = {"lines": {"mypkg/__init__.py": {"1": "def add(a, b):", "2": "    return a + b"}},
             "lengths": {"mypkg/__init__.py": 2}, "exists": ["mypkg/__init__.py"]}
    [(_, g, _)] = _build_and_grade(tmp_path / "whole", files, dict(world, complete_dirs=["."],
                                                                   dirs_exist=["mypkg", "tests"]))
    assert g["verdict"] == (real or "abstain"), g
    if real:
        [(_, g, _)] = _build_and_grade(tmp_path / "part", files, world)
        assert (g["verdict"], g["needs"]) == ("abstain", ["module ghostmc_nowhere"]), g


@pytest.mark.skipif(not os.path.exists("/bin/sh"), reason="needs /bin/sh")
def test_grade_decides_through_a_chatty_interpreter_and_abstains_when_it_cannot_list(tmp_path):
    """An interpreter that prints at startup (a .pth line), and one that cannot list what it
    imports: grade still gives a verdict, where it used to crash (exit 1, which reads as "fail")."""
    d = tmp_path / "env"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(d)], check=True,
                   capture_output=True)
    chatty = str(d / "bin" / "python")
    if subprocess.run([chatty, "-c", "import pytest"], capture_output=True).returncode != 0:
        pytest.skip("no pytest in the environment")
    (next(d.glob("lib/python*/site-packages")) / "chatty.pth").write_text(CHATTY_PTH)
    broken = tmp_path / "broken_python"  # runs pytest, but not the listing (python -c ...)
    broken.write_text('#!/bin/sh\ncase "$1" in -c) echo "no listing" >&2; exit 1;; esac\n'
                      f'exec "{sys.executable}" "$@"\n')
    broken.chmod(0o755)
    # the real repository fails this test too: json is the standard library's
    files = {"tests/test_json.py": "def test_json():\n    import json.nothere  # noqa: F401\n"}
    (rc1, g1, _), (rc2, g2, err2) = _build_and_grade(tmp_path, files, {"lines": {}, "lengths": {}, "exists": []},
                                                     (chatty, str(broken)))
    assert (rc1, g1["verdict"], g1["hits"]) == (1, "fail", {}), g1
    assert (rc2, g2["verdict"], g2["needs"]) == (3, "abstain", ["module json.nothere"]), g2
    assert "could not list its importable modules" in err2
