"""Regression test for EZyRB's silent false rejects (mathLab__EZyRB-213, line-grain footprints): a
module with a hidden line pickled a model holding bound methods, and on Python 3.9 the C pickler
reduced them with a getattr it read from the dict of the module's builtins mapping, which held only
__import__. Nothing was logged.

A review of the fix found more of the hooks' objects that the code under test sees: a copy of the
mapping, and of the partial loader, was rebuilt without __init__ (the mapping's deep copy wrote into
the live builtins, the loader's recursed), and the __import__ trampoline's frame took the place of
the importer in a warning issued at import with stacklevel=2."""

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
    "    def legacy(self):",                 # 29
    "        from pkg import legacy",        # 30 pkg.legacy warns at import, naming its importer
    "        return legacy",                 # 31
    "",                                      # 32
    "",                                      # 33
    "def limit():",                          # 34
    "    return LIMIT",                      # 35
]

LEGACY = ["import warnings", "warnings.warn('pkg.legacy is deprecated', FutureWarning, stacklevel=2)"]

DRIVER = """\
import builtins, copy, os, pickle, sys, warnings
from unittest import mock
import pkg, pkg.model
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
# what the interpreter reads from the dict, checked on any Python: the builtins themselves, and for
# __import__ a hop to the live one
b = vars(pkg.model)["__builtins__"]
assert [dict.get(b, k) for k in ("getattr", "iter", "reversed")] == [getattr, iter, reversed]
hop = dict.get(b, "__import__")
del seen[:]
with mock.patch("builtins.__import__", spy):
    hop("json")
assert seen == ["json"], seen
# a module that warns at import with stacklevel=2 names its importer, not the hop
def warned_at(load):
    sys.modules.pop("pkg.legacy", None)
    pkg.__dict__.pop("legacy", None)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        load()
    return [(os.path.basename(x.filename), x.lineno) for x in w]
assert warned_at(m.legacy) == [("model.py", 30)], warned_at(m.legacy)
assert [f for f, _ in warned_at(lambda: hop("pkg.legacy"))] == ["t.py"], warned_at(lambda: hop("pkg.legacy"))
# copied, deep-copied or pickled, the mapping is a plain dict of the builtins, as a real module's
# __builtins__ is, and the live builtins are left alone; the loader and the spec survive it too
before = dict(vars(builtins))
for c in (copy.copy(b), copy.deepcopy(b), pickle.loads(pickle.dumps(b))):
    assert type(c) is dict and c.keys() == before.keys() and c["len"] is len, type(c)
assert all(vars(builtins)[k] is v for k, v in before.items())
for obj in (pkg.model.__loader__, pkg.model.__spec__):
    for c in (copy.copy(obj), copy.deepcopy(obj), pickle.loads(pickle.dumps(obj))):
        assert c.name == "pkg.model", c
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
    lines = {"pkg/__init__.py": {1: ""}, "pkg/legacy.py": dict(enumerate(LEGACY, 1)),
             "pkg/model.py": {k: t for k, t in enumerate(MODEL, 1) if k not in (3, 15)}}
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/legacy.py": len(LEGACY), "pkg/model.py": len(MODEL)},
                         set(lines), facts={"pkg/model.py": scope_facts(src)}).write(str(root))
    assert (root / ".ghost_partial").read_text().split() == ["pkg/model.py"]
    (root / "t.py").write_text(DRIVER)
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    hits = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    assert hits == ["undef pkg/model.py:LIMIT"], hits
