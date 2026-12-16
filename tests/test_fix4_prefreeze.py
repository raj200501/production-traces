"""Regression tests for what the check of the patch rules (``378eb30``) and of their merge with the
known-absent paths of a verifier footprint (``bde926b``, merged at ``cff14aa``) found before the
held-out freeze. Each case was reproduced against the real checkout patched as ``dyn_run.py``
patches it (``git apply``, else GNU ``patch``), and each test fails on ``50973d9``.

* A directory a patch empties was removed, and known whole it was taken for gone. But the real one
  may hold what the reconstruction does not: bytecode the install compiled there (a setup.py that
  imports its own package), which no regime copies, keeps it in the real checkout. Only the deepest
  directory was removed, so a directory above it that the patch also emptied stayed, as did one
  whose other entry the reconstruction knew only by name; and the directory above a removed one
  stayed whole, so listing it left the removed one out with nothing logged. A name known only to
  exist (written empty) below which the patch deletes a file stayed an empty file. Each directory
  above a path the patch deletes or renames away that holds nothing in the reconstruction is now
  removed and unmade (whether the real one is there is a gap), and the directory above it is no
  longer whole.
* A path a verifier footprint's run touched that the repository lacks (``known_absent``) vouched
  for the directories above it: writing there logged nothing where the reconstruction lacked the
  directory (one a patch emptied) and the real checkout had it. It vouches for itself only now.
  The footprint did not record the tracked directories above what its run wrote, so a regime built
  from it lacked them: it records them now (``dirs_exist``).
* A binary part with no data ('Binary files ... differ') created a file of unknown bytes, and so
  did a rename or a change of one. GNU patch, which takes such a patch when ``git apply`` refuses
  it, creates a new file empty, moves a renamed one with its bytes, and leaves a changed one as it
  is: so does the reconstruction now. Binary data (``GIT binary patch``) and copy parts are not
  applied (``patchfail``). A rename that changes nothing kept neither the file's bytes (a CR) nor
  what the reconstruction knew of a partial module; an edit dropped the CRs of the lines it did not
  touch."""

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.ghost import (COMPLETE_DIRS_MANIFEST, NAME_ONLY_MANIFEST, PARTIAL_DATA_MANIFEST,  # noqa: E402
                             PARTIAL_MANIFEST, UNMADE_MANIFEST, PatchFailed, apply_patch_edits)
from ghostrepo.runner import TaskEnv  # noqa: E402
from test_fix3_integration import PNG, _main, _run, _write  # noqa: E402

IMPORT = ("import os, sys\nsys.path.insert(0, os.getcwd())\nprint(os.path.isdir({d!r}))\n"
          "try:\n    import {m}\n    print('imported')\nexcept ImportError:\n    print('ImportError')\n")


def _lines(root, name) -> list[str]:
    p = root / name
    return p.read_text().split() if p.exists() else []


def _git_patch(tmp_path, base, change, binary=False) -> str:
    """An agent's patch: ``git diff`` (rename detection on) from ``base`` to what ``change`` leaves."""
    repo = tmp_path / "gitrepo"
    _write(repo, base)
    env = dict(os.environ, GIT_AUTHOR_NAME="n", GIT_AUTHOR_EMAIL="a@b", GIT_COMMITTER_NAME="n",
               GIT_COMMITTER_EMAIL="a@b", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, env=env, check=True, capture_output=True).stdout

    git("init", "-q", ".")
    git("add", "-A")
    git("commit", "-qm", "base")
    change(repo)
    git("add", "-A")
    out = git("diff", "--cached", "-M", *(["--binary"] if binary else []))
    return out.decode("utf-8", "surrogateescape")  # bytes as they are: a CR stays


def _real(tmp_path, base, patch, extra=None):
    """The real checkout after the patch, as dyn_run applies it."""
    t = tmp_path / "real"
    _write(t, base)
    if extra:
        _write(t, extra)
    assert dyn_run.git_apply(str(t), patch)
    return t


def _recon(tmp_path, base, world, patch, binary=(), whole=()):
    """A regime of ``world`` (built from the base checkout, as dyn_run builds one) after the patch."""
    b = tmp_path / "base"
    _write(b, base)
    dst = tmp_path / "regime"
    dyn_run.write_regime(str(dst), str(b), world, set(whole), [], list(binary))
    apply_patch_edits(str(dst), patch)
    return dst


def _seen(files):
    """What a trace printed of these text files: every line."""
    return {p: {k + 1: x for k, x in enumerate(t.splitlines())} for p, t in files.items()}


def _world(seen, **kw):
    w = {"lines": seen, "lengths": {p: len(d) for p, d in seen.items()}, "exists": set(seen)}
    w.update(kw)
    return w


def _footprint(tmp_path, py, files, script):
    """A verifier footprint's tree facts: ``script`` run in the real base checkout with the open log."""
    fp, log = tmp_path / "fp", tmp_path / "open.log"
    _write(fp, files)
    r, _ = _run(py, tmp_path, fp, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0, r.stderr
    return access_facts(TaskEnv.open_records(str(log)), list(files), list(files) + ["t.py"])


# --- a directory a patch empties ------------------------------------------------------------------

def test_a_directory_the_patch_empties_is_unmade_though_known_whole(tmp_path, py):
    base = {"mypkg/__init__.py": "", "mypkg/plugins/__init__.py": "", "mypkg/plugins/alpha.py": "A = 1\n"}

    def change(repo):
        os.rename(repo / "mypkg/plugins/alpha.py", repo / "mypkg/alpha.py")
        os.remove(repo / "mypkg/plugins/__init__.py")
    patch = _git_patch(tmp_path, base, change)
    # the install compiled the package (a setup.py that imports it): bytecode no regime copies
    real = _real(tmp_path, base, patch, extra={"mypkg/plugins/__pycache__/alpha.cpython-39.pyc": b"\x00"})
    assert os.listdir(real / "mypkg/plugins") == ["__pycache__"]  # git apply leaves it
    dst = _recon(tmp_path, base, _world(_seen(base), complete_dirs={"mypkg", "mypkg/plugins"}), patch)
    probe = IMPORT.format(d="mypkg/plugins", m="mypkg.plugins")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["True", "imported"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # taken for gone (known whole), it said `False ImportError` with nothing logged
    assert r.stdout.split() == ["False", "ImportError"], r.stderr
    assert "pathgap mypkg/plugins" in _main(hits), hits
    assert "mypkg/plugins" in _lines(dst, UNMADE_MANIFEST)
    assert "mypkg" not in _lines(dst, COMPLETE_DIRS_MANIFEST)  # it may or may not list plugins


def test_listing_the_directory_above_an_emptied_one_is_a_gap(tmp_path, py):
    base = {"pkg/plugins/__init__.py": "", "pkg/plugins/alpha/__init__.py": "", "pkg/plugins/alpha/data.json": "{}\n"}
    patch = _git_patch(tmp_path, base, lambda repo: os.remove(repo / "pkg/plugins/alpha/__init__.py"))
    real = _real(tmp_path, base, patch)  # alpha stays: data.json is there
    seen = _seen({p: t for p, t in base.items() if p.endswith(".py")})
    dst = _recon(tmp_path, base, _world(seen, complete_dirs={"pkg/plugins"}), patch)
    probe = "import os\nprint(sorted(os.listdir('pkg/plugins')))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.strip() == "['__init__.py', 'alpha']" and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # pkg/plugins stayed whole: the listing left alpha out with nothing logged
    assert r.stdout.strip() == "['__init__.py']", r.stderr
    assert _main(hits) == ["dirgap pkg/plugins"], hits


def test_each_directory_the_patch_empties_is_removed_not_only_the_deepest(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n",
            "pkg/compat/__init__.py": "COMPAT = 1\n", "pkg/compat/py2/__init__.py": "PY2 = 1\n"}

    def change(repo):
        for p in ("pkg/compat/py2/__init__.py", "pkg/compat/__init__.py"):
            os.remove(repo / p)
    patch = _git_patch(tmp_path, base, change)
    real = _real(tmp_path, base, patch)
    assert not (real / "pkg/compat").exists()  # git apply removes both
    dst = _recon(tmp_path, base, _world(_seen(base)), patch)
    probe = IMPORT.format(d="pkg/compat", m="pkg.compat")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["False", "ImportError"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # pkg/compat stayed, empty: `True imported`, with nothing logged
    assert r.stdout.split() == ["False", "ImportError"], r.stderr
    assert "pathgap pkg/compat" in _main(hits), hits
    assert {"pkg/compat", "pkg/compat/py2"} <= set(_lines(dst, UNMADE_MANIFEST))


@pytest.mark.parametrize("keep", [False, True], ids=["real one emptied", "real one kept"])
def test_a_directory_emptied_of_all_the_reconstruction_made_is_unmade(tmp_path, py, keep):
    # pkg/old/data is a name an `ls` showed (no extension: known to exist, not made); the patch
    # deletes pkg/old/__init__.py, and a file below data/ (or, kept, the real data/ holds another)
    base = {"pkg/__init__.py": "", "pkg/old/__init__.py": "OLD = 1\n", "pkg/old/data/x.txt": "1\n"}
    if keep:
        base["pkg/old/data/y.txt"] = "2\n"

    def change(repo):
        for p in ("pkg/old/__init__.py", "pkg/old/data/x.txt"):
            os.remove(repo / p)
    patch = _git_patch(tmp_path, base, change)
    real = _real(tmp_path, base, patch)
    seen = _seen({"pkg/__init__.py": "", "pkg/old/__init__.py": "OLD = 1\n"})
    dst = _recon(tmp_path, base, _world(seen, exists=set(seen) | {"pkg/old/data"}), patch)
    probe = IMPORT.format(d="pkg/old", m="pkg.old")
    r, hits = _run(py, tmp_path, real, probe)
    want = ["True", "imported"] if keep else ["False", "ImportError"]
    assert r.stdout.split() == want and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # pkg/old stayed (an unmade path was below it): `True imported`, with nothing logged
    assert r.stdout.split() == ["False", "ImportError"], r.stderr
    assert "pathgap pkg/old" in _main(hits), hits


def test_a_name_known_only_to_exist_that_a_patch_deletes_below_is_unmade(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/data.v2/x.txt": "1\n", "pkg/data.v2/y.txt": "2\n"}
    patch = _git_patch(tmp_path, base, lambda repo: os.remove(repo / "pkg/data.v2/x.txt"))
    real = _real(tmp_path, base, patch)
    seen = _seen({"pkg/__init__.py": ""})
    dst = _recon(tmp_path, base, _world(seen, exists=set(seen) | {"pkg/data.v2"}), patch)
    probe = "import os\nprint(os.path.isdir('pkg/data.v2'))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["True"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # it stayed an empty file: `False`, with nothing logged
    assert r.stdout.split() == ["False"], r.stderr
    assert _main(hits) == ["pathgap pkg/data.v2"], hits
    assert "pkg/data.v2" not in _lines(dst, NAME_ONLY_MANIFEST)


def test_the_root_lists_short_after_a_top_level_directory_is_emptied(tmp_path, py):
    base = {"pkg/__init__.py": "", "data/old.txt": "old\n", "data/keep.txt": "keep\n"}
    # the footprint's run lists the root: it is known whole, and data a directory known to exist
    facts = _footprint(tmp_path, py, base, "import os\nprint(sorted(os.listdir('.')))\nimport pkg\n")
    assert "." in facts["complete_dirs"] and "data" in facts["dirs_exist"]
    patch = _git_patch(tmp_path, base, lambda repo: os.remove(repo / "data/old.txt"))
    real = _real(tmp_path, base, patch)
    world = _world(_seen({"pkg/__init__.py": ""}), **{k: set(facts[k]) for k in dyn_run.TREE_FACTS})
    world["files_exist"] -= set(world["lines"])
    dst = _recon(tmp_path, base, world, patch)
    probe = "import os\nprint(sorted(x for x in os.listdir('.') if x[0] != '.' and x != 't.py'))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.strip() == "['data', 'pkg']" and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # the root stayed whole: `['pkg']`, with nothing logged
    assert r.stdout.strip() == "['pkg']", r.stderr
    assert _main(hits) == ["dirgap ."], hits


# --- a path the repository lacks vouches for itself only ------------------------------------------

WRITE = ("import os\ntry:\n    with open(os.path.join({d!r}, 'cache.json'), 'w') as fh:\n        fh.write('{{}}')\n"
         "    print('wrote')\nexcept OSError as e:\n    print('failed', type(e).__name__)\n")


def test_writing_below_a_directory_the_patch_emptied_is_a_gap_though_the_path_is_known_absent(tmp_path, py):
    base = {"pkg/__init__.py": "", "data/old.txt": "old\n", "data/keep.txt": "keep\n"}
    # the footprint's run reads data/old.txt and writes data/cache.json, which the repository lacks
    facts = _footprint(tmp_path, py, base, "import os\nopen('data/old.txt').read()\n" + WRITE.format(d="data"))
    assert "data/cache.json" in facts["known_absent"]
    patch = _git_patch(tmp_path, base, lambda repo: os.remove(repo / "data/old.txt"))
    real = _real(tmp_path, base, patch)  # data/ stays: keep.txt is there
    world = _world(_seen({"data/old.txt": "old\n"}), **{k: set(facts[k]) for k in dyn_run.TREE_FACTS})
    world["files_exist"] -= set(world["lines"])
    dst = _recon(tmp_path, base, world, patch)
    probe = WRITE.format(d="data")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["wrote"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # the reconstruction's data/ was emptied and removed: the write failed, with nothing logged
    assert r.stdout.split() == ["failed", "FileNotFoundError"], r.stderr
    assert _main(hits) == ["pathgap data"], hits


@pytest.mark.parametrize("with_trace", [False, True], ids=["footprint", "footprint and trace"])
def test_a_footprint_knows_the_tracked_directory_its_run_wrote_in(tmp_path, py, with_trace):
    base = {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n", "cache/README": "cache dir\n"}
    # the footprint's run writes in a tracked directory it never probed or listed
    facts = _footprint(tmp_path, py, base, WRITE.format(d="cache"))
    assert "cache" in facts["dirs_exist"] and "cache/cache.json" in facts["known_absent"]
    world = {"lines": {}, "lengths": {}, "exists": set(), "withheld": {},
             **{k: set(facts[k]) for k in dyn_run.TREE_FACTS}}
    if with_trace:  # a trace's `ls` of the root showed cache: a name known to exist, not made
        trace = _world(_seen({"pkg/core.py": base["pkg/core.py"]}))
        trace["exists"] |= {"pkg", "cache"}
        world = dyn_run.union_worlds([world, trace])
    b, dst = tmp_path / "base", tmp_path / "regime"
    _write(b, base)
    dyn_run.write_regime(str(dst), str(b), world, set(), [], [])
    probe = WRITE.format(d="cache")
    r, hits = _run(py, tmp_path, b, probe)
    assert r.stdout.split() == ["wrote"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # cache was not made: the write failed, with nothing logged (the known-absent path vouched)
    assert r.stdout.split() == ["wrote"] and _main(hits) == [], (r.stderr, hits)


def test_access_facts_records_every_tracked_directory_above_what_the_run_touched():
    files = ["a/b/c/x.py", "a/b/d.txt", "data/keep.txt", "pkg/__init__.py"]
    facts = access_facts(["U data/cache.json", "S a/b/c/missing.py", "pkg/__init__.py", "U /tmp/x"],
                         files, files)
    assert {"data", "a", "a/b", "a/b/c", "pkg"} <= facts["dirs_exist"]
    assert "tmp" not in facts["dirs_exist"] and "/tmp" not in facts["dirs_exist"]


# --- binary parts with no data, as GNU patch takes them -------------------------------------------

def test_a_new_binary_file_is_created_empty_as_gnu_patch_creates_it(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n"}

    def change(repo):
        _write(repo, {"pkg/icon.png": PNG, "pkg/core.py": "X = 2\n"})
    patch = _git_patch(tmp_path, base, change)
    assert "Binary files /dev/null and b/pkg/icon.png differ" in patch
    real = _real(tmp_path, base, patch)
    assert (real / "pkg/icon.png").read_bytes() == b""  # GNU patch: git apply refuses the part
    dst = _recon(tmp_path, base, _world(_seen(base)), patch)
    probe = "print(len(open('pkg/icon.png', 'rb').read()))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["0"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # its bytes were taken for unknown: the read logged `datagap pkg/icon.png`
    assert r.stdout.split() == ["0"] and _main(hits) == [], (r.stderr, hits)
    assert "pkg/icon.png" not in _lines(dst, PARTIAL_DATA_MANIFEST)


def test_a_changed_binary_file_stays_as_it_is_as_gnu_patch_leaves_it(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/data/logo.png": PNG + b"\x00old"}

    def change(repo):
        _write(repo, {"pkg/data/logo.png": PNG + b"\x00new!", "pkg/core.py": "X = 2\n"})
    patch = _git_patch(tmp_path, base, change)
    assert "Binary files a/pkg/data/logo.png and b/pkg/data/logo.png differ" in patch
    real = _real(tmp_path, base, patch)
    assert (real / "pkg/data/logo.png").read_bytes() == PNG + b"\x00old"
    probe = "import os\nprint(os.path.getsize('pkg/data/logo.png'), open('pkg/data/logo.png', 'rb').read()[-3:])\n"
    r, hits = _run(py, tmp_path, real, probe)
    out = r.stdout.split()
    assert out == [str(len(PNG) + 4), "b'old'"] and _main(hits) == [], (r.stderr, hits)
    # every regime has the binary files whole
    dst = _recon(tmp_path, base, _world(_seen({"pkg/core.py": "X = 1\n"})), patch, binary=["pkg/data/logo.png"])
    r, hits = _run(py, tmp_path, dst, probe)
    # its bytes were taken for unknown: the read logged `datagap pkg/data/logo.png`
    assert r.stdout.split() == out and _main(hits) == [], (r.stderr, hits)
    # without the file whole, below a directory whose entries are unknown: it stays missing, a gap
    # (it was made empty: the size said 0, with nothing logged)
    (tmp_path / "regime").rename(tmp_path / "regime_whole")
    dst = _recon(tmp_path, base, _world(_seen({"pkg/core.py": "X = 1\n"}), exists={"pkg/core.py", "pkg/data"}),
                 patch)
    r, hits = _run(py, tmp_path, dst, "import os\nprint(os.path.exists('pkg/data/logo.png'))\n")
    assert r.stdout.split() == ["False"] and _main(hits) == ["pathgap pkg/data"], (r.stderr, hits)


def test_a_renamed_binary_file_keeps_its_bytes_as_gnu_patch_moves_it(tmp_path, py):
    data = PNG + bytes(range(256)) * 8
    base = {"pkg/__init__.py": "", "pkg/data/logo.png": data, "pkg/data/readme.txt": "x\n"}

    def change(repo):
        os.makedirs(repo / "pkg/assets")
        os.rename(repo / "pkg/data/logo.png", repo / "pkg/assets/logo.png")
        (repo / "pkg/assets/logo.png").write_bytes(data + b"\x00extra")
    patch = _git_patch(tmp_path, base, change)
    assert "rename to pkg/assets/logo.png" in patch and "Binary files " in patch
    real = _real(tmp_path, base, patch)
    assert (real / "pkg/assets/logo.png").read_bytes() == data  # moved, its bytes unchanged
    dst = _recon(tmp_path, base, _world(_seen({"pkg/data/readme.txt": "x\n"})), patch, binary=["pkg/data/logo.png"])
    probe = ("import os, hashlib\nprint(os.path.exists('pkg/data/logo.png'), os.path.getsize('pkg/assets/logo.png'),"
             " hashlib.sha1(open('pkg/assets/logo.png', 'rb').read()).hexdigest()[:8])\n")
    r, hits = _run(py, tmp_path, real, probe)
    out = r.stdout.split()
    assert out[:2] == ["False", str(len(data))] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # it was made empty: size 0, with nothing logged
    assert r.stdout.split() == out and _main(hits) == [], (r.stderr, hits)


def test_binary_data_and_copy_parts_are_not_applied(tmp_path):
    base = {"pkg/__init__.py": "", "pkg/k.txt": "k\n"}
    new_bin = _git_patch(tmp_path, base, lambda repo: _write(repo, {"pkg/new.bin": b"\x00NEW" + bytes(64)}), binary=True)
    assert "GIT binary patch" in new_bin
    copy = ("diff --git a/pkg/k.txt b/pkg/k2.txt\nsimilarity index 100%\ncopy from pkg/k.txt\ncopy to pkg/k2.txt\n")
    for patch in (new_bin, copy):
        dst = tmp_path / "regime"
        if dst.exists():
            dst.rename(tmp_path / f"regime_{len(os.listdir(tmp_path))}")
        b = tmp_path / "base"
        _write(b, base)
        dyn_run.write_regime(str(dst), str(b), _world(_seen(base)), set(), [], [])
        # git apply writes the bytes and keeps a copy's source: here the bytes would be unknown and
        # the source gone, so the run is the patched program's only in part
        with pytest.raises(PatchFailed):
            apply_patch_edits(str(dst), patch)
        assert (dst / "pkg/k.txt").exists()


# --- a rename that changes nothing; an edit of a file with CRLF lines -----------------------------

def test_a_rename_that_changes_nothing_moves_the_bytes(tmp_path, py):
    base = {"pkg/__init__.py": "", "conf/settings.ini": b"a = 1\r\nb = 2\r\n"}

    def change(repo):
        os.rename(repo / "conf/settings.ini", repo / "conf/app.ini")
    patch = _git_patch(tmp_path, base, change)
    assert "rename to conf/app.ini" in patch
    real = _real(tmp_path, base, patch)
    dst = _recon(tmp_path, base, _world(_seen({"pkg/__init__.py": ""})), patch, whole=["conf/settings.ini"])
    probe = "print(repr(open('conf/app.ini', 'rb').read()))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.strip() == repr(b"a = 1\r\nb = 2\r\n") and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # rewritten as text, it lost its CRs, with nothing logged
    assert r.stdout.strip() == repr(b"a = 1\r\nb = 2\r\n") and _main(hits) == [], (r.stderr, hits)


def test_an_edit_keeps_the_crs_of_the_lines_it_does_not_touch(tmp_path, py):
    base = {"pkg/__init__.py": "", "conf/settings.ini": b"a = 1\r\nb = 2\r\nc = 3\r\n"}
    patch = _git_patch(tmp_path, base, lambda repo: _write(repo, {"conf/settings.ini": b"a = 1\r\nb = 5\r\nc = 3\r\n"}))
    real = _real(tmp_path, base, patch)
    dst = _recon(tmp_path, base, _world(_seen({"pkg/__init__.py": ""})), patch, whole=["conf/settings.ini"])
    probe = "print(repr(open('conf/settings.ini', 'rb').read()))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.strip() == repr(b"a = 1\r\nb = 5\r\nc = 3\r\n") and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # read as text and written back, only the patch's own line kept its CR, with nothing logged
    assert r.stdout.strip() == repr(b"a = 1\r\nb = 5\r\nc = 3\r\n") and _main(hits) == [], (r.stderr, hits)


def test_a_rename_that_changes_nothing_keeps_what_the_reconstruction_knows_of_a_module(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/mod.py": "A = 1\nHIDDEN = 2\n"}
    patch = _git_patch(tmp_path, base, lambda repo: os.rename(repo / "pkg/mod.py", repo / "pkg/mod2.py"))
    assert "rename to pkg/mod2.py" in patch
    real = _real(tmp_path, base, patch)
    world = _world({"pkg/__init__.py": {}, "pkg/mod.py": {1: "A = 1"}})
    world["lengths"]["pkg/mod.py"] = 2  # the trace saw line 1 of 2
    dst = _recon(tmp_path, base, world, patch)
    assert "pkg/mod2.py" in _lines(dst, PARTIAL_MANIFEST) and "pkg/mod.py" not in _lines(dst, PARTIAL_MANIFEST)
    probe = ("import os, sys\nsys.path.insert(0, os.getcwd())\ntry:\n    from pkg.mod2 import HIDDEN\n"
             "    print('got', HIDDEN)\nexcept ImportError:\n    print('ImportError')\n")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["got", "2"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # moved without what was known of it, the module was taken for whole: `ImportError`, nothing logged
    assert _main(hits), (r.stdout, r.stderr, hits)
