"""Regression tests for the review of disclosure on demand at scale (branch ask/scale): the owner's
answers (ghostrepo/ask.py), the rounds (scripts/ask_run.py), the analysis (scripts/analyze_ask.py)
and the protocol of the run (results/ask_protocol.md). Each test names the finding it covers and
fails on the code and text before the fix.

Soundness of the answers:

* F1: a listed directory whose own path has a name the builder makes nothing below (``pkg/venv``,
  ``pkg/.eggs``, a directory named ``conf.py``) was taken for whole, and built empty.
* F2: bytecode (``__pycache__``) and package metadata (``*.egg-info``, ``*.dist-info``) did not keep a
  directory open, so a listing of it lacked them with nothing logged; what the install wrote, which
  every build copies as it is, does not keep it open.
* F3, R1: a missing path the world implied was recorded nowhere, so a directory a run made there, or
  the copy a candidate's patch made (without the directory whole), logged a main-tier record every
  round, and the start ended ``nothing_new``.

The rounds and their analysis:

* R2: an answer that made a file whole without a new line counted as nothing new.
* R3, R4, P3, R9: the candidates' measures counted base and gold.
* R5: a probe of a path the owner had said is missing asked again every round, so a stall on a
  signal that names nothing was filed as ``nothing_new_answered``.
* R6: ``absent_only`` takes the runs for deterministic, which nothing said.
* R7, R8: a record whose first start raised was summarized; a task stopped by an error before its
  later starts counted as covered fully, pooled.
* R10: a round that asked the owner nothing logged ``list_above_missing``.

The protocol:

* P1, P12: the freeze; P2: a task the rebuilt environment does not reproduce; P4: candidates without
  a held-out real verdict; P5: the recount; P6: the intervals; P7: the task-building program; P8:
  restarts and failures of the machine; P9, P10, P11: what the text says of the holes and measures.
"""

import copy
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze_ask  # noqa: E402
import ask_run  # noqa: E402
from analyze_dyn import boot_ci, exact_ci  # noqa: E402
from dyn_run import ghost_from_world, install_outputs, is_verifier, write_regime  # noqa: E402
from ghostrepo.ask import Oracle, blocks_verdict, disclose, drop_answered, map_hits, requests_from_run  # noqa: E402
from ghostrepo.ghost import SITECUSTOMIZE, apply_patch_edits  # noqa: E402

from test_fix13_ask import _ask, _log  # noqa: E402

PROTOCOL = os.path.join(ROOT, "results", "ask_protocol.md")


def _text(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _flat(text):
    return re.sub(r"\s+", " ", text)


def _write(base, files):
    for p, text in files.items():
        (base / p).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            (base / p).write_bytes(text)
        else:
            (base / p).write_text(text)


def _checkout(base, files, untracked=None):
    """A real checkout of ``files`` (tracked) and ``untracked`` (what an install wrote), and what
    scripts/ask_run.py derives from it: the oracle (with the install's outputs ``copied``), the
    lines of its text files outside the verifier, the verifier, and the install's outputs."""
    _write(base, files)
    _write(base, untracked or {})
    manifest = sorted(files)
    arts, art_dirs = install_outputs(str(base), manifest)
    W = [p for p in manifest if not is_verifier(p)]
    V = [p for p in manifest if is_verifier(p)]
    oracle = Oracle(str(base), W, copied=set(arts) | set(art_dirs)) if arts or art_dirs else Oracle(str(base), W)
    lines = {p: (base / p).read_text().split("\n")[:-1] for p in W}
    return oracle, lines, V, arts, art_dirs


def _env(tmp_path, root, tag):
    site = tmp_path / f"site_{tag}"
    site.mkdir(exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    log = tmp_path / f"hits_{tag}.log"
    return log, dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
                     PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")


def _run(tmp_path, root, code, tag):
    """``code`` run in ``root`` with the hooks, from a script outside it (no listing shows it): what
    it printed and what it logged, but the programs it started."""
    log, env = _env(tmp_path, root, tag)
    if log.exists():
        log.unlink()
    script = tmp_path / f"{tag}_t.py"
    script.write_text(code)
    r = subprocess.run([sys.executable, str(script)], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    hits = [h for h in log.read_text().split("\n") if h and not h.startswith("extproc ")] if log.exists() else []
    return r.stdout.strip(), hits


def _hd(hits):
    out: dict = {}
    for h in hits:
        out[h.split(" ", 1)[0]] = out.get(h.split(" ", 1)[0], 0) + 1
    return out


def _blocked(hits):
    return blocks_verdict(_hd(hits), hits)


# --- F1: a directory whose own path the builder makes nothing below -----------------------------


VENV = {"README.md": "# r\n", "setup.py": "x = 1\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n",
        "pkg/venv/__init__.py": "", "pkg/venv/core.py": "def make():\n    return 1\n", "pkg/venv/utils.py": "U = 1\n",
        "lib/.eggs/README.txt": "eggs\n", "lib/conf.py/data.txt": "d\n",
        "tests/test_x.py": "def test_x():\n    pass\n"}


def test_a_directory_whose_own_path_the_builder_makes_nothing_below_is_not_taken_whole(tmp_path):
    # F1: as hatch's src/hatch/venv. The listing named pkg/venv's files, which from_world does not
    # make (a name it takes for the checkout's own state), and took pkg/venv for whole: it was built
    # empty, and a probe or an import of its files logged at the any tier only
    real = tmp_path / "real"
    oracle, lines, V, arts, art_dirs = _checkout(real, VENV)
    for d in ("pkg/venv", "lib/.eggs", "lib/conf.py", "pkg/venv/"):
        assert oracle.holds_unlisted(d), d
    assert not oracle.holds_unlisted(".")
    world = {"lines": {"pkg/core.py": {1: "X = 1"}, "pkg/__init__.py": {}},
             "lengths": {"pkg/core.py": 1, "pkg/__init__.py": 0}, "exists": {"pkg/core.py", "pkg/__init__.py"}}
    # what a run's probe of pkg/venv asks (a data gap: a file or a directory, the owner knows which)
    reqs = requests_from_run(["datagap pkg/venv"], [], str(real))
    assert ("dir", "pkg/venv") in reqs
    got = disclose(world, oracle, reqs, lines, is_verifier)
    assert "pkg/venv" not in world["complete_dirs"] and "pkg/venv" not in got["complete"]
    assert {"pkg/venv/core.py", "pkg/venv/utils.py"} <= world["files_exist"]  # the names, still
    assert "pkg/venv" not in ghost_from_world(world).complete_dirs
    dst = tmp_path / "r1"
    write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
    out, hits = _run(tmp_path, dst, "import os\nprint(os.path.exists('pkg/venv/core.py'), os.listdir('pkg/venv'))\n"
                     "try:\n    import pkg.venv.utils\nexcept ImportError:\n    print('import failed')\n", "f1")
    # the build lacks them: the run must abstain (a main-tier record), as it did not before
    assert _blocked(hits), (out, hits)
    # and above a name made up in it (list_above_missing): not listed
    world = {"lines": {"pkg/__init__.py": {}}, "lengths": {"pkg/__init__.py": 0}, "exists": {"pkg/__init__.py"}}
    got = disclose(world, oracle, [("file", "pkg/venv/tmp-3f2a.cfg")], lines, is_verifier, list_above_missing=True)
    assert got["listed"] == set() and "pkg/venv" not in world["complete_dirs"]


# --- F2: bytecode and package metadata ------------------------------------------------------------


PLUGINS = {"README.md": "# r\n", "pkg/__init__.py": "", "pkg/plugins/__init__.py": "", "pkg/plugins/a.py": "A = 1\n",
           "pkg/_vendor/__init__.py": "", "pkg/_vendor/six.py": "S = 1\n",
           "pkg/_vendor/six-1.16.0.dist-info/METADATA": "Name: six\nVersion: 1.16.0\n",
           "tests/test_x.py": "def test_x():\n    pass\n"}


def test_a_listing_of_a_directory_holding_bytecode_or_package_metadata_stays_a_gap(tmp_path):
    # F2: install-written bytecode (an install that imports its package compiles it in the
    # checkout; dyn_run.install_outputs does not walk __pycache__, so no regime copies it) and a
    # vendored package's metadata that git tracks (the builder makes no name it takes for the
    # checkout's state). Known whole, the directory listed without them, with nothing logged
    real = tmp_path / "real"
    oracle, lines, V, arts, art_dirs = _checkout(real, PLUGINS, {"pkg/plugins/__pycache__/a.cpython-39.pyc": b"\0"})
    assert oracle.holds_unlisted("pkg/plugins") and oracle.holds_unlisted("pkg/_vendor")
    world = {"lines": {"pkg/plugins/a.py": {1: "A = 1"}, "pkg/_vendor/six.py": {1: "S = 1"}},
             "lengths": {"pkg/plugins/a.py": 1, "pkg/_vendor/six.py": 1},
             "exists": {"pkg/plugins/a.py", "pkg/_vendor/six.py"}}
    got = disclose(world, oracle, [("dir", "pkg/plugins"), ("dir", "pkg/_vendor")], lines, is_verifier)
    assert not {"pkg/plugins", "pkg/_vendor"} & world["complete_dirs"], got["complete"]
    dst = tmp_path / "r"
    write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
    for d in ("pkg/plugins", "pkg/_vendor"):
        out, hits = _run(tmp_path, dst, f"import os\nprint(sorted(os.listdir({d!r})))\n", d.replace("/", "_"))
        assert sorted(os.listdir(real / d)) != eval(out)  # the build lacks an entry the checkout has
        assert _blocked(hits), (d, out, hits)  # and the run abstains


def test_what_every_build_copies_as_it_is_does_not_keep_a_directory_open(tmp_path):
    # F2's exception: a project's egg-info the install wrote is one of its outputs, which every
    # build copies as it is (dyn_run.write_regime), so the root that holds it is listed whole, and
    # its listing in the build is the checkout's; bytecode beside it keeps it open
    files = {"README.md": "# r\n", "setup.py": "x = 1\n", "acme/__init__.py": "", "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, lines, V, arts, art_dirs = _checkout(real, files, {"acme.egg-info/PKG-INFO": "Name: acme\n"})
    assert "acme.egg-info" in art_dirs and not oracle.holds_unlisted(".")
    assert Oracle(str(real), oracle.files).holds_unlisted(".")  # nothing copied (ghostrepo disclose)
    world = {"lines": {}, "lengths": {}, "exists": set()}
    disclose(world, oracle, [("dir", ".")], lines, is_verifier)
    assert "." in world["complete_dirs"]
    dst = tmp_path / "r"
    write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
    out, hits = _run(tmp_path, dst, "import os\nprint(sorted(x for x in os.listdir('.') if not x.startswith('.ghost')))\n", "eg")
    assert eval(out) == sorted(os.listdir(real)) and not _blocked(hits), (out, hits)
    (real / "__pycache__").mkdir()
    (real / "__pycache__" / "setup.cpython-39.pyc").write_bytes(b"\0")
    assert oracle.holds_unlisted(".")


# --- F3 and R1: a missing path the world implied --------------------------------------------------


def test_a_directory_a_run_makes_where_the_world_implied_nothing_is_quiet_the_next_round(tmp_path):
    # F3: the root known whole, the run probes output, makes it and lists it: the listing of a
    # directory the run made is quiet only at or below a path known absent (_ghost_at_absent)
    files = {"README.md": "# r\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, lines, V, arts, art_dirs = _checkout(real, files)
    world = {"lines": {"pkg/core.py": {1: "X = 1"}, "pkg/__init__.py": {}},
             "lengths": {"pkg/core.py": 1, "pkg/__init__.py": 0}, "exists": {"pkg/core.py", "pkg/__init__.py"}}
    disclose(world, oracle, [("dir", ".")], lines, is_verifier)
    code = "import os\nif not os.path.exists('output'):\n    os.makedirs('output')\nprint(os.listdir('output'))\n"
    seen = []
    for n in range(2):
        dst = tmp_path / f"r{n}"
        write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
        _, hits = _run(tmp_path, dst, code, f"f3_{n}")
        got = disclose(world, oracle, requests_from_run(hits, [], str(dst)), lines, is_verifier)
        seen.append((_blocked(hits), got["known_absent"]))
    # round 1 asks, and the answer is new (ask_run goes on); round 2 is quiet
    assert seen == [(True, {"output"}), (False, set())], seen


def test_a_candidate_whose_patch_empties_a_directory_gets_its_verdict(tmp_path):
    # R1: data and data/sub known whole; the candidate deletes data/sub's only file, and the copy it
    # runs in no longer holds data whole (ghost.apply_patch_edits), so its probe of data/missing.csv
    # is a data gap there, which only the path known absent ends
    files = {"README.md": "# r\n", "data/a.csv": "a\n", "data/sub/only.txt": "x\n", "pkg/__init__.py": "",
             "pkg/core.py": "X = 1\n", "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, lines, V, arts, art_dirs = _checkout(real, files)
    patch = ("diff --git a/data/sub/only.txt b/data/sub/only.txt\ndeleted file mode 100644\n"
             "--- a/data/sub/only.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
    disclose(world, oracle, [("dir", "data"), ("dir", "data/sub"), ("file", "data/sub/only.txt")], lines, is_verifier)
    assert {"data", "data/sub"} <= world["complete_dirs"]
    seen = []
    for n in range(2):
        dst = tmp_path / f"recon{n}"
        write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
        run = tmp_path / f"run{n}"
        subprocess.run(["cp", "-a", str(dst), str(run)], check=True)
        apply_patch_edits(str(run), patch)
        _, hits = _run(tmp_path, run, "import os\nprint(os.path.exists('data/missing.csv'))\n", f"r1_{n}")
        got = disclose(world, oracle, requests_from_run(map_hits(hits, str(run), str(dst), patch), [], str(dst)),
                       lines, is_verifier)
        seen.append((_blocked(hits), got["known_absent"]))
    assert seen == [(True, {"data/missing.csv"}), (False, set())], seen


# --- R2: an answer that makes a file whole --------------------------------------------------------


def test_an_answer_that_only_makes_a_file_whole_is_new(tmp_path):
    # R2: an empty data file the world knew only to exist, and one whose five lines a trace showed
    # but not its length: the answer adds no line, and the next build has them whole
    files = {"README.md": "# r\n", "data/empty.txt": "", "data/five.txt": "1\n2\n3\n4\n5\n",
             "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, lines, V, arts, art_dirs = _checkout(real, files)
    world = {"lines": {"data/five.txt": {k: str(k) for k in range(1, 6)}}, "lengths": {},
             "exists": {"data/empty.txt", "data/five.txt"}}
    code = "print(repr(open('data/empty.txt').read()), len(open('data/five.txt').read()))\n"
    dst = tmp_path / "r0"
    write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
    _, hits = _run(tmp_path, dst, code, "r2_0")
    assert _blocked(hits), hits
    got = disclose(world, oracle, requests_from_run(hits, [], str(dst)), lines, is_verifier)
    # each file made whole counts once (ask_run's nothing_new no longer fires) ...
    assert got["lines"] == 2 and got["shown"] == {}, got
    # ... and asked again, it is nothing new
    assert disclose(copy.deepcopy(world), oracle, requests_from_run(hits, [], str(dst)), lines, is_verifier)["lines"] == 0
    dst = tmp_path / "r1"
    write_regime(str(dst), str(real), world, set(), V, [], arts, art_dirs)
    out, hits = _run(tmp_path, dst, code, "r2_1")
    assert out == "'' 10" and not _blocked(hits), (out, hits)


# --- R5: a probe of a path known absent asks nothing again ----------------------------------------


def test_a_probe_of_a_path_known_absent_asks_nothing_again():
    hits, un = drop_answered(["nofile settings.yaml", "nofile data/gone/x.csv", "nofile other.cfg",
                              "datagap settings.yaml", "gap ?"], [], set(), {"settings.yaml", "data/gone"})
    assert hits == ["nofile other.cfg", "datagap settings.yaml", "gap ?"]


def test_a_stall_on_a_signal_that_names_nothing_is_counted_as_one(tmp_path, monkeypatch):
    # R5: the bad candidate logs a gap whose location is unknown, and probes settings.yaml, which the
    # repository lacks. Once that is answered, its probe logs nofile, which asked the same again: the
    # start was filed as nothing_new_answered, with the file request accounting for it
    res = _ask(tmp_path, monkeypatch, rounds=8, fresh=False, blocked="X = 3")
    for name in ("trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["ended"], s["unresolved"]) == (2, "nothing_new", ["bad"]), name
        assert _log(s, "requests")[-1] == 0 and _log(s, "candidate_requests")[-1] == 0, name
    a = analyze_ask.summarize([dict(res, instance_id="acme__acme-1")])
    assert a["trace_f0"]["candidates"]["why_not_full"] == {"nothing_new_no_request": 1}


# --- R10: list_above_missing only where the owner was asked ---------------------------------------


def test_a_round_that_asked_the_owner_nothing_does_not_log_a_listing_asked_for(tmp_path, monkeypatch):
    # R10: round 1 discloses only that settings.yaml is missing; in round 2 every run gets its
    # verdict and nothing is asked
    res = _ask(tmp_path, monkeypatch, fresh=False)
    for name in ("empty", "trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["ended"]) == (2, "verdicts") and _log(s, "pending") == [4, 0], name
        assert _log(s, "list_above_missing") == [False, False], name


# --- R3, R4, P3, R9, R7, R8, P6: the analysis -----------------------------------------------------


def _label(verdict, real, frac, rnd=1):
    return {"round": rnd, "verdict": verdict, "real": real, "frac_bytes": frac, "hits": {}}


def _start(labels, unresolved=(), ended="verdicts", start=0.05, end=None, rounds=3, patchfail=(), requests=0,
           candidate_requests=None, kinds=None):
    log = {"requests": requests, "request_kinds": kinds or ({"file": requests} if requests else {})}
    if candidate_requests is not None:
        log["candidate_requests"] = candidate_requests
        log["candidate_request_kinds"] = {"file": candidate_requests} if candidate_requests else {}
    return {"start": {"frac_bytes": start}, "rounds": rounds, "ended": ended, "capped": ended == "capped",
            "unresolved": list(unresolved), "patchfail": {k: "patchfail x" for k in patchfail}, "stopped": {},
            "labels": labels, "round_log": [log], "end": {"frac_bytes": end if end is not None else 0.6},
            "final_frac_bytes": max([v["frac_bytes"] for v in labels.values()], default=start), "facts_files": 0}


def _records():
    """Made-up ask_run records, after the review's: tA's candidates were all graded by 0.18, its gold
    run at 0.50; tC's empty start graded nothing; tB has no candidate; tH's gold run is left without
    a verdict (empty), its only unresolved candidate a patchfail (trace_f0); tE's first start graded
    c8, then an error stopped it; tD raised in its first start."""
    ctl = {"base": _label(False, False, 0.1), "gold": _label(True, True, 0.5, 3)}
    return [
        {"instance_id": "tA", "starts": {
            "empty": _start({**ctl, "c1": _label(True, True, 0.3), "c2": _label(False, False, 0.2)}),
            "trace_f0": _start({**ctl, "c1": _label(True, True, 0.18, 2), "c2": _label(True, False, 0.1)}, start=0.1)}},
        {"instance_id": "tC", "starts": {
            "empty": _start({"base": _label(False, False, 0.05)}, ["gold", "c3"], "capped")}},
        {"instance_id": "tB", "starts": {
            "empty": _start({"base": _label(False, False, 0.1), "gold": _label(True, True, 0.25)}),
            "stitch_all": _start({"base": _label(False, False, 0.1)}, ["gold"], "capped")}},
        {"instance_id": "tH", "starts": {
            "empty": _start({"base": ctl["base"], "c6": _label(False, False, 0.2), "c7": _label(True, True, 0.3)},
                            ["gold"], "nothing_new", requests=2, candidate_requests=0),
            "trace_f0": _start({"base": ctl["base"]}, ["gold", "c6"], "nothing_new", patchfail=["c6"])}},
        {"instance_id": "tE", "error": "Traceback: KeyError", "starts": {
            "empty": _start({**ctl, "c8": _label(False, False, 0.2)})}},
        {"instance_id": "tD", "error": "Traceback: OSError", "starts": {}},
    ]


def _graded(recs):
    return [r for r in recs if r.get("starts")]


def test_the_candidates_measures_count_candidates_alone():
    s = analyze_ask.summarize(_graded(_records()))
    e, t, st = s["empty"]["candidates"], s["trace_f0"]["candidates"], s["stitch_all"]["candidates"]
    # R3: the share at the candidates' last verdict, over the starts that gave one (not gold's 0.5,
    # not the start's share where none was given, not a task without candidates)
    assert e["disclosure"]["last_verdict_quartiles"] == analyze_ask.quartiles([0.3, 0.3, 0.2])
    assert t["disclosure"]["last_verdict_quartiles"] == [0.18, 0.18, 0.18]
    assert st["disclosure"]["last_verdict_quartiles"] is None
    # ... and the shares at the end, the rounds and how they ended, over the starts with a candidate
    assert e["rounds_hist"] == {"3": 4} and e["ended"] == {"capped": 1, "nothing_new": 1, "verdicts": 2}
    assert st["ended"] == {} and st["rounds_hist"] == {}
    # R4: only a start that left a candidate without a verdict, classified by its candidates
    assert e["why_not_full"] == {"capped": 1}
    assert [x["instance_id"] for x in e["not_full_starts"]] == ["tC"]
    assert t["why_not_full"] == {"patchfail_or_stopped": 1} and st["why_not_full"] == {}
    assert e["tasks_full_coverage"] == 3 and e["tasks_without_candidates"] == 1


def test_the_kind_of_request_that_accounts_for_a_start_is_the_candidates_one_kind():
    # P11d: item 5's "request kinds that account for it" had no rule. A nothing_new_answered start
    # is accounted for by the one kind of every request its candidates' runs made in its last round
    # (mixed if more than one), not by base's or gold's
    def stall(cand_kinds, all_kinds):
        s = _start({"base": _label(False, False, 0.1), "c1": _label(True, True, 0.2)}, ["gold", "c2"], "nothing_new",
                   requests=sum(all_kinds.values()), candidate_requests=sum(cand_kinds.values()), kinds=all_kinds)
        s["round_log"][-1]["candidate_request_kinds"] = cand_kinds
        return s

    recs = [{"instance_id": "t1", "starts": {"empty": stall({"file": 2}, {"file": 2, "name": 1})}},
            {"instance_id": "t2", "starts": {"empty": stall({"file": 1, "line": 1}, {"file": 1, "line": 1})}},
            {"instance_id": "t3", "starts": {"empty": stall({"name": 1}, {"name": 1})}}]
    e = analyze_ask.summarize(recs)["empty"]["candidates"]
    assert e["why_not_full"] == {"nothing_new_answered": 3}
    assert e["nothing_new_answered_kinds"] == {"file": 1, "mixed": 1, "name": 1}
    assert [x["answered_kind"] for x in e["not_full_starts"]] == ["file", "mixed", "name"]
    assert e["not_full_starts"][0]["last_candidate_request_kinds"] == {"file": 2}


def test_footprint_and_trace_comparisons_count_candidates_alone(tmp_path):
    # R9, P3: a task without candidates is not compared, one whose gold run alone is left is, at the
    # candidates' last verdict; P11b: a left-out task is counted in both comparisons
    dyn = tmp_path / "dyn"
    dyn.mkdir()
    for iid, frac, kw in (("tA", 0.15, {}), ("tB", 0.15, {}), ("tC", 0.15, {}), ("tE", 0.15, {}), ("tH", 0.15, {}),
                          ("tL", 0.15, {"footprint_degenerate": ["gold_funcs"]})):
        (dyn / f"{iid}.json").write_text(json.dumps({"instance_id": iid, "stage": "done", **kw,
                                                      "regimes": {"fp_both_funcs": {"disclosure": {"frac_bytes": frac}}}}))
    recs = _graded(_records()) + [{"instance_id": "tL", "starts": {
        "empty": _start({"c9": _label(True, True, 0.4)}, ["c10"], "capped")}}]
    cmp = analyze_ask.footprint_comparison(recs, str(dyn))
    e, t = cmp["empty"], cmp["trace_f0"]
    # empty: tA at 0.3, tE at 0.2, tH at 0.3 (its gold run left: covered fully); tC not full; tB no
    # candidate; tL left out, though not full
    assert (e["tasks"], e["skipped_not_full"], e["skipped_no_candidates"], e["skipped_left_out"]) == (3, 1, 1, 1)
    assert e["ask_frac_bytes_median"] == 0.3 and e["tasks_ask_more"] == 3
    assert (e["at_end"]["tasks"], e["at_end"]["skipped_left_out"], e["at_end"]["skipped_no_candidates"]) == (4, 1, 1)
    # trace_f0: tA at the candidates' last verdict, 0.18 (not gold's 0.5); tH's start has its only
    # candidate unresolved
    assert (t["tasks"], t["ask_frac_bytes_median"], t["skipped_not_full"]) == (1, 0.18, 1)
    tv = analyze_ask.summarize(recs)["trace_vs_empty"]
    # tA: from nothing 0.3 - 0.05 to the candidates' last verdict, from the trace 0.18 - 0.1
    assert tv["tasks_both_full"] == 1 and abs(tv["asked_bytes_saved_median"] - (0.25 - 0.08)) < 1e-12


def test_a_record_whose_first_start_raised_is_not_summarized_and_an_error_is_not_full_coverage(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for r in _records():
        (out / (r["instance_id"] + ".json")).write_text(json.dumps(r))
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "analyze_ask.py"), str(out),
                        str(tmp_path / "s.json")], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    s = json.loads((tmp_path / "s.json").read_text())
    # R7: tD raised in its first start: listed with the errors, not summarized
    assert s["tasks"] == 5 and s["not_summarized"]["errors"] == ["tD"] and s["errors_with_starts"] == ["tE"]
    # R8: tE's later starts never ran, so pooled it is not covered fully (tA is)
    assert s["pooled"]["candidates"]["tasks_full_coverage"] == 1
    assert s["empty"]["candidates"]["tasks_full_coverage"] == 3


def test_rates_over_candidates_take_tasks_for_trials():
    # P6: three tasks, two candidates each, all graded right from three starts: 18 verdicts of 3
    # tasks; the interval is that of 3 trials, not of 18
    st = {"c1": _label(False, False, 0.1), "c2": _label(True, True, 0.1)}
    recs = [{"instance_id": f"t{i}", "starts": {n: _start(dict(st)) for n in ("empty", "trace_f0", "stitch_all")}}
            for i in range(3)]
    p = analyze_ask.summarize(recs)["pooled"]["candidates"]
    assert p["verdicts"] == 18 and p["FA_rate"] == exact_ci(0, 3) == boot_ci([(0, 1)] * 3)
    assert p["FA_rate"][2] > exact_ci(0, 9)[2] and p["coverage"][1] == exact_ci(3, 3)[1]
    assert p["task_FA_rate"] == exact_ci(0, 3)


# --- P2 and P4: what ask_run grades ---------------------------------------------------------------


def _fake_task(tmp_path, monkeypatch, env_cls):
    import test_fix2_artifacts as T

    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", env_cls)
    monkeypatch.setattr(ask_run, "MAX_ROUNDS", 3)
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    world = {"lines": {"acme/core.py": {1: "X = 1"}}, "lengths": {"acme/core.py": 1}, "exists": ["acme/core.py"]}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False), (T.BAD2, "bad2", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [], "python": "3.9.25", "dists": ["acme==1.0"],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h == "good"} for h in ("good", "bad", "bad2")]}
    return T, meta, trajs, audit


def test_a_task_its_rebuilt_environment_does_not_reproduce_is_left_out(tmp_path, monkeypatch):
    # P2: the packages the held-out run added no longer install, and every run fails: ask_run graded
    # the candidates against real verdicts that are all "fail", and counted them
    import test_fix2_artifacts as T

    class BrokenEnv(T.FakeEnv):
        def add_packages(self, dists):
            self.installed.extend(dists)
            return False

        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            r["status"] = {t: "FAILED" for t in known}
            return r

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, BrokenEnv)
    # (a package the held-out environment holds: its distributions name it)
    audit["extra_packages"], audit["dists"] = ["pytest-mock"], ["acme==1.0", "pytest-mock==3.0.0"]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert res["not_reproduced"] == ["packages", "gold"] and "starts" not in res
    assert res["packages_ok"] is False and res["extra_packages"] == ["pytest-mock"]
    # (FakeEnv lists no distributions: each package that does not install on its own, review 3's M4)
    assert res["packages_missing"] == ["pytest-mock"]
    assert sorted(res["real"]) == ["base", "gold"]  # no candidate graded
    # each task's interpreter and distributions, against the held-out result's
    assert {"python", "dists", "env_vs_audit"} <= set(res)
    assert res["env_vs_audit"]["python_same"] is False
    assert res["env_vs_audit"]["dists_only_audit"] == ["acme==1.0", "pytest-mock==3.0.0"]
    s = analyze_ask.not_summarized([dict(res, instance_id="acme__acme-1")])
    assert s["not_reproduced"] == {"acme__acme-1": ["packages", "gold"]}
    assert "acme__acme-1" in s["env_differs_from_audit"]


def test_candidates_without_a_held_out_real_verdict_are_left_out(tmp_path, monkeypatch):
    # P4: bad's real run in the held-out run was stopped by the timeout (no outcome), bad2's real
    # runs made again mostly gave the other verdict: analyze_dyn.has_truth keeps good alone
    import test_fix2_artifacts as T

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, T.FakeEnv)
    audit["candidates"] = [{"hash": "good", "real": True},
                           {"hash": "bad", "real": False, "rc": "timeout"},
                           {"hash": "bad2", "real": False, "real_again": [True, True]}]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert res["no_heldout_truth"] == ["bad", "bad2"] and sorted(res["real"]) == ["base", "gold", "good"]
    for s in res["starts"].values():
        assert not {"bad", "bad2"} & (set(s["labels"]) | set(s["unresolved"]))
    s = analyze_ask.not_summarized([dict(res, instance_id="acme__acme-1")])
    assert s["no_heldout_truth"] == {"candidates": 2, "by_task": {"acme__acme-1": ["bad", "bad2"]}}


# --- P8 and P12: before each start ----------------------------------------------------------------


def _main(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["ask_run.py", *argv])
    monkeypatch.setattr(ask_run, "supervise", lambda *a, **k: None)
    monkeypatch.setattr(ask_run, "task_python", lambda: "python3")
    ask_run.main()


def test_ask_run_starts_no_task_while_a_result_does_not_parse(tmp_path, monkeypatch, capsys):
    # P8: dyn_run.finished takes a file that does not parse for a result, so a restart never ran its
    # task again; and the analysis stopped on it
    tasks, out = tmp_path / "tasks", tmp_path / "out"
    tasks.mkdir()
    out.mkdir()
    (tasks / "order.json").write_text("[]")
    (out / "a__b-1.json").write_text(json.dumps({"instance_id": "a__b-1", "starts": {}, "error": "x"}))
    (out / "a__c-1.json").write_text("")
    with pytest.raises(SystemExit) as ex:
        _main(monkeypatch, str(tasks), str(tmp_path), str(out))
    assert "a__c-1.json" in str(ex.value) and "a__b-1.json" not in str(ex.value)
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "analyze_ask.py"), str(out),
                        str(tmp_path / "s.json")], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert json.loads((tmp_path / "s.json").read_text())["unparseable"] == ["a__c-1.json"]
    (out / "a__c-1.json").unlink()
    _main(monkeypatch, str(tasks), str(tmp_path), str(out))  # starts


def test_ask_run_checks_the_freeze_records_hashes_before_it_starts(tmp_path, monkeypatch):
    # P12: the run's inputs and harness, hashed when frozen, checked before every start
    import hashlib

    tasks = tmp_path / "TASKS_ASK"
    tasks.mkdir()
    (tasks / "order.json").write_text("[]")
    monkeypatch.chdir(tmp_path)
    digest = hashlib.sha256(b"[]").hexdigest()
    freeze = tmp_path / "freeze.txt"
    freeze.write_text(f"# freeze record\ncommit: 0123abc\n\nsha256:\n  {digest}  TASKS_ASK/order.json\n\n")
    _main(monkeypatch, "TASKS_ASK", str(tmp_path), str(tmp_path / "out"), "--check-sha256", str(freeze))
    (tasks / "order.json").write_text("[\"x\"]")
    with pytest.raises(SystemExit) as ex:
        _main(monkeypatch, "TASKS_ASK", str(tmp_path), str(tmp_path / "out"), "--check-sha256", str(freeze))
    assert "TASKS_ASK/order.json" in str(ex.value)
    freeze.write_text("nothing hashed\n")
    with pytest.raises(SystemExit):
        _main(monkeypatch, "TASKS_ASK", str(tmp_path), str(tmp_path / "out"), "--check-sha256", str(freeze))


# --- the protocol ---------------------------------------------------------------------------------


def _program(after):
    """The first python block of the protocol after the text ``after``."""
    text = _text("results/ask_protocol.md")
    i = text.index(after)
    m = re.search(r"```python\n(.*?)```", text[i:], re.S)
    return m.group(1)


def test_the_protocol_is_frozen_before_the_third_sets_report_is_read():
    # P1 and P12
    t = _flat(_text("results/ask_protocol.md"))
    assert ("This protocol and the three files it changes (Harness, below) are committed, and that commit is "
            "recorded in `results/ask_freeze.txt`, before the third set's report is read") in t
    assert "listed in the report with its reason, and the second set is then reported both with and without it" in t
    assert "the sha256 of `results/ask_tasks.json` and of every file of `TASKS_ASK/` and `AUDIT_ASK/`" in t
    assert "--check-sha256 results/ask_freeze.txt" in t


def test_the_protocol_says_what_ask_run_leaves_out_and_what_it_assumes():
    t = _flat(_text("results/ask_protocol.md"))
    # P2, P4
    assert "a task whose rebuilt environment does not reproduce it is left out, with why (`not_reproduced`" in t
    assert "(`no_heldout_truth`)" in t and "`analyze_dyn.has_truth`" in t
    assert "interpreter (`python`), its distributions (`dists`)" in t
    # R6: absent_only and determinism
    assert "`absent_only` assumes that a run does the same in the same reconstruction" in t
    assert "assumes" in _flat(analyze_ask.why_not_full.__doc__) and "deterministic" in analyze_ask.why_not_full.__doc__
    # P8: the first protocol's rules for restarts and failures of the machine
    for rule in ("first deletes each result that does not parse", "No space left on device", "below 1 GiB",
                 "The results list every task run more than once, with the reason, and its first result."):
        assert rule in t, rule


def test_the_protocol_describes_the_holes_this_run_reaches():
    t = _flat(_text("results/ask_protocol.md"))
    # P9: every name the builder takes for checkout state, and the root's manifests
    assert "`.git`, `.hg`, `.svn`, `__pycache__`" in t and "`venv`, `.venv`, `PKG-INFO`" in t
    assert "(`.ghost_*` manifests at the root)" in t
    s = _flat(_text("docs/soundness.md"))
    assert ("one the owner said is missing, but not one through a name the builder takes for the checkout's own "
            "state") in s
    # P10: no start has a directory a trace's listing made whole
    assert "a trace's listing can take one for whole" not in t


def test_the_protocol_names_each_measure_as_analyze_ask_computes_it():
    t = _flat(_text("results/ask_protocol.md"))
    # P11a and R9: what is pooled; R3, R4, P3: candidates alone
    assert "Every measure is given per start" not in t
    assert "items 6 and 7, and `facts_frac_of_repo_median`, per start only" in t
    assert "a start covers a task fully when the task has a candidate and the start gave every candidate a verdict" in t
    assert "(a start that left only base or gold without a verdict is not one)" in t
    # P6: the task-clustered interval
    assert "`analyze_dyn.boot_ci`" in t and "taking candidates for independent trials" not in t
    # P11b, c, d, e
    assert "`skipped_left_out`" in t and "(`at_end`)" in t
    assert "`verdicts`, no run left to ask about" in t
    assert "A kind of request accounts for a `nothing_new_answered` start when every request" in t
    assert '("results/heldout2_tasks.json", "ASK_OUT2")' in _program("The two sets' records are split")


def _lay_out(base, n2=29, n3=2, missing_dir=None, missing_result=None):
    """A fake root for the task-building program: the two lists, the held-out outputs (every task
    graded but one of the second set), and the extractions."""
    for tasks, ext, out, n in (("heldout2", "TASKS_HELDOUT2", "OUT_HELDOUT2", n2 + 1),
                               ("heldout3", "TASKS_HELDOUT3", "OUT_HELDOUT3", n3)):
        ids = [f"{tasks}__t-{i}" for i in range(n)]
        (base / "results").mkdir(exist_ok=True)
        (base / "results" / f"{tasks}_tasks.json").write_text(json.dumps([{"instance_id": i} for i in ids]))
        for d in (ext, out):
            if d != missing_dir:
                (base / d).mkdir()
        for k, i in enumerate(ids):
            if out != missing_dir and i != missing_result:
                stage = "install" if (tasks == "heldout2" and k == 0) else "done"
                (base / out / f"{i}.json").write_text(json.dumps({"instance_id": i, "stage": stage}))
            if ext != missing_dir:
                (base / ext / f"{i}.pkl").write_bytes(b"x")


def test_the_task_building_program_fails_loudly_and_counts_each_set(tmp_path):
    # P7: unpacked as documented, out_heldout2/ is no OUT_HELDOUT2/, and the program found 0 tasks
    code = _program("written by this program")
    assert "tar -xzf results/data/dyn_heldout2.tar.gz && mv out_heldout2 OUT_HELDOUT2" in _text("results/ask_protocol.md")
    (tmp_path / "prog.py").write_text(code)

    def build(name, **kw):
        base = tmp_path / name
        base.mkdir()
        _lay_out(base, **kw)
        return subprocess.run([sys.executable, "-I", str(tmp_path / "prog.py")], cwd=base, capture_output=True, text=True), base

    p, base = build("ok")
    assert p.returncode == 0, p.stderr
    assert "results/heldout2_tasks.json 30 listed, 29 graded" in p.stdout and "results/heldout3_tasks.json 2 listed, 2 graded" in p.stdout
    assert len(json.loads((base / "results" / "ask_tasks.json").read_text())) == 31
    p, base = build("no_out", missing_dir="OUT_HELDOUT2")
    assert p.returncode != 0 and "OUT_HELDOUT2 is missing" in p.stderr and not (base / "TASKS_ASK").exists()
    p, _ = build("no_result", missing_result="heldout3__t-1")
    assert p.returncode != 0 and "every listed task has a result" in p.stderr
    p, _ = build("short", n2=28)
    assert p.returncode != 0 and "not 29" in p.stderr


def test_the_recount_gives_every_count_of_items_1_and_2(tmp_path):
    # P5: the recount had nothing for the rates' denominators, the by-task FA and FR counts,
    # patchfail, stopped or the tasks without candidates; and R8's rule for a task an error stopped
    out, audit = tmp_path / "out", tmp_path / "audit"
    out.mkdir()
    audit.mkdir()
    for r in _records():
        (out / (r["instance_id"] + ".json")).write_text(json.dumps(r))
        (audit / (r["instance_id"] + ".json")).write_text(json.dumps({"stage": "install"}))
    (tmp_path / "recount.py").write_text(_program("Recount."))
    p = subprocess.run([sys.executable, "-I", str(tmp_path / "recount.py"), str(out), str(audit)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    got = {}
    for line in p.stdout.splitlines():
        name, *kv = line.split()
        if name in ("empty", "trace_f0", "stitch_all", "pooled"):
            got[name] = {kv[i]: int(kv[i + 1]) for i in range(0, len(kv), 2)}
    s = analyze_ask.summarize(_graded(_records()))
    fields = ("tasks", "candidates", "verdicts", "silent_FA", "silent_FR", "verdicts_real_fail", "verdicts_real_pass",
              "patchfail", "stopped", "tasks_without_candidates", "tasks_full_coverage", "tasks_with_verdict",
              "tasks_with_silent", "tasks_with_FA", "tasks_with_FR", "tasks_with_verdict_real_fail",
              "tasks_with_verdict_real_pass")
    t = _flat(_text("results/ask_protocol.md"))
    for f in fields:
        assert f"`{f}`" in t.split("Recount.")[1], f
    for name in ("empty", "trace_f0", "stitch_all", "pooled"):
        assert sorted(got[name]) == sorted(fields), name
        assert got[name] == {f: s[name]["candidates"][f] for f in fields}, name
    assert got["pooled"]["tasks_full_coverage"] == 1
