"""Materialize an executable *ghost repo* from witnessed base lines.

Rules (no ground truth is used here):

* every witnessed line is written verbatim at its original line number, so tracebacks,
  coverage and positional patches line up with the real repository;
* a gap (unwitnessed run of lines) in a Python file is filled according to the tokenizer state
  at the gap: inside brackets or a triple-quoted string it becomes blank lines; in statement
  context it becomes ``raise __GhostGap__(...)`` lines at the indentation the code needs, so
  executing unwitnessed code fails loudly instead of silently doing something invented;
* if the filled file still does not parse, the whole file becomes a stub that raises on import;
* files known to exist but never shown are stubs (``__init__.py`` stubs are empty);
* the file tail after the last witnessed line is filled the same way when the base length is
  known from a window header, and dropped otherwise.
"""

from __future__ import annotations

import ast
import json
import io
import os
import re
import time
import tokenize
from dataclasses import dataclass, field
from typing import Optional

GAP_EXC = "__GhostGap__"
PARTIAL_MANIFEST = ".ghost_partial"  # modules whose top-level code is incomplete, one per line
KNOWN_SIDECAR = ".ghost_known.json"  # per filled file: which line numbers are witnessed code
PARTIAL_DATA_MANIFEST = ".ghost_partial_data"  # non-Python files known only in part
PRELUDE_NAME = "__ghost_gap__"


def _indent(s: str) -> str:
    return s[: len(s) - len(s.lstrip(" \t"))]


def _context(prefix: str) -> tuple[int, bool, list[tuple[int, str]]]:
    """Tokenizer state at the end of ``prefix``: (open bracket depth, inside a triple-quoted
    string, indentation stack as [(width, kind)] where kind is 'def', 'class', 'try' or 'other')."""
    depth = 0
    stack: list[tuple[int, str]] = [(0, "module")]
    pending_kind = "other"
    line_start = True
    n_lines = prefix.count("\n")
    try:
        for tok in tokenize.generate_tokens(io.StringIO(prefix).readline):
            if tok.type == tokenize.OP:
                if tok.string in "([{":
                    depth += 1
                elif tok.string in ")]}":
                    depth = max(0, depth - 1)
            if tok.type in (tokenize.NEWLINE,):
                line_start = True
                continue
            if tok.type == tokenize.INDENT:
                stack.append((len(tok.string.expandtabs(8)), pending_kind))
                continue
            if tok.type == tokenize.DEDENT:
                if tok.start[0] > n_lines:  # end-of-input dedents: the block is still open
                    continue
                if len(stack) > 1:
                    stack.pop()
                continue
            if line_start and tok.type == tokenize.NAME:
                if tok.string in ("def", "async"):
                    pending_kind = "def"
                elif tok.string == "class":
                    pending_kind = "class"
                elif tok.string == "try":
                    pending_kind = "try"
                else:
                    pending_kind = "other"
                line_start = False
            elif tok.type not in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
                if line_start and tok.type == tokenize.OP and tok.string == "@":
                    pending_kind = "other"
                line_start = False
    except tokenize.TokenError as ex:
        return depth, "multi-line string" in str(ex), stack
    except (IndentationError, SyntaxError):
        return depth, False, stack
    return depth, False, stack


_COMPOUND = {"def", "class", "if", "elif", "while", "for", "with", "async", "except"}


def _closers(prefix: str) -> str:
    """Text that closes every string and bracket still open at the end of ``prefix`` (and adds the
    colon when they were opened by a compound statement's header, e.g. a multi-line ``def f(``)."""
    brackets: list[str] = []
    quote = ""
    stmt_kw = None
    line_start = True
    try:
        for tok in tokenize.generate_tokens(io.StringIO(prefix).readline):
            if tok.type in (tokenize.NEWLINE,):
                line_start = True
                continue
            if tok.type in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
                continue
            if line_start:
                stmt_kw = tok.string if tok.type == tokenize.NAME else None
                line_start = False
            if tok.type == tokenize.OP:
                if tok.string in "([{":
                    brackets.append(tok.string)
                elif tok.string in ")]}" and brackets:
                    brackets.pop()
    except tokenize.TokenError as ex:
        if "string" in str(ex.args[0]) and len(ex.args) > 1 and isinstance(ex.args[1], tuple):
            ln, col = ex.args[1]
            lines = prefix.split("\n")
            line = lines[ln - 1] if 0 < ln <= len(lines) else ""
            best = None
            for q in ('"""', "'''"):
                i = line.find(q)
                while i != -1:
                    if best is None or abs(i - col) < abs(best[0] - col):
                        best = (i, q)
                    i = line.find(q, i + 1)
            quote = best[1] if best else '"""'
    except (IndentationError, SyntaxError):
        pass
    pairs = {"(": ")", "[": "]", "{": "}"}
    out = quote + "".join(pairs[b] for b in reversed(brackets))
    if brackets and stmt_kw in _COMPOUND:
        out += ":" + (" pass" if stmt_kw == "class" else f" raise {GAP_EXC}(0)")
    return out


def _ind(width: int) -> str:
    """Indentation of ``width`` columns in the style of the file being built (tabs or spaces):
    Python rejects a block that mixes the two."""
    if _FILL_FLAGS.get("tabs"):
        return "\t" * (width // 8) + " " * (width % 8)
    return " " * width


def _unit() -> int:
    return 8 if _FILL_FLAGS.get("tabs") else 4


def _width(s: str) -> int:
    return len(_indent(s).expandtabs(8))


def _code(line: str) -> str:
    """The line without a trailing comment (quote-aware), right-stripped."""
    q = None
    i = 0
    while i < len(line):
        ch = line[i]
        if q:
            if ch == "\\":
                i += 2
                continue
            if line.startswith(q, i):
                i += len(q)
                q = None
                continue
        elif ch in "'\"":
            q = line[i : i + 3] if line[i : i + 3] in ("\"\"\"", "\'\'\'") else ch
            i += len(q)
            continue
        elif ch == "#":
            return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _opens_block(line: str) -> bool:
    return _code(line).endswith(":")


_CLAUSE_RE = re.compile(r"^(elif|else|except|finally)\b")
_CODE_RE = re.compile(r"^\s*(def |async def |class |@\w|import |from \S+ import |return\b|raise\b|"
                      r"if .*:\s*$|for .*:\s*$|while .*:\s*$|try:|with .*:\s*$|elif .*:|else:|except\b.*:|finally:)")


def _clause_kw(line: Optional[str]) -> Optional[str]:
    if line is None:
        return None
    m = _CLAUSE_RE.match(line.lstrip())
    return m.group(1) if m else None


def _logical_last(lines: list[str]) -> Optional[str]:
    for ln in reversed(lines):
        st = ln.strip()
        if st and not st.startswith("#"):
            return ln
    return None


def _levels_ahead(base: int, target: int, ahead: list[str]) -> list[tuple[int, str]]:
    """Block levels strictly between ``base`` and ``target`` that the witnessed lines after a gap
    use before returning to ``base`` or shallower: [(width, opener)], shallowest first.

    After ``for el in xs:`` a gap followed by a line 8 columns deeper and then by an ``else:``
    4 columns deeper means the gap held an ``if`` header at that middle level. Without it the
    witnessed lines cannot be placed and repair would throw them away."""
    found: dict[int, str] = {}
    text = ""
    for ln in ahead:
        depth, in_str, _ = _context(text) if text else (0, False, [])
        text += ln + "\n"
        st = ln.strip()
        if in_str or depth > 0 or not st or st.startswith("#"):
            continue
        w = _width(ln)
        if w <= base:
            break
        if w < target and w not in found:
            kw = _clause_kw(ln)
            found[w] = "try:" if kw in ("except", "finally") else None
    return [(w, found[w]) for w in sorted(found)]


def _first_shallower(ahead: list[str], target: int) -> tuple[Optional[int], Optional[str]]:
    """Width and clause keyword of the first witnessed statement after a gap that is shallower
    than ``target`` (the width of the gap's next statement)."""
    text = ""
    for ln in ahead:
        depth, in_str, _ = _context(text) if text else (0, False, [])
        text += ln + "\n"
        st = ln.strip()
        if in_str or depth > 0 or not st or st.startswith("#"):
            continue
        w = _width(ln)
        if w < target:
            return w, _clause_kw(ln)
    return None, None


def _openers(levels: list[tuple[int, str]], lineno: int) -> list[str]:
    return [_ind(w) + (op or f"if {PRELUDE_NAME}({lineno}):") for w, op in levels]


def _try_closers(stack: list[tuple[int, str]], w: int) -> list[str]:
    """``finally`` clauses for every open ``try`` block deeper than width ``w`` (innermost first):
    a gap that leaves such a block must have held its except/finally clause."""
    out = []
    for i in range(len(stack) - 1, 0, -1):
        wi, ki = stack[i]
        if wi <= w:
            break
        if ki == "try":
            out.append(f"{_ind(stack[i - 1][0])}finally:")
            out.append(f"{_ind(wi)}pass")
    return out


def _gap_fill(prev_lines: list[str], next_line: Optional[str], n: int, lineno: int,
              ahead: Optional[list[str]] = None, eof: bool = False) -> list[str]:
    """Fill ``n`` unwitnessed lines after ``prev_lines`` and before ``next_line`` (``ahead``: the
    witnessed lines that follow the gap, ``next_line`` first; ``eof``: nothing but blank lines and
    comments follows them)."""
    if n <= 0:
        return []
    prefix = "\n".join(prev_lines) + ("\n" if prev_lines else "")
    depth, in_str, stack = _context(prefix)
    if in_str or depth > 0:
        if next_line is None or (in_str and depth == 0 and _CODE_RE.match(next_line)):
            # a gap that starts inside a string or brackets and is followed by the end of the file
            # or by what is plainly a statement: close them first, then fill the rest
            first = _closers(prefix)
            if first:
                return [first] + _gap_fill(prev_lines + [first], next_line, n - 1, lineno + 1, ahead, eof)
        return [""] * n
    last = _logical_last(prev_lines)
    # the next witnessed *statement* decides the structure; blank lines and comments do not
    cand = ahead if ahead is not None else ([next_line] if next_line is not None else [])
    sig = next((ln for ln in cand if ln.strip() and not ln.lstrip().startswith("#")), None)
    target = _width(sig) if sig is not None else None
    at_eof = next_line is None or (sig is None and eof)
    if at_eof:
        _FILL_FLAGS["module_gap"] = True  # an unknown tail may hold top-level definitions
    widths = [w for w, _ in stack]
    in_func = any(k == "def" for _, k in stack)

    def body(width: int, kind_in_func: bool, k0: int, count: int, need_stmt: bool) -> list[str]:
        sp = _ind(width)
        if not kind_in_func and count and not any(k in ("def", "class") for wd, k in stack[1:] if wd <= width):
            _FILL_FLAGS["module_gap"] = True  # unknown module-scope statements: names may be missing
        if kind_in_func:
            return [f"{sp}raise {GAP_EXC}({lineno + k0 + k})" for k in range(count)]
        out = [""] * count
        if need_stmt and count:
            out[0] = f"{sp}pass"
        return out

    # a decorator waiting for its def/class
    if last is not None and last.lstrip().startswith("@") and not _opens_block(last):
        sp = _indent(last)
        first = f"{sp}def __ghost_fn_{lineno}__(*a, **k): raise {GAP_EXC}({lineno})"
        return [first] + _gap_fill(prev_lines + [first], next_line, n - 1, lineno + 1, ahead, eof)

    if last is not None and _opens_block(last):
        opener = last.lstrip()
        okind = "def" if opener.startswith(("def ", "async def ")) else ("class" if opener.startswith("class ") else "other")
        bw = target if (target is not None and target > _width(last)) else _width(last) + _unit()
        func = okind == "def" or (okind != "class" and in_func)
        if target is not None and target > _width(last) and ahead:
            levels = _levels_ahead(_width(last), target, ahead)
            if levels and len(levels) <= n:
                # the body of ``last`` sits at the shallowest level and the gap held the headers
                # of the blocks the witnessed lines are nested in
                return _openers(levels, lineno) + body(target, func, len(levels), n - len(levels), need_stmt=False)
        return body(bw, func, 0, n, need_stmt=True)

    # the next witnessed line continues a compound statement (elif/else/except/finally): the gap
    # belongs to the body of the preceding branch, never to the clause's own level
    clause = _clause_kw(sig)
    if clause and target is not None:
        deeper = [w for w in widths if w > target]
        if deeper:
            w = min(deeper)
            func = any(k == "def" and wd <= w for wd, k in stack[1:])
            return body(w, func, 0, n, need_stmt=False)
        sp = _ind(target)
        if clause in ("except", "finally"):
            if n == 1:
                return [f"{sp}try: raise {GAP_EXC}({lineno})"]
            return [f"{sp}try:"] + body(target + _unit(), True, 1, n - 1, need_stmt=False)
        if n == 1:
            return [f"{sp}if __ghost_gap__({lineno}): pass"]
        return [f"{sp}if __ghost_gap__({lineno}):"] + body(target + _unit(), True, 1, n - 1, need_stmt=False)

    cur = widths[-1]
    if target is not None and target <= cur and ahead:
        # A clause (else/elif/except/finally) further on, shallower than the gap's next statement,
        # needs a header at its own width. It may be a witnessed one before the gap, or an
        # unwitnessed one inside the gap: after ``if a: continue`` a gap, then ``x()`` and
        # ``else:``, the gap may hold the ``if`` that the else belongs to. Pairing the clause with
        # the witnessed header would silently send the other branch's cases down the wrong path,
        # so the gap holds a header that raises when reached: every path through the gap is loud.
        wc, ckw = _first_shallower(ahead, target)
        if (ckw in ("else", "elif", "except", "finally") and wc is not None and wc in widths
                and any(k == "def" and wd <= wc for wd, k in stack[1:])):
            op = "try:" if ckw in ("except", "finally") else f"if {PRELUDE_NAME}({lineno}):"
            head = [f"{_ind(cur)}raise {GAP_EXC}({lineno})"] if n >= 2 and cur > wc else []
            return head + [_ind(wc) + op] + body(target, True, len(head) + 1, n - len(head) - 1,
                                                  need_stmt=False)
    if target is None or target <= cur:
        w = target if (target is not None and target in widths) else cur
        func = in_func if w > 0 else False
        closing = _try_closers(stack, w if target is not None else -1) if (target is not None or at_eof) else []
        head: list[str] = []
        if w < cur or (target is None and closing):
            # dedenting: are we still inside a function at width w?
            func = any(k == "def" and wd <= w for wd, k in stack[1:]) or any(
                k == "def" and wd < w for wd, k in stack)
            if any(k == "def" and wd <= cur for wd, k in stack[1:]):
                # the rest of the block we leave is unwitnessed code that would run: end the block
                # with a raise, so a function whose tail was never seen cannot silently return
                head = [f"{_ind(cur)}raise {GAP_EXC}({lineno})"]
        if closing and len(head) + len(closing) <= n:
            if target is None:  # end of file: fill, then close the open try blocks
                fill = body(cur, in_func, len(head), n - len(head) - len(closing), need_stmt=False)
                return head + fill + closing
            return head + closing + body(w, func, len(head) + len(closing), n - len(head) - len(closing), need_stmt=False)
        if head:
            return head + body(w, func, 1, n - 1, need_stmt=False)
        return body(w, func, 0, n, need_stmt=False)
    # the next witnessed line is deeper than any open block: its opener is in the gap
    head_op = None
    text = ""
    for ln in ahead or []:  # an except/finally back at this level means the gap held a try
        depth, in_str, _ = _context(text) if text else (0, False, [])
        text += ln + "\n"
        if in_str or depth > 0 or not ln.strip() or ln.strip().startswith("#"):
            continue
        if _width(ln) <= cur:
            if _width(ln) == cur and _clause_kw(ln) in ("except", "finally"):
                head_op = "try:"
            break
    levels = [(cur, head_op)] + (_levels_ahead(cur, target, ahead) if ahead else [])
    if len(levels) > n:
        levels = levels[:1]
    return _openers(levels, lineno) + body(target, True, len(levels), n - len(levels), need_stmt=False)


@dataclass
class GhostFile:
    path: str
    text: str
    kind: str  # exact | filled | stub | init_stub | nonpy
    witnessed: int = 0
    total: Optional[int] = None
    kept: int = 0  # witnessed lines that survived repair
    module_gap: bool = False  # top-level statements are missing: module names may be undefined
    kept_lines: Optional[list] = None  # witnessed line numbers that survived repair (filled files)


_FILL_FLAGS: dict[str, bool] = {}


def _assemble(lines: dict[int, str], total: Optional[int]) -> list[str]:
    _FILL_FLAGS.clear()
    if any(t.startswith("\t") for t in lines.values()):
        _FILL_FLAGS["tabs"] = True
    last = max(lines)
    end = max(total or 0, last) if total is not None else last
    out: list[str] = []
    k = 1
    while k <= end:
        if k in lines:
            out.append(lines[k])
            k += 1
            continue
        j = k
        while j <= end and j not in lines:
            j += 1
        nxt = lines.get(j) if j <= end else None
        ahead = []
        i = j
        while i <= end and i in lines and len(ahead) < 80:
            ahead.append(lines[i])
            i += 1
        out.extend(_gap_fill(out, nxt, j - k, k, ahead, eof=i > end))
        k = j
    if total is None:
        # the file's length was never seen: whatever follows the last witnessed line is unknown, so
        # a function cut there must not fall off its end and return None
        out.extend(_gap_fill(out, None, 1, end + 1))
    # a file whose known content ends inside a string or brackets: close them past the end, where
    # no witnessed line can be displaced
    depth, in_str, _ = _context("\n".join(out) + "\n")
    if in_str or depth > 0:
        tail = _closers("\n".join(out) + "\n")
        if tail:
            out.append(tail)
    depth, in_str, stack = _context("\n".join(out) + "\n")
    if not in_str and depth == 0:
        out.extend(_try_closers(stack, -1))
    return out


def _segments(keys: list[int]) -> list[tuple[int, int]]:
    segs = []
    for k in keys:
        if segs and k == segs[-1][1] + 1:
            segs[-1] = (segs[-1][0], k)
        else:
            segs.append((k, k))
    return segs


MAX_REPAIRS = 400
REPAIR_SECONDS = 20.0


def build_python_file(lines: dict[int, str], total: Optional[int]) -> tuple[Optional[str], str]:
    """Return (source, kind) for a partially witnessed Python file, or (None, 'stub').

    Witnessed lines are kept verbatim at their line numbers. When the assembled file does not
    parse (typically a window that starts inside a string or bracket, or inside a block whose
    opener was never witnessed), the first line of the offending witnessed segment is *demoted*
    to a gap and the file is rebuilt; ``build_python_file.last_kept`` records how many
    witnessed lines survived.
    """
    build_python_file.last_kept = 0
    build_python_file.last_module_gap = False
    build_python_file.last_kept_lines = None
    if not lines:
        return None, "stub"
    if total is not None and len(lines) == total and all(k in lines for k in range(1, total + 1)):
        src = "\n".join(lines[k] for k in range(1, total + 1)) + "\n"
        try:
            ast.parse(src)
        except (SyntaxError, ValueError, RecursionError):
            return None, "stub"  # the real file itself does not parse (e.g. Python 2)
        build_python_file.last_kept = len(lines)
        return src, "exact"
    wit = dict(lines)
    t0 = time.monotonic()
    strikes: dict[tuple[int, int], int] = {}
    for _ in range(MAX_REPAIRS):
        if not wit or time.monotonic() - t0 > REPAIR_SECONDS:
            return None, "stub"
        out = _assemble(wit, total)
        src = "\n".join(out) + "\n"
        try:
            ast.parse(src)
            build_python_file.last_kept = len(wit)
            build_python_file.last_module_gap = bool(_FILL_FLAGS.get("module_gap"))
            build_python_file.last_kept_lines = sorted(wit)
            return src, "filled"
        except (SyntaxError, ValueError, RecursionError) as ex:
            L = getattr(ex, "lineno", None) or len(out)
            msg = str(getattr(ex, "msg", ex))
        keys = sorted(wit)
        segs = _segments(keys)
        # the segment containing L, else the next segment after the gap at L, else the last one
        target = None
        for a, b in segs:
            if a <= L <= b:
                target = (a, b)
                break
        if target is None:
            later = [sg for sg in segs if sg[0] > L]
            earlier = [sg for sg in segs if sg[1] < L]
            target = later[0] if later else earlier[-1]
        if L in wit and ("unterminated" in msg or "never closed" in msg) and L != target[0]:
            del wit[L]  # an opener whose closer was never witnessed
            continue
        # demote from the segment's start, in growing chunks when the same segment keeps failing
        k = strikes.get(target[0], 0)
        n_drop = min(2 ** k, target[1] - target[0] + 1)
        for j in range(target[0], target[0] + n_drop):
            wit.pop(j, None)
        if target[0] + n_drop <= target[1]:
            strikes[target[0] + n_drop] = k + 1
    return None, "stub"


build_python_file.last_kept = 0
build_python_file.last_module_gap = False
build_python_file.last_kept_lines = None


STUB_SRC = "__ghost_missing__(__name__)\n"

# Every way a reconstruction can run into knowledge it does not have is logged (GHOST_HIT_LOG), so a
# grader can tell "the environment does not know" apart from "the patch is wrong" and abstain.

# Names a partial module never got. A module whose top-level code has unwitnessed gaps may lack
# names the real module defines; looking one up then fails as an ImportError, AttributeError or
# NameError that looks like an ordinary bug. For the modules listed in PARTIAL_MANIFEST the
# import system pre-seeds a module __getattr__ (PEP 562: attribute access and from-imports) and a
# builtins mapping whose __missing__ notes global-name misses, so these faults are logged as
# "undef" hits instead of passing for a wrong patch.
_PARTIAL_HOOKS = """
def _ghost_partial_set():
    try:
        with open(_gos.path.join(_ghost_root, ".ghost_partial")) as fh:
            return {_gos.path.realpath(_gos.path.join(_ghost_root, ln.strip())) for ln in fh if ln.strip()}
    except Exception:
        return set()
_ghost_partial = _ghost_partial_set() if _ghost_root else set()
class _GhostBuiltins(dict):
    __slots__ = ("_where",)
    def __missing__(self, key):
        v = builtins.__dict__.get(key, _ghost_partial)
        if v is not _ghost_partial:
            return v
        _ghost_note("undef", self._where + ":" + str(key))
        raise KeyError(key)
_GHOST_EXPORTS = ("__all__", "__version__", "__version_info__", "__author__", "__email__",
                  "__license__", "__copyright__", "__title__", "__description__", "__url__")
def _ghost_getattr(modname, where, pkgdir):
    # a star-import of a module without __all__ looks it up here first: logged, since the module
    # may define names the reconstruction does not have
    def __getattr__(name):
        if not (name.startswith("__") and name.endswith("__")) or name in _GHOST_EXPORTS:
            sub = pkgdir and (_gos.path.exists(_gos.path.join(pkgdir, name + ".py"))
                              or _gos.path.isdir(_gos.path.join(pkgdir, name)))
            if not sub:
                _ghost_note("undef", where + "." + name)
        raise AttributeError("module " + repr(modname) + " has no attribute " + repr(name))
    return __getattr__
class _GhostPartialLoader:
    def __init__(self, inner, where):
        self._inner = inner
        self._where = where
    def create_module(self, spec):
        return self._inner.create_module(spec)
    def exec_module(self, module):
        d = module.__dict__
        b = _GhostBuiltins(builtins.__dict__)
        b._where = self._where
        d["__builtins__"] = b
        origin = getattr(module, "__file__", None) or ""
        pkgdir = _gos.path.dirname(origin) if origin.endswith("__init__.py") else None
        d["__getattr__"] = _ghost_getattr(module.__name__, self._where, pkgdir)
        return self._inner.exec_module(module)
    def __getattr__(self, name):
        return getattr(self._inner, name)
class _GhostPartialFinder:
    @classmethod
    def find_spec(cls, name, path=None, target=None):
        for f in _gsys.meta_path:
            if f is cls or f is _GhostMissingFinder or not hasattr(f, "find_spec"):
                continue
            try:
                spec = f.find_spec(name, path, target)
            except Exception:
                continue
            if spec is None:
                continue
            o = spec.origin
            if o and spec.loader is not None and _gos.path.realpath(o) in _ghost_partial:
                spec.loader = _GhostPartialLoader(spec.loader, _gos.path.relpath(o, _ghost_root))
            return spec
        return None
if _ghost_partial:
    _gsys.meta_path.insert(0, _GhostPartialFinder)
# Data the reconstruction does not fully know. Reading a non-Python file that the ghost has only in
# part ("datagap"), or a file under the repository that the ghost does not have at all ("nofile"),
# is logged: such a read can fail or return wrong content that looks like an ordinary bug.
_ghost_data_manifest = _gos.path.join(_ghost_root, ".ghost_partial_data") if _ghost_root else None
if _ghost_data_manifest and _gos.path.exists(_ghost_data_manifest):
    try:
        with open(_ghost_data_manifest) as _gfh:
            _ghost_data = {_gos.path.realpath(_gos.path.join(_ghost_root, _ln.rstrip("\\n")))
                           for _ln in _gfh if _ln.strip()}
    except Exception:
        _ghost_data = set()
    _ghost_rootp = tuple({_gos.path.abspath(_ghost_root) + _gos.sep, _gos.path.realpath(_ghost_root) + _gos.sep})
    def _ghost_open_hook(ev, args):
        if ev != "open" or not args:
            return
        try:
            mode = args[1] if len(args) > 1 else "r"
            flags = args[2] if len(args) > 2 else 0
            if isinstance(mode, str):
                if not mode.startswith("r"):
                    return
            elif not (mode is None and isinstance(flags, int) and (flags & 3) == 0
                      and not flags & getattr(_gos, "O_CREAT", 64)):
                return
            p = args[0]
            if isinstance(p, int):
                return
            path = _gos.path.abspath(_gos.fsdecode(_gos.fspath(p)))
            for r in _ghost_rootp:
                if path.startswith(r):
                    rel = path[len(r):]
                    break
            else:
                return
            parts = rel.split(_gos.sep)
            if (parts[-1].endswith((".py", ".pyc")) or "__pycache__" in parts
                    or any(x in ("tests", "test", "testing") for x in parts[:-1])):
                return
            if _gos.path.realpath(path) in _ghost_data:
                _ghost_note("datagap", rel)
            elif not _gos.path.exists(path):
                _ghost_note("nofile", rel)
        except Exception:
            pass
    _gsys.addaudithook(_ghost_open_hook)
"""


SITECUSTOMIZE = f'''import builtins, os as _gos, sys as _gsys
_ghost_log = _gos.environ.get("GHOST_HIT_LOG")
_ghost_root = _gos.environ.get("GHOST_ROOT")
def _ghost_note(kind, what):
    if _ghost_log:
        try:
            with open(_ghost_log, "a") as fh:
                fh.write(kind + " " + str(what) + "\\n")
        except Exception:
            pass
class {GAP_EXC}(BaseException):
    """Raised when code that the trace never witnessed is executed in a ghost repo.

    A BaseException, so ``except Exception`` handlers and ``pytest.raises(Exception)`` cannot
    swallow it and turn missing code into a silent pass."""
    def __init__(self, *args):
        super().__init__(*args)
        try:
            f = _gsys._getframe(1)
            _ghost_note("gap", f.f_code.co_filename + ":" + str(f.f_lineno))
        except Exception:
            _ghost_note("gap", "?")
def {PRELUDE_NAME}(n):
    raise {GAP_EXC}(n)
def __ghost_missing__(name):
    _ghost_note("stub", name)
    raise ImportError("ghost repo: module " + str(name) + " was never witnessed in the trace")
class _GhostMissingFinder:
    """Last on sys.meta_path: consulted only when no other finder can import a name. Notes
    imports that fail under a package directory the reconstruction has."""
    @staticmethod
    def find_spec(name, path=None, target=None):
        parts = name.split(".")
        if _ghost_root and "." in name and not any(
                x in ("tests", "test", "testing", "conftest") or x.startswith("test_") for x in parts):
            # test modules are copied whole into every reconstruction: a missing one is really missing
            top = parts[0]
            for base in (_ghost_root, _gos.path.join(_ghost_root, "src")):
                if _gos.path.isdir(_gos.path.join(base, top)):
                    _ghost_note("nomodule", name)
                    break
        return None
builtins.{GAP_EXC} = {GAP_EXC}
builtins.{PRELUDE_NAME} = {PRELUDE_NAME}
builtins.__ghost_missing__ = __ghost_missing__
_gsys.meta_path.append(_GhostMissingFinder)
''' + _PARTIAL_HOOKS


@dataclass
class GhostRepo:
    files: dict[str, GhostFile] = field(default_factory=dict)

    @staticmethod
    def from_world(lines: dict[str, dict[int, str]], lengths: dict[str, int], exists: set[str]) -> "GhostRepo":
        g = GhostRepo()
        for path, d in lines.items():
            total = lengths.get(path)
            kept = len(d)
            module_gap = False
            kept_lines = None
            if path.endswith(".py") and total == 0:
                src, kind = "", "exact"  # a file known to be empty (e.g. a Django models.py)
            elif path.endswith(".py"):
                src, kind = build_python_file(d, total)
                kept = build_python_file.last_kept
                module_gap = build_python_file.last_module_gap
                kept_lines = build_python_file.last_kept_lines
                if src is None:
                    src = "" if path.endswith("__init__.py") else STUB_SRC
                    kind = "init_stub" if path.endswith("__init__.py") else "stub"
                    module_gap = kind == "init_stub"
            else:
                n = max(total or 0, max(d) if d else 0)
                src = "\n".join(d.get(k, "") for k in range(1, n + 1)) + ("\n" if n else "")
                kind = "nonpy"
            g.files[path] = GhostFile(path, src, kind, witnessed=len(d), total=total, kept=kept,
                                      module_gap=kind in ("filled", "init_stub") and module_gap,
                                      kept_lines=kept_lines if kind == "filled" else None)
        for path in exists:
            if path in g.files or not path.endswith(".py"):
                continue
            if path.endswith("__init__.py"):
                # known to exist, never seen: empty, but its names are unknown (re-exports, __all__,
                # __version__), so lookups of names it lacks are logged like a partial module's
                g.files[path] = GhostFile(path, "", "init_stub", module_gap=True)
            else:
                g.files[path] = GhostFile(path, STUB_SRC, "stub")
        # every package directory that holds a ghost .py file gets an __init__.py if one was
        # witnessed to exist; otherwise leave it as a namespace package
        return g

    def write(self, root: str) -> None:
        os.makedirs(root, exist_ok=True)
        for path, gf in sorted(self.files.items()):
            dst = os.path.join(root, path)
            try:
                os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
                with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
                    fh.write(gf.text)
            except OSError:  # a witnessed "file" that collides with a directory, etc.
                continue
        partial = sorted(p for p, gf in self.files.items() if gf.module_gap)
        with open(os.path.join(root, PARTIAL_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p in partial))
        partial_data = sorted(p for p, gf in self.files.items()
                              if gf.kind == "nonpy" and (gf.total is None or gf.witnessed < gf.total))
        with open(os.path.join(root, PARTIAL_DATA_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p in partial_data))
        known = {p: {"kept": gf.kept_lines, "total": gf.total}
                 for p, gf in self.files.items() if gf.kind == "filled" and gf.kept_lines is not None}
        with open(os.path.join(root, KNOWN_SIDECAR), "w") as fh:
            json.dump(known, fh)

    def summary(self) -> dict:
        kinds: dict[str, int] = {}
        for gf in self.files.values():
            kinds[gf.kind] = kinds.get(gf.kind, 0) + 1
        return kinds


def positional_apply(text: str, patch_hunks: list[tuple[int, int, list[str]]]) -> str:
    """Apply hunks (old_start, old_len, new_lines) by position, bottom-up."""
    lines = text.split("\n")
    trailing = lines and lines[-1] == ""
    if trailing:
        lines = lines[:-1]
    for start, length, new in sorted(patch_hunks, key=lambda h: -h[0]):
        s = start - 1 if length > 0 else start  # old_len 0: insert after line `start`
        while len(lines) < s + length:
            lines.append("")
        lines[s : s + length] = new
    return "\n".join(lines) + ("\n" if trailing or lines else "")


HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)\s*$")


def split_patch(patch: str) -> dict[str, dict]:
    """{path: {'new': bool, 'deleted': bool, 'hunks': [(old_start, old_len, new_lines)]}}"""
    out: dict[str, dict] = {}
    cur = None
    rem_old = rem_new = 0
    hunk = None
    for ln in (patch or "").split("\n"):
        m = FILE_RE.match(ln)
        if m:
            cur = {"new": False, "deleted": False, "hunks": [], "path": m.group(2)}
            out[m.group(1)] = cur
            rem_old = rem_new = 0
            continue
        if cur is None:
            continue
        m = HUNK_RE.match(ln)
        if m:
            old = int(m.group(1))
            rem_old = int(m.group(2)) if m.group(2) is not None else 1
            rem_new = int(m.group(4)) if m.group(4) is not None else 1
            hunk = (old, rem_old, [])
            cur["hunks"].append(hunk)
            continue
        if rem_old <= 0 and rem_new <= 0:
            if ln.startswith("new file mode"):
                cur["new"] = True
            elif ln.startswith("deleted file mode"):
                cur["deleted"] = True
            continue
        if ln.startswith("\\"):
            continue
        if ln.startswith("-"):
            rem_old -= 1
        elif ln.startswith("+"):
            hunk[2].append(ln[1:])
            rem_new -= 1
        else:
            hunk[2].append(ln[1:] if ln.startswith(" ") else ln)
            rem_old -= 1
            rem_new -= 1
    return out


def apply_patch_to_dir(root: str, patch: str) -> list[str]:
    """Apply a unified diff to a directory by position. Returns the paths it wrote."""
    wrote = []
    for old_path, info in split_patch(patch).items():
        dst = os.path.join(root, info["path"])
        if info["deleted"]:
            if os.path.exists(dst):
                os.remove(dst)
            continue
        if info["new"] or not os.path.exists(os.path.join(root, old_path)):
            text = ""
        else:
            with open(os.path.join(root, old_path), encoding="utf-8") as fh:
                text = fh.read()
        new = positional_apply(text, info["hunks"]) if info["hunks"] else text
        os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(new)
        wrote.append(info["path"])
    return wrote


def split_patch_ops(patch: str) -> dict[str, dict]:
    """{old_path: {'path', 'new', 'deleted', 'hunks': [(old_start, old_len, [(op, text)])]}}

    Unlike :func:`split_patch`, each hunk keeps its operations, so a patch can be applied as
    *edits only*: context lines are taken from the target file, not from the patch. Applying a
    patch written against the real file to a ghost must not smuggle the patch's context lines
    (real code the ghost never witnessed) into the ghost."""
    out: dict[str, dict] = {}
    cur = None
    rem_old = rem_new = 0
    for ln in (patch or "").split("\n"):
        m = FILE_RE.match(ln)
        if m:
            cur = {"new": False, "deleted": False, "hunks": [], "path": m.group(2)}
            out[m.group(1)] = cur
            rem_old = rem_new = 0
            continue
        if cur is None:
            continue
        m = HUNK_RE.match(ln)
        if m:
            rem_old = int(m.group(2)) if m.group(2) is not None else 1
            rem_new = int(m.group(4)) if m.group(4) is not None else 1
            cur["hunks"].append((int(m.group(1)), rem_old, []))
            continue
        if rem_old <= 0 and rem_new <= 0:
            if ln.startswith("new file mode"):
                cur["new"] = True
            elif ln.startswith("deleted file mode"):
                cur["deleted"] = True
            continue
        if ln.startswith("\\"):
            continue
        ops = cur["hunks"][-1][2]
        if ln.startswith("-"):
            ops.append(("-", ln[1:]))
            rem_old -= 1
        elif ln.startswith("+"):
            ops.append(("+", ln[1:]))
            rem_new -= 1
        else:
            ops.append((" ", ln[1:] if ln.startswith(" ") else ln))
            rem_old -= 1
            rem_new -= 1
    return out


def apply_edits(text: str, hunks: list[tuple[int, int, list[tuple[str, str]]]]) -> str:
    """Apply hunks by position as edits only: removed lines are deleted and added lines inserted
    at the positions the hunk names; the target's own lines stand in for context lines."""
    lines = text.split("\n")
    trailing = bool(lines) and lines[-1] == ""
    if trailing:
        lines = lines[:-1]
    for start, length, ops in sorted(hunks, key=lambda h: -h[0]):
        s = start - 1 if length > 0 else start  # old_len 0: insert after line `start`
        while len(lines) < s + length:
            lines.append("")
        out: list[str] = []
        i = s
        for op, txt in ops:
            if op == "+":
                out.append(txt)
            elif op == "-":
                i += 1
            else:
                out.append(lines[i])
                i += 1
        lines[s:i] = out
    return "\n".join(lines) + ("\n" if lines else "")


def edit_known(known: dict[int, str], total: int,
               hunks: list[tuple[int, int, list[tuple[str, str]]]]) -> tuple[dict[int, str], int]:
    """Apply hunks by position to what a ghost *knows* of a file (line -> text; absent lines are
    gaps). Added lines become known, removed positions disappear, context positions keep their
    status. Returns the patched knowledge and its length."""
    cells: list[Optional[str]] = [known.get(k) for k in range(1, total + 1)]
    for start, length, ops in sorted(hunks, key=lambda h: -h[0]):
        s0 = start - 1 if length > 0 else start
        while len(cells) < s0 + length:
            cells.append(None)
        out: list[Optional[str]] = []
        i = s0
        for op, txt in ops:
            if op == "+":
                out.append(txt)
            elif op == "-":
                i += 1
            else:
                out.append(cells[i])
                i += 1
        cells[s0:i] = out
    return {k + 1: t for k, t in enumerate(cells) if t is not None}, len(cells)


def apply_patch_edits(root: str, patch: str, skip: frozenset = frozenset()) -> list[str]:
    """Apply a unified diff to a directory as positional edits. Returns the paths it wrote.

    For a ghost file whose witnessed lines are recorded in KNOWN_SIDECAR the patch is applied to
    that knowledge and the file is rebuilt, so the gap filler sees the patched structure: a patch
    that turns a statement into an ``if`` header gets an indented body under it, instead of the
    filler lines that were guessed for the unpatched file."""
    wrote = []
    side_path = os.path.join(root, KNOWN_SIDECAR)
    side: dict = {}
    if os.path.exists(side_path):
        try:
            with open(side_path) as fh:
                side = json.load(fh)
        except (OSError, ValueError):
            side = {}
    partial_path = os.path.join(root, PARTIAL_MANIFEST)
    partial: Optional[set] = None
    for old_path, info in split_patch_ops(patch).items():
        if info["path"] in skip or old_path in skip:
            continue
        dst = os.path.join(root, info["path"])
        entry = side.pop(old_path, None)
        if info["deleted"]:
            if os.path.exists(dst):
                os.remove(dst)
            continue
        src = os.path.join(root, old_path)
        if entry is not None and info["hunks"] and os.path.exists(src):
            with open(src, encoding="utf-8", errors="surrogateescape") as fh:
                glines = fh.read().split("\n")
            total = entry.get("total") or len(glines)
            known = {k: glines[k - 1] for k in entry["kept"] if 1 <= k <= len(glines)}
            new_known, new_total = edit_known(known, total, info["hunks"])
            built, kind = build_python_file(new_known, new_total) if new_known else (None, "stub")
            if built is not None:
                if old_path != info["path"] and os.path.exists(src):
                    os.remove(src)
                os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
                with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
                    fh.write(built)
                if kind == "filled":
                    side[info["path"]] = {"kept": build_python_file.last_kept_lines, "total": new_total}
                if partial is None:
                    try:
                        with open(partial_path) as fh:
                            partial = {ln.strip() for ln in fh if ln.strip()}
                    except OSError:
                        partial = set()
                partial.discard(old_path)
                if kind == "filled" and build_python_file.last_module_gap:
                    partial.add(info["path"])
                wrote.append(info["path"])
                continue
    for old_path, info in split_patch_ops(patch).items():
        if info["path"] in skip or old_path in skip or info["path"] in wrote or info["deleted"]:
            continue
        dst = os.path.join(root, info["path"])
        src = os.path.join(root, old_path)
        if info["new"] or not os.path.exists(src):
            text = None if (not info["new"] and dst.endswith(".py")) else ""
        else:
            with open(src, encoding="utf-8", errors="surrogateescape") as fh:
                text = fh.read()
        if text is None or (text == STUB_SRC and dst.endswith(".py")):
            # a patch to a module the reconstruction never saw: it stays unknown (and loud), since
            # positional edits on a stub would only produce a fragment of the real file
            new = STUB_SRC
        else:
            new = apply_edits(text, info["hunks"]) if info["hunks"] else text
        if old_path != info["path"] and os.path.exists(src):
            os.remove(src)
        os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
        with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(new)
        wrote.append(info["path"])
    if os.path.exists(side_path):
        with open(side_path, "w") as fh:
            json.dump(side, fh)
    if partial is not None:
        with open(partial_path, "w") as fh:
            fh.write("".join(p + "\n" for p in sorted(partial)))
    return wrote


def line_origins(n_old: int, hunks: list[tuple[int, int, list[tuple[str, str]]]]) -> list[Optional[int]]:
    """For a file of ``n_old`` lines and a patch's hunks, the base line number of every line of
    the patched file (None for lines the patch added)."""
    lines: list[Optional[int]] = list(range(1, n_old + 1))
    for start, length, ops in sorted(hunks, key=lambda h: -h[0]):
        s = start - 1 if length > 0 else start
        while len(lines) < s + length:
            lines.append(None)
        out: list[Optional[int]] = []
        i = s
        for op, _ in ops:
            if op == "+":
                out.append(None)
            elif op == "-":
                i += 1
            else:
                out.append(lines[i])
                i += 1
        lines[s:i] = out
    return lines
