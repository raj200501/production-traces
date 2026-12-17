"""Disclosure on demand: answer a reconstruction's signals with exactly the code they name.

A test run in a ghost repo that reaches something the reconstruction does not know logs where:
the file and line of a gap it executed, a module it imported that was never seen, a name a partial
module lacks, a data file known only in part. A grader that abstains on such a run can therefore
say what it would need to give a verdict. This module turns those records into requests and
answers them against the real repository, the way a repository owner would disclose code:

* a gap reached inside a function: that function, whole (the innermost one around the line);
* anything reached while a module is imported (a gap at module or class level, a stub module, a
  name a partial module lacks, a module the reconstruction lacks): the module's *skeleton*, every
  statement that runs at import with function bodies left out, together with the skeletons of the
  repository modules it imports at import time, transitively;
* a name defined nowhere in the reconstruction: the definitions of that name;
* a data file: the file.

Blank and comment lines that only separate statements are disclosed as blank lines, never with
their text. Every answer is a set of line numbers per file, so what was disclosed and why is
auditable.
"""

from __future__ import annotations

import ast
import os
import re
from typing import Iterable, Optional

from .footprint import layout_lines

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SEPARATOR = re.compile(r"^\s*(#.*)?$")


def _first_line(node: ast.AST) -> int:
    decos = getattr(node, "decorator_list", None) or []
    return min([d.lineno for d in decos] + [node.lineno])


def _span(node: ast.AST) -> set[int]:
    return set(range(_first_line(node), node.end_lineno + 1))


def _children(node: ast.AST) -> list[ast.stmt]:
    out: list[ast.stmt] = []
    for name in ("body", "orelse", "finalbody"):
        out.extend(getattr(node, name, None) or [])
    for h in getattr(node, "handlers", None) or []:
        out.extend(h.body)
    for c in getattr(node, "cases", None) or []:
        out.extend(c.body)
    return out


def _glue(node: ast.AST) -> set[int]:
    """Lines of a compound statement that belong to none of its child statements."""
    s = _span(node)
    for c in _children(node):
        s -= _span(c)
    return s


def _is_docstring(st: ast.stmt) -> bool:
    return isinstance(st, ast.Expr) and isinstance(getattr(st, "value", None), ast.Constant) \
        and isinstance(st.value.value, str)


def _def_header(node: ast.AST) -> set[int]:
    """A function's decorators and signature, and its docstring; not its body."""
    first = node.body[0]
    if first.lineno <= node.lineno:  # def f(): return 1
        return _span(node)
    end = first.end_lineno if _is_docstring(first) else first.lineno - 1
    return set(range(_first_line(node), end + 1))


def _type_checking(node: ast.If) -> bool:
    t = node.test
    return (isinstance(t, ast.Name) and t.id == "TYPE_CHECKING") or \
        (isinstance(t, ast.Attribute) and t.attr == "TYPE_CHECKING")


class Oracle:
    """The real repository, answering requests for code at the grain an owner discloses.

    ``files`` are the paths the owner may disclose (the repository minus the verifier, which every
    reconstruction already has whole); ``roots`` are the directories modules are imported from.
    ``entries``: the files a listing of a directory names, ``files`` unless given. Where every build
    copies the repository's other files whole (``scripts/ask_run.py``: the verifier, binary files,
    what the install wrote), naming them adds nothing; where none does (``python -m ghostrepo
    build``), a listing that left them out would be taken for whole."""

    def __init__(self, tree: str, files: Iterable[str], roots: Iterable[str] = ("", "src"),
                 entries: Optional[Iterable[str]] = None):
        self.tree = tree
        self.files = set(files)
        self.entries = self.files if entries is None else set(entries)
        self.roots = sorted({r.strip("/") for r in roots} | {""}, key=len, reverse=True)
        self._lines: dict[str, list[str]] = {}
        self._ast: dict[str, Optional[ast.Module]] = {}

    # -- the real files ------------------------------------------------------------------------
    def lines(self, path: str) -> list[str]:
        if path not in self._lines:
            try:
                with open(os.path.join(self.tree, path), encoding="utf-8", errors="replace") as fh:
                    self._lines[path] = fh.read().split("\n")
            except OSError:
                self._lines[path] = []
            if self._lines[path] and self._lines[path][-1] == "":
                self._lines[path].pop()
        return self._lines[path]

    def parse(self, path: str) -> Optional[ast.Module]:
        if path not in self._ast:
            try:
                self._ast[path] = ast.parse("\n".join(self.lines(path)) + "\n")
            except (SyntaxError, ValueError):
                self._ast[path] = None
        return self._ast[path]

    def module_file(self, modname: str) -> Optional[str]:
        rel = modname.replace(".", "/")
        for r in self.roots:
            for cand in (rel + ".py", rel + "/__init__.py"):
                p = f"{r}/{cand}" if r else cand
                if p in self.files:
                    return p
        return None

    def module_name(self, path: str) -> Optional[str]:
        for r in self.roots:
            if r and not path.startswith(r + "/"):
                continue
            rel = path[len(r) + 1:] if r else path
            if not rel.endswith(".py"):
                return None
            rel = rel[:-3]
            if rel.endswith("/__init__"):
                rel = rel[: -len("/__init__")]
            elif rel == "__init__":
                return None
            return rel.replace("/", ".")
        return None

    # -- units of disclosure -------------------------------------------------------------------
    def function_at(self, path: str, line: int) -> Optional[set[int]]:
        """The innermost function around ``line`` (with the glue of the classes around it), or
        None if the line runs at import."""
        tree = self.parse(path)
        if tree is None:
            return None
        best = None
        classes: list[ast.ClassDef] = []

        def walk(node: ast.AST, owners: list[ast.ClassDef]) -> None:
            nonlocal best, classes
            for ch in ast.iter_child_nodes(node):
                if not isinstance(ch, ast.stmt):
                    continue
                if isinstance(ch, _FUNCS) and _first_line(ch) <= line <= ch.end_lineno:
                    if ch.body[0].lineno <= line or ch.body[0].lineno == ch.lineno:
                        best, classes = ch, list(owners)  # a def line runs in the enclosing scope
                    walk(ch, owners)
                elif isinstance(ch, ast.ClassDef) and _first_line(ch) <= line <= ch.end_lineno:
                    walk(ch, owners + [ch])
                elif _first_line(ch) <= line <= ch.end_lineno:
                    walk(ch, owners)

        walk(tree, [])
        if best is None:
            return None
        out = _span(best)
        for c in classes:
            out |= _glue(c)
        return out | layout_lines("\n".join(self.lines(path)) + "\n")

    def skeleton(self, path: str) -> set[int]:
        """Every line that runs when the module is imported, without function bodies."""
        tree = self.parse(path)
        if tree is None:
            return set(range(1, len(self.lines(path)) + 1))
        out: set[int] = set()

        def visit(body: list[ast.stmt]) -> None:
            for st in body:
                if isinstance(st, _FUNCS):
                    out.update(_def_header(st))
                elif isinstance(st, ast.ClassDef):
                    out.update(_glue(st))
                    visit(st.body)
                else:
                    out.update(_span(st))

        visit(tree.body)
        return out | layout_lines("\n".join(self.lines(path)) + "\n")

    def import_closure(self, path: str) -> list[str]:
        """``path`` and the repository modules it imports at import time, transitively, with the
        ``__init__.py`` of every package on the way."""
        seen: list[str] = []
        todo = [path]
        while todo:
            p = todo.pop()
            if p in seen:
                continue
            seen.append(p)
            for m in self._import_time_imports(p):
                parts = m.split(".")
                for k in range(1, len(parts) + 1):
                    f = self.module_file(".".join(parts[:k]))
                    if f and f not in seen:
                        todo.append(f)
        return seen

    def _import_time_imports(self, path: str) -> list[str]:
        tree = self.parse(path)
        if tree is None:
            return []
        me = self.module_name(path) or ""
        pkg = me if path.endswith("__init__.py") else me.rpartition(".")[0]
        out: list[str] = []

        def visit(body: list[ast.stmt]) -> None:
            for st in body:
                if isinstance(st, _FUNCS):
                    continue
                if isinstance(st, ast.If) and _type_checking(st):
                    visit(st.orelse)
                    continue
                if isinstance(st, ast.Import):
                    out.extend(a.name for a in st.names)
                elif isinstance(st, ast.ImportFrom):
                    if st.level:
                        base = pkg.split(".") if pkg else []
                        base = base[: len(base) - (st.level - 1)] if st.level > 1 else base
                        mod = ".".join(base + ([st.module] if st.module else []))
                    else:
                        mod = st.module or ""
                    if mod:
                        out.append(mod)
                    for a in st.names:  # from pkg import submodule
                        if a.name != "*":
                            out.append(f"{mod}.{a.name}" if mod else a.name)
                visit(_children(st))

        visit(tree.body)
        return out

    def definitions(self, name: str, modname: Optional[str] = None) -> dict[str, set[int]]:
        """Where ``name`` is defined: the skeleton of every module that defines it at module or
        class level, the function that assigns it otherwise (``self.name = ...``). Looks in
        ``modname`` first, then in the whole repository."""
        order: list[str] = []
        if modname:
            f = self.module_file(modname)
            if f:
                order.append(f)
        rx = re.compile(rf"\b{re.escape(name)}\b")
        out: dict[str, set[int]] = {}
        for p in order + sorted(x for x in self.files if x.endswith(".py") and x not in order):
            if not rx.search("\n".join(self.lines(p))):
                continue
            tree = self.parse(p)
            if tree is None:
                continue
            for node in ast.walk(tree):
                hit = None
                if isinstance(node, _FUNCS) and node.name == name:
                    hit = node.body[0].lineno  # the function itself
                elif isinstance(node, ast.ClassDef) and node.name == name:
                    hit = node.lineno
                elif isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                        (a.asname or a.name.split(".")[0]) == name for a in node.names):
                    hit = node.lineno  # a re-export binds the name too
                elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for t in targets:
                        for x in ast.walk(t):
                            if (isinstance(x, ast.Name) and x.id == name) or \
                                    (isinstance(x, ast.Attribute) and x.attr == name):
                                hit = node.lineno
                if hit is None:
                    continue
                unit = self.function_at(p, hit)
                if unit is None:
                    for f in self.import_closure(p):
                        out.setdefault(f, set()).update(self.skeleton(f))
                else:
                    out.setdefault(p, set()).update(unit)
            if out and p in order:
                break  # found in the module that was asked about
        return out

    # -- requests ------------------------------------------------------------------------------
    def answer(self, requests: Iterable[tuple]) -> dict[str, set[int]]:
        """Lines to disclose per file. Requests: ("line", path, n), ("module", dotted name),
        ("module_file", path), ("name", name, module or None), ("file", path), ("init", dir)."""
        out: dict[str, set[int]] = {}

        def add(p: str, ks: Iterable[int]) -> None:
            n = len(self.lines(p))
            out.setdefault(p, set()).update(k for k in ks if 1 <= k <= n)

        def module(p: str) -> None:
            for f in self.import_closure(p):
                add(f, self.skeleton(f))
            # the packages above it run first
            name = self.module_name(p) or ""
            parts = name.split(".")
            for k in range(1, len(parts)):
                f = self.module_file(".".join(parts[:k]))
                if f:
                    for g in self.import_closure(f):
                        add(g, self.skeleton(g))

        for req in sorted(set(requests), key=str):
            kind = req[0]
            if kind == "line":
                p, n = req[1], req[2]
                if p not in self.files:
                    continue
                if not p.endswith(".py"):
                    add(p, range(1, len(self.lines(p)) + 1))
                    continue
                unit = self.function_at(p, n)
                if unit is None:
                    module(p)
                else:
                    add(p, unit)
            elif kind == "module":
                f = self.module_file(req[1])
                if f:
                    module(f)
            elif kind == "module_file":
                if req[1] in self.files and req[1].endswith(".py"):
                    module(req[1])
            elif kind == "name":
                for p, ks in self.definitions(req[1], req[2]).items():
                    add(p, ks)
            elif kind == "file":
                p = req[1]
                if p in self.files:
                    add(p, range(1, len(self.lines(p)) + 1))
            elif kind == "init":
                f = f"{req[1]}/__init__.py"
                if f in self.files:
                    module(f)
        return out

    def absent_names(self, requests: Iterable[tuple]) -> set[str]:
        """Names asked about that the repository defines nowhere (a candidate patch that uses a
        name that does not exist fails the same way in the real repository), and modules asked
        about that the repository does not have, as ``mod:NAME``."""
        out = set()
        for r in requests:
            if r[0] == "name" and not self.definitions(r[1], r[2]):
                out.add(r[1])
            elif r[0] == "module" and self.module_file(r[1]) is None:
                out.add("mod:" + r[1])
        return out

    def listings(self, requests: Iterable[tuple]) -> dict[str, list[str]]:
        """Answers to ``("dir", path)`` requests: the files directly in each directory asked about
        (``entries``, paths relative to the root; directories with no files of their own list
        empty). A directory the repository does not have is answered with nothing. The directories
        in it are ``subdirs``."""
        return {k: v[0] for k, v in self._listings(requests).items()}

    def subdirs(self, requests: Iterable[tuple]) -> dict[str, list[str]]:
        """The directories directly in each directory a ``("dir", path)`` request asks about, the
        other half of its listing (those holding one of ``entries``). What each holds is not part
        of the answer."""
        return {k: v[1] for k, v in self._listings(requests).items()}

    def _listings(self, requests: Iterable[tuple]) -> dict[str, tuple[list[str], list[str]]]:
        dirs: set[str] = set()
        for f in self.entries:
            d = os.path.dirname(f)
            while d:
                dirs.add(d)
                d = os.path.dirname(d)
        out: dict[str, tuple[list[str], list[str]]] = {}
        for r in requests:
            if r[0] != "dir":
                continue
            d = "" if r[1] in (".", "") else r[1].rstrip("/")
            if d and d not in dirs:
                continue
            out[r[1]] = (sorted(f for f in self.entries if os.path.dirname(f) == d),
                         sorted(s for s in dirs if os.path.dirname(s) == d))
        return out

    def absent_inits(self, requests: Iterable[tuple]) -> set[str]:
        """Directories asked about (``("init", dir)``) that have no ``__init__.py`` in the real
        repository either: the answer is that the file does not exist."""
        return {r[1] for r in requests if r[0] == "init" and f"{r[1]}/__init__.py" not in self.files}

    def absent_files(self, requests: Iterable[tuple]) -> set[str]:
        """Paths asked about as files (``("file", path)``) that the real checkout does not have,
        each as the topmost missing path above it: the answer is that nothing is there. A program
        that reads such a path where nothing says the repository lacks it logs a data gap (the
        hooks' ``_ghost_may_hold``), which only this answer ends."""
        out = set()
        for r in requests:
            p = os.path.normpath(r[1]) if r[0] == "file" else "."
            if p == "." or os.path.isabs(p) or p.split(os.sep)[0] == "..":
                continue
            if not os.path.lexists(os.path.join(self.tree, p)):
                while os.path.dirname(p) and not os.path.lexists(os.path.join(self.tree, os.path.dirname(p))):
                    p = os.path.dirname(p)
                out.add(p.replace(os.sep, "/"))
        return out

    def texts(self, answer: dict[str, set[int]]) -> dict[str, dict[int, str]]:
        """The disclosed lines with their text; lines that only separate statements (blank or
        comment lines outside any statement) are disclosed blank."""
        out: dict[str, dict[int, str]] = {}
        for p, ks in answer.items():
            ls = self.lines(p)
            if not p.endswith(".py"):
                out[p] = {k: ls[k - 1] for k in ks}
                continue
            inside: set[int] = set()
            tree = self.parse(p)
            if tree is not None:
                for node in ast.walk(tree):
                    if isinstance(node, ast.stmt) and not isinstance(node, (*_FUNCS, ast.ClassDef)) \
                            and not _children(node):
                        inside |= _span(node)  # a comment line inside a statement (a literal) is code
                    elif isinstance(node, (*_FUNCS, ast.ClassDef)):
                        inside |= set(range(_first_line(node), node.body[0].lineno))  # signature
            out[p] = {k: ("" if (k not in inside and _SEPARATOR.match(ls[k - 1])) else ls[k - 1])
                      for k in ks}
        return out


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def patch_hunks(patch: str) -> dict[str, list[tuple[int, int, list[str]]]]:
    """{path: [(old start, new start, body lines), ...]} of a unified diff."""
    out: dict[str, list] = {}
    path, body = None, None
    for ln in patch.split("\n"):
        if ln.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*) b/(.*)$", ln)
            path, body = (m.group(2) if m else None), None
            continue
        m = _HUNK.match(ln)
        if m and path is not None:
            body = []
            out.setdefault(path, []).append((int(m.group(1)), int(m.group(3)), body))
            continue
        if body is not None and ln[:1] in ("+", "-", " ", ""):
            body.append(ln)
    return out


def base_line(hunks: list[tuple[int, int, list[str]]], n: int) -> Optional[int]:
    """The base line that line ``n`` of the patched file is, or None for a line the patch added.
    Hunks sit at their stated base positions (ghost.apply_patch_edits applies them there)."""
    shift = 0  # base minus patched line number, past the last hunk seen
    for old, new, body in hunks:
        if n < new:
            break
        o, w = old, new
        for t in body:
            if t.startswith("+"):
                if w == n:
                    return None
                w += 1
            elif t.startswith("-"):
                o += 1
            else:
                if w == n:
                    return o
                o, w = o + 1, w + 1
        shift = o - w
    return n + shift


def map_hits(hit_lines: Iterable[str], run_root: str, recon_root: str, patch: str = "") -> list[str]:
    """Hits of a run in a patched copy of a reconstruction, with every gap, data-gap and try-exit
    location moved to the reconstruction itself, whose lines keep base line numbers.

    A run executes in a copy with the candidate patch applied, so a gap logged at line ``n`` of the
    copy can sit at another line of the base file; the patch's hunks say which. A location in a line
    only the patch has is dropped (its run simply stays without a verdict)."""
    run_root = os.path.realpath(run_root)
    hunks = patch_hunks(patch) if patch else {}
    out: list[str] = []
    for h in hit_lines:
        kind, _, what = h.strip().partition(" ")
        m = re.match(r"^(.*):(\d+)$", what) if kind in ("gap", "datagap", "tryexit") else None
        rp = os.path.realpath(m.group(1)) if m else ""
        if not m or not rp.startswith(run_root + os.sep):
            out.append(h)
            continue
        rel = os.path.relpath(rp, run_root).replace(os.sep, "/")
        n = int(m.group(2))
        k = base_line(hunks[rel], n) if rel in hunks else n
        if k is not None:
            out.append(f"{kind} {os.path.join(recon_root, rel)}:{k}")
    return out


def requests_from_run(hit_lines: Iterable[str], unresolved_names: Iterable[str], regime_dir: str) -> list[tuple]:
    """Requests for everything a run reached and the reconstruction did not know. A patch the
    reconstruction could not take ("patchfail") asks for nothing: it contradicts what is known.

    A name missing from a package whose ``__init__.py`` the reconstruction (``regime_dir``) does
    not have, a namespace stand-in (``ghost.write_unknown_inits``), asks for that file and also
    whether there is one (``("init", dir)``): where the real package has none, only that answer
    (``absent``, see ``disclose``) ends the lookups the stand-in logs."""
    root = os.path.realpath(regime_dir)
    reqs: list[tuple] = []

    def rel(p: str) -> Optional[str]:
        rp = os.path.realpath(p)
        if rp.startswith(root + os.sep):
            return os.path.relpath(rp, root)
        return None

    for ln in hit_lines:
        kind, _, what = ln.strip().partition(" ")
        if kind in ("gap", "datagap", "tryexit"):
            m = re.match(r"^(.*):(\d+)$", what)
            if m:
                p = rel(m.group(1))
                if p:
                    reqs.append(("line", p, int(m.group(2))))
            elif kind == "datagap" and what and what != "?":
                # a file read, or a path probed or listed that may be a directory (isdir("examples"),
                # a glob in it): the owner knows which, as for a pathgap
                reqs.append(("file", what.lstrip("/")))
                reqs.append(("dir", what.strip("/")))
        elif kind == "nofile" and what:
            reqs.append(("file", what.lstrip("/")))
        elif kind == "pathgap" and what:  # a file or a directory: the owner knows which
            reqs.append(("file", what.strip("/")))
            reqs.append(("dir", what.strip("/")))
        elif kind in ("stub", "stub_out") and what.endswith(".py"):
            # a stub run under a name that is not its own records its file (the hooks'
            # _ghost_stub_key), which no answer about names drops (drop_answered)
            reqs.append(("module_file", what))
        elif kind in ("stub", "stub_out", "nomodule") and what:  # (stub_out: its record was lost)
            reqs.append(("module", what))
        elif kind == "undef" and ".py" in what:
            path = what[: what.index(".py") + 3]
            reqs.append(("module_file", path))
            pkg = os.path.dirname(path)
            if (os.path.basename(path) == "__init__.py" and pkg
                    and not os.path.exists(os.path.join(root, pkg, "__init__.py"))):
                # the stand-in of a package whose __init__.py is unknown: a module_file request
                # alone is answered with nothing where the real package has none, and the next
                # round builds the same stand-in
                reqs.append(("init", pkg))
        elif kind == "nsinit" and what:
            reqs.append(("init", what.rstrip("/")))
        elif kind == "dirgap" and what:
            reqs.append(("dir", what.rstrip("/") or "."))
    for e in unresolved_names:
        parts = e.split(":")
        if parts[0] == "nomod":
            reqs.append(("module", parts[1]))
        elif parts[0] == "name":
            reqs.append(("name", parts[1], None))
        elif parts[0] == "mod":
            reqs.append(("name", parts[2], parts[1]))
        elif parts[0] in ("type", "obj") and len(parts) >= 3:
            reqs.append(("name", parts[2], None))
    return reqs


# -- one round of the protocol: what still blocks a verdict, and the owner's answer ------------

STUB_KINDS = ("stub ", "stub_out ")  # a stub module's import, logged or read from the output


def drop_answered(hit_lines: Iterable[str], unresolved_names: Iterable[str],
                  gone: Iterable[str]) -> tuple[list[str], list[str]]:
    """A run's records and unresolved names without those the owner has already answered with
    "the repository has no such thing" (``gone``: names it defines nowhere, and ``mod:NAME`` for
    modules it does not have). Such a lookup fails in the real repository too. A stub import read
    from the output (``stub_out``, its record lost) is dropped as the record would be. One recorded
    by its file (a stub run under a name that is not its own) stays: the answers are about names."""
    gone = set(gone)
    un = [e for e in unresolved_names
          if e.split(":")[-1] not in gone and ("mod:" + e.split(":")[-1]) not in gone]
    hits = [h for h in hit_lines
            if not (h.startswith(STUB_KINDS + ("nomodule ",)) and "mod:" + h.split(" ", 1)[1] in gone)]
    return hits, un


def blocks_verdict(hits: dict, hit_lines: Iterable[str]) -> bool:
    """Whether a run must abstain: it logged a main signal (``runner.SIGNAL_MAIN``), where a stub
    module's import counts by the records left after ``drop_answered``."""
    from .runner import SIGNAL_MAIN

    return (any(hits.get(k) for k in SIGNAL_MAIN if k not in ("stub", "stub_out"))
            or any(h.startswith(STUB_KINDS) for h in hit_lines))


def disclose(world: dict, oracle: Oracle, requests: Iterable[tuple], real_lines, is_verifier,
             facts_cache: Optional[dict] = None) -> dict:
    """The owner's answer to ``requests``, added to ``world`` in place.

    ``world`` holds ``lines`` ({path: {n: text}}), ``lengths``, ``exists`` and, created if missing,
    ``facts``, ``complete_dirs``, ``files_exist``, ``dirs_exist``, ``open_dirs`` (directories a
    listing named, whose entries are unknown), ``absent`` (directories with no ``__init__.py``),
    ``gone`` (see ``drop_answered``) and ``known_absent`` (paths the repository lacks: see
    ``footprint.access_facts``). ``real_lines``: {path: lines} of the files the owner may
    disclose; ``is_verifier``: paths every reconstruction already has whole. Lines a world already
    has keep their text (what a trace witnessed stays as witnessed). With its code, a Python file's
    static facts are disclosed (``ghostrepo.scope``: names and line numbers): without them a module
    whose import-time code is all disclosed still counts as partial, since a hidden line after a
    def header might be dedented, and every lookup of a name it lacks stays a signal no further
    disclosure can answer. Comments disclosed blank are recorded in ``withheld``, created if
    missing; a request that reads a Python file as text (the whole file, or a line of it that is
    withheld) discloses them.

    A listed directory is known whole (``complete_dirs``) and to be a directory (``dirs_exist``),
    so it is not open, nor is one listed before; the files in it exist (``files_exist``), the
    directories in it that are not known whole are open, and with no ``__init__.py`` in its
    listing it is ``absent``, as a directory is whose ``("init", dir)`` request the real repository
    has no file for. A file asked for that the real checkout lacks is ``known_absent``, from the
    topmost missing path above it (``Oracle.absent_files``). Returns what is new: counts of lines
    and facts, the sets of absent directories, gone names and known-absent paths, and the disclosed
    line numbers per file."""
    from .scope import scope_facts

    facts_cache = {} if facts_cache is None else facts_cache
    for key, empty in (("facts", dict), ("complete_dirs", set), ("files_exist", set), ("dirs_exist", set),
                       ("open_dirs", set), ("absent", set), ("gone", set), ("known_absent", set)):
        world.setdefault(key, empty())
    world["withheld"] = {p: set(ks) for p, ks in (world.get("withheld") or {}).items()}
    requests = list(requests)
    new_lines = new_facts = 0
    shown: dict[str, set[int]] = {}
    reveal = {r[1] for r in requests if (r[0] == "file" and r[1].endswith(".py"))
              or (r[0] == "line" and r[2] in world["withheld"].get(r[1], ()))}
    for p, ls in oracle.texts(oracle.answer(requests)).items():
        if is_verifier(p) or p not in real_lines:
            continue
        if p.endswith(".py") and p not in world["facts"]:
            if p not in facts_cache:
                facts_cache[p] = scope_facts("\n".join(real_lines[p]) + "\n")
            if facts_cache[p] is not None:
                world["facts"][p] = facts_cache[p]
                new_facts += 1
        cur = world["lines"].setdefault(p, {})
        for k, v in ls.items():
            if k not in cur:
                cur[k] = v
                new_lines += 1
                shown.setdefault(p, set()).add(k)
                if v == "" and real_lines[p][k - 1] != "":
                    world["withheld"].setdefault(p, set()).add(k)
        world["lengths"][p] = len(real_lines[p])
        world["exists"].add(p)
    for p in reveal:
        if p not in real_lines or is_verifier(p):
            continue
        for k in world["withheld"].pop(p, ()):
            world["lines"][p][k] = real_lines[p][k - 1]
            new_lines += k not in shown.get(p, ())
            shown.setdefault(p, set()).add(k)
    # a directory listing: every file in it exists (contents still unknown), and so does every
    # directory in it, whose entries are unknown unless it is known whole (an open directory: see
    # GhostRepo.from_world). The listed directory is a directory known whole: no longer open (an
    # open one is unmade, and a patch that writes in it would drop it from complete_dirs), and with
    # no __init__.py in its listing it has none (absent), which ends the lookups its namespace
    # stand-in logs (write_unknown_inits)
    listings, subdirs = oracle.listings(requests), oracle.subdirs(requests)
    no_init: set[str] = set()
    for d, fs in listings.items():
        if d not in world["complete_dirs"]:
            world["complete_dirs"].add(d)
            new_lines += 1
        world["files_exist"].update(f for f in fs if not is_verifier(f))
        dd = d.strip("/")
        if dd not in ("", "."):
            world["dirs_exist"].add(dd)  # made as a directory, also with a dot in its name
            if f"{dd}/__init__.py" not in fs and not is_verifier(f"{dd}/__init__.py"):
                no_init.add(dd)
    for d in listings:
        new_open = ({s for s in subdirs.get(d, ()) if not is_verifier(s)} - world["open_dirs"]
                    - world["complete_dirs"])
        world["open_dirs"] |= new_open
        new_lines += len(new_open)
    # an open directory known whole, listed here or before
    for d in world["open_dirs"] & world["complete_dirs"]:
        world["open_dirs"].discard(d)
        world["dirs_exist"].add(d)
    new_absent = (oracle.absent_inits(requests) | no_init) - world["absent"]
    world["absent"] |= new_absent
    new_gone = oracle.absent_names(requests) - world["gone"]
    world["gone"] |= new_gone
    new_known = oracle.absent_files(r for r in requests if not is_verifier(r[1])) - world["known_absent"]
    world["known_absent"] |= new_known
    return {"lines": new_lines, "facts": new_facts, "absent": new_absent, "gone": new_gone,
            "known_absent": new_known, "shown": {p: sorted(ks) for p, ks in sorted(shown.items())}}
