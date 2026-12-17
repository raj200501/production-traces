"""Regression tests for what the second check of the patch rules and of the verifier footprint
(``ceaced3``, before the held-out freeze) found. Each case was reproduced against the real checkout
patched as ``dyn_run.py`` patches it (``git apply``, else GNU ``patch``, then the test patch's files
restored), and each test fails on ``9aedfb8``.

Patches:

* A directory a patch empties left the list of packages whose ``__init__.py`` is unknown. When the
  run restored a test-patch file below it, it came back as an empty namespace package, and a lookup
  of a name its real ``__init__.py`` defines logged nothing.
* A part whose paths git quoted (a byte outside ASCII), a part whose header ends in CR (GNU patch
  then strips every CR), a second part from the same old path (a copy beside a change of its
  source), a rename between a test-patch path and another, and a link the patch retargets were
  read or applied wrongly, with nothing logged. They are not applied now (``patchfail``).
* A file always ended in a newline: one the patch ends without one ('\\ No newline at end of file')
  gained a byte, and so did one whose end the patch did not touch.
* A path the test patch deletes was skipped in the candidate, so a directory the candidate emptied
  stayed, empty: it imported as a namespace package where git apply had removed it.
* A module known only to exist lost its place in ``.ghost_partial`` when a patch moved it with
  edits; a link the reconstruction has dangling was not deleted; modes were never set; a binary
  rename over a file that is there failed where GNU patch moves it.

Footprints:

* What a footprint's run used otherwise than by opening, probing or listing it (``os.chdir``, a
  child's working directory, ``os.chmod``) was not disclosed, and neither was what ``os.lstat`` or
  ``os.access`` found (``os.path.lexists``, a glob of a literal path): its own regime failed there,
  with nothing logged.
* A path its run touched that the repository lacks was recorded as itself (``data/out/x.json``),
  not as the topmost missing path above it (``data/out``): its own regime logged a gap for the
  directory above it, although the real run lacks it too."""

import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dyn_run  # noqa: E402
from ghostrepo.footprint import access_facts  # noqa: E402
from ghostrepo.ghost import (KNOWN_SIDECAR, PARTIAL_MANIFEST, UNKNOWN_INIT_MANIFEST, PatchFailed,  # noqa: E402
                             apply_patch_edits, split_patch_ops)
from ghostrepo.runner import TaskEnv  # noqa: E402
from test_fix3_integration import PNG, _main, _run, _write  # noqa: E402

GENV = dict(os.environ, GIT_AUTHOR_NAME="n", GIT_AUTHOR_EMAIL="a@b", GIT_COMMITTER_NAME="n",
            GIT_COMMITTER_EMAIL="a@b", GIT_CONFIG_GLOBAL=os.devnull)


def _git_patch(tmp_path, base, change, *args, pre=None, name="gitrepo") -> str:
    """An agent's patch: ``git diff`` (rename detection on, and ``args``) from ``base`` (after
    ``pre``, which makes links and modes) to what ``change`` leaves."""
    repo = tmp_path / name
    _write(repo, base)
    if pre:
        pre(repo)

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, env=GENV, check=True, capture_output=True).stdout

    git("init", "-q", ".")
    git("add", "-A")
    git("commit", "-qm", "base")
    change(repo)
    git("add", "-A")
    return git("diff", "--cached", "-M", *args).decode("utf-8", "surrogateescape")


def _tree(tmp_path, base, name, pre=None):
    t = tmp_path / name
    _write(t, base)
    if pre:
        pre(t)
    return t


def _regime(tmp_path, base, world, whole=(), binary=(), pre=None):
    """A regime of ``world``, built from the base checkout as dyn_run builds one."""
    b = _tree(tmp_path, base, "base", pre)
    dst = tmp_path / "regime"
    dyn_run.write_regime(str(dst), str(b), world, set(whole), [p for p in base if dyn_run.is_verifier(p)],
                         list(binary))
    return dst


def _seen(files):
    """What a trace printed of these text files: every line."""
    return {p: {k + 1: x for k, x in enumerate(t.splitlines())} for p, t in files.items()}


def _world(seen, **kw):
    w = {"lines": seen, "lengths": {p: len(d) for p, d in seen.items()}, "exists": set(seen)}
    w.update(kw)
    return w


def _prepare(tmp_path, base, world, patch, test_patch, whole=()):
    """dyn_run's prepare for the real checkout (git apply) and for a regime (edits), each with the
    test patch's files restored from the test-patched tree: (real tree, regime run, PatchFailed)."""
    tree = _tree(tmp_path, base, "tree")
    tp_tree = tmp_path / "tp"
    shutil.copytree(tree, tp_tree, symlinks=True)
    assert dyn_run.git_apply(str(tp_tree), test_patch)
    tp_paths = dyn_run.patch_paths(test_patch)
    real = tmp_path / "real"
    shutil.copytree(tree, real, symlinks=True)
    assert dyn_run.git_apply(str(real), patch)
    dyn_run.restore_from(str(real), str(tp_tree), tp_paths)
    run = tmp_path / "run"
    shutil.copytree(_regime(tmp_path, base, world, whole), run, symlinks=True)
    err = None
    try:
        apply_patch_edits(str(run), patch, skip=dyn_run.tp_skip(str(tp_tree), tp_paths))
    except PatchFailed as ex:
        err = ex
    dyn_run.restore_from(str(run), str(tp_tree), tp_paths)
    return real, run, err


def _bytes(root, paths):
    return {p: (root / p).read_bytes() if (root / p).exists() else None for p in paths}


# --- a directory a patch empties, which the run brings back -----------------------------------------

GETATTR = "import os, sys\nsys.path.insert(0, os.getcwd())\nimport {m}\nprint(getattr({m}, 'X', 'no X'))\n"


@pytest.mark.parametrize("nested", [False, True], ids=["the directory", "the directory above it"])
def test_a_package_the_patch_empties_and_the_run_restores_keeps_its_unknown_init(tmp_path, py, nested):
    if nested:  # the trace saw pkg/a/b's files, never pkg/a/__init__.py: pkg/a holds only b here
        base = {"pkg/__init__.py": "", "pkg/a/__init__.py": "X = 1\n", "pkg/a/b/__init__.py": "",
                "pkg/a/b/m.py": "M = 1\n"}
        seen = ["pkg/__init__.py", "pkg/a/b/__init__.py", "pkg/a/b/m.py"]
        gone = ["pkg/a/b/m.py", "pkg/a/b/__init__.py"]
    else:  # the trace saw pkg/sub/old.py, never pkg/sub/__init__.py
        base = {"pkg/__init__.py": "", "pkg/a/__init__.py": "X = 1\n", "pkg/a/old.py": "OLD = 1\n"}
        seen, gone = ["pkg/__init__.py", "pkg/a/old.py"], ["pkg/a/old.py"]
    base["tests/test_core.py"] = "def test_f():\n    assert True\n"
    d = "pkg/a"
    new_test = {d + "/tests/test_new.py": "def test_new():\n    pass\n"}
    test_patch = _git_patch(tmp_path, base, lambda r: _write(r, new_test), name="tp_repo")
    patch = _git_patch(tmp_path, base, lambda r: [os.remove(r / p) for p in gone])
    world = _world(_seen({p: base[p] for p in seen}))
    real, run, err = _prepare(tmp_path, base, world, patch, test_patch)
    assert err is None
    assert d in (run / UNKNOWN_INIT_MANIFEST).read_text().split()
    probe = GETATTR.format(m=d.replace("/", "."))
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["1"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, run, probe)
    # it came back as an empty namespace package: `no X`, with nothing logged
    assert r.stdout.split() == ["no", "X"], r.stderr
    assert f"undef {d}/__init__.py.X" in _main(hits), hits


def test_a_directory_the_candidate_and_the_test_patch_empty_is_gone(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n",
            "pkg/legacy/__init__.py": "OLD = 1\n", "pkg/legacy/test_legacy.py": "def test_old():\n    pass\n",
            "tests/test_core.py": "def test_f():\n    from pkg.core import f\n    assert f() == 1\n"}

    def tp_change(r):
        os.remove(r / "pkg/legacy/test_legacy.py")
        (r / "tests/test_core.py").write_text("def test_f():\n    from pkg.core import f\n    assert f() == 2\n")

    def cand(r):
        os.remove(r / "pkg/legacy/test_legacy.py")
        os.remove(r / "pkg/legacy/__init__.py")
        (r / "pkg/core.py").write_text("def f():\n    return 2\n")
    test_patch = _git_patch(tmp_path, base, tp_change, name="tp_repo")
    patch = _git_patch(tmp_path, base, cand)
    seen = _seen({p: t for p, t in base.items() if not dyn_run.is_verifier(p)})
    world = _world(seen, complete_dirs={"pkg", "pkg/legacy", "."}, dirs_exist={"pkg", "pkg/legacy", "tests"})
    real, run, err = _prepare(tmp_path, base, world, patch, test_patch)
    assert err is None
    probe = ("import os, sys\nsys.path.insert(0, os.getcwd())\nprint(os.path.isdir('pkg/legacy'))\n"
             "try:\n    import pkg.legacy\n    print('imported')\nexcept ImportError:\n    print('ImportError')\n")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["False", "ImportError"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, run, probe)
    # the test-patch path was skipped, so pkg/legacy was not empty when the patch was applied, and
    # the run then removed the file: an empty directory, `True imported`, with nothing logged
    assert r.stdout.split() == ["False", "ImportError"], r.stderr


# --- parts that are not applied -----------------------------------------------------------------------

def test_a_part_whose_paths_git_quoted_is_not_applied(tmp_path):
    base = {"pkg/__init__.py": "", "pkg/a.txt": "one\ntwo\n", "pkg/café.txt": "hello\n"}

    def change(r):
        (r / "pkg/a.txt").write_text("one\nTWO\n")
        os.remove(r / "pkg/café.txt")
    patch = _git_patch(tmp_path, base, change)
    assert 'diff --git "a/pkg/caf' in patch
    real = _tree(tmp_path, base, "real")
    assert dyn_run.git_apply(str(real), patch) and sorted(os.listdir(real / "pkg")) == ["__init__.py", "a.txt"]
    parts = split_patch_ops(patch)
    # its 'deleted file mode' line and its hunk went to the part before it: pkg/a.txt was deleted
    assert parts["pkg/a.txt"]["deleted"] is False and len(parts["pkg/a.txt"]["hunks"]) == 1
    dst = _regime(tmp_path, base, _world(_seen(base), complete_dirs={"pkg"}), whole=list(base))
    with pytest.raises(PatchFailed, match="quoted"):
        apply_patch_edits(str(dst), patch)


def test_a_copy_beside_a_change_of_its_source_is_not_applied(tmp_path):
    base = {"pkg/__init__.py": "", "pkg/k.py": "".join(f"L{i} = {i}\n" for i in range(30))}

    def change(r):
        shutil.copy(r / "pkg/k.py", r / "pkg/a_copy.py")
        (r / "pkg/k.py").write_text((r / "pkg/k.py").read_text().replace("L3 = 3", "L3 = 33"))
    patch = _git_patch(tmp_path, base, change, "-C", "-C")
    assert "copy from pkg/k.py" in patch
    real = _tree(tmp_path, base, "real")
    assert dyn_run.git_apply(str(real), patch) and (real / "pkg/a_copy.py").exists()
    dst = _regime(tmp_path, base, _world(_seen(base), complete_dirs={"pkg"}))
    # keyed by old path, the change hid the copy: no copy made, nothing logged
    with pytest.raises(PatchFailed, match="same old path"):
        apply_patch_edits(str(dst), patch)


@pytest.mark.parametrize("into", [True, False], ids=["into a test-patch path", "out of one"])
def test_a_rename_between_a_test_patch_path_and_another_is_not_applied(tmp_path, into):
    base = {"pkg/__init__.py": "", "pkg/helpers.py": "def helper():\n    return 1\n",
            "pkg/test_support.py": "SUPPORT = 1\n", "tests/test_core.py": "def test_f():\n    assert True\n"}
    # the test patch adds tests/helpers.py and changes pkg/test_support.py
    tp_files = {"tests/helpers.py": "def helper():\n    return 2\n", "pkg/test_support.py": "SUPPORT = 2\n"}
    test_patch = _git_patch(tmp_path, base, lambda r: _write(r, tp_files), name="tp_repo")
    if into:
        patch = _git_patch(tmp_path, base, lambda r: os.rename(r / "pkg/helpers.py", r / "tests/helpers.py"))
    else:
        patch = _git_patch(tmp_path, base, lambda r: os.rename(r / "pkg/test_support.py", r / "pkg/support.py"))
    assert "rename from" in patch
    world = _world(_seen({p: t for p, t in base.items() if not dyn_run.is_verifier(p)}), complete_dirs={"pkg", "."})
    real, run, err = _prepare(tmp_path, base, world, patch, test_patch)
    if into:  # git apply moved it away; the run restored the test patch's tests/helpers.py
        assert not (real / "pkg/helpers.py").exists()
    else:  # git apply moved it out; the run restored the test patch's pkg/test_support.py
        assert (real / "pkg/support.py").read_text() == "SUPPORT = 1\n"
    # skipped whole, the module stayed where git apply moved it from, or was never made
    assert isinstance(err, PatchFailed) and "test-patch path" in str(err)


def test_a_patch_saved_with_crlf_line_ends_is_not_applied(tmp_path):
    base = {"pkg/__init__.py": "", "pkg/conf.txt": "a\nb\nc\n"}
    patch = _git_patch(tmp_path, base, lambda r: _write(r, {"pkg/conf.txt": "a\nB\nc\n", "pkg/new.txt": "x\ny\n"}))
    patch = patch.replace("\n", "\r\n")
    real = _tree(tmp_path, base, "real")
    assert dyn_run.git_apply(str(real), patch)  # GNU patch, which strips the CRs
    assert (real / "pkg/new.txt").read_bytes() == b"x\ny\n"
    dst = _regime(tmp_path, base, _world(_seen(base), complete_dirs={"pkg"}), whole=["pkg/conf.txt"])
    # the CRs were kept: other bytes than the real file's, with nothing logged
    with pytest.raises(PatchFailed, match="CR"):
        apply_patch_edits(str(dst), patch)


def _links(r):
    os.makedirs(r / "docs", exist_ok=True)
    os.symlink("../README.md", r / "docs/INDEX.md")


def test_a_link_the_patch_retargets_is_not_written_through(tmp_path):
    base = {"pkg/__init__.py": "", "README.md": "readme\n", "CHANGES.md": "changes\n"}

    def change(r):
        os.remove(r / "docs/INDEX.md")
        os.symlink("../CHANGES.md", r / "docs/INDEX.md")
    patch = _git_patch(tmp_path, base, change, pre=_links)
    assert "120000" in patch
    real = _tree(tmp_path, base, "real", _links)
    assert dyn_run.git_apply(str(real), patch) and os.readlink(real / "docs/INDEX.md") == "../CHANGES.md"
    dst = _regime(tmp_path, base, _world(_seen(base), complete_dirs={"docs", "."}), binary=["docs/INDEX.md"],
                  pre=_links)
    with pytest.raises(PatchFailed, match="120000"):
        apply_patch_edits(str(dst), patch)
    # it was written through the link: README.md held the new link's text
    assert (dst / "README.md").read_text() == "readme\n"


# --- what the parts that are applied make -------------------------------------------------------------

def test_a_file_ends_as_the_patch_ends_it(tmp_path, py):
    rows = "".join(f"row {i}\n" for i in range(20))
    base = {"pkg/__init__.py": "", "pkg/VERSION": "1.2.3", "pkg/data.txt": rows + "last row",
            "pkg/notes.txt": "one", "pkg/list.txt": "a\nb\n"}

    def change(r):
        (r / "pkg/VERSION").write_text("1.2.4")  # no newline before or after
        (r / "pkg/data.txt").write_text(rows.replace("row 2\n", "row two\n") + "last row")  # far from the end
        (r / "pkg/notes.txt").write_text("one\ntwo\n")  # the patch adds one
        (r / "pkg/list.txt").write_text("a\nb\nc")  # the patch takes it away
        (r / "pkg/template.txt").write_text("Hello {name}!")  # a new file without one
    patch = _git_patch(tmp_path, base, change)
    assert patch.count("\\ No newline at end of file") == 5
    real = _tree(tmp_path, base, "real")
    assert dyn_run.git_apply(str(real), patch)
    dst = _regime(tmp_path, base, _world({}, complete_dirs={"pkg", "."}), whole=list(base))
    apply_patch_edits(str(dst), patch)
    paths = ["pkg/VERSION", "pkg/data.txt", "pkg/notes.txt", "pkg/list.txt", "pkg/template.txt"]
    # each gained a final newline (and notes.txt kept it where it was, list.txt where it had none)
    assert _bytes(dst, paths) == _bytes(real, paths)


def test_a_module_known_only_to_exist_stays_partial_where_a_patch_moves_it(tmp_path, py):
    body = "".join(f"V{i} = {i}\n" for i in range(1, 9))
    base = {"pkg/__init__.py": "", "pkg/old/__init__.py": "X = 1\n" + body, "pkg/old/m.py": "M = 1\n"}

    def change(r):
        os.makedirs(r / "pkg/new")
        os.rename(r / "pkg/old/__init__.py", r / "pkg/new/__init__.py")
        os.rename(r / "pkg/old/m.py", r / "pkg/new/m.py")
        with open(r / "pkg/new/__init__.py", "a") as fh:
            fh.write("Z = 3\n")
    patch = _git_patch(tmp_path, base, change)
    real = _tree(tmp_path, base, "real")
    assert dyn_run.git_apply(str(real), patch)
    world = _world(_seen({"pkg/__init__.py": "", "pkg/old/m.py": "M = 1\n"}))
    world["exists"] |= {"pkg/old/__init__.py"}  # known only to exist
    dst = _regime(tmp_path, base, world)
    assert "pkg/old/__init__.py" in (dst / PARTIAL_MANIFEST).read_text().split()
    apply_patch_edits(str(dst), patch)
    assert (dst / PARTIAL_MANIFEST).read_text().split() == ["pkg/new/__init__.py"]
    probe = ("import os, sys\nsys.path.insert(0, os.getcwd())\nimport pkg.new\n"
             "print(getattr(pkg.new, 'X', 'no X'), pkg.new.Z)\n")
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["1", "3"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # the moved module was no longer partial: `no X 3`, with nothing logged. It stays an __init__.py
    # whose statements are unknown, the patch's line too (a fragment of it is not run), so its
    # import is logged, and so is each name it lacks
    assert r.stdout.split() == [], r.stderr
    assert {"stub pkg.new", "undef pkg/new/__init__.py.X", "undef pkg/new/__init__.py.Z"} <= set(_main(hits)), hits


def _modes(r):
    for p in ("bin/tool.sh", "bin/exec.sh"):
        os.chmod(r / p, 0o755)


def test_a_file_takes_the_mode_the_patch_gives_it(tmp_path, py):
    base = {"pkg/__init__.py": "", "bin/tool.sh": "#!/bin/sh\necho tool\n", "bin/run.sh": "#!/bin/sh\necho run\n",
            "bin/exec.sh": "#!/bin/sh\necho one\necho two\n", "bin/plain.sh": "#!/bin/sh\necho plain\n"}
    shown = ("scripts/tool.sh", "bin/run.sh", "scripts/exec.sh", "scripts/new.sh", "bin/plain.sh")

    def change(r):
        os.makedirs(r / "scripts")
        os.rename(r / "bin/tool.sh", r / "scripts/tool.sh")  # a rename that makes it not executable
        os.chmod(r / "scripts/tool.sh", 0o644)
        os.chmod(r / "bin/run.sh", 0o755)  # a mode change alone
        os.rename(r / "bin/exec.sh", r / "scripts/exec.sh")  # an executable moved with an edit
        (r / "scripts/exec.sh").write_text("#!/bin/sh\necho one\necho TWO\n")
        _write(r, {"scripts/new.sh": "#!/bin/sh\necho new\n"})  # a new executable
        os.chmod(r / "scripts/new.sh", 0o755)
    patch = _git_patch(tmp_path, base, change, pre=_modes)
    assert "new mode 100755" in patch and "new file mode 100755" in patch
    real = _tree(tmp_path, base, "real", _modes)
    assert dyn_run.git_apply(str(real), patch)
    dst = _regime(tmp_path, base, _world({}, complete_dirs={"bin", "."}), whole=list(base), pre=_modes)
    apply_patch_edits(str(dst), patch)
    probe = (f"import os, stat\nfor p in {shown!r}:\n"
             "    print(p, os.access(p, os.X_OK), oct(stat.S_IMODE(os.stat(p).st_mode)))\n")
    r1, h1 = _run(py, tmp_path, real, probe)
    assert "scripts/new.sh True" in r1.stdout and _main(h1) == [], (r1.stderr, h1)
    r2, h2 = _run(py, tmp_path, dst, probe)
    # no mode was set: each kept the one it had, or was made 0o644
    assert r2.stdout == r1.stdout and _main(h2) == [], (r2.stdout, r1.stdout, h2)


def test_a_mode_change_alone_keeps_what_is_known_of_the_module(tmp_path):
    src = "import os\n\n\ndef f():\n    return os.sep\n\n\ndef g():\n    return 2\n"
    base = {"pkg/__init__.py": "", "pkg/core.py": src}
    patch = _git_patch(tmp_path, base, lambda r: os.chmod(r / "pkg/core.py", 0o755))
    assert "new mode 100755" in patch
    seen = _seen({"pkg/__init__.py": ""})
    seen["pkg/core.py"] = {4: "def f():", 5: "    return os.sep"}  # a trace showed f only
    world = _world(seen, lengths={"pkg/__init__.py": 0, "pkg/core.py": 9})
    dst = _regime(tmp_path, base, world)
    side = json.loads((dst / KNOWN_SIDECAR).read_text())
    before = (dst / "pkg/core.py").read_bytes()
    assert "pkg/core.py" in side
    apply_patch_edits(str(dst), patch)
    # its sidecar entry was dropped, and it was written again as text, not executable
    assert json.loads((dst / KNOWN_SIDECAR).read_text()) == side
    assert (dst / "pkg/core.py").read_bytes() == before and os.access(dst / "pkg/core.py", os.X_OK)


def test_a_patch_deletes_a_link_wherever_it_points(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "README.md": "readme\n", "docs/guide.txt": "guide\n"}

    def pre(r):
        os.symlink("../README.md", r / "docs/README.md")

    def change(r):
        os.remove(r / "docs/README.md")
        os.remove(r / "docs/guide.txt")
    patch = _git_patch(tmp_path, base, change, pre=pre)
    real = _tree(tmp_path, base, "real", pre)
    assert dyn_run.git_apply(str(real), patch)
    # the trace never saw README.md: the link, copied as a regime copies what is not text, dangles
    seen = _seen({"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "docs/guide.txt": "guide\n"})
    dst = _regime(tmp_path, base, _world(seen, complete_dirs={"docs"}), binary=["docs/README.md"], pre=pre)
    assert os.path.islink(dst / "docs/README.md") and not os.path.exists(dst / "docs/README.md")
    apply_patch_edits(str(dst), patch)
    probe = "import os\nprint(os.path.isdir('docs'), os.path.lexists('docs/README.md'))\n"
    r, hits = _run(py, tmp_path, real, probe)
    assert r.stdout.split() == ["False", "False"] and _main(hits) == [], (r.stderr, hits)
    r, hits = _run(py, tmp_path, dst, probe)
    # the link stayed (os.path.exists follows it), and so did docs: `True True`, with nothing logged
    assert r.stdout.split() == ["False", "False"], r.stderr


def test_a_binary_rename_moves_over_a_file_that_is_there(tmp_path):
    base = {"pkg/__init__.py": "", "data/a.bin": PNG + b"a", "data/b.bin": PNG + b"b"}
    patch = ("diff --git a/data/a.bin b/data/b.bin\nsimilarity index 90%\nrename from data/a.bin\n"
             "rename to data/b.bin\nindex 1111111..2222222 100644\n"
             "Binary files a/data/a.bin and b/data/b.bin differ\n")
    real = _tree(tmp_path, base, "real")
    assert dyn_run.git_apply(str(real), patch)  # GNU patch: git apply refuses a part with no data
    assert not (real / "data/a.bin").exists() and (real / "data/b.bin").read_bytes() == PNG + b"a"
    dst = _regime(tmp_path, base, _world(_seen({"pkg/__init__.py": ""}), complete_dirs={"data"}),
                  binary=["data/a.bin", "data/b.bin"])
    apply_patch_edits(str(dst), patch)  # it failed: the run withheld its verdict
    assert not (dst / "data/a.bin").exists() and (dst / "data/b.bin").read_bytes() == PNG + b"a"


def test_split_patch_ops_reads_the_end_of_file_markers_and_modes():
    patch = ("diff --git a/x b/x\nindex 1..2 100755\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n"
             "\\ No newline at end of file\n+b\n\\ No newline at end of file\n"
             "diff --git a/y b/y\nnew file mode 100644\n--- /dev/null\n+++ b/y\n@@ -0,0 +1 @@\n+c\n"
             "\\ No newline at end of file\n"
             "diff --git a/z b/z\n--- a/z\n+++ b/z\n@@ -1,2 +1,2 @@\n-d\n+D\n e\n\\ No newline at end of file\n")
    parts = split_patch_ops(patch)
    assert parts["x"].get("old_nonl") and parts["x"].get("new_nonl") and parts["x"]["index_mode"] == "100755"
    assert parts["x"]["hunks"] == [(1, 1, [("-", "a"), ("+", "b")])]
    assert not parts["y"].get("old_nonl") and parts["y"].get("new_nonl") and parts["y"]["mode"] == "100644"
    assert parts["z"].get("old_nonl") and parts["z"].get("new_nonl")


# --- a verifier footprint's tree facts ----------------------------------------------------------------

def _fp_regime(tmp_path, py, base, script):
    """A footprint regime as dyn_run builds one: ``script`` run in the real base checkout with the
    open log; the text files it opened, whole; its tree facts. Returns (base, regime, facts)."""
    b = _tree(tmp_path, base, "base")
    fp, log = tmp_path / "fp", tmp_path / "open.log"
    shutil.copytree(b, fp)
    r, _ = _run(py, tmp_path, fp, script, GHOST_OPEN_LOG=str(log))
    assert r.returncode == 0, r.stderr
    manifest = sorted(base)
    text = [p for p in manifest if dyn_run.is_text_file(os.path.join(b, p))]
    recs = [x for x in TaskEnv.open_records(str(log)) if x not in ("t.py", "S t.py", "U t.py")]
    facts = access_facts(recs, text, manifest)
    lines = {p: {k + 1: x for k, x in enumerate(base[p].splitlines())} for p in text if p in facts["opened"]}
    world = {"lines": lines, "lengths": {p: len(d) for p, d in lines.items()}, "exists": set(lines),
             "withheld": {}, **{k: set(facts[k]) for k in dyn_run.TREE_FACTS}}
    world["files_exist"] -= set(lines)
    dst = tmp_path / "regime"
    dyn_run.write_regime(str(dst), str(b), world, set(), [], [p for p in manifest if p not in text])
    return b, dst, facts


def _same_in_own_regime(tmp_path, py, base, script, want):
    b, dst, facts = _fp_regime(tmp_path, py, base, script)
    r, hits = _run(py, tmp_path, b, script)
    assert r.stdout.split() == want, (r.stdout, r.stderr)
    r, hits = _run(py, tmp_path, dst, script)
    assert r.stdout.split() == want and _main(hits) == [], (r.stdout, r.stderr, hits, facts)
    return facts


USES = {
    "chdir": ("import os\nimport pkg.core\nopen('docs/conf.txt').read()\n"
              "try:\n    os.chdir('docs/examples')\n    print('entered')\nexcept OSError as e:\n"
              "    print('failed', type(e).__name__)\n", ["entered"]),
    "popen cwd": ("import subprocess\nimport pkg.core\nopen('docs/conf.txt').read()\n"
                  "try:\n    print('ran', subprocess.run(['true'], cwd='docs/examples').returncode)\n"
                  "except OSError as e:\n    print('failed', type(e).__name__)\n", ["ran", "0"]),
    "chmod": ("import os\nimport pkg.core\nopen('docs/conf.txt').read()\n"
              "try:\n    os.chmod('docs/run.sh', 0o755)\n    print('chmod')\nexcept OSError as e:\n"
              "    print('failed', type(e).__name__)\n", ["chmod"]),
}


@pytest.mark.parametrize("use", sorted(USES))
def test_a_footprint_discloses_a_tracked_path_its_run_used(tmp_path, py, use):
    base = {"pkg/__init__.py": "", "pkg/core.py": "def f():\n    return 1\n", "docs/conf.txt": "c\n",
            "docs/examples/demo.txt": "d\n", "docs/run.sh": "#!/bin/sh\n"}
    script, want = USES[use]
    # its own regime lacked docs/examples (docs/run.sh): `failed FileNotFoundError`, with nothing logged
    facts = _same_in_own_regime(tmp_path, py, base, script, want)
    assert ("docs/run.sh" in facts["files_exist"]) if use == "chmod" else ("docs/examples" in facts["dirs_exist"])


def test_a_footprint_discloses_a_tracked_file_its_run_found_with_lstat(tmp_path, py):
    base = {"pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/templates/base.html": "<b/>\n",
            "pkg/templates/other.html": "<o/>\n"}
    script = ("import glob, os\nopen('pkg/templates/other.html').read()\n"
              "print(os.path.lexists('pkg/templates/base.html'), glob.glob('pkg/templates/base.html'))\n")
    # its own regime lacked base.html: `False []`, with nothing logged at the main tier
    facts = _same_in_own_regime(tmp_path, py, base, script, ["True", "['pkg/templates/base.html']"])
    assert "pkg/templates/base.html" in facts["files_exist"]


@pytest.mark.parametrize("case", ["unlink two below a tracked directory", "mkdir without its parents"])
def test_a_footprint_records_the_topmost_path_the_repository_lacks(tmp_path, py, case):
    if case == "unlink two below a tracked directory":
        base = {"pkg/__init__.py": "", "data/keep.txt": "keep\n"}
        script = ("from pathlib import Path\nimport pkg\nPath('data/out/x.json').unlink(missing_ok=True)\n"
                  "print('ok')\n")
        want, absent = ["ok"], {"data/out"}
    else:
        base = {"pkg/__init__.py": "", "docs/conf.txt": "c\n", "docs/api/index.rst": "i\n"}
        script = ("import os\nopen('docs/conf.txt').read()\n"
                  "try:\n    os.mkdir('docs/api/_build/html')\nexcept FileNotFoundError:\n    print('nobuild')\n")
        want, absent = ["nobuild"], {"docs/api/_build"}
    # recorded as itself, its own regime logged a gap for the tracked directory above it
    facts = _same_in_own_regime(tmp_path, py, base, script, want)
    assert facts["known_absent"] == absent


def test_access_facts_discloses_used_paths_and_records_the_topmost_missing_one():
    files = ["data/keep.txt", "docs/examples/demo.txt", "docs/run.sh", "pkg/__init__.py"]
    facts = access_facts(["U data/out/x.json", "U docs/examples", "U docs/run.sh", "S pkg/__init__.py",
                          "U new/a/b", "U docs/run.sh/x"], files, files)
    assert facts["known_absent"] == {"data/out", "new"}  # not below a file: docs/run.sh/x fails otherwise
    assert {"docs/examples", "docs", "data", "pkg"} <= facts["dirs_exist"]
    assert {"docs/run.sh", "pkg/__init__.py"} <= facts["files_exist"]
