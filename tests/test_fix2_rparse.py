"""``ls -R`` read as one flat listing. Its output is a section per directory, each headed by the
directory's path and a colon; the parser attached every section's entries, and the headers
themselves, to the operand (``fffw/codecs.py`` for ``fffw/encoding/codecs.py``, ``fffw/fffw/graph:``),
and the builder made stubs and empty data files where the real repository has none. On the
development tasks' trajectories: 41 such outputs in 27 tasks, 5,781 entries attached elsewhere and
1,212 headers taken as entries."""

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ghostrepo.ghost import GhostRepo  # noqa: E402
from ghostrepo.sweagent import parse_trajectory  # noqa: E402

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


def _ls(cmd: str, cwd: str) -> str:
    # names unquoted, as ls printed them to SWE-agent's pipe (QUOTING_STYLE may ask for quotes)
    env = {**os.environ, "QUOTING_STYLE": "literal"}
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
