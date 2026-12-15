"""What a review of the fix for paths through a file found. A trace's ``ls -d changelog.d`` now
yields ``changelog.d`` itself, which the builder writes as an empty file (a name with a dot), so a
listing of the real directory raised ``NotADirectoryError`` with nothing logged; an ``ls`` of a file
whose output is more than its name still yielded paths through the file; and a whole file under such
a name made ``dyn_run``'s build crash."""

import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ghostrepo.ghost import NAME_ONLY_MANIFEST, SITECUSTOMIZE, GhostRepo  # noqa: E402
from ghostrepo.sweagent import parse_trajectory  # noqa: E402

FOOT = "\n\n(Open file: n/a)\n(Current directory: /repo)\nbash-$"
# the task environments run Python 3.9: the hooks must work there as well as here
_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def traj(*steps: tuple[str, str]) -> list[dict]:
    out = [{"role": "system", "text": "sys"}, {"role": "user", "text": "issue"}]
    for cmd, obs in steps:
        out.append({"role": "ai", "text": f"DISCUSSION\n```\n{cmd}\n```\n"})
        out.append({"role": "user", "text": obs + FOOT})
    return out


def test_ls_of_a_file_whose_output_is_more_than_one_word_yields_the_file():
    """A name with a space prints as two words; a flag that adds a column (sizes, inode numbers,
    the long format's variants) prints more than names, so the listing is not read. A directory
    holding an entry with its own name is still a directory listing (networkx's benchmarks)."""
    p = parse_trajectory(traj(
        ('ls "data/sample data.csv"', "data/sample data.csv\n"),
        ("ls -F 'run all.sh'", "run all.sh*\n"),
        ("ls -s data/table.csv", "4 data/table.csv\n"),
        ("ls -i data/table.csv", "1838412 data/table.csv\n"),
        ("ls -go data/table.csv", "-rw-r--r-- 1 10 Dec 15 10:00 data/table.csv\n"),
        ("ls -dF changelog.d", "changelog.d/\n"),
        ("ls benchmarks", "README.md\nasv.conf.json\nbenchmarks\n"),
    ), root="/repo")
    assert p.world.exists == {"data/sample data.csv", "run all.sh", "changelog.d", "benchmarks/README.md",
                              "benchmarks/asv.conf.json", "benchmarks/benchmarks"}


def test_a_name_known_only_to_exist_with_a_dot_is_listed_as_name_only():
    """Such a name is written as an empty file, but it may be a directory: the build lists it in
    NAME_ONLY_MANIFEST. A file with lines, one known to be a file, a known directory and a name
    with something under it are not listed (a name without a dot is not written at all)."""
    g = GhostRepo.from_world({"README.md": {1: "# x"}}, {"README.md": 1},
                             {"README.md", "changelog.d", "conda.recipe", "docs/conf.py.in", "docs/index.rst",
                              "news.d", "news.d/make.py", "VERSION"},
                             files_exist={"setup.cfg"}, dirs_exist={"conda.recipe"})
    assert sorted(p for p, gf in g.files.items() if gf.name_only) == ["changelog.d", "docs/conf.py.in",
                                                                      "docs/index.rst"]
    assert {"README.md", "setup.cfg", "news.d/make.py"} <= set(g.files)
    assert "conda.recipe" not in g.files and "conda.recipe" in g.dirs
    assert "news.d" not in g.files and "VERSION" not in g.files


def test_listing_a_dotted_name_known_only_to_exist_is_a_dir_gap(tmp_path, py):
    """The review's case: ``ls -d changelog.d`` yields the name, and the code lists the directory.
    A listing of a real directory is still a dir gap, and reading the empty file a data gap."""
    news = ("import os\n"
            "\n"
            "\n"
            "def fragments():\n"
            "    return sorted(f for f in os.listdir('changelog.d') if f.endswith('.md'))\n")
    w = parse_trajectory(traj(("ls -d changelog.d", "changelog.d\n"), ("ls -F", "README.md\nnews.py\n"),
                              ("cat news.py", news)), root="/repo").world
    assert w.exists == {"changelog.d", "README.md", "news.py"}
    root, site, log = tmp_path / "ghost", tmp_path / "site", tmp_path / "hits.log"
    GhostRepo.from_world(w.lines, w.lengths, w.exists).write(str(root))
    assert (root / NAME_ONLY_MANIFEST).read_text() == "README.md\nchangelog.d\n"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    (root / "sub").mkdir()
    (root / "t.py").write_text(
        "import os, news\n"
        "try:\n"
        "    news.fragments()\n"
        "except NotADirectoryError:\n"
        "    pass\n"
        "os.listdir('sub')\n"
        "open('README.md').read()\n")
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert log.read_text().splitlines() == ["dirgap changelog.d", "dirgap sub", "datagap README.md"]


def test_a_whole_file_under_a_dotted_name_known_only_to_exist_builds(tmp_path):
    """``stitch_files``: one trace's ``ls`` showed ``changelog.d``, another viewed a file in it,
    which the build copies whole after writing the reconstruction. Written first, the name was an
    empty file, and making the copy's directory raised ``FileExistsError``."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    from dyn_run import regime_ghost

    real = tmp_path / "real"
    (real / "changelog.d").mkdir(parents=True)
    (real / "changelog.d" / "123.md").write_text("Fix a bug.\n")
    (real / "setup.py").write_text("")
    whole = {"changelog.d/123.md", "setup.py"}
    g = regime_ghost({"lines": {}, "lengths": {}, "exists": {"changelog.d", "setup.py", "CHANGES.md"}}, whole, set())
    assert sorted(g.files) == ["CHANGES.md"]
    dst = tmp_path / "ghost"
    g.write(str(dst))
    for f in whole:  # as the build copies them
        os.makedirs(os.path.dirname(dst / f), exist_ok=True)
        shutil.copy2(real / f, dst / f)
    assert (dst / "changelog.d" / "123.md").read_text() == "Fix a bug.\n"
    assert (dst / NAME_ONLY_MANIFEST).read_text() == "CHANGES.md\n"
