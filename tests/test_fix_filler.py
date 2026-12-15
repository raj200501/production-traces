"""The gap filler must not make witnessed definitions disappear: the indentation profile bounds a
gap's fill (a fill that needs fewer lines gives up fewer witnessed ones), and a witnessed def,
class or decorator line outside a function is never given up silently."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, build_python_file
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _lines(real: str) -> list[str]:
    return real.split("\n")[:-1] if real.endswith("\n") else real.split("\n")


def _known(real: str, hidden: set) -> dict:
    return {i + 1: t for i, t in enumerate(_lines(real)) if i + 1 not in hidden}


def _ghost(tmp_path, real: str, hidden: set, with_facts: bool = True, path: str = "pkg/m.py"):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/__init__.py": {1: ""}, path: _known(real, hidden)}
    lengths = {"pkg/__init__.py": 1, path: len(_lines(real))}
    facts = {path: scope_facts(real)} if with_facts else None
    GhostRepo.from_world(lines, lengths, set(lines), facts=facts).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _run(py, root, env, script):
    (root / "t.py").write_text(script)
    return subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)


def _hits(log):
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


# The audit's yamlsettings task: the last line of a method that ends in a loop around an open try
# is hidden, and the next method's def follows. Closing the try and the loop as well as the method
# took three lines where the gap had one, so the filler gave up the def: ``load`` was missing from
# the class and every test calling it failed with an AttributeError that nothing logged.
REGISTRY = ("class Registry(object):\n"                  # 1
            "    def _load_first(self, uris):\n"          # 2
            "        for uri in uris:\n"                  # 3
            "            try:\n"                          # 4
            "                return self.fetch(uri)\n"    # 5
            "            except KeyError:\n"              # 6
            "                pass\n"                      # 7
            "\n"                                          # 8
            "        raise IOError('unable to load')\n"   # 9 hidden
            "\n"                                          # 10
            "    def load(self, uris):\n"                 # 11
            "        return self._load_first(uris)\n"     # 12
            "\n"                                          # 13
            "    def fetch(self, uri):\n"                 # 14
            "        return {'a': 1}[uri]\n")             # 15


def test_the_profile_bounds_the_closers_of_a_one_line_gap():
    """With the profile, the hidden line is known to sit in the method body: the try and the loop
    end as witnessed (nothing hidden sits in them), so one ``raise`` at the method body is the
    whole fill and every witnessed line stays."""
    known = _known(REGISTRY, {9})
    src, kind = build_python_file(known, 15, scope_facts(REGISTRY)["indent"])
    assert kind == "filled" and build_python_file.last_kept_lines == sorted(known)
    assert src.split("\n")[8] == "        raise __GhostGap__(9)"


def test_a_method_after_a_hidden_method_tail_stays_callable_and_the_gap_is_loud(tmp_path, py):
    root, log, env = _ghost(tmp_path, REGISTRY, {9})
    r = _run(py, root, env, "from pkg.m import Registry\n"
                            "print(Registry().load(['b', 'a']))\n"
                            "Registry().load(['b'])\n")
    assert r.stdout.split("\n")[0] == "1", r.stderr
    assert "__GhostGap__" in r.stderr and "AttributeError" not in r.stderr
    assert any(h.startswith("gap ") for h in _hits(log)), _hits(log)


def test_a_profile_that_does_not_fit_the_open_blocks_bounds_nothing():
    """A profile low that is no open block's width (the prefix's blocks are not the real file's)
    falls back to closing every open block."""
    from ghostrepo.ghost import _reach
    levels = [[0, "module", False], [4, "def", False], [8, "loop", False], [12, "try", False]]
    assert _reach([8, 12, 4], levels) == {8, 4}
    assert _reach([6], levels) is None


# The audit's RayTracing and pyTenable tasks: a tab-indented file whose profile counted a tab as
# one column (the filler counts 8), and space-indented files with a few docstring lines that start
# with a tab, which switched every fill to tabs. Both made fills Python rejects; the repair that
# followed gave up hundreds of witnessed lines, definitions among them.
TABBED = ("class Axicon(object):\n"           # 1
          "\tdef __init__(self, alpha):\n"     # 2
          "\t\tself.alpha = alpha\n"           # 3
          "\t\tif alpha > 1:\n"                # 4
          "\t\t\talpha = 1\n"                  # 5 hidden
          "\t\tself.n = 1.5\n"                 # 6
          "\n"                                 # 7
          "\tdef deviation(self):\n"           # 8
          "\t\treturn self.alpha * self.n\n")  # 9

DOCTAB = ("def area(w, h):\n"                  # 1
          '    """Area of a rectangle.\n'       # 2
          "\n"                                  # 3
          "\tw: width\n"                        # 4 a docstring line that starts with a tab
          "\th: height\n"                       # 5
          '    """\n'                           # 6
          "    if w < 0:\n"                     # 7
          "        raise ValueError(w)\n"       # 8 hidden
          "    return w * h\n")                 # 9


def test_the_profile_counts_a_tab_as_the_filler_does():
    assert scope_facts(TABBED)["indent"][:6] == [0, 8, 16, 16, 24, 16]
    known = _known(TABBED, {5})
    src, kind = build_python_file(known, 9, scope_facts(TABBED)["indent"])
    assert kind == "filled" and build_python_file.last_kept_lines == sorted(known)
    assert src.split("\n")[4] == "\t\t\traise __GhostGap__(5)"


@pytest.mark.parametrize("with_profile", [True, False])
def test_tab_led_docstring_lines_leave_a_space_indented_file_spaces(with_profile):
    known = _known(DOCTAB, {8})
    src, kind = build_python_file(known, 9, scope_facts(DOCTAB)["indent"] if with_profile else None)
    assert kind == "filled" and build_python_file.last_kept_lines == sorted(known)
    assert src.split("\n")[7] == "        raise __GhostGap__(8)"
