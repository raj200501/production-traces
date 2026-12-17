"""Regression tests for the namespace-package lines of an editable install, which pinned the real
checkout (held-out task googleapis/python-bigquery-66: every one of its 170 runs, in every regime,
the control's included, logged ``leak``, so the task had no verdict anywhere).

A project with setuptools namespace packages (``namespace_packages=['google', 'google.cloud']``,
pkg_resources style) installed editable gets a ``*-nspkg.pth`` file whose lines run at interpreter
start: each makes the namespace package (or takes the one another distribution's line made, from
site-packages) and puts the real checkout's directory into its ``__path__``. A run in any other
tree (``dyn_run`` runs every test, the real ones too, in a copy of the checkout) then imported a
module of the namespace package from the unpatched real checkout: ``leak`` in a reconstruction,
and in a real run a patch to that module that was never tested. ``TaskEnv.scrub_editable`` left
those lines: they import ``sys``, not a hook module that names the checkout.

Leaving the lines out is no fix: the namespace package another distribution's line made has only
site-packages in its ``__path__``, and PYTHONPATH cannot add the tree's directory to it (nothing
calls ``pkg_resources.declare_namespace`` before the tests import), so the import fails. The lines
now name the same directories below the tree the run runs in (GHOST_ROOT), and run only in a run."""

import glob
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from _pythons import find_python39, with_pytest  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402

PY39, NO_PY39 = find_python39()

# setuptools' namespace line (setuptools.namespaces.Installer._gen_nspkg_line): the current form,
# and the older one (with has_mfs) that wheels built by older setuptools still carry. An editable
# install's root is the checkout's source root as a string; a wheel's, the site-packages directory.
NSPKG = {
    "current": ("import sys, types, os;p = os.path.join(%(root)s, *%(pth)r);importlib = __import__('importlib.util');"
                "__import__('importlib.machinery');m = sys.modules.setdefault(%(pkg)r, importlib.util.module_from_spec("
                "importlib.machinery.PathFinder.find_spec(%(pkg)r, [os.path.dirname(p)])));"
                "m = m or sys.modules.setdefault(%(pkg)r, types.ModuleType(%(pkg)r));"
                "mp = (m or []) and m.__dict__.setdefault('__path__',[]);(p not in mp) and mp.append(p)"),
    "older": ("import sys, types, os;has_mfs = sys.version_info > (3, 5);p = os.path.join(%(root)s, *%(pth)r);"
              "importlib = has_mfs and __import__('importlib.util');has_mfs and __import__('importlib.machinery');"
              "m = has_mfs and sys.modules.setdefault(%(pkg)r, importlib.util.module_from_spec("
              "importlib.machinery.PathFinder.find_spec(%(pkg)r, [os.path.dirname(p)])));"
              "m = m or sys.modules.setdefault(%(pkg)r, types.ModuleType(%(pkg)r));"
              "mp = (m or []) and m.__dict__.setdefault('__path__',[]);(p not in mp) and mp.append(p)"),
}
SITEDIR = "sys._getframe(1).f_locals['sitedir']"
PKG_RESOURCES_INIT = ("try:\n    __import__('pkg_resources').declare_namespace(__name__)\n"
                      "except ImportError:\n    __path__ = __import__('pkgutil').extend_path(__path__, __name__)\n")
NODE = "tests/test_ns.py::test_proj"


def test_text(expected: str, dependency: bool = True) -> str:
    """The task's test: the project's module as the tree has it (and the dependency's portion)."""
    return ("import ghostns.sub.proj\n" + ("from ghostns.sub import core\n" if dependency else "")
            + f"\n\ndef test_proj():\n    assert ghostns.sub.proj.VALUE == {expected!r}, ghostns.sub.proj.__file__\n"
            + ('    assert core.CORE == "dependency"\n' if dependency else ""))


test_text.__test__ = False  # (a helper, not a test)


def nspkg_lines(form: str, root: str, pkgs) -> str:
    """The lines setuptools writes for the namespace packages ``pkgs``, rooted at ``root`` (code)."""
    out = []
    for pkg in sorted(pkgs):
        parent, _, child = pkg.rpartition(".")
        line = NSPKG[form] + (";m and setattr(sys.modules[%(parent)r], %(child)r, m)" if parent else "")
        out.append(line % dict(root=root, pth=tuple(pkg.split(".")), pkg=pkg, parent=parent, child=child))
    return "".join(x + "\n" for x in out)


def _write(root, files: dict) -> None:
    for p, text in files.items():
        f = os.path.join(str(root), p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write(text)


def _has_pytest8(py: str) -> bool:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
    p = subprocess.run([py, "-c", "import pytest, sys; sys.exit(int(pytest.__version__.split('.')[0]) < 8)"],
                       capture_output=True, env=env)
    return p.returncode == 0


@pytest.fixture(params=[pytest.param(sys.executable, id="python"),
                        pytest.param(PY39, id="python3.9", marks=[] if PY39 else [pytest.mark.skip(reason=NO_PY39)])])
def task_env(request, tmp_path) -> TaskEnv:
    """A task environment whose virtualenv (work/venv, which the scrub reads) runs ``py`` and
    imports pytest: this Python's own, or one uv installs from its cache."""
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    subprocess.run([request.param, "-m", "venv", "--without-pip", "--system-site-packages", env.venv],
                   check=True, capture_output=True)
    if not _has_pytest8(env.py):
        shutil.rmtree(env.venv)
        vpy, why = with_pytest(request.param, env.work)
        if why or vpy != env.py:
            pytest.skip(why or "no virtual environment with pytest")
    return env


def site_packages(env: TaskEnv) -> str:
    return glob.glob(os.path.join(env.venv, "lib", "python*", "site-packages"))[0]


def install(env: TaskEnv, form: str, src: str = ".", pkgs=("ghostns", "ghostns.sub")) -> None:
    """The project (a package below namespace packages, as google.cloud.bigquery is) in the real
    checkout, installed editable with its namespace lines, and a dependency that holds another
    portion of the namespace in site-packages, with a wheel's lines that make the namespace
    packages first (google-api-core and google-cloud-core, for bigquery)."""
    base = os.path.join(env.tree, src)
    files = {os.path.join(p.replace(".", os.sep), "__init__.py"): PKG_RESOURCES_INIT for p in pkgs}
    files["ghostns/sub/proj/__init__.py"] = 'VALUE = "real"\n'
    _write(base, files)
    _write(env.tree, {"tests/test_ns.py": test_text("real")})
    sp = site_packages(env)
    root = repr(os.path.realpath(base))  # setuptools writes the resolved source root
    _write(sp, {"ghostns_proj-1.0-nspkg.pth": nspkg_lines(form, root, pkgs),
                "ghostns/sub/core.py": 'CORE = "dependency"\n',
                "ghostns_base-1.0-py3.9-nspkg.pth": nspkg_lines("older", SITEDIR, ("ghostns", "ghostns.sub"))})


def copy_patched(env: TaskEnv, src: str = ".") -> str:
    """The real checkout copied to the run directory, the project's module patched there (as
    ``dyn_run`` runs every test, a real one too: in a copy with the patch applied)."""
    run = os.path.join(env.work, "run")
    shutil.copytree(env.tree, run)
    _write(run, {os.path.join(src, "ghostns/sub/proj/__init__.py"): 'VALUE = "patched"\n',
                 "tests/test_ns.py": test_text("patched")})
    return run


def pth_text(env: TaskEnv) -> str:
    return "".join(open(f).read() for f in sorted(glob.glob(os.path.join(site_packages(env), "*.pth"))))


@pytest.mark.parametrize("form", sorted(NSPKG))
@pytest.mark.parametrize("src", [".", "src"], ids=["root", "src layout"])
def test_a_namespace_module_is_imported_from_the_tree_the_run_runs_in(task_env, form, src):
    env = task_env
    install(env, form, src)
    env.scrub_editable()
    run = copy_patched(env, src)
    r = env.run_tests(run, ["tests/test_ns.py"], {NODE})
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]
    assert "leak" not in r["hits"], r["hit_lines"]
    assert "Error processing line" not in r["tail"], r["tail"][-2000:]
    # the real checkout's own run, unpatched, still imports its own module
    r = env.run_tests(env.tree, ["tests/test_ns.py"], {NODE})
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]


def test_no_pth_line_names_the_real_checkout_and_outside_a_run_none_reaches_it(task_env):
    env = task_env
    install(env, "current")
    removed = env.scrub_editable()
    assert any(x.startswith("ghostns_proj-1.0-nspkg.pth:") for x in removed), removed
    text = pth_text(env)
    for form in {os.path.abspath(env.tree), os.path.realpath(env.tree)}:
        assert form not in text
    # a Python started from the environment outside a run (the module listing of
    # runner.importable_tops, say) starts quietly and finds only the installed portion
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "GHOST_"))}
    p = subprocess.run([env.py, "-c", "from ghostns.sub import core; print(core.CORE)\n"
                        "try:\n    import ghostns.sub.proj as m\n    print(m.__file__)\n"
                        "except ImportError as ex:\n    print(type(ex).__name__)"],
                       capture_output=True, text=True, env=clean, cwd=env.work)
    assert (p.stdout.split(), p.stderr) == (["dependency", "ModuleNotFoundError"], ""), p
    # a second scrub (llmfill_grade's) changes nothing
    assert env.scrub_editable() == [] and pth_text(env) == text


def test_a_tree_without_one_namespace_directory_still_gets_the_others(task_env):
    """A reconstruction may lack a namespace package's directory. Its line then makes a namespace
    package over the missing directory (what an import below it logs, and what asking the package
    for its file logs: test_fix12_nspkg_review); failing, it would make site.py skip the file's
    later lines, the other namespace packages' (all of them sorted after it), and their modules
    would not be found in the tree: a failed import of a module the reconstruction has logs
    nothing at the main tier."""
    env = task_env
    install(env, "current", pkgs=("aaa_ns", "ghostns", "ghostns.sub"))
    env.scrub_editable()
    run = copy_patched(env)
    shutil.rmtree(os.path.join(run, "aaa_ns"))
    r = env.run_tests(run, ["tests/test_ns.py"], {NODE})
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]
    assert "leak" not in r["hits"], r["hit_lines"]
    assert "Error processing line" not in r["tail"], r["tail"][-2000:]


SETUP = """from setuptools import find_packages, setup

setup(name={name!r}, version="1.0", packages=find_packages(exclude=["tests", "tests.*"]),
      namespace_packages=["ghostns", "ghostns.sub"])
"""
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def test_an_editable_install_with_namespace_packages_pins_nothing(tmp_path, monkeypatch):
    """As the audit installs a task (``TaskEnv.install``: uv, setuptools' editable build of the
    project, and a dependency's wheel from the requirements), from uv's cache: skipped where uv
    cannot install offline."""
    dep, repo = tmp_path / "dep", tmp_path / "repo"
    _write(dep, {"setup.py": SETUP.format(name="ghostns-base"), "ghostns/__init__.py": PKG_RESOURCES_INIT,
                 "ghostns/sub/__init__.py": PKG_RESOURCES_INIT, "ghostns/sub/core.py": 'CORE = "dependency"\n'})
    _write(repo, {"setup.py": SETUP.format(name="ghostns-proj"), "requirements.txt": f"{dep}\n",
                  "ghostns/__init__.py": PKG_RESOURCES_INIT, "ghostns/sub/__init__.py": PKG_RESOURCES_INIT,
                  "ghostns/sub/proj/__init__.py": 'VALUE = "real"\n', "tests/test_ns.py": test_text("real")})
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(GIT + ["-C", str(repo)] + args, env=GIT_ENV, check=True, capture_output=True)
    env = TaskEnv(str(tmp_path / "work"), str(repo / ".git"), "HEAD")
    env.checkout()
    monkeypatch.setenv("UV_OFFLINE", "1")
    if not env.install():
        pytest.skip("uv could not install the project offline: " + "\n".join(env.log)[-500:])
    names = os.listdir(site_packages(env))
    assert "ghostns_proj-1.0-nspkg.pth" in names  # the editable install's, and the wheel's:
    assert any(n.startswith("ghostns_base-1.0-") and n.endswith("-nspkg.pth") for n in names), names
    assert os.path.realpath(env.tree) not in pth_text(env)
    run = os.path.join(env.work, "run")
    shutil.copytree(env.tree, run)
    _write(run, {"ghostns/sub/proj/__init__.py": 'VALUE = "patched"\n', "tests/test_ns.py": test_text("patched")})
    r = env.run_tests(run, ["tests/test_ns.py"], {NODE})
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]
    assert "leak" not in r["hits"], r["hit_lines"]
    r = env.run_tests(env.tree, ["tests/test_ns.py"], {NODE})
    assert r["status"] == {NODE: "PASSED"}, r["tail"][-2000:]
