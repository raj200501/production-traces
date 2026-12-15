"""``ls -R`` read as one flat listing. Its output is a section per directory, each headed by the
directory's path and a colon; the parser attached every section's entries, and the headers
themselves, to the operand (``fffw/codecs.py`` for ``fffw/encoding/codecs.py``, ``fffw/fffw/graph:``),
and the builder made stubs and empty data files where the real repository has none. On the
development tasks' trajectories: 41 such outputs in 27 tasks, 5,781 entries attached elsewhere and
1,212 headers taken as entries.

A review of the fix found that the paths it gets right include what the install wrote into the
agent's checkout (egg-info files, bytecode, compiled modules), which the builder made empty files
read or loaded with nothing logged, and that columns padded with a tab and one space split into a
name with a leading space."""

import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo  # noqa: E402
from ghostrepo.sweagent import parse_trajectory  # noqa: E402

# the task environments run Python 3.9: the hooks must work there as well as here
_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

# SWE-agent's footer follows the output directly; ls ends its output with a newline
FOOT = "\n(Open file: n/a)\n(Current directory: {cwd})\nbash-$"

# just-work__fffw-100, as a trajectory recorded it (cwd /fffw)
FFFW = ("fffw:\n__init__.py\nencoding\ngraph\nscaler.py\ntypes.py\nwrapper\n\n"
        "fffw/encoding:\n__init__.py\ncodecs.py\ncomplex.py\nffmpeg.py\nfilters.py\ninputs.py\nmixins.py\n"
        "outputs.py\nsources.py\nvector.py\n\n"
        "fffw/graph:\n__init__.py\nbase.py\nmeta.py\n\n"
        "fffw/wrapper:\n__init__.py\nbase.py\nhelpers.py\nparams.py\n")
FFFW_TREE = {"fffw/__init__.py", "fffw/encoding", "fffw/graph", "fffw/scaler.py", "fffw/types.py", "fffw/wrapper"}
FFFW_TREE |= {f"fffw/encoding/{n}.py" for n in ("__init__", "codecs", "complex", "ffmpeg", "filters", "inputs",
                                                "mixins", "outputs", "sources", "vector")}
FFFW_TREE |= {f"fffw/graph/{n}.py" for n in ("__init__", "base", "meta")}
FFFW_TREE |= {f"fffw/wrapper/{n}.py" for n in ("__init__", "base", "helpers", "params")}
# twu__skjold-149: a src layout (cwd /skjold)
SKJOLD = ("src:\nskjold\n\nsrc/skjold:\n__init__.py\ncli.py\ncore.py\ncvss.py\nformats.py\nignore.py\npy.typed\n"
          "sources\ntasks.py\n\nsrc/skjold/sources:\n__init__.py\ngemnasium.py\ngithub.py\nosv.py\npypa.py\npyup.py\n")


def traj(root: str, *steps: tuple[str, str, str]) -> list[dict]:
    """(command, output, cwd after it): the footer of one step gives the next one's cwd."""
    out = [{"role": "system", "text": "sys"}, {"role": "user", "text": "issue"}]
    for cmd, obs, cwd in steps:
        out.append({"role": "ai", "text": f"DISCUSSION\n```\n{cmd}\n```\n"})
        out.append({"role": "user", "text": obs + FOOT.format(cwd=cwd)})
    return out


def parsed(root: str, cmd: str, obs: str, cwd: str = "") -> set:
    steps = [("cd " + cwd, "", f"{root}/{cwd}")] if cwd else []
    return parse_trajectory(traj(root, *steps, (cmd, obs, f"{root}/{cwd}".rstrip("/"))), root=root).world.exists


def test_each_section_of_ls_R_goes_to_its_header():
    """Every entry to the directory whose section holds it; no header is an entry."""
    assert parsed("/fffw", "ls -R fffw", FFFW) == FFFW_TREE
    assert parsed("/skjold", "ls -R src", SKJOLD) == {
        "src/skjold", "src/skjold/sources", "src/skjold/py.typed",
        *(f"src/skjold/{n}.py" for n in ("__init__", "cli", "core", "cvss", "formats", "ignore", "tasks")),
        *(f"src/skjold/sources/{n}.py" for n in ("__init__", "gemnasium", "github", "osv", "pypa", "pyup"))}


def test_the_reconstruction_has_no_stub_where_the_repository_has_no_file():
    """What the builder made of the flat reading: ``fffw/codecs.py`` and the other entries of
    subdirectories as stubs of the operand's own modules."""
    w = parse_trajectory(traj("/fffw", ("ls -R fffw", FFFW, "/fffw")), root="/fffw").world
    g = GhostRepo.from_world(w.lines, w.lengths, w.exists)
    assert set(g.files) == {p for p in FFFW_TREE if p.endswith(".py")}
    assert "fffw/codecs.py" not in g.files and g.files["fffw/encoding/codecs.py"].kind == "stub"


def test_output_cut_short_attaches_nothing_elsewhere():
    """Cut at any point, with or without SWE-agent's timeout notice after it: entries only within
    their own section, and no part of a name. A cut in a header leaves its section to no one. (Cut
    after the operand's name, the output is that name: the operand exists, as a file would.)"""
    full = parsed("/fffw", "ls -R fffw", FFFW)
    for k in range(len(FFFW) + 1):
        for notice in ("", "\nEXECUTION TIMED OUT"):
            got = parsed("/fffw", "ls -R fffw", FFFW[:k] + notice)
            assert got <= full | {"fffw"}, (k, notice, got - full)
    assert parsed("/fffw", "ls -R fffw", FFFW[:FFFW.index("fffw/graph:") + 3]) == {
        p for p in FFFW_TREE if not p.startswith(("fffw/graph/", "fffw/wrapper/"))}


def test_a_timeout_notice_is_no_entry():
    """ro-crate-py's ``ls -F rocrate``, which timed out: its notice gave ``rocrate/EXECUTION``,
    ``rocrate/TIMED`` and ``rocrate/OUT``."""
    assert parsed("/ro-crate-py", "ls -F rocrate", "\nEXECUTION TIMED OUT") == set()


def test_a_word_the_shell_expands_names_no_directory():
    """tldextract's ``ls $TLDEXTRACT_CACHE`` listed a cache directory, which the parser took for a
    directory named ``$TLDEXTRACT_CACHE`` in the repository. A glob may stand for several operands,
    each printed its own way."""
    assert parsed("/tldextract", "ls $TLDEXTRACT_CACHE", "publicsuffix.org-tlds\nurls\n") == set()
    assert parsed("/repo", "ls -F pkg/*", "pkg/__init__.py\n\npkg/sub:\ncodecs.py\n") == set()
    assert parsed("/repo", "ls ~", "notes.txt\n") == set()


def test_find_takes_each_path_whole_and_drops_one_cut_short():
    """find prints each path from its starting point, so several starting points need nothing
    more; a line cut short is part of a path."""
    obs = "pkg/sub/codecs.py\ntests/test_codecs.py\ntests/test_cod"
    assert parsed("/repo", 'find pkg tests -name "*codecs*"', obs) == {"pkg/sub/codecs.py", "tests/test_codecs.py"}


def _gnu_ls() -> bool:
    try:
        return "GNU coreutils" in subprocess.run(["ls", "--version"], capture_output=True, text=True).stdout
    except OSError:
        return False


def _ls(cmd: str, cwd: str, **env: str) -> str:
    # names unquoted, as ls printed them to SWE-agent's pipe (QUOTING_STYLE may ask for quotes)
    env = {**os.environ, "QUOTING_STYLE": "literal", **env}
    return subprocess.run(cmd, shell=True, cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout


def _listed(start: str, repo: str, recursive: bool, hidden: bool) -> set:
    """What ls lists from ``start``: its entries and, with -R, those of every directory it
    descends into (not through a symbolic link, nor into a hidden one without -a or -A)."""
    out, todo = set(), [start]
    while todo:
        d = todo.pop()
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if name.startswith(".") and not hidden:
                continue
            out.add(os.path.relpath(p, repo))
            if recursive and os.path.isdir(p) and not os.path.islink(p):
                todo.append(p)
    return out


@pytest.mark.skipif(not _gnu_ls(), reason="the cases are GNU ls's output")
def test_real_ls_output_parses_to_the_real_tree(tmp_path):
    """GNU ls run here, on a tree with names a flat or a word-by-word reading gets wrong: a file and
    a directory whose names end in a colon (``./pkg/d::`` heads the latter's section), names with
    spaces, an empty directory, a hidden one, a symbolic link to a directory."""
    repo = tmp_path / "repo"
    for d in ("pkg/sub/deep", "pkg/empty", "pkg/colon", "pkg/d:", "tests/test (with parenthese's)", ".hid"):
        (repo / d).mkdir(parents=True)
    for f in ("setup.py", "pkg/__init__.py", "pkg/sub/codecs.py", "pkg/sub/deep/x.txt", "pkg/colon/a:",
              "pkg/d:/f.txt", "tests/a b.txt", "tests/test (with parenthese's)/Snakefile", ".hid/h.py"):
        (repo / f).write_text("")
    (repo / "lnk").symlink_to("pkg/sub", target_is_directory=True)
    r = str(repo)
    cases = [  # command, cwd, directory listed, recursive, hidden entries too
        ("ls -R", "", "", True, False), ("ls -R .", "", "", True, False), ("ls -R pkg", "", "pkg", True, False),
        ("ls -R pkg/", "", "pkg", True, False), ("ls -R ./pkg", "", "pkg", True, False),
        (f"ls -R {r}/pkg", "", "pkg", True, False), ("ls -Ra", "", "", True, True),
        ("ls -RA pkg", "", "pkg", True, True), ("ls -RF", "", "", True, False),
        ("ls -R1 tests", "", "tests", True, False), ("ls -Rp pkg", "", "pkg", True, False),
        ("ls -RC pkg", "", "pkg", True, False), ("ls -Rx tests", "", "tests", True, False),
        ("ls -R", "pkg/sub", "pkg/sub", True, False), ("ls -R ../../tests", "pkg/sub", "tests", True, False),
        ("ls -R pkg/colon", "", "pkg/colon", True, False), ("ls pkg/colon", "", "pkg/colon", False, False),
        ("ls -F pkg", "", "pkg", False, False), ("ls -a", "", "", False, True), ("ls tests", "", "tests", False, False),
    ]
    for cmd, cwd, start, recursive, hidden in cases:
        out = _ls(cmd, os.path.join(r, cwd))
        assert parsed(r, cmd, out, cwd) == _listed(os.path.join(r, start), r, recursive, hidden), (cmd, cwd, out)
    for cmd, want in (("ls -R setup.py", {"setup.py"}), ("ls -Rd pkg", {"pkg"}), ("ls -RF lnk", {"lnk"})):
        out = _ls(cmd, r)
        assert parsed(r, cmd, out) == want, (cmd, out)


# GNU ls -C of a directory (COLUMNS=60): columns padded with tabs where they reach a tab stop, then
# spaces; one name holds a space
LS_C = ("__init__.py  bb\t\tdd  gg\t x_y_z_long_name.txt\n"
        "a b\t     cc\t\tee  hh\n"
        "aa\t     codecs.py\tff  sub\n")
LS_C_NAMES = {"__init__.py", "a b", "aa", "bb", "cc", "codecs.py", "dd", "ee", "ff", "gg", "hh", "sub",
              "x_y_z_long_name.txt"}


def test_columns_padded_with_a_tab_and_a_space_split_into_names():
    """``gg\\t x_y_z_long_name.txt``: split at the tab alone, the next name kept the space after it
    (`` x_y_z_long_name.txt``, and ``x_y_z_long_name.txt`` was missed)."""
    assert parsed("/repo", "ls -C pkg", LS_C) == {"pkg/" + n for n in LS_C_NAMES}


@pytest.mark.skipif(not _gnu_ls(), reason="the cases are GNU ls's output")
def test_real_ls_columns_parse_to_the_real_tree(tmp_path):
    """GNU ls -C and -x (with -R and -F too) at several widths, on names of many lengths: the gap
    between two columns is spaces, tabs, or tabs and then spaces."""
    repo = tmp_path / "repo"
    (repo / "pkg" / "sub").mkdir(parents=True)
    for n in [c * k for c in "abcdefgh" for k in (1, 2, 5)] + ["a b", "__init__.py", "x_y_z_long_name.txt"]:
        (repo / "pkg" / n).write_text("")
    for n in ("one", "twotwotwo"):
        (repo / "pkg" / "sub" / n).write_text("")
    r = str(repo)
    for width in (20, 40, 60, 80, 120):
        for cmd in ("ls -C pkg", "ls -x pkg", "ls -CF pkg", "ls -RC pkg", "ls -Rx pkg"):
            out = _ls(cmd, r, COLUMNS=str(width), TABSIZE="8")
            want = _listed(os.path.join(r, "pkg"), r, "R" in cmd, False)
            assert parsed(r, cmd, out) == want, (cmd, width, out)


# What an agent's `ls -R` showed of its checkout after the install (GNU ls, LC_ALL=C; ``ext``: the
# interpreter's suffix for compiled modules): egg-info files, bytecode and a compiled module the
# install built in place (pendulum-726's C helpers) beside the repository's own files.
INSTALLED = (".:\npkg\npkg.egg-info\nsetup.py\n\n"
             "./pkg:\n__init__.py\n__pycache__\n_pure.py\n_speed{ext}\n\n"
             "./pkg/__pycache__:\n__init__.cpython-39.pyc\n_pure.cpython-39.pyc\n\n"
             "./pkg.egg-info:\nPKG-INFO\nSOURCES.txt\ndependency_links.txt\nentry_points.txt\ntop_level.txt\n")
CODE = {"pkg/__init__.py": "try:\n    from pkg._speed import impl\nexcept ImportError:\n    from pkg._pure import impl\n",
        "pkg/_pure.py": "impl = 'pure'\n"}
EGG = {"pkg.egg-info/PKG-INFO": "Metadata-Version: 2.1\nName: pkg\nVersion: 1.0\n",
       "pkg.egg-info/SOURCES.txt": "setup.py\npkg/__init__.py\npkg/_pure.py\n",
       "pkg.egg-info/dependency_links.txt": "\n",
       "pkg.egg-info/entry_points.txt": "[pkg.plugins]\nfoo = pkg._pure:impl\n",
       "pkg.egg-info/top_level.txt": "pkg\n"}
SPEED_C = ('#include <Python.h>\n'
           'static struct PyModuleDef m = {PyModuleDef_HEAD_INIT, "_speed"};\n'
           'PyMODINIT_FUNC PyInit__speed(void) {\n'
           '    PyObject *x = PyModule_Create(&m);\n'
           '    if (x) PyModule_AddStringConstant(x, "impl", "C");\n'
           '    return x;\n'
           '}\n')


def installed_world(ext: str) -> tuple[dict, dict, set]:
    """The world of a trace that listed the installed checkout and read its package's code."""
    w = parse_trajectory(traj("/repo", ("ls -R", INSTALLED.format(ext=ext), "/repo")), root="/repo").world
    lines = {p: dict(enumerate(text.splitlines(), 1)) for p, text in CODE.items()}
    return lines, {p: len(d) for p, d in lines.items()}, set(w.exists)


def test_names_the_install_wrote_are_not_made():
    """The builder made an empty file of each such name with a dot in it, and a stub of a ``.py``
    name in a tool's environment: version control, caches, virtual environments and package
    metadata are the checkout's, not the repository's. Nothing in a compiled module's path says the
    install built it: it stays, known only by name (loading it is logged, below)."""
    ext = ".cpython-39-x86_64-linux-gnu.so"
    lines, lengths, exists = installed_world(ext)
    assert {"pkg.egg-info/entry_points.txt", "pkg/__pycache__/_pure.cpython-39.pyc", "pkg/_speed" + ext} <= exists
    exists |= {".tox/py39/lib/python3.9/site-packages/six.py", "venv/bin/activate.csh", ".git/hooks/pre-commit.sample"}
    g = GhostRepo.from_world(lines, lengths, exists, files_exist={"pkg.egg-info/requires.txt", "pkg.dist-info/RECORD"})
    assert set(g.files) == {"pkg/__init__.py", "pkg/_pure.py", "setup.py", "pkg/_speed" + ext}
    assert g.files["pkg/_speed" + ext].name_only and g.files["setup.py"].kind == "stub"


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _python(py: str, root, code: str, site=None) -> tuple[str, list[str]]:
    """``code`` run by ``py`` in ``root`` (with the hooks from ``site``): its output and the hits
    it logged."""
    log = root.parent / (root.name + ".hits")
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(([str(site)] if site else []) + [str(root)]))
    r = subprocess.run([py, "-c", code], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip(), [h for h in log.read_text().split("\n") if h] if log.exists() else []


def _hooks(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    return site


def _ext(py: str) -> str:
    """The suffix ``py`` looks for a compiled module under first."""
    return subprocess.run([py, "-c", "import importlib.machinery as m; print(m.EXTENSION_SUFFIXES[0])"],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_the_install_files_a_run_reads_are_the_installs(tmp_path, py):
    """The audit's build copies what the install wrote into the checkout, then writes the
    reconstruction: the egg-info files the listing named were written over empty, and
    importlib.metadata found no entry points and no files where the real checkout has them, with
    nothing logged (the hooks take package metadata for whole)."""
    real, ghost = tmp_path / "real", tmp_path / "ghost"
    for p, text in {**CODE, **EGG, "setup.py": ""}.items():
        (real / p).parent.mkdir(parents=True, exist_ok=True)
        (real / p).write_text(text)
    for p in EGG:  # the install's own files first, as dyn_run's build copies them
        (ghost / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(real / p, ghost / p)
    GhostRepo.from_world(*installed_world(_ext(py))).write(str(ghost))
    assert {p: (ghost / p).read_text() for p in EGG} == EGG
    probe = ("import importlib.metadata as md\n"
             "d = md.distribution('pkg')\n"
             "print(d.version, [e.name for e in d.entry_points], len(d.files or []))\n")
    want = _python(py, real, probe)[0]
    assert want == "1.0 ['foo'] 3"
    assert _python(py, ghost, probe, _hooks(tmp_path)) == (want, [])


def test_a_compiled_module_known_only_by_name_is_a_stub(tmp_path, py):
    """pendulum-726's C helpers, listed where the install built them: the reconstruction has each
    as an empty file, whose load fails (no read: nothing logged), and the package falls back to its
    pure-Python helpers where the real checkout runs the compiled ones. Importing one is a stub's
    import now."""
    ext = _ext(py)
    ghost = tmp_path / "ghost"
    GhostRepo.from_world(*installed_world(ext)).write(str(ghost))
    assert (ghost / "pkg" / ("_speed" + ext)).read_bytes() == b""
    assert _python(py, ghost, "import pkg\nprint(pkg.impl)", _hooks(tmp_path)) == ("pure", ["stub pkg._speed"])


def test_a_compiled_module_given_whole_loads_with_nothing_logged(tmp_path, py):
    """Any other compiled module loads as before beside one known only by name: one the
    reconstruction has whole (the audit copies the repository's binary files and the install's
    outputs whole)."""
    ext = _ext(py)
    inc = subprocess.run([py, "-c", "import sysconfig; print(sysconfig.get_path('include'))"],
                         capture_output=True, text=True, check=True).stdout.strip()
    (tmp_path / "_speed.c").write_text(SPEED_C)
    so = tmp_path / ("_speed" + ext)
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None or subprocess.run([cc, "-shared", "-fPIC", "-I", inc, str(tmp_path / "_speed.c"), "-o", str(so)],
                                    capture_output=True).returncode:
        pytest.skip("no C compiler or no Python headers")
    lines, lengths, exists = installed_world(ext)
    ghost = tmp_path / "ghost"
    GhostRepo.from_world(lines, lengths, exists - {"pkg/_speed" + ext} | {"pkg/_other" + ext}).write(str(ghost))
    shutil.copy2(so, ghost / "pkg" / so.name)
    code = "import pkg\nprint(pkg.impl)\ntry:\n    import pkg._other\nexcept ImportError:\n    pass\n"
    assert _python(py, ghost, code, _hooks(tmp_path)) == ("C", ["stub pkg._other"])
