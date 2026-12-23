"""scripts/known_open_counts.py: the links to directories a checkout tracks, and the candidates whose
hunks are not where their headers say, or that git apply refuses, on a repository made here."""
import json
import os
import pickle
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import known_open_counts as K  # noqa: E402

# the test's own repositories, made without the machine's git configuration
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

LINES = [f"x{i} = {i}" for i in range(1, 13)]


def git(*args):
    return subprocess.run(GIT + list(args), env=GIT_ENV, check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path):
    """A bare clone at REPOS/acme__acme.git and its base commit: pkg/a.py; samples/ and a link to it
    (docs/samples -> ../samples); a link to a file, a link out of the tree and a dangling link."""
    work = tmp_path / "work"
    (work / "pkg").mkdir(parents=True)
    (work / "pkg" / "a.py").write_text("\n".join(LINES) + "\n")
    (work / "samples").mkdir()
    (work / "samples" / "one.txt").write_text("1\n")
    (work / "docs").mkdir()
    os.symlink("../samples", work / "docs" / "samples")
    os.symlink("../pkg/a.py", work / "docs" / "a_link.py")
    os.symlink("../../elsewhere", work / "docs" / "outside")
    os.symlink("nothing_here", work / "docs" / "dangling")
    git("-C", str(work), "init", "-q")
    git("-C", str(work), "add", "-A")
    git("-C", str(work), "commit", "-qm", "base")
    base = git("-C", str(work), "rev-parse", "HEAD").strip()
    repos = tmp_path / "repos"
    repos.mkdir()
    git("clone", "-q", "--bare", str(work), str(repos / "acme__acme.git"))
    return str(repos), base


def hunk(start, old, new):
    """A patch of pkg/a.py with one hunk whose header names line ``start``."""
    body = [" " + x for x in old[:1]] + ["-" + x for x in old[1:2]] + ["+" + x for x in new] + [" " + x for x in old[2:]]
    n_old, n_new = len(old), len(old) - 1 + len(new)
    return ("diff --git a/pkg/a.py b/pkg/a.py\n--- a/pkg/a.py\n+++ b/pkg/a.py\n"
            f"@@ -{start},{n_old} +{start},{n_new} @@\n" + "\n".join(body) + "\n")


PATCHES = {
    # at the named lines: the reconstruction and git apply agree
    "good": hunk(5, LINES[4:7], ["x6 = 60"]),
    # the lines of 5-7, but named as at line 2: git apply finds them nearby, the reconstruction
    # would edit lines 2-4
    "offset": hunk(2, LINES[4:7], ["x6 = 60"]),
    # a context line the file does not have: git apply refuses it (GNU patch might take it with fuzz)
    "fuzz": hunk(5, [LINES[4], LINES[5], "x7 = 700"], ["x6 = 60"]),
}


def make_run(tmp_path, base):
    tasks, out = tmp_path / "tasks", tmp_path / "out"
    tasks.mkdir()
    out.mkdir()
    trajs = [{"patch_hash": h, "patch": p} for h, p in PATCHES.items()]
    with open(tasks / "acme__acme-1.pkl", "wb") as fh:
        pickle.dump({"meta": {"repo": "acme/acme", "base_commit": base}, "trajs": trajs}, fh)
    res = {"instance_id": "acme__acme-1",
           "candidates": [{"hash": h, "real": h == "good"} for h in PATCHES],
           "regimes": {"fp_both_funcs": {"runs": {"fuzz": {"verdict": False, "applied": True, "rc": 1}}}}}
    (out / "acme__acme-1.json").write_text(json.dumps(res))
    return str(tasks), str(out)


def test_links_to_directories_only(tmp_path):
    repos, base = make_repo(tmp_path)
    links = K.dir_links(os.path.join(repos, "acme__acme.git"), base)
    assert links == [{"link": "docs/samples", "target": "../samples", "dir": "samples"}]
    assert K.dir_links(os.path.join(repos, "acme__acme.git"), "0" * 40) is None


def test_hunks_off_position_and_git_apply(tmp_path):
    repos, base = make_repo(tmp_path)
    repo = os.path.join(repos, "acme__acme.git")
    assert K.hunks_off_position(repo, base, PATCHES["good"]) == []
    off = K.hunks_off_position(repo, base, PATCHES["offset"])
    assert [(h["path"], h["first_mismatch"], h["why"]) for h in off] == [("pkg/a.py", 2, "lines differ")]
    assert [h["first_mismatch"] for h in K.hunks_off_position(repo, base, PATCHES["fuzz"])] == [7]
    assert K.refused(repo, base, PATCHES["good"])[0] is False
    assert K.refused(repo, base, PATCHES["offset"])[0] is False  # git apply finds it at an offset
    assert K.refused(repo, base, PATCHES["fuzz"])[0] is True
    # a created file has no old lines
    created = "diff --git a/new.py b/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+y = 1\n"
    assert K.hunks_off_position(repo, base, created) == []


def test_count_over_a_run(tmp_path, capsys):
    repos, base = make_repo(tmp_path)
    tasks, out = make_run(tmp_path, base)
    js = tmp_path / "counts.json"
    assert K.main(["known_open_counts.py", tasks, out, repos, "--json", str(js)]) == 0
    rep = json.loads(js.read_text())
    assert rep["tasks"] == 1 and rep["graded_candidates"] == 3 and rep["unchecked"] == []
    assert [t["task"] for t in rep["with_dir_links"]] == ["acme__acme-1"]
    assert sorted(t["candidate"] for t in rep["off_position"]) == ["fuzz", "offset"]
    assert [(t["candidate"], t["real"]) for t in rep["git_apply_refused"]] == [("fuzz", False)]
    assert rep["git_apply_refused"][0]["regimes"] == {"fp_both_funcs": {"verdict": False, "applied": True, "rc": 1}}
    printed = capsys.readouterr().out
    assert "tasks whose checkout tracks a link to a directory: 1" in printed
    assert "docs/samples -> ../samples" in printed


def test_a_task_without_its_input_is_unchecked(tmp_path):
    repos, base = make_repo(tmp_path)
    tasks, out = make_run(tmp_path, base)
    os.remove(os.path.join(tasks, "acme__acme-1.pkl"))
    rep = K.count(tasks, out, repos)
    assert rep["tasks"] == 0 and rep["unchecked"] == [{"task": "acme__acme-1", "why": "no input"}]
