"""The module check after a run, without the real repository: a module counts as the repository's
unless the environment imports it without the reconstruction (runner.RepoTops)."""

import json
import os
import subprocess
import sys

import pytest

from ghostrepo.runner import RepoTops, importable_tops, missing_names, module_tops, unresolved

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def env_python(tmp_path_factory):
    """An environment made with the running interpreter, with a regular package, a namespace
    directory, a plain module and a .pth path installed."""
    d = tmp_path_factory.mktemp("env")
    try:
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(d / "venv")], check=True,
                       capture_output=True)
    except subprocess.CalledProcessError:
        pytest.skip("no venv module")
    site = next((d / "venv" / "lib").glob("python*/site-packages"))
    (site / "instpkg").mkdir()
    (site / "instpkg" / "__init__.py").write_text("")
    (site / "nsonly").mkdir()  # no __init__.py: imports as a namespace package
    (site / "nsonly" / "part.py").write_text("")
    (site / "instmod.py").write_text("")
    (d / "extra" / "pthpkg").mkdir(parents=True)
    (d / "extra" / "pthpkg" / "__init__.py").write_text("")
    (site / "extra.pth").write_text(str(d / "extra") + "\n")
    return str(d / "venv" / "bin" / "python")


def _tree(root, files):
    for p in files:
        f = root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
    return str(root)


def test_the_environment_imports_what_is_installed_and_the_standard_library_not_the_tree(
        env_python, tmp_path, monkeypatch):
    tree = _tree(tmp_path / "tree", ["repopkg/__init__.py"])
    # a run's own setting: the tree is the working directory and on PYTHONPATH; the probe has neither
    monkeypatch.chdir(tree)
    monkeypatch.setenv("PYTHONPATH", tree)
    names = importable_tops(env_python)
    assert {"instpkg", "nsonly", "instmod", "pthpkg"} <= names.keys()
    assert {"os", "sys", "json", "xml", "collections"} <= names.keys()
    assert "repopkg" not in names


def test_a_missing_module_is_the_repositorys_unless_installed_or_standard(env_python, tmp_path):
    tree = _tree(tmp_path / "tree", ["repopkg/__init__.py", "tests/test_x.py"])
    out = ("E   ModuleNotFoundError: No module named 'instpkg.extra'\n"  # an installed package
           "E   ModuleNotFoundError: No module named 'xml.nothere'\n"  # the standard library
           "E   ModuleNotFoundError: No module named 'gonepkg'\n"  # a package the reconstruction lacks entirely
           "E   ModuleNotFoundError: No module named 'repopkg.sub'\n"
           "E   AttributeError: module 'os' has no attribute 'nothere'\n"
           "E   AttributeError: module 'instpkg' has no attribute 'nothere'\n"
           "E   AttributeError: module 'repopkg' has no attribute 'nothere'\n")
    tops = RepoTops(importable_tops(env_python), tree)
    assert unresolved(tree, missing_names(out), tops) == ["nomod:gonepkg", "nomod:repopkg.sub",
                                                          "mod:repopkg:nothere"]


def test_a_src_layout_and_what_the_trace_showed_count_even_when_installed(env_python, tmp_path):
    # the project is also installed (instpkg, instmod): what the reconstruction has under src/, and
    # what the trace showed, are still the repository's
    tree = _tree(tmp_path / "tree", ["src/instpkg/__init__.py", "src/instpkg/here.py", "tests/test_x.py"])
    importable = importable_tops(env_python)
    out = ("E   ModuleNotFoundError: No module named 'instpkg.gone'\n"
           "E   ModuleNotFoundError: No module named 'instpkg.here'\n"
           "E   ModuleNotFoundError: No module named 'instmod.sub'\n")
    names = missing_names(out)
    assert unresolved(tree, names, RepoTops(importable, tree)) == ["nomod:instpkg.gone"]
    shown = module_tops(["src/instmod.py", "CHANGELOG.md", "../elsewhere.py", "/abs/path.py"])
    assert shown == {"src", "instmod"}
    assert unresolved(tree, names, RepoTops(importable, tree, shown)) == ["nomod:instmod.sub", "nomod:instpkg.gone"]


@pytest.mark.skipif(subprocess.run([sys.executable, "-c", "import pytest"]).returncode != 0, reason="no pytest")
def test_grade_abstains_when_a_src_package_the_trace_never_showed_is_missing(tmp_path):
    """streamlink's shape: the trace saw only src/<cli package>, whose code imports the main
    package under src/. The reconstruction lacks that package entirely; the import fails at
    collection with nothing logged at run time, so only the module check after the run can tell
    that the failure is the reconstruction's and not the patch's."""
    repo = tmp_path / "repo"
    (repo / "src" / "ghostmc_core").mkdir(parents=True)
    (repo / "src" / "ghostmc_cli").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "ghostmc_core" / "__init__.py").write_text("def title():\n    return 'x'\n")
    (repo / "src" / "ghostmc_cli" / "__init__.py").write_text("")
    main = ["from ghostmc_core import title", "", "", "def run():", "    return title()"]
    (repo / "src" / "ghostmc_cli" / "main.py").write_text("\n".join(main) + "\n")
    (repo / "tests" / "test_main.py").write_text(
        "from ghostmc_cli.main import run\n\n\ndef test_run():\n    assert run() == 'x'\n")
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"lines": {"src/ghostmc_cli/main.py": {str(i + 1): t for i, t in enumerate(main)}},
                                 "lengths": {"src/ghostmc_cli/main.py": len(main)},
                                 "exists": ["src/ghostmc_cli/main.py"]}))
    env = dict(os.environ, PYTHONPATH=ROOT)
    ghost = tmp_path / "ghost"
    subprocess.run([sys.executable, "-m", "ghostrepo", "build", str(world), str(ghost), "--verifier-from", str(repo)],
                   env=env, check=True, capture_output=True)
    p = subprocess.run([sys.executable, "-m", "ghostrepo", "grade", str(ghost), "--", "-q", "tests"],
                       env=env, capture_output=True, text=True)
    g = json.loads(p.stdout)
    # the real repository passes this test: a "fail" here would be a silent false reject (importing
    # ghostmc_cli, whose __init__.py the trace never showed, is logged too)
    assert (p.returncode, g["verdict"], g["hits"]) == (3, "abstain", {"nsinit": 1, "undef_out": 1}), p.stdout
    assert g["needs"] == ["init src/ghostmc_cli", "module ghostmc_core"]


def test_grade_counts_a_package_the_trace_listed_even_when_another_copy_is_installed(tmp_path):
    """The trace's ``ls src`` showed the package, which the reconstruction does not create (a name
    with no extension), and the environment holds another copy of it (an older release, say). The
    run imports that copy and misses a module; ``build`` recorded what the world showed, so
    ``grade`` still counts the package as the repository's."""
    d = tmp_path / "env"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(d)], check=True,
                   capture_output=True)
    py = str(d / "bin" / "python")
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode != 0:
        pytest.skip("no pytest in the environment")
    (next(d.glob("lib/python*/site-packages")) / "ghostmc_inst").mkdir()
    (next(d.glob("lib/python*/site-packages")) / "ghostmc_inst" / "__init__.py").write_text("")
    repo = tmp_path / "repo"
    (repo / "src" / "ghostmc_inst").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "src" / "ghostmc_inst" / "__init__.py").write_text("")
    (repo / "src" / "ghostmc_inst" / "core.py").write_text("X = 1\n")
    (repo / "tests" / "test_core.py").write_text(
        "from ghostmc_inst.core import X\n\n\ndef test_x():\n    assert X == 1\n")
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"lines": {}, "lengths": {}, "exists": ["src/ghostmc_inst"]}))
    env = dict(os.environ, PYTHONPATH=ROOT)
    ghost = tmp_path / "ghost"
    subprocess.run([sys.executable, "-m", "ghostrepo", "build", str(world), str(ghost), "--verifier-from", str(repo)],
                   env=env, check=True, capture_output=True)
    assert not (ghost / "src" / "ghostmc_inst").exists()
    p = subprocess.run([sys.executable, "-m", "ghostrepo", "grade", str(ghost), "--python", py, "--", "-q", "tests"],
                       env=env, capture_output=True, text=True)
    g = json.loads(p.stdout)
    assert (g["verdict"], g["hit_examples"]) == ("abstain", ["undef_out nomod:ghostmc_inst.core"]), p.stdout
