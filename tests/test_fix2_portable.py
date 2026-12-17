"""Portability, before the public release: nothing in the code, the scripts or the tests names a path
of the machine they were written on. The task interpreter is a version request, by default the
audit's CPython 3.9.25, that uv resolves among its own CPython builds whatever uv's own settings
prefer, never a python3.9 that happens to be on PATH; uv comes from GHOST_UV or PATH, and without it
the audit stops before its first task saying what to install; each task's result records the
interpreter's version, and the analyses warn when a run's tasks ran on different ones; the tests
find their CPython 3.9 or skip its cases with the reason, in any of pytest's import modes."""

import json
import os
import pickle
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from _pythons import find_python39, is_cpython39  # noqa: E402
from ghostrepo import runner  # noqa: E402
from ghostrepo.runner import TaskEnv  # noqa: E402

try:
    UV, NO_UV = runner.uv(), ""
except RuntimeError as ex:  # not installed, or GHOST_UV names no executable
    UV, NO_UV = None, str(ex)
PY39 = find_python39()[0]
needs_uv = pytest.mark.skipif(not UV, reason=NO_UV)
VERSION = "import sys; print(' '.join(sys.version.split()))"
AUDIT_PY = "cpython@3.9.25"  # the interpreter the audit ran, GHOST_PY's default
# uv's own settings for which Pythons a version request may take: the first three let it take a
# python3.9 on PATH, the last requires uv's builds as task environments do. uv refuses the flag that
# says so beside some of them.
UV_SETTINGS = (("UV_NO_MANAGED_PYTHON", "1"), ("UV_PYTHON_PREFERENCE", "only-system"),
               ("UV_PYTHON_PREFERENCE", "system"), ("UV_MANAGED_PYTHON", "1"))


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

    # the audit's own build, not whichever 3.9 uv happens to have
    assert py(_clean_env()) == AUDIT_PY
    assert py(_clean_env(GHOST_PY="/opt/py/bin/python3.9")) == "/opt/py/bin/python3.9"


def _fake_uv(directory) -> str:
    directory.mkdir(parents=True)
    (directory / "uv").write_text("#!/bin/sh\nexit 1\n")
    (directory / "uv").chmod(0o755)
    return str(directory / "uv")


def test_uv_comes_from_GHOST_UV_then_PATH_and_without_it_the_error_says_what_to_install(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    _fake_uv(bin_dir)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("GHOST_UV", _fake_uv(tmp_path / "opt" / "uv" / "bin"))
    assert runner.uv() == str(tmp_path / "opt" / "uv" / "bin" / "uv")
    monkeypatch.delenv("GHOST_UV")
    assert runner.uv() == str(bin_dir / "uv")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    with pytest.raises(RuntimeError, match=r"uv not found.* Install it \(https://docs\.astral\.sh/uv/.*GHOST_UV"):
        runner.uv()
    # building an environment says so too, instead of running None
    with pytest.raises(RuntimeError, match="uv not found"):
        TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD").install()


def test_a_GHOST_UV_that_names_no_executable_says_so_and_a_relative_one_is_made_absolute(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    for named in (str(tmp_path / "missing" / "uv"), str(tmp_path), "uv"):  # a file, a directory, a command
        monkeypatch.setenv("GHOST_UV", named)
        with pytest.raises(RuntimeError, match=rf"^GHOST_UV={re.escape(named)} is not an executable: set it to "
                                               r"uv's path, or unset it to use the uv on PATH\.$"):
            runner.uv()
        # not a FileNotFoundError from deep inside the install
        with pytest.raises(RuntimeError, match="is not an executable"):
            TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD").install()
    _fake_uv(tmp_path / "tools")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GHOST_UV", os.path.join("tools", "uv"))  # installs run in the checkout, elsewhere
    assert runner.uv() == str(tmp_path / "tools" / "uv")
    monkeypatch.setenv("PATH", str(tmp_path / "tools"))
    monkeypatch.setenv("GHOST_UV", "uv")
    assert runner.uv() == str(tmp_path / "tools" / "uv")


def _one_task(tmp_path):
    # a task the audit would record as failed (no repository either), and once recorded, never rerun
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "order.json").write_text(json.dumps(["o__r-1"]))
    with open(tasks / "o__r-1.pkl", "wb") as fh:
        pickle.dump({"meta": {"instance_id": "o__r-1", "repo": "o/r", "base_commit": "HEAD"}, "trajs": []}, fh)
    return tasks


def test_the_audit_stops_before_its_first_task_without_uv(tmp_path):
    tasks, out = _one_task(tmp_path), tmp_path / "out"
    env = _clean_env(PATH=str(tmp_path / "nothing"), GHOST_WORK=str(tmp_path / "work"),
                     GHOST_REPOS=str(tmp_path / "repos"))
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "dyn_run.py"), str(tasks), str(out),
                        "--workers", "1"], env=env, capture_output=True, text=True)
    assert p.returncode != 0
    assert "uv not found" in p.stderr and "GHOST_UV" in p.stderr, p.stderr
    assert not (out / "o__r-1.json").exists()


@pytest.mark.parametrize("script", ["dyn_run", "ask_run"])
def test_the_audit_stops_before_its_first_task_when_GHOST_UV_names_no_executable(tmp_path, script):
    tasks, out = _one_task(tmp_path), tmp_path / "out"
    missing = str(tmp_path / "missing" / "uv")
    env = _clean_env(GHOST_UV=missing, GHOST_WORK=str(tmp_path / "work"), GHOST_ASK_WORK=str(tmp_path / "work"),
                     GHOST_REPOS=str(tmp_path / "repos"))
    args = [str(tasks), str(out)] if script == "dyn_run" else [str(tasks), str(tmp_path / "audit"), str(out)]
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", f"{script}.py"), *args, "--workers", "1"],
                       env=env, capture_output=True, text=True)
    assert p.returncode != 0
    assert p.stderr.splitlines()[-1:] == [f"{script}: GHOST_UV={missing} is not an executable: set it to uv's "
                                          "path, or unset it to use the uv on PATH."], p.stderr
    assert "Traceback" not in p.stderr
    assert not (out / "o__r-1.json").exists()


def _no_managed_python(monkeypatch, tmp_path):
    """This machine as one where uv manages no Python and downloads none, with only ``PATH``, and
    uv's own preference (no setting, no configuration file)."""
    for k in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_PYTHON") + runner.UV_PYTHON_SETTINGS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("UV_NO_CONFIG", "1")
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
    r = subprocess.run([UV, "venv", "-q", "-p", "3.9", str(tmp_path / "v")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert not env.make_venv() and not os.path.exists(env.py)
    assert "managed installations" in "\n".join(env.log)
    assert not env.install()
    # the audit's check stops there, with uv's reason
    with pytest.raises(RuntimeError, match=r"(?s)GHOST_PY=3\.9: venv failed: .*managed installations"):
        runner.task_python()
    # nor when uv's own settings would take it (or would require uv's builds too, which uv refuses
    # beside a flag that says so)
    for i, (k, v) in enumerate(UV_SETTINGS):
        with monkeypatch.context() as m:
            m.setenv(k, v)
            env = TaskEnv(str(tmp_path / f"work{i}"), "unused.git", "HEAD")
            assert not env.make_venv() and not os.path.exists(env.py)
            assert "managed installations" in "\n".join(env.log), (k, v, env.log)


@needs_uv
def test_a_task_environment_gets_uvs_cpython_and_says_which(tmp_path, monkeypatch):
    for k in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_PYTHON", "UV_NO_CONFIG") + runner.UV_PYTHON_SETTINGS:
        monkeypatch.delenv(k, raising=False)
    managed = subprocess.run([UV, "python", "find", "--managed-python", AUDIT_PY], capture_output=True, text=True)
    if managed.returncode != 0:
        pytest.skip(f"uv manages no {AUDIT_PY} here (uv python install {AUDIT_PY})")
    want = subprocess.run([managed.stdout.strip(), "-c", VERSION], capture_output=True, text=True).stdout.strip()
    monkeypatch.setattr(runner, "PY", AUDIT_PY)
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert env.make_venv()
    assert want.startswith("3.9.25 ") and env.python_version() == want
    assert runner.task_python() == want
    # whatever uv's own settings prefer: uv refuses its flag beside some of them, which stopped the audit
    (tmp_path / "uv.toml").write_text('python-preference = "only-system"\n')
    for i, (k, v) in enumerate(UV_SETTINGS + (("UV_CONFIG_FILE", str(tmp_path / "uv.toml")),)):
        with monkeypatch.context() as m:
            m.setenv(k, v)
            env = TaskEnv(str(tmp_path / f"work{i}"), "unused.git", "HEAD")
            assert env.make_venv(), (k, v, env.log)
            assert env.python_version() == want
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


@pytest.mark.parametrize("mode", ["prepend", "append", "importlib"])
def test_the_tests_and_their_helpers_import_in_every_import_mode(mode):
    # importlib does not put a test's directory on sys.path, where conftest.py finds tests/_pythons.py
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTHONPATH")}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--import-mode={mode}",
                        __file__, "-k", "test_the_py_fixture_is_this_python_and_a_cpython39"],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr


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


def _results(out, pythons) -> str:
    """An audit's output directory whose finished tasks ran on these interpreters (None: a result
    written before dyn_run recorded it)."""
    out.mkdir()
    for i, py in enumerate(pythons):
        t = {"instance_id": f"o__r-{i}", "repo": "o/r", "stage": "done", "candidates": [], "REQ_F2P": [],
             "REQ_P2P": [], "regimes": {}}
        if py:
            t["python"] = py
        (out / f"o__r-{i}.json").write_text(json.dumps(t))
    return str(out)


def test_the_analyses_show_the_interpreters_a_run_used_and_warn_when_they_differ(tmp_path):
    new = "3.9.25 (main, Oct 31 2025, 23:00:23) [Clang 21.1.4 ]"
    old = "3.9.18 (main, Feb 25 2024, 04:21:36) [Clang 17.0.6 ]"
    one, two = _results(tmp_path / "one", [new, new, None]), _results(tmp_path / "two", [new, old, new])

    def run(script, *args):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", script), *args], cwd=tmp_path,
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        return p

    def warning(what, n_new):
        return f"WARNING: {what} ran on 2 interpreters (see GHOST_PY): 1 on {old}; {n_new} on {new}"

    p = run("analyze_dyn.py", one, str(tmp_path / "one.json"))
    assert "WARNING" not in p.stderr  # an unrecorded one may be any
    assert json.load(open(tmp_path / "one.json"))["task_interpreters"] == {new: 2, "unrecorded": 1}
    p = run("analyze_dyn.py", two, str(tmp_path / "two.json"))
    assert p.stderr.splitlines() == [warning("the graded tasks", 2)]
    assert json.load(open(tmp_path / "two.json"))["task_interpreters"] == {new: 2, old: 1}
    p = run("compare_runs.py", one, one)
    counts = {new: 2, "unrecorded": 1}
    assert p.stdout.splitlines()[0] == f"interpreters: a {counts}, b {counts}"
    assert "WARNING" not in p.stderr
    p = run("compare_runs.py", one, two)
    assert p.stderr.splitlines() == [warning("the compared tasks", 4)]
    p = run("heldout_report.py", one, two, "--json", str(tmp_path / "report.json"))
    assert p.stderr.splitlines() == [warning("the graded tasks", 4)]
    assert f"interpreters: {{{new!r}: 2, {old!r}: 1}}" in p.stdout.splitlines()
    assert [r["tasks"]["interpreters"] for r in json.load(open(tmp_path / "report.json"))] == [
        {new: 2, "unrecorded": 1}, {new: 2, old: 1}]


# a home directory, the scratch directories of the sessions that wrote this code
MACHINE_PATH = re.compile(r"/root/|/home/\w|/Users/\w|/tmp/claude|scratchpad")


def test_nothing_names_a_path_of_the_machine_it_was_written_on():
    found = []
    for top in ("ghostrepo", "scripts", "tests", "examples", "redteam", "docs", "results", "README.md", "pytest.ini"):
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
