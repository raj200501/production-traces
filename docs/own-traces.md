# Rebuilding a repository from your own traces

Part of [Ghost repos](../README.md).

`python -m ghostrepo world` reads SWE-agent traces. If your agent uses other tools, such as
`read_file(path, offset, limit)`, `list_dir`, `grep`, `edit_file(path, old_str, new_str)` and
`shell`, you write the converter yourself. It reads the trace and writes a *world*: the facts that
the trace shows about the repository at the base commit. `build`, `grade` and `disclose` take a
world from any converter. This page says what each fact in a world claims, how each kind of
observation maps to facts, and what to leave out.
[examples/own_traces](../examples/own_traces/README.md) has a sample trace, a converter, and the
commands run end to end.

## The design rule

The grader takes every fact in the world as true. It abstains when a run reaches something the
world does not know, within the assumptions of the
[soundness contract](soundness.md#soundness-contract). So the two kinds of converter error cost
different things:

* A fact claimed wrongly is a silent-error risk. The run uses it as the real repository's, and the
  verdict can differ from the real one with nothing logged.
* A fact left out costs coverage: a run that needs it abstains, and names what it needs. This holds
  only as far as the contract's assumptions hold. Where they do not, the verdict can still differ
  from the real one with nothing logged:
  [What leaving a fact out does not cover](#what-leaving-a-fact-out-does-not-cover) lists the cases
  that apply to a world from a converter.

When a converter cannot be sure of a fact, it leaves the fact out. This is the design rule.

Here is an example, checked on the sample trace. The agent edits `calc/stats.py` (event 7), then
reads lines 1-14 (event 8). A converter that records that read at the numbers it shows records the
agent's own `if not xs:` as base line 6. The reconstruction then holds the fix. Graded with
`-k mean`, a patch that changes nothing passes (`"verdict": "pass"`, exit status 0), where the real
repository fails `test_mean_empty`. The example's converter maps the read through the edit and
records neither line the agent wrote. With its world the same patch fails `test_mean_empty`, as it
does in the real repository.

### What leaving a fact out does not cover

What a world leaves out is covered only by the assumptions A1 to A3 of the
[soundness contract](soundness.md#soundness-contract), and it is exposed to the holes listed there
under Known holes. The cases below apply to a world from a converter. Each was checked with a small
world and a test that the real repository passes and the reconstruction fails, with nothing logged
that withholds a verdict.

* Hidden lines at module and class level are assumed to bind names that the shown lines do not
  bind, and to do nothing else (A1). A lookup of a missing name is logged at module level. At class
  level it is logged only with static facts, which a converter does not write; without them it is
  caught only after the run, if the test output shows the error and no file defines the name
  (`undef_out`). A hidden method that overrides an inherited one raises no error at all: it
  resolves to the inherited one. With `__eq__` hidden between two lines of its class that the world
  shows, `Point(1) == Point(1)` is false.
* A hidden line at module or class level that does more than bind a new name breaks A1: a
  rebinding of a name that a shown line binds, a call, an assignment to an attribute or an item.
  Only static facts log such a line, and a converter does not write them. With `TIMEOUT = 30`
  shown and a hidden `TIMEOUT = 5` after it, the reconstruction has a blank line where the hidden
  one was, and `conf.TIMEOUT` is 30. Likewise `CONFIG` stays empty after a shown `CONFIG = {}` and
  a hidden `CONFIG.update(a=1)` or `CONFIG["a"] = 1`. Such lines stay hidden where the trace stops,
  or the converter gives up on the file, before the rest of the module is shown.
* A module the world does not show, below a package it has, is assumed not to exist (A2). A failed
  import of it is logged only at the any tier (`nomodule`), and an any-tier record does not withhold
  a verdict by itself (a run that also skipped a test abstains). Say the base has `calc/extra.py`,
  the world leaves it out, and a test imports `calc.extra` inside `try`/`except ImportError`. The
  test then fails in the reconstruction, where the real repository passes it. After the run, the
  grader also looks in the run's output for missing modules of the repository (`undef_out`), but a
  test that catches the error leaves nothing there to find. Record every module that the trace shows
  to exist.
* A file the world holds whole is written as its lines joined with LF, with an LF after the last.
  A file with CRLF line ends, or with no newline after its last line, is then read with other bytes
  (see [lengths](#lengths)).
* A world knows no modes and no links. A file is written without its execute bit, and a link as a
  plain file or directory. A probe of the mode or of the link (`os.access`, `os.path.islink`)
  answers as for a plain file or directory.
* The build makes a file known only to exist as a stand-in: a module as a stub, another file empty
  (see [exists](#exists)). A probe of its size (`os.path.getsize`, `os.stat`) reads the
  stand-in's, with nothing logged.
* With `.` whole, a listing of the root also shows the reconstruction's manifests (`.ghost_*`),
  with nothing logged.

## What a world claims

A world is one JSON object. Every path in it is relative to the repository's root, with `/`
between its parts, no leading `./` and no `..`. The root itself is `.`. Every fact describes the
base commit, the repository before the agent changed anything, never the agent's edits. Here is the
example's world, with lines 5 to 12 of `calc/stats.py` left out of this excerpt:

```json
{
 "lines": {
  "calc/__init__.py": {"1": "from .stats import mean, median"},
  "calc/stats.py": {"1": "\"\"\"Small statistics helpers.\"\"\"", "2": "", "3": "",
                    "4": "def mean(xs):"}
 },
 "lengths": {"calc/__init__.py": 1, "calc/stats.py": 21},
 "exists": ["calc/__init__.py", "calc/stats.py"],
 "files_exist": ["calc/__init__.py", "calc/stats.py"],
 "dirs_exist": ["calc", "tests"],
 "complete_dirs": [".", "calc"]
}
```

### lines

`{path: {line number: text}}`. The number is the line's number in the base commit's file, counted
from 1. It is a string, because JSON object keys are strings (`load_world` in `ghostrepo/cli.py`
reads each key with `int`). The text is the line exactly as the file has it, without its line
ending (LF, or CR and LF).

### lengths

`{path: n}`, where n is the number of lines the file has in the base. A last line with no newline
after it counts; a newline after the last line starts no line. If lines 1 to n are all known, the
build writes the file whole: the lines joined with LF, with an LF after the last. (A Python file
that does not parse becomes a stub instead.) Without a length, the file may go on after its last
known line, and the build marks that part as unknown. A Python file with length 0 and no lines is
built empty.

Reads of a file written whole are not logged, so its bytes must be the base's. They are not if the
file's lines end in CR and LF, or if its last line has no newline after it. A program that reads
the file then gets other bytes, with nothing logged; Python runs such a source file the same way.
So record a length only if you know how the file's lines end:

* If a line the trace shows ends in a CR, leave out the file's length. Reads of the file are then
  logged.
* A numbered view does not show whether the last line has a newline after it. Leave out the length
  of a file that is not Python unless the trace shows that its last line ends with a newline. A
  Python file keeps the risk for a program that reads it as data, such as a test that checks how
  source files end: `to_world.py` records the length of a Python file all the same.
  `python -m ghostrepo world` records the length of every file whose line count the trace shows,
  Python or not.
* Where the trace shows that the last line has no newline after it (a whole-file read whose
  output does not end with one, a diff's `\ No newline at end of file`), leave out the length,
  Python or not: the build would add one.

### exists

`[path]`, the paths that exist in the base. A path that has lines does not need to be listed. The
build makes a stand-in for a known path that has no lines:

* A `.py` file becomes a stub, and importing it is logged (`stub`).
* An `__init__.py` becomes a stub too: running it is logged, and so is a lookup of a name it may
  define.
* A name with an extension becomes an empty file, and reading it is logged.
* A name without an extension (`Makefile`, `data`) may be a directory, so the build does not make
  it. A run that finds it missing logs `pathgap`.

### Optional existence facts

* `files_exist`: paths known to be regular files. They are built as for `exists`, except that a
  name without an extension is made too, as an empty file whose reads are logged.
* `dirs_exist`: paths known to be directories. Such a directory may have nothing known below it.
  If it is also not whole and not a test directory, it holds files that the world does not know: a
  path found missing below it is logged (`pathgap`), and it imports as a package whose
  `__init__.py` is unknown. Unless test paths or `testpaths` limit it, pytest collects from the
  root and walks the directories below it, so such a directory makes that run abstain: pass the
  test paths after `--` (`-- tests`), or answer the request with `disclose`.
* `complete_dirs`: directories whose every entry the world names (`.` for the root). Listing one
  logs nothing. A path found missing in one is logged only at the any tier (`nofile`), which does
  not withhold a verdict by itself (a run that also skipped a test abstains). With `.` whole, and
  `src/` whole or absent, a missing module the world does not show counts as not the repository's. A
  run that misses an optional dependency that is not installed then still gets a verdict.
* `known_absent`: paths the base lacks. A path found missing at or below one is logged only as
  `nofile`. The build drops one that has something the world shows at or below it.

Each of these is safe to claim only under the following conditions:

* `files_exist` and `dirs_exist`: claim these only from a listing or a probe that gives the path's
  type, made before the agent could have made or removed the path. `ls -l` gives the type in the
  first letter of each line: `-` for a file, `d` for a directory, `l` for a link. `os.scandir`
  gives it with `is_dir(follow_symlinks=False)` and `is_symlink()`. `ls -p` puts `/` after a
  directory's name, but not after a link to a directory. `ls -F` puts one of `*/=>@|` after a
  name: `/` after a directory, `@` after a link, `*` after an executable file. Strip these marks
  from the names. Record a link in `exists` only. A probe that follows links, such as `test -d`,
  `test -f` or `os.path.isdir`, answers for the link's target, and the build then makes a plain
  file or directory for the link.
* `complete_dirs`: claim it only from a listing that hides nothing and gives every entry's type,
  such as `ls -la` or `os.scandir`, and only if every entry goes to `files_exist` (or has lines) or
  to `dirs_exist`. So a directory that holds a link is not claimed whole. Version control, caches,
  virtual environments and install metadata are not the repository's: leave them out, and claim
  the directory all the same (see [A directory listing](#a-directory-listing)). `ls -a`, `ls -A`
  and `os.listdir` hide nothing, but give no types: record their entries in `exists`, and leave the
  directory out of `complete_dirs`. An entry recorded only in `exists` whose name has no extension
  is not built, and a listing of a directory claimed whole then lacks it with nothing logged.
  (Checked: a test that looks for `Makefile` in the listing fails, where the real repository
  passes.) Do not claim it from `ls` without `-a`, which hides names that start with a dot. Do not
  claim it from a listing filtered by a pattern, by ignore rules or by a cap on entries. Do not
  claim it from a listing made after the agent or a command could have added or removed an entry.
* `known_absent`: claim it only for paths the base lacks. A trace's `No such file or directory`
  shows that a path was missing when the command ran. That is evidence about the base only if you
  know which path of the repository the command looked for, and nothing before the command could
  have removed it. The path must also not be a link whose target is missing: `cat`, `test -e` and
  `open()` give the same error for such a link, which the repository can hold.

### Keys a converter leaves out

The owner's tools (`footprint`, `disclose`) write `open_dirs`, `facts`, `absent`, `gone`,
`withheld`, `raw`, `binary` and `executable` from the real checkout. These keys hold listings whose
entries are unknown, the static facts of Python files, what the repository lacks, comments
disclosed as blank lines, exact bytes, binary files and execute bits (`load_world_extra` in
`ghostrepo/cli.py`). A converter does not write them.

## What a wrong fact does, and what a missing one does

Each row was checked with a small world and a test that probes the fact:

| Fact | Claimed wrongly | Left out |
|---|---|---|
| a line | the run executes the wrong line; nothing is logged | inside a function, a gap: a run that reaches it is logged (`gap`); at module and class level, assumed to bind names that the shown lines do not bind and to do nothing else (A1): a lookup of a missing name is logged at module level, but at class level only with static facts, which a converter does not write, and a hidden rebinding of a shown name is not logged at all ([above](#what-leaving-a-fact-out-does-not-cover)) |
| a length | the build takes the file as whole and drops what follows, with no gap; what the dropped lines did is lost, and the run is caught only if its output shows a name no file defines (`undef_out`) | the file may go on after its last known line, and a run that reaches that part is logged |
| `exists` | a `.py` stub: importing it is logged, a probe of it is not; another name: a probe of it is logged (`pathgap`) | a probe or a read of it is logged (`datagap`, `pathgap`); a failed import below a known package is logged only as `nomodule` ([above](#what-leaving-a-fact-out-does-not-cover)) |
| `files_exist` | a stand-in; a probe of it is not logged | as for `exists` |
| `dirs_exist` | made; with nothing known below it, a path found missing below it is logged (`pathgap`) | made anyway if a known path lies below it; otherwise a probe of it is logged (`datagap`) |
| `complete_dirs` | a listing lacks the entries the world lacks, and a probe of one finds it missing (`nofile`, any tier) | listing it is logged (`dirgap`), and so is a probe of a missing path in it (`datagap`) |
| `known_absent` | a probe finds the path missing (`nofile`, any tier) | a probe of it is logged (`datagap`) |

## From observations to facts

Every rule below holds only while the file is as the base has it, that is, while neither the agent
nor a command it ran could have written the file. After an edit the rule still holds if you map
each line number back through the agent's edits (see
[Mapping through edits](#mapping-through-edits)).

The rules also need the events in the order the tools ran. A harness that runs one turn's calls
at once may log them in the order they were issued, so that a read logged before an edit shows the
file after it. If a turn's calls may run at once, a turn that holds an edit, or a command that may
write, gives no order among its calls: record nothing from the turn's other calls, give up on each
file the turn edits, and take a command as one that ran first (one that may have written any file
leaves nothing to record from the turn or after it).

### A view of numbered lines

`read_file(path, offset, limit)`, `cat -n` or an editor's view shows each line next to its number:
record the line at that number. A count that the view prints ("lines 1-10 of 21") is the file's
length only if the tool counts lines as a world does (see [lengths](#lengths)). A tool that counts
newlines, as `wc -l` does, gives one less for a file whose last line has no newline after it, and
the build would then drop that line with no gap. Before you record the count, check it on a file
with no newline at its end and on one that ends in a blank line.

* `nl` without `-ba` does not number blank lines, so its numbers drift from the line numbers after
  the first blank line.
* A viewer that cuts or wraps long lines, expands tabs or strips trailing spaces does not show the
  line's text.
* Split tool output at `\n` only. Python's `str.splitlines()` also splits at form feeds, vertical
  tabs, `\x1c` to `\x1e`, `\x85`, `\u2028` and `\u2029`, and none of these ends a line in a Python
  source file.
* A view that shows no line, of an empty file or past the end of one, still shows that the file
  exists: record it in `exists`.
* A line shown with a CR at its end has a CRLF line end. Record it without the CR, and leave out
  the file's length (see [lengths](#lengths)).
* Python ends a line at a CR that no LF follows; git and most tools do not. Leave out a file that
  holds one.

### A whole-file read

`cat path` or `open(path).read()` shows line k as the k-th line of the output. The length is the
number of newlines, plus one if the last line has no newline after it. `wc -l` counts only the
newlines. Record the length only if the output is whole and ends with a newline: a tool that cuts
long output, or strips trailing newlines from it, leaves the count unsure, and the build ends a
file it writes whole with a newline, which a file whose last line has none lacks (see
[lengths](#lengths)). `cat a b` joins two files with no mark between them.

### A directory listing

Each entry exists. If the listing gives each entry's type, record files in `files_exist`,
directories in `dirs_exist` and links in `exists`; otherwise record each entry in `exists`. Record
the directory in `complete_dirs` only under the conditions [above](#optional-existence-facts). A
filtered listing (a pattern, `ls` without `-a`) still shows that its entries exist, but not that the
directory holds nothing else. A link that a listing shows was one from the start: what the trace
shows through it, before the listing too, is not the base's under that path (see
[What not to record](#what-not-to-record)). Leave out `.git`, caches, virtual environments and
install metadata (`__pycache__`, `.pytest_cache`, `.venv`, `*.egg-info` and the like). They are not
the repository's. The build makes none of them from a name known only to exist (`_CHECKOUT_STATE`
in `ghostrepo/ghost.py`), but it writes a file below most of them whose lines the world has (all but
`.git` and the project's `*.egg-info`), and makes a directory in `dirs_exist`: record nothing at or
below them. `ls -l` prints a `total` line first, `ls -a` lists `.` and `..`, and `ls -R` prints a
header line (`dir:`) before each directory's entries. An error message
(`ls: cannot access 'x': No such file or directory`) holds words that a parser can take for names.

### grep -n output

A match line `PATH:LINE:TEXT` is line LINE of PATH: record it as you would a view.

* Context lines (`-A`, `-B`, `-C`) print `PATH-LINE-TEXT`, and a context line whose text holds
  `:12:` can parse as a match on a path that does not exist. Parse only match lines.
* `grep -o` prints only the matched part, not the line.
* Over a single file, grep prints no path, only `LINE:TEXT` (unless given `-H`). A parser that
  expects `PATH:LINE:TEXT` then takes a line whose text starts with digits and a colon, such as
  `3:8080:80`, for a match in a file named by its line number. Keep only matches at or below the
  path that grep searched.

### A traceback

A traceback names a file and a line number, but it does not show the line's text. Python prints the
source line with its indentation stripped. pytest prints a function's source with a four-column
margin (`>` marks the failing line, `E` the error), and it dedents a method. The numbers are those
of the file when the test ran, after the agent's edits. At most, a traceback shows that the file
existed then.

### A diff the agent printed

`git diff` prints a header `@@ -START,COUNT +...@@` before each hunk. The hunk's `-` (removed) and
` ` (kept) lines are lines START to START+COUNT-1 of the old file. A missing COUNT means 1. The `+`
lines are the agent's: never record them. `git diff` with no arguments compares the work tree with
the index, so its old side is the base only if nothing was staged or committed. `git diff HEAD`
compares with HEAD, so it needs nothing committed. `git diff BASE` compares with the base commit,
whatever was staged or committed.

* Count each hunk's lines by its header. A removed line whose text starts with `-- ` reads `--- `,
  like a file header.
* `\ No newline at end of file` after a `-` or ` ` line means that line is the old file's last, and
  that the file ends with no newline. The build would add one (see [lengths](#lengths)), so leave
  out the file's length.
* An option that ignores whitespace (`-w`, `-b`, `--ignore-space-at-eol`, `--ignore-cr-at-eol`)
  makes git print each kept line as the new file has it. From such a diff, record only the `-`
  lines; the kept lines still count for the numbering.
* `-R` swaps the two sides: its `-` lines are the agent's.

The example's converter does not read diffs.

### A shell command's output

Other output shows no line at a known number, so record nothing from it. Also treat any command as
one that may have written any file, unless you know it writes none of the repository's files.
Commands that write files include formatters (`ruff format`, `black`), `sed -i`, `git checkout`,
`git stash`, code generators, installs that run build steps, and test runs that write into the
repository. Options can write files too, such as pytest's `--basetemp` and `--junitxml`, and so can
one in pytest's configuration (`addopts`) or environment (`PYTEST_ADDOPTS`), which the trace may not
show. Read a command's words as the shell passes them on: it removes quotes and escapes
(`"--junitxml=r.xml"`, `\--junitxml=r.xml`), expands braces (`{--junitxml=r.xml,}`) and globs (a
`*` matches a file named like an option, if there is one), and pytest reads more options from a
file that a word starting with `@` names. After such a command, record nothing more of any file it
may have written. The example's converter records nothing more at all. It splits a command as the
shell would (`shlex.split`), and takes it for a writer if the command holds a backslash or a brace,
or a word that starts with `-`, `@` or a glob character and is not in `QUIET_OPTIONS`.

## What not to record

* A line seen after the agent edited its file, unless you mapped its number through every edit
  since the base. A line the agent wrote must not appear in the world at any number.
* Anything of a file after a command that may have changed it.
* Anything after an edit whose path the converter cannot place in the repository, such as an
  absolute path when the root is unknown or is another, or a path through `..`. The edit may have
  written any file of the repository, so treat it as a command that may have written any file.
  Treat an edit of a path that is not the repository's, such as one below `.venv`, the same way: a
  link there can lead into the repository (an install that links the package), and the trace may
  not show it.
* Anything seen through `..`: a read's lines, a search's matches, a listing's entries. Where `docs`
  is a link, `docs/../a.py` is a file in the directory above the link's target, not `a.py`, though
  normalizing the path as text gives `a.py`.
* A line seen through a link, and anything after an edit through one. The file that the link points
  to has another path, and an edit under either path changes what reads of the other show. A link
  was one from the start, so take every link that any listing in the trace shows as known before
  you replay the trace: an edit through a link that a later listing shows is still an edit through
  one.
* A converter knows only the links that the trace shows. It takes a link that no listing shows for
  a plain file or directory: it records what it sees through it under the link's path, and after
  an edit through it, or of the file it points to, reads under the other path show the edit.
  `to_world.py` assumes that the trace lists every link that it uses; check this against the base's
  links (mode `120000` in `git ls-tree -r BASE`). A converter that cannot assume this can follow an
  edit only of a path that listings show to be a file with only directories above it. It then
  treats any other edit that did not fail as a command that may have written any file, and after
  the first edit it records lines only of such paths. (Before any edit, what a read shows through
  a link is the base's under the link's path too.)
* A line whose number you cannot be sure of. Examples: a view that skips, cuts or wraps lines;
  output cut off part way; `nl` without `-ba`; a match line you cannot tell from a context line.
* A line whose text may be cut: the last line that an output shows where the harness capped it (at
  a number of characters or lines). A match line cut part way still parses, with a sure number and
  a shortened text. `to_world.py` assumes that no output was capped. It leaves out a read that
  does not end with its count, but it records a grep's last match line.
* A line that the trace shows with two different texts at one base number.
* Paths through `.git`, caches and install metadata.

### Mapping through edits

A converter can map line numbers through an edit only if it knows which lines the edit replaced.
For `edit_file(path, old_str, new_str)` that depends on what the tool does when `old_str` occurs
more than once in the file. Check this on your tool:

* A tool that changes nothing unless `old_str` occurs exactly once (the example's): the converter
  must have seen every line the occurrence covers, as the file was at that moment, among lines it
  saw one after another, and found `old_str` there exactly once.
* A tool that replaces the first occurrence: the same, and the lines the converter saw one after
  another must run from line 1 through the occurrence, so that no earlier occurrence is hidden.
* A tool that replaces every occurrence: the converter must have seen the whole file, and must map
  every occurrence.

Otherwise give up on the file. The tool must also match `old_str` exactly as the file has it: if it
ignores whitespace or matches approximately, the converter cannot tell which lines matched. Lines
after the occurrence shift by the difference in line count. Treat every line of the replacement as
the agent's: the converter saw the old lines before the edit, so it loses no fact.

A successful edit must also leave every byte outside the occurrence as it was: tabs, line ends,
trailing spaces, the final newline, the encoding. Some editors rewrite the whole file when they
save: they expand tabs, normalize line ends, strip trailing spaces or add a final newline. A later
read then shows the rewrite in lines that the converter maps as unchanged, and it records them as
the base's. Check this on your tool. With a tool that fails the check, record nothing of a file
after its first successful edit.

Tell a successful edit from a failed one by what the tool prints, and check on the tool that a
failed edit changes nothing. A failed edit then needs no mapping. If the output is neither, the
converter does not know whether the file changed, and gives up on the file. `to_world.py` takes
`Edited PATH` for success and a message that starts with `Error` for a failure.

`examples/own_traces/to_world.py` gives up on a file in three more cases:

* `old_str` overlaps itself, as `aba` does. Two occurrences can then overlap, where a tool counts
  only one.
* `old_str` ends with the newline after the last line of a run of lines it saw. That line may be
  the file's last, with no newline after it, and the tool then matched `old_str` somewhere else.
* The edit joins the last line it changes to the next: `old_str` ends with a newline that the edit
  does not put back, as with `old_str` `"x = 1\n"` and `new_str` `"x = 1; "`. The converter maps an
  edit only over the lines that `old_str` covers.

When the converter gives up on a file, it records nothing more of that file. Where the tool made an
edit whose `old_str` is not in the file as the converter saw it whole (every line through its
length), it also drops what it recorded of the file before: the lines it saw are not the file the
tool edited, as when the trace lists a read before an edit that ran first.

## Checking a converter

Run the converter on traces of repositories you have. Compare every recorded line with the base
commit (`git show BASE:PATH`), and every length with the file's line count, counted as a world
counts it (the newlines, plus one for a last line with no newline after it), not with `wc -l`.
These two checks pass a length with which the build writes other bytes than the base's. So also
build the world, and compare each file that the world holds whole (lines 1 to its length) with the
base, byte for byte: `cmp GHOST/PATH <(git show BASE:PATH)` in bash. A file whose lines end in CR
and LF differs, and so does one whose last line has no newline after it; a world should hold the
length of neither, but for a Python file whose ending the trace did not show (see
[lengths](#lengths)). Check the existence facts with `git ls-tree`, run in the repository's root:

* Every path in `exists` is in `git ls-tree -r -t --name-only BASE`, which lists directories too.
* Every path in `files_exist` is in `git ls-tree -r BASE` with mode `100644` or `100755`, not
  `120000` (a link).
* Every path in `dirs_exist` is in `git ls-tree -r -d --name-only BASE`.
* For each directory in `complete_dirs`, the world records every entry that `git ls-tree BASE DIR/`
  prints (`git ls-tree BASE` for the root), apart from checkout state, which a world leaves out: a
  file (mode `100644` or `100755`) in `files_exist` or with lines, a directory (`tree`) in
  `dirs_exist`. A directory with an entry of mode `120000` (a link) must not be in
  `complete_dirs`.
* No path that the world holds goes through a link of the base (an entry of mode `120000`). One
  that does shows that the trace used a link that no listing shows, and lines of other files may
  be wrong too (see [What not to record](#what-not-to-record)).

A path that the agent's environment held but git does not track, such as an install's output,
shows up as a difference too. ghostrepo's SWE-agent converter replays file views, search hits and
the agent's edits: 421 of 10,612,185 witnessed lines differ from the real line (99.996% exact;
[Findings](../README.md#findings), item 2). `tests/test_own_traces.py` checks the example's world
against `examples/quickstart/repo`.

## Several traces of one base

Traces of the same base commit can be merged into one world. Take the union of their facts, and
apply these rules:

* Drop a line that two traces give with different texts. (`python -m ghostrepo world` keeps the
  first text and counts a conflict.)
* Drop a length that two traces disagree on. (`python -m ghostrepo world` keeps the first length and
  counts nothing.)
* Keep a directory whole in the union only if no trace shows a path directly in it that its whole
  listing lacks. Every trace describes the same base, so such a conflict means a listing was
  filtered or made after a change, and it may lack other entries too: drop the directory from
  `complete_dirs`, and look for the converter's error.
* Keep a path in `known_absent` only if no trace shows the path.

## Build, grade and disclose

```bash
python -m ghostrepo build WORLD.json GHOST_DIR --verifier-from REPO_DIR
python -m ghostrepo grade GHOST_DIR --patch P.diff -- PYTEST_ARGS... > G.json
python -m ghostrepo disclose REPO_DIR WORLD.json --needs G.json -o WORLD2.json
```

* `build` writes the reconstruction. `--verifier-from` copies the tests and the test configuration
  from a checkout: files below `tests/`, `test/` or `testing/`, `test_*.py`, `*_test.py`,
  `conftest.py`, `pytest.ini`, `.pytest.ini`, `pytest.toml`, `.pytest.toml`, `tox.ini`, `setup.cfg`
  and `pyproject.toml`. The build ignores the world's lines for these files. It copies no test file
  named otherwise, such as `calc/tests.py` collected through `python_files = tests.py`: the build
  writes such a file from the world, like any other, and leaves it out if the world does not know
  it.
* `grade` applies the patch, then runs pytest with the arguments after `--` on the interpreter that
  `--python` names (by default the one running ghostrepo). The patch must be a diff against the
  base commit. `grade` applies each hunk at the line numbers of its header and does not compare
  the hunk's context or removed lines with the file, much of which it may not know: a diff of
  another version of the file grades as if it were the base's. Where you have the base, check the
  patch there first (`git apply --check P.diff`).
* `grade` prints JSON and exits with status 0 for pass, 1 for fail and 3 for abstain. An abstention
  lists what a verdict needs (`needs`, and `requests` for `disclose`), in the base's line numbers.
  A patch that the reconstruction cannot take abstains and asks for nothing (`patchfail`). A run in
  which no test passed fails, also when no test ran: every test skipped, none collected, or a test
  file missing (above). A crash of `grade` exits with status 1 too. So before taking a fail as the
  patch's, read the JSON: `passed`, `failed` and `errors` should hold the tests you meant to run.
* `disclose` is the owner's side. From the real checkout, it answers the requests with the lines
  they name and the static facts of the files those lines are in. It writes the world grown by that
  much. Then run `build` and `grade` again.

[examples/own_traces](../examples/own_traces/README.md) runs these steps on a world from
`to_world.py`. [examples/quickstart](../examples/quickstart/README.md) runs the same steps on a
world from a SWE-agent trace.
