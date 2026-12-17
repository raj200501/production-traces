"""Regression tests for two holes of the held-out run: the import roots of an editable install of a
project with namespace packages, and runs in the real checkout's copy that read the real checkout.

Import roots: ``TaskEnv.scrub_editable`` put on every run's path the directory above every absolute
path in a setuptools editable finder, ``NAMESPACES`` and the dotted names of ``MAPPING`` included.
For a project with namespace packages that named directories below its packages: in
googleapis/python-datastore-115 and python-spanner-316, ``google/cloud/<x>_v1`` (above its
``proto`` directory, which has no ``__init__.py``), where a package ``types`` hid the standard
library's, so every run, the gold one too, failed at startup and the task did not reproduce. Only
the directory that holds each top-level package or module of ``MAPPING`` is a root now. A root that
named a namespace directory whose ``__init__.py`` a reconstruction does not know was also logged
(``nsinit``) by every run of the trace and stitch regimes of three tasks that reproduced: no root
names one now.

Leaks: every run of ``dyn_run`` runs in a copy of the real checkout, which GHOST_FORBID names, so a
run that reads the checkout logs ``leak``. A regime's run then gets no verdict, but the real runs'
leak records were not read: a candidate's real verdict, a validation and a footprint were taken
from runs that ran or read code other than the tree's (googleapis/python-bigquery-66: all 8 real
candidate runs leaked). Now a candidate whose real run leaked has no ground truth (left out and
counted, as one whose real run was stopped), a validation whose base or gold run leaked does not
validate (``real_leak`` says why), and a footprint whose run leaked is degenerate."""

import copy
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze_dyn as A  # noqa: E402
import ask_run  # noqa: E402
import dyn_run  # noqa: E402
import heldout_report as H  # noqa: E402
import test_fix2_artifacts as T  # noqa: E402
from ghostrepo.ghost import UNKNOWN_INIT_MANIFEST, GhostRepo, write_unknown_inits  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN, TaskEnv  # noqa: E402
from test_fix2_artifacts import task  # noqa: E402,F401  (a fixture)
from test_fix12_nspkg import GIT, GIT_ENV, PKG_RESOURCES_INIT, _write, nspkg_lines, site_packages  # noqa: E402
from test_fix12_nspkg import task_env  # noqa: E402,F401  (a fixture)

# --- import roots -------------------------------------------------------------------------------

# a project below namespace packages, as google.cloud.datastore_v1 is: its package ``types`` is
# named like a module of the standard library, which imports enum, which imports the standard
# library's ``types``; ``proto`` has no __init__.py, so setuptools takes it for a namespace package
PROJECT = {
    "ghostns/__init__.py": PKG_RESOURCES_INIT,
    "ghostns/sub/__init__.py": PKG_RESOURCES_INIT,
    "ghostns/sub/proj_v1/__init__.py": "from . import types\n\nVALUE = 'real'\n",
    "ghostns/sub/proj_v1/types/__init__.py": "from .index import Index\n",
    "ghostns/sub/proj_v1/types/index.py": "import enum\n\n\nclass Index(enum.Enum):\n    A = 1\n",
    "ghostns/sub/proj_v1/proto/index.proto": 'syntax = "proto3";\n',
}
NODE = "tests/test_ns.py::test_proj"


def test_text(value: str) -> str:
    """The task's test: the project's module as the tree has it, and the standard library's types."""
    return ("import types\n\nimport ghostns.sub.proj_v1 as proj\n\n\ndef test_proj():\n"
            f"    assert proj.VALUE == {value!r}, proj.__file__\n"
            "    assert proj.types.Index.A.value == 1\n"
            "    assert types.MappingProxyType is type(type.__dict__), types.__file__\n")


test_text.__test__ = False  # (a helper, not a test)

# setuptools' editable finder (editable_wheel._TopLevelFinder): the current form, which annotates
# its literals and maps the legacy namespace packages too, and the older one
FINDER = {
    "current": ("import sys\nMAPPING: dict[str, str] = {mapping!r}\n"
                "NAMESPACES: dict[str, list[str]] = {namespaces!r}\n"
                "PATH_PLACEHOLDER = '__editable__.proj-1.0.finder' + '.__path_hook__'\n"),
    "older": ("import sys\nMAPPING = {mapping!r}\nNAMESPACES = {namespaces!r}\n"
              "PATH_PLACEHOLDER = '__editable__.proj-1.0.finder' + '.__path_hook__'\n"),
}


def write_finder(env: TaskEnv, sp: str, form: str, mapping: dict, namespaces: dict) -> None:
    """An editable install's finder and the .pth line that installs it; the paths are below the
    real checkout (the finder holds them resolved)."""
    real = os.path.realpath(env.tree)
    mapping = {k: os.path.join(real, v) for k, v in mapping.items()}
    namespaces = {k: [os.path.join(real, v) for v in vs] for k, vs in namespaces.items()}
    _write(sp, {"__editable___proj_1_0_finder.py": FINDER[form].format(mapping=mapping, namespaces=namespaces),
                "__editable__.proj-1.0.pth": "import __editable___proj_1_0_finder; "
                                              "__editable___proj_1_0_finder.install()\n"})


NS_MAPPING = {"current": {"ghostns": "ghostns", "ghostns.sub": "ghostns/sub"}, "older": {"ghostns": "ghostns"}}
NS_NAMESPACES = {"ghostns.sub.proj_v1.proto": ["ghostns/sub/proj_v1/proto"]}


@pytest.mark.parametrize("form", sorted(FINDER))
def test_the_import_roots_of_a_finder_are_the_directories_of_its_top_level_names(tmp_path, form):
    """A namespace project's finder puts nothing on the path but the checkout (which every run has):
    not ``ghostns`` (above the dotted name ``ghostns.sub``), nor ``ghostns/sub/proj_v1`` (above a
    namespace directory). Another project's: ``src`` and ``lib``, which hold its package and its
    module (mapped without its suffix), not the directory above a subpackage it maps, above a
    namespace directory, or above a directory it maps under another name."""
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    sp = os.path.join(env.venv, "lib", "python3.9", "site-packages")
    _write(env.tree, PROJECT)
    write_finder(env, sp, form, NS_MAPPING[form], NS_NAMESPACES)
    removed = env.scrub_editable()
    assert sorted(removed) == ["__editable__.proj-1.0.pth:import __editable___proj_1_0_finder; "
                               "__editable___proj_1_0_finder.install()", "__editable___proj_1_0_finder.py"]
    assert os.listdir(sp) == []
    assert env.import_roots == []
    other = TaskEnv(str(tmp_path / "other"), "unused.git", "HEAD")
    sp = os.path.join(other.venv, "lib", "python3.9", "site-packages")
    _write(other.tree, {"src/pkg/__init__.py": "", "src/pkg/sub/__init__.py": "", "src/pkg/data/x.json": "{}",
                        "lib/solo.py": "", "other/thing/__init__.py": ""})
    write_finder(other, sp, form, {"pkg": "src/pkg", "pkg.sub": "src/pkg/sub", "solo": "lib/solo",
                                   "renamed": "other/thing"}, {"pkg.data": ["src/pkg/data"], "virtual": []})
    other.scrub_editable()
    assert other.import_roots == ["lib", "src"]
    # and persisted, for a later process
    assert TaskEnv(str(tmp_path / "other"), "unused.git", "HEAD").import_roots == ["lib", "src"]


def run_in_copy(env: TaskEnv) -> dict:
    """The real checkout copied to a run directory, the project's module patched there, and the
    test run in it (as dyn_run runs every test, a real one too)."""
    run = os.path.join(env.work, "run")
    shutil.copytree(env.tree, run)
    _write(run, {"ghostns/sub/proj_v1/__init__.py": "from . import types\n\nVALUE = 'patched'\n",
                 "tests/test_ns.py": test_text("patched")})
    return env.run_tests(run, ["tests/test_ns.py"], {NODE})


def test_a_subpackage_named_like_a_standard_module_does_not_hide_it(task_env):
    """The finder of the namespace project (its current form, with the dotted names) and the
    namespace lines its install writes: a run imports the standard library's ``types`` and the
    project's own, from the tree it runs in. Before, ``ghostns/sub/proj_v1`` was on the path, and
    the run failed at startup (a circular import of ``types``)."""
    env = task_env
    _write(env.tree, dict(PROJECT, **{"tests/test_ns.py": test_text("real")}))
    sp = site_packages(env)
    write_finder(env, sp, "current", NS_MAPPING["current"], NS_NAMESPACES)
    _write(sp, {"ghostns_proj-1.0-nspkg.pth": nspkg_lines("current", repr(os.path.realpath(env.tree)),
                                                          ("ghostns", "ghostns.sub"))})
    env.scrub_editable()
    r = run_in_copy(env)
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]
    assert "leak" not in r["hits"] and "nsinit" not in r["hits"], r["hit_lines"]
    assert "Error processing line" not in r["tail"], r["tail"][-2000:]
    assert env.import_roots == []


SETUP = """from setuptools import find_namespace_packages, setup

setup(name="ghostns-proj", version="1.0", packages=find_namespace_packages(include=["ghostns*"]),
      namespace_packages=["ghostns", "ghostns.sub"])
"""


def test_an_editable_install_of_a_namespace_project_puts_no_directory_of_its_packages_on_the_path(
        tmp_path, monkeypatch):
    """As the audit installs a task (``TaskEnv.install``: uv and setuptools' editable build of the
    project, whose packages setuptools finds as datastore's setup.py does), from uv's cache:
    skipped where uv cannot install offline."""
    repo = tmp_path / "repo"
    _write(repo, dict(PROJECT, **{"setup.py": SETUP, "tests/test_ns.py": test_text("real")}))
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(GIT + ["-C", str(repo)] + args, env=GIT_ENV, check=True, capture_output=True)
    env = TaskEnv(str(tmp_path / "work"), str(repo / ".git"), "HEAD")
    env.checkout()
    monkeypatch.setenv("UV_OFFLINE", "1")
    if not env.install():
        pytest.skip("uv could not install the project offline: " + "\n".join(env.log)[-500:])
    scrubbed = [x for x in env.log if x.startswith("scrubbed editable hooks:")]
    assert scrubbed and "_finder.py" in scrubbed[0], env.log  # setuptools' editable finder
    r = run_in_copy(env)
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]
    assert "leak" not in r["hits"] and "nsinit" not in r["hits"], r["hit_lines"]
    assert "Error processing line" not in r["tail"], r["tail"][-2000:]
    assert env.import_roots == []


# a project below namespace directories that have no __init__.py in the real checkout either, and
# the finders setuptools writes for it: as en0/dnry-config's (its setup.py lists only the dotted
# packages, ``dnry.config``) and as googleapis/python-firestore's (``find_namespace_packages``: it
# lists the namespaces ``google`` and ``google.cloud`` with their directories). Before, the
# directory above the dotted name (``nsproj/sub``) or above a namespace entry (``nsproj``) was a root.
NSDIR_PROJECT = {"nsproj/sub/config/__init__.py": "VALUE = 'real'\n"}
NSDIR_FINDERS = {"dotted": ({"nsproj.sub.config": "nsproj/sub/config"}, {"nsproj": [], "nsproj.sub": []}),
                 "namespaces": ({"nsproj": "nsproj"}, {"nsproj": ["nsproj"], "nsproj.sub": ["nsproj/sub"]})}
NSDIR_TESTS = {
    # (and no namespace directory is on the path: fix12r2/ns-standin logs the import of each stand-in
    # itself, so the records alone no longer tell a root that names one)
    "tests/test_cfg.py": ("import os\nimport sys\n\nimport nsproj.sub.config as cfg\n\n\ndef test_cfg():\n"
                          "    assert cfg.VALUE == 'real'\n"
                          "    assert not [p for p in sys.path if os.path.basename(p.rstrip(os.sep)) in ('nsproj', 'sub')], sys.path\n"),
    # a namespace directory put on the path otherwise (as pytest's rootdir-based import does), and
    # a top-level import that searches the path after it
    "tests/test_path.py": ("import os\nimport sys\n\n\ndef test_path():\n"
                           "    sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'nsproj'))\n"
                           "    sys.modules.pop('colorsys', None)\n"
                           "    import colorsys\n\n    assert colorsys.rgb_to_hsv(0, 0, 0) == (0, 0, 0)\n"),
}


@pytest.mark.parametrize("shape", sorted(NSDIR_FINDERS))
def test_a_reconstruction_logs_no_namespace_directory_that_only_the_roots_put_on_the_path(task_env, tmp_path, shape):
    """In a reconstruction that does not know whether the namespace directories have an
    ``__init__.py`` (``write_unknown_inits`` lists them), a run that searched one of them on the
    path logs it (``nsinit``: what the directory holds imports from there under other names than
    in the real repository, if an ``__init__.py`` makes it a package there). The harness put one
    there itself, as a root, in the real runs too, and every run of the trace and stitch regimes of
    dnry-config-4 (``nsinit dnry``), python-firestore-821 and python-bigquery-66 (``nsinit
    google``) logged it: no root names one now. Since fix12r2/ns-standin, importing a stand-in logs it
    too (its real ``__init__.py`` would run), so the run logs those imports and nothing else, and
    the test checks the path itself. A run that puts one on the path itself still logs it."""
    env = task_env
    _write(env.tree, NSDIR_PROJECT)
    write_finder(env, site_packages(env), "current", *NSDIR_FINDERS[shape])
    env.scrub_editable()
    recon = str(tmp_path / "recon")
    lines = {p: dict(enumerate(t.splitlines(), 1)) for p, t in NSDIR_PROJECT.items()}
    GhostRepo.from_world(lines, {p: len(ls) for p, ls in lines.items()}, set(lines)).write(recon)
    _write(recon, NSDIR_TESTS)
    write_unknown_inits(recon)
    assert open(os.path.join(recon, UNKNOWN_INIT_MANIFEST)).read().split() == ["nsproj", "nsproj/sub"]
    r = env.run_tests(recon, ["tests/test_cfg.py"], {"tests/test_cfg.py::test_cfg"})
    assert r["status"] == {"tests/test_cfg.py::test_cfg": "PASSED"}, r["tail"][-2000:]
    assert sorted(x for x in r["hit_lines"] if x.split()[0] in SIGNAL_MAIN) == ["nsinit nsproj", "nsinit nsproj/sub"], r["hit_lines"]
    r = env.run_tests(recon, ["tests/test_path.py"], {"tests/test_path.py::test_path"})
    assert r["status"] == {"tests/test_path.py::test_path": "PASSED"}, r["tail"][-2000:]
    assert [x for x in r["hit_lines"] if x.split()[0] in SIGNAL_MAIN] == ["nsinit nsproj"], r["hit_lines"]


# --- runs that read the real checkout -----------------------------------------------------------


def _read(path: str) -> str:
    return open(path).read() if os.path.isfile(path) else ""


class LeakyEnv(T.FakeEnv):
    """The audit's fake environment (test_fix2_artifacts.FakeEnv), in which the runs ``leaks``
    picks read the real checkout, and log ``leak`` records as GHOST_FORBID's hooks do.
    ``leaks(kind, core)``: kind is "real" (a validation's run or a candidate's), "footprint" (a
    traced real run) or "regime"; core is what the run's tree holds of the module. It returns
    "module" for a run that imports the real checkout's module, the unpatched one (as a run whose
    import roots or namespace lines name the checkout does), "data" for one that reads a file of it
    and passes or fails as its tree does, or nothing. A traced run writes a trace, so its footprint
    is not degenerate for want of one."""
    leaks = staticmethod(lambda kind, core: None)

    def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
        r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
        if trace_out:
            with open(trace_out, "w") as fh:
                json.dump({"acme/core.py": [1]}, fh)
        kind = ("regime" if os.path.exists(os.path.join(tree, ".ghost_unmade"))
                else "footprint" if open_log else "real")
        how = LeakyEnv.leaks(kind, _read(os.path.join(tree, "acme", "core.py")))
        if how == "module":
            real = os.path.join(self.tree, "acme", "core.py")
            r["status"] = {t: "PASSED" if "X = 2" in _read(real) else "FAILED" for t in known}
            lines = [f"leak open:{real}", "leak module:acme.core"]
        elif how == "data":
            lines = [f"leak open:{os.path.join(self.tree, 'docs', 'Übersicht.md')}"]
        else:
            return r
        r.update(hits=dict(r["hits"], leak=len(lines)), hit_lines=r["hit_lines"] + lines)
        return r


GOOD_CORE, GOLD_CORE, BASE_CORE = "X = 2\nY = 3\n", "X = 2\n", "X = 1\n"


@pytest.fixture
def audit(tmp_path, monkeypatch, task):  # noqa: F811
    """``dyn_run._run`` on the fake task with the leaky environment; its result, also as dyn_run
    saves it (OUT/<iid>.json)."""
    meta, trajs = task
    monkeypatch.setattr(dyn_run, "TaskEnv", LeakyEnv)
    monkeypatch.setattr(ask_run, "TaskEnv", LeakyEnv)

    def go(leaks) -> tuple[dict, str]:
        monkeypatch.setattr(LeakyEnv, "leaks", staticmethod(leaks))
        res: dict = {"instance_id": meta["instance_id"], "repo": meta["repo"], "stage": "start"}  # as dyn_run's
        dyn_run._run(meta, copy.deepcopy(trajs), str(tmp_path / "work"), res, 1.0, str(tmp_path))
        assert "error" not in res, res.get("error")
        out = tmp_path / "out"
        out.mkdir()
        (out / (meta["instance_id"] + ".json")).write_text(json.dumps(res))
        return res, str(out)

    return go


def _script(name: str, *args: str) -> str:
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", name), *args], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_a_candidate_whose_real_run_read_the_real_checkout_has_no_ground_truth(audit, tmp_path):
    """The right patch's real run ran the real checkout's unpatched module: its real verdict was a
    fail, and every reconstruction, which passes it, made a silent false accept of it. It has no
    ground truth now: left out of every measure and counted, as one whose real run was stopped."""
    res, out = audit(lambda kind, core: "module" if kind == "real" and core == GOOD_CORE else None)
    assert res["stage"] == "done" and res["valid"]
    r = H.report(out)
    assert r["silent_all_reconstructions"]["silent"] == 0
    assert r["trace_f0"]["graded"] == 2 and r["silent_control_full"]["verdicts"] == 2
    tk = r["tasks"]
    assert (tk["candidates"], tk["candidates_real_leak"], tk["candidates_real_stopped"]) == (
        2, [["acme__acme-1", "good", 2]], [])
    t = A.load(out)[0]
    assert [c["hash"] for c in A.with_truth(t)] == ["bad", "bad2"]
    cands = {c["hash"]: c for c in res["candidates"]}
    assert {h: c["real_leak"] for h, c in cands.items()} == {"good": 2, "bad": 0, "bad2": 0}
    assert "1 more left out, their real run read the real checkout: [['acme__acme-1', 'good', 2]])" in _script(
        "heldout_report.py", out)
    assert "REAL LEAK acme__acme-1 good leak= 2" in _script("dyn_silent.py", out).splitlines()
    _script("analyze_dyn.py", out, str(tmp_path / "an.json"))
    an = json.load(open(tmp_path / "an.json"))
    assert (an["n_candidates"], an["n_candidates_real_leak"], an["n_candidates_real_stopped"]) == (2, 1, 0)


@pytest.mark.parametrize("how", ["data", "module"])
def test_a_validation_whose_real_run_read_the_real_checkout_does_not_validate(audit, how):
    """The gold run's verdict is not the gold patch's if the run read the real checkout: the task
    does not validate (before, it did when the gold run passed all the same), the result says why,
    and the report counts it apart from the tasks that do not reproduce."""
    res, out = audit(lambda kind, core: how if kind == "real" and core == GOLD_CORE else None)
    assert (res["stage"], res["valid"]) == ("validated", False)
    assert list(res["real_leak"]) == ["gold"]
    assert all(x.startswith("leak ") for x in res["real_leak"]["gold"]) and res["real_leak"]["gold"]
    tk = H.report(out)["tasks"]
    assert (tk["done"], tk["real_leak"], tk["not_reproduced"]) == (0, ["acme__acme-1"], [])
    assert "1 whose real base or gold run read the real checkout ['acme__acme-1']" in _script("heldout_report.py", out)


def test_a_footprint_whose_run_read_the_real_checkout_is_degenerate(audit):
    """What a traced run read of the real checkout is in neither its trace nor its open log, which
    see the tree it runs in: the regimes built from its footprint are left out."""
    res, out = audit(lambda kind, core: "module" if kind == "footprint" and core == BASE_CORE else None)
    assert res["stage"] == "done" and res["valid"]
    assert res["footprint_degenerate"] == ["base", "base_funcs"]
    assert list(res["footprint_leak"]) == ["base"]
    t = A.load(out)[0]
    assert A.left_out("fp_both_funcs", t) and A.left_out("fp_base", t) and not A.left_out("fp_gold", t)
    assert ["acme__acme-1", "fp_both_funcs"] in H.report(out)["excluded_degenerate"]


def test_disclosure_on_demand_leaves_out_a_label_whose_real_run_read_the_real_checkout(
        audit, task, tmp_path, monkeypatch):  # noqa: F811
    """ask_run.py grades the ground truth again in its own copy of the real checkout: a label whose
    run there leaked has none, as one whose run there was stopped."""
    meta, trajs = task
    res, _ = audit(lambda kind, core: None)
    monkeypatch.setattr(LeakyEnv, "leaks", staticmethod(
        lambda kind, core: "module" if kind == "real" and core == GOOD_CORE else None))
    ask: dict = {}
    ask_run._ask(meta, copy.deepcopy(trajs), res, str(tmp_path / "ask"), ask, 1.0)
    assert "error" not in ask, ask.get("error")
    assert sorted(ask["real"]) == ["bad", "bad2", "base", "gold"]
    assert list(ask["real_leak"]) == ["good"] and ask["real_stopped"] == []
    for s in ask["starts"].values():
        assert "good" not in s["labels"] and "good" not in s["unresolved"]
    from analyze_ask import summarize

    assert summarize([dict(ask, instance_id=meta["instance_id"])])["real_leak"] == 1
