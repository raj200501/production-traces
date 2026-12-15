"""What the install writes into the checkout (egg-info, a ``_version.py`` that setuptools_scm writes,
compiled extensions) is given whole in every regime: ``dyn_run``'s build copies it from the real
tree. It then wrote the reconstruction over it wherever a regime's world named such a path: a trace
had seen its own install's outputs, so ``_version.py`` became a stub that raises on import and the
egg-info files empty or the trace's own text, which importlib.metadata reads with nothing logged
(41 of the 102 graded development tasks, mostly in the stitched regimes)."""

import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from dyn_run import install_outputs, regime_ghost  # noqa: E402
from ghostrepo.ghost import SITECUSTOMIZE, write_unknown_inits  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402

# the task environments run Python 3.9: the hooks must work there as well as here
_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

TRACKED = {"setup.py": "", "acme/__init__.py": "from ._version import version as __version__\n",
           "tests/test_acme.py": "", "docs/Übersicht.md": "# Übersicht\n"}
EXT = "build/lib.linux-x86_64-cpython-39"
OUTPUTS = {"acme.egg-info/PKG-INFO": "Metadata-Version: 2.1\nName: acme\nVersion: 0.0.0\n",
           "acme.egg-info/SOURCES.txt": "setup.py\nacme/__init__.py\n",
           "acme.egg-info/top_level.txt": "acme\n",
           "acme/_version.py": "version = '0.0.0'\n",
           f"{EXT}/acme_ext/mod.py": "X = 1\n"}
OUTPUT_DIRS = {"acme.egg-info", "build", EXT, f"{EXT}/acme_ext", "build/temp"}
# what a trace saw of its own install: its version, and names the real install did not write
WORLD = {"lines": {"acme.egg-info/PKG-INFO": {1: "Metadata-Version: 2.1", 2: "Name: acme", 3: "Version: 1.4.2"},
                   "acme/__init__.py": {1: "from ._version import version as __version__"}},
         "lengths": {"acme.egg-info/PKG-INFO": 3, "acme/__init__.py": 1},
         "exists": {"setup.py", "acme/_version.py", "acme.egg-info", "acme.egg-info/SOURCES.txt",
                    "acme.egg-info/requires.txt", "acme.egg-info/SOURCES.txt/x.txt", "build", EXT,
                    "build/temp/x.o", "build/bdist", f"{EXT}/acme_ext/mod.py"}}


def checkout_and_install(tmp_path) -> tuple[TaskEnv, list[str]]:
    """A checkout made as the audit makes one, then what an install writes into it."""
    repo = tmp_path / "repo"
    for p, text in TRACKED.items():
        (repo / p).parent.mkdir(parents=True, exist_ok=True)
        (repo / p).write_text(text)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "base"], check=True)
    env = TaskEnv(str(tmp_path / "work"), str(repo / ".git"), "HEAD")
    manifest = env.checkout()
    tree = env.tree
    for p, text in OUTPUTS.items():
        os.makedirs(os.path.dirname(os.path.join(tree, p)), exist_ok=True)
        with open(os.path.join(tree, p), "w") as fh:
            fh.write(text)
    os.makedirs(os.path.join(tree, "build", "temp"))
    os.makedirs(os.path.join(tree, "acme", "__pycache__"))  # the install imported the package
    with open(os.path.join(tree, "acme", "__pycache__", "__init__.cpython-39.pyc"), "wb") as fh:
        fh.write(b"\x61\x0d\x0d\x0a")
    return env, manifest


def build(real: str, dst: str, world: dict, outputs, output_dirs, given: bool = True) -> None:
    """A regime's build in dyn_run's order (its verifier and binary files left out): the install's
    outputs, then the reconstruction, then the package directories whose __init__.py is unknown.
    ``given=False``: the build before the fix, which told the reconstruction nothing of them."""
    for d in output_dirs:
        os.makedirs(os.path.join(dst, d), exist_ok=True)
    for p in outputs:
        os.makedirs(os.path.dirname(os.path.join(dst, p)), exist_ok=True)
        shutil.copy2(os.path.join(real, p), os.path.join(dst, p), follow_symlinks=False)
    g = regime_ghost(world, set(), set(), outputs if given else (), output_dirs if given else ())
    g.write(dst)
    write_unknown_inits(dst, output_dirs if given else ())


def test_install_outputs_are_the_untracked_files_and_the_directories_only_they_populate(tmp_path):
    """Not the install's bytecode, and not a tracked file whose name git would quote (mkdocs'
    ``docs/Übersicht.md`` came out as an install output)."""
    env, manifest = checkout_and_install(tmp_path)
    assert sorted(manifest) == sorted(TRACKED)
    files, dirs = install_outputs(env.tree, manifest)
    assert sorted(files) == sorted(OUTPUTS)
    assert set(dirs) == OUTPUT_DIRS
    os.symlink("acme_ext", os.path.join(env.tree, EXT, "link"))  # a link to a directory is a file here
    assert f"{EXT}/link" in install_outputs(env.tree, manifest)[0]


def test_no_regime_writes_over_or_lists_an_install_output(tmp_path):
    env, manifest = checkout_and_install(tmp_path)
    files, dirs = install_outputs(env.tree, manifest)
    dst = str(tmp_path / "regime")
    build(env.tree, dst, WORLD, files, dirs)
    for p in files:
        with open(os.path.join(env.tree, p), "rb") as a, open(os.path.join(dst, p), "rb") as b:
            assert a.read() == b.read(), p
    assert os.listdir(os.path.join(dst, "build", "temp")) == []
    assert sorted(os.listdir(os.path.join(dst, "acme.egg-info"))) == ["PKG-INFO", "SOURCES.txt", "top_level.txt"]
    assert sorted(os.listdir(os.path.join(dst, "build"))) == ["lib.linux-x86_64-cpython-39", "temp"]

    def theirs(p: str) -> bool:  # an output, a path through one or in one of their directories
        parts = p.split("/")
        return any("/".join(parts[:i]) in set(files) | set(dirs) for i in range(1, len(parts) + 1))

    named = {}
    for m in (".ghost_partial", ".ghost_partial_data", ".ghost_name_only", ".ghost_unmade", ".ghost_nsdirs",
              ".ghost_known.json", ".ghost_facts.json"):
        if os.path.exists(os.path.join(dst, m)):
            with open(os.path.join(dst, m)) as fh:
                text = fh.read()
            named[m] = [p for p in files + dirs if p in text]
    assert named == {m: [] for m in named} and ".ghost_unmade" in named and ".ghost_nsdirs" in named
    with open(os.path.join(dst, ".ghost_complete_dirs")) as fh:
        assert set(dirs) <= set(fh.read().split())
    # the reconstruction's own files stay: the setup.py stub, the __init__.py the trace showed
    assert os.path.exists(os.path.join(dst, "setup.py")) and not theirs("setup.py")
    with open(os.path.join(dst, "acme", "__init__.py")) as fh:
        assert fh.read() == TRACKED["acme/__init__.py"]


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def test_the_real_install_outputs_are_what_a_run_reads(tmp_path, py):
    """Before the fix the version file was a stub (a main-tier signal: coverage lost for nothing)
    and importlib.metadata read the trace's own version, with nothing logged (egg-info is whole to
    the hooks): a silent difference. A listing of the install's directory was a dir gap."""
    env, manifest = checkout_and_install(tmp_path)
    files, dirs = install_outputs(env.tree, manifest)
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    script = ("import os\n"
              "from importlib.metadata import version\n"
              "print(version('acme'), sorted(os.listdir('build')))\n"
              "try:\n"
              "    import acme\n"
              "    print(acme.__version__)\n"
              "except BaseException as ex:\n"
              "    print(type(ex).__name__)\n")
    out, logged = {}, {}
    for label, given in (("fixed", True), ("before", False)):
        dst = tmp_path / label
        build(env.tree, str(dst), WORLD, files, dirs, given)
        (dst / "t.py").write_text(script)
        log = tmp_path / (label + ".log")
        envv = dict(os.environ, PYTHONPATH=os.pathsep.join([str(site), str(dst)]), GHOST_ROOT=str(dst),
                    GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([py, "t.py"], cwd=dst, env=envv, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        out[label] = p.stdout.splitlines()
        logged[label] = sorted({h.split(" ")[0] for h in (log.read_text().splitlines() if log.exists() else [])})
    assert out["fixed"] == ["0.0.0 ['lib.linux-x86_64-cpython-39', 'temp']", "0.0.0"]
    assert logged["fixed"] == []
    assert out["before"][0].startswith("1.4.2 ") and out["before"][1] == "ImportError"
    assert "stub" in logged["before"] and "dirgap" in logged["before"]
