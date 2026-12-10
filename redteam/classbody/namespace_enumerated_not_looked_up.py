#!/usr/bin/env python3
"""Hidden class-level declarations consumed by machinery that enumerates the class namespace (dataclass, Enum/Flag, NamedTuple, metaclass/__set_name__ collection, __slots__, runtime Protocol) silently vanish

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
 'pkg/retry.py': 'from dataclasses import dataclass, field\n'
                 '\n'
                 '\n'
                 '@dataclass\n'
                 'class Retry:\n'
                 '    attempts: int = 3\n'
                 '    backoff: float = 0.5\n'
                 '    jitter: bool = False\n'
                 '    codes: list = field(default_factory=list)\n'
                 '\n'
                 '    def __post_init__(self):\n'
                 '        if self.attempts < 0:\n'
                 "            raise ValueError('attempts must be >= 0')\n"
                 '\n'
                 '    def delays(self):\n'
                 '        return [self.backoff * 2 ** i for i in range(self.attempts)]\n'
                 '\n'
                 '\n'
                 '@dataclass\n'
                 'class Endpoint:\n'
                 '    host: str\n'
                 '    port: int\n'
                 '    tls: bool = False\n',
 'pkg/status.py': 'import enum\n'
                  '\n'
                  '\n'
                  'class Status(enum.Enum):\n'
                  "    OK = 'ok'\n"
                  "    WARN = 'warn'\n"
                  "    ERROR = 'error'\n"
                  "    SKIPPED = 'skipped'\n"
                  '\n'
                  '\n'
                  'class Perm(enum.Flag):\n'
                  '    READ = 1\n'
                  '    WRITE = 2\n'
                  '    EXEC = 4\n'
                  '\n'
                  '\n'
                  'def parse(text):\n'
                  '    try:\n'
                  '        return Status(text)\n'
                  '    except ValueError:\n'
                  '        return None\n'
                  '\n'
                  '\n'
                  'def everything():\n'
                  '    out = Perm(0)\n'
                  '    for p in Perm:\n'
                  '        out |= p\n'
                  '    return out.value\n',
 'pkg/models.py': 'class Field:\n'
                  '    def __set_name__(self, owner, name):\n'
                  '        self.name = name\n'
                  '\n'
                  '\n'
                  'class ModelMeta(type):\n'
                  '    def __new__(mcs, name, bases, ns):\n'
                  '        cls = super().__new__(mcs, name, bases, ns)\n'
                  '        cls.fields = [k for k, v in ns.items() if isinstance(v, Field)]\n'
                  '        return cls\n'
                  '\n'
                  '\n'
                  'class Model(metaclass=ModelMeta):\n'
                  '    pass\n'
                  '\n'
                  '\n'
                  'class User(Model):\n'
                  '    id = Field()\n'
                  '    name = Field()\n'
                  '    email = Field()\n'
                  '    created = Field()\n',
 'pkg/records.py': 'from typing import NamedTuple\n'
                   '\n'
                   '\n'
                   'class Span(NamedTuple):\n'
                   '    start: int\n'
                   '    end: int\n'
                   "    label: str = ''\n",
 'pkg/node.py': 'class Node:\n'
                "    __slots__ = ('value', 'children')\n"
                '\n'
                '    def __init__(self, value):\n'
                '        self.value = value\n'
                '        self.children = []\n',
 'pkg/proto.py': 'from typing import Protocol, runtime_checkable\n'
                 '\n'
                 '\n'
                 '@runtime_checkable\n'
                 'class Closeable(Protocol):\n'
                 '    def close(self):\n'
                 '        ...\n'
                 '\n'
                 '    def flush(self):\n'
                 '        ...\n'
                 '\n'
                 '\n'
                 'def needs_closing(obj):\n'
                 '    return isinstance(obj, Closeable)\n'}

# line numbers the trace never showed (contiguous runs, as outside 100-line windows); files not
# listed were seen whole
HIDDEN = {'pkg/models.py': [20, 21],
 'pkg/node.py': [2],
 'pkg/proto.py': [9, 10],
 'pkg/records.py': [7],
 'pkg/retry.py': [8, 9, 10, 11, 12, 13, 22, 23],
 'pkg/status.py': [7, 8, 14]}

DRIVER = 'def show(label, f):\n    try:\n        r = f()\n    except Exception as ex:  # printed whole, so the post-hoc undef_out parser sees the message\n        r = type(ex).__name__ + ": " + str(ex)\n    print(label, "->", r)\n\n\nfrom dataclasses import asdict\nfrom pkg.retry import Retry, Endpoint\nshow(\'asdict(Retry())  [dataclass fields with defaults hidden]\', lambda: asdict(Retry()))\nshow(\'Retry(attempts=-1)  [hidden __post_init__ validation]\', lambda: Retry(attempts=-1))\nshow("Endpoint(\'h\', 443)  [annotation-only field hidden]", lambda: Endpoint(\'h\', 443))\nfrom pkg.status import Status, parse, everything\nshow(\'len(Status)  [Enum member hidden]\', lambda: len(Status))\nshow(\'[s.value for s in Status]\', lambda: [s.value for s in Status])\nshow("parse(\'error\')  [Status(value) lookup]", lambda: parse(\'error\'))\nshow("Status[\'SKIPPED\']", lambda: Status[\'SKIPPED\'])\nshow(\'everything()  [Flag member hidden]\', everything)\nfrom pkg.models import User\nshow(\'User.fields  [metaclass collects Field()s]\', lambda: User.fields)\nfrom pkg.records import Span\nshow(\'Span(1, 2)  [NamedTuple field hidden]\', lambda: Span(1, 2))\nshow("Span(1, 2, \'x\')", lambda: Span(1, 2, \'x\'))\nfrom pkg.node import Node\ndef extra():\n    n = Node(1)\n    n.parent = None\n    return \'attribute set\'\nshow(\'Node(1).parent = None  [__slots__ hidden]\', extra)\nfrom pkg.proto import needs_closing\nclass OnlyClose:\n    def close(self):\n        pass\nshow(\'needs_closing(OnlyClose())  [runtime Protocol member hidden]\', lambda: needs_closing(OnlyClose()))\n'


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
