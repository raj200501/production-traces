"""Portability, before the public release: nothing in the code, the scripts or the tests names a path
of the machine they were written on. The task interpreter is a version request that uv resolves
among its own CPython builds, never a python3.9 that happens to be on PATH; uv comes from GHOST_UV or
PATH, and without it the audit stops before its first task saying what to install; each task's
result records the interpreter's version; the tests find their CPython 3.9 or skip its cases with
the reason."""

import json
import os
import pickle
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from _pythons import find_python39, is_cpython39  # noqa: E402
from ghostrepo import runner  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402

UV = os.environ.get("GHOST_UV") or shutil.which("uv")
PY39 = find_python39()[0]
needs_uv = pytest.mark.skipif(not UV, reason="uv is not installed")
VERSION = "import sys; print(' '.join(sys.version.split()))"


def _clean_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GHOST_", "PYTHON"))}
    env.update(extra)
    return env


def test_the_task_interpreter_is_a_version_request_unless_GHOST_PY_names_one():
    def py(env):
        p = subprocess.run([sys.executable, "-c", "from ghostrepo import runner; print(runner.PY)"], cwd=ROOT,
                           env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip()

    assert py(_clean_env()) == "3.9"
    assert py(_clean_env(GHOST_PY="/opt/py/bin/python3.9")) == "/opt/py/bin/python3.9"


def test_uv_comes_from_GHOST_UV_then_PATH_and_without_it_the_error_says_what_to_install(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text("#!/bin/sh\nexit 1\n")
    (bin_dir / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("GHOST_UV", "/opt/uv/bin/uv")
    assert runner.uv() == "/opt/uv/bin/uv"
    monkeypatch.delenv("GHOST_UV")
    assert runner.uv() == str(bin_dir / "uv")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    with pytest.raises(RuntimeError, match=r"uv not found.* Install it \(https://docs\.astral\.sh/uv/.*GHOST_UV"):
        runner.uv()
    # building an environment says so too, instead of running None
    with pytest.raises(RuntimeError, match="uv not found"):
        TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD").install()


def test_the_audit_stops_before_its_first_task_without_uv(tmp_path):
    # a task the audit would record as failed (no repository either), and once recorded, never rerun
    tasks, out = tmp_path / "tasks", tmp_path / "out"
    tasks.mkdir()
    (tasks / "order.json").write_text(json.dumps(["o__r-1"]))
    with open(tasks / "o__r-1.pkl", "wb") as fh:
        pickle.dump({"meta": {"instance_id": "o__r-1", "repo": "o/r", "base_commit": "HEAD"}, "trajs": []}, fh)
    env = _clean_env(PATH=str(tmp_path / "nothing"), GHOST_WORK=str(tmp_path / "work"),
                     GHOST_REPOS=str(tmp_path / "repos"))
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "dyn_run.py"), str(tasks), str(out),
                        "--workers", "1"], env=env, capture_output=True, text=True)
    assert p.returncode != 0
    assert "uv not found" in p.stderr and "GHOST_UV" in p.stderr, p.stderr
    assert not (out / "o__r-1.json").exists()


def _no_managed_python(monkeypatch, tmp_path):
    """This machine as one where uv manages no Python and downloads none, with only ``PATH``."""
    for k in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_PYTHON", "UV_PYTHON_PREFERENCE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(tmp_path / "no-managed-pythons"))
    monkeypatch.setenv("UV_PYTHON_DOWNLOADS", "never")
    monkeypatch.setenv("GHOST_UV", UV)


@needs_uv
@pytest.mark.skipif(not PY39, reason="no CPython 3.9 to put on PATH")
def test_a_task_environment_never_gets_a_python39_that_is_on_path(tmp_path, monkeypatch):
    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / "python3.9").symlink_to(PY39)
    _no_managed_python(monkeypatch, tmp_path)
    monkeypatch.setenv("PATH", str(on_path))
    monkeypatch.setattr(runner, "PY", "3.9")
    # uv's default preference takes it rather than download one of its own
    r = subprocess.run([UV, "venv", "-q", "--python-preference", "managed", "-p", "3.9", str(tmp_path / "v")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert not env.make_venv() and not os.path.exists(env.py)
    assert "managed installations" in "\n".join(env.log)
    assert not env.install()
    # the audit's check stops there, with uv's reason
    with pytest.raises(RuntimeError, match=r"(?s)GHOST_PY=3\.9: venv failed: .*managed installations"):
        runner.task_python()


@needs_uv
def test_a_task_environment_gets_uvs_cpython_and_says_which(tmp_path, monkeypatch):
    for k in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_PYTHON", "UV_PYTHON_PREFERENCE"):
        monkeypatch.delenv(k, raising=False)
    managed = subprocess.run([UV, "python", "find", "--python-preference", "only-managed", "3.9"],
                             capture_output=True, text=True)
    if managed.returncode != 0:
        pytest.skip("uv manages no CPython 3.9 here (uv python install 3.9)")
    want = subprocess.run([managed.stdout.strip(), "-c", VERSION], capture_output=True, text=True).stdout.strip()
    monkeypatch.setattr(runner, "PY", "3.9")
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert env.make_venv()
    assert want.startswith("3.9.") and env.python_version() == want
    assert runner.task_python() == want


def test_python_version_is_the_environments_interpreter_on_one_line(tmp_path):
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert env.python_version() == ""  # no environment yet
    os.makedirs(os.path.dirname(env.py))
    os.symlink(sys.executable, env.py)
    assert env.python_version() == " ".join(sys.version.split())


def test_the_tests_find_a_cpython39_or_say_why_not(tmp_path, monkeypatch):
    empty = tmp_path / "bin"
    empty.mkdir()
    for k in ("GHOST_PY39", "GHOST_UV"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PATH", str(empty))
    assert find_python39() == (None, "no CPython 3.9 found: set GHOST_PY39 to one, or install one "
                                     "(uv python install 3.9)")
    if sys.version_info[:2] != (3, 9):
        monkeypatch.setenv("GHOST_PY39", sys.executable)
        assert find_python39() == (None, f"GHOST_PY39={sys.executable} is not a CPython 3.9")
    if PY39:
        monkeypatch.setenv("GHOST_PY39", PY39)
        assert find_python39() == (PY39, "")
        monkeypatch.delenv("GHOST_PY39")
        (empty / "python3.9").symlink_to(PY39)
        assert find_python39() == (str(empty / "python3.9"), "")
    if UV:  # before PATH: what uv finds
        monkeypatch.setenv("GHOST_UV", UV)
        r = subprocess.run([UV, "python", "find", "3.9"], capture_output=True, text=True)
        if r.returncode == 0:
            assert find_python39() == (r.stdout.strip(), "")


def test_the_py_fixture_is_this_python_and_a_cpython39(request, py):
    if request.node.callspec.id == "python":
        assert py == sys.executable
    else:
        assert request.node.callspec.id == "python3.9" and is_cpython39(py)


def test_without_a_cpython39_its_cases_are_skipped_with_the_reason(tmp_path):
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", __file__,
                        "-k", "test_the_py_fixture_is_this_python_and_a_cpython39"],
                       cwd=ROOT, env=_clean_env(PATH=str(tmp_path)), capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "1 passed, 1 skipped" in p.stdout
    assert "no CPython 3.9 found: set GHOST_PY39 to one, or install one (uv python install 3.9)" in p.stdout


def test_the_fill_audit_finds_each_agents_package_wherever_the_packages_were_prepared(tmp_path):
    root, transcripts = tmp_path / "fills" / "pkg", tmp_path / "transcripts"
    transcripts.mkdir()
    for name, commands in (("a", [f"cd {root}/task-1 && python3 check.py", f"cat {root}/task-1/world/m.py"]),
                           ("b", [f"ls {root}/task-2/world", "cat /etc/passwd"])):
        with open(transcripts / f"agent-{name}.jsonl", "w") as fh:
            for c in commands:
                block = {"type": "tool_use", "name": "Bash", "input": {"command": c}}
                fh.write(json.dumps({"message": {"content": [block]}}) + "\n")
    for pkg_root in (str(root), os.path.join("fills", "pkg")):  # as given or as its absolute path
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "audit_fill_agents.py"),
                            "--pkg-root", pkg_root, str(transcripts)], cwd=tmp_path, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        assert p.stdout.splitlines() == [f"CLEAN agent-a.jsonl: 2 calls, pkg={root}/task-1",
                                         f"CHECK agent-b.jsonl: 2 calls, pkg={root}/task-2",
                                         "     outside: /etc/passwd"]


# a home directory, the scratch directories of the sessions that wrote this code
MACHINE_PATH = re.compile(r"/root/|/home/\w|/Users/\w|/tmp/claude|scratchpad")


def test_nothing_names_a_path_of_the_machine_it_was_written_on():
    found = []
    for top in ("ghostrepo", "scripts", "tests", "examples", "redteam", "README.md", "pytest.ini"):
        start = os.path.join(ROOT, top)
        files = [start] if os.path.isfile(start) else [
            os.path.join(dp, fn) for dp, dns, fns in os.walk(start) for fn in fns if "__pycache__" not in dp]
        for fp in files:
            if os.path.samefile(fp, __file__):
                continue
            with open(fp, "rb") as fh:
                data = fh.read()
            if b"\0" in data:
                continue
            for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
                if MACHINE_PATH.search(line):
                    found.append(f"{os.path.relpath(fp, ROOT)}:{i}: {line.strip()[:120]}")
    assert not found, ("paths of one machine (make each an argument or an environment variable; tests "
                       "take interpreters from the py fixture, tests/conftest.py):\n" + "\n".join(found))
