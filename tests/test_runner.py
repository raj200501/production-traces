"""The test-run harness must never let a reconstruction reach the real checkout."""

import json
import os
import subprocess
import sys

from ghostrepo.ghost import SITECUSTOMIZE
from ghostrepo.runner import SITE_EXTRA, TaskEnv


def _fake_env(tmp_path):
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    sp = tmp_path / "work" / "venv" / "lib" / "python3.9" / "site-packages"
    sp.mkdir(parents=True)
    real = tmp_path / "work" / "real_base"
    (real / "lib" / "pkg").mkdir(parents=True)
    (real / "solo.py").write_text("")
    # a setuptools editable finder mapping a package that lives under lib/, and a top-level module
    (sp / "__editable___pkg_1_0_finder.py").write_text(
        "MAPPING = {'pkg': '%s', 'solo': '%s'}\nNAMESPACES = {}\n" % (real / "lib" / "pkg", real / "solo.py"))
    (sp / "__editable__.pkg-1.0.pth").write_text("import __editable___pkg_1_0_finder; __editable___pkg_1_0_finder.install()\n")
    # a path-style editable install (flit, pdm, poetry) and an unrelated .pth that must survive
    (sp / "other.pth").write_text("%s\n" % (real / "src"))
    (sp / "keep.pth").write_text("import os\n")
    (sp / "pkg-1.0.dist-info").mkdir()
    return env, sp


def test_scrub_editable_keeps_metadata_and_layout(tmp_path):
    env, sp = _fake_env(tmp_path)
    removed = env.scrub_editable()
    left = sorted(os.listdir(sp))
    assert "__editable___pkg_1_0_finder.py" not in left and "__editable__.pkg-1.0.pth" not in left
    assert "other.pth" not in left  # its only line pointed into the checkout
    assert (sp / "keep.pth").read_text() == "import os\n"
    assert "pkg-1.0.dist-info" in left  # importlib.metadata still finds the project
    assert env.import_roots == ["lib", "src"]
    assert removed
    # persisted for later processes that do not reinstall
    env2 = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert env2.import_roots == ["lib", "src"]


def test_leak_detector_logs_real_checkout_use(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE + SITE_EXTRA)
    real = tmp_path / "real_base"
    real.mkdir()
    (real / "secret.py").write_text("X = 1\n")
    (real / "data.txt").write_text("hi\n")
    run = tmp_path / "run"
    run.mkdir()
    log = tmp_path / "hits.log"
    code = ("import sys; sys.path.append(%r); import secret; open(%r).read()" % (str(real), str(real / "data.txt")))
    env = dict(os.environ, PYTHONPATH=str(site), GHOST_ROOT=str(run), GHOST_FORBID=str(real),
               GHOST_HIT_LOG=str(log))
    subprocess.run([sys.executable, "-c", code], env=env, check=True, cwd=str(run))
    got = log.read_text().splitlines()
    assert "leak module:secret" in got
    assert any(x.startswith("leak open:") and x.endswith("data.txt") for x in got)
    # and nothing is logged when the run stays in its own tree
    log.unlink()
    subprocess.run([sys.executable, "-c", "import json"], env=env, check=True, cwd=str(run))
    assert not log.exists() or not log.read_text().strip()


def test_scrub_is_idempotent(tmp_path):
    env, sp = _fake_env(tmp_path)
    env.scrub_editable()
    again = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert again.scrub_editable() == []
    assert again.import_roots == ["lib", "src"]


def test_plugin_options_in_addopts_name_the_plugin_to_install(tmp_path):
    from ghostrepo.runner import TaskEnv, plugin_for_option

    assert plugin_for_option("--cov=skhep") == "pytest-cov"
    assert plugin_for_option("--cov-report=term-missing") == "pytest-cov"
    assert plugin_for_option("-n") == "pytest-xdist" and plugin_for_option("-n4") == "pytest-xdist"
    assert plugin_for_option("--doctest-plus") == "pytest-doctestplus"
    assert plugin_for_option("--strict-markers") is None  # pytest's own
    assert plugin_for_option("--covfefe") is None  # a prefix only counts at a "-" boundary
    env = TaskEnv(str(tmp_path / "w"), "unused.git", "HEAD")
    out = ("ERROR: usage: __main__.py [options] [file_or_dir] [file_or_dir] [...]\n"
           "__main__.py: error: unrecognized arguments: --cov=skhep --cov-branch -n auto --timeout=30\n")
    assert env.missing_from_output(out, set()) == ["pytest-cov", "pytest-timeout", "pytest-xdist"]
    out = "ERROR: Missing required plugins: pytest-mock>=3, pytest-asyncio\n"
    assert env.missing_from_output(out, set()) == ["pytest-asyncio", "pytest-mock"]


def test_dependency_cutoff_is_the_task_date_only_when_older_than_the_default():
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
    from dyn_run import task_cutoff

    assert task_cutoff({"created_at": "2021-06-29 18:54:17+00:00"}) == "2021-06-29T18:54:17Z"
    assert task_cutoff({"created_at": "2025-01-02T00:00:00Z"}) is None  # newer than the default
    assert task_cutoff({}) is None and task_cutoff({"created_at": "soon"}) is None


def test_reset_venv_starts_over_with_the_new_cutoff(tmp_path):
    from ghostrepo.runner import EXCLUDE_NEWER, TaskEnv

    env = TaskEnv(str(tmp_path / "w"), "unused.git", "HEAD")
    os.makedirs(env.venv)
    env.installed = ["pytest-cov"]
    assert env.exclude_newer == EXCLUDE_NEWER
    env.reset_venv("2021-06-29T18:54:17Z")
    assert not os.path.exists(env.venv) and env.installed == [] and env.exclude_newer == "2021-06-29T18:54:17Z"


def test_an_unknown_init_dir_on_sys_path_is_logged(tmp_path):
    """pytest imports a test under a directory without __init__.py by putting that directory on
    sys.path. If the reconstruction merely does not know the __init__.py, the test then imports
    under another name than in the real repository (a relative import can break): logged."""
    from ghostrepo.ghost import write_unknown_inits

    root = tmp_path / "ghost"
    (root / "pkg" / "sub" / "tests").mkdir(parents=True)
    (root / "pkg" / "util.py").write_text("X = 1\n")
    (root / "pkg" / "sub" / "__init__.py").write_text("")
    (root / "pkg" / "sub" / "mod.py").write_text("from ..util import X\n")
    (root / "pkg" / "sub" / "tests" / "__init__.py").write_text("")
    (root / "pkg" / "sub" / "tests" / "test_m.py").write_text("from ..mod import X\n\ndef test_x():\n    assert X == 1\n")
    assert "pkg" in write_unknown_inits(str(root))
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    log = tmp_path / "hits.log"
    envv = dict(os.environ, PYTHONPATH=os.pathsep.join([env.site, str(root)]), GHOST_ROOT=str(root),
                GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "pkg/sub/tests/test_m.py"],
                       cwd=root, env=envv, capture_output=True, text=True)
    assert p.returncode != 0  # "attempted relative import beyond top-level package"
    assert "nsinit pkg" in log.read_text().splitlines()


def test_a_reconstruction_that_holds_every_file_lists_no_directory_as_a_gap(tmp_path):
    """The control regime copies the whole tree, so every directory of it is complete: a run that
    lists one (plugin discovery, a glob) logs nothing. The root is written as "." (the manifest
    skips empty lines). A reconstruction that does not know a directory whole logs the listing."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
    from dyn_run import tree_dirs
    from ghostrepo.ghost import GhostRepo

    files = {"pkg/__init__.py": "", "pkg/plugins/__init__.py": "", "pkg/plugins/a.py": "A = 1\n", "README.md": "x\n"}
    assert tree_dirs(files) == {".", "pkg", "pkg/plugins"}
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    script = "import os\nprint(len(os.listdir('.')), sorted(os.listdir('pkg/plugins')))\n"
    logged = {}
    for label, complete in (("control", tree_dirs(files)), ("partial", set())):
        root = tmp_path / label
        lines = {p: {i + 1: t for i, t in enumerate(s.splitlines())} for p, s in files.items()}
        lengths = {p: len(s.splitlines()) for p, s in files.items()}
        GhostRepo.from_world(lines, lengths, set(files), dirs_exist=complete, complete_dirs=complete).write(str(root))
        (root / "t.py").write_text(script)
        log = tmp_path / (label + ".log")
        envv = dict(os.environ, PYTHONPATH=os.pathsep.join([str(site), str(root)]), GHOST_ROOT=str(root),
                    GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([sys.executable, "t.py"], cwd=root, env=envv, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        assert "['__init__.py', 'a.py']" in p.stdout
        logged[label] = sorted(h for h in (log.read_text().splitlines() if log.exists() else []) if h.startswith("dirgap"))
    assert logged == {"control": [], "partial": ["dirgap .", "dirgap pkg/plugins"]}
