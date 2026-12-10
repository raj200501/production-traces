"""pytest decides how to import a test module by probing for __init__.py files (Path.is_file, an
unaudited stat). A test that sits in a package directory not named tests/ (here mypkg/auto/,
like submitit/auto/test_auto.py) has a non-verifier __init__.py that a trace rarely sees, so in the
reconstruction pytest imports it as a top-level module and its relative import fails at
collection. The harness's fix for this case (``nsinit``: log an unknown-__init__ directory that
lands on sys.path) only runs inside a meta-path finder, which never sees this import: pytest's
assertion-rewriting hook claims test modules first, and the relative import fails before any
other import. Nothing is logged at any tier.

Usage: python repro.py [INTERPRETER] [EXTRA_SITE_PACKAGES]  (pytest must be importable; for the
task interpreter, 3.9, pass a site-packages directory holding pytest as the second argument)."""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN
from ghostrepo.scope import scope_facts

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"
EXTRA = sys.argv[2] if len(sys.argv) > 2 else ""

# mypkg/core.py: 130 lines; the trace's `open mypkg/core.py` showed the first 100
core = ["import math", "", "", "def scale(x):", "    return 2 * x", ""]
while len(core) < 100:
    k = len(core)
    core += ["", f"def f{k}(x):", f"    return x + {k}"]
core = core[:100]
while len(core) < 130:
    k = len(core)
    core += ["", f"def g{k}(x):", f"    return math.sqrt(x) + {k}"]
core = core[:130]
CORE = "\n".join(core) + "\n"
REAL = {
    "mypkg/__init__.py": "from .core import scale\n",
    "mypkg/core.py": CORE,
    "mypkg/auto/__init__.py": "",
    "mypkg/auto/runner.py": "from ..core import scale\n\n\ndef run(x):\n    return scale(x) + 1\n",
    # verifier: test files are given whole to every reconstruction
    "mypkg/auto/test_runner.py": "import pytest\n\nfrom .runner import run\n\n\ndef test_run():\n    assert run(2) == 5\n",
}
VERIFIER = ["mypkg/auto/test_runner.py"]
# what the trace witnessed: `find_file runner.py`, `open mypkg/auto/runner.py`, `open mypkg/core.py`
# (lines 1-100 of 130); it never listed mypkg/ or mypkg/auto/, so neither __init__.py is known
LINES = {"mypkg/auto/runner.py": {i + 1: t for i, t in enumerate(REAL["mypkg/auto/runner.py"].split("\n")[:-1])},
         "mypkg/core.py": {i + 1: t for i, t in enumerate(core) if i + 1 <= 100}}
LENGTHS = {"mypkg/auto/runner.py": 5, "mypkg/core.py": 130}
EXISTS = {"mypkg/auto/runner.py", "mypkg/core.py"}
FACTS = {p: scope_facts(t) for p, t in REAL.items() if p.endswith(".py")}


def write_tree(root, files):
    for p, t in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write(t)


def run_pytest(root, env):
    r = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", "mypkg/auto/test_runner.py"],
                       cwd=root, env=env, capture_output=True, text=True)
    out = r.stdout + r.stderr
    if "No module named pytest" in out:
        print(json.dumps({"error": "pytest is not importable for " + PY + "; pass a site-packages dir"}))
        sys.exit(2)
    line = "1 passed" if "1 passed" in out else ("collection error: " + next(
        (ln.strip() for ln in out.splitlines() if ln.startswith("E ") and "Error" in ln), "?"))
    return {"rc": r.returncode, "outcome": line}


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
        extra = [EXTRA] if EXTRA else []
        log = os.path.join(tmp, "hits.log")
        r_real = run_pytest(real, dict(base, PYTHONPATH=os.pathsep.join([real] + extra), PYTHONDONTWRITEBYTECODE="1"))
        r_ghost = run_pytest(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost] + extra), GHOST_ROOT=ghost,
                                         GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        print(json.dumps({"real": r_real, "ghost": r_ghost, "differs": r_real != r_ghost,
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY],
                          "nsdirs_manifest": nsdirs, "python": PY}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
