#!/usr/bin/env python3
"""A partial module's builtins mapping is read by the interpreter itself, without __getitem__

Self-contained repro (hooks red-team surface: what the harness's own startup hooks change). A module
with any hidden line is partial, and the loader runs it with a dict subclass as __builtins__ that
looks names up in the live builtins module (so that misses can be logged). CPython before 3.11.8
and 3.12.2 also reads some builtins straight from that dict: getattr when a method is reduced, iter
and reversed when an iterator is, __import__ for an import statement. Before the fix the dict held
only __import__, so the C pickler, called from the module's own code, failed on any object graph
holding a bound method (EZyRB's model: a POD that keeps self._svd, scipy's Rbf) with
"AttributeError: getattr", and nothing was logged. The mapping now holds a copy of the builtins.

It writes the real files into a temp dir, builds the ghost the way the audit does
(GhostRepo.from_world over the witnessed world: every line of each file except HIDDEN, file lengths
known, static facts of the partial files on, write_unknown_inits), runs DRIVER in both trees on the
interpreter argv[1] (default python3), and prints one JSON line. Hits: the hit log, plus the
audit's post-hoc undef_out (runner.missing_names over the run's output, runner.unresolved against
the ghost tree), as scripts/dyn_run.py computes it. Later CPython reads these builtins through
__getitem__, so only an older interpreter (the tasks' 3.9) can show the divergence; 3.11.18, 3.12.3
and 3.13 do not.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))  # read-only import of the harness
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits  # noqa: E402
from ghostrepo.runner import SIGNAL_ANY, SIGNAL_MAIN, missing_names, python_text, unresolved  # noqa: E402
from ghostrepo.scope import scope_facts  # noqa: E402

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"

FILES = {'pkg/__init__.py': '',
 'pkg/model.py': 'import pickle\n'
                 '\n'
                 '\n'
                 'class Model:\n'
                 '    def __init__(self):\n'
                 '        self.solver = self.solve\n'
                 '\n'
                 '    def solve(self):\n'
                 '        return 42\n'
                 '\n'
                 '    def save(self, fname, keep_solver=True):\n'
                 '        if not keep_solver:\n'
                 '            del self.solver\n'
                 "        with open(fname, 'wb') as fh:\n"
                 '            pickle.dump(self, fh)\n'
                 '\n'
                 '    def dumps(self, obj):\n'
                 '        return pickle.dumps(obj)\n'}

# line numbers the trace never showed (a branch the tests never take, as in EZyRB's save()); files
# not listed were seen whole
HIDDEN = {'pkg/model.py': [13]}

DRIVER = 'def show(label, f):\n    try:\n        r = f()\n    except Exception as ex:  # printed whole, so the post-hoc undef_out parser sees the message\n        r = type(ex).__name__ + ": " + str(ex)\n    print(label, "->", r)\n\n\nimport pickle\nfrom pkg.model import Model\nm = Model()\nshow(\'Model().save()  [pickle.dump of an object holding a bound method]\', lambda: m.save(\'m.pkl\'))\nshow(\'pickle.dumps([].append)  [a builtin method]\', lambda: len(m.dumps([].append)) > 0)\nshow(\'pickle.dumps(iter([1, 2]))  [a list iterator]\', lambda: len(m.dumps(iter([1, 2]))) > 0)\nshow(\'pickle.dumps(reversed([1, 2]))\', lambda: len(m.dumps(reversed([1, 2]))) > 0)\n'


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    tmp = tempfile.mkdtemp(prefix="run_", dir=here)
    try:
        real, ghost, site = (os.path.join(tmp, x) for x in ("real", "ghost", "site"))
        for d in (real, ghost, site):
            os.makedirs(d)
        with open(os.path.join(site, "sitecustomize.py"), "w") as fh:
            fh.write(SITECUSTOMIZE)
        lines, lengths, facts = {}, {}, {}
        for p, src in FILES.items():
            fp = os.path.join(real, p)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w") as fh:
                fh.write(src)
            rl = src.split("\n")[:-1] if src.endswith("\n") else src.split("\n")
            lines[p] = {i + 1: t for i, t in enumerate(rl) if i + 1 not in HIDDEN.get(p, ())}
            lengths[p] = len(rl)
            if p.endswith(".py"):
                f = scope_facts(src)
                if f is not None:
                    facts[p] = f
        GhostRepo.from_world(lines, lengths, set(FILES), facts=facts or None).write(ghost)
        write_unknown_inits(ghost)
        for d in (real, ghost):
            with open(os.path.join(d, "t_driver.py"), "w") as fh:
                fh.write(DRIVER)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        base.update(PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0")
        rr = subprocess.run([PY, "t_driver.py"], cwd=real, capture_output=True, text=True, timeout=300,
                            env=dict(base, PYTHONPATH=real))
        before = python_text(ghost)
        log = os.path.join(tmp, "hits.log")
        gr = subprocess.run([PY, "t_driver.py"], cwd=ghost, capture_output=True, text=True, timeout=300,
                            env=dict(base, PYTHONPATH=os.pathsep.join([site, ghost]), GHOST_ROOT=ghost,
                                     GHOST_HIT_LOG=log))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        tops = {x[:-3] if x.endswith(".py") else x for x in os.listdir(ghost) if not x.startswith(".")}
        hits += ["undef_out " + x for x in unresolved(ghost, missing_names(gr.stdout + gr.stderr), tops, before)]
        hits = [h.replace(ghost + os.sep, "") for h in hits]
        kinds = [h.split(" ", 1)[0] for h in hits]

        def outcome(r):
            o = {"rc": r.returncode, "stdout": r.stdout.strip().split("\n") if r.stdout.strip() else []}
            if r.returncode:
                o["stderr_tail"] = r.stderr.strip().split("\n")[-1:]
            return o

        print(json.dumps({"real": outcome(rr), "ghost": outcome(gr),
                          "differs": (rr.returncode, rr.stdout) != (gr.returncode, gr.stdout),
                          "main_hits": [h for h, k in zip(hits, kinds) if k in SIGNAL_MAIN],
                          "any_hits": [h for h, k in zip(hits, kinds) if k in SIGNAL_ANY]}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
