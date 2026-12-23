"""Regression tests for the stalls of disclosure on demand (scripts/ask_run.py) that the held-out
pilots ran into, each closed as a class, and for what the review of that fix found:

* en0__dnry-config-4: a test reads a configuration file named by uuid4 at the root, a new name in
  every run. Each answer ended that one name, until the round cap. In a round after one that
  disclosed nothing a run can act on, the owner now lists the directory above a missing path too,
  as a ("dir", ...) request is answered (``list_above_missing``); not in other rounds, as such a
  listing writes stand-ins for every file it names (review finding 3).
* the round cap: 60 rounds unless GHOST_ASK_ROUNDS says otherwise, and a start stopped there is
  ``capped``, which analyze_ask counts; why each start's rounds ended is recorded (``ended``).
* dropbox__stone-131: a candidate adds a module-level return, so the patched file does not
  compile, here or in the real repository. The reconstruction's rebuild of the patched file
  (ghost.apply_patch_edits) gave up lines it knew to make it compile, a run hit a gap at one of
  them, and the request for the function around it was answered with nothing new, every round.
  Such a gap now asks for the whole file, which the patch then edits as text; the round log names
  such files (finding 7).
* the review: a listing left out a directory whose name only looks like a test file's (test_data,
  finding 1); took for whole a directory holding version control, a virtual environment, caches or
  PKG-INFO, which no build makes (findings 2 and 4), or, asked for explicitly, a link to a
  directory (finding 6); and a missing path the world implied already counted as new, so a run
  blocked otherwise that probed a new name each time went on to the round cap (finding 5). (The
  review of the scale branch changed two of these: bytecode and package metadata keep a directory
  open too, unless every build copies them, and a missing path the world implied is recorded and new
  the first time, the rounds ending such a run as ``absent_only``; tests/test_ask_scale_review.py.)

Each test fails on the commit before the fix it names."""

import copy
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ask_run  # noqa: E402
from analyze_ask import summarize  # noqa: E402
from dyn_run import is_verifier as dyn_is_verifier, write_regime  # noqa: E402
from ghostrepo import cli  # noqa: E402
from ghostrepo.ask import Oracle, blocks_verdict, disclose, map_hits, requests_from_run  # noqa: E402
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, apply_patch_edits  # noqa: E402


def _env(tmp_path, root):
    site = tmp_path / "site"
    site.mkdir(exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    log = tmp_path / "hits.log"
    return log, dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
                     PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")


def _run(py, root, env, log, code, ok=True):
    # what the run logged, but the external programs it started (any tier)
    if log.exists():
        log.unlink()
    (root / "t.py").write_text(code)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    if ok:
        assert r.returncode == 0, r.stderr
    hits = [h for h in log.read_text().split("\n") if h and not h.startswith("extproc ")] if log.exists() else []
    return hits, r


def _hd(hits):
    out: dict = {}
    for h in hits:
        out[h.split(" ", 1)[0]] = out.get(h.split(" ", 1)[0], 0) + 1
    return out


def _tree(base, files, links=()):
    """A real checkout of ``files`` (and links), the oracle ask_run makes for it (the text files
    outside the verifier) and their lines, and the verifier's files (scripts/dyn_run.is_verifier)."""
    for p, text in files.items():
        (base / p).parent.mkdir(parents=True, exist_ok=True)
        (base / p).write_text(text)
    for p, target in links:
        (base / p).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, base / p)
    W = [p for p in files if not dyn_is_verifier(p)]
    return Oracle(str(base), W), {p: (base / p).read_text().split("\n")[:-1] for p in W}, \
        [p for p in files if dyn_is_verifier(p)]


# --- a missing path: the directory above it is listed --------------------------------------------


def _real(tmp_path, link=""):
    # with ``link``, a link to the directory pkg at that path
    real = tmp_path / "real"
    for p, text in {"README.md": "# r\n", "setup.py": "x = 1\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n",
                    "data/a.csv": "a\n", "tests/test_x.py": "def test_x():\n    pass\n",
                    "example/run.py": "print(1)\n"}.items():
        (real / p).parent.mkdir(parents=True, exist_ok=True)
        (real / p).write_text(text)
    if link:
        (real / link).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(os.path.join(*[".."] * link.count("/"), "pkg"), real / link)
    files = ["README.md", "setup.py", "pkg/__init__.py", "pkg/core.py", "data/a.csv", "example/run.py"]
    real_lines = {p: (real / p).read_text().split("\n")[:-1] for p in files}
    return real, Oracle(str(real), files), real_lines


def _verifier(p):
    return p.startswith("tests/")


def test_the_owner_lists_the_directory_above_a_missing_file(tmp_path):
    real, oracle, real_lines = _real(tmp_path)
    world = {"lines": {}, "lengths": {}, "exists": set()}
    got = disclose(world, oracle, [("file", "3f2a9c-config.yaml")], real_lines, _verifier, list_above_missing=True)
    # names only, as a ("dir", ".") request is answered: no line of any file
    assert "." in world["complete_dirs"] and {"README.md", "setup.py"} <= world["files_exist"]
    assert {"pkg", "data", "example"} <= world["open_dirs"]
    assert got["known_absent"] == {"3f2a9c-config.yaml"} and got["listed"] == got["complete"] == {"."}
    assert (got["lines"], world["lines"], got["shown"]) == (0, {}, {})
    # below a directory that exists: that directory only; a verifier path lists nothing
    world = {"lines": {}, "lengths": {}, "exists": set()}
    got = disclose(world, oracle, [("file", "data/sub/x.csv"), ("file", "tests/fixtures/y.json")], real_lines,
                   _verifier, list_above_missing=True)
    assert (got["known_absent"], world["complete_dirs"], got["listed"]) == ({"data/sub"}, {"data"}, {"data"})
    assert world["files_exist"] == {"data/a.csv"}
    # in a directory known whole, where the world implies it (the hooks log a probe of it as nofile):
    # known absent all the same, and new the first time (a directory a run makes there is quiet only
    # at or below a path known absent, and a patched copy may not hold "data" whole), and nothing is
    # listed again; asked again, it is nothing new
    again = disclose(world, oracle, [("file", "data/other.csv")], real_lines, _verifier, list_above_missing=True)
    assert (again["listed"], again["lines"], again["known_absent"]) == (set(), 0, {"data/other.csv"})
    assert "data/other.csv" in world["known_absent"]
    again = disclose(world, oracle, [("file", "data/other.csv")], real_lines, _verifier, list_above_missing=True)
    assert (again["listed"], again["lines"], again["known_absent"]) == (set(), 0, set())
    # asked for below it, it is new (what is below a path known absent is what the run made there)
    again = disclose(world, oracle, [("file", "data/new/x.csv")], real_lines, _verifier, list_above_missing=True)
    assert (again["listed"], again["lines"], again["known_absent"]) == (set(), 0, {"data/new"})
    # without list_above_missing (the default, and ghostrepo disclose): known absent, nothing listed
    world = {"lines": {}, "lengths": {}, "exists": set()}
    got = disclose(world, oracle, [("file", "3f2a9c-config.yaml")], real_lines, _verifier)
    assert got["known_absent"] == {"3f2a9c-config.yaml"} and got["listed"] == got["complete"] == set()
    assert world["complete_dirs"] == world["files_exist"] == world["open_dirs"] == set()


def test_a_directory_holding_a_link_to_a_directory_is_not_listed_with_a_missing_file(tmp_path):
    # no listing names the link, nor a directory with no file below it, and no build but the
    # control makes either: known whole, the directory would lack it with nothing logged
    for n, link in enumerate(("example/pkg", "example/lib/pkg")):
        real, oracle, real_lines = _real(tmp_path / str(n), link)
        world = {"lines": {}, "lengths": {}, "exists": set()}
        got = disclose(world, oracle, [("file", "example/missing.cfg"), ("file", "data/b.csv")], real_lines,
                       _verifier, list_above_missing=True)
        assert got["known_absent"] == {"example/missing.cfg", "data/b.csv"}, link
        assert world["complete_dirs"] == {"data"} and got["listed"] == {"data"}, link
        # (the link is among the files a build copies whole, as a binary one: write_regime skips it)
        build = tmp_path / str(n) / "build"
        write_regime(str(build), str(real), world, set(), ["tests/test_x.py"], [link])
        assert os.path.isdir(build / "data") and not os.path.lexists(build / link), link


def _build(tmp_path, real, world, tag):
    dst = tmp_path / tag
    write_regime(str(dst), str(real), world, set(), ["tests/test_x.py"], [])
    return dst


def test_a_new_name_probed_each_run_ends_after_one_answer(tmp_path, py):
    # as en0__dnry-config-4: YamlSource(f"./{uuid4()}", required=False) at the root in every run
    real, oracle, real_lines = _real(tmp_path)
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
    log = None
    for n, want in enumerate((["datagap cfg-0.yaml"], ["nofile cfg-1.yaml"])):
        dst = _build(tmp_path, real, world, f"r{n}")
        log, env = _env(tmp_path, dst)
        hits, _ = _run(py, dst, env, log, f"import os\nassert not os.path.exists('./cfg-{n}.yaml')\n")
        assert hits == want, n
        if n == 0:
            assert blocks_verdict({"datagap": 1}, hits)
            # (ask_run lists the directory above in a round after one that disclosed nothing a run
            # can act on: here, as if the run had probed another made-up name the round before)
            got = disclose(world, oracle, requests_from_run(hits, [], str(dst)), real_lines, _verifier,
                           list_above_missing=True)
    assert not blocks_verdict({"nofile": 1}, hits) and got["listed"] == {"."}


def _manifest(tree, name):
    try:
        with open(os.path.join(tree, name)) as fh:
            return set(fh.read().split("\n")) - {""}
    except OSError:
        return set()


def _probing_env(base, always=False, fresh=True, blocked=None, unlisted=()):
    """ask_run's environment for the test (``base``: test_fix2_artifacts.FakeEnv), whose runs in a
    reconstruction probe a name at the root, logged as the hooks log it: a data gap unless the
    reconstruction holds the root whole or the name known absent (``_ghost_known_absent``,
    ``_ghost_at_absent``), or with ``always``, always. The name is new in every run (``fresh``),
    or always the same. With ``blocked``, a run whose acme/core.py holds that text also logs a gap
    whose location is unknown, which no answer removes. ``unlisted``: files the install leaves in
    the checkout under names a listing does not take for the repository's (a tox environment)."""
    names = iter(range(10 ** 6))

    class ProbeEnv(base):
        def install(self):
            ok = super().install()
            for p in unlisted:
                os.makedirs(os.path.dirname(os.path.join(self.tree, p)), exist_ok=True)
                with open(os.path.join(self.tree, p), "w") as fh:
                    fh.write("x\n")
            return ok

        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            if os.path.exists(os.path.join(tree, ".ghost_unmade")) and patchfail is None:
                whole = "." in _manifest(tree, ".ghost_complete_dirs")
                name = f"cfg-{next(names)}.yaml" if fresh else "settings.yaml"
                quiet = whole or name in _manifest(tree, ".ghost_known_absent")
                kind = "nofile" if quiet and not always else "datagap"
                r["hits"], r["hit_lines"] = {kind: 1}, [f"{kind} {name}"]
                core = os.path.join(tree, "acme", "core.py")
                if blocked and os.path.isfile(core) and blocked in open(core).read():
                    r["hits"]["gap"] = 1
                    r["hit_lines"].append("gap ?")
            return r

    return ProbeEnv


def _ask(tmp_path, monkeypatch, rounds=5, **kw):
    import test_fix2_artifacts as T

    tmp_path.mkdir(exist_ok=True)
    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", _probing_env(T.FakeEnv, **kw))
    monkeypatch.setattr(ask_run, "MAX_ROUNDS", rounds)
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    world = {"lines": {"acme/core.py": {1: "X = 1"}}, "lengths": {"acme/core.py": 1}, "exists": ["acme/core.py"]}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h == "good"} for h in ("good", "bad")]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    return res


def _log(s, key):
    return [r[key] for r in s["round_log"]]


def test_ask_run_gives_every_verdict_after_one_answer_to_a_new_name_each_run(tmp_path, monkeypatch):
    res = _ask(tmp_path, monkeypatch)
    for name in ("empty", "trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["unresolved"], s["ended"]) == (3, [], "verdicts") and s["capped"] is False, name
        # round 1 discloses only what the repository lacks (the four runs' names); in round 2 the
        # owner lists the root with the next four names; in round 3 a new name is known absent
        assert _log(s, "list_above_missing") == [False, True, False], name
        assert _log(s, "new_listed") == [[], ["."], []] and _log(s, "new_complete") == [[], ["."], []], name
        assert _log(s, "new_absent") == [4, 4, 0] and _log(s, "acted") == [False, True, False], name
        assert _log(s, "resolved") == [0, 0, 4] and _log(s, "whole_file_requests") == [[], [], []], name
    # (the environment's verdict reads acme/core.py, which only the traces' starts know)
    assert res["starts"]["trace_f0"]["silent"] == res["starts"]["stitch_all"]["silent"] == 0


def test_a_missing_path_the_runs_ask_about_again_lists_nothing(tmp_path, monkeypatch):
    # review finding 3: a listing names files the world knew nothing of, which a build writes as
    # stand-ins (empty, or a 28-byte stub) whose size a probe reads with nothing logged. A name the
    # runs probe every time is ended by the answer that it is missing, and nothing is listed
    res = _ask(tmp_path, monkeypatch, fresh=False)
    for name in ("empty", "trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["unresolved"], s["ended"]) == (2, [], "verdicts"), name
        assert _log(s, "new_absent") == [1, 0] and _log(s, "new_listed") == [[], []], name
        assert _log(s, "new_complete") == [[], []], name


def test_a_start_stopped_by_the_round_cap_is_capped_and_counted(tmp_path, monkeypatch):
    assert int(os.environ.get("GHOST_ASK_ROUNDS", "60")) == ask_run.MAX_ROUNDS
    res = _ask(tmp_path, monkeypatch, always=True, rounds=2)
    for name in ("empty", "trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["capped"], s["ended"], len(s["unresolved"])) == (2, True, "capped", 4), name
    a = summarize([dict(res, instance_id="acme__acme-1")])
    assert [a[name]["capped"] for name in ("empty", "trace_f0", "stitch_all")] == [1, 1, 1]
    assert a["empty"]["ended"] == {"capped": 1}
    # a start that stopped as nothing new came, or with every verdict, is not capped; a record
    # written before ask_run recorded why its rounds ended is counted apart
    for s in res["starts"].values():
        s["capped"] = False
        del s["ended"]
    a = summarize([dict(res, instance_id="acme__acme-1")])
    assert (a["empty"]["capped"], a["empty"]["ended"]) == (0, {"unrecorded": 1})


def test_a_new_name_each_round_from_a_run_blocked_otherwise_does_not_reach_the_cap(tmp_path, monkeypatch):
    # review finding 5: the bad candidate also logs a gap no answer removes, so it is run every
    # round; once the root is known whole, its probe of a new name logs nofile, which it asks about
    # too. Each such name was counted as something new, until the round cap. Each is new, and known
    # absent, the first time (the review of the scale branch, F3 and R1: a name the world implied
    # missing was recorded nowhere), and the rounds end after the second round that disclosed
    # nothing a run can act on
    res = _ask(tmp_path, monkeypatch, rounds=8, blocked="X = 3")
    for name in ("trace_f0", "stitch_all"):  # (the empty start never knows acme/core.py)
        s = res["starts"][name]
        assert (s["rounds"], s["ended"], s["capped"], s["unresolved"]) == (4, "absent_only", False, ["bad"]), name
        assert _log(s, "new_absent") == [4, 4, 1, 1] and _log(s, "ran") == [4, 4, 4, 1], name
        assert _log(s, "acted") == [False, True, False, False], name


def test_new_names_where_no_listing_can_end_them_end_the_rounds(tmp_path, monkeypatch):
    # the root holds bytecode the install compiled, which no build makes (dyn_run.install_outputs
    # does not walk __pycache__, so no regime copies it), so no listing takes it for whole: a run that
    # probes a new name there each time is asked about again every round, and its rounds end after
    # the second that disclosed nothing a run can act on, not at the round cap
    res = _ask(tmp_path, monkeypatch, rounds=8, unlisted=("__pycache__/conftest.cpython-39.pyc",))
    for name in ("empty", "trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["ended"], s["capped"], len(s["unresolved"])) == (2, "absent_only", False, 4), name
        assert _log(s, "list_above_missing") == [False, True] and _log(s, "new_listed") == [[], []], name
        assert _log(s, "new_absent") == [4, 4] and _log(s, "acted") == [False, False], name


def test_what_the_install_wrote_does_not_keep_the_root_from_being_listed(tmp_path, monkeypatch):
    # a tox environment the install wrote is one of its outputs, which every build copies as it is
    # (write_regime): the root that holds it is listed and known whole, as the real checkout has it,
    # and the next name made up there is known absent (before, the root was never listed: a name the
    # builder takes for the checkout's own state kept it open wherever it came from)
    res = _ask(tmp_path, monkeypatch, rounds=8, unlisted=(".tox/py/lib.txt",))
    for name in ("empty", "trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert (s["rounds"], s["ended"], s["unresolved"]) == (3, "verdicts", []), name
        assert _log(s, "new_listed") == [[], ["."], []] and _log(s, "acted") == [False, True, False], name


def test_analyze_ask_counts_the_candidates_apart_and_says_why_a_start_left_runs_without_a_verdict():
    from analyze_ask import why_not_full

    def start(labels, unresolved=(), ended="verdicts", patchfail=(), stopped=(), requests=0, end=0.5):
        return {"start": {"frac_bytes": 0.1}, "rounds": 3, "final_frac_bytes": 0.4, "end": {"frac_bytes": end},
                "ended": ended, "unresolved": list(unresolved), "patchfail": {k: "" for k in patchfail},
                "stopped": {k: "" for k in stopped}, "facts_files": 0,
                "round_log": [{"requests": 0}, {"requests": requests, "request_kinds": {"line": requests}}],
                "labels": {k: {"verdict": v, "real": r, "frac_bytes": b} for k, (v, r, b) in labels.items()}}

    ctl = {"base": (False, False, 0.2), "gold": (True, True, 0.3)}
    res = [{"instance_id": "a", "starts": {
               "empty": start({**ctl, "c1": (True, False, 0.3), "c2": (False, False, 0.4)}),
               "trace_f0": start({**ctl, "c1": (True, False, 0.3)}, ["c2"], "nothing_new", requests=2)}},
           {"instance_id": "b", "starts": {
               "empty": start({"base": ctl["base"], "c3": (False, True, 0.2)}, ["gold", "c4"], "absent_only"),
               "trace_f0": start({**ctl}, ["c3", "c4"], "verdicts", patchfail=["c3"], stopped=["c4"])}}]
    s = summarize(res)
    e, t, p = s["empty"]["candidates"], s["trace_f0"]["candidates"], s["pooled"]["candidates"]
    # empty: c1 a false accept, c2 right, c3 a false reject, c4 without a verdict (base, gold apart)
    assert (e["candidates"], e["verdicts"], e["silent_FA"], e["silent_FR"]) == (4, 3, 1, 1)
    assert (e["verdicts_real_fail"], e["verdicts_real_pass"], e["tasks_full_coverage"]) == (2, 1, 1)
    assert e["FA_rate"][0] == 0.5 and e["FR_rate"][0] == 1.0 and e["task_silent_rate"][0] == 1.0
    assert (e["tasks_with_FA"], e["tasks_with_verdict_real_fail"], e["tasks_with_FR"], e["tasks_with_verdict_real_pass"]) \
        == (1, 1, 1, 1)
    assert e["ended"] == {"absent_only": 1, "verdicts": 1} and (t["patchfail"], t["stopped"]) == (1, 1)
    # base and gold apart: in b's empty start the gold run has no verdict
    assert s["empty"]["controls"] == {"base": {"runs": 2, "verdicts": 2, "quiet_disagreements": 0,
                                               "quiet_disagreement_tasks": []},
                                      "gold": {"runs": 2, "verdicts": 1, "quiet_disagreements": 0,
                                               "quiet_disagreement_tasks": []}}
    assert (t["candidates"], t["verdicts"], t["tasks_full_coverage"], t["tasks_with_verdict"]) == (4, 1, 0, 1)
    assert e["why_not_full"] == {"absent_only": 1}
    assert t["why_not_full"] == {"nothing_new_answered": 1, "patchfail_or_stopped": 1}
    assert [x["instance_id"] for x in t["not_full_starts"]] == ["a", "b"]
    # pooled over the starts: a task counts once, and is fully covered only if every start covered it
    assert (p["tasks"], p["candidates"], p["verdicts"], p["tasks_full_coverage"]) == (2, 8, 4, 0)
    assert (p["tasks_with_verdict"], p["tasks_with_silent"]) == (2, 2) and s["pooled"]["starts"] == 4
    assert p["rounds_hist"] == {"3": 4} and p["disclosure"]["end_quartiles"] == [0.5, 0.5, 0.5]
    assert abs(p["disclosure"]["asked_quartiles"][1] - 0.4) < 1e-12
    # what the last round asked for decides between the two ways nothing new came
    assert why_not_full(start({}, ["c1"], "nothing_new")) == "nothing_new_no_request"
    assert why_not_full(dict(start({}, ["c1"]), ended="capped")) == "capped"
    rec = start({}, ["c1"])
    del rec["ended"]
    assert why_not_full(rec) == "unrecorded" and why_not_full(start(ctl)) is None


def test_analyze_ask_compares_what_a_start_held_at_its_end_with_the_footprint(tmp_path):
    from analyze_ask import footprint_comparison

    for iid, frac in (("a", 0.40), ("b", 0.10)):
        (tmp_path / f"{iid}.json").write_text(json.dumps(
            {"instance_id": iid, "stage": "done", "regimes": {"fp_both_funcs": {"disclosure": {"frac_bytes": frac}}}}))

    def start(unresolved, final, end):
        # a candidate's verdict at the share ``final``
        return {"start": {"frac_bytes": 0.0}, "rounds": 2, "final_frac_bytes": final, "unresolved": unresolved,
                "labels": {"c0": {"round": 1, "verdict": True, "real": True, "frac_bytes": final}},
                **({"end": {"frac_bytes": end}} if end is not None else {})}

    res = [{"instance_id": "a", "starts": {"empty": start([], 0.2, 0.25)}},
           {"instance_id": "b", "starts": {"empty": start(["c1"], 0.05, 0.3)}},
           {"instance_id": "c", "starts": {"empty": start([], 0.1, 0.1)}},  # no audit result
           {"instance_id": "a", "starts": {"empty": start([], 0.2, None)}}]  # a record without an end
    e = footprint_comparison(res, str(tmp_path))["empty"]
    # at the last verdict only the starts that covered everything; at the end every start with both
    assert (e["tasks"], e["skipped_not_full"], e["skipped_no_result"], e["tasks_ask_less"]) == (2, 1, 1, 2)
    assert e["at_end"] == {"tasks": 2, "skipped_no_result": 1, "skipped_left_out": 0, "skipped_no_candidates": 0,
                           "skipped_end_unrecorded": 1, "ask_frac_bytes_median": 0.275,
                           "footprint_frac_bytes_median": 0.25, "tasks_ask_less": 1, "tasks_ask_more": 1}


# --- review: directories a listing must leave open ------------------------------------------------


def test_a_directory_named_like_a_test_file_is_open_after_a_listing(tmp_path, py):
    # review finding 1: test_data/ is no test directory (the verifier's files are named by rules for
    # files, and none matches test_data/sample.json), so no build copies it whole, and a listing of
    # its parent names it as a directory whose entries are unknown
    files = {"README.md": "# r\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n",
             "test_data/sample.json": '{"a": 1}\n', "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, real_lines, V = _tree(real, files)
    for n, (reqs, flag) in enumerate((([("dir", ".")], False), ([("file", "3f2a-config.yaml")], True))):
        world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
        disclose(world, oracle, reqs, real_lines, dyn_is_verifier, list_above_missing=flag)
        assert "." in world["complete_dirs"] and {"pkg", "test_data"} <= world["open_dirs"], n
        assert "tests" not in world["open_dirs"], n
        dst = tmp_path / f"r{n}"
        write_regime(str(dst), str(real), world, set(), V, [])
        log, env = _env(tmp_path, dst)
        hits, r = _run(py, dst, env, log, "import json\nprint(json.load(open('test_data/sample.json')))\n", ok=False)
        # the real checkout has the file: reading it is a gap, not a file known missing
        assert blocks_verdict(_hd(hits), hits), (n, hits)


CHECKOUT_STATE = (".git/HEAD", ".venv/pyvenv.cfg", "venv/bin/python", ".tox/py/lib.txt", "PKG-INFO",
                  ".cache/fixture.json", ".pytest_cache/v/cache/lastfailed", ".eggs/README.txt",
                  ".hypothesis/examples/x", ".mypy_cache/x.json")


def test_a_directory_holding_checkout_state_is_not_taken_for_whole(tmp_path, py):
    # review findings 2 and 4: the builder makes nothing named as a checkout's state (ghost.
    # _checkout_state), and ghostrepo disclose's walk skips .git, .venv and venv: with the directory
    # known whole, a probe of such a name would find it missing with nothing logged
    for n, name in enumerate(CHECKOUT_STATE):
        oracle, _, _ = _tree(tmp_path / f"s{n}", {"README.md": "# r\n", "pkg/core.py": "X = 1\n", name: "x\n"})
        assert oracle.holds_unlisted("."), name
    # bytecode and package metadata too (the review of the scale branch, F2): the hooks log no probe
    # at or below them, but a listing of the directory that holds them, known whole, would lack them
    # with nothing logged; not what every build copies as it is (``copied``: what the install wrote)
    for n, name in enumerate(("__pycache__/m.cpython-311.pyc", "acme.egg-info/PKG-INFO", "acme-1.0.dist-info/METADATA")):
        oracle, _, _ = _tree(tmp_path / f"m{n}", {"README.md": "# r\n", "pkg/core.py": "X = 1\n", name: "x\n"})
        assert oracle.holds_unlisted("."), name
        assert not Oracle(oracle.tree, oracle.files, copied=[name.split("/")[0], name]).holds_unlisted("."), name
    # tracked PKG-INFO and .cache (finding 4's repository), asked about in a round that lists
    files = {"README.md": "# r\n", "PKG-INFO": "Metadata-Version: 1.0\nName: acme\nVersion: 1.2.3\n",
             ".cache/fixture.json": "{}\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n",
             "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, real_lines, V = _tree(real, files)
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
    got = disclose(world, oracle, [("file", "missing.cfg"), ("dir", "pkg")], real_lines, dyn_is_verifier,
                   list_above_missing=True)
    assert got["listed"] == set() and got["complete"] == {"pkg"} and "." not in world["complete_dirs"]
    dst = tmp_path / "r"
    write_regime(str(dst), str(real), world, set(), V, [])
    log, env = _env(tmp_path, dst)
    for probe in ("PKG-INFO", ".cache/fixture.json"):
        hits, r = _run(py, dst, env, log, f"import os\nprint(os.path.exists({probe!r}))\n")
        assert r.stdout.strip() == "False" and blocks_verdict(_hd(hits), hits), (probe, hits)


def test_ghostrepo_disclose_keeps_open_a_root_holding_git_and_a_venv(tmp_path, capsys, py):
    # review findings 2 and 4 through the command line: the owner's working copy, with what git, a
    # virtual environment, a develop install and pytest leave in it
    repo = tmp_path / "owner"
    files = {"README.md": "# r\n", "setup.py": "", "acme/__init__.py": "", "acme/core.py": "X = 1\n",
             ".git/HEAD": "ref: refs/heads/main\n", ".venv/pyvenv.cfg": "home = /usr\n",
             "acme.egg-info/PKG-INFO": "Metadata-Version: 2.1\nName: acme\nVersion: 1.4.2\n",
             ".pytest_cache/v/cache/lastfailed": "{}\n", "tests/test_x.py": "def test_x():\n    pass\n"}
    _tree(repo, files)
    world = tmp_path / "w.json"
    world.write_text(json.dumps({"lines": {"acme/core.py": {"1": "X = 1"}}, "lengths": {"acme/core.py": 1},
                                 "exists": ["acme/core.py"]}))
    code = ("import os\nprint(os.path.isdir('.git'), os.path.isdir('.venv'), os.path.isdir('.pytest_cache'))\n")
    # a missing file alone lists nothing there; with the root asked for (a run listed it), its names
    # are given, and it is not whole
    for n, reqs in enumerate(([["file", "missing.cfg"]], [["file", "missing.cfg"], ["dir", "."]])):
        needs = tmp_path / f"needs{n}.json"
        needs.write_text(json.dumps({"requests": reqs}))
        w1 = tmp_path / f"w{n}.json"
        assert cli.main(["disclose", str(repo), str(world), "--needs", str(needs), "-o", str(w1)]) == 0
        w = json.loads(w1.read_text())
        assert "." not in w.get("complete_dirs", []), n
        assert ("README.md" in w.get("files_exist", [])) == (n == 1), n
        out = tmp_path / f"g{n}"
        assert cli.main(["build", str(w1), str(out), "--verifier-from", str(repo)]) == 0
        log, env = _env(tmp_path, out)
        hits, r = _run(py, out, env, log, code)
        assert r.stdout.strip() == "False False False" and blocks_verdict(_hd(hits), hits), (n, hits)
        assert {h.split(" ", 1)[1] for h in hits if h.startswith("datagap ")} >= {".git", ".venv", ".pytest_cache"}
    capsys.readouterr()


def test_an_explicit_listing_of_a_directory_holding_a_link_to_a_directory_gives_names_only(tmp_path, py):
    # review finding 6: as the listing of a directory above a missing path, an answer to a run's
    # ("dir", d) does not take d for whole when it holds what no listing names and no build makes
    files = {"README.md": "# r\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "example/run.py": "print(1)\n",
             "example/lib/a.py": "A = 1\n", "tests/test_x.py": "def test_x():\n    pass\n"}
    real = tmp_path / "real"
    oracle, real_lines, V = _tree(real, files, links=[("example/pkg", "../pkg")])
    assert oracle.holds_unlisted("example")
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
    got = disclose(world, oracle, [("dir", "example")], real_lines, dyn_is_verifier)
    assert "example" not in world["complete_dirs"] and got["complete"] == set()
    assert "example/run.py" in world["files_exist"] and "example" in world["dirs_exist"]
    assert "example/lib" in world["open_dirs"] and got["lines"] == 2  # its names, and the directory it opens
    again = disclose(world, oracle, [("dir", "example")], real_lines, dyn_is_verifier)
    assert again["lines"] == 0  # nothing new: the next round would build the same
    dst = tmp_path / "r"
    write_regime(str(dst), str(real), world, set(), V, ["example/pkg"])  # (the link is among the binary files)
    log, env = _env(tmp_path, dst)
    hits, r = _run(py, dst, env, log, "import os\nprint(os.path.exists('example/pkg/core.py'))\n")
    assert r.stdout.strip() == "False" and blocks_verdict(_hd(hits), hits), hits  # the real run: True


# --- a gap at a line the reconstruction has, which the patched copy gave up -----------------------

MOD = ("import os\n\n\n"
       "def outer():\n    def inner(x):\n        y = x + 1\n        return y\n\n    table = {1: inner}\n"
       "    return table\n\n\n"
       "def other():\n    return 2\n\n\n"
       "def last():\n    for i in range(3):\n        print(i)\n")
# as the candidate of dropbox__stone-131: a line at the end, outside any def
RETURN = ("diff --git a/pkg/mod.py b/pkg/mod.py\n--- a/pkg/mod.py\n+++ b/pkg/mod.py\n"
          "@@ -17,3 +17,4 @@ def other():\n def last():\n     for i in range(3):\n         print(i)\n+return 5\n")


def test_a_gap_the_patched_copy_gave_up_asks_for_the_whole_file(tmp_path, py):
    real = tmp_path / "real"
    (real / "pkg").mkdir(parents=True)
    (real / "pkg" / "mod.py").write_text(MOD)
    (real / "pkg" / "__init__.py").write_text("")
    lines = MOD.split("\n")[:-1]
    real_lines = {"pkg/mod.py": lines, "pkg/__init__.py": []}
    oracle = Oracle(str(real), list(real_lines))
    # other() was never seen
    world = {"lines": {"pkg/mod.py": {k: t for k, t in enumerate(lines, 1) if k not in (13, 14)},
                       "pkg/__init__.py": {}},
             "lengths": {"pkg/mod.py": len(lines), "pkg/__init__.py": 0}, "exists": {"pkg/mod.py", "pkg/__init__.py"}}
    for n in range(2):
        recon = tmp_path / f"recon{n}"
        GhostRepo.from_world(world["lines"], world["lengths"], world["exists"]).write(str(recon))
        run = tmp_path / f"run{n}"
        shutil.copytree(recon, run, symlinks=True)
        apply_patch_edits(str(run), RETURN)
        log, env = _env(tmp_path, run)
        hits, r = _run(py, run, env, log, "import pkg.mod as m\nm.last()\n", ok=False)
        if n == 1:
            break
        # the rebuild could not keep the line the patch added, and gave up lines it knew: last()'s
        assert hits == [f"gap {run}/pkg/mod.py:18"] and 18 in world["lines"]["pkg/mod.py"]
        gave_up: set = set()
        reqs = requests_from_run(map_hits(hits, str(run), str(recon), RETURN, gave_up), [], str(recon))
        assert reqs == [("file", "pkg/mod.py")] and gave_up == {"pkg/mod.py"}
        got = disclose(world, oracle, reqs, real_lines, lambda p: False)
        assert got["lines"] == 2 and len(world["lines"]["pkg/mod.py"]) == len(lines)
    # the whole file, which the patch edits as text: the import fails as the real one does
    assert hits == [] and "SyntaxError" in r.stderr


# a line at the top, which moves every line below it
TOP = ("diff --git a/pkg/mod.py b/pkg/mod.py\n--- a/pkg/mod.py\n+++ b/pkg/mod.py\n"
       "@@ -1,3 +1,4 @@\n import os\n+import sys\n \n \n")


def test_a_gap_at_a_line_the_patched_copy_has_still_asks_for_its_function(tmp_path):
    # other() was never seen, and line 2 is a comment the reconstruction has blank (withheld)
    recon, run = tmp_path / "recon", tmp_path / "run"
    lines = MOD.split("\n")[:-1]
    GhostRepo.from_world({"pkg/mod.py": {k: t for k, t in enumerate(lines, 1) if k not in (13, 14)}},
                         {"pkg/mod.py": len(lines)}, {"pkg/mod.py"}, withheld={"pkg/mod.py": {2}}).write(str(recon))
    shutil.copytree(recon, run, symlinks=True)
    apply_patch_edits(str(run), TOP)

    def asks(n, gave_up=None):
        return requests_from_run(map_hits([f"gap {run}/pkg/mod.py:{n}"], str(run), str(recon), TOP, gave_up), [],
                                 str(recon))

    # a line both kept (a misplaced statement's stand-in logs one there), a line the
    # reconstruction lacks, a comment it has blank, each at its base line; one only the patch has
    # is dropped. (16 is base line 15, which both kept; the copy's line 15 is one it lacks)
    gave_up: set = set()
    assert [asks(n, gave_up) for n in (7, 16, 14, 3, 2)] == [[("line", "pkg/mod.py", 6)], [("line", "pkg/mod.py", 15)],
                                                              [("line", "pkg/mod.py", 13)], [("line", "pkg/mod.py", 2)], []]
    assert gave_up == set()
    # a line the reconstruction kept and the copy gave up: the whole file
    sidecar = run / ".ghost_known.json"
    known = json.loads(sidecar.read_text())
    known["pkg/mod.py"]["kept"].remove(7)
    sidecar.write_text(json.dumps(known))
    assert asks(7, gave_up) == [("file", "pkg/mod.py")] and asks(16, gave_up) == [("line", "pkg/mod.py", 15)]
    assert gave_up == {"pkg/mod.py"}  # (ask_run's round log: whole_file_requests)
    # without either record of what is kept (a build of a world known whole), or with a broken one
    for root in (run, recon):
        os.rename(root / ".ghost_known.json", tmp_path / "known.json")
        assert asks(7) == [("line", "pkg/mod.py", 6)]
        (root / ".ghost_known.json").write_text("{")
        assert asks(7) == [("line", "pkg/mod.py", 6)]
        os.replace(tmp_path / "known.json", root / ".ghost_known.json")
    assert asks(7) == [("file", "pkg/mod.py")]
