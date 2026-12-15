"""Static facts: what hidden lines change about the witnessed lines around them without running.

Python settles several things about a scope at compile time, from all of its text: whether a
function is a generator (a ``yield`` anywhere in it), which names are local to it (a binding
anywhere in it), which it declares ``global`` or ``nonlocal``, and which decorators wrap a
definition. At run time a module or class ends up with whatever its *last* executed binding of
each name gave it. A reconstruction that keeps a scope's witnessed lines and stands in for its
hidden ones can get each of these wrong while running witnessed lines only, so no gap is reached
and nothing is logged:

* a function that returns before its hidden ``yield`` returns a value, not a generator;
* a method whose ``@property`` line is hidden returns a bound method instead of a value;
* a name a hidden line binds is global to the function instead of local to it;
* a name a hidden later line rebinds keeps the value of its witnessed earlier binding;
* a class attribute only a hidden line binds resolves to an inherited one, or to nothing;
* a hidden decorator or class statement may have registered the definition somewhere.

The facts here carry no code, only names and line numbers, so a data owner can disclose them for
a file in addition to (or instead of) its lines. :func:`scope_facts` computes them from the real
file; the ghost loader enforces them (``ghost._PARTIAL_HOOKS``); :func:`scope_departures`
measures how a reconstruction that does not have them departs from them (assumption A3).
"""

from __future__ import annotations

import ast
import builtins
import sys
import warnings
from typing import Callable, Iterable, Iterator, Optional

_BUILTINS = frozenset(dir(builtins))
# (3.10+; computed on 3.9, the facts count almost every import as another module's, which is only
# louder). The tasks run 3.9: the modules removed since count too, and typing's backport.
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) | {
    "typing_extensions", "aifc", "asynchat", "asyncore", "audioop", "binhex", "cgi", "cgitb", "chunk",
    "crypt", "distutils", "formatter", "imghdr", "imp", "lib2to3", "mailcap", "msilib", "nis", "nntplib",
    "ossaudiodev", "parser", "pipes", "smtpd", "sndhdr", "spwd", "sunau", "symbol", "telnetlib", "uu",
    "xdrlib"}

# Decorators that hand back the function or class they get (or a plain wrapper or descriptor of it)
# without registering it anywhere, by last name (``functools.wraps(f)`` is ``wraps``). A hidden
# definition under any other decorator may have registered itself on import (assumption A1).
PURE_DECORATORS = frozenset({
    "property", "staticmethod", "classmethod", "wraps", "lru_cache", "cache", "cached_property",
    "contextmanager", "asynccontextmanager", "overload", "abstractmethod", "abstractproperty",
    "setter", "getter", "deleter", "total_ordering", "dataclass", "unique", "final", "override",
    "singledispatch", "singledispatchmethod", "runtime_checkable", "no_type_check",
    "abstractclassmethod", "abstractstaticmethod"})
_ABSTRACT = frozenset({"abstractmethod", "abstractproperty", "abstractclassmethod", "abstractstaticmethod"})


def _parse(src: str) -> ast.Module:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # invalid escapes in old code are not our concern here
        return ast.parse(src)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_COMPS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _own(scope: ast.AST) -> Iterator[ast.AST]:
    """The nodes evaluated in ``scope``'s own namespace: its body, but not the bodies of nested
    functions, classes, lambdas or comprehensions (their decorators, defaults, bases and first
    iterator are evaluated here, and a ``:=`` in a comprehension binds here)."""
    stack = list(getattr(scope, "body", []))
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, _FUNCS):
            stack.extend(n.decorator_list)
            stack.extend(n.args.defaults)
            stack.extend(d for d in n.args.kw_defaults if d is not None)
        elif isinstance(n, ast.ClassDef):
            stack.extend(n.decorator_list)
            stack.extend(n.bases)
            stack.extend(k.value for k in n.keywords)
        elif isinstance(n, ast.Lambda):
            stack.extend(n.args.defaults)
            stack.extend(d for d in n.args.kw_defaults if d is not None)
        elif isinstance(n, _COMPS):
            stack.append(n.generators[0].iter)
            stack.extend(x.target for x in ast.walk(n) if isinstance(x, ast.NamedExpr))
        else:
            stack.extend(ast.iter_child_nodes(n))


def _binders(scope: ast.AST, namespace: bool) -> Iterator[tuple[str, ast.AST, Optional[ast.alias]]]:
    """Each binding (or deletion) of a name in ``scope``'s own namespace: the name, the node that
    makes it and, for an import, the alias. ``namespace``: a module or class body, where an
    annotation without a value binds nothing."""
    bare_ann: set[int] = set()
    if namespace:
        for n in _own(scope):
            if isinstance(n, ast.AnnAssign) and n.value is None and isinstance(n.target, ast.Name):
                bare_ann.add(id(n.target))
    for n in _own(scope):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            if id(n) not in bare_ann:
                yield n.id, n, None
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name != "*":
                    yield a.asname or a.name.split(".")[0], n, a
        elif isinstance(n, (*_FUNCS, ast.ClassDef)):
            yield n.name, n, None
        elif isinstance(n, ast.ExceptHandler) and n.name:
            yield n.name, n, None
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and getattr(n, "name", None):
            yield n.name, n, None
        elif isinstance(n, ast.MatchMapping) and n.rest:
            yield n.rest, n, None


def _bindings(scope: ast.AST, namespace: bool) -> dict[str, list[int]]:
    """Lines where each name is bound (or deleted) in ``scope``'s own namespace (:func:`_binders`)."""
    out: dict[str, set[int]] = {}
    for name, n, _ in _binders(scope, namespace):
        out.setdefault(name, set()).add(n.lineno)
    return {k: sorted(v) for k, v in out.items()}


def _is_main_guard(n: ast.AST) -> bool:
    t = getattr(n, "test", None)
    return (isinstance(n, ast.If) and isinstance(t, ast.Compare) and isinstance(t.left, ast.Name)
            and t.left.id == "__name__" and len(t.comparators) == 1
            and isinstance(t.comparators[0], ast.Constant) and t.comparators[0].value == "__main__")


def _deco_name(d: ast.expr) -> Optional[str]:
    """A decorator's last name: ``a.b(x)`` and ``a.b[x]`` are ``b``."""
    while isinstance(d, (ast.Call, ast.Subscript)):
        d = d.func if isinstance(d, ast.Call) else d.value
    if isinstance(d, ast.Attribute):
        return d.attr
    return d.id if isinstance(d, ast.Name) else None


def _class_hooks(tree: ast.Module) -> Callable[[ast.ClassDef], bool]:
    """Whether a class statement of the module may run code besides ``type.__new__`` when it runs:
    a metaclass's, or an ``__init_subclass__`` a base defines (either may register the class). A
    base or metaclass is quiet if it is a builtin, comes from the standard library, or is a class
    of this module with pure decorators, no ``__init_subclass__``, no metaclass and quiet bases;
    anything else (another module's class, a call, a keyword for a hook) may not be."""
    binds: dict[str, list] = {}  # name -> what binds it: True (a stdlib import), a class, or False
    for name, n, a in _binders(tree, namespace=True):
        if isinstance(n, ast.Import):
            b = a.name.split(".")[0] in _STDLIB
        elif isinstance(n, ast.ImportFrom):
            b = not n.level and (n.module or "").split(".")[0] in _STDLIB
        else:
            b = n if isinstance(n, ast.ClassDef) else False  # an assignment, a def, a loop...
        binds.setdefault(name, []).append(b)
    known: dict[int, bool] = {}

    def quiet(e: ast.expr, cls_ok: bool) -> bool:
        attr = False
        while isinstance(e, (ast.Attribute, ast.Subscript)):  # enum.Enum, Generic[T]
            attr = attr or isinstance(e, ast.Attribute)
            e = e.value
        if not isinstance(e, ast.Name):
            return False
        bs = binds.get(e.id)
        if bs is None:
            return not attr and e.id in _BUILTINS
        return all(b is True or (cls_ok and not attr and isinstance(b, ast.ClassDef) and base_quiet(b))
                   for b in bs)

    def base_quiet(c: ast.ClassDef) -> bool:
        if id(c) not in known:
            known[id(c)] = False  # a cycle is not quiet
            known[id(c)] = (all(_deco_name(d) in PURE_DECORATORS for d in c.decorator_list)
                            and "__init_subclass__" not in _bindings(c, namespace=True) and not hooked(c))
        return known[id(c)]

    def hooked(c: ast.ClassDef) -> bool:
        # a metaclass of this module's own runs its code: only a standard one is quiet
        return not (all(quiet(b, True) for b in c.bases)
                    and all(k.arg == "metaclass" and quiet(k.value, False) for k in c.keywords))

    return hooked


def _effects(scope: ast.AST, hooked: Callable[[ast.ClassDef], bool]) -> list[int]:
    """Lines of the statements of a module or class body (outside its functions and classes) that
    do something besides binding names of that namespace: calls and other expression statements,
    and assignments to attributes or items (``registry[k] = f``, ``os.environ["X"] = "1"``); and
    the definitions that may register themselves: a decorator line whose decorator is not in
    :data:`PURE_DECORATORS`, a class statement that may run a hook (:func:`_class_hooks`). A hidden
    one breaks assumption A1. The ``if __name__ == "__main__":`` block does not run on import and
    is left out; so is a docstring."""
    out: set[int] = set()

    def visit(body: list[ast.stmt], top: bool) -> None:
        for i, st in enumerate(body):
            if _is_main_guard(st):
                continue
            if isinstance(st, (*_FUNCS, ast.ClassDef)):
                out.update(d.lineno for d in st.decorator_list if _deco_name(d) not in PURE_DECORATORS)
                if isinstance(st, ast.ClassDef) and hooked(st):
                    out.add(st.lineno)
                continue
            if isinstance(st, ast.Expr):
                if not (top and i == 0 and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str)):
                    if not (isinstance(st.value, ast.Constant)):  # a bare string or ... does nothing
                        out.add(st.lineno)
            elif isinstance(st, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
                targets = st.targets if isinstance(st, (ast.Assign, ast.Delete)) else [st.target]
                for t in targets:
                    if any(isinstance(x, (ast.Attribute, ast.Subscript)) for x in ast.walk(t)):
                        out.add(st.lineno)
                        break
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(st, field, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                    visit(sub, False)
            for h in getattr(st, "handlers", []) or []:
                visit(h.body, False)
            for c in getattr(st, "cases", []) or []:
                visit(c.body, False)

    visit(list(getattr(scope, "body", [])), True)
    return sorted(out)


def _where(scope: ast.AST, lines: Iterable[int]) -> dict[str, list]:
    """Where each of ``lines`` sits inside the compound statements of a module or class body
    (not in its functions or classes): ``{"<line>": [[header line, clause, statement type], ...]}``,
    innermost first, with clause ``body``, ``orelse``, ``finalbody``, ``h<line>`` (the handler
    whose ``except`` is on that line) or ``c<line>`` (the match case whose pattern starts there).
    Lines at the top level of the body are left out. A binding or side effect nested in a branch
    runs only when the branch does: the loader signals it there, not on every import."""
    want = set(lines)
    found: dict[int, list] = {}

    def put(lo: int, hi: int, chain: list) -> None:
        if chain:
            for L in want:
                if lo <= L <= hi and L not in found:
                    found[L] = chain

    def visit(body: list[ast.stmt], chain: list) -> None:
        for st in body:
            if isinstance(st, (*_FUNCS, ast.ClassDef)):
                # its decorators, defaults and bases run here; its body is another scope
                lo = min([d.lineno for d in st.decorator_list] + [st.lineno])
                put(lo, max(st.lineno, st.body[0].lineno - 1) if st.body else st.end_lineno, chain)
                continue
            kind = type(st).__name__
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(st, field, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                    visit(sub, chain + [[st.lineno, field, kind]])
            for h in getattr(st, "handlers", None) or []:
                inner = chain + [[st.lineno, f"h{h.lineno}", kind]]
                visit(h.body, inner)
                put(h.lineno, h.lineno, inner)  # ``except E as name`` binds when the handler runs
            for c in getattr(st, "cases", None) or []:
                inner = chain + [[st.lineno, f"c{c.pattern.lineno}", kind]]
                visit(c.body, inner)
                put(c.pattern.lineno, max(c.pattern.lineno, c.body[0].lineno - 1), inner)
            put(st.lineno, st.end_lineno, chain)  # the statement's own header (and simple statements)

    visit(list(getattr(scope, "body", [])), [])
    return {str(L): found[L][::-1] for L in sorted(found)}


def _yield_lines(fn: ast.AST) -> list[int]:
    return sorted({n.lineno for n in _own(fn) if isinstance(n, (ast.Yield, ast.YieldFrom))})


def _decls(fn: ast.AST) -> dict[str, list]:
    out: dict[str, list] = {}
    for n in _own(fn):
        if isinstance(n, (ast.Global, ast.Nonlocal)):
            kind = "global" if isinstance(n, ast.Global) else "nonlocal"
            for name in n.names:
                out.setdefault(name, [kind, n.lineno])
    return out


def _params(fn: ast.AST) -> set[str]:
    a = fn.args
    xs = list(getattr(a, "posonlyargs", [])) + a.args + a.kwonlyargs + [a.vararg, a.kwarg]
    return {x.arg for x in xs if x is not None}


def _locals(fn: ast.AST) -> dict[str, list[int]]:
    """A function's local names, as the compiler decides them: its parameters and every name
    bound in its own scope, less those it declares global or nonlocal. (Computed from the tree,
    not with ``symtable``, whose answer for comprehension variables changed in Python 3.12.)"""
    lines = _bindings(fn, namespace=False)
    decl = _decls(fn)
    out = {n: ls for n, ls in lines.items() if n not in decl}
    for p in _params(fn):
        out.setdefault(p, [])
    return dict(sorted(out.items()))


def _defs(tree: ast.AST) -> list[ast.AST]:
    return [n for n in ast.walk(tree) if isinstance(n, (*_FUNCS, ast.ClassDef))]


def _indent_profile(src: str) -> Optional[list[int]]:
    """For every line of the file, the indentation width at which a logical line (a statement or
    a clause header) starts on it, or -1 (blank, comment, or the continuation of a statement).
    Widths count a tab as reaching the next multiple of 8, as the compiler and the gap filler do.
    Code-free: it shows how deep hidden code sits, so a reconstruction knows which blocks a gap can
    leave and needs no trap where the hidden code cannot reach."""
    import io
    import tokenize

    n = len(src.split("\n")) - (1 if src.endswith("\n") else 0)
    out = [-1] * n
    start, semi, width = True, False, 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING):
                continue
            if tok.type == tokenize.NEWLINE:
                start = True
                continue
            if tok.type == tokenize.ENDMARKER:
                break
            r, c = tok.start
            if start:
                width = len(tok.line[:c].expandtabs(8))
                if 1 <= r <= n:
                    out[r - 1] = width
                start = False
            elif semi and 1 <= r <= n and out[r - 1] < 0:
                # a statement after ';' on a line that no logical line starts on (a docstring's
                # closing line): code starts there all the same, in the logical line's block
                out[r - 1] = width
            semi = tok.type == tokenize.OP and tok.string == ";"
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None
    return out


def _lines_of(names: dict[str, list[int]], effects: list[int]) -> set[int]:
    return {L for ls in names.values() for L in ls} | set(effects)


def _abstract(cls: ast.ClassDef) -> list[str]:
    """The names of a class whose last binding is an abstract method (ABCMeta counts them)."""
    defs = {(n.lineno, n.name): n for n in _own(cls) if isinstance(n, _FUNCS)}
    out = []
    for name, ls in _bindings(cls, namespace=True).items():
        d = defs.get((ls[-1], name))
        if d is not None and any(_deco_name(x) in _ABSTRACT for x in d.decorator_list):
            out.append(name)
    return sorted(out)


def _dotted(e: ast.expr) -> Optional[str]:
    """A base or metaclass expression the loader can look up where the class statement runs:
    ``a.b.C`` for a name or attribute chain, ``a.b.C[]`` for one subscripted once; else None."""
    sub = isinstance(e, ast.Subscript)
    if sub:
        e = e.value
    parts = []
    while isinstance(e, ast.Attribute):
        parts.append(e.attr)
        e = e.value
    if not isinstance(e, ast.Name):
        return None
    return ".".join([e.id] + parts[::-1]) + ("[]" if sub else "")


def _literal(e: ast.expr) -> bool:
    """Whether an expression makes a plain value whatever the names in it are bound to: a
    constant, an f-string, a list, tuple, set or dict display or comprehension, or arithmetic on
    such (``60 * 60``)."""
    if isinstance(e, ast.UnaryOp):
        return _literal(e.operand)
    if isinstance(e, ast.BinOp):
        return _literal(e.left) and _literal(e.right)
    return isinstance(e, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Set, ast.Dict,
                          ast.ListComp, ast.SetComp, ast.DictComp))


def _literals(cls: ast.ClassDef) -> list[int]:
    """The lines of a class body whose every binding binds a plain name to a literal (``TIMEOUT =
    30``): what code that tells methods from values (callable(), inspect, mock, collectors) needs."""
    lit = set()
    for n in _own(cls):
        if isinstance(n, ast.Assign) and all(isinstance(t, ast.Name) for t in n.targets) and _literal(n.value):
            lit.update(id(t) for t in n.targets)
        elif isinstance(n, ast.AnnAssign) and n.value is not None and isinstance(n.target, ast.Name) \
                and _literal(n.value):
            lit.add(id(n.target))
    yes, no = set(), set()
    for _, n, _ in _binders(cls, namespace=True):
        (yes if id(n) in lit else no).add(n.lineno)
    return sorted(yes - no)


def scope_facts(src: str) -> Optional[dict]:
    """The static facts of a Python file, or None if it does not parse. JSON-ready:

    ``{"future": [feature, ...], "names": {name: [lines]}, "all": bool, "star": [lines], "effects": [lines],
       "where": {"<line>": [[header line, clause, type], ...]}, "indent": [width or -1 per line],
       "scopes": {"<def line>": {"kind": "def"|"async"|"class", "name": str, "end": int,
                                 "decorators": [lines],
                                 # functions
                                 "yields": [lines], "locals": {name: [lines]},
                                 "decls": {name: ["global"|"nonlocal", line]},
                                 # classes
                                 "names": {name: [lines]}, "effects": [lines], "where": {...},
                                 "abstract": [names], "annotations": [lines], "literals": [lines],
                                 "bases": [dotted name or None], "keywords": [[keyword, dotted name or None]],
                                 "head": line}}}``

    ``names`` are the lines that bind (or delete) each name in the module or class namespace;
    ``locals`` the function's local names (as the compiler decides them) with the lines that bind them
    (a parameter has none); ``yields`` the lines of the function's own ``yield``s; ``effects`` the
    lines of a module or class body's statements that do more than bind its names (see
    :func:`_effects`); ``where`` the compound statements around the nested ones of those lines and of
    a class's annotations (see :func:`_where`); ``abstract`` (if any) the class's names whose last
    binding is an abstract method; ``annotations`` (if any) the lines of its annotations without a
    value (``port: int``), which bind nothing but make a dataclass or NamedTuple field; ``literals``
    (if any) the lines that bind names to literals only (:func:`_literals`). ``bases`` and
    ``keywords`` name what the class statement's header evaluates (:func:`_dotted`; the metaclass
    keyword's, the others' as None), and ``head`` (if not the class line) is the header's last
    line: the loader looks them up when it stands in for a hidden class statement."""
    try:
        tree = _parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    future = sorted({a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "__future__"
                     for a in n.names})
    mod_names = _bindings(tree, namespace=True)
    hooked = _class_hooks(tree)
    effects = _effects(tree, hooked)
    # a star import binds names no line names: the loader then treats every name as unknown
    star = sorted({n.lineno for n in _own(tree) if isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)})
    facts: dict = {"future": future, "names": mod_names, "all": "__all__" in mod_names, "star": star,
                   "effects": effects, "where": _where(tree, _lines_of(mod_names, effects)),
                   "indent": _indent_profile(src), "scopes": {}}
    for node in _defs(tree):
        f: dict = {"kind": "class" if isinstance(node, ast.ClassDef) else
                   ("async" if isinstance(node, ast.AsyncFunctionDef) else "def"),
                   "name": node.name, "end": node.end_lineno,
                   "decorators": sorted(d.lineno for d in node.decorator_list)}
        if isinstance(node, ast.ClassDef):
            f["names"] = _bindings(node, namespace=True)
            f["effects"] = _effects(node, hooked)
            ann = sorted(n.lineno for n in _own(node)
                         if isinstance(n, ast.AnnAssign) and n.value is None and isinstance(n.target, ast.Name))
            f["where"] = _where(node, _lines_of(f["names"], f["effects"]) | set(ann))
            abstract = _abstract(node)
            if abstract:
                f["abstract"] = abstract
            if ann:
                f["annotations"] = ann
            lit = _literals(node)
            if lit:
                f["literals"] = lit
            f["bases"] = [_dotted(b) for b in node.bases]
            if node.keywords:
                f["keywords"] = [[k.arg, _dotted(k.value) if k.arg == "metaclass" else None] for k in node.keywords]
            head = max([x.end_lineno for x in node.bases] + [k.value.end_lineno for k in node.keywords] + [node.lineno])
            if head != node.lineno:
                f["head"] = head
        else:
            f["yields"] = _yield_lines(node)
            f["decls"] = _decls(node)
            f["locals"] = _locals(node)
        facts["scopes"][str(node.lineno)] = f
    return facts


def scope_departures(ghost_src: str, facts: dict, witnessed: Iterable[int]) -> dict[str, list]:
    """How a reconstruction departs from the real file's static facts, for every definition
    whose header the reconstruction kept (same line, same name). ``witnessed``: the real lines
    the reconstruction kept verbatim. Each entry lists ``(def line, name, detail)``:

    * ``gen_lost`` / ``gen_spurious``: a generator that is not one, or the reverse;
    * ``local_lost`` / ``local_spurious``: names local in one and not the other;
      ``local_shadow``: the lost locals that a witnessed line of the function reads and that
      also name a module-level binding or a builtin, so the reconstruction reads that instead
      of failing (any other read of a lost local fails as a logged undefined name);
      ``local_spurious_shadow``: spurious locals a witnessed line reads that the real function
      reads as a global or builtin (the reconstruction raises UnboundLocalError instead);
    * ``decl_lost``: ``global``/``nonlocal`` declarations the reconstruction lacks;
    * ``deco_lost``: decorators the reconstruction lacks;
    * ``class_stale`` / ``module_stale``: names whose last binding in the real class or module is
      hidden while the reconstruction binds them on a witnessed line (it keeps an earlier value);
    * ``future_lost``: ``from __future__`` features the reconstruction lacks;
    * ``effect_hidden``: hidden statements of a module or class body that do something besides
      binding its names (assumption A1 says there are none)."""
    out: dict[str, list] = {k: [] for k in ("gen_lost", "gen_spurious", "local_lost", "local_shadow", "local_spurious",
                                            "local_spurious_shadow",
                                            "decl_lost", "deco_lost", "class_stale", "module_stale",
                                            "future_lost", "effect_hidden")}
    try:
        tree = _parse(ghost_src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return out
    wit = set(witnessed)
    gfut = {a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "__future__"
            for a in n.names}
    out["future_lost"] = [(0, "", x) for x in facts.get("future", []) if x not in gfut]

    def stale(real: dict[str, list[int]], scope_line: int, scope_name: str, key: str) -> None:
        for name, ls in real.items():
            if ls and max(ls) not in wit and any(k in wit for k in ls):
                out[key].append((scope_line, scope_name, name))

    stale(facts.get("names", {}), 0, "", "module_stale")
    out["effect_hidden"] = [(0, "", L) for L in facts.get("effects", []) if L not in wit]
    ghost_defs = {(n.lineno, n.name): n for n in _defs(tree)}
    for key, f in facts.get("scopes", {}).items():
        line = int(key)
        node = ghost_defs.get((line, f["name"]))
        if node is None:
            continue
        gdeco = {d.lineno for d in node.decorator_list}
        for d in f.get("decorators", []):
            if d not in gdeco:
                out["deco_lost"].append((line, f["name"], d))
        if f["kind"] == "class":
            stale(f.get("names", {}), line, f["name"], "class_stale")
            out["effect_hidden"] += [(line, f["name"], L) for L in f.get("effects", []) if L not in wit]
            continue
        g_gen = bool(_yield_lines(node))
        r_gen = bool(f.get("yields"))
        if r_gen and not g_gen:
            out["gen_lost"].append((line, f["name"], f["yields"][0]))
        elif g_gen and not r_gen:
            out["gen_spurious"].append((line, f["name"], _yield_lines(node)[0]))
        if True:
            glocal = set(_locals(node))
            rlocal = set(f.get("locals", {}))
            reads = {x.id for x in _own(node) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)
                     and x.lineno in wit}
            for n in sorted(rlocal - glocal):
                out["local_lost"].append((line, f["name"], n))
                if n in reads and (n in facts.get("names", {}) or n in _BUILTINS):
                    out["local_shadow"].append((line, f["name"], n))
            for n in sorted(glocal - rlocal):
                out["local_spurious"].append((line, f["name"], n))
                if n in reads and (n in facts.get("names", {}) or n in _BUILTINS):
                    out["local_spurious_shadow"].append((line, f["name"], n))
        gdecl = _decls(node)
        for n, (kind, dl) in f.get("decls", {}).items():
            if n not in gdecl:
                out["decl_lost"].append((line, f["name"], f"{kind} {n}"))
    return out
