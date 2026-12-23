"""Convert the trace of a tool-calling coding agent to a ghostrepo world (docs/own-traces.md).

    python to_world.py trace.jsonl [--root /repo] -o world.json

The trace is JSON Lines, one object per tool call, in the order the tools ran (where a harness runs
one turn's calls at once, not the order they were issued in):

    {"tool": "list_dir", "path": P, "output": [NAME, ...]}
    {"tool": "read_file", "path": P, "offset": A, "limit": N, "output": TEXT}
    {"tool": "grep", "pattern": RE, "path": P, "output": TEXT}
    {"tool": "edit_file", "path": P, "old_str": OLD, "new_str": NEW, "output": TEXT}
    {"tool": "shell", "command": CMD, "output": TEXT}

The script assumes this of the tools; check each assumption for yours:

* list_dir names every entry, hidden ones too, with "/" after a directory's name and "@" after a
  link's. A link is known only from a listing that shows it, before or after the event that uses it:
  one that no listing shows is taken for a plain file or directory (check the links of your
  repositories, mode 120000 in `git ls-tree -r BASE`, against what your traces list).
* read_file prints each line it shows as its number, a tab and the line, then "(lines A-B of N)".
  N is the file's line count, in which a last line with no newline after it counts. The view does
  not show whether the last line has a newline after it.
* grep prints a PATH:LINE:TEXT line per match and nothing else, also when it searches one file (as
  grep -H does).
* edit_file replaces OLD with NEW only if OLD occurs exactly once in the file, matched exactly as
  the file has it, changes nothing else in the file (no tab, line end, trailing space, final newline
  or encoding), and then prints "Edited P". Otherwise it changes nothing and prints a message that
  starts with "Error".
* Each output is whole in the trace: no cap of the harness cut it (a cut grep line still parses).
* Paths are relative to the repository's root, or absolute below --root.

A world describes the base commit, the repository before the agent changed it. The script keeps
each file's edits, so that a line seen after an edit maps back to its number in the base, or to
none if an edit wrote it. What it cannot be sure of it leaves out:

* the rest of a file after an edit of it that it cannot follow: OLD not seen whole and once in
  lines seen one after another, OLD through the newline after the last of them (the file may end
  there with none), OLD that overlaps itself, an edit that joins the last line it replaces to the
  next, or an output that is neither "Edited P" nor an error;
* all of a file after an edit the tool made whose OLD is not in the file as the trace showed it
  whole: the lines it saw are not the file the tool edited (events logged out of the order they ran,
  or a write it did not see);
* the rest of the trace after a shell command READ_ONLY does not allow (read as the shell passes its
  words on), a tool it does not know, or an edit (one that did not fail) of a path it cannot place in
  the repository, of a path that is not the repository's (below .venv, from where a link can still
  lead into the repository), or of a path through a link: each may have written any file;
* what it would see through a link, which names a file it may know under another path, or through
  "..", which leads to the parent of the directory a link above it points to;
* a length with which the build may write other bytes than the base's: that of a file that is not
  Python (the build ends a file it holds whole with a newline, which the view does not show), and
  that of a Python file shown with a CR at the end of a line (the build writes LF);
* a file shown with a CR inside a line, where Python ends a line and the tool does not.
"""

import argparse
import json
import os
import posixpath
import re
import shlex
import sys

NUMBERED = re.compile(r" *(\d+)\t(.*)")  # read_file: a line's number, a tab, the line
NOTICE = re.compile(r"\(lines (\d+)-(\d+) of (\d+)\)")  # read_file's last line
MATCH = re.compile(r"([^:]+):(\d+):(.*)")  # grep: path, line number, the line
# Shell commands taken to write no file of the repository, with no option but QUIET_OPTIONS and no
# redirection, pipe, substitution or second command. Check this for your agent: tests that write
# into the repository break it, and so do options that write files (pytest --basetemp, --junitxml),
# given on the command line, in a file of arguments (@args.txt), in the configuration (addopts) or in
# the environment (PYTEST_ADDOPTS).
READ_ONLY = (["python", "-m", "pytest"], ["pytest"], ["git", "diff"], ["git", "status"])
QUIET_OPTIONS = {"-q", "-v", "-x", "-k", "--tb=short", "--stat", "--"}
# Not the repository's: version control, caches, virtual environments, and the metadata an install
# writes (also *.egg-info, *.dist-info). ghostrepo's build makes none of them from a name known only
# to exist (ghost.py, _CHECKOUT_STATE), but it writes most files below them that a world has lines
# of: the script records nothing at or below them
NOT_TRACKED = {".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis",
               ".tox", ".nox", ".eggs", ".coverage", ".cache", "venv", ".venv", "PKG-INFO"}


def entry(name):
    """A listed name without its mark, and what the mark says: "dir", "link" or "file"."""
    if name.endswith("/"):
        return name[:-1], "dir"
    if name.endswith("@"):
        return name[:-1], "link"
    return name, "file"


class File:
    """A file as the trace shows it: the agent's edits in order, each (start, old, new) for the
    current lines start..start+old-1 replaced by `new` lines, and the current lines seen, by
    number, where an edit's OLD is looked for."""

    def __init__(self):
        self.edits, self.seen, self.lost = [], {}, False
        self.n = None  # its current line count, as the last read showed it and the edits since moved it

    def to_base(self, n):
        """The base number of current line n, or None for a line the agent wrote."""
        for start, old, new in reversed(self.edits):
            if n >= start + new:
                n += old - new
            elif n >= start:
                return None
        return n

    def edit(self, old_str, new_str):
        """Replay an edit; False where OLD is not seen whole and once in lines seen one after another,
        or overlaps itself, or where the edit joins the last line it replaces to the next."""
        if not old_str or any(old_str[:k] == old_str[-k:] for k in range(1, len(old_str))):
            return False  # OLD overlaps itself: two occurrences can overlap, and a tool counts one
        found = []  # the first and last line of each occurrence of OLD in a run of lines seen
        for a in [k for k in sorted(self.seen) if k - 1 not in self.seen]:
            b = a
            while b + 1 in self.seen:
                b += 1
            text = "".join(self.seen[k] + "\n" for k in range(a, b + 1))
            # not through the newline after line b: at the end of a file there may be none
            i = text.find(old_str)
            while i != -1 and i + len(old_str) < len(text):
                found.append((a + text.count("\n", 0, i), a + text.count("\n", 0, i + len(old_str) - 1)))
                i = text.find(old_str, i + 1)
        if len(found) != 1:
            return False
        first, last = found[0]
        block = "".join(self.seen[k] + "\n" for k in range(first, last + 1)).replace(old_str, new_str, 1)
        if block and not block.endswith("\n"):
            return False  # the edit joined line `last` to the next line, which `block` does not hold
        # Lines first..last become the block's lines, all taken as the agent's. (Some may be unchanged,
        # but the converter saw each of them before the edit, so it loses no fact.)
        new = block[:-1].split("\n") if block else []
        shift = len(new) - (last - first + 1)
        self.seen = {**{k: t for k, t in self.seen.items() if k < first},
                     **{k + shift: t for k, t in self.seen.items() if k > last},
                     **{first + j: t for j, t in enumerate(new)}}
        self.edits.append((first, last - first + 1, len(new)))
        if self.n is not None:
            self.n += shift
        return True

    def lacks(self, old_str):
        """Whether every line of the file as it is now has been seen, and OLD is in none of them, not
        even through the newline after the last (which the file may have)."""
        if self.n is None or any(k not in self.seen for k in range(1, self.n + 1)):
            return False
        return old_str not in "".join(self.seen[k] + "\n" for k in range(1, self.n + 1))


class Replay:
    """The trace replayed, event by event: the world's facts so far, and each file's edits."""

    def __init__(self, root):
        self.root = root.rstrip("/") if root else None
        self.files, self.lines, self.lengths = {}, {}, {}
        self.exists, self.filed, self.dirs, self.complete, self.disputed = set(), set(), set(), set(), set()
        # the links listed, the files shown with a CR at the end of a line and inside one, and the files
        # whose edit contradicts the lines seen of them
        self.links, self.crlf, self.cr, self.dropped = set(), set(), set(), set()
        self.stopped = None  # (event number, what) after which nothing is recorded

    def local(self, path):
        """The path relative to the root ("." for the root), or None where it cannot be placed:
        absolute and not below --root, or through "..". normpath drops "docs/.." as text, but where docs
        is a link, the OS goes to the parent of the directory it points to."""
        if ".." in path.split("/"):
            return None
        p = posixpath.normpath(path)
        if self.root and (p == self.root or p.startswith(self.root + "/")):
            p = p[len(self.root) + 1:] or "."
        return None if p.startswith("/") else p

    def rel(self, path):
        """The path as a world names it ("" for the root), or None: not placed, or not the
        repository's."""
        p = self.local(path)
        if p is None or any(x in NOT_TRACKED or x.endswith((".egg-info", ".dist-info")) for x in p.split("/")):
            return None
        return "" if p == "." else p

    def learn_links(self, ev):
        """The links a listing shows. A link is one from the start, so every listing's are known before
        the replay: a listing after the event that went through the link shows it too. A listing
        through ".." is placed as normpath places it: a name taken for a link that is none only makes
        the replay record less."""
        d = self.rel(posixpath.normpath(ev.get("path", ""))) if ev.get("tool") == "list_dir" else None
        if d is not None and isinstance(ev.get("output"), list):
            for name in ev["output"]:
                n, kind = entry(name)
                p = self.rel(posixpath.join(d, n))
                if kind == "link" and p and posixpath.dirname(p) == d:
                    self.links.add(p)

    def via_link(self, p):
        """Whether p, or a directory above it, is a link that a listing showed."""
        parts = p.split("/")
        return any("/".join(parts[:i]) in self.links for i in range(1, len(parts) + 1))

    def see(self, path, n, text):
        """Line n of a file as it is now, as a read or a grep showed it: a line of the base too,
        unless the agent wrote it, or the trace shows that base line with two texts."""
        f = self.files.setdefault(path, File())
        if f.lost or path in self.cr:
            return
        self.exists.add(path)
        if "\r" in text[:-1]:
            self.cr.add(path)  # Python ends a line at this CR, and the tool does not: no number is sure
            return
        if text.endswith("\r"):
            self.crlf.add(path)  # a CRLF line end: the build writes LF, so the file is not held whole
        f.seen[n], b, d, text = text, f.to_base(n), self.lines.setdefault(path, {}), text.removesuffix("\r")
        if b is not None and (path, b) not in self.disputed and d.setdefault(b, text) != text:
            del d[b]
            self.disputed.add((path, b))

    def event(self, k, ev):
        tool, out = ev.get("tool"), ev.get("output", "")
        if tool == "list_dir":
            d = self.rel(ev["path"])
            if d is not None and not self.via_link(d) and isinstance(out, list):  # (not an error message)
                whole = True
                for name in out:
                    n, kind = entry(name)
                    p = self.rel(posixpath.join(d, n))  # (None for .git, ".." and "../")
                    if p and posixpath.dirname(p) == d:  # (not ".")
                        if kind == "link":
                            # a link: the build makes none, so the directory is not taken as whole
                            self.exists.add(p)
                            self.links.add(p)
                            whole = False
                        else:
                            (self.dirs if kind == "dir" else self.filed).add(p)
                # Every entry named: only from a tool that hides none and gives each entry's type. The
                # build must make each, so files go to files_exist: in exists alone, a name without an
                # extension is not made
                if whole:
                    self.complete.add(d or ".")
        elif tool == "read_file":
            p, rows = self.rel(ev["path"]), str(out).split("\n")
            m, got = NOTICE.fullmatch(rows[-1]), [NUMBERED.fullmatch(r) for r in rows[:-1]]
            # an error, or numbering it cannot be sure of, leaves the whole read out
            if (p and not self.via_link(p) and m and all(got)
                    and [int(g[1]) for g in got] == list(range(int(m[1]), int(m[2]) + 1))):
                for g in got:
                    self.see(p, int(g[1]), g[2])
                f, n = self.files.setdefault(p, File()), int(m[3])
                if not f.lost:
                    self.exists.add(p)  # also where it shows no line (an empty file, or past the end)
                    f.n = n
                # a Python file the agent has not edited is as the base has it, and so is its line count
                if p.endswith(".py") and not f.edits and not f.lost and self.lengths.setdefault(p, n) != n:
                    self.lengths[p] = None  # two counts: neither
        elif tool == "grep":
            d = self.rel(ev["path"])
            for m in filter(None, map(MATCH.fullmatch, str(out).split("\n"))):
                p = self.rel(m[1])
                # only a match at or below the path searched: over one file grep prints LINE:TEXT, and a
                # line whose text starts with digits and a colon reads as a match in a file named so
                if p and d is not None and (d == "" or p == d or p.startswith(d + "/")) and not self.via_link(p):
                    self.see(p, int(m[2]), m[3])
        elif tool == "edit_file":
            path, p = ev["path"], self.rel(ev["path"])
            if str(out).startswith("Error"):
                pass  # the tool changed nothing
            elif not p or self.via_link(p):
                # a path it cannot place, one that is not the repository's (below .venv, where a link can
                # lead back into the repository), or one through a link: the edit may have written a file
                # of the repository that the trace shows under another path
                self.stopped = (k, "edit_file: " + path)
            else:
                f = self.files.setdefault(p, File())
                if out != "Edited " + path:
                    f.lost = True  # neither the tool's success nor its failure: the file is unknown
                else:
                    # the tool found OLD in it, so it was there before the edit, and nothing before could
                    # have made it
                    self.exists.add(p)
                    if not f.lost and not f.edit(ev["old_str"], ev["new_str"]):
                        if f.lacks(ev["old_str"]):
                            self.dropped.add(p)  # what it recorded of the file is not sure either
                        f.lost = True
        elif tool == "shell":
            cmd = ev.get("command", "")
            try:
                words = shlex.split(cmd)  # the words as the shell passes them on, its quotes and escapes gone
            except ValueError:
                words = []  # a quote that does not close
            run = next((r for r in READ_ONLY if words[:len(r)] == r), None) if words else None
            # A backslash, a brace (brace expansion) or a glob at the start of a word (which expands to the
            # names there, an option among them) can make a word that the split does not show, and pytest
            # reads more options from a file named by a word that starts with "@"
            if (run is None or any(c in cmd for c in "<>|;&$`\\{}\n")
                    or any(w.startswith(("-", "@", "*", "?", "[")) and w not in QUIET_OPTIONS
                           for w in words[len(run):])):
                self.stopped = (k, "shell: " + cmd)
        else:
            self.stopped = (k, f"tool {tool}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("trace")
    ap.add_argument("--root", help="the repository's root in the agent's environment, e.g. /repo")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args(argv)
    r = Replay(a.root)
    with open(a.trace) as fh:
        events = [(k, json.loads(line)) for k, line in enumerate(fh, 1) if line.strip()]
    for k, ev in events:
        r.learn_links(ev)
    for k, ev in events:
        if not r.stopped:
            r.event(k, ev)
    gone = r.cr | r.dropped  # files left out whole
    world = {"lines": {p: {str(n): t for n, t in sorted(d.items())} for p, d in sorted(r.lines.items())
                       if d and p not in gone},
             "lengths": {p: n for p, n in sorted(r.lengths.items()) if n is not None and p not in gone | r.crlf},
             "exists": sorted(r.exists), "files_exist": sorted(r.filed), "dirs_exist": sorted(r.dirs),
             "complete_dirs": sorted(r.complete)}
    os.makedirs(os.path.dirname(os.path.abspath(a.output)), exist_ok=True)
    with open(a.output, "w") as fh:
        json.dump(world, fh, indent=1)
    notes = [f"{sum(map(len, world['lines'].values()))} lines in {len(world['lines'])} files; {len(r.complete)} "
             f"directories listed whole, naming {len(r.filed)} files and {len(r.dirs)} directories"]
    notes += [f"{p}:{n}: shown with two texts; left out" for p, n in sorted(r.disputed) if p not in gone]
    notes += [f"{p}: two line counts; the length left out" for p, n in sorted(r.lengths.items())
              if n is None and p not in gone]
    notes += [f"{p}: a CR at the end of a line; the length left out" for p in sorted(r.crlf - gone)
              if r.lengths.get(p) is not None]
    notes += [f"{p}: a CR inside a line; the file left out" for p in sorted(r.cr)]
    notes += [f"{p}: an edit's old_str is not in the file as the trace shows it whole; the file left out"
              for p in sorted(r.dropped - r.cr)]
    notes += [f"{p}: an edit it could not follow; the rest of the file left out" for p, f in r.files.items()
              if f.lost and p not in gone]
    if r.stopped:
        notes.append(f"event {r.stopped[0]} ({r.stopped[1]}) may have written any file; the rest left out")
    print("\n".join(notes), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
