"""Verifier footprint: the smallest set of source lines a repository owner must disclose so that
the statements a test run executed are present and syntactically whole.

Coverage reports the first line of each statement that ran. Disclosing only those lines leaves
broken statements and, worse, turns the code *around* them into gaps that a ghost fills with
raising stubs. So from the executed lines we disclose, per Python file:

* the full span of every executed simple statement;
* for every executed compound statement, its header and the clause headers that hold it together
  (``elif``/``else``/``except``/``finally`` lines), but not unexecuted bodies;
* decorators, and inert statements (docstrings, ``pass``, ``...``, ``global``) inside executed
  blocks, which never produce a line event but whose absence would change what a ghost runs.
"""

from __future__ import annotations

import ast
import os
import shlex
import shutil
import stat
import subprocess
from typing import Callable, Container, Iterable, Mapping, Optional

_BODIES = ("body", "orelse", "finalbody")


def _first_line(node: ast.AST) -> int:
    decos = getattr(node, "decorator_list", None) or []
    return min([d.lineno for d in decos] + [node.lineno])


def _children(node: ast.AST) -> list[ast.stmt]:
    out: list[ast.stmt] = []
    for name in _BODIES:
        out.extend(getattr(node, name, None) or [])
    for h in getattr(node, "handlers", None) or []:
        out.extend(h.body)
    for c in getattr(node, "cases", None) or []:  # match statements (3.10+)
        out.extend(c.body)
    return out


def _span(node: ast.AST) -> set[int]:
    return set(range(_first_line(node), node.end_lineno + 1))


def _inert(node: ast.stmt) -> bool:
    if isinstance(node, (ast.Pass, ast.Global, ast.Nonlocal)):
        return True
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def _is_elif(node: ast.If, src_lines: list[str]) -> bool:
    if len(node.orelse) != 1 or not isinstance(node.orelse[0], ast.If):
        return False
    ln = src_lines[node.orelse[0].lineno - 1].lstrip()
    return ln.startswith("elif")


def _keyword_line(src_lines: list[str], lo: int, hi: int, kw: str) -> Optional[int]:
    """The last line in [lo, hi] whose code starts with the clause keyword ``kw``."""
    for k in range(min(hi, len(src_lines)), max(lo, 1) - 1, -1):
        t = src_lines[k - 1].lstrip()
        if t.startswith(kw) and (len(t) == len(kw) or not (t[len(kw)].isalnum() or t[len(kw)] == "_")):
            return k
    return None


def _clause_heads(node: ast.stmt, src_lines: list[str]) -> set[int]:
    """Line numbers of the ``else``/``elif``/``except``/``finally``/``case`` keywords of a compound
    statement (not of statements nested in it)."""
    out: set[int] = set()
    body = getattr(node, "body", None) or []
    prev_end = body[-1].end_lineno if body else node.lineno
    for h in getattr(node, "handlers", None) or []:
        out.add(h.lineno)
        prev_end = h.body[-1].end_lineno if h.body else h.lineno
    for c in getattr(node, "cases", None) or []:
        out.add(c.pattern.lineno)
    orelse = getattr(node, "orelse", None) or []
    if orelse:
        first = orelse[0]
        if isinstance(node, ast.If) and isinstance(first, ast.If) and len(orelse) == 1 \
                and src_lines[first.lineno - 1].lstrip().startswith("elif"):
            out.add(first.lineno)
        else:
            k = _keyword_line(src_lines, prev_end, _first_line(first), "else")
            if k is not None:
                out.add(k)
        prev_end = orelse[-1].end_lineno
    final = getattr(node, "finalbody", None) or []
    if final:
        k = _keyword_line(src_lines, prev_end, _first_line(final[0]), "finally")
        if k is not None:
            out.add(k)
    return out


def disclosed_lines(src: str, executed: Iterable[int]) -> set[int]:
    """Line numbers to disclose for one file, given the lines coverage saw execute."""
    executed = set(executed)
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return set(executed)
    src_lines = src.split("\n")
    out: set[int] = set()

    def ran(node: ast.stmt) -> bool:
        children = _children(node)
        if not children:
            return bool(executed & _span(node))
        hdr_end = max(_first_line(node), children[0].lineno - 1) if children else node.end_lineno
        first = _first_line(node)
        return bool(executed & set(range(first, hdr_end + 1))) or any(ran(c) for c in children)

    def glue(node: ast.stmt) -> set[int]:
        """Lines of a compound statement that belong to no child statement, and the lines of its
        clause keywords even where a clause shares its line with its body (``else: x = 2``,
        ``except E: y``): without them the clause would turn into a gap on executed paths."""
        s = _span(node)
        for c in _children(node):
            s -= _span(c)
        return s | _clause_heads(node, src_lines)

    def visit_block(stmts: list[ast.stmt], block_ran: bool) -> None:
        for node in stmts:
            visit(node, block_ran)

    def visit(node: ast.stmt, block_ran: bool) -> None:
        children = _children(node)
        if not children:
            if ran(node) or (block_ran and _inert(node)):
                out.update(_span(node))
            return
        if not ran(node):
            return
        out.update(glue(node))
        # a function or class docstring and other inert statements are part of the definition
        if isinstance(node, ast.If) and _is_elif(node, src_lines):
            elif_node = node.orelse[0]
            visit_block(node.body, True)
            # keep the elif chain's headers so an untaken branch stays a branch in the ghost
            visit_elif(elif_node)
            return
        for name in _BODIES:
            visit_block(getattr(node, name, None) or [], True)
        for h in getattr(node, "handlers", None) or []:
            visit_block(h.body, True)
        for c in getattr(node, "cases", None) or []:
            visit_block(c.body, True)

    def visit_elif(node: ast.If) -> None:
        out.update(glue(node))
        visit_block(node.body, True)
        if _is_elif(node, src_lines):
            visit_elif(node.orelse[0])
        else:
            visit_block(node.orelse, True)

    visit_block(tree.body, True)
    return {k for k in out if 1 <= k <= len(src_lines)}


def layout_lines(src: str) -> set[int]:
    """Module-level lines that belong to no statement: blank lines and comments between
    top-level definitions.

    A ghost cannot tell an unwitnessed blank line after a function's last statement from an
    unwitnessed statement, so it ends the function with a raise there. A function that simply
    falls off its end then raises in the ghost. Disclosing where top-level statements end (as
    blank lines, never the comments' text) costs nothing and removes that failure, so footprint
    regimes include it. Lines inside a compound statement's span are already disclosed as glue."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return set()
    n = len(src.split("\n"))
    covered: set[int] = set()
    for node in tree.body:
        covered |= _span(node)
    return {k for k in range(1, n + 1) if k not in covered}


def no_statements(src: str) -> bool:
    """Whether a Python file has no statement at all: blank and comment lines only (a docstring is
    a statement, and runs). Such a file runs nothing when imported, so a footprint discloses one
    its run listed or probed, but did not import, as known: its lines, all of them layout lines
    (blank, the comments' text withheld), and its length. Known only to exist, it would be a module
    whose statements are unknown, its import logged (``ghost.INIT_STUB_SRC``, ``ghost.STUB_SRC``).
    Any other file the run did not import stays unknown: what it runs is not guessed."""
    if any(ln.strip() and not ln.lstrip().startswith("#") for ln in src.splitlines()):
        return False  # a line of code (most files have one: no parse)
    try:
        return not ast.parse(src).body
    except (SyntaxError, ValueError):
        return False


def function_lines(src: str, executed: Iterable[int]) -> set[int]:
    """Function-level footprint: :func:`disclosed_lines` plus the whole span of every function
    whose body ran. A candidate patch that takes another branch of a function the tests call
    then finds that branch present; functions the tests never entered stay undisclosed."""
    executed = set(executed)
    out = disclosed_lines(src, executed)
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return out
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            if executed & set(range(node.body[0].lineno, node.end_lineno + 1)):
                out |= _span(node)
    n = len(src.split("\n"))
    return {k for k in out if 1 <= k <= n}


def access_facts(records: Iterable[str], files: Iterable[str], all_paths: Iterable[str] = (),
                 present: Iterable[str] = ()) -> dict:
    """What a run learned about the repository's files besides executing them, from its open log
    (see ``runner.SITE_EXTRA``: ``path`` opened, ``D dir`` listed, ``S path`` probed with stat,
    ``U path`` used otherwise):

    * ``opened``: files it opened;
    * ``files_exist`` / ``dirs_exist``: files (from ``files``) and directories it probed (stat,
      lstat, access) or used otherwise (entered, made, changed, moved or removed one), directories
      it opened or listed, and every tracked directory above a path it opened, probed, listed or
      used otherwise (the real run found it there: a reconstruction that lacked it would fail to
      enter, change, write or list there where the real run did not);
    * ``complete_dirs``: directories it listed. Every entry of such a directory is then disclosed
      as existing (``files_exist``), so a reconstruction lists it as the real run did, and listing
      any other directory of the reconstruction is logged;
    * ``known_absent``: for each path it opened, probed, listed or used otherwise (made, removed,
      moved or entered one; os.lstat or os.access did not find one; the ``__init__.py`` of a
      directory of a namespace package it imported) that the repository lacks, the topmost path
      at or above it with nothing at or below it that is tracked or ``present``
      (data/out for data/out/x.json, where data holds other files): not below a file of those (a
      path through a file fails otherwise than a missing one), nor in a bytecode cache
      (``__pycache__``: the hooks take what is there for whole). What the run found at or below
      one, it, the patch or the test patch made there;
    * ``probed_files`` / ``used_files``: the files (from ``files``) it probed, and those it used
      otherwise (moved, linked, changed the mode or times of one, removed one): a footprint that
      disclosed only their existence would leave a stand-in whose size, mode and bytes are not the
      real ones (a regime builds those whole).

    ``files``: the repository files whose existence can be disclosed (relative paths);
    ``all_paths``: every tracked path, to tell directories apart; ``present``: what else the
    tree held when the run began (an install's outputs, files and directories)."""
    files = set(files)
    dirs_all: set[str] = set()
    for p in set(all_paths) | files:
        d = os.path.dirname(p)
        while d:
            dirs_all.add(d)
            d = os.path.dirname(d)
    opened, probed, listed, used = set(), set(), set(), set()
    for r in records:
        if r.startswith("D "):
            listed.add(os.path.normpath(r[2:] or "."))
        elif r.startswith("S "):
            probed.add(os.path.normpath(r[2:] or "."))
        elif r.startswith("U "):
            used.add(os.path.normpath(r[2:] or "."))
        elif r:
            opened.add(os.path.normpath(r))
    # what it probed, and what it used otherwise (entered, made, changed, moved or removed): a
    # regime that lacked one would fail where the real run did not
    files_exist = {p for p in probed | used if p in files}
    dirs_exist = {p for p in probed | used | opened | listed if p in dirs_all}
    for p in opened | probed | listed | used:
        if os.path.isabs(p) or p == ".." or p.startswith("../"):
            continue  # outside the repository (and dirname('/') is '/')
        d = os.path.dirname(p)
        while d:
            if d in dirs_all:
                dirs_exist.add(d)
            d = os.path.dirname(d)
    complete: set[str] = set()
    for d in listed:
        key = "" if d == "." else d
        if key and key not in dirs_all:
            continue
        complete.add(d)
        files_exist |= {p for p in files if os.path.dirname(p) == key}
        dirs_exist |= {s for s in dirs_all if os.path.dirname(s) == key}
    have = set(all_paths) | files | {os.path.normpath(p) for p in present}
    above = set(dirs_all)
    for p in have:
        d = os.path.dirname(p)
        while d and d not in above:
            above.add(d)
            d = os.path.dirname(d)
    lacked = set()
    for p in opened | probed | listed | used:
        if (p in (".", "") or os.path.isabs(p) or p == ".." or p.startswith("../") or p in have or p in above
                or "__pycache__" in p.split("/")):
            continue
        d = os.path.dirname(p)
        while d and not (d in have and d not in above):
            d = os.path.dirname(d)
        if d:
            continue  # below a file: a path through one fails otherwise than a missing one
        # the topmost path at or above it with nothing tracked or present at or below it: the
        # repository lacks that one too (data/out for data/out/x.json, where data holds other files)
        while os.path.dirname(p) and os.path.dirname(p) not in have and os.path.dirname(p) not in above:
            p = os.path.dirname(p)
        lacked.add(p)
    known_absent = set()
    for p in lacked:
        d = os.path.dirname(p)
        while d and d not in lacked:
            d = os.path.dirname(d)
        if not d:
            known_absent.add(p)
    return {"opened": opened, "files_exist": files_exist, "dirs_exist": dirs_exist,
            "complete_dirs": complete, "known_absent": known_absent,
            "probed_files": {p for p in probed if p in files}, "used_files": {p for p in used if p in files}}


class AtimeReads:
    """The files of a tree that a run reads, and the directories it lists, whatever reads or lists
    them. The open log's hooks see what Python opens and lists; a library that opens files from C
    (GDAL, HDF5, sqlite) and another program the tests start (a shell, ``cat``, ``ls``, a Python
    without the hooks) read and list with nothing logged, and a footprint that does not disclose
    what they read leaves the reconstruction without it, where the same read fails with nothing
    logged either. Every read, wherever it comes from (a mapping of the file too), sets the file's
    access time where the mount keeps them, and every listing the directory's: under relatime
    (Linux's default), where the access time is not later than the modification time, as 0 is. A
    name looked up in a directory (a file opened or probed there, the directory entered) leaves
    the directory's access time as it was.

    Made before the run, it sets the access time of every regular file and directory below
    ``tree`` (not below a directory named in ``skip``) to 0, keeping its modification time.
    ``read()``, after the run, is every such file whose access time is no longer the one set or
    whose change time moved since (a reader that sets the access time back after reading, as
    ``tar --atime-preserve`` does, changes it, as a write does), or that is no longer the file it
    was set on (removed or replaced: whether the run read it first cannot be told), and every link
    in the tree to one of those (which name the run read it by cannot be told). ``listed()`` is
    every such directory whose access time is no longer the one set, or that is no longer the
    directory it was set on (a name made in a directory moves its change time and lists nothing).
    The access times of the others are set back. ``log`` writes both beside the open log, as
    records of files opened and directories listed (``TaskEnv.open_records`` merges them).

    What reads or lists the tree during the run, the run or not (another footprint of it: its copy
    of every file, its setting), counts. ``ghostrepo footprint`` takes turns on a lock of the
    checkout (``lock_dir``).

    ``ok`` is False where a read or a listing may not show: a file or directory whose access time
    could not be set (a read-only mount, another user's file), or a filesystem where a probe, a read
    of one of its files or a listing of one of its directories before the run, left the access
    time as it was (a noatime or nodiratime mount). What C code or another program read or listed
    of those is then unknown."""

    def __init__(self, tree: str, skip: Container[str] = ()):
        self.tree = tree
        self.ok = True
        self._set: dict[str, tuple] = {}  # a file or directory: (device, inode, access time set)
        # by (device, inode): [the access time before, the change time the last setting gave it]
        # (the names of a file are set one after another: each setting moves the change time)
        self._inode: dict[tuple, list] = {}
        self._dirs: set[str] = set()
        self._links: dict[str, list[str]] = {}  # a file: the links in the tree to it
        self._found: Optional[tuple] = None
        root = os.path.realpath(tree)
        probes: dict[int, list] = {}  # by filesystem: (a file, empty, its path) of its files and directories

        def unlisted(ex: OSError) -> None:  # a directory the walk cannot list: nothing below it is set
            self.ok = False

        for dp, dns, fns in os.walk(tree, onerror=unlisted):
            dns[:] = [x for x in dns if x not in skip]
            rd = os.path.normpath(os.path.relpath(dp, tree))
            # (os.walk has listed it, and lists it no more: a listing after this is the run's;
            # "." for the tree itself, through a link to it too)
            try:
                st = os.lstat(os.path.join(tree, rd))
            except OSError:
                st = None
            if st is not None and stat.S_ISDIR(st.st_mode):
                if not self._unread(rd, st):
                    self.ok = False
                else:
                    self._dirs.add(rd)
                    probes.setdefault(st.st_dev, []).append((False, False, rd))
            for fn in fns:
                rel = os.path.normpath(os.path.join(rd, fn))
                try:
                    st = os.lstat(os.path.join(tree, rel))
                except OSError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    self._links.setdefault(os.path.relpath(os.path.realpath(os.path.join(tree, rel)), root),
                                           []).append(rel)
                elif not stat.S_ISREG(st.st_mode):
                    continue
                elif not self._unread(rel, st):
                    self.ok = False
                else:
                    probes.setdefault(st.st_dev, []).append((True, st.st_size == 0, rel))
        for found in probes.values():
            # a directory, and a file (one with bytes first: one that can be read)
            for kind in (False, True):
                for _, _, rel in sorted(x for x in found if x[0] is kind):
                    shown = self._shows_read(rel)
                    if shown is not None:
                        self.ok = self.ok and shown
                        break

    def _unread(self, rel: str, st: os.stat_result) -> bool:
        """Set the access time of ``rel`` (``st``: its status) to 0, keeping its modification time."""
        full = os.path.join(self.tree, rel)
        try:
            os.utime(full, ns=(0, st.st_mtime_ns), follow_symlinks=False)
            now = os.lstat(full)
        except OSError:
            return False
        # (what the filesystem keeps of 0, which may be another time, is what a read changes)
        self._set[rel] = (now.st_dev, now.st_ino, now.st_atime_ns)
        self._inode.setdefault((now.st_dev, now.st_ino), [st.st_atime_ns, 0])[1] = now.st_ctime_ns
        return True

    def _shows_read(self, rel: str) -> Optional[bool]:
        """Whether a read of the file ``rel``, or a listing of the directory, changes its access
        time (None: it cannot be read or listed). Its access time is set again after: the probe's
        read is not the run's."""
        full = os.path.join(self.tree, rel)
        try:
            if rel in self._dirs:
                os.listdir(full)
            else:
                fd = os.open(full, os.O_RDONLY)
                try:
                    os.read(fd, 1)
                finally:
                    os.close(fd)
            st = os.lstat(full)
        except OSError:
            return None
        return st.st_atime_ns != self._set[rel][2] and self._unread(rel, st)

    def _check(self) -> tuple:
        """(the files read, the directories listed), once: the others' access times are set back."""
        if self._found is None:
            read, listed, unread = set(), set(), {}
            for rel, (dev, ino, atime) in self._set.items():
                full = os.path.join(self.tree, rel)
                is_dir = rel in self._dirs
                try:
                    st = os.lstat(full)
                except OSError:
                    st = None  # removed, or moved away
                if (st is None or (st.st_dev, st.st_ino) != (dev, ino)
                        or not (stat.S_ISDIR if is_dir else stat.S_ISREG)(st.st_mode) or st.st_atime_ns != atime
                        or not is_dir and st.st_ctime_ns != self._inode[dev, ino][1]):
                    (listed if is_dir else read).add(rel)
                else:
                    unread[dev, ino] = (full, st.st_mtime_ns)
            # (set back once all are seen: setting one name of a file moves the change time of all)
            for (dev, ino), (full, mtime) in unread.items():
                try:
                    os.utime(full, ns=(self._inode[dev, ino][0], mtime), follow_symlinks=False)
                except OSError:
                    pass
            for rel in list(read):
                read.update(self._links.get(rel, ()))
            self._found = (sorted(read), sorted(listed))
        return self._found

    def read(self) -> list[str]:
        """The files read since (relative to the tree)."""
        return self._check()[0]

    def listed(self) -> list[str]:
        """The directories listed since (relative to the tree: "." for the tree itself)."""
        return self._check()[1]

    def log(self, open_log: str) -> None:
        """``read()`` and ``listed()`` as records beside ``open_log`` (``open_log.reads``), where
        its reader merges them: a file's path, a directory's as ``D path`` (as the hooks write a
        listing: ``D `` for the tree itself); a name with a line break cannot be one (it would read
        as two records)."""
        read, listed = self._check()
        with open(open_log + ".reads", "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.writelines(p + "\n" for p in read if "\n" not in p)
            fh.writelines("D " + ("" if d == "." else d) + "\n" for d in listed if "\n" not in d)


def lock_dir(path: str, waiting: Callable[[], object] = lambda: None) -> Optional[int]:
    """A descriptor of the directory ``path`` holding its lock (flock), once no other holds it
    (``waiting()`` first, if another does; closing the descriptor lets go); None where it cannot
    be taken (no flock here, a filesystem without it)."""
    try:
        import fcntl
        fd = os.open(path, os.O_RDONLY)
    except (ImportError, OSError):
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            waiting()
            fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError:
        os.close(fd)
        return None
    return fd


def settle_git(repo: str, env: Mapping[str, str]) -> None:
    """Before ``AtimeReads`` in a git checkout ``repo``: git looks at its work tree now (``git
    status``, run with ``env``, which writes what it finds into git's index). A git that the run
    starts there (versioneer's ``git describe --dirty`` at import) would otherwise first read again
    the files that git has to compare, and those reads would be taken for the tests': a file
    changed since git last looked, and every file changed in the second git last looked (racily
    clean, as right after a clone or a checkout)."""
    git = shutil.which("git", path=env.get("PATH", os.defpath))
    if git:
        try:
            subprocess.run([git, "status", "--porcelain", "--untracked-files=no"], cwd=repo,
                           env=dict(env, GIT_OPTIONAL_LOCKS="1"), capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError):
            pass


def git_env(env: Mapping[str, str], bin_dir: str) -> dict:
    """What to set in the environment ``env`` of a run under ``AtimeReads`` in a git checkout.
    Setting an access time moves the file's change time, which git compares (core.trustctime, true
    by default): the first git the tests start there that looks at the work tree (versioneer's
    ``git describe --dirty`` at import, setuptools_scm's, ``git status``) would read every tracked
    file again, and those reads would be taken for the tests'. Git is told to leave change times
    alone: in GIT_CONFIG_PARAMETERS (after what the owner's has), and for a git started with the
    GIT_ variables dropped (setuptools_scm drops them), by a ``git`` made in ``bin_dir``, put first
    on PATH, that runs the one PATH has with ``-c``. A git started by its path with those variables
    dropped, a git library (libgit2), and a git outside the run (an editor's) still read them."""
    out = {"GIT_CONFIG_PARAMETERS": " ".join(x for x in (env.get("GIT_CONFIG_PARAMETERS", ""),
                                                          "'core.trustctime=false'") if x)}
    path = env.get("PATH", os.defpath)
    git = shutil.which("git", path=path)
    if git:
        shim = os.path.join(bin_dir, "git")
        try:
            os.makedirs(bin_dir, exist_ok=True)
            with open(shim, "w") as fh:
                fh.write('#!/bin/sh\nexec %s -c core.trustctime=false "$@"\n' % shlex.quote(os.path.abspath(git)))
            os.chmod(shim, 0o755)
        except OSError:
            return out
        out["PATH"] = bin_dir + os.pathsep + path
    return out
