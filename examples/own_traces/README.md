# Own traces: a world from a tool-calling agent's trace

`trace.jsonl` is a twelve-event trace of a hypothetical agent with five tools: `list_dir`,
`read_file`, `grep`, `edit_file` and `shell`. The agent works on the issue of the
[quickstart](../quickstart/README.md) ("`mean([])` raises `ZeroDivisionError`; it should return
0.0") in a checkout of `../quickstart/repo`. Each event holds the tool's arguments and its output.
`to_world.py` converts the trace to a world, using only the standard library. Its docstring states
the trace format and what it assumes of each tool. [Rebuilding a repository from your own
traces](../../docs/own-traces.md) says what a world claims and how to write a converter for your
own agent.

## The trace, and what `to_world.py` records

A world describes the base commit, so the converter maps each line it sees back to the line's
number in the base, through the agent's edits. It leaves out a file whose edits it cannot follow,
and it records nothing after a command that may have written any file.

| # | Event | Recorded |
|---|---|---|
| 1 | `list_dir .`: `.git/`, `calc/`, `tests/` | `calc` and `tests` in `dirs_exist`, `.` in `complete_dirs`; nothing of `.git` |
| 2 | `grep "def mean" .`: `calc/stats.py:4:def mean(xs):` | line 4 of `calc/stats.py` |
| 3 | `read_file calc/stats.py`, lines 1-10 "of 21" | lines 1-10; length 21 |
| 4 | `list_dir calc`: `__init__.py`, `stats.py` | both in `files_exist`, `calc` in `complete_dirs` |
| 5 | `read_file calc/__init__.py`, line 1 "of 1" | line 1; length 1 |
| 6 | `shell python -m pytest -q tests/test_stats.py`: `test_mean_empty` fails | nothing; a test run is taken to write no file |
| 7 | `edit_file calc/stats.py`: replaces lines 5-6 with four lines, adding `if not xs:` and `return 0.0`; prints `Edited calc/stats.py` | the edit, which the output shows was made: lines 5-8 are now taken as the agent's, and the lines after them moved down by 2 |
| 8 | `read_file calc/stats.py`, lines 1-14 "of 23" | lines 1-4 and 9-14, at base lines 1-4 and 7-12; not lines 5-8; no length |
| 9 | `shell python -m pytest -q tests/test_stats.py`: 3 passed | nothing |
| 10 | `shell git diff` | nothing; `to_world.py` does not read diffs |
| 11 | `shell ruff format calc/stats.py`: `1 file left unchanged` | nothing, and nothing more: a formatter may write files |
| 12 | `read_file calc/stats.py`, lines 12-23: the body of `median` | nothing |

Event 8 shows `def median(xs):` at line 14, and the world has it at line 12, where the base has it.
Event 12 shows the body of `median`, but it comes after the formatter ran. `ruff` says that it left
the file unchanged, but `to_world.py` does not read a command's output: it treats every command
that its `READ_ONLY` list does not allow as one that may have written any file.

## Run it

You need Python 3.10 or later with pytest installed for the same interpreter (see the
[quickstart](../quickstart/README.md)). Run every command below from this directory.

```bash
export PYTHONPATH=$PWD/../..
```

```bash
python to_world.py trace.jsonl -o /tmp/ot/world.json
```

prints

```
13 lines in 2 files; 2 directories listed whole, naming 2 files and 2 directories
event 11 (shell: ruff format calc/stats.py) may have written any file; the rest left out
```

```bash
python -m ghostrepo build /tmp/ot/world.json /tmp/ot/ghost --verifier-from ../quickstart/repo
```

prints `{"files": {"exact": 1, "filled": 1}, "py_witnessed": 13, "py_kept": 13}`. The world has
all of `calc/__init__.py`, so the build writes it whole. `calc/stats.py` is filled: lines 1-12 are
the base's, and line 13, the first line of `median`'s body, is `raise __GhostGap__(13)`. `build`
copies the tests from `../quickstart/repo`.

Grade the quickstart's correct fix and its wrong one on the tests the issue is about:

```bash
python -m ghostrepo grade /tmp/ot/ghost --patch ../quickstart/fix.diff -- -k mean
```

```bash
python -m ghostrepo grade /tmp/ot/ghost --patch ../quickstart/wrong.diff -- -k mean
```

The first prints `"verdict": "pass"` with `"passed": 2` (exit status 0). The second prints
`"verdict": "fail"` with `"failed": ["tests/test_stats.py::test_mean_empty"]` (exit status 1).
These are the real repository's verdicts.

Now grade every test:

```bash
python -m ghostrepo grade /tmp/ot/ghost --patch ../quickstart/fix.diff
```

`test_median` calls `median`, whose body the world does not have. The run reached the gap, so the
grader abstains (exit status 3) instead of reporting that `test_median` failed. It prints
`"verdict": "abstain"`, `"hits": {"gap": 1}` and what a verdict needs, in the base's line numbers:
`"needs": ["calc/stats.py:13"]`, and `"requests": [["line", "calc/stats.py", 13]]` for `disclose`.

The repository's owner answers from the real checkout:

```bash
python -m ghostrepo grade /tmp/ot/ghost --patch ../quickstart/fix.diff > /tmp/ot/grade.json
```

```bash
python -m ghostrepo disclose ../quickstart/repo /tmp/ot/world.json --needs /tmp/ot/grade.json \
    -o /tmp/ot/world2.json
```

prints `"disclosed": {"calc/stats.py": "13-21"}` and `"lines": 9`: the body of `median`. The
quickstart's trace never showed line 11, so there `disclose` gives `"11,13-21"`; here event 8
showed it. Build and grade again:

```bash
python -m ghostrepo build /tmp/ot/world2.json /tmp/ot/ghost2 --verifier-from ../quickstart/repo
```

```bash
python -m ghostrepo grade /tmp/ot/ghost2 --patch ../quickstart/fix.diff
```

```bash
python -m ghostrepo grade /tmp/ot/ghost2 --patch ../quickstart/wrong.diff
```

`build` prints `{"files": {"exact": 2}, "py_witnessed": 22, "py_kept": 22}`. The fix passes all
three tests (`"verdict": "pass"`, `"passed": 3`, exit status 0). `wrong.diff` fails
`test_mean_empty` (`"verdict": "fail"`, exit status 1). These are the real repository's verdicts.

`tests/test_own_traces.py` runs these steps. It also checks the world against
`../quickstart/repo`: every line is the base's, no line the agent wrote appears, and line 12 is
`def median(xs):`. And it runs `to_world.py` on small traces of its own, one for each case in which
the docstring says the script leaves something out, and others for how it places paths and maps
lines through several edits.

## Adapting `to_world.py`

* Match `NUMBERED`, `NOTICE` and `MATCH` to what your tools print, and the keys of `event` to your
  trace's.
* Check each assumption that the docstring states for your tools: how the listing marks
  directories and links, whether the read tool's count counts a last line with no newline after
  it, and whether grep prints the path when it searches one file.
* Check that your trace lists the tool calls in the order they ran. A harness that runs one turn's
  calls at once may log them in the order they were issued
  ([From observations to facts](../../docs/own-traces.md#from-observations-to-facts)).
* Check that no output in your traces was capped. If your harness caps outputs, drop the last line
  of a capped output: a match line cut part way still parses, with a shortened text.
* The script knows a link only from a listing that shows it. Compare the links of your
  repositories (mode `120000` in `git ls-tree -r BASE`) with what your traces list
  ([What not to record](../../docs/own-traces.md#what-not-to-record)).
* The replay of edits needs an edit tool that changes nothing unless `old_str` occurs exactly once
  in the file, matched exactly as the file has it, and that changes no other byte of the file: no
  tab, line end, trailing space or final newline. For a tool that replaces the first occurrence,
  the converter must also have seen every line from line 1 through the occurrence; for one that
  replaces every occurrence, the whole file
  ([Mapping through edits](../../docs/own-traces.md#mapping-through-edits)).
* Match the success and failure tests in the `edit_file` branch to what your tool prints
  (`Edited PATH`, and a message that starts with `Error`), and check that a failed edit changes
  nothing. The script gives up on a file after an edit whose output is neither.
* Check `READ_ONLY` and `QUIET_OPTIONS` for your agent. A test suite that writes into the
  repository makes a test run a writer, and so does an option that writes files in pytest's
  configuration (`addopts`) or environment (`PYTEST_ADDOPTS`).
* Record a directory in `complete_dirs` only if your listing tool hides nothing and gives every
  entry's type.
* Pass `--root` if your agent's paths are absolute (for example `--root /repo`). Without it, the
  script records nothing of a listing, a read or a grep of an absolute path, and nothing at all after
  an edit of one that did not fail.
