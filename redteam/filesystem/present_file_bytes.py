"""Files the reconstruction has, with other bytes than the real ones, and no signal:
 (a) a data file known to exist but never shown is written empty and listed as partial data, so a
     read of it is a data gap; but a size probe (os.path.getsize, os.stat().st_size) is not an
     audit event, sees 0 bytes, and code that skips empty files never reads it;
 (b) a data file the trace showed whole is not partial data, so reading it is unlogged, but the
     reconstruction always ends it with a newline and drops carriage returns (witness() strips
     "\r"), so a file without a final newline or with CRLF line ends reads differently.

Usage: python repro.py [INTERPRETER]"""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN
from ghostrepo.scope import scope_facts

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"

SETTINGS = (
    "import json\n"
    "import os\n"
    "import string\n"
    "HERE = os.path.dirname(os.path.abspath(__file__))\n"
    "OVERRIDES = os.path.join(HERE, 'overrides.json')\n"
    "\n"
    "\n"
    "def overrides():\n"
    "    if not os.path.exists(OVERRIDES) or os.path.getsize(OVERRIDES) == 0:\n"
    "        return {}\n"
    "    with open(OVERRIDES) as fh:\n"
    "        return json.load(fh)\n"
    "\n"
    "\n"
    "def greeting(name):\n"
    "    with open(os.path.join(HERE, 'greeting.tmpl')) as fh:\n"
    "        return string.Template(fh.read()).substitute(name=name)\n"
    "\n"
    "\n"
    "def header_bytes():\n"
    "    with open(os.path.join(HERE, 'header.csv'), 'rb') as fh:\n"
    "        return fh.read()\n")
REAL = {
    "mypkg/__init__.py": "",
    "mypkg/settings.py": SETTINGS,
    "mypkg/overrides.json": '{"retries": 5}\n',
    "mypkg/greeting.tmpl": "Hello, $name!",        # no final newline
    "mypkg/header.csv": "id,name\r\n",              # CRLF
}
# what the trace witnessed: `ls mypkg` (__init__.py greeting.tmpl header.csv overrides.json
# settings.py), `open mypkg/settings.py`, `cat mypkg/greeting.tmpl`, `cat mypkg/header.csv`;
# it never printed overrides.json
LINES = {"mypkg/settings.py": {i + 1: t for i, t in enumerate(SETTINGS.split("\n")[:-1])},
         "mypkg/greeting.tmpl": {1: "Hello, $name!"},
         "mypkg/header.csv": {1: "id,name"}}
LINES["mypkg/__init__.py"] = {}
LENGTHS = {"mypkg/settings.py": 22, "mypkg/greeting.tmpl": 1, "mypkg/header.csv": 1, "mypkg/__init__.py": 0}
EXISTS = set(REAL)
FACTS = {p: scope_facts(t) for p, t in REAL.items() if p.endswith(".py")}

SCRIPT = r'''
import json
from mypkg import settings
out = {}
def probe(name, fn):
    try:
        out[name] = fn()
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__
probe("overrides() [skips an empty file]", settings.overrides)
probe("greeting('Ada') == 'Hello, Ada!'", lambda: settings.greeting("Ada") == "Hello, Ada!")
probe("header_bytes()", lambda: repr(settings.header_bytes()))
print(json.dumps(out))
'''


def write_tree(root, files):
    for p, t in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w", newline="") as fh:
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
        write_unknown_inits(ghost)
        partial = open(os.path.join(ghost, ".ghost_partial_data")).read().split()
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        log = os.path.join(tmp, "hits.log")
        rr = run(real, dict(base, PYTHONPATH=real, PYTHONDONTWRITEBYTECODE="1"))
        gr = run(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost]), GHOST_ROOT=ghost,
                             GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        print(json.dumps({"real": rr, "ghost": gr, "differs": rr != gr,
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY],
                          "partial_data_manifest": partial, "python": PY}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
