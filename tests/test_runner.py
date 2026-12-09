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
