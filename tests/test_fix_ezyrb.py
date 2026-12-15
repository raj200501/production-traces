"""Regression test for EZyRB's silent false rejects (mathLab__EZyRB-213, line-grain footprints): a
module with a hidden line pickled a model holding bound methods, and on Python 3.9 the C pickler
reduced them with a getattr it read from the dict of the module's builtins mapping, which held only
__import__. Nothing was logged."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo
from ghostrepo.scope import scope_facts

# the task environments run Python 3.9, where the interpreter reads these builtins from the dict
_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


MODEL = [
    "import pickle",                         # 1
    "",                                      # 2
    "LIMIT = 3",                             # 3  hidden
    "",                                      # 4
    "",                                      # 5
    "class Model:",                          # 6
    "    def __init__(self):",               # 7
    "        self.solver = self.solve",      # 8  a bound method, as EZyRB's POD keeps self._svd
    "",                                      # 9
    "    def solve(self):",                  # 10
    "        return 42",                     # 11
    "",                                      # 12
    "    def save(self, fname, full=True):",  # 13
    "        if not full:",                  # 14
    "            del self.solver",           # 15 hidden, never run: the module is partial
    "        with open(fname, 'wb') as fh:",  # 16
    "            pickle.dump(self, fh)",     # 17
    "",                                      # 18
    "    def dumps(self, obj):",             # 19
    "        return pickle.dumps(obj)",      # 20
    "",                                      # 21
    "    def reduce(self, obj):",            # 22
    "        return obj.__reduce__()",       # 23
    "",                                      # 24
    "    def codec(self):",                  # 25
    "        import json",                   # 26
    "        return json",                   # 27
    "",                                      # 28
    "",                                      # 29
    "def limit():",                          # 30
    "    return LIMIT",                      # 31
]

DRIVER = """\
import builtins, pickle
from unittest import mock
from pkg.model import Model, limit
m = Model()
m.save("m.pkl")
with open("m.pkl", "rb") as fh:
    assert pickle.load(fh).solver() == 42
# every builtin Python 3.9 reads from the frame's dict when it reduces: getattr for methods,
# iter and reversed for iterators
for obj in ([].append, str.upper, iter([1, 2]), reversed([1, 2]), iter(range(3)), iter({1: 2}), iter("ab")):
    pickle.loads(m.dumps(obj))
    assert m.reduce(obj)[0] in (getattr, iter, reversed), m.reduce(obj)
# an import statement reads __import__ from the dict too: a patched one is still seen
real_import, seen = builtins.__import__, []
def spy(name, *a, **k):
    seen.append(name)
    return real_import(name, *a, **k)
with mock.patch("builtins.__import__", spy):
    m.codec()
assert "json" in seen, seen
# a name only the hidden line binds is still missing, and the miss is logged
try:
    limit()
except NameError:
    pass
else:
    raise AssertionError("LIMIT resolved")
"""


def test_code_in_a_partial_module_pickles_methods_and_iterators(tmp_path, py):
    root, site, log = tmp_path / "root", tmp_path / "site", tmp_path / "hits.log"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    src = "\n".join(MODEL) + "\n"
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/model.py": {k: t for k, t in enumerate(MODEL, 1) if k not in (3, 15)}}
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/model.py": len(MODEL)}, set(lines),
                         facts={"pkg/model.py": scope_facts(src)}).write(str(root))
    assert (root / ".ghost_partial").read_text().split() == ["pkg/model.py"]
    (root / "t.py").write_text(DRIVER)
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    hits = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    assert hits == ["undef pkg/model.py:LIMIT"], hits
