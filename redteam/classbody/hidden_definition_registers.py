#!/usr/bin/env python3
"""Hidden class and def statements whose creation registers something (__init_subclass__ and metaclass registries, __subclasses__(), registering decorators, singledispatchmethod.register) are not effects to the facts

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
 'pkg/handlers.py': 'class Handler:\n'
                    '    registry = {}\n'
                    '\n'
                    '    def __init_subclass__(cls, **kw):\n'
                    '        super().__init_subclass__(**kw)\n'
                    '        Handler.registry[cls.kind] = cls\n'
                    '\n'
                    '\n'
                    'class JsonHandler(Handler):\n'
                    "    kind = 'json'\n"
                    '\n'
                    '\n'
                    'class XmlHandler(Handler):\n'
                    "    kind = 'xml'\n"
                    '\n'
                    '\n'
                    'def handler_for(kind):\n'
                    '    cls = Handler.registry.get(kind)\n'
                    '    return cls.__name__ if cls else None\n',
 'pkg/plugins.py': 'class Plugin:\n'
                   '    name = None\n'
                   '\n'
                   '\n'
                   'def available():\n'
                   '    return sorted(c.name for c in Plugin.__subclasses__())\n'
                   '\n'
                   '\n'
                   'class Gzip(Plugin):\n'
                   "    name = 'gzip'\n"
                   '\n'
                   '\n'
                   'class Bz2(Plugin):\n'
                   "    name = 'bz2'\n",
 'pkg/events.py': 'HANDLERS = {}\n'
                  '\n'
                  '\n'
                  'def on(event):\n'
                  '    def deco(fn):\n'
                  '        HANDLERS[event] = fn\n'
                  '        return fn\n'
                  '    return deco\n'
                  '\n'
                  '\n'
                  "@on('start')\n"
                  'def started():\n'
                  "    return 'started'\n"
                  '\n'
                  '\n'
                  "@on('stop')\n"
                  'def stopped():\n'
                  "    return 'stopped'\n"
                  '\n'
                  '\n'
                  'def dispatch(event):\n'
                  '    fn = HANDLERS.get(event)\n'
                  "    return fn() if fn else 'unhandled'\n",
 'pkg/render.py': 'from functools import singledispatchmethod\n'
                  '\n'
                  '\n'
                  'class Renderer:\n'
                  '    @singledispatchmethod\n'
                  '    def render(self, value):\n'
                  "        return '?'\n"
                  '\n'
                  '    @render.register\n'
                  '    def _(self, value: int):\n'
                  "        return 'int:%d' % value\n"}

# line numbers the trace never showed (contiguous runs, as outside 100-line windows); files not
# listed were seen whole
HIDDEN = {'pkg/events.py': [16, 17, 18],
 'pkg/handlers.py': [13, 14],
 'pkg/plugins.py': [13, 14],
 'pkg/render.py': [9, 10, 11]}

DRIVER = 'def show(label, f):\n    try:\n        r = f()\n    except Exception as ex:  # printed whole, so the post-hoc undef_out parser sees the message\n        r = type(ex).__name__ + ": " + str(ex)\n    print(label, "->", r)\n\n\nfrom pkg.handlers import Handler, handler_for\nshow(\'sorted(Handler.registry)  [__init_subclass__ registry]\', lambda: sorted(Handler.registry))\nshow("handler_for(\'xml\')", lambda: handler_for(\'xml\'))\nfrom pkg.plugins import available\nshow(\'available()  [__subclasses__() discovery]\', available)\nfrom pkg.events import dispatch\nshow("dispatch(\'stop\')  [registering decorator]", lambda: dispatch(\'stop\'))\nfrom pkg.render import Renderer\nshow(\'Renderer().render(3)  [singledispatchmethod.register]\', lambda: Renderer().render(3))\n'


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
