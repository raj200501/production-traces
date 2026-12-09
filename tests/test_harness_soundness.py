"""Regression tests for silent-divergence holes found by the adversarial review of the harness:
every case here used to change a test outcome in a reconstruction without logging a hit."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import (PARTIAL_DATA_MANIFEST, SITECUSTOMIZE, GhostRepo, apply_patch_edits,
                             build_python_file, edit_known)


# the task environments run Python 3.9: the hooks must work there as well as here
_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _setup(tmp_path, lines, lengths, exists=None):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world(lines, lengths, set(exists if exists is not None else lines)).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, site, log, env


def _hits(log):
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


def test_hit_log_is_written_even_while_a_test_mocks_open(tmp_path, py):
    # pkg/config.py line 3 is unwitnessed: load() reaches a gap while open is a mock_open
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/config.py": {1: "def load(path):", 2: "    with open(path) as fh:", 4: "    return 1"}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/config.py": 4})
    (root / "t.py").write_text(
        "from unittest import mock\n"
        "from pkg import config\n"
        "m = mock.mock_open(read_data='x')\n"
        "with mock.patch('builtins.open', m):\n"
        "    try:\n"
        "        config.load('settings.yml')\n"
        "    except BaseException as ex:\n"
        "        assert type(ex).__name__ == '__GhostGap__', ex\n"
        "assert [c.args for c in m.call_args_list] == [('settings.yml',)], m.call_args_list\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    hits = _hits(log)
    assert len(hits) == 1 and hits[0].startswith("gap ") and hits[0].endswith("pkg/config.py:3")


def test_a_gap_reached_through_the_inline_stand_in_names_the_ghost_line(tmp_path, py):
    # a list element is unwitnessed: the fill is an inline __ghost_gap__(n) call inside the literal
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/colors.py": {1: "def palette():", 2: "    return [", 3: "        'red',",
                               5: "    ]"}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/colors.py": 5})
    (root / "t.py").write_text(
        "from pkg import colors\n"
        "try:\n    colors.palette()\nexcept BaseException:\n    pass\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    hits = _hits(log)
    assert hits and all(h.startswith("gap ") and "sitecustomize" not in h for h in hits), hits
    assert any(h.endswith("pkg/colors.py:4") for h in hits), hits


def test_a_child_interpreter_without_the_hooks_is_logged(tmp_path, py):
    lines = {"pkg/__init__.py": {1: ""}, "pkg/cli.py": {1: "print('hi')"}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/cli.py": 1})
    (root / "t.py").write_text(
        "import os, subprocess, sys\n"
        "subprocess.run([sys.executable, '-m', 'pkg.cli'], check=True)\n"                 # inherits
        "subprocess.run([sys.executable, '-S', '-m', 'pkg.cli'], check=True)\n"           # no site
        "subprocess.run([sys.executable, '-Wignore', '-I', '-c', 'pass'], check=True)\n"  # isolated
        "subprocess.run([sys.executable, '-m', 'pkg.cli'], env={'PATH': os.environ['PATH']},\n"
        "               check=True)\n"                                                    # cleaned
        "subprocess.run([sys.executable, '-c', 'pass', '-S'], check=True)\n"              # -S is argv\n"
        "subprocess.run(['true'], check=True)\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    kinds = [h.split(" ", 1)[0] for h in _hits(log)]
    assert kinds == ["child", "child", "child", "extproc"], _hits(log)


def test_patch_lines_whose_context_is_unknown_join_the_gap():
    # base lines 3-6 are a call whose opening line 2 is known but whose middle is not; the patch
    # rewrites the keyword line 4. Placed as a statement it would read `origin = (origin(),)` and
    # make `origin` local to the function. It must stay unknown instead.
    known = {1: "def cli(b):", 6: "    )", 7: "    return origin()"}
    hunks = [(3, 3, [(" ", "        a=1,"), ("-", "        origin=b,"), ("+", "        origin=origin(),"),
                     (" ", "        c=2,")])]
    new_known, total = edit_known(known, 7, hunks)
    assert total == 7 and 3 not in new_known and 4 not in new_known
    # with the line before the hunk known, the patch's context line is learned and the added line
    # after it is placed
    known2 = {**known, 2: "    send("}
    new_known2, _ = edit_known(known2, 7, hunks)
    assert new_known2[3] == "        a=1," and new_known2[4] == "        origin=origin(),"


def test_patched_keyword_line_inside_unwitnessed_call_does_not_shadow_a_global(tmp_path, py):
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/hb.py": {1: "def origin():", 2: "    return 'o'", 3: "def cli(slow):",
                           4: "    if not slow:", 5: "        return origin()", 6: "    send(",
                           11: "    )"}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/hb.py": 11})
    patch = ("diff --git a/pkg/hb.py b/pkg/hb.py\n--- a/pkg/hb.py\n+++ b/pkg/hb.py\n"
             "@@ -7,3 +7,3 @@\n         a=1,\n-        origin=None,\n+        origin=origin(),\n         c=2,\n")
    apply_patch_edits(str(root), patch)
    src = (root / "pkg/hb.py").read_text()
    compile(src, "hb.py", "exec")
    (root / "t.py").write_text("from pkg import hb\nassert hb.cli(False) == 'o'\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)


def test_a_patch_to_a_data_file_the_ghost_never_had_is_partial_data(tmp_path, py):
    lines = {"pkg/__init__.py": {1: ""}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1})
    patch = ("diff --git a/pkg/defaults.ini b/pkg/defaults.ini\n--- a/pkg/defaults.ini\n"
             "+++ b/pkg/defaults.ini\n@@ -3,1 +3,1 @@\n-timeout = 5\n+timeout = 10\n"
             "diff --git a/pkg/logo.png b/pkg/logo.png\nindex 1..2 100644\nGIT binary patch\nliteral 5\n"
             "zcmZ?wbhEHbWMp7uC}aSE\n\n")
    apply_patch_edits(str(root), patch)
    manifest = (root / PARTIAL_DATA_MANIFEST).read_text().split()
    assert "pkg/defaults.ini" in manifest and "pkg/logo.png" in manifest
    (root / "t.py").write_text("open('pkg/defaults.ini').read()\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert _hits(log) == ["datagap pkg/defaults.ini"]


def test_reading_a_reconstructed_module_as_text_is_a_data_gap_but_importing_it_is_not(tmp_path, py):
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/m.py": {1: "# Copyright 2024 Example", 2: "X = 1", 4: "Y = 2"},
             "pkg/full.py": {1: "Z = 3"}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": 4, "pkg/full.py": 1})
    (root / "t.py").write_text(
        "import linecache, traceback\n"
        "from pkg import m, full\n"
        "linecache.getline(m.__file__, 1)\n"
        "assert open('pkg/full.py').read() == 'Z = 3\\n'\n"
        "open('pkg/m.py').read()\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert _hits(log) == ["datagap pkg/m.py"]


def test_every_filled_ghost_compiles():
    # a window that resumes inside a method after a gap at class level: the witnessed `return`
    # must not end up outside a def (that only fails at import, with nothing logged)
    lines = {1: "import os", 9: "        return os.path.join(self.root, name)", 10: "",
             11: "    def exists(self, name):", 12: "        return os.path.exists(self.path(name))"}
    src, kind = build_python_file(lines, 12)
    assert kind == "filled"
    compile(src, "<ghost>", "exec", dont_inherit=True)


def test_the_generated_sitecustomize_compiles_and_a_broken_one_is_detectable(tmp_path, py):
    # site.py skips a sitecustomize that raises and only prints a line: the hooks are then gone
    # and nothing is logged, so the runner must recognize that line (HOOKFAIL_MARK)
    from ghostrepo.runner import HOOKFAIL_MARK, SITE_EXTRA
    for i, src in enumerate((SITECUSTOMIZE, SITECUSTOMIZE + SITE_EXTRA)):
        f = tmp_path / f"sc{i}.py"
        f.write_text(src)
        r = subprocess.run([py, "-W", "error", "-c", f"compile(open({str(f)!r}).read(), 'sc', 'exec')"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    site = tmp_path / "broken"
    site.mkdir()
    (site / "sitecustomize.py").write_text("raise RuntimeError('boom')\n")
    r = subprocess.run([py, "-c", "pass"], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(site)))
    assert HOOKFAIL_MARK in r.stdout + r.stderr


def test_a_gold_hunk_the_run_reached_discloses_the_base_lines_it_rewrote():
    from ghostrepo.ghost import rewritten_lines, split_patch_ops
    patch = ("diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n"
             "@@ -2,3 +2,4 @@\n a\n-b\n+B\n+B2\n c\n"
             "@@ -10,3 +11,3 @@\n x\n-y\n+Y\n z\n")
    hunks = split_patch_ops(patch)["m.py"]["hunks"]
    assert rewritten_lines(hunks, {3}) == {3}      # B (new line 3) replaced base line 3
    assert rewritten_lines(hunks, {12}) == {11}    # Y (new line 12) replaced base line 11
    assert rewritten_lines(hunks, {20}) == set()


def test_listing_a_directory_the_footprint_never_listed_is_a_dir_gap(tmp_path, py):
    from ghostrepo.ask import Oracle, requests_from_run
    from ghostrepo.footprint import access_facts
    real = ["pkg/__init__.py", "pkg/plugins/__init__.py", "pkg/plugins/a.py", "pkg/plugins/b.py",
            "pkg/data/x.txt"]
    facts = access_facts(["D pkg/plugins", "S pkg/data/x.txt", "pkg/__init__.py"], real, real)
    assert facts["complete_dirs"] == {"pkg/plugins"}
    assert {"pkg/plugins/a.py", "pkg/plugins/b.py", "pkg/data/x.txt"} <= facts["files_exist"]
    lines = {"pkg/__init__.py": {1: ""}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1})
    g = GhostRepo.from_world(lines, {"pkg/__init__.py": 1}, {"pkg/__init__.py"},
                             files_exist=facts["files_exist"], dirs_exist=facts["dirs_exist"],
                             complete_dirs=facts["complete_dirs"])
    g.write(str(root))
    (root / "t.py").write_text(
        "import os\n"
        "assert sorted(os.listdir('pkg/plugins')) == ['__init__.py', 'a.py', 'b.py'], os.listdir('pkg/plugins')\n"
        "os.listdir('pkg/data')\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    hits = _hits(log)
    assert hits == ["dirgap pkg/data"], hits
    reqs = requests_from_run(hits, [], str(root))
    assert reqs == [("dir", "pkg/data")]
    tree = tmp_path / "real"
    for p in real:
        (tree / p).parent.mkdir(parents=True, exist_ok=True)
        (tree / p).write_text("")
    assert Oracle(str(tree), real).listings(reqs) == {"pkg/data": ["pkg/data/x.txt"]}


def test_a_listing_made_while_a_module_imports_is_the_program_not_the_importer(tmp_path, py):
    # plugin discovery at import time: the frames above the listing belong to the import system,
    # but the frame that lists is the package's own code. pytest's own scans are not logged.
    lines = {"pkg/__init__.py": {1: "import os", 2: "HERE = os.path.dirname(__file__)",
                                 3: "PLUGINS = sorted(os.listdir(os.path.join(HERE, 'plugins')))"},
             "pkg/plugins/__init__.py": {1: ""}, "pkg/plugins/a.py": {1: "A = 1"}}
    root, site, log, env = _setup(tmp_path, lines, {p: len(d) for p, d in lines.items()})
    (root / "tests").mkdir()
    (root / "tests" / "test_p.py").write_text("import pkg\ndef test_p():\n    assert pkg.PLUGINS\n")
    r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_p.py"],
                       cwd=root, env=env, capture_output=True, text=True)
    if "No module named pytest" in r.stderr:
        pytest.skip("no pytest for " + py)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _hits(log) == ["dirgap pkg/plugins"], _hits(log)


def test_witnessed_lines_of_a_hidden_nested_def_do_not_change_the_function_around_them(tmp_path, py):
    # `def inner():` is hidden: its witnessed body lands under a gap opener in `outer`. Its
    # `yield` must not turn `outer` into a generator (calling it would then run nothing and
    # reach no gap), nor may its bindings become locals of `outer`.
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/m.py": {1: "def outer(xs):", 2: "    if not xs:", 3: "        return []",
                          5: "        for x in xs:", 6: "            yield x", 7: "    return list(inner())"}}
    root, site, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": 7})
    (root / "t.py").write_text(
        "import inspect\nfrom pkg import m\n"
        "assert not inspect.isgeneratorfunction(m.outer)\n"
        "assert m.outer([]) == []\n"
        "try:\n    m.outer([1])\nexcept BaseException as ex:\n    assert type(ex).__name__ == '__GhostGap__'\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert [h.rsplit("/", 1)[-1] for h in _hits(log)] == ["m.py:4"], _hits(log)
