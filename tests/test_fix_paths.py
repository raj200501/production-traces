"""Malformed paths that run through a file. In ipopo a trace's ``ls pelix/ipopo/constants.py`` was
read as a listing of a directory, so the world held ``pelix/ipopo/constants.py/pelix/ipopo/constants.py``;
the builder made ``constants.py`` a directory, the whole-file copy landed inside it, and the
module's import failed with only an any-tier signal (6 silent false rejects in ``stitch_files``)."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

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
