"""Probes of a repository path the trace never saw (A2: it does not exist in the reconstruction)
are unlogged at every tier:
  * stat family: os.path.exists/isfile/isdir/getsize, os.stat/lstat/access, pathlib
    exists/is_file/is_dir/stat, Traversable.is_dir (importlib.resources), glob without wildcards,
    jinja2 FileSystemLoader/PackageLoader (os.path.isfile / isdir). CPython raises no audit event
    for stat, and the ghost wraps nothing (runner.SITE_EXTRA does wrap os.stat, but only to record
    footprints);
  * listings: os.listdir, os.scandir, os.walk, glob.glob/iglob, pathlib iterdir/glob/rglob,
    shutil.copytree. These do raise os.listdir/os.scandir audit events, but _ghost_list_hook returns
    without logging when the listed directory does not exist in the ghost (``if isdir(rp) ...``).
A read of such a path, by contrast, is logged (``nofile``, any tier).
That was the audit's harness. Since ``39258f9`` (probes and listings) and ``d7ac49e`` (the read), each
of these logs ``datagap`` (main tier): the trace never listed ``mypkg/``, so the real repository may
hold the paths (redteam/README.md, Fixes).

Usage: python repro.py [INTERPRETER] [EXTRA_SITE_PACKAGES]  (jinja2, if importable, adds a case)."""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN
from ghostrepo.scope import scope_facts

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"
EXTRA = sys.argv[2] if len(sys.argv) > 2 else ""

CATALOG = (
    "import os\n"
    "HERE = os.path.dirname(os.path.abspath(__file__))\n"
    "DATA = os.path.join(HERE, 'data')\n"
    "\n"
    "\n"
    "def tables():\n"
    "    if not os.path.isdir(DATA):\n"
    "        return []\n"
    "    return sorted(n[:-4] for n in os.listdir(DATA) if n.endswith('.csv'))\n")
REAL = {
    "mypkg/__init__.py": "",
    "mypkg/catalog.py": CATALOG,
    "mypkg/data/a.csv": "x,y\n1,2\n",
    "mypkg/data/b.csv": "x,y\n3,4\n",
    "mypkg/templates/page.html": "<p>{{ n }}</p>\n",
}
# what the trace witnessed: `find_file catalog.py`, `open mypkg/catalog.py`, `open mypkg/__init__.py`
# (empty). It never listed mypkg/, so data/ and templates/ are unknown: A2 says they do not exist.
LINES = {"mypkg/catalog.py": {i + 1: t for i, t in enumerate(CATALOG.split("\n")[:-1])}}
LENGTHS = {"mypkg/catalog.py": 9, "mypkg/__init__.py": 0}
LINES["mypkg/__init__.py"] = {}
EXISTS = {"mypkg/catalog.py", "mypkg/__init__.py"}
FACTS = {p: scope_facts(t) for p, t in REAL.items() if p.endswith(".py")}

SCRIPT = r'''
import glob, json, os, pathlib, shutil, tempfile, importlib.resources as ir
from mypkg import catalog
D = "mypkg/data"
out = {}
def probe(name, fn):
    try:
        r = fn()
        if isinstance(r, os.stat_result):
            r = "stat ok"
        out[name] = r
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__
# stat family
probe("os.path.exists", lambda: os.path.exists(D))
probe("os.path.isdir", lambda: os.path.isdir(D))
probe("os.path.isfile", lambda: os.path.isfile(D + "/a.csv"))
probe("os.path.getsize", lambda: os.path.getsize(D + "/a.csv"))
probe("os.stat", lambda: os.stat(D))
probe("os.lstat", lambda: os.lstat(D))
probe("os.access", lambda: os.access(D + "/a.csv", os.R_OK))
probe("Path.exists", lambda: pathlib.Path(D).exists())
probe("Path.is_file", lambda: pathlib.Path(D, "a.csv").is_file())
probe("Path.stat", lambda: pathlib.Path(D).stat())
probe("resources.files(mypkg)/data is_dir", lambda: (ir.files("mypkg") / "data").is_dir())
probe("glob.glob (no wildcard)", lambda: glob.glob(D + "/a.csv"))
probe("catalog.tables() [isdir then listdir]", catalog.tables)
# listings
probe("os.listdir", lambda: sorted(os.listdir(D)))
probe("os.scandir", lambda: sorted(e.name for e in os.scandir(D)))
probe("os.walk", lambda: sorted(f for _, _, fs in os.walk(D) for f in fs))
probe("glob.glob", lambda: sorted(glob.glob(D + "/*.csv")))
probe("glob.iglob **", lambda: sorted(glob.iglob(D + "/**", recursive=True)))
probe("Path.iterdir", lambda: sorted(p.name for p in pathlib.Path(D).iterdir()))
probe("Path.glob", lambda: sorted(p.name for p in pathlib.Path(D).glob("*.csv")))
probe("Path.rglob", lambda: sorted(p.name for p in pathlib.Path(D).rglob("*")))
probe("shutil.copytree", lambda: sorted(os.listdir(shutil.copytree(D, os.path.join(tempfile.mkdtemp(), "c")))))
try:
    import jinja2
except ImportError:
    pass
else:
    probe("jinja2 FileSystemLoader get_template", lambda: jinja2.Environment(loader=jinja2.FileSystemLoader("mypkg/templates")).get_template("page.html").render(n=1))
    probe("jinja2 PackageLoader(mypkg, templates)", lambda: jinja2.Environment(loader=jinja2.PackageLoader("mypkg", "templates")).get_template("page.html").render(n=1))
# for contrast: a read of the same unknown path (logged nofile, any tier, on the audit's harness;
# datagap, main tier, since d7ac49e)
probe("open(a.csv).read()", lambda: open(D + "/a.csv").read())
print(json.dumps(out))
'''


def write_tree(root, files):
    for p, t in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as fh:
            fh.write(t)


def run(root, env, log=None):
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
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        extra = [EXTRA] if EXTRA else []
        log = os.path.join(tmp, "hits.log")
        rr = run(real, dict(base, PYTHONPATH=os.pathsep.join([real] + extra), PYTHONDONTWRITEBYTECODE="1"))
        gr = run(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost] + extra), GHOST_ROOT=ghost,
                             GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        diff = sorted(k for k in rr if rr.get(k) != gr.get(k))
        print(json.dumps({"real": rr, "ghost": gr, "differs": rr != gr, "probes_that_differ": diff,
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY], "python": PY}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
