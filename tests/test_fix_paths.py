"""Malformed paths that run through a file. In ipopo a trace's ``ls pelix/ipopo/constants.py`` was
read as a listing of a directory, so the world held ``pelix/ipopo/constants.py/pelix/ipopo/constants.py``;
the builder made ``constants.py`` a directory, the whole-file copy landed inside it, and the
module's import failed with only an any-tier signal (6 silent false rejects in ``stitch_files``)."""

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ghostrepo.ghost import GhostRepo, through_file  # noqa: E402
from ghostrepo.sweagent import parse_trajectory  # noqa: E402

FOOT = "\n\n(Open file: n/a)\n(Current directory: /repo)\nbash-$"


def traj(*steps: tuple[str, str]) -> list[dict]:
    out = [{"role": "system", "text": "sys"}, {"role": "user", "text": "issue"}]
    for cmd, obs in steps:
        out.append({"role": "ai", "text": f"DISCUSSION\n```\n{cmd}\n```\n"})
        out.append({"role": "user", "text": obs + FOOT})
    return out


def test_ls_of_a_file_yields_the_file_not_a_child_of_it():
    """``ls FILE`` prints the operand as given (``-F`` marks an executable or a symbolic link, which
    it does not follow: toil's ``examples@``), and so does ``ls -d``."""
    p = parse_trajectory(traj(
        ("ls pelix/ipopo/constants.py", "pelix/ipopo/constants.py\n"),
        ("ls -F fdbk/_dict_connection.py", "fdbk/_dict_connection.py\n"),
        ("ls -F run.sh", "run.sh*\n"),
        ("ls -F examples", "examples@\n"),
        ("ls ./setup.py", "./setup.py\n"),
        ("ls -d docs", "docs\n"),
        ("ls pkg", "__init__.py\nmod.py\n"),
    ), root="/repo")
    assert p.world.exists == {"pelix/ipopo/constants.py", "fdbk/_dict_connection.py", "run.sh", "examples",
                              "setup.py", "docs", "pkg/__init__.py", "pkg/mod.py"}


def test_an_ls_that_lists_nothing_yields_no_path():
    """An error or an empty directory lists nothing; the words of the message were taken for
    entries of the operand (``gcs_packages/No``, ``missing.py/'missing.py':``, ``information.``)."""
    p = parse_trajectory(traj(
        ("ls gcs_packages", "ls: cannot access 'gcs_packages': No such file or directory\n"),
        ("ls -F missing.py", "ls: cannot access 'missing.py': No such file or directory\n"),
        ("ls -y", "ls: invalid option -- 'y'\nTry 'ls --help' for more information.\n"),
        ("ls empty", "Your command ran successfully and did not produce any output."),
    ), root="/repo")
    assert p.world.exists == set()


def test_a_path_through_a_file_is_one_through_a_known_file_or_a_py_name():
    assert through_file("setup.py/setup.py") and through_file("pkg/a.py/b")
    assert through_file("README.md/README.md", {"README.md"})
    assert not through_file("README.md/README.md")  # not known to be a file: may be a directory
    assert not through_file("pkg/a.py", {"pkg/a.py"}) and not through_file("changelog.d/x.md")


def test_the_builder_drops_a_path_through_a_file(tmp_path):
    """Through a file with lines, one in ``files_exist`` or a ``.py`` name (redis-py's
    ``setup.py/setup.py``, with ``setup.py`` only known to exist). Names in ``exists`` with an
    extension can be real directories (datalad-next's ``changelog.d``, redis-py's
    ``docker/redis6.2``): what is under them stays."""
    lines = {"pelix/ipopo/constants.py": {1: "SERVICE = 'ipopo'"}, "README.md": {1: "# ipopo"}}
    exists = {"pelix/ipopo/constants.py/pelix/ipopo/constants.py", "README.md/README.md",
              "data/table.csv/data/table.csv", "setup.py", "setup.py/setup.py",
              "changelog.d", "changelog.d/20231026_tgz.md", "docker/redis6.2/master/redis.conf"}
    g = GhostRepo.from_world(lines, {"pelix/ipopo/constants.py": 1, "README.md": 1}, exists,
                             files_exist={"data/table.csv"}, dirs_exist={"docker/redis6.2", "data/table.csv/sub"})
    assert sorted(g.files) == ["README.md", "changelog.d/20231026_tgz.md", "data/table.csv",
                               "docker/redis6.2/master/redis.conf", "pelix/ipopo/constants.py", "setup.py"]
    assert g.dirs == {"docker/redis6.2"}
    root = tmp_path / "ghost"
    g.write(str(root))
    for f in ("pelix/ipopo/constants.py", "README.md", "data/table.csv", "setup.py"):
        assert (root / f).is_file(), f
    assert (root / "pelix/ipopo/constants.py").read_text() == "SERVICE = 'ipopo'\n"


def test_a_whole_file_stays_a_file_and_imports(tmp_path):
    """ipopo's ``stitch_files`` build: the world holds no lines, only paths known to exist, and the
    build copies every file a trace looked at whole after writing the reconstruction. A path
    through a whole file that is not Python is the build's to drop."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    from dyn_run import regime_ghost

    real = tmp_path / "real"
    (real / "pelix" / "ipopo").mkdir(parents=True)
    files = {"pelix/__init__.py": "", "pelix/ipopo/__init__.py": "",
             "pelix/ipopo/constants.py": "SERVICE = 'ipopo'\n", "NOTES.txt": "notes\n"}
    for f, text in files.items():
        (real / f).write_text(text)
    whole = set(files)
    exists = whole | {"pelix/ipopo/constants.py/pelix/ipopo/constants.py", "NOTES.txt/NOTES.txt"}
    g = regime_ghost({"lines": {}, "lengths": {}, "exists": exists}, whole, set())
    assert not g.files  # everything it knows is copied whole
    dst = tmp_path / "ghost"
    g.write(str(dst))
    for f in whole:  # as the build copies them
        os.makedirs(os.path.dirname(dst / f), exist_ok=True)
        shutil.copy2(real / f, dst / f)
    assert (dst / "NOTES.txt").read_text() == "notes\n"
    p = subprocess.run([sys.executable, "-c", "import pelix.ipopo.constants as c; print(c.SERVICE)"],
                       cwd=dst, env=dict(os.environ, PYTHONPATH=str(dst)), capture_output=True, text=True)
    assert p.stdout == "ipopo\n", p.stderr
