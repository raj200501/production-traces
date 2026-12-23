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
* a data file: the file;
* a gap at a line the reconstruction kept, which the copy a candidate patch made gave up: the
  file (``map_hits``);
* a directory, or a module the repository has as directories with no module file (a namespace
  package's portions, every one a run's import roots give in their order): the names of their
  entries, and which of them are directories;
* before a round's runs, every path the world knows exist that a run can import and the build
  lacks (``unbuilt_known``: one the builder makes nothing of, as a module a listing named below a
  package named ``venv``, or a name without an extension, whose failed import the hooks log only
  for some imports or not at all): a directory's listing, a Python file's skeleton, that another
  file exists, or that the path is missing (``ask_unbuilt``, by which ``scripts/ask_run.py`` also
  withholds every verdict of a round whose build still lacks one);
* a module a run's ``from M import N`` or ``M.N`` did not find as a name (``submodules_missing``:
  the package M has no module N in the run's tree): the module, or that the repository lacks it;
* a file the repository lacks: that it does not exist; and, asked for in a round after one that
  disclosed nothing a run could act on, the names in the directory above it too, so that a run that
  makes up a new name each time finds the next one known absent (``disclose``).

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


def locate_module(tree: str, roots: Iterable[str], modname: str) -> tuple[Optional[str], list[str]]:
    """Where a run imports ``modname`` from in ``tree``, as Python's path finder looks for it with
    the import roots on ``sys.path`` in order (``roots``, relative to ``tree``; ``""`` is its root):
    each part of the name in each directory searched, a package (``part/__init__.py``) before a
    module file (``part.py``) before a directory without either (a namespace package's portion).
    The first package or module file found gives ``(that file, [])``, whatever portions came before
    it; else every portion found is searched for the next part, and for the last part they are the
    answer, ``(None, portions)``. ``(None, [])``: no module by that name. Paths are relative to
    ``tree``."""
    search = list(roots)
    parts = modname.split(".")
    for i, part in enumerate(parts):
        found, portions = None, []
        for base in search:
            p = f"{base}/{part}" if base else part
            full = os.path.join(tree, p)
            if os.path.isfile(os.path.join(full, "__init__.py")):
                found = p + "/__init__.py"
            elif os.path.isfile(full + ".py"):
                found = p + ".py"
            elif os.path.isdir(full):
                portions.append(p)
                continue
            else:
                continue
            break
        if i == len(parts) - 1:
            return found, ([] if found else portions)
        if found:
            if not found.endswith("/__init__.py"):
                return None, []  # a module, not a package: nothing below it
            search = [found[: -len("/__init__.py")]]
        elif portions:
            search = portions
        else:
            return None, []
    return None, []


class Oracle:
    """The real repository, answering requests for code at the grain an owner discloses.

    ``files`` are the paths the owner may disclose (the repository minus the verifier, which every
    reconstruction already has whole); ``roots`` are the directories modules are imported from, in
    the order of a run's ``PYTHONPATH`` (``runner.TaskEnv``: the checkout's root, ``src``, then the
    environment's import roots), which is the order in which a module is looked for
    (``module_file``, ``module_dirs``); the root comes first whether given or not.
    ``entries``: the files a listing of a directory names, ``files`` unless given. Where every build
    copies the repository's other files whole (``scripts/ask_run.py``: the verifier, binary files,
    what the install wrote), naming them adds nothing; where none does (``python -m ghostrepo
    build``), a listing that left them out would be taken for whole. ``copied``: paths of the
    checkout that every build copies as they are, links as links and directories with what is in
    them (``scripts/ask_run.py``: what the install wrote, ``dyn_run.install_outputs``' files and
    directories); none unless given (``holds_unlisted``)."""

    def __init__(self, tree: str, files: Iterable[str], roots: Iterable[str] = ("", "src"),
                 entries: Optional[Iterable[str]] = None, copied: Iterable[str] = ()):
        self.tree = tree
        self.files = set(files)
        self.entries = self.files if entries is None else set(entries)
        self.copied = {os.path.normpath(p).replace(os.sep, "/") for p in copied}
        # where Python looks for a module, in order (a run's PYTHONPATH: the root, src, the import
        # roots); a file's module name is taken from the deepest root above it (module_name)
        self.roots = list(dict.fromkeys(["", *(r.strip("/") for r in roots)]))
        self._deepest_first = sorted(self.roots, key=len, reverse=True)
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

    def _locate(self, modname: str) -> tuple[Optional[str], list[str]]:
        """Where a run imports ``modname`` from in the real checkout (``locate_module`` with the
        import roots, ``roots``)."""
        return locate_module(self.tree, self.roots, modname)

    def module_file(self, modname: str) -> Optional[str]:
        """The file a run imports as ``modname`` in the real checkout (``_locate``), if the owner
        may disclose it (one of ``files``)."""
        f = self._locate(modname)[0]
        return f if f in self.files else None

    def module_dirs(self, modname: str) -> list[str]:
        """The directories of the real checkout that a run imports as ``modname`` where no module
        file shadows them (``_locate``): every portion of a namespace package, in the order Python
        finds them, which it imports whatever they hold. Empty if there is none."""
        return self._locate(modname)[1]

    def module_dir(self, modname: str) -> Optional[str]:
        """The first of ``module_dirs``, None if there is none."""
        return next(iter(self.module_dirs(modname)), None)

    def module_name(self, path: str) -> Optional[str]:
        for r in self._deepest_first:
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
        about that the repository does not have, as ``mod:NAME``: neither a module file nor a
        directory that imports as a namespace package (``_locate``; a module file the owner may not
        disclose, as the verifier's, is one too). An import of a namespace package succeeds in the
        real repository, so one the reconstruction lacks is no module the repository lacks: the run
        that asked stays without a verdict, and ``disclose`` answers it with the listing of every
        portion (``module_dirs``)."""
        out = set()
        for r in requests:
            if r[0] == "name" and not self.definitions(r[1], r[2]):
                out.add(r[1])
            elif r[0] == "module" and self._locate(r[1]) == (None, []):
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

    def holds_unlisted(self, d: str) -> bool:
        """Whether directory ``d`` of the real checkout holds what a listing of it may not name and
        a build may not make, so that with ``d`` known whole a probe or a listing of it could find
        it missing with nothing logged (``disclose`` then gives the listing's names without taking
        ``d`` for whole). It does if a part of ``d``'s own path is one ``GhostRepo.from_world``
        makes nothing below: a name it takes for the checkout's own state (``ghost._checkout_state``,
        as ``pkg/venv`` or ``pkg/.eggs``), whose files a listing names are not made, or a name it
        takes for a file (``ghost.through_file``: one ending in ``.py``, as a directory ``conf.py``).
        Known whole, such a directory would be built empty. It does too if it holds, other than
        what every build copies as it is (``copied``):

        * a link to a directory, or a directory with no file below it (only such links, or
          nothing): neither is one of ``entries`` nor holds one, and ``scripts/dyn_run.py``'s
          write_regime copies no link to a directory but in the control;
        * a name the builder takes for the checkout's own state (``ghost._checkout_state``: version
          control, caches, virtual environments, ``PKG-INFO``, bytecode, package metadata), which
          ``GhostRepo.from_world`` makes for no listing, and some of which ``ghostrepo disclose``'s
          walk skips (``.git``, ``.venv``, ``venv``). That holds for ``__pycache__`` and package
          metadata (``*.egg-info``, ``*.dist-info``) too: the hooks log no probe at or below them,
          but a listing of the directory that holds them, known whole, would lack them with nothing
          logged (bytecode an install wrote, a vendored package's metadata that git tracks). Not
          what the install wrote where every build copies it (``copied``: a project's
          ``*.egg-info``): the build makes that as the checkout has it."""
        from .ghost import _checkout_state, through_file

        rel = "" if d in (".", "") else os.path.normpath(d.strip("/")).replace(os.sep, "/")
        if rel and (_checkout_state(rel) or through_file(rel + "/_")):
            return True
        full = os.path.join(self.tree, rel)
        try:
            names = os.listdir(full)
        except OSError:
            return False
        for x in names:
            if (f"{rel}/{x}" if rel else x) in self.copied:
                continue
            if _checkout_state(x):
                return True
            p = os.path.join(full, x)
            # (os.walk does not enter a link to a directory: it lists it with the directories)
            if os.path.isdir(p) and (os.path.islink(p) or not any(fns for _, _, fns in os.walk(p))):
                return True
        return False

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


def map_hits(hit_lines: Iterable[str], run_root: str, recon_root: str, patch: str = "",
             gave_up: Optional[set] = None) -> list[str]:
    """Hits of a run in a patched copy of a reconstruction, with every gap, data-gap and try-exit
    location moved to the reconstruction itself, whose lines keep base line numbers.

    A run executes in a copy with the candidate patch applied, so a gap logged at line ``n`` of the
    copy can sit at another line of the base file; the patch's hunks say which. A location in a line
    only the patch has is dropped (its run simply stays without a verdict).

    A location at a line the reconstruction kept but the copy did not is moved to the whole file:
    the copy's rebuild gave it up (``ghost.apply_patch_edits`` rebuilds a file known in part with
    the patch's lines, and where they do not compile with what is known, a line the patch added
    outside any def, the rebuild gives up known lines until they do). The function around the line
    is known already, so asking for it again would give nothing new, and the next round would
    build the same copy; with the whole file, the patch edits it as text, as git apply does
    (``requests_from_run`` asks for it). Each such file (relative to the reconstruction) is added
    to ``gave_up``, if given, so that what was asked for whole on this ground can be told apart."""
    run_root = os.path.realpath(run_root)
    hunks = patch_hunks(patch) if patch else {}
    have, kept = _kept_lines(recon_root), _kept_lines(run_root)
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
        if k is not None and k in have.get(rel, ()) and n not in kept.get(rel, (n,)):
            out.append(f"{kind} {os.path.join(recon_root, rel)}")
            if gave_up is not None:
                gave_up.add(rel)
        elif k is not None:
            out.append(f"{kind} {os.path.join(recon_root, rel)}:{k}")
    return out


def _kept_lines(root: str) -> dict[str, set[int]]:
    """The lines of each file known in part that the reconstruction in ``root`` kept
    (``ghost.KNOWN_SIDECAR``), but the comments it has blank (withheld)."""
    import json

    from .ghost import KNOWN_SIDECAR

    try:
        with open(os.path.join(root, KNOWN_SIDECAR)) as fh:
            known = json.load(fh)
    except (OSError, ValueError):
        return {}
    return {p: set(e["kept"]) - set(e.get("withheld") or ()) for p, e in known.items()
            if isinstance(e, dict) and isinstance(e.get("kept"), list)} if isinstance(known, dict) else {}


def requests_from_run(hit_lines: Iterable[str], unresolved_names: Iterable[str], regime_dir: str) -> list[tuple]:
    """Requests for everything a run reached and the reconstruction did not know. A patch the
    reconstruction could not take ("patchfail") asks for nothing: it contradicts what is known.

    A name missing from a package whose ``__init__.py`` the reconstruction (``regime_dir``) does
    not have, a namespace stand-in (``ghost.write_unknown_inits``), asks for that file and also
    whether there is one (``("init", dir)``): where the real package has none, only that answer
    (``absent``, see ``disclose``) ends the lookups the stand-in logs. A location ``map_hits`` moved
    to a whole file asks for that file."""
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
            elif os.path.isabs(what) and rel(what):
                reqs.append(("file", rel(what)))  # a line the patched copy gave up (map_hits)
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
                  gone: Iterable[str], known_absent: Iterable[str] = ()) -> tuple[list[str], list[str]]:
    """A run's records and unresolved names without those the owner has already answered with "the
    repository has no such thing" (``gone``: names it defines nowhere, and ``mod:NAME`` for modules
    it does not have). Such a lookup fails in the real repository too. Each is matched by its kind:
    a missing module (``nomod:M``) by ``mod:M`` alone, a missing name (``name:N``, ``mod:M:N``,
    ``type:T:N``, ``obj:T:N``) by the name N alone; a module said to be gone answers no name, and a
    name no module (before the check of the third review's fixes, a module named N that was gone
    answered every ``mod:M:N``, and a name N that was gone a module named N). A stub import read
    from the output (``stub_out``, its record lost) is dropped as the record would be. One recorded
    by its file (a stub run under a name that is not its own) stays: the answers are about names.

    So is a probe of a path at or below one the owner said the repository lacks (``known_absent``),
    which the hooks log at the any tier (``nofile``) and which would ask the same again
    (``requests_from_run``): a run whose other records name nothing to ask for then asks nothing.
    A record of the main tier stays whatever its path: it blocks the run's verdict."""
    gone = set(gone)
    absent = {os.path.normpath(p).replace(os.sep, "/") for p in known_absent}

    def answered(path: str) -> bool:
        p = os.path.normpath(path.lstrip("/")).replace(os.sep, "/")
        while p and p != ".":
            if p in absent:
                return True
            p = os.path.dirname(p)
        return False

    def gone_already(e: str) -> bool:
        parts = e.split(":")
        if parts[0] == "nomod":
            return "mod:" + parts[1] in gone
        return parts[-1] in gone

    un = [e for e in unresolved_names if not gone_already(e)]
    hits = [h for h in hit_lines
            if not (h.startswith(STUB_KINDS + ("nomodule ",)) and "mod:" + h.split(" ", 1)[1] in gone)
            and not (absent and h.startswith("nofile ") and answered(h.split(" ", 1)[1]))]
    return hits, un


# runner.TaskEnv._run_tests keeps a run's first 5,000 distinct records (``hit_lines``) and counts
# every record (``hits``): a record past them is counted and not kept
RUNNER_KEPT = 5000
# runner.missing_names reads at most 50 missing names from a run's output (its ``cap``), by kind in
# order (names, then names a module lacks, then names a class lacks, then missing modules), and
# stops reading once it holds 50: a run's ``missing_names`` of 50 may lack a missing module
NAMES_KEPT = 50


def names_capped(names: Iterable[str]) -> bool:
    """Whether a run's missing names (``runner.missing_names``, the runner's ``missing_names``) may
    be cut short: it reads them by kind and stops once it holds ``NAMES_KEPT`` (50), so a list of 50
    may lack a missing module of the repository (``nomod:``) that the output reports after 50 names
    of the earlier kinds (``NameError``s, say), whose run the hooks may not otherwise mark (a
    module below another import root, or a failed import caught by the test). Below 50 the list is
    whole. ``scripts/ask_run.py`` gives no verdict on a run whose list is capped, since it has only
    the list (the runner keeps the last 3,000 characters of the output); ``python -m ghostrepo
    grade``, which has the whole output, reads every name."""
    return len(list(names)) >= NAMES_KEPT


def submodules_missing(names: Iterable[str], run_root: str, recon_root: Optional[str],
                       roots: Iterable[str]) -> list[str]:
    """``nomod:M.N`` for each ``mod:M:N`` of a run's missing names (``runner.missing_names``: an
    ``ImportError`` "cannot import name 'N' from 'M'", or an ``AttributeError`` "module 'M' has no
    attribute 'N'") where M is a package of the run's tree (``run_root``, found as the run's path
    orders its import roots, ``roots``: ``locate_module``) and neither that tree nor the
    reconstruction it was copied from (``recon_root``, if given: a module there that the copy lacks
    is one the candidate's patch removed, which the real run lacks too) has a module M.N.

    ``from M import N`` of a submodule the reconstruction lacks fails so where the real repository
    may have the module, and nothing else may mark it: the hooks log the failed import
    (``nomodule``, any tier) only for a package directly in the root or ``src/``;
    ``runner.unresolved`` takes a definition of a name N anywhere in the tree for an answer; and
    the owner, asked for the name, finds no definition of it and says it is gone
    (``Oracle.absent_names``), which ``drop_answered`` then takes for an answer. As ``nomod:M.N``
    it is a missing module of the repository: the run gets no verdict (``undef_out``) and asks for
    the module (``requests_from_run``), which the owner discloses or says is gone (``mod:M.N``).
    A name N that is no module (one the candidate's patch deleted) costs one request more."""
    roots = list(dict.fromkeys(["", *(r.strip("/") for r in roots)]))
    out: list[str] = []
    for e in names:
        parts = e.split(":")
        if parts[0] != "mod" or len(parts) != 3:
            continue
        f, portions = locate_module(run_root, roots, parts[1])
        if not ((f or "").endswith("/__init__.py") or (f is None and portions)):
            continue  # no package of the tree: N is no module of it
        sub = f"{parts[1]}.{parts[2]}"
        if locate_module(run_root, roots, sub) != (None, []):
            continue
        if recon_root and locate_module(recon_root, roots, sub) != (None, []):
            continue
        if "nomod:" + sub not in out:
            out.append("nomod:" + sub)
    return out


def blocks_verdict(hits: dict, hit_lines: Iterable[str], kept: Optional[Iterable[str]] = None) -> bool:
    """Whether a run must abstain: it logged a main signal (``runner.SIGNAL_MAIN``), where a stub
    module's import counts by the records left after ``drop_answered`` (``hit_lines``). ``hits``
    counts every record the run logged; ``kept``: the records the runner kept, before
    ``drop_answered`` (``hit_lines`` unless given). Where the runner kept as many as it keeps
    (``RUNNER_KEPT``), a record past them was counted and not kept, and ``drop_answered`` never saw
    it: the run abstains if it counted more stub imports (``stub``, ``stub_out``) or more failed
    imports (``nomodule``) than ``kept`` holds. A record repeated (a module imported, and failing,
    more than once) counts more than once, so such a run can abstain on records all kept. Below
    that, every record is kept, and only the ones ``drop_answered`` left count."""
    from .runner import SIGNAL_MAIN

    hit_lines = list(hit_lines)
    kept = hit_lines if kept is None else list(kept)
    if any(hits.get(k) for k in SIGNAL_MAIN if k not in ("stub", "stub_out")):
        return True
    if any(h.startswith(STUB_KINDS) for h in hit_lines):
        return True
    if len(kept) >= RUNNER_KEPT:
        stubs = sum(1 for h in kept if h.startswith(STUB_KINDS))
        nomods = sum(1 for h in kept if h.startswith("nomodule "))
        return hits.get("stub", 0) + hits.get("stub_out", 0) > stubs or hits.get("nomodule", 0) > nomods
    return False


def _manifest(root: str, name: str) -> set[str]:
    try:
        with open(os.path.join(root, name), encoding="utf-8", errors="surrogateescape") as fh:
            return {ln.strip() for ln in fh if ln.strip()}
    except OSError:
        return set()


def emptied_dirs(run_root: str, recon_root: str) -> set[str]:
    """The directories a candidate's patch emptied in its copy (``run_root``) of the reconstruction
    (``recon_root``): a directory of the reconstruction above a path the patch deleted or renamed
    away (``ghost.REMOVED_MANIFEST``) that the copy lacks, or has with nothing in it but bytecode,
    and has unmade (``ghost.UNMADE_MANIFEST``). Not one the patch wrote in, which it opens instead,
    nor one a file the run restored below it brought back, nor one the reconstruction never had,
    which an answer can make. ``ghost.apply_patch_edits`` removes such a directory and leaves
    whether the real one is there unknown, whether it was known whole or not (the real one may hold
    bytecode the install compiled there), and takes the directory above it out of those known
    whole."""
    from .ghost import REMOVED_MANIFEST, UNMADE_MANIFEST

    removed = _manifest(run_root, REMOVED_MANIFEST)

    def gone(d: str) -> bool:  # not there, or there with nothing in it (as apply_patch_edits tells)
        full = os.path.join(run_root, d)
        return not os.path.isdir(full) or all(e == "__pycache__" for e in os.listdir(full))

    return {d for d in _manifest(run_root, UNMADE_MANIFEST)
            if any(r.startswith(d + "/") for r in removed) and gone(d)
            and os.path.isdir(os.path.join(recon_root, d))}


def emptied_unlisted(run_root: str, recon_root: str, listed: Iterable[str] = ()) -> set[str]:
    """The directories of ``emptied_dirs`` that the reconstruction does not have whole
    (``ghost.COMPLETE_DIRS_MANIFEST``) and that no earlier answer listed (``listed``: ``disclose``'s
    ``named``). Whether the patch empties the real one too is unknown: its listing may name files
    the world knew nothing of, which keep it in the next round's copy. ``scripts/ask_run.py`` asks
    for that listing for a run with a patch (a candidate's, or the gold patch) that gets no
    verdict."""
    from .ghost import COMPLETE_DIRS_MANIFEST

    answered = _manifest(recon_root, COMPLETE_DIRS_MANIFEST) | {d.strip("/") or "." for d in listed}
    return {d for d in emptied_dirs(run_root, recon_root) if d not in answered}


def emptied_dir_stall(hit_lines: Iterable[str], run_root: str, recon_root: str,
                      listed: Iterable[str] = ()) -> bool:
    """Whether every main-tier record (``runner.SIGNAL_MAIN``) of a run in a patched copy (a
    candidate's, or the gold patch's: ``run_root``) of the reconstruction (``recon_root``),
    ``hit_lines`` after ``drop_answered``, comes of a directory the patch emptied there
    (``emptied_dirs``) that the reconstruction has whole (``ghost.COMPLETE_DIRS_MANIFEST``) or an
    earlier answer listed (``listed``: ``disclose``'s ``named``). Each record is a probe at or
    below it (``pathgap``), or a listing of a directory the reconstruction has whole that the copy
    no longer has whole (``dirgap``) above it. Such a run asks for listings that tell nothing new,
    and no answer about the repository changes what the copy holds there, so it asks the same
    every round and is left without a verdict: ``scripts/ask_run.py`` records it apart
    (``emptied_dir_stalls``).
    A directory the patch emptied that neither holds (``emptied_unlisted``) is not counted: its
    listing may be new, and ``scripts/ask_run.py`` asks for it. A record of a missing name or
    module read from the output (``undef_out``) is another record, which the caller counts, and so
    are a record past the 5,000 the runner keeps (``RUNNER_KEPT``) and a missing name past the 50 it
    reads (``names_capped``): ``scripts/ask_run.py`` lists a run only where it has none of them."""
    from .ghost import COMPLETE_DIRS_MANIFEST
    from .runner import SIGNAL_MAIN

    whole = _manifest(recon_root, COMPLETE_DIRS_MANIFEST)
    emptied = emptied_dirs(run_root, recon_root) - emptied_unlisted(run_root, recon_root, listed)
    unwhole = whole - _manifest(run_root, COMPLETE_DIRS_MANIFEST)
    main = [h.strip() for h in hit_lines if h.split(" ", 1)[0] in SIGNAL_MAIN]
    if not emptied or not main:
        return False
    for h in main:
        kind, _, what = h.partition(" ")
        p = what.strip().strip("/") or "."
        if kind == "pathgap" and any(p == e or p.startswith(e + "/") for e in emptied):
            continue
        if kind == "dirgap" and p in unwhole and any(p == "." or e.startswith(p + "/") for e in emptied):
            continue
        return False
    return True


def unbuilt_modules(hit_lines: Iterable[str], world: dict, recon_root: str,
                    roots: Iterable[str] = ("", "src")) -> list[str]:
    """The modules of a run's ``nomodule`` records (an import no finder satisfied, logged at the any
    tier, as an import of a module the repository lacks is) that ``world`` knows the repository has,
    and that the reconstruction in ``recon_root`` lacks: below an import root (``roots``), a file
    that would be the module (``.py``, ``/__init__.py``) known to exist (``lines``, ``files_exist``,
    ``exists``), or a directory known to exist (``open_dirs``, ``dirs_exist``, ``complete_dirs``, a
    name in ``exists``, or one above a path known to exist), of which the reconstruction has none.

    ``GhostRepo.from_world`` makes nothing known only by name below a name it takes for the
    checkout's own state (``ghost._checkout_state``): a package named ``venv`` (as hatch's
    ``src/hatch/venv``) whose names a listing gave is built without them, and is neither whole nor
    a directory whose entries are unknown. A probe, read or listing there is a gap, but an import of
    one of its modules fails here, where it succeeds in the real repository, with nothing logged at
    the main tier. Its record asks for the module (``requests_from_run``), whose lines the builder
    makes wherever they are. The hooks log ``nomodule`` only for a dotted name whose top-level
    package is directly in the root or ``src/``, so this misses such an import below another import
    root, a top-level one, a record past the first 5,000 a runner keeps, and a lookup that does not
    go through ``sys.meta_path``: ``scripts/ask_run.py`` decides from ``unbuilt_known`` instead,
    which reads no record. Nothing but the tests of the second review
    (``tests/test_ask_scale_review2.py``) calls this; it is kept for them."""
    files = set(world.get("lines") or ()) | set(world.get("files_exist") or ()) | set(world.get("exists") or ())
    dirs = (set(world.get("open_dirs") or ()) | set(world.get("dirs_exist") or ())
            | set(world.get("complete_dirs") or ()) | set(world.get("exists") or ()))  # (a name may be a directory)
    for p in list(files) + list(dirs):
        d = os.path.dirname(p)
        while d:
            dirs.add(d)
            d = os.path.dirname(d)
    out: list[str] = []
    for h in hit_lines:
        kind, _, mod = h.strip().partition(" ")
        if kind != "nomodule" or not mod or mod in out:
            continue
        rel = mod.replace(".", "/")
        for r in roots:
            r = r.strip("/")
            base = f"{r}/{rel}" if r else rel
            if not ({base + ".py", base + "/__init__.py"} & files or base in dirs):
                continue
            if not any(os.path.lexists(os.path.join(recon_root, x)) for x in (base + ".py", base + "/__init__.py", base)):
                out.append(mod)
                break
    return out


def _module_part(x: str) -> bool:
    """Whether ``x`` can be a part of a module's dotted name: not empty, without a dot, and not a
    bytecode cache (``__pycache__``, which holds no source)."""
    return bool(x) and "." not in x and x != "__pycache__"


def importable_path(path: str) -> bool:
    """Whether a run can import repository-relative ``path`` as a module or a package: its last
    part, without ``.py`` if it ends so, is a part of a dotted name (``_module_part``), and no part
    of it is a bytecode cache. Any directory above it may be on ``sys.path``: a test can put one
    there as it runs, whatever its name (a vendored release ``vendor/attrs-21.4.0``, a plugin
    directory ``plugins.d``), so the parts above it may hold a dot. A directory without an
    ``__init__.py`` imports as a namespace package, so a directory of data imports too, and a name
    without an extension may be a directory. (Before the check of the third review's fixes, every
    part below the root, ``src`` or another import root had to be a part of a dotted name: a module
    below a directory whose name has a dot was not asked for, and its import failed with nothing
    logged.)"""
    parts = path.split("/")
    last = parts[-1][:-3] if parts[-1].endswith(".py") else parts[-1]
    return _module_part(last) and "__pycache__" not in parts


def unbuilt_known(world: dict, recon_root: str, is_verifier=lambda p: False) -> list[str]:
    """The paths ``world`` knows exist that a run can import (``importable_path``: below any
    directory a run may put on ``sys.path``) and that the reconstruction in ``recon_root`` does not
    hold, as a file, a stand-in or a directory. Known to exist: a file of ``lines`` or
    ``files_exist``, a name of ``exists`` (not one ``GhostRepo.from_world`` takes for a misread word
    of a listing), a directory of ``dirs_exist``, ``open_dirs`` or ``complete_dirs``, and every
    directory above one of them; not one through a file (``ghost.through_file``), at or below a
    path known absent (``known_absent``), a file of ``lines`` or ``files_exist`` that is not a
    ``.py`` file (no module), nor the verifier's (``is_verifier``: every build has it whole).

    The builder makes nothing known only by name below a name it takes for the checkout's own state
    (``ghost._checkout_state``: a package named ``venv``), nor a name without an extension known
    only by name (it may be a directory). An import of such a module fails in the reconstruction
    alone, and the hooks log it only where they see it: ``nomodule`` only for a dotted name whose
    top-level package is directly in the root or ``src/``, nothing for a top-level name below
    another import root or below a directory a test put on ``sys.path``, nothing for a lookup that
    does not go through ``sys.meta_path`` (``importlib.machinery.PathFinder.find_spec``,
    ``FileFinder.find_spec``, ``imp.find_module``).
    ``scripts/ask_run.py`` asks for each of these paths before it runs a round (``("unbuilt",
    path)``, answered by ``disclose``), and gives no verdict while one is left."""
    from .ghost import _listing_noise, _misread, through_file

    files = {_norm(p) for p in set(world.get("lines") or ()) | set(world.get("files_exist") or ())}
    exists = {p for p in world.get("exists") or () if not _misread(p)}
    exists -= _listing_noise(exists)
    known = files | {_norm(p) for p in exists} | {
        _norm(p) for k in ("dirs_exist", "open_dirs", "complete_dirs") for p in world.get(k) or ()}
    paths: set[str] = set()
    for p in known:
        while p and p != "." and not p.startswith(("/", "../")) and p != "..":
            paths.add(p)
            p = os.path.dirname(p)
    absent = {_norm(p) for p in world.get("known_absent") or ()}
    out = []
    for p in sorted(paths):
        if (is_verifier(p + "/_") or (p.endswith(".py") and is_verifier(p)) or through_file(p, files)
                or any(d in absent for d in _ancestors(p)) or (p in files and not p.endswith(".py"))):
            continue
        if not os.path.lexists(os.path.join(recon_root, p)) and importable_path(p):
            out.append(p)
    return out


def ask_unbuilt(world: dict, oracle: "Oracle", build, real_lines, is_verifier, asked: set,
                facts_cache: Optional[dict] = None) -> tuple[str, dict, list[str]]:
    """Build ``world`` (``build(world)`` returns the build's root), then ask the owner for every
    path ``unbuilt_known`` lists that was not asked before (``asked``, which this updates), as
    ``("unbuilt", path)`` requests (``disclose``), and build again, until a build leaves no such
    path that was not asked. Returns the last build's root, what was asked (``asked``: the paths;
    ``builds``; ``lines``, ``facts``, ``known_absent``: what the answers disclosed, as ``disclose``
    counts it; ``named``: the directories a listing answered) and the paths the last build still
    lacks (each asked once already: no answer made it). ``scripts/ask_run.py`` does this before
    every round's runs, and gives no verdict in a round that leaves a path."""
    dst = build(world)
    out = {"asked": [], "builds": 1, "lines": 0, "facts": 0, "known_absent": 0, "named": set()}
    while True:
        left = unbuilt_known(world, dst, is_verifier)
        new = [p for p in left if p not in asked]
        if not new:
            return dst, out, left
        asked.update(new)
        got = disclose(world, oracle, [("unbuilt", p) for p in new], real_lines, is_verifier, facts_cache)
        out["asked"] += new
        out["lines"] += got["lines"]
        out["facts"] += got["facts"]
        out["known_absent"] += len(got["known_absent"])
        out["named"] |= got["named"]
        dst = build(world)
        out["builds"] += 1


def _norm(p: str) -> str:
    return os.path.normpath(p).replace(os.sep, "/") if p else ""


def _ancestors(p: str) -> list[str]:
    """``p`` and every directory above it, repository-relative."""
    out = []
    while p and p != ".":
        out.append(p)
        p = os.path.dirname(p)
    return out


def disclose(world: dict, oracle: Oracle, requests: Iterable[tuple], real_lines, is_verifier,
             facts_cache: Optional[dict] = None, list_above_missing: bool = False) -> dict:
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

    A listed directory is known to be a directory (``dirs_exist``) and whole (``complete_dirs``),
    so it is not open, nor is one listed before; the files in it exist (``files_exist``), the
    directories in it that are not known whole are open, and with no ``__init__.py`` in its
    listing it is ``absent``, as a directory is whose ``("init", dir)`` request the real repository
    has no file for. A directory that holds what no listing names, or no build makes, or whose own
    path is one below which the builder makes nothing (``Oracle.holds_unlisted``), is not taken
    for whole: the names are given, and a listing of it, or a probe of a name it lacks, stays a gap.

    A module asked for that the real checkout has as directories without a module file (a
    namespace package's portions, ``Oracle.module_dirs``) is answered with every one's listing.

    A path asked for as ``("unbuilt", path)`` (``unbuilt_known``: one the world knows exist that a
    run can import and the build lacks) is answered with the real directory's listing (known to be
    a directory, ``dirs_exist``, where no listing names what it holds), the code a Python file's
    import runs (as ``("module_file", path)``), the fact that another file exists
    (``files_exist``), or the topmost missing path above it (``known_absent``).

    A file asked for that the real checkout lacks is ``known_absent``, from the topmost missing path
    above it (``Oracle.absent_files``), and new the first time, also where the world implies it
    already (asked for as that very path, in a directory known whole, where the hooks log a probe of
    it as ``nofile``): the hooks keep a listing of a directory a run made there quiet only at or
    below a path known absent (``_ghost_at_absent``), and a patched copy may not hold the directory
    whole (``ghost.apply_patch_edits`` drops the directory above one a patch empties). With
    ``list_above_missing`` the directory above each path new there is listed too (``listed``),
    unless it holds what no listing names: ``scripts/ask_run.py`` asks for that in a round after one
    that disclosed nothing a run could act on, where every missing path asked about anew is one the
    runs made up anew (a name drawn from uuid4, a temporary name), which no answer about names ends.
    Such a listing names files the world knew nothing of, which a build writes as stand-ins whose
    size, times and mode a probe reads with nothing logged (``docs/soundness.md``, Harness bugs).

    Returns what is new: counts of lines (a listing counts as one, and so does each directory it
    opens, but not those of ``listed``; so does a file of which no line is new but its length, as
    an empty one or one whose lines were all known: the next build has it whole) and of facts, the
    sets of absent directories, gone names, known-absent paths, directories ``listed`` and all
    directories made whole (``complete``), and the disclosed line numbers per file; and every
    directory a listing answered, new or not, whole or not (``named``)."""
    from .scope import scope_facts

    facts_cache = {} if facts_cache is None else facts_cache
    for key, empty in (("facts", dict), ("complete_dirs", set), ("files_exist", set), ("dirs_exist", set),
                       ("open_dirs", set), ("absent", set), ("gone", set), ("known_absent", set)):
        world.setdefault(key, empty())
    world["withheld"] = {p: set(ks) for p, ks in (world.get("withheld") or {}).items()}
    requests = list(requests)
    # A path the world knows exist that a run can import and the build lacks (unbuilt_known, asked
    # as ("unbuilt", path) before a round's runs): a directory of the real checkout is answered with
    # its listing (and known to be a directory where no listing names what it holds), a Python file
    # the owner may disclose with the code its import runs (as a ("module_file", path) request),
    # another file is known to be a file (it imports as no module), and a path the checkout lacks is
    # known absent from the topmost missing path above it (as a ("file", path) request)
    unbuilt_dirs: set[str] = set()
    unbuilt_files: set[str] = set()
    for r in [r for r in requests if r[0] == "unbuilt" and not is_verifier(r[1])]:
        full = os.path.join(oracle.tree, r[1])
        if not os.path.lexists(full):
            requests.append(("file", r[1]))
        elif os.path.isdir(full):
            requests.append(("dir", r[1]))
            unbuilt_dirs.add(r[1])
        elif r[1].endswith(".py") and r[1] in oracle.files:
            requests.append(("module_file", r[1]))
        else:
            unbuilt_files.add(r[1])
    # a module the real checkout has as directories without a module file (a namespace package's
    # portions, Oracle.module_dirs) is answered with every one's listing: the next build makes
    # them, and stand-ins of the modules they name, which a run that imports one then asks for
    requests += [("dir", d) for r in list(requests) if r[0] == "module" and oracle.module_file(r[1]) is None
                 for d in oracle.module_dirs(r[1])]
    # What the real checkout lacks of the files asked for, each as the topmost missing path above
    # it, new the first time. Also one the world implies already (asked for as that very path, in a
    # directory it has whole, where the hooks log a probe of it as "nofile": _ghost_known_absent):
    # what is at or below a path known absent is taken for what the run made there
    # (_ghost_at_absent), so a listing of a directory the run made there is no gap only then, and the
    # copy a candidate's patch made may not hold that directory whole. A run that makes up a new
    # name each time is ended by scripts/ask_run.py's rounds (absent_only), not here
    absent_now = {p for r in requests if r[0] == "file" and not is_verifier(r[1]) for p in oracle.absent_files([r])}
    new_known = absent_now - world["known_absent"]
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
        if world["lengths"].get(p) != len(real_lines[p]) and p not in shown:
            # no line new, but its length: an empty file, or one whose lines were all known, is
            # whole in the next build, where a read of it no longer logs a data gap
            new_lines += 1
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
    # stand-in logs (write_unknown_inits). Not whole if it holds what no listing names or no build
    # makes (Oracle.holds_unlisted): known whole, it would lack that with nothing logged. Its names
    # are given still, and a listing of it or a probe of a name it lacks stays a gap.
    # With list_above_missing, the directory above each missing path new here is listed too, as a
    # ("dir", ...) request for it is answered, so that the next name made up there is known absent
    # (unless it holds what no listing names). What these listings make whole is counted apart
    # (listed), not as lines asked for
    asked = {r[1] for r in requests if r[0] == "dir"}
    extra: set[str] = set()
    if list_above_missing:
        extra = {d for d in {os.path.dirname(p) or "." for p in new_known} - asked - world["complete_dirs"]
                 if not oracle.holds_unlisted(d)}
    listed: set[str] = set()
    complete: set[str] = set()  # made whole here
    ask = requests + [("dir", d) for d in sorted(extra)]
    listings, subdirs = oracle.listings(ask), oracle.subdirs(ask)
    no_init: set[str] = set()
    answered: set[str] = set()  # every directory a listing answered (named), whole or not
    for d, fs in listings.items():
        named = {f for f in fs if not is_verifier(f)}
        dd = d.strip("/")
        answered.add(dd or ".")
        if d in extra or not oracle.holds_unlisted(d):
            if d not in world["complete_dirs"]:
                world["complete_dirs"].add(d)
                complete.add(d)
                if d in extra:
                    listed.add(d)
                else:
                    new_lines += 1
        elif named - world["files_exist"] or (dd not in ("", ".") and dd not in world["dirs_exist"]):
            new_lines += 1  # its names, though it is not whole
        world["files_exist"] |= named
        if dd not in ("", "."):
            world["dirs_exist"].add(dd)  # made as a directory, also with a dot in its name
            if f"{dd}/__init__.py" not in fs and not is_verifier(f"{dd}/__init__.py"):
                no_init.add(dd)
    for d in listings:
        # every directory a listing names holds one of the entries; not a test directory, whose
        # every path is the verifier's (is_verifier of a name in it that no rule for file names
        # matches), which every build copies whole: one whose own name only looks like a test
        # file's (test_data) holds what a build reconstructs
        new_open = ({s for s in subdirs.get(d, ()) if not is_verifier(s + "/_")} - world["open_dirs"]
                    - world["complete_dirs"])
        world["open_dirs"] |= new_open
        new_lines += 0 if d in extra else len(new_open)
    # an open directory known whole, listed here or before
    for d in world["open_dirs"] & world["complete_dirs"]:
        world["open_dirs"].discard(d)
        world["dirs_exist"].add(d)
    new_absent = (oracle.absent_inits(requests) | no_init) - world["absent"]
    world["absent"] |= new_absent
    new_gone = oracle.absent_names(requests) - world["gone"]
    world["gone"] |= new_gone
    world["known_absent"] |= new_known
    # an unbuilt path known now to be a directory no listing answered (it holds only what no
    # listing names), or a file that is no Python file: the next build makes it (each counts as a
    # line, as a listing does)
    known_kind = {d for d in unbuilt_dirs if d not in listings and d not in world["dirs_exist"]}
    world["dirs_exist"] |= known_kind
    new_files = unbuilt_files - world["files_exist"]
    world["files_exist"] |= new_files
    new_lines += len(known_kind) + len(new_files)
    return {"lines": new_lines, "facts": new_facts, "absent": new_absent, "gone": new_gone,
            "known_absent": new_known, "listed": listed, "complete": complete, "named": answered,
            "shown": {p: sorted(ks) for p, ks in sorted(shown.items())}}
