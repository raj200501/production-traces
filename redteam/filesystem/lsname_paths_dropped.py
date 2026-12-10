"""A path the trace saw in an `ls`/`find` listing but whose name has no extension (a directory such
as templates/ or data/, or a file such as VERSION, LICENSE, Makefile) is known to exist, yet
GhostRepo.from_world drops it: only names with an extension become files, and nothing makes it a
directory. Existence probes, listings and package-resource lookups of it then answer "absent" with
no signal at any tier, and a read of it logs only the any-tier ``nofile``, the record A2 reserves
for files nobody mentioned. The README's A2 premise (the path is known to exist) holds here.

Usage: python repro.py [INTERPRETER] [EXTRA_SITE_PACKAGES]  (jinja2, if importable, adds a case)."""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SITE_EXTRA, SIGNAL_ANY, SIGNAL_MAIN
from ghostrepo.scope import scope_facts

PY = sys.argv[1] if len(sys.argv) > 1 else "python3"
EXTRA = sys.argv[2] if len(sys.argv) > 2 else ""

REAL = {
    "mypkg/__init__.py": (
        "import os\n"
        "HERE = os.path.dirname(os.path.abspath(__file__))\n"
        "\n"
        "\n"
        "def version():\n"
        "    with open(os.path.join(HERE, 'VERSION')) as fh:\n"
        "        return fh.read().strip()\n"),
    "mypkg/VERSION": "2.0.1\n",
    "mypkg/report.py": (
        "import os\n"
        "from . import HERE\n"
        "TEMPLATES = os.path.join(HERE, 'templates')\n"
        "\n"
        "\n"
        "def template_names():\n"
        "    if not os.path.isdir(TEMPLATES):\n"
        "        return []\n"
        "    return sorted(n for n in os.listdir(TEMPLATES) if n.endswith('.txt'))\n"
        "\n"
        "\n"
        "def render(name, **kw):\n"
        "    path = os.path.join(TEMPLATES, name)\n"
        "    if not os.path.isfile(path):\n"
        "        raise LookupError('no template ' + name)\n"
        "    with open(path) as fh:\n"
        "        return fh.read().format(**kw)\n"),
    "mypkg/templates/summary.txt": "Total: {total}\n",
}
# what the trace witnessed: `ls mypkg` (VERSION __init__.py report.py templates), then
# `open mypkg/__init__.py` and `open mypkg/report.py` (whole); it never looked inside templates/
LINES = {p: {i + 1: t for i, t in enumerate(REAL[p].split("\n")[:-1])} for p in ("mypkg/__init__.py", "mypkg/report.py")}
LENGTHS = {p: len(d) for p, d in LINES.items()}
EXISTS = {"mypkg/VERSION", "mypkg/__init__.py", "mypkg/report.py", "mypkg/templates"}
FACTS = {p: scope_facts(t) for p, t in REAL.items() if p.endswith(".py")}

SCRIPT = r'''
import json, os, pathlib, importlib.resources as ir
from mypkg import report, version
out = {}
def probe(name, fn):
    try:
        out[name] = fn()
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__
probe("isdir(templates)", lambda: os.path.isdir("mypkg/templates"))
probe("template_names()", report.template_names)
probe("render(summary.txt)", lambda: report.render("summary.txt", total=3))
probe("Path(templates).exists()", lambda: pathlib.Path("mypkg/templates").exists())
probe("resources.files(mypkg)/templates is_dir", lambda: (ir.files("mypkg") / "templates").is_dir())
probe("isfile(VERSION)", lambda: os.path.isfile("mypkg/VERSION"))
probe("version()", version)
try:
    import jinja2
except ImportError:
    pass
else:
    probe("jinja2 PackageLoader('mypkg')", lambda: jinja2.Environment(loader=jinja2.PackageLoader("mypkg")).get_template("summary.txt").render(total=3))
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
        g = GhostRepo.from_world(LINES, LENGTHS, EXISTS, facts=FACTS)
        g.write(ghost)
        write_unknown_inits(ghost)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_"))}
        extra = [EXTRA] if EXTRA else []
        log = os.path.join(tmp, "hits.log")
        rr = run(real, dict(base, PYTHONPATH=os.pathsep.join([real] + extra), PYTHONDONTWRITEBYTECODE="1"))
        gr = run(ghost, dict(base, PYTHONPATH=os.pathsep.join([site, ghost] + extra), GHOST_ROOT=ghost,
                             GHOST_HIT_LOG=log, PYTHONDONTWRITEBYTECODE="1"))
        hits = open(log).read().splitlines() if os.path.exists(log) else []
        print(json.dumps({"real": rr, "ghost": gr, "differs": rr != gr,
                          "main_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN],
                          "any_hits": [h for h in hits if h.split(" ", 1)[0] in SIGNAL_ANY],
                          "ghost_files": sorted(g.files), "python": PY}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
