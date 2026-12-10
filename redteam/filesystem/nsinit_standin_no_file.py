"""A package directory whose __init__.py the trace never saw is imported through
_GhostNamespaceLoader: a namespace module with no __file__, spec.origin None, and a loader that
neither importlib.resources nor pkgutil recognises. Locating the package's own files then fails
(pkg.__file__ AttributeError, inspect.getfile TypeError, importlib.resources.files(pkg) TypeError on
3.9 and an "orphan path" on 3.13, pkgutil.get_data -> None) and nothing is logged: the stand-in's
__getattr__ logs missing names but skips dunders other than __all__/__version__ and the like, and
importing the stand-in logs nothing. The README promises that such a package's missing names are
logged.

Usage: python repro.py [INTERPRETER]"""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN
from ghostrepo.scope import scope_facts

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"

REAL = {
    "mypkg/__init__.py": "__version__ = '1.0'\n",
    "mypkg/schema.py": (
        "import importlib.resources\n"
        "import json\n"
        "\n"
        "\n"
        "def load():\n"
        "    return json.loads(importlib.resources.files(__package__).joinpath('schema.json').read_text())\n"),
    "mypkg/schema.json": '{"type": "object"}\n',
    # verifier, given whole: locates its data next to the package, a common idiom
    "tests/test_schema.py": (
        "import os\n"
        "import mypkg\n"
        "DATA = os.path.join(os.path.dirname(mypkg.__file__), 'schema.json')\n"),
}
VERIFIER = ["tests/test_schema.py"]
# what the trace witnessed: `find_file schema.py`, `open mypkg/schema.py`, `cat mypkg/schema.json`;
# it never listed mypkg/ or opened mypkg/__init__.py
LINES = {"mypkg/schema.py": {i + 1: t for i, t in enumerate(REAL["mypkg/schema.py"].split("\n")[:-1])},
         "mypkg/schema.json": {1: '{"type": "object"}'}}
LENGTHS = {"mypkg/schema.py": 6, "mypkg/schema.json": 1}
EXISTS = set(LINES)
FACTS = {p: scope_facts(t) for p, t in REAL.items() if p.endswith(".py")}

SCRIPT = r'''
import inspect, json, os, pkgutil, sys
sys.path.insert(0, "tests")
out = {}
def probe(name, fn):
    try:
        out[name] = fn()
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__ + ": " + str(ex)[:50]
probe("tests/test_schema.py imports", lambda: os.path.relpath(__import__("test_schema").DATA))
import mypkg
from mypkg import schema
probe("os.path.dirname(mypkg.__file__)", lambda: os.path.relpath(os.path.dirname(mypkg.__file__)))
probe("inspect.getfile(mypkg)", lambda: os.path.relpath(inspect.getfile(mypkg)))
probe("schema.load() [importlib.resources.files(__package__)]", schema.load)
probe("pkgutil.get_data('mypkg', 'schema.json')", lambda: str(pkgutil.get_data("mypkg", "schema.json")))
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
        GhostRepo.from_world(LINES, LENGTHS, EXISTS, facts=FACTS).write(ghost)
        write_tree(ghost, {p: REAL[p] for p in VERIFIER})
        nsdirs = write_unknown_inits(ghost)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        log = os.path.join(tmp, "hits.log")
        rr = run(real, dict(base, PYTHONPATH=real, PYTHONDONTWRITEBYTECODE="1"))
        gr = run(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost]), GHOST_ROOT=ghost,
                             GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        print(json.dumps({"real": rr, "ghost": gr, "differs": rr != gr,
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY],
                          "nsdirs_manifest": nsdirs, "python": PY}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
