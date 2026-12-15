"""Code that a program reads instead of running: the reader gets the gap filler in place of the real
code, and the filler never runs to log it. The trace saw `def norm2(x, y):` but not its body (a
coverage footprint lacks the body of a function that numba compiled, since it never ran as Python).
  (a) numba compiles norm2 from its bytecode and refuses the filler's `raise` (vector);
  (b) a source compiler (torch.jit.script, taichi) parses norm2's source from inspect.getsource;
  (c) a linter reads the module through tokenize.open (flake8 on flake8-bugbear).
The harness that ran the audit logged none of them. (a) needs numba in INTERPRETER.

Usage: python repro.py [INTERPRETER]"""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN
from ghostrepo.scope import scope_facts

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"

KERNELS = (
    "def norm2(x, y):\n"
    "    s = x * x\n"
    "    s += y * y\n"
    "    return s\n")
REAL = {"mypkg/__init__.py": "", "mypkg/kernels.py": KERNELS}
LINES = {"mypkg/__init__.py": {}, "mypkg/kernels.py": {1: "def norm2(x, y):"}}
LENGTHS = {"mypkg/__init__.py": 0, "mypkg/kernels.py": 4}
FACTS = {p: scope_facts(t) for p, t in REAL.items()}

SCRIPT = r'''
import ast, inspect, json, tokenize
from mypkg import kernels
out = {}
def probe(name, fn):
    try:
        out[name] = fn()
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__
try:
    import numba
except ImportError:
    numba = None
probe("numba.njit(norm2)(3, 4)", lambda: numba.njit(kernels.norm2)(3, 4) if numba else "no numba")
probe("statements in ast.parse(inspect.getsource(norm2))",
      lambda: [type(n).__name__ for n in ast.parse(inspect.getsource(kernels.norm2)).body[0].body])
def lint():
    with tokenize.open(kernels.__file__) as fh:
        return [t.string for t in tokenize.generate_tokens(fh.readline) if t.type == tokenize.NAME]
probe("names a linter reads through tokenize.open", lint)
print(json.dumps(out))
'''


def write_tree(root, files):
    for p, t in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write(t)


def run(root, env):
    with open(os.path.join(root, "probe_script.py"), "w") as fh:
        fh.write(SCRIPT)
    r = subprocess.run([PY, "probe_script.py"], cwd=root, env=env, capture_output=True, text=True)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"error": (r.stdout + r.stderr)[-1500:]}


def main():
    tmp = tempfile.mkdtemp(prefix="tmp_", dir=os.path.dirname(os.path.abspath(__file__)))
    try:
        real, ghost, site = (os.path.join(tmp, x) for x in ("real", "ghost", "site"))
        write_tree(real, REAL)
        os.makedirs(site)
        with open(os.path.join(site, "sitecustomize.py"), "w") as fh:
            fh.write(SITECUSTOMIZE + SITE_EXTRA)
        GhostRepo.from_world(LINES, LENGTHS, set(REAL), facts=FACTS).write(ghost)
        write_unknown_inits(ghost)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        log = os.path.join(tmp, "hits.log")
        rr = run(real, dict(base, PYTHONPATH=real, PYTHONDONTWRITEBYTECODE="1"))
        gr = run(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost]), GHOST_ROOT=ghost,
                             GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        print(json.dumps({"real": rr, "ghost": gr, "differs": rr != gr,
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY],
                          "python": PY}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
