"""What the install writes into the checkout (egg-info, a ``_version.py`` that setuptools_scm writes,
compiled extensions) is given whole in every regime: ``dyn_run``'s build copies it from the real
tree. It then wrote the reconstruction over it wherever a regime's world named such a path: a trace
had seen its own install's outputs, so ``_version.py`` became a stub that raises on import and the
egg-info files empty or the trace's own text, which importlib.metadata reads with nothing logged
(41 of the 102 graded development tasks, mostly in the stitched regimes).

The audit's builds, and disclosure on demand's, are tested as they run (``_run`` and ``_ask`` with an
environment that installs and runs nothing), so a build that leaves the outputs out fails here."""

import copy
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ask_run  # noqa: E402
import dyn_run  # noqa: E402
from dyn_run import install_outputs, tree_dirs, write_regime  # noqa: E402
from ghostrepo.ghost import SITECUSTOMIZE, through_file  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402

# the task environments run Python 3.9: the hooks must work there as well as here

TRACKED = {"setup.py": "", "acme/__init__.py": "from ._version import version as __version__\n",
           "acme/core.py": "X = 1\n", "tests/test_acme.py": "", "docs/Übersicht.md": "# Übersicht\n",
           "tools/run.sh": "#!/bin/sh\n", "tools/viewer.py": "print(1)\n"}
SUBMODULE = "tools/external"  # the checkout leaves its directory empty
EXT = "build/lib.linux-x86_64-cpython-39"
OUTPUTS = {"acme.egg-info/PKG-INFO": "Metadata-Version: 2.1\nName: acme\nVersion: 0.0.0\n",
           "acme.egg-info/SOURCES.txt": "setup.py\nacme/__init__.py\n",
           "acme.egg-info/top_level.txt": "acme\n",
           "acme/_version.py": "version = '0.0.0'\n",
           f"{EXT}/acme_ext/mod.py": "X = 1\n"}
OUTPUT_DIRS = {"acme.egg-info", "build", EXT, f"{EXT}/acme_ext", "build/temp", SUBMODULE}
# what a trace saw of its own install: its version, and names the real install did not write
WORLD = {"lines": {"acme.egg-info/PKG-INFO": {1: "Metadata-Version: 2.1", 2: "Name: acme", 3: "Version: 1.4.2"},
                   "acme/__init__.py": {1: "from ._version import version as __version__"}},
         "lengths": {"acme.egg-info/PKG-INFO": 3, "acme/__init__.py": 1},
         "exists": {"setup.py", "acme/_version.py", "acme.egg-info", "acme.egg-info/SOURCES.txt",
                    "acme.egg-info/requires.txt", "acme.egg-info/SOURCES.txt/x.txt", "build", EXT,
                    "build/temp/x.o", "build/bdist", f"{EXT}/acme_ext/mod.py"}}
# a trace that also listed the root: "tools" is a name without an extension, known only to exist
LISTED = dict(WORLD, exists=WORLD["exists"] | {"tools"})
MANIFESTS = (".ghost_partial", ".ghost_partial_data", ".ghost_name_only", ".ghost_unmade", ".ghost_nsdirs",
             ".ghost_known.json", ".ghost_facts.json")
# the test's own repositories, made without the machine's git configuration (a signing key, hooks)
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def git(*args: str) -> None:
    subprocess.run(GIT + list(args), env=GIT_ENV, check=True, capture_output=True)


def make_repo(tmp_path) -> str:
    """The repository at its base commit: TRACKED, and a submodule."""
    repo = tmp_path / "repo"
    for p, text in TRACKED.items():
        (repo / p).parent.mkdir(parents=True, exist_ok=True)
        (repo / p).write_text(text)
    git("-C", str(repo), "init", "-q")
    git("-C", str(repo), "add", "-A")
    git("-C", str(repo), "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{SUBMODULE}")
    git("-C", str(repo), "commit", "-qm", "base")
    return str(repo)


def install_into(tree: str) -> None:
    """What an install writes into the checkout, with the bytecode of what it imported."""
    for p, text in OUTPUTS.items():
        os.makedirs(os.path.dirname(os.path.join(tree, p)), exist_ok=True)
        with open(os.path.join(tree, p), "w") as fh:
            fh.write(text)
    os.makedirs(os.path.join(tree, "build", "temp"))
    os.makedirs(os.path.join(tree, "acme", "__pycache__"))
    with open(os.path.join(tree, "acme", "__pycache__", "__init__.cpython-39.pyc"), "wb") as fh:
        fh.write(b"\x61\x0d\x0d\x0a")


def checkout_and_install(tmp_path) -> tuple[TaskEnv, list[str]]:
    """A checkout made as the audit makes one, then what an install writes into it."""
    env = TaskEnv(str(tmp_path / "work"), os.path.join(make_repo(tmp_path), ".git"), "HEAD")
    manifest = env.checkout()
    install_into(env.tree)
    return env, manifest


def build(real: str, dst: str, world: dict, outputs, output_dirs, given: bool = True) -> None:
    """A regime's build (``write_regime``) without its verifier and binary files. ``given=False``:
    the build before the fix, which copied the outputs' files and then told the reconstruction
    nothing of them."""
    if given:
        write_regime(dst, real, world, set(), (), (), outputs, output_dirs)
        return
    for p in outputs:
        os.makedirs(os.path.dirname(os.path.join(dst, p)), exist_ok=True)
        shutil.copy2(os.path.join(real, p), os.path.join(dst, p), follow_symlinks=False)
    write_regime(dst, real, world, set(), (), ())


def in_install(p: str, files, dirs) -> bool:
    """Whether ``p`` is one of the install's files or directories, a path through one of its files
    or a path in one of its directories."""
    return p in files or p in dirs or through_file(p, set(files)) or bool(tree_dirs([p]) & set(dirs))


def named_outputs(dst: str, files, dirs) -> dict[str, list[str]]:
    """The entries of a regime's manifests (``.ghost_complete_dirs`` aside) that are the install's."""
    out = {}
    for m in MANIFESTS:
        fp = os.path.join(dst, m)
        if os.path.exists(fp):
            with open(fp) as fh:
                entries = list(json.load(fh)) if m.endswith(".json") else fh.read().split("\n")
            out[m] = [p for p in entries if p and in_install(p, files, dirs)]
    return out


def read(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def outputs_differ(real: str, dst: str, files) -> list[str]:
    """The install's files that are not in ``dst`` as they are in the real tree."""
    return [p for p in files if os.path.islink(os.path.join(dst, p)) or not os.path.isfile(os.path.join(dst, p))
            or read(os.path.join(dst, p)) != read(os.path.join(real, p))]


def manifest(dst: str, name: str) -> set[str]:
    return set(read(os.path.join(dst, name)).decode().split())


def complete_dirs(dst: str) -> set[str]:
    return manifest(dst, ".ghost_complete_dirs")


def test_install_outputs_are_the_untracked_files_and_the_directories_only_they_populate(tmp_path):
    """Not the install's bytecode, and not a tracked file whose name git would quote (mkdocs'
    ``docs/Übersicht.md`` came out as an install output). A submodule's empty directory is one."""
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


def run_with_hooks(py: str, dst, script: str, log) -> tuple[list[str], list[str]]:
    """``script`` run in the regime ``dst`` with the hooks: what it printed and what it logged."""
    site = dst.parent / (dst.name + "_site")
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    (dst / "t.py").write_text(script)
    envv = dict(os.environ, PYTHONPATH=os.pathsep.join([str(site), str(dst)]), GHOST_ROOT=str(dst),
                GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([py, "t.py"], cwd=dst, env=envv, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.splitlines(), (log.read_text().splitlines() if log.exists() else [])


def test_the_real_install_outputs_are_what_a_run_reads(tmp_path, py):
    """Before the fix the version file was a stub (a main-tier signal: coverage lost for nothing)
    and importlib.metadata read the trace's own version, with nothing logged (egg-info is whole to
    the hooks): a silent difference. A listing of the install's directory was a dir gap. The
    trace's egg-info lines are no longer built even without the outputs (GhostRepo.from_world)."""
    env, manifest = checkout_and_install(tmp_path)
    files, dirs = install_outputs(env.tree, manifest)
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
        out[label], hits = run_with_hooks(py, dst, script, tmp_path / (label + ".log"))
        logged[label] = sorted({h.split(" ")[0] for h in hits})
    assert out["fixed"] == ["0.0.0 ['lib.linux-x86_64-cpython-39', 'temp']", "0.0.0"]
    assert logged["fixed"] == []
    assert out["before"][0].startswith("0.0.0 ") and out["before"][1] == "ImportError"
    assert "stub" in logged["before"] and "dirgap" in logged["before"]


def test_an_empty_install_directory_below_a_path_known_only_by_name_is_made_and_the_path_stays_a_gap(
        tmp_path, py):
    """charmcraft: a trace listed the root, so ``tools`` is known only by name and not made, and a
    probe or a read below it is a gap (``pathgap``, main tier). The checkout leaves a submodule's
    directory empty in it (``tools/external``). It is made, complete, which makes ``tools`` exist;
    the hooks take an existing path known only by name for whole only where it is complete, so the
    probes of the tracked files the reconstruction lacks there are still gaps. Before, they logged
    a missing file at the any tier, or nothing for a ``.py``; and 88718e7 left the directory out."""
    env, manifest = checkout_and_install(tmp_path)
    files, dirs = install_outputs(env.tree, manifest)
    script = ("import os\n"
              "print(os.path.exists('tools/run.sh'), os.path.exists('tools/viewer.py'),\n"
              "      os.path.isdir('tools/external'), os.path.exists('tools/external/x'))\n"
              "try:\n"
              "    open('tools/run.sh').read()\n"
              "except OSError as ex:\n"
              "    print(type(ex).__name__)\n")
    dst = tmp_path / "fixed"
    build(env.tree, str(dst), LISTED, files, dirs)
    assert os.path.isdir(dst / SUBMODULE) and "tools" in read(str(dst / ".ghost_unmade")).decode().split()
    assert set(dirs) <= complete_dirs(str(dst)) and "tools" not in complete_dirs(str(dst))
    out, hits = run_with_hooks(py, dst, script, tmp_path / "fixed.log")
    assert out == ["False False True False", "FileNotFoundError"]
    # the complete directory's missing entry is missing from the real checkout too: no gap there
    assert set(hits) == {"pathgap tools", "nofile tools/external/x"}


HEAD = "diff --git a/acme/core.py b/acme/core.py\n--- a/acme/core.py\n+++ b/acme/core.py\n"
GOLD = HEAD + "@@ -1 +1 @@\n-X = 1\n+X = 2\n"
GOOD = HEAD + "@@ -1 +1,2 @@\n-X = 1\n+X = 2\n+Y = 3\n"
BAD = HEAD + "@@ -1 +1 @@\n-X = 1\n+X = 3\n"
BAD2 = HEAD + "@@ -1 +1,2 @@\n X = 1\n+Y = 3\n"
F2P = "tests/test_acme.py::test_x"


class FakeEnv(TaskEnv):
    """The audit's environment without a venv or pytest: the install writes ``install_into``'s files
    into the checkout, and a run passes the test iff ``acme/core.py`` holds the gold patch's line.
    ``seen`` keeps, for every run in a reconstruction, what it held of the install's outputs."""
    seen: list = []
    outputs: tuple = ()

    def install(self) -> bool:
        install_into(self.tree)
        FakeEnv.outputs = install_outputs(self.tree, list(TRACKED))
        return True

    def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None,
                  patchfail=None) -> dict:
        if os.path.exists(os.path.join(tree, ".ghost_unmade")):
            files, dirs = FakeEnv.outputs
            FakeEnv.seen.append({"differ": outputs_differ(self.tree, tree, files),
                                 "named": named_outputs(tree, files, dirs), "complete": complete_dirs(tree),
                                 "tools": os.path.lexists(os.path.join(tree, "tools"))})
        core = os.path.join(tree, "acme", "core.py")
        ok = os.path.isfile(core) and b"X = 2" in read(core)
        hits = {} if patchfail is None else {"patchfail": 1}  # as TaskEnv.run_tests logs it
        return {"rc": 0, "secs": 0.0, "status": {t: "PASSED" if ok else "FAILED" for t in known}, "tail": "",
                "hits": hits, "hit_examples": [], "hit_lines": [], "missing_names": []}


@pytest.fixture
def task(tmp_path, monkeypatch):
    """A task whose traces saw their own install's outputs and listed the root, its repository
    where ``REPOS`` has the audit's, and the fake environment in place of the real one."""
    repos = tmp_path / "repos"
    repos.mkdir()
    git("clone", "-q", "--bare", make_repo(tmp_path), str(repos / "acme__acme.git"))
    for mod in (dyn_run, ask_run):
        monkeypatch.setattr(mod, "REPOS", str(repos))
        monkeypatch.setattr(mod, "TaskEnv", FakeEnv)
    monkeypatch.setattr(dyn_run, "importable_tops", lambda py: {})
    monkeypatch.setattr(FakeEnv, "seen", [])
    world = {"lines": {"acme/core.py": {1: "X = 1"}, **LISTED["lines"]},
             "lengths": {"acme/core.py": 1, **LISTED["lengths"]},
             "exists": sorted(LISTED["exists"] | {"acme/core.py"})}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((GOOD, "good", True), (BAD, "bad", False), (BAD2, "bad2", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [F2P], "PASS_TO_PASS": [], "patch": GOLD}
    return meta, trajs


def test_the_audit_builds_every_regime_with_the_install_outputs_whole(tmp_path, monkeypatch, task):
    """``dyn_run._run`` as the audit runs it: every output in the saved result (more than the 50 it
    kept once), and in every regime byte for byte, named in no manifest, its directories complete
    (the control's are the tracked ones and the install's); the submodule's empty directory where
    nothing above it is known only by name."""
    meta, trajs = task
    monkeypatch.setenv("GHOST_KEEP", "1")
    for i in range(60):
        monkeypatch.setitem(OUTPUTS, f"{EXT}/acme_ext/m{i:02d}.py", f"X = {i}\n")
    work, res = str(tmp_path / "work"), {}
    dyn_run._run(meta, trajs, work, res, 1.0, str(tmp_path))
    real = os.path.join(work, "real_base")
    files, dirs = install_outputs(real, list(TRACKED))
    assert res["stage"] == "done" and res["valid"]
    assert sorted(res["artifacts"]) == sorted(files) == sorted(OUTPUTS) and len(files) > 50
    assert set(res["artifact_dirs"]) == OUTPUT_DIRS
    assert len(res["regimes"]) == 17
    for name in res["regimes"]:
        dst = os.path.join(work, "regime_" + re.sub(r"[^\w]+", "_", name))
        assert outputs_differ(real, dst, files) == [], name
        named = named_outputs(dst, files, dirs)
        assert named == {m: [] for m in named} and ".ghost_unmade" in named, name
        listed = "tools" in manifest(dst, ".ghost_unmade")  # known only by name: the traces listed the root
        assert listed == (name.startswith(("trace", "stitch")) or name == "fp_base+trace_f0"), name
        assert os.path.isdir(os.path.join(dst, SUBMODULE)), name
        assert OUTPUT_DIRS <= complete_dirs(dst), name
        assert not listed or "tools" not in complete_dirs(dst), name  # made by the submodule's, not whole
        if name == "control_full":
            assert complete_dirs(dst) == tree_dirs(TRACKED) | OUTPUT_DIRS
    # base, gold and three candidates in each regime, and each run a regime made again (a candidate
    # whose verdict there differs from its real one, nothing logged: dyn_run.RECHECK more runs)
    again = sum(len(x) for x in res["rechecks"].values())
    assert len(FakeEnv.seen) == 17 * 5 + again * dyn_run.RECHECK
    assert all(s["differ"] == [] for s in FakeEnv.seen)  # and the copies they ran in


def test_disclosure_on_demand_builds_with_the_install_outputs_whole(tmp_path, task):
    """``ask_run._ask``'s builds, as the audit's: each starting world's reconstruction (gone once
    graded) has the install's outputs byte for byte and names none of them."""
    meta, trajs = task
    audit = {"stage": "done", "REQ_F2P": [F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {F2P: "PASSED"}},
             "candidates": [{"hash": "good", "real": True}, {"hash": "bad", "real": False}]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert sorted(res["starts"]) == ["empty", "stitch_all", "trace_f0"]
    assert len(FakeEnv.seen) == 3 * 4  # base, gold and two candidates from each starting world
    for s in FakeEnv.seen:
        assert s["differ"] == [] and s["named"] == {m: [] for m in s["named"]}
        assert OUTPUT_DIRS <= s["complete"] and s["tools"] and "tools" not in s["complete"]
