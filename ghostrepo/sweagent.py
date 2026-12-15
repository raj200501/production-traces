"""Parse SWE-agent trajectories (nebius/SWE-agent-trajectories format) into a witnessed World.

The parser replays the agent's *view* of the repository. It keeps, for every file the agent
touched, a map from current line numbers to base line numbers that it updates on every
successful ``edit`` (and resets on ``git checkout``-style restores), so that an observation
made after the agent edited a file still yields base-state facts for the lines the agent did
not change. Anything the parser cannot track exactly (a shell command that may write a file,
an edit whose resulting line count disagrees with the arithmetic) *desyncs* that file: later
observations of it are ignored rather than guessed. Fidelity against the real base commit is
measured separately (``scripts/fidelity.py``), so every one of these choices is checked.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from dataclasses import dataclass, field
from typing import Optional

from .world import LineFact, World

FENCE = re.compile(r"^```(\S*)\s*\n|^```\s*$", re.M)
FOOTER_OPEN = re.compile(r"^\(Open file: (.*)\)\s*$", re.M)
FOOTER_CWD = re.compile(r"^\(Current directory: (.*)\)\s*$", re.M)
WIN_HEADER = re.compile(r"^\[File: (.+?) \((\d+) lines total\)\]\s*$")
NUM_LINE = re.compile(r"^(\d+):(.*)$")
ABOVE = re.compile(r"^\((\d+) more lines above\)\s*$")
SEARCH_FILE_HDR = re.compile(r'^Found \d+ matches for ".*" in (/\S.*?):\s*$')
SEARCH_FILE_LINE = re.compile(r"^Line (\d+):(.*)$")
SEARCH_DIR_HDR = re.compile(r'^Found \d+ matches for ".*" in (/\S.*?):\s*$')
SEARCH_DIR_LINE = re.compile(r"^(/\S.*?) \(\d+ matches\)\s*$")
FIND_FILE_LINE = re.compile(r"^(/\S+)\s*$")
TRACEBACK_LINE = re.compile(r'^\s*File "([^"]+)", line (\d+)(?:, in .*)?$')
GREP_N = re.compile(r"^([^:\s][^:]*):(\d+):(.*)$")
GREP_N_SINGLE = re.compile(r"^(\d+):(.*)$")
CAT_N = re.compile(r"^\s*(\d+)\t(.*)$")
DIFF_FILE = re.compile(r"^diff --git a/(\S+) b/(\S+)")
DIFF_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

HYPOTHETICAL = "This is how your edit would have looked if applied"
ORIGINAL = "This is the original code before your edit"
NO_OUTPUT = "Your command ran successfully and did not produce any output."
TIMED_OUT = "EXECUTION TIMED OUT"  # SWE-agent's notice after a command it stopped
# a word the shell expands before the program sees it: a glob, a substitution, ~, braces
SHELL_EXPANDS = re.compile(r"[*?[$`]|^~|\{[^}]*,")
# what separates two names on a line of ls's output: it prints one a line to a pipe (SWE-agent's
# output), and columns (-C, -x) at least two places apart, padded with tabs where they reach a tab
# stop and spaces after them ("a10\t a11"), so a single space alone is part of a name
LS_GAP = re.compile(r"[ \t]*\t[ \t]*| {2,}")

# shell commands that may write files; targets are resolved where the syntax allows it
WRITE_CMDS = {"rm", "mv", "cp", "touch", "tee", "truncate", "patch", "chmod", "ln", "dd", "install"}
FORMATTERS = {"black", "isort", "autopep8", "yapf", "2to3", "autoflake", "pyupgrade", "ruff"}
RESTORE_ALL = re.compile(r"\bgit\s+(stash(\s+(push|save))?\s*$|reset\s+--hard|checkout\s+(--\s+)?\.\s*$|restore\s+\.\s*$)")
RESTORE_PATHS = re.compile(r"\bgit\s+(checkout|restore)\s+(?:HEAD\s+)?(?:--\s+)?(.+)$")


def extract_action(text: str) -> Optional[str]:
    """SWE-agent's ThoughtActionParser: the action is the last top-level fenced block."""
    stack: list[re.Match] = []
    last = None
    for m in FENCE.finditer(text or ""):
        if stack and not m.group(1):
            start = stack.pop()
            if not stack:
                last = (start, m)
        elif m.group(1) is not None:
            stack.append(m)
    if last is None:
        return None
    return text[last[0].end() : last[1].start()]


@dataclass
class FileState:
    cur2base: Optional[list[Optional[int]]] = None  # None = identity (untouched since base)
    created: bool = False  # created by the agent: no base content
    desynced: bool = False  # we lost track of the mapping
    n_base: Optional[int] = None

    def to_base(self, cur_lineno: int) -> Optional[int]:
        if self.created or self.desynced:
            return None
        if self.cur2base is None:
            return cur_lineno
        if 1 <= cur_lineno <= len(self.cur2base):
            return self.cur2base[cur_lineno - 1]
        return None


@dataclass
class ParseStats:
    actions: int = 0
    edits_ok: int = 0
    edits_failed: int = 0
    edit_desyncs: int = 0
    shell_desyncs: int = 0
    restores: int = 0
    windows: int = 0
    unknown_root: bool = False
    steps_with_facts: int = 0
    first_fact_step: dict = field(default_factory=dict)  # path -> first step that witnessed it


class SweAgentParser:
    def __init__(self, root: Optional[str] = None):
        self.root = root.rstrip("/") if root else None
        self.files: dict[str, FileState] = {}
        self.world = World()
        self.stats = ParseStats()
        self.cwd: Optional[str] = root
        self.open_file: Optional[str] = None  # absolute path
        self.step = -1
        # per-step record of base lines witnessed (for counterfactual/first-miss analyses)
        self.timeline: list[tuple[int, str, int]] = []

    # ---------------------------------------------------------------- paths
    def rel(self, abspath: str) -> Optional[str]:
        """Repo-relative path, or None (and recorded as external) when outside the root."""
        if not abspath:
            return None
        p = posixpath.normpath(abspath)
        if self.root and (p == self.root or p.startswith(self.root + "/")):
            r = p[len(self.root) + 1 :] if p != self.root else ""
            return r or None
        if p.startswith("/"):
            self.world.external.add(p)
        return None

    def resolve(self, path: str) -> str:
        path = path.strip().strip("'\"")
        if path.startswith("/"):
            return posixpath.normpath(path)
        base = self.cwd or self.root or "/"
        return posixpath.normpath(posixpath.join(base, path))

    def state(self, rel: str) -> FileState:
        return self.files.setdefault(rel, FileState())

    # ---------------------------------------------------------------- facts
    def witness(self, rel: str, cur_lineno: int, text: str, source: str) -> None:
        st = self.state(rel)
        b = st.to_base(cur_lineno)
        if b is None:
            return
        text = text.rstrip("\r")
        self.world.add_line(LineFact(rel, b, text, self.step, source))
        self.timeline.append((self.step, rel, b))
        self.stats.first_fact_step.setdefault(rel, self.step)

    def witness_length(self, rel: str, n_cur: int) -> None:
        st = self.state(rel)
        if st.created or st.desynced:
            return
        if st.cur2base is None:
            self.world.add_length(rel, n_cur)
            st.n_base = n_cur

    def exists(self, abspath: str) -> None:
        r = self.rel(abspath)
        if r is not None:
            st = self.files.get(r)
            if st is None or not st.created:
                self.world.exists.add(r)

    # ---------------------------------------------------------------- observation parsers
    def parse_windows(self, obs: str) -> None:
        lines = obs.split("\n")
        i = 0
        skip_next = False
        while i < len(lines):
            ln = lines[i]
            if HYPOTHETICAL in ln:
                skip_next = True
            elif ORIGINAL in ln:
                skip_next = False
            m = WIN_HEADER.match(ln)
            if not m:
                i += 1
                continue
            abspath, total = m.group(1), int(m.group(2))
            i += 1
            if i < len(lines) and ABOVE.match(lines[i]):
                i += 1
            rows = []
            expect = None
            while i < len(lines):
                mm = NUM_LINE.match(lines[i])
                if not mm:
                    break
                n = int(mm.group(1))
                if expect is not None and n != expect:
                    break
                rows.append((n, mm.group(2)))
                expect = n + 1
                i += 1
            if skip_next:
                skip_next = False
                continue
            rel = self.rel(abspath)
            self.stats.windows += 1
            if rel is None:
                continue
            self.witness_length(rel, total)
            # a 1-line window of an empty file shows "1:" -- that is not a line of content
            if total == 1 and rows == [(1, "")]:
                pass
            for n, t in rows:
                if n <= total:
                    self.witness(rel, n, t, "window")

    def parse_search_file(self, obs: str) -> None:
        cur = None
        for ln in obs.split("\n"):
            m = SEARCH_FILE_HDR.match(ln)
            if m:
                cur = self.rel(m.group(1))
                continue
            m = SEARCH_FILE_LINE.match(ln)
            if m and cur:
                self.witness(cur, int(m.group(1)), m.group(2), "search_file")

    def parse_search_dir(self, obs: str) -> None:
        for ln in obs.split("\n"):
            m = SEARCH_DIR_LINE.match(ln)
            if m:
                self.exists(m.group(1))

    def parse_find_file(self, obs: str) -> None:
        started = False
        for ln in obs.split("\n"):
            if ln.startswith("Found ") and " matches for " in ln:
                started = True
                continue
            if ln.startswith("End of matches"):
                break
            if started:
                m = FIND_FILE_LINE.match(ln)
                if m:
                    self.exists(m.group(1))

    def parse_tracebacks(self, obs: str) -> None:
        lines = obs.split("\n")
        for i, ln in enumerate(lines):
            m = TRACEBACK_LINE.match(ln)
            if not m:
                continue
            ap = posixpath.normpath(m.group(1)) if m.group(1).startswith("/") else self.resolve(m.group(1))
            rel = self.rel(ap)
            if rel is None:
                continue
            st = self.state(rel)
            if i + 1 < len(lines) and lines[i + 1].startswith("    ") and not TRACEBACK_LINE.match(lines[i + 1]):
                b = st.to_base(int(m.group(2)))
                if b is not None:
                    self.world.add_fuzzy(rel, b, lines[i + 1].strip())
            else:
                self.exists(ap)

    def parse_diff(self, obs: str) -> None:
        """``git diff`` against HEAD (= base): '-' and ' ' lines are base lines."""
        cur_rel = None
        old_ln = None
        for ln in obs.split("\n"):
            m = DIFF_FILE.match(ln)
            if m:
                cur_rel = m.group(1)
                old_ln = None
                continue
            m = DIFF_HUNK.match(ln)
            if m and cur_rel:
                old_ln = int(m.group(1))
                continue
            if old_ln is None or cur_rel is None:
                continue
            if ln.startswith("---") or ln.startswith("+++"):
                continue
            if ln.startswith("-") or ln.startswith(" "):
                st = self.files.get(cur_rel)
                if st is None or not st.created:
                    self.world.add_line(LineFact(cur_rel, old_ln, ln[1:].rstrip("\r"), self.step, "diff"))
                    self.timeline.append((self.step, cur_rel, old_ln))
                old_ln += 1
            elif ln.startswith("+") or ln.startswith("\\"):
                continue
            else:
                old_ln = None

    # ---------------------------------------------------------------- shell commands
    def shell(self, cmd: str, obs: str) -> None:
        # restores first: they bring files back to the base state
        simple = cmd.strip()
        if RESTORE_ALL.search(simple):
            for st in self.files.values():
                if not st.created:
                    st.cur2base = None
                    st.desynced = False
            self.stats.restores += 1
            return
        m = RESTORE_PATHS.search(simple)
        if m and "-b" not in m.group(2).split():
            for tok in _split(m.group(2)):
                rel = self.rel(self.resolve(tok))
                if rel and rel in self.files and not self.files[rel].created:
                    self.files[rel].cur2base = None
                    self.files[rel].desynced = False
            self.stats.restores += 1
            return

        for part in re.split(r"\s*(?:&&|\|\||;|\|)\s*", simple):
            toks = _split(part)
            if not toks:
                continue
            prog = posixpath.basename(toks[0])
            # output redirections write files
            for j, t in enumerate(toks):
                if t in (">", ">>", "1>", "2>", "&>") and j + 1 < len(toks):
                    self._desync_path(toks[j + 1])
                elif (t.startswith(">") or t.startswith("1>")) and len(t) > 1 and t not in (">&2", ">/dev/null"):
                    self._desync_path(t.lstrip("1>").lstrip(">"))
            if prog == "sed" and any(t.startswith("-i") for t in toks[1:]):
                for t in toks[1:]:
                    if not t.startswith("-") and ("/" in t or "." in t) and not t.startswith("s/") and not t.startswith("'"):
                        self._desync_path(t)
                # sed scripts make the last args ambiguous: desync every non-flag arg
                for t in toks[2:]:
                    self._desync_path(t)
            elif prog in WRITE_CMDS:
                for t in toks[1:]:
                    if not t.startswith("-"):
                        self._desync_path(t)
            elif prog in FORMATTERS or (prog in ("python", "python3") and len(toks) > 2 and toks[1] == "-m" and toks[2] in FORMATTERS):
                self._desync_all()
            elif prog == "git" and len(toks) > 1 and toks[1] in ("apply", "am", "pull", "merge", "rebase", "cherry-pick", "commit"):
                self._desync_all()

        # read-only observations of file content
        toks = _split(simple)
        if not toks:
            return
        prog = posixpath.basename(toks[0])
        if "|" in simple or "&&" in simple or ";" in simple:
            # only grep -n inside pipelines is still parseable line-by-line
            if prog == "grep" and _grep_has_n(toks):
                self._parse_grep_n(toks, obs)
            return
        if prog == "cat":
            args = [t for t in toks[1:] if not t.startswith("-")]
            flags = [t for t in toks[1:] if t.startswith("-")]
            if len(args) == 1 and set("".join(flags).replace("-", "")) <= {"n"}:
                ap = self.resolve(args[0])
                rel = self.rel(ap)
                if rel is None or obs.startswith("cat: "):
                    return
                body = _strip_footer(obs)
                if body.strip() == NO_OUTPUT:
                    return
                rows = body.split("\n")
                if rows and rows[-1] == "":
                    rows = rows[:-1]
                if "n" in "".join(flags):
                    for r in rows:
                        mm = CAT_N.match(r)
                        if mm:
                            self.witness(rel, int(mm.group(1)), mm.group(2), "cat")
                else:
                    for k, r in enumerate(rows, 1):
                        self.witness(rel, k, r, "cat")
                    self.witness_length(rel, len(rows))
        elif prog == "head":
            n = 10
            args = []
            it = iter(range(1, len(toks)))
            for j in it:
                t = toks[j]
                if t in ("-n",) and j + 1 < len(toks):
                    n = _int(toks[j + 1], 10)
                    next(it, None)
                elif re.fullmatch(r"-n?\d+", t):
                    n = _int(t.lstrip("-n"), 10)
                elif not t.startswith("-"):
                    args.append(t)
            if len(args) == 1:
                rel = self.rel(self.resolve(args[0]))
                if rel is None or obs.startswith("head: "):
                    return
                rows = _strip_footer(obs).split("\n")
                if rows and rows[-1] == "":
                    rows = rows[:-1]
                for k, r in enumerate(rows[:n], 1):
                    self.witness(rel, k, r, "head")
        elif prog == "sed" and len(toks) >= 4 and toks[1] == "-n":
            mm = re.fullmatch(r"'?(\d+),(\d+)p'?", toks[2])
            if mm:
                a, b = int(mm.group(1)), int(mm.group(2))
                rel = self.rel(self.resolve(toks[3]))
                if rel is None:
                    return
                rows = _strip_footer(obs).split("\n")
                if rows and rows[-1] == "":
                    rows = rows[:-1]
                for k, r in enumerate(rows[: b - a + 1]):
                    self.witness(rel, a + k, r, "sed")
        elif prog == "grep" and _grep_has_n(toks):
            self._parse_grep_n(toks, obs)
        elif prog == "git" and len(toks) > 1 and toks[1] == "diff" and not any(t in ("--cached", "--staged", "--stat", "--name-only") for t in toks):
            self.parse_diff(obs)
        elif prog in ("ls", "find"):
            self._parse_listing(prog, toks, obs)

    def _parse_grep_n(self, toks: list[str], obs: str) -> None:
        args = [t for t in toks[1:] if not t.startswith("-")]
        # the first non-flag arg is the pattern unless -e was used
        if "-e" in toks:
            paths = args[1:]
        else:
            paths = args[1:]
        recursive = any(t.startswith("-") and ("r" in t or "R" in t) for t in toks[1:])
        single = len(paths) == 1 and not recursive and not any(ch in paths[0] for ch in "*?")
        body = _strip_footer(obs)
        for ln in body.split("\n"):
            if single:
                mm = GREP_N_SINGLE.match(ln)
                if mm:
                    rel = self.rel(self.resolve(paths[0]))
                    if rel:
                        self.witness(rel, int(mm.group(1)), mm.group(2), "grep_n")
                    continue
            mm = GREP_N.match(ln)
            if mm:
                rel = self.rel(self.resolve(mm.group(1)))
                if rel:
                    self.witness(rel, int(mm.group(2)), mm.group(3), "grep_n")

    def _parse_listing(self, prog: str, toks: list[str], obs: str) -> None:
        body = _strip_footer(obs)
        if prog == "find":
            # a path from its starting point on each line: several starting points need nothing more
            for ln in _whole_lines(body):
                ln = ln.strip()
                if ln and not ln.startswith("find:") and " " not in ln:
                    self.exists(self.resolve(ln))
        else:
            flags = "".join(t for t in toks[1:] if t.startswith("-"))
            args = [t for t in toks[1:] if not t.startswith("-")]
            if set(flags) & set("lnogsiZ") or len(args) > 1 or any(SHELL_EXPANDS.search(a) for a in args):
                # the long format (also -n, -o, -g) and the flags that add a column (-s, -i, -Z) print
                # more than names; several operands print one listing each, and so may a word the
                # shell expands, which names no directory itself
                return
            if body.lstrip().startswith("ls:") or body.strip() == NO_OUTPUT:
                # an error (no such path, bad option) lists nothing. An empty listing shows a
                # directory, but mostly one the agent made, not one of the base repository
                return
            d = self.resolve(args[0]) if args else (self.cwd or self.root or "/")
            echo = body.strip()
            if echo and self.resolve(echo.rstrip("/*@=|")) == d:
                # ``ls FILE`` (and ``ls -d DIR``) prints the operand itself, not entries of it, even
                # when a space in its name splits it in two. A directory whose one entry has its name
                # prints the same: the operand exists either way
                self.exists(d)
                return
            # an error message, which stderr may put anywhere in the output, lists nothing
            rows = [r for r in _whole_lines(body) if not r.startswith("ls:")]
            # -R lists every directory in a section headed by its path, which starts with the
            # operand as given and so resolves like it
            sections = [(self.resolve(h), e) for h, e in _ls_sections(rows)] if "R" in flags else [(d, rows)]
            for sd, entries in sections:
                if sd != d and not sd.startswith(d.rstrip("/") + "/"):
                    continue  # not under the operand: not a section of this listing
                for name in (t.rstrip("/*@=|") for r in entries for t in LS_GAP.split(r.strip())):
                    if name and name not in (".", ".."):
                        self.exists(posixpath.join(sd, name))

    def _desync_path(self, tok: str) -> None:
        tok = tok.strip().strip("'\"")
        if not tok or tok.startswith("-") or tok in ("/dev/null", "&1", "&2"):
            return
        rel = self.rel(self.resolve(tok))
        if rel is None:
            return
        st = self.state(rel)
        if not st.desynced:
            st.desynced = True
            self.stats.shell_desyncs += 1

    def _desync_all(self) -> None:
        for st in self.files.values():
            st.desynced = True
        self.stats.shell_desyncs += 1
        self._global_desync = True

    # ---------------------------------------------------------------- driver
    def feed(self, action: str, obs: str, step: int) -> None:
        self.step = step
        self.stats.actions += 1
        action = action.strip("\n")
        first = action.strip().split("\n", 1)[0].strip()
        head = first.split()[0] if first.split() else ""
        before_cwd = self.cwd
        before_open = self.open_file
        n_facts_before = self.world.n_facts

        if getattr(self, "_global_desync", False):
            # after an untracked global write, files first seen later are still trustworthy
            # only if they were never in our table; keep it conservative and simple.
            pass

        if head == "edit" and before_open:
            self._edit(first, action, obs, before_open)
        elif head == "create":
            self._create(first, obs)
        elif head in ("open", "goto", "scroll_down", "scroll_up"):
            self.parse_windows(obs)
        elif head == "search_file":
            self.parse_search_file(obs)
        elif head == "search_dir":
            self.parse_search_dir(obs)
        elif head == "find_file":
            self.parse_find_file(obs)
        elif head in ("submit", "exit_cost", "exit_context", "exit_format"):
            pass
        else:
            self.shell(action, obs)
        self.parse_tracebacks(obs)

        m = None
        for m in FOOTER_CWD.finditer(obs):
            pass
        if m:
            self.cwd = m.group(1).strip()
            if self.root is None:
                self.root = self.cwd
        m = None
        for m in FOOTER_OPEN.finditer(obs):
            pass
        if m:
            v = m.group(1).strip()
            self.open_file = None if v == "n/a" else v
        if self.world.n_facts > n_facts_before:
            self.stats.steps_with_facts += 1
        _ = before_cwd

    def _create(self, first: str, obs: str) -> None:
        toks = _split(first)
        if len(toks) < 2:
            return
        ap = self.resolve(toks[1])
        rel = self.rel(ap)
        if rel is None:
            return
        if obs.lstrip().startswith("Error: File") and "already exists" in obs:
            self.parse_windows(obs)
            return
        if WIN_HEADER.search(obs.split("\n", 1)[0]) or "[File:" in obs:
            st = self.state(rel)
            st.created = True
            st.cur2base = []

    def _edit(self, first: str, action: str, obs: str, open_abs: str) -> None:
        rel = self.rel(open_abs)
        failed = ("Your changes have not been applied" in obs) or ("syntax error" in obs and HYPOTHETICAL in obs)
        mm = re.match(r"edit\s+(\d+):(\d+)\s*$", first)
        if failed:
            self.stats.edits_failed += 1
            self.parse_windows(obs)  # the "original code" window is the current state
            return
        if not mm or "[File:" not in obs:
            # usage errors etc.: nothing applied, nothing witnessed
            self.stats.edits_failed += 1
            return
        if rel is None:
            return
        start, end = int(mm.group(1)), int(mm.group(2))
        body = action.split("\n", 1)[1] if "\n" in action else ""
        if body.endswith("end_of_edit"):
            body = body[: -len("end_of_edit")]
        body = body[:-1] if body.endswith("\n") else body
        k = 0 if body == "" else len(body.split("\n"))
        st = self.state(rel)
        hdr = None
        for ln in obs.split("\n"):
            h = WIN_HEADER.match(ln)
            if h and posixpath.normpath(h.group(1)) == posixpath.normpath(open_abs):
                hdr = int(h.group(2))
                break
        if st.created or st.desynced:
            self.stats.edits_ok += 1
            return
        if st.cur2base is None:
            if st.n_base is None:
                n_old = None
            else:
                n_old = st.n_base
            cur = list(range(1, n_old + 1)) if n_old is not None else None
        else:
            cur = list(st.cur2base)
        if cur is None:
            st.desynced = True
            self.stats.edit_desyncs += 1
            return
        new = cur[: max(start - 1, 0)] + [None] * k + cur[max(end, start - 1) :]
        if hdr is not None and hdr != len(new):
            st.desynced = True
            self.stats.edit_desyncs += 1
            return
        st.cur2base = new
        self.stats.edits_ok += 1
        self.parse_windows(obs)


def _split(s: str) -> list[str]:
    try:
        return shlex.split(s, posix=True)
    except ValueError:
        return s.split()


def _int(s: str, default: int) -> int:
    try:
        return int(s)
    except ValueError:
        return default


def _grep_has_n(toks: list[str]) -> bool:
    for t in toks[1:]:
        if t == "--line-number":
            return True
        if t.startswith("-") and not t.startswith("--") and "n" in t[1:]:
            return True
    return False


def _strip_footer(obs: str) -> str:
    i = obs.rfind("\n(Open file:")
    if i == -1:
        i = obs.find("(Open file:")
        if i == 0:
            return ""
    return obs[:i] if i != -1 else obs


def _whole_lines(out: str) -> list[str]:
    """The lines of a command's output that it printed whole. Output cut short (by a timeout,
    whose notice ends it, or by truncation, which leaves no final newline) may end in part of a
    name: that line is dropped."""
    i = out.find(TIMED_OUT)
    if i != -1:
        out = out[:i].rstrip("\n")
    return out.split("\n")[:-1]


def _ls_sections(rows: list[str]) -> list[tuple[str, list[str]]]:
    """``ls -R``'s output as (header, entries). GNU ls heads every directory's section, the first
    one's too, with its path and a colon, and puts a blank line between sections: a line ending in
    a colon anywhere else is an entry, and the lines of a section that does not start with a
    header belong to no directory."""
    out: list[tuple[str, list[str]]] = []
    cur: Optional[list[str]] = None
    start = True
    for r in rows:
        if not r:
            cur, start = None, True
        elif start:
            start, cur = False, ([] if r.endswith(":") else None)
            if cur is not None:
                out.append((r[:-1], cur))
        elif cur is not None:
            cur.append(r)
    return out


def parse_trajectory(traj, root: Optional[str] = None) -> SweAgentParser:
    """Replay one trajectory (list of {'role','text',...} dicts) and return the parser."""
    p = SweAgentParser(root=root)
    msgs = list(traj)
    for i, m in enumerate(msgs):
        if m.get("role") != "ai":
            continue
        act = extract_action(m.get("text") or "")
        if act is None:
            continue
        obs = ""
        if i + 1 < len(msgs) and msgs[i + 1].get("role") == "user":
            obs = msgs[i + 1].get("text") or ""
        p.feed(act, obs, i + 1)
    if p.root is None:
        p.stats.unknown_root = True
    return p
