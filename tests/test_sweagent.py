import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ghostrepo.patches import parse_patch  # noqa: E402
from ghostrepo.sweagent import extract_action, parse_trajectory  # noqa: E402

FOOT = "\n\n(Open file: {o})\n(Current directory: /repo)\nbash-$"


def ai(cmd: str) -> dict:
    return {"role": "ai", "text": f"DISCUSSION\nthinking\n```\n{cmd}\n```\n"}


def obs(text: str, open_file: str = "n/a") -> dict:
    return {"role": "user", "text": text + FOOT.format(o=open_file)}


def window(path: str, total: int, start: int, rows: list[str]) -> str:
    out = [f"[File: {path} ({total} lines total)]"]
    if start > 1:
        out.append(f"({start - 1} more lines above)")
    for k, r in enumerate(rows):
        out.append(f"{start + k}:{r}")
    below = total - (start + len(rows) - 1)
    if below > 0:
        out.append(f"({below} more lines below)")
    return "\n".join(out)


BASE = [f"line{i}" for i in range(1, 11)]  # a 10-line base file


def test_extract_action_last_block():
    assert extract_action("x\n```\nls -a\n```\n") == "ls -a\n"
    assert extract_action("```\nfirst\n```\nthen\n```\nsecond\n```\n") == "second\n"
    assert extract_action("no block") is None


def test_open_window_yields_base_lines():
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai("open a.py"),
        obs(window("/repo/a.py", 10, 1, BASE), "/repo/a.py"),
    ]
    p = parse_trajectory(traj, root="/repo")
    assert p.world.lines["a.py"] == {i: f"line{i}" for i in range(1, 11)}
    assert p.world.lengths["a.py"] == 10


def test_edit_tracking_maps_post_edit_views_back_to_base():
    # replace lines 3..4 with three new lines -> file grows from 10 to 11 lines
    new = BASE[:2] + ["NEW_A", "NEW_B", "NEW_C"] + BASE[4:]
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai("open a.py"),
        obs(window("/repo/a.py", 10, 1, BASE[:2]), "/repo/a.py"),  # sees only lines 1-2
        ai("edit 3:4\nNEW_A\nNEW_B\nNEW_C\nend_of_edit"),
        obs(window("/repo/a.py", 11, 1, new) + "\nFile updated. Please review the changes.", "/repo/a.py"),
    ]
    p = parse_trajectory(traj, root="/repo")
    got = p.world.lines["a.py"]
    # base lines 1,2 and 5..10 are witnessed (5..10 via the post-edit view), 3,4 are not
    assert got == {i: f"line{i}" for i in [1, 2, 5, 6, 7, 8, 9, 10]}
    assert p.stats.edits_ok == 1 and p.stats.edit_desyncs == 0


def test_failed_edit_hypothetical_window_is_ignored():
    hyp = BASE[:2] + ["BROKEN("] + BASE[3:]
    text = (
        "Your proposed edit has introduced new syntax error(s).\n\nERRORS:\n- E999 SyntaxError\n\n"
        "This is how your edit would have looked if applied\n-----\n"
        + window("/repo/a.py", 10, 1, hyp)
        + "\n-----\n\nThis is the original code before your edit\n-----\n"
        + window("/repo/a.py", 10, 1, BASE)
        + "\n-----\nYour changes have not been applied. Please fix your edit command and try again."
    )
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai("open a.py"),
        obs(window("/repo/a.py", 10, 1, BASE[:1]), "/repo/a.py"),
        ai("edit 3:3\nBROKEN(\nend_of_edit"),
        obs(text, "/repo/a.py"),
    ]
    p = parse_trajectory(traj, root="/repo")
    assert p.world.lines["a.py"][3] == "line3"
    assert not p.world.conflicts


def test_created_files_are_not_base():
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai("create reproduce.py"),
        obs("[File: /repo/reproduce.py (1 lines total)]\n1:", "/repo/reproduce.py"),
        ai("edit 1:1\nprint('hi')\nend_of_edit"),
        obs("[File: /repo/reproduce.py (1 lines total)]\n1:print('hi')\nFile updated.", "/repo/reproduce.py"),
    ]
    p = parse_trajectory(traj, root="/repo")
    assert "reproduce.py" not in p.world.lines


def test_shell_write_desyncs_file():
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai("sed -i 's/line5/X/' a.py"),
        obs("Your command ran successfully and did not produce any output."),
        ai("open a.py"),
        obs(window("/repo/a.py", 10, 1, BASE[:4] + ["X"] + BASE[5:]), "/repo/a.py"),
    ]
    p = parse_trajectory(traj, root="/repo")
    assert "a.py" not in p.world.lines  # untrusted after an untracked write


def test_search_file_and_grep_n():
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai('search_file "line7" a.py'),
        obs('Found 1 matches for "line7" in /repo/a.py:\nLine 7:line7\nEnd of matches for "line7" in /repo/a.py'),
        ai("grep -rn line9 ."),
        obs("./a.py:9:line9"),
    ]
    p = parse_trajectory(traj, root="/repo")
    assert p.world.lines["a.py"] == {7: "line7", 9: "line9"}


def test_git_diff_context_lines_are_base():
    diff = "diff --git a/a.py b/a.py\nindex 1..2 100644\n--- a/a.py\n+++ b/a.py\n@@ -4,3 +4,3 @@\n line4\n-line5\n+X\n line6"
    traj = [
        {"role": "system", "text": "sys"},
        {"role": "user", "text": "issue"},
        ai("git diff"),
        obs(diff),
    ]
    p = parse_trajectory(traj, root="/repo")
    assert p.world.lines["a.py"] == {4: "line4", 5: "line5", 6: "line6"}


def test_parse_patch_touched_lines():
    patch = (
        "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -10,4 +10,5 @@\n ctx10\n-old11\n+new11\n+new11b\n ctx12\n ctx13\n"
    )
    fp = parse_patch(patch)["m.py"]
    assert fp.removed == {11}
    assert fp.context == {10, 12, 13}
    assert 11 in fp.touched
