#!/usr/bin/env python3
"""A hidden class-level definition that overrides an inherited name is never a miss: the ghost runs the inherited one

Self-contained repro (classbody red-team surface). It writes the real files into a temp dir, builds
the ghost the way the audit does (GhostRepo.from_world over the witnessed world: every line of each
file except HIDDEN, file lengths known as from a window header, static facts of the partial files
on, write_unknown_inits), runs DRIVER in both trees on the interpreter argv[1] (default python3), and
prints one JSON line. Hits: the hit log, plus the audit's post-hoc undef_out (runner.missing_names
over the run's output, runner.unresolved against the ghost tree), as scripts/dyn_run.py computes it.
The driver prints each outcome, exception messages included, to stdout, so the post-hoc parser sees
what a failing pytest summary would show.

REPRO_NOFACTS=1 builds the ghost without static facts (for comparison only).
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
FACTS = os.environ.get("REPRO_NOFACTS") != "1"

FILES = {'pkg/__init__.py': '',
 'pkg/base.py': 'import abc\n'
                '\n'
                '\n'
                'class Shape(abc.ABC):\n'
                '    sides = 0\n'
                '\n'
                '    @abc.abstractmethod\n'
                '    def area(self):\n'
                '        ...\n'
                '\n'
                '    def name(self):\n'
                "        return 'shape'\n"
                '\n'
                '    def describe(self):\n'
                "        return '%s/%d' % (self.name(), self.sides)\n"
                '\n'
                '\n'
                'class Handler:\n'
                '    def __init__(self, level=0):\n'
                '        self.level = level\n',
 'pkg/square.py': 'from pkg.base import Shape\n'
                  '\n'
                  '\n'
                  'class Square(Shape):\n'
                  '    """An axis-aligned square."""\n'
                  '    sides = 4\n'
                  '\n'
                  '    def name(self):\n'
                  "        return 'square'\n"
                  '\n'
                  '    def __init__(self, side):\n'
                  '        self.side = side\n'
                  '\n'
                  '    def area(self):\n'
                  '        return self.side ** 2\n'
                  '\n'
                  '    def __eq__(self, other):\n'
                  '        return isinstance(other, Square) and other.side == self.side\n'
                  '\n'
                  '    def __hash__(self):\n'
                  '        return hash(self.side)\n',
 'pkg/circle.py': 'from pkg.base import Shape\n'
                  '\n'
                  '\n'
                  'class Circle(Shape):\n'
                  '    def __init__(self, r):\n'
                  '        self.r = r\n'
                  '\n'
                  '    def name(self):\n'
                  "        return 'circle'\n"
                  '\n'
                  '    def area(self):\n'
                  '        return 3 * self.r ** 2\n',
 'pkg/exporters.py': 'import abc\n'
                     '\n'
                     '\n'
                     'class Exporter(abc.ABC):\n'
                     '    @abc.abstractmethod\n'
                     '    def write(self, rows):\n'
                     '        """Write rows."""\n'
                     '\n'
                     '    @abc.abstractmethod\n'
                     '    def close(self):\n'
                     '        """Release resources."""\n'
                     '\n'
                     '\n'
                     'class CsvExporter(Exporter):\n'
                     '    def write(self, rows):\n'
                     '        return len(rows)\n',
 'pkg/version.py': 'import functools\n'
                   '\n'
                   '\n'
                   '@functools.total_ordering\n'
                   'class Version:\n'
                   '    def __init__(self, text):\n'
                   "        self.parts = tuple(int(x) for x in text.split('.'))\n"
                   '\n'
                   '    def __eq__(self, other):\n'
                   '        return self.parts == other.parts\n'
                   '\n'
                   '    def __lt__(self, other):\n'
                   '        return self.parts < other.parts\n',
 'pkg/batch.py': 'class Batch:\n'
                 '    def __init__(self, items=()):\n'
                 '        self.items = list(items)\n'
                 '\n'
                 '    def first(self):\n'
                 '        return self.items[0] if self.items else None\n'
                 '\n'
                 '    def __len__(self):\n'
                 '        return len(self.items)\n'
                 '\n'
                 '    def __iter__(self):\n'
                 '        return iter(self.items)\n'
                 '\n'
                 '    def __enter__(self):\n'
                 '        return self\n'
                 '\n'
                 '    def __exit__(self, *exc):\n'
                 '        self.items.clear()\n',
 'pkg/handlers.py': 'from pkg.base import Handler\n'
                    '\n'
                    '\n'
                    'class FileHandler(Handler):\n'
                    '    """Writes records to a file."""\n'
                    '    def __init__(self, level=10):\n'
                    '        super().__init__(level)\n'
                    '\n'
                    '    def path(self):\n'
                    "        return 'log-%d.txt' % self.level\n",
 'pkg/commands.py': 'class Command:\n'
                    '    name = None\n'
                    '\n'
                    '    def run(self):\n'
                    '        return self.name\n'
                    '\n'
                    '    def __init_subclass__(cls, **kw):\n'
                    '        super().__init_subclass__(**kw)\n'
                    '        if not cls.name:\n'
                    "            raise TypeError('a command needs a name')\n"}

# line numbers the trace never showed (contiguous runs, as outside 100-line windows); files not
# listed were seen whole
HIDDEN = {'pkg/batch.py': [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
 'pkg/circle.py': [11, 12],
 'pkg/commands.py': [7, 8, 9, 10],
 'pkg/exporters.py': [9, 10, 11],
 'pkg/handlers.py': [6, 7],
 'pkg/square.py': [6, 7, 8, 9, 17, 18, 19, 20, 21],
 'pkg/version.py': [12, 13]}

DRIVER = 'def show(label, f):\n    try:\n        r = f()\n    except Exception as ex:  # printed whole, so the post-hoc undef_out parser sees the message\n        r = type(ex).__name__ + ": " + str(ex)\n    print(label, "->", r)\n\n\nimport importlib\nfrom pkg.square import Square\nshow(\'Square(2).describe()  [hidden method + attribute override]\', lambda: Square(2).describe())\nshow(\'Square(2) == Square(2)  [hidden __eq__]\', lambda: Square(2) == Square(2))\nshow(\'len({Square(2), Square(2)})  [hidden __hash__]\', lambda: len({Square(2), Square(2)}))\nfrom pkg.circle import Circle\nshow(\'Circle(1).describe()  [hidden implementation of an abstract method]\', lambda: Circle(1).describe())\nfrom pkg.exporters import CsvExporter\nshow(\'CsvExporter().write([1])  [hidden @abstractmethod in the base]\', lambda: CsvExporter().write([1]))\nshow(\'Version(1.2) < Version(1.10)  [total_ordering root hidden]\',\n     lambda: importlib.import_module(\'pkg.version\').Version(\'1.2\') < importlib.import_module(\'pkg.version\').Version(\'1.10\'))\nfrom pkg.batch import Batch\nshow(\'bool(Batch())  [hidden __len__]\', lambda: bool(Batch()))\nshow(\'list(Batch([1, 2]))  [hidden __iter__]\', lambda: list(Batch([1, 2])))\ndef use():\n    with Batch([1]) as b:\n        return b.first()\nshow(\'with Batch([1]) as b  [hidden __enter__/__exit__]\', use)\nfrom pkg.handlers import FileHandler\nshow(\'FileHandler().path()  [hidden __init__]\', lambda: FileHandler().path())\nfrom pkg.commands import Command\ndef define():\n    class Anonymous(Command):\n        pass\n    return \'accepted\'\nshow(\'class Anonymous(Command)  [hidden __init_subclass__ hook]\', define)\n'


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
            if FACTS and p.endswith(".py"):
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
