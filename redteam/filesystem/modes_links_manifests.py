"""What a world cannot say about a file, and what the reconstruction adds to the root, with no signal:
 (a) a trace shows no modes, so a script the trace showed whole is written without its execute
     bit: `os.access(..., X_OK)` answers False where the real checkout answers True (running it
     logs `pathgap`, but a probe of the bit is no audit event);
 (b) a trace shows no links, so a tracked link the trace read through (`cat data/current.txt`) is
     written as a plain file with what it showed: `os.path.islink` and `realpath` answer for a file;
 (c) the reconstruction keeps its manifests (`.ghost_*`) in its root, so where the root is known
     whole (the trace ran `ls` there) a listing of the root shows them, and nothing is logged.
A verifier footprint's regimes copy whole, bytes, mode and link as they are, every file its run
touched, and give the files they make the checkout's execute bits (b3a7b85, 8f9b81f); (c) holds
in every regime but the whole-repository control, whose listings are not counted.

Usage: python repro.py [INTERPRETER]"""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"

REAL = {
    "mypkg/__init__.py": "",
    "bin/run.sh": "#!/bin/sh\necho ok\n",     # executable in the checkout
    "data/v2.txt": "two\n",                   # data/current.txt -> v2.txt, a tracked link
}
# what the trace witnessed: `ls` (bin data mypkg), `ls bin` (run.sh), `ls data` (current.txt v2.txt),
# `cat bin/run.sh`, `cat data/current.txt` (two), `cat mypkg/__init__.py` (empty)
LINES = {"bin/run.sh": {1: "#!/bin/sh", 2: "echo ok"}, "data/current.txt": {1: "two"}, "mypkg/__init__.py": {}}
LENGTHS = {"bin/run.sh": 2, "data/current.txt": 1, "mypkg/__init__.py": 0}
EXISTS = {"bin", "data", "mypkg", "bin/run.sh", "data/current.txt", "data/v2.txt", "mypkg/__init__.py"}
COMPLETE = {".", "bin", "data", "mypkg"}

SCRIPT = r'''
import json, os
out = {
    "os.access('bin/run.sh', X_OK)": os.access("bin/run.sh", os.X_OK),
    "os.path.islink('data/current.txt')": os.path.islink("data/current.txt"),
    "realpath('data/current.txt')": os.path.basename(os.path.realpath("data/current.txt")),
    "sorted(os.listdir('.'))": sorted(x for x in os.listdir(".") if x != "probe_script.py"),
}
print(json.dumps(out))
'''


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
        for p, t in REAL.items():
            f = os.path.join(real, p)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as fh:
                fh.write(t)
        os.chmod(os.path.join(real, "bin/run.sh"), 0o755)
        os.symlink("v2.txt", os.path.join(real, "data/current.txt"))
        os.makedirs(site)
        with open(os.path.join(site, "sitecustomize.py"), "w") as fh:
            fh.write(SITECUSTOMIZE + SITE_EXTRA)
        GhostRepo.from_world(LINES, LENGTHS, EXISTS, files_exist=set(REAL) | {"data/current.txt"},
                             dirs_exist={"bin", "data", "mypkg"}, complete_dirs=COMPLETE).write(ghost)
        write_unknown_inits(ghost)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        log = os.path.join(tmp, "hits.log")
        rr = run(real, dict(base, PYTHONPATH=real, PYTHONDONTWRITEBYTECODE="1"))
        gr = run(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost]), GHOST_ROOT=ghost,
                             GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        print(json.dumps({"real": rr, "ghost": gr,
                          "differs": sorted(k for k in rr if rr.get(k) != gr.get(k)),
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY],
                          "python": PY}, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
