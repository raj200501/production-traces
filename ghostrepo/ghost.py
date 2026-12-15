"""Materialize an executable *ghost repo* from witnessed base lines.

Rules (no ground truth is used here):

* every witnessed line is written verbatim at its original line number, so tracebacks,
  coverage and positional patches line up with the real repository;
* a gap (unwitnessed run of lines) in a Python file is filled according to the tokenizer state
  at the gap: in statement context it becomes ``raise __GhostGap__(...)`` lines at the
  indentation the code needs, so executing unwitnessed code fails loudly instead of silently
  doing something invented; inside brackets or a string its first line becomes a stand-in that
  keeps the statement parseable (``*__ghost_gap__(n),`` in a list or call, ``**...`` in a dict,
  a closed-and-reopened string around it in a string) and raises when evaluated in a function, or, evaluated at
  import, logs a data gap and contributes nothing (``__ghost_datagap__``); blank lines there
  would silently drop list elements, call arguments or text. Gaps inside docstrings stay blank;
* if the filled file still does not parse, the whole file becomes a stub that raises on import;
* files known to exist but never shown are stubs (``__init__.py`` stubs are empty);
* the file tail after the last witnessed line is filled the same way when the base length is
  known from a window header, and dropped otherwise.
"""

from __future__ import annotations

import ast
import json
import io
import keyword
import os
import re
import time
import tokenize
import warnings
from dataclasses import dataclass, field
from typing import Iterable, Optional

GAP_EXC = "__GhostGap__"
PARTIAL_MANIFEST = ".ghost_partial"  # modules whose top-level code is incomplete, one per line
KNOWN_SIDECAR = ".ghost_known.json"  # per filled file: which line numbers are witnessed code
PARTIAL_DATA_MANIFEST = ".ghost_partial_data"  # non-Python files known only in part
UNKNOWN_INIT_MANIFEST = ".ghost_nsdirs"  # package dirs whose __init__.py is unknown
COMPLETE_DIRS_MANIFEST = ".ghost_complete_dirs"  # directories whose every entry the ghost has
PRELUDE_NAME = "__ghost_gap__"
DATAGAP_NAME = "__ghost_datagap__"  # an unwitnessed part of a literal evaluated outside functions


def _unterminated_string(ex: tokenize.TokenError) -> bool:
    """Whether a TokenError means the text ends inside a triple-quoted string (the message
    differs between Python versions, and between plain strings and f-strings)."""
    msg = str(ex.args[0]) if ex.args else ""
    return "multi-line string" in msg or "unterminated triple-quoted" in msg


def _indent(s: str) -> str:
    return s[: len(s) - len(s.lstrip(" \t"))]


def _context(prefix: str) -> tuple[int, bool, list[tuple[int, str]]]:
    """Tokenizer state at the end of ``prefix``: (open bracket depth, inside a triple-quoted
    string, indentation stack as [(width, kind)] where kind is 'def', 'class', 'try' or 'other')."""
    return _context_ex(prefix)[:3]


_MEMO: dict = {}  # repair rebuilds a file many times; most prefixes recur unchanged


def _memo(key, fn):
    if key in _MEMO:
        return _MEMO[key]
    if len(_MEMO) > 50000:
        _MEMO.clear()
    _MEMO[key] = val = fn()
    return val


def _context_ex(prefix: str) -> tuple[int, bool, list[tuple[int, str]], int]:
    """``_context`` plus the line where the logical line still open at the end of ``prefix``
    starts (the line after the last complete statement when none is open)."""
    d, s, st, sl, _ = _memo(("ctx", len(prefix), hash(prefix)), lambda: _context_scan(prefix))
    return d, s, list(st), sl


_OPENER_KW = {"if", "for", "while", "try", "with", "def", "class", "async", "match"}


def _context_scan(prefix: str) -> tuple:
    """Block structure at the end of ``prefix``. Kinds: module, def, class, loop (a for/while
    body), try (a try body), except, tryelse (the else body of a try), finally, other. Also,
    after the four usual values, facts about the last complete logical line: its first two
    tokens, whether it ends with a colon (a header waiting for its body), its width, and the
    kind a body opened after it would have."""
    depth = 0
    stack: list[tuple[int, str]] = [(0, "module")]
    stmt_at: dict[int, Optional[str]] = {}  # width -> the compound statement last started there
    pending_kind = "other"
    n_lines = prefix.count("\n")
    after_nl, stmt_line = 1, None
    first = second = lastsig = None
    cur_w = 0
    info = {"last_first": None, "last_second": None, "last_colon": False, "last_width": None,
            "pending": "other"}

    def kind_of(f, sec, w):
        if f == "def" or (f == "async" and sec == "def"):
            return "def"
        if f == "class":
            return "class"
        if f in ("for", "while") or (f == "async" and sec == "for"):
            return "loop"
        if f in ("try", "except", "finally"):
            return f
        if f == "else":
            return "tryelse" if stmt_at.get(w) == "try" else "other"
        return "other"

    def close_line():
        nonlocal first, second, lastsig
        if first is None:
            return
        if first in _OPENER_KW:
            stmt_at[cur_w] = "for" if (first == "async" and second == "for") else first
        elif first not in ("elif", "else", "except", "finally", "case", "@"):
            stmt_at[cur_w] = None
        info.update(last_first=first, last_second=second, last_colon=lastsig == ":", last_width=cur_w,
                    pending=kind_of(first, second, cur_w))
        first = second = lastsig = None

    try:
        for tok in tokenize.generate_tokens(io.StringIO(prefix).readline):
            tt = tok.type
            if tt == tokenize.OP:
                if tok.string in "([{":
                    depth += 1
                elif tok.string in ")]}":
                    depth = max(0, depth - 1)
            if tt == tokenize.NEWLINE:
                close_line()
                after_nl, stmt_line = tok.start[0] + 1, None
                continue
            if tt == tokenize.INDENT:
                stack.append((len(tok.string.expandtabs(8)), info["pending"]))
                continue
            if tt == tokenize.DEDENT:
                if tok.start[0] > n_lines:  # end-of-input dedents: the block is still open
                    continue
                if len(stack) > 1:
                    stack.pop()
                continue
            if tt in (tokenize.NL, tokenize.COMMENT, tokenize.ENDMARKER):
                continue
            if stmt_line is None:
                stmt_line = tok.start[0]
            if first is None:
                first = tok.string
                cur_w = len(tok.line[:tok.start[1]].expandtabs(8))
            elif second is None:
                second = tok.string
            lastsig = tok.string
    except tokenize.TokenError as ex:
        return depth, _unterminated_string(ex), stack, stmt_line or after_nl, info
    except (IndentationError, SyntaxError):
        return depth, False, stack, stmt_line or after_nl, info
    return depth, False, stack, stmt_line or after_nl, info


def _context_info(prefix: str) -> dict:
    return dict(_memo(("ctx", len(prefix), hash(prefix)), lambda: _context_scan(prefix))[4])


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


def _context_full(prefix: str) -> tuple:
    """(depth, in_str, stack, statement line, facts about the last logical line) at the end of
    ``prefix``; see ``_context_scan``."""
    d, s, st, sl, info = _memo(("ctx", len(prefix), hash(prefix)), lambda: _context_scan(prefix))
    return d, s, list(st), sl, dict(info)


def _run_lines(run: list[str], stop: int) -> Optional[list[tuple[int, int, Optional[str], bool]]]:
    """The logical lines of a run of witnessed lines: [(index in the run, width, clause keyword,
    whether it ends with a colon, opening a block)], up to and including the first one at width
    <= ``stop``. None when the run does not begin at a statement boundary (it closes a bracket
    that it never opened)."""
    out: list = []
    depth, quote, cont, stopping = 0, None, False, False
    last_sig = None
    for i, line in enumerate(run):
        if quote is None and depth == 0 and not cont:
            st = line.strip()
            if st and not st.startswith("#"):
                if out:
                    out[-1] = out[-1][:3] + (last_sig == ":",)
                if stopping:
                    return out
                w = _width(line)
                out.append((i, w, _clause_kw(line), False))
                stopping = w <= stop
        cont = False
        j, n = 0, len(line)
        while j < n:
            ch = line[j]
            if quote is not None:
                if ch == "\\":
                    j += 2
                    continue
                if line.startswith(quote, j):
                    j += len(quote)
                    quote = None
                    continue
                j += 1
                continue
            if ch == "#":
                break
            if ch in "'\"":
                quote = line[j:j + 3] if line[j:j + 3] in ('"""', "\'\'\'") else ch
                j += len(quote)
                last_sig = "str"
                continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
                if depth < 0:
                    return None
            elif ch == "\\" and not line[j + 1:].strip():
                cont = True
            if not ch.isspace() and not (ch == "\\" and cont):
                last_sig = ch
            j += 1
        if quote is not None and len(quote) == 1 and not line.rstrip().endswith("\\"):
            quote = None  # a one-quote string cannot span lines
    if out:
        out[-1] = out[-1][:3] + (last_sig == ":" and quote is None and depth == 0,)
    return out


def _indent_ok(stack: list[int], header: bool, region: list) -> bool:
    """Whether the witnessed logical lines ``region`` can follow, indentation-wise, a line that
    leaves the open block widths ``stack`` (and opens a block, if ``header``)."""
    st = list(stack)
    opens = header
    for x in region:
        w = x[1]
        if opens:
            if w <= st[-1]:
                return False
            st.append(w)
        else:
            while st and st[-1] > w:
                st.pop()
            if not st or st[-1] != w:
                return False
        opens = x[3]
    return True


def _one_line_floor(levels: list[list], region: list, hw: int, need: bool) -> Optional[int]:
    """For a gap of exactly one line: the shallowest width it can sit at, given that the witnessed
    lines on both sides are valid Python. Below that width the gap holds nothing, so blocks there
    keep their witnessed shape. None when no width fits."""
    opened = [lv[0] for lv in levels if not lv[2]]
    if need:
        # the line is the first statement of a body: deeper than its header
        cands = sorted({x[1] for x in region if x[1] > hw} | {hw + _unit()})
        stacks = [(w, opened + [w]) for w in cands]
    else:
        stacks = [(w, [o for o in opened if o <= w]) for w in opened]
    for w, st in stacks:
        if _indent_ok(st, False, region) or _indent_ok(st, True, region):
            return w
    return None


def _trap(w: int, clause: Optional[str], k: int, module: bool = False) -> str:
    """A statement at width ``w`` that raises when reached (logs, outside functions) and that the
    witnessed clause ``clause`` can continue."""
    if clause in ("else", "elif"):
        g = DATAGAP_NAME if module else PRELUDE_NAME
        return f"{_ind(w)}if {g}({k}): pass"
    if clause in ("except", "finally"):
        return f"{_ind(w)}try: pass" if module else f"{_ind(w)}try: raise {GAP_EXC}({k})"
    return f"{_ind(w)}raise {GAP_EXC}({k})"


def _chain(region: list, base: int, k: int,
           module: bool = False) -> list[str]:
    """Headers at width ``base`` and below that the witnessed logical lines ``region`` (the first
    one deeper than ``base``) can sit in. Inside a function the first header raises when reached,
    so nothing in the region runs unless a raise ran first. Outside functions nothing may raise
    at import: the witnessed lines go into a function that is never called, unless a clause that
    follows them shows which header the gap held (``try`` before except/finally)."""
    r, clause = region[0][1], region[0][2]
    later: list = []
    for x in region[1:]:
        later.append(x)
        if x[1] <= base:
            break
    chain = [base] + sorted({x[1] for x in later if base < x[1] < r})
    out: list[str] = []
    for c in chain:
        sib = next((x for x in later if x[1] <= c), None)
        kw = sib[2] if (sib is not None and sib[1] == c) else None
        if kw in ("except", "finally"):
            out.append(f"{_ind(c)}try:")
        elif kw in ("else", "elif") or not module:
            g = DATAGAP_NAME if module else PRELUDE_NAME
            op = "if" if (kw == "elif" or module) else "while"
            out.append(f"{_ind(c)}{op} {g}({k + len(out)}):")
        else:
            out.append(f"{_ind(c)}def __ghost_fn_{k + len(out)}__():")
    if clause:
        out.append(_trap(r, clause, k + len(out), module))
    elif out[-1].endswith("try:"):
        out.append(f"{_ind(r)}pass" if module else f"{_ind(r)}raise {GAP_EXC}({k + len(out)})")
    return out


def _module_close(levels: list[list], run: list[str], first: Optional[tuple], k: int) -> list[str]:
    """Close the module- and class-level blocks that the next witnessed statement ``first``
    leaves (all of them at the end of the file). Nothing here may raise at import; a ``try`` that
    the gap ends gets a handler that logs whatever it would have caught (the unwitnessed lines
    may hold the real handler) and lets it propagate."""
    out: list[str] = []
    r = first[1] if first is not None else -1
    clause = first[2] if first is not None else None
    i = len(levels) - 1
    while i > 0 and levels[i][0] > r:
        w, kd, need = levels[i]
        pw = levels[i - 1][0]
        if need:
            out.append(f"{_ind(w)}pass")
        if kd == "try" and not (pw == r and clause in ("except", "finally")):
            out.append(f"{_ind(pw)}except BaseException: __ghost_reraise__({k + len(out)})")
        i -= 1
    if first is not None and r > levels[i][0]:
        # deeper than every open block: the gap held their header
        sub = _run_lines(run[first[0]:], levels[i][0]) or [first]
        sub = [(x[0] + first[0],) + tuple(x[1:]) for x in sub]
        out += _chain(sub, levels[i][0], k + len(out), module=True)
    return out


def _stmt_fill(prev_lines: list[str], n: int, lineno: int, run: list[str],
               unlimited: bool = False, prof: Optional[list[int]] = None) -> Optional[list[str]]:
    """Fill ``n`` unwitnessed lines that begin at a statement boundary, before the witnessed lines
    ``run`` (up to the next gap; empty at the end of the file). None when the lines needed do not
    fit in ``n`` (unless ``unlimited``): the caller then widens the gap over the next witnessed line.

    Inside a function the fill is sound by construction. The unwitnessed lines may close any of
    the open blocks and open new ones, down to the body of the outermost function, so every
    witnessed line after the gap in that function may sit in a block it does not seem to sit in.
    Hence every path out of the code before the gap passes a raise, and every way into the code
    after it does too: inside the outermost function every open block is closed with a raise
    where falling through it would skip unwitnessed code (loop, function and finally bodies, and
    bodies not begun), every open ``try`` gets a ``finally`` that logs each exit (the gap may hold
    its handlers), and the witnessed lines after the gap sit behind a trap at the function's body
    level.

    Outside functions nothing may raise at import. The fill there rests on an assumption (A1):
    the unwitnessed lines at module and class level hold whole statements that bind names the
    witnessed code does not bind, and do nothing else. Lookups of names that are not there are
    logged by the partial-module hooks.

    ``prof``: the columns where the gap's hidden statements start, when the file's indentation
    profile is known. Nothing hidden then sits shallower than the smallest (the bound that a gap
    of one line otherwise gets from the lines around it), and none at all when it is empty."""
    prefix = "\n".join(prev_lines) + ("\n" if prev_lines else "")
    _, _, stack, _, info = _context_full(prefix)
    if prof is not None and not prof:
        return [""] * n  # blank and comment lines only: nothing runs there
    fill: list[str] = []
    if info["last_first"] == "@" and not info["last_colon"]:
        # a decorator waiting for its def or class: give it a function that raises when called
        fill.append(f"{_ind(info['last_width'])}def __ghost_fn_{lineno}__(*a, **k): raise {GAP_EXC}({lineno})")
    levels = [[w, kd, False] for w, kd in stack]
    hw = info["last_width"] or 0
    if info["last_colon"]:
        levels.append([None, info["pending"], True])  # a header whose body is in the gap
    i_def = next((i for i, lv in enumerate(levels) if lv[1] == "def"), None)
    if i_def is not None:
        h = levels[i_def - 1][0]
        rl = _run_lines(run, h)
        if rl is None:
            return None
        region = [x for x in rl if x[1] > h]
        need = bool(info["last_colon"])
        floor = None
        if prof:
            floor = min(prof)
        elif n == 1 and not unlimited and not (_quote_odd(run, '"""') or _quote_odd(run, "\'\'\'")):
            floor = _one_line_floor(levels, region, hw, need)
        if levels[i_def][0] is None:  # the outermost function's header ends the prefix
            levels[i_def][0] = prof[0] if prof else floor if floor is not None else (
                min(x[1] for x in region) if region else hw + _unit())
        if levels[-1][0] is None:
            levels[-1][0] = prof[0] if prof else floor if floor is not None else hw + _unit()
        b0 = levels[i_def][0]
        if region and region[0][1] < b0:
            return None  # shallower than the body it would belong to: not this function's
        # the guard's level: the function's body, or deeper when the gap is one line that cannot
        # reach further out (nothing hidden can then sit between that level and the body)
        g_i = i_def
        if floor is not None and floor > b0:
            g_i = max(i for i, lv in enumerate(levels) if lv[0] <= floor)
        g = levels[g_i][0]
        for idx in range(len(levels) - 1, g_i, -1):
            w, kd, nd = levels[idx]
            if nd or kd in ("loop", "def", "finally"):
                fill.append(f"{_ind(w)}raise {GAP_EXC}({lineno + len(fill)})")
            if kd in ("try", "except", "tryelse"):
                fill.append(f"{_ind(levels[idx - 1][0])}finally: __ghost_tryexit__({lineno + len(fill)})")
        if g_i > i_def:
            first = region[0] if region else None
            if first is not None and first[1] > g:
                fill += _chain(region, g, lineno + len(fill))
            elif first is not None and first[1] == g:
                fill.append(_trap(g, first[2], lineno + len(fill)))
            else:
                fill.append(f"{_ind(g)}raise {GAP_EXC}({lineno + len(fill)})")
            if len(fill) > n and not unlimited:  # at the end of the file nothing follows to shift
                return None
            return fill + [""] * max(0, n - len(fill))
        if region and region[0][1] > b0:
            fill += _chain(region, b0, lineno + len(fill))
        elif region:
            fill.append(_trap(b0, region[0][2], lineno + len(fill)))
        else:
            fill.append(f"{_ind(b0)}raise {GAP_EXC}({lineno + len(fill)})")
            fill += _module_close(levels[:i_def], run, rl[0] if rl else None, lineno + len(fill))
    else:
        rl = _run_lines(run, 10 ** 9)
        if rl is None:
            return None
        if levels[-1][0] is None:
            r0 = rl[0][1] if rl else None
            levels[-1][0] = prof[0] if prof else r0 if (r0 is not None and r0 > hw) else hw + _unit()
        fill += _module_close(levels, run, rl[0] if rl else None, lineno + len(fill))
    if len(fill) > n and not unlimited:
        return None
    return fill + [""] * max(0, n - len(fill))


def _quote_odd(run: list[str], q: str) -> bool:
    return "\n".join(run).count(q) % 2 == 1


class _Rewind(Exception):
    """A gap inside a statement that no stand-in can fill soundly: the statement joins the gap,
    from the line where it starts."""

    def __init__(self, line: int):
        super().__init__(line)
        self.line = line


_FSTRING_END = getattr(tokenize, "FSTRING_END", None)


def _is_operand_end(tok: Optional[tuple[int, str]]) -> bool:
    """Whether a token can end an operand (so an operator or a comma may follow it)."""
    if tok is None:
        return False
    tt, ts = tok
    if tt == tokenize.NAME:
        return not keyword.iskeyword(ts) or ts in ("True", "False", "None")
    return tt in (tokenize.NUMBER, tokenize.STRING) or tt == _FSTRING_END or ts in (")", "]", "}")


def _bracket_kind(ch: str, last: Optional[tuple[int, str]], prev2: Optional[tuple[int, str]]) -> str:
    """call, sub (subscript), def (parameter list), import (name list) or display."""
    name_before = last is not None and last[0] == tokenize.NAME and not keyword.iskeyword(last[1])
    if ch == "(":
        if name_before and prev2 is not None and prev2[1] == "def":
            return "def"
        if last is not None and last[1] == "import":
            return "import"
        return "call" if _is_operand_end(last) else "display"
    if ch == "[":
        return "sub" if _is_operand_end(last) else "display"
    return "display"


def _tok_state(prefix: str, start_line: int = 1) -> Optional[dict]:
    """Where the end of ``prefix`` sits inside an unfinished statement.

    Returns ``{"stmt", "kw", "last", "opens", "str"}``: the offset of the logical line's first
    token and that token; the last significant token; the brackets still open, outermost first,
    each with its kind, the offset just past its last top-level comma and what the elements
    before that comma imply (dict items, keyword arguments, ``*``/``**`` unpacking, parameter
    defaults); and the open triple-quoted string, if any (offset, quote, prefix letters, and
    whether it is the first token of its logical line, i.e. a bare string statement)."""
    all_lines = prefix.split("\n")
    base = sum(len(ln) + 1 for ln in all_lines[: start_line - 1])  # tokenize from the statement on
    lines = all_lines[start_line - 1:]
    offs = [base]
    for ln in lines:
        offs.append(offs[-1] + len(ln) + 1)

    def at(lc: tuple[int, int]) -> int:
        return offs[lc[0] - 1] + lc[1]

    opens: list[dict] = []
    stmt, kw, last, prev2 = base, None, None, None
    line_start = True
    st_str = None
    try:
        for tok in tokenize.generate_tokens(io.StringIO(prefix[base:]).readline):
            tt, ts = tok.type, tok.string
            if tt in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
                continue
            if tt == tokenize.NEWLINE:
                line_start, opens, last, prev2 = True, [], None, None
                continue
            if line_start:
                stmt, kw, line_start = at(tok.start), ts, False
            if tt == tokenize.OP and ts in ("(", "[", "{"):
                opens.append({"ch": ts, "at": at(tok.start), "kind": _bracket_kind(ts, last, prev2),
                              "comma": None, "before": set(), "cur": set()})
            elif tt == tokenize.OP and ts in (")", "]", "}"):
                if opens:
                    opens.pop()
            elif opens and tt == tokenize.OP:
                o = opens[-1]
                if ts == ",":
                    o["comma"] = at(tok.end)
                    o["before"] |= o["cur"]
                    o["cur"] = set()
                elif ts == ":" and o["ch"] == "{":
                    o["cur"].add("colon")
                elif ts == "=":
                    o["cur"].add("kw")
                elif ts in ("*", "**") and (last is None or last[1] in ("(", "[", "{", ",")):
                    o["cur"].add("dstar" if ts == "**" else "star")
            prev2, last = last, (tt, ts)
    except tokenize.TokenError as ex:
        if _unterminated_string(ex) and len(ex.args) > 1 and isinstance(ex.args[1], tuple):
            ln, col = ex.args[1]
            line = lines[ln - 1] if 0 < ln <= len(lines) else ""
            best = None
            for q in ('"""', "\'\'\'"):
                i = line.find(q)
                while i != -1:
                    if best is None or abs(i - col) < abs(best[0] - col):
                        best = (i, q)
                    i = line.find(q, i + 1)
            if best is None:
                return None
            i, q = best
            j = i
            while j > 0 and line[j - 1] in "rRbBfFuU":
                j -= 1
            st_str = {"at": offs[ln - 1] + j, "quote": q, "letters": line[j:i], "first": line_start}
            if line_start:
                stmt, kw = st_str["at"], None
    except (IndentationError, SyntaxError):
        return None
    return {"stmt": stmt, "kw": kw, "last": last, "opens": opens, "str": st_str}


def _placeholder(o: dict) -> str:
    """Stands in for the complete elements of an open bracket: keeps what a later element must
    be consistent with (a dict's items, keyword arguments, ``**`` unpacking, defaults)."""
    b = o["before"]
    if o["kind"] == "def":
        return ("_p=0, " if "kw" in b else "") + ("*_a, " if "star" in b else "")
    if o["ch"] == "{":
        return "_k: _v, " if ("colon" in b or "dstar" in b) else ("_v, " if b else "")
    if o["kind"] == "call":
        return "**_v, " if "dstar" in b else ("_k=_v, " if "kw" in b else "")
    return ""


def _compressed_head(prefix: str, st: dict) -> Optional[str]:
    """The unfinished statement at the end of ``prefix``, with the complete elements of each open
    bracket replaced by a placeholder: short even inside a literal thousands of lines long."""
    out, cur = [], st["stmt"]
    for o in st["opens"]:
        if o["at"] < cur:
            return None
        out.append(prefix[cur:o["at"] + 1])
        if o["comma"] is not None:
            out.append(_placeholder(o))
            cur = o["comma"]
        else:
            cur = o["at"] + 1
    out.append(prefix[cur:])
    return "".join(out)


def _stmt_parses(head: str, fill: str, ahead: list[str], kw: Optional[str]) -> bool:
    return _stmt_tree(head, fill, ahead, kw) is not None


_LAZY_FIELDS = ((ast.IfExp, ("body", "orelse")), (ast.Lambda, ("body",)), (ast.Assert, ("msg",)),
                (ast.AnnAssign, ("annotation",)), (ast.arg, ("annotation",)),
                (ast.FunctionDef, ("body", "returns")), (ast.AsyncFunctionDef, ("body", "returns")))


def _eager(tree: ast.AST, lineno: int) -> bool:
    """Whether the stand-in for the gap at ``lineno`` is evaluated whenever the statement that
    holds it is: not a later operand of ``and``/``or`` or of a chained comparison, not a branch of
    a conditional expression, not inside a lambda, a comprehension (past its first iterable), an
    assert message, an annotation or a function body. Elsewhere the unwitnessed text could run
    while the stand-in does not."""
    parents: dict = {}
    target = None
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in (PRELUDE_NAME, DATAGAP_NAME) and len(node.args) == 1
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == lineno):
            target = node
    if target is None:
        return False
    child = target
    while child in parents:
        par = parents[child]
        if isinstance(par, ast.BoolOp) and child is not par.values[0]:
            return False
        if isinstance(par, ast.Compare) and any(c is child for c in par.comparators[1:]):
            return False
        if isinstance(par, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            if child is not par.generators[0]:
                return False
        if isinstance(par, ast.comprehension) and child is not par.iter:
            return False
        for typ, fields in _LAZY_FIELDS:
            if isinstance(par, typ):
                for f in fields:
                    v = getattr(par, f, None)
                    if v is child or (isinstance(v, list) and any(x is child for x in v)):
                        return False
        if type(par).__name__ == "match_case" and child is getattr(par, "guard", None):
            return False
        child = par
    return True


def _stmt_tree(head: str, fill: str, ahead: list[str], kw: Optional[str]) -> Optional[ast.Module]:
    """The statement ``head`` + ``fill`` + the witnessed lines that follow, parsed up to where it
    ends (closed past the last witnessed line when it does not end there); None if it does not
    parse."""
    text = head + fill + "\n" + "".join(a + "\n" for a in ahead)
    end_line, colon, last = None, False, None
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.NEWLINE:
                end_line, colon = tok.start[0], last == ":"
                break
            if tok.type not in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
                last = tok.string
    except tokenize.TokenError:
        pass
    except (IndentationError, SyntaxError):
        return None
    if end_line is None:
        stmt = text + _closers(text)
    else:
        stmt = "\n".join(text.split("\n")[:end_line]) + ("\n    pass" if colon else "")
    if kw == "@":
        stmt += "\ndef _f(): pass"
    elif kw == "elif":
        stmt = "if" + stmt[4:]
    elif kw in ("except", "finally"):
        stmt = "try:\n    pass\n" + stmt
    try:
        return ast.parse(stmt)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _loud_candidates(st: dict, g: str, lineno: int) -> list[str]:
    """Stand-ins for an unwitnessed part of a statement, at the tokenizer state ``st``: each
    evaluates ``g`` (which raises or logs) wherever the statement is evaluated, in place of
    blank lines that would silently drop list elements, call arguments or string text."""
    s = st["str"]
    if s is not None:
        if s["first"]:
            return []  # a bare string statement (a docstring): its text changes nothing that runs
        q = s["quote"]
        return [f"{q} + {g} + {s['letters']}{q}"]
    if not st["opens"]:
        return []
    o = st["opens"][-1]
    last = st["last"]
    if o["kind"] == "import" or (last is not None and last[1] == "."):
        # a name it hid is undefined where used: logged, because the module is marked partial
        _FILL_FLAGS["module_gap"] = True
        return []
    if o["kind"] == "def":
        p = f"__ghost_p{lineno}__={g}"
        return [f"{p},", f", {p},", p]
    elems = ([f"*{g}", f"**{g}"] if o["kind"] != "sub" else []) + [g]  # no * in [] before 3.11
    if last is not None and last[0] == tokenize.OP and last[1] in ("(", "[", "{", ","):
        return [f"{e}," for e in elems] + [g, f"{g} +"]
    if _is_operand_end(last):
        joins = [f"+ {g}", f"+ {g} +"] if last[0] == tokenize.STRING else [f"+ {g}"]
        return joins + [f", {e}," for e in elems] + [f"+ {g} +"]
    return [g, f"{g} +", f"{g},"]


def _loud_inside(prefix: str, n: int, lineno: int, func: bool, ahead: Optional[list[str]],
                 close: bool = False, start_line: int = 1) -> Optional[list[str]]:
    """Fill a gap that starts inside brackets or a string with a loud stand-in that keeps the
    statement parseable, then blank lines; with ``close``, one line that also closes what is
    open (for a gap at the end of what is known). None when no stand-in fits."""
    key = ("loud", len(prefix), hash(prefix), n, lineno, func, tuple(ahead or ()), close, start_line)
    out, partial = _memo(key, lambda: _loud_choice(prefix, n, lineno, func, ahead, close, start_line))
    if partial:
        _FILL_FLAGS["module_gap"] = True  # the unwitnessed text may also hold whole statements
    return out


def _loud_choice(prefix: str, n: int, lineno: int, func: bool, ahead: Optional[list[str]],
                 close: bool, start_line: int) -> tuple[Optional[list[str]], bool]:
    st = _tok_state(prefix, start_line)
    if st is None:
        return None, False
    g = f"{PRELUDE_NAME}({lineno})" if func else f"{DATAGAP_NAME}({lineno})"
    cands = _loud_candidates(st, g, lineno)
    if not cands:
        return None, False
    head = _compressed_head(prefix, st)
    if head is None or head.count("\n") > 4000:
        return None, not func
    for c in cands:
        if close:
            if st["str"] is not None:
                c = f"{st['str']['quote']} + {g}"
            c = c + _closers(head + c + "\n")
            tree = _stmt_tree(head, c, [], st["kw"])
            if tree is not None and _eager(tree, lineno):
                return [c], not func
        else:
            tree = _stmt_tree(head, c, ahead or [], st["kw"])
            if tree is not None and _eager(tree, lineno):
                return [c] + [""] * (n - 1), not func
    return None, not func


def _gap_fill(prev_lines: list[str], next_line: Optional[str], n: int, lineno: int,
              ahead: Optional[list[str]] = None, eof: bool = False, run: Optional[list[str]] = None,
              unlimited: bool = False, prof: Optional[list[int]] = None) -> Optional[list[str]]:
    """Fill ``n`` unwitnessed lines after ``prev_lines`` and before ``next_line`` (``ahead``: the
    first witnessed lines after the gap, ``next_line`` first; ``run``: all of them, up to the next
    gap). None when the gap must widen over the next witnessed line (see ``_stmt_fill``); raises
    ``_Rewind`` when it must widen back to the start of the statement it begins in."""
    if n <= 0 and not unlimited:
        return []
    run = run if run is not None else list(ahead or ([next_line] if next_line is not None else []))
    prefix = "\n".join(prev_lines) + ("\n" if prev_lines else "")
    depth, in_str, stack, sline, _ = _context_full(prefix)
    if not (in_str or depth > 0):
        return _stmt_fill(prev_lines, n, lineno, run, unlimited, prof)
    func = any(k == "def" for _, k in stack)
    st = _tok_state(prefix, sline)
    if st is not None and st["str"] is not None and st["str"]["first"] and depth == 0:
        # inside a bare string statement (a docstring): its text runs nothing, but the gap may end
        # it and hold code. Close it and fill the rest as statements; witnessed lines that would
        # still be inside a string are part of the gap
        q = st["str"]["quote"]
        if _quote_odd(run, q) or (n < 1 and not unlimited):
            return None
        more = _stmt_fill(prev_lines + [q], n - 1, lineno + 1, run, unlimited)
        return None if more is None else [q] + more
    in_string = st is not None and st["str"] is not None
    continues = bool(run) and (_quote_odd(run, st["str"]["quote"]) if in_string
                               else _run_lines(run, -1) is None)
    # One line that the witnessed lines after it continue holds no line break: whatever it hides
    # (even ``;``-separated statements) sits in the same logical line, so it runs exactly when
    # the statement does, and an eager stand-in there is sound even inside a function.
    one_line = func and n == 1 and continues and not unlimited
    if not one_line and (func or next_line is None or (in_str and depth == 0 and _CODE_RE.match(next_line))):
        # Close the string or brackets first, with a loud stand-in for the rest of the literal,
        # then fill the rest as statements. Always inside a function: unwitnessed text may close
        # the brackets and go on with statements at any level, so the witnessed lines after it
        # are guarded like those after any other gap. Elsewhere, when the gap is followed by the
        # end of the file or by what is plainly a statement.
        if continues:
            return None  # the witnessed lines after the gap continue the literal: widen it
        loud = _loud_inside(prefix, 1, lineno, func, None, close=True, start_line=sline)
        if loud:
            rest = prev_lines + [loud[0]]
            d2, s2, _ = _context("\n".join(rest) + "\n")
            if not s2 and d2 == 0:
                if n < 1 and not unlimited:
                    return None
                more = _stmt_fill(rest, n - 1, lineno + 1, run, unlimited)
                return None if more is None else [loud[0]] + more
        if func:
            raise _Rewind(sline)
    # blank lines inside a literal or a call would silently drop elements or arguments: the first
    # line becomes an element that raises (in a function) or logs (at import), placed where it
    # is evaluated whenever the statement is; failing that, the statement joins the gap
    loud = _loud_inside(prefix, n, lineno, func, ahead, start_line=sline)
    if loud is not None:
        return loud
    raise _Rewind(sline)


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


def _assemble(lines: dict[int, str], total: Optional[int], indent: Optional[list] = None) -> list[str]:
    """The file with every gap filled. Witnessed lines the filler had to give up (to make room
    for the lines a sound fill needs, or because no sound stand-in exists inside a statement)
    are listed in ``_FILL_FLAGS["dropped"]``."""
    _FILL_FLAGS.clear()
    dropped: list[int] = []
    _FILL_FLAGS["dropped"] = dropped
    lines = dict(lines)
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
        # witnessed lines that hold no code (blank or comment) between this gap and the next carry
        # nothing a fill can use, and a fill reads a run without code as the end of the file
        # (closing every open block): they join the gap
        while j <= end:
            i = j
            while i <= end and i in lines:
                i += 1
            if i > end or any(_has_code(lines[x]) for x in range(j, i)):
                break
            for x in range(j, i):
                dropped.append(x)
                del lines[x]
            j = i
            while j <= end and j not in lines:
                j += 1
        try:
            while True:
                run: list[str] = []
                i = j
                while i <= end and i in lines:
                    run.append(lines[i])
                    i += 1
                nxt = lines.get(j) if j <= end else None
                prof = None
                if indent is not None:
                    seg = indent[k - 1:min(j, end + 1) - 1]
                    if all(v is not None for v in seg):
                        prof = [v for v in seg if v >= 0]
                fill = _gap_fill(out, nxt, j - k, k, run[:80], eof=i > end, run=run,
                                 unlimited=j > end and total is not None, prof=prof)
                if fill is not None:
                    break
                dropped.append(j)  # widen the gap over the next witnessed line
                del lines[j]
                while j <= end and j not in lines:
                    j += 1
        except _Rewind as rw:
            start = max(1, min(rw.line, k))
            for i in range(start, k):
                if i in lines:
                    dropped.append(i)
                    del lines[i]
            del out[start - 1:]
            k = start
            if not lines:
                break
            continue
        out.extend(fill)
        k = j
    if total is None:
        # the file's length was never seen: whatever follows the last witnessed line is unknown
        try:
            out.extend(_gap_fill(out, None, 1, end + 1, unlimited=True) or [])
        except _Rewind:
            out.extend(_closers("\n".join(out) + "\n").split("\n"))
    return out


def _has_code(text: str) -> bool:
    t = text.strip()
    return bool(t) and not t.startswith("#")


def _segments(keys: list[int]) -> list[tuple[int, int]]:
    segs = []
    for k in keys:
        if segs and k == segs[-1][1] + 1:
            segs[-1] = (segs[-1][0], k)
        else:
            segs.append((k, k))
    return segs


MAX_REPAIRS = 400
REPAIR_SECONDS = 20.0  # CPU seconds: the same result on a loaded machine


def _is_gap_test(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__ghost_gap__"
            and len(node.args) == 1 and isinstance(node.args[0], ast.Constant))


def _neutralize_openers(src: str) -> str:
    """Comment out the body of every gap opener (``while __ghost_gap__(k):``, ``if``/``elif
    __ghost_gap__(k):``) and leave ``pass``. The body never runs (the test raises), but the
    compiler still reads it: witnessed lines of a hidden nested def placed there would make the
    function around them a generator (a ``yield``), give it locals (any binding) or declarations
    it does not have, and change what its other lines mean."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return src
    regions = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.While, ast.If)) and _is_gap_test(node.test) and node.body \
                and node.body[0].lineno > node.lineno:
            regions.append((node.lineno, node.end_lineno))
    if not regions:
        return src
    lines = src.split("\n")
    last = 0
    for a, b in sorted(regions):
        if a <= last:
            continue  # inside a region already commented out
        last = b
        head = lines[a - 1].rstrip()
        if not head.endswith(":"):
            continue
        lines[a - 1] = head + " pass"
        for L in range(a + 1, b + 1):
            t = lines[L - 1]
            if t.strip():
                ind = len(t) - len(t.lstrip())
                lines[L - 1] = t[:ind] + "#" + t[ind:]
    out = "\n".join(lines)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(out, "<ghost>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return src  # e.g. a witnessed nonlocal whose only binding was in a region
    return out


def build_python_file(lines: dict[int, str], total: Optional[int],
                      indent: Optional[list] = None) -> tuple[Optional[str], str]:
    """Return (source, kind) for a partially witnessed Python file, or (None, 'stub').

    Witnessed lines are kept verbatim at their line numbers. When the assembled file does not
    parse (typically a window that starts inside a string or bracket, or inside a block whose
    opener was never witnessed), the first line of the offending witnessed segment is *demoted*
    to a gap and the file is rebuilt; ``build_python_file.last_kept`` records how many
    witnessed lines survived.

    ``indent``: the file's indentation profile (``ghostrepo.scope._indent_profile``; None where
    unknown), when its owner disclosed it. The filler then knows how far out each gap's hidden
    code reaches and stands in for exactly that, instead of for anything it could hold.
    """
    if indent is not None and (total is None or len(indent) != total):
        indent = None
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
    t0 = time.process_time()
    strikes: dict[tuple[int, int], int] = {}
    for _ in range(MAX_REPAIRS):
        if not wit or time.process_time() - t0 > REPAIR_SECONDS:
            return None, "stub"
        out = _assemble(wit, total, indent)
        src = "\n".join(out) + "\n"
        try:
            # compile, not just parse: the fill can leave a witnessed return, yield, continue or
            # break outside the def or loop it belongs to, which only the compiler rejects, at import
            with warnings.catch_warnings():
                # under -W error a SyntaxWarning (an invalid escape) would read as a failure
                warnings.simplefilter("ignore")
                compile(src, "<ghost>", "exec", dont_inherit=True)
            for j in _FILL_FLAGS.get("dropped", ()):
                wit.pop(j, None)
            build_python_file.last_kept = len(wit)
            # any gap may hide module-level statements (a dedent, then new definitions), so every
            # filled file is partial: lookups of its names that fail are logged
            build_python_file.last_module_gap = True
            build_python_file.last_kept_lines = sorted(wit)
            return _neutralize_openers(src), "filled"
        except (SyntaxError, ValueError, RecursionError, MemoryError) as ex:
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
def _ghost_import(*a, **k):
    return builtins.__import__(*a, **k)
class _GhostBuiltins(dict):
    # Reads the live builtins module on every lookup, so a test that patches a builtin
    # (mock.patch("builtins.open")) is seen by a partial module as by any other. The interpreter
    # reads __import__ from the dict itself, without __getitem__: a trampoline stands there.
    __slots__ = ("_where", "_unsure")
    def __init__(self):
        dict.__init__(self, __import__=_ghost_import)
        self._unsure = None
    def __getitem__(self, key):
        try:
            return builtins.__dict__[key]
        except KeyError:
            pass
        # with the module's static facts, only a name that a hidden line of it binds can be missing
        # because of the reconstruction; any other miss is the real module's own (a NameError a
        # try/except expects, say). Without them every miss is logged.
        if self._unsure is None or key in self._unsure:
            _ghost_note("undef", self._where + ":" + str(key))
        raise KeyError(key)
    def __missing__(self, key):
        return self.__getitem__(key)
    def __setitem__(self, key, value):
        builtins.__dict__[key] = value
    def __delitem__(self, key):
        del builtins.__dict__[key]
    def __contains__(self, key):
        return key in builtins.__dict__
    def get(self, key, default=None):
        return builtins.__dict__.get(key, default)
    def keys(self):
        return builtins.__dict__.keys()
    def items(self):
        return builtins.__dict__.items()
    def values(self):
        return builtins.__dict__.values()
    def __iter__(self):
        return iter(builtins.__dict__)
    def __len__(self):
        return len(builtins.__dict__)
_GHOST_EXPORTS = ("__all__", "__version__", "__version_info__", "__author__", "__email__",
                  "__license__", "__copyright__", "__title__", "__description__", "__url__")
def _ghost_getattr(modname, where, pkgdir, unsure=None):
    # a star-import of a module without __all__ looks it up here first: logged, since the module
    # may define names the reconstruction does not have (``unsure``: with static facts, the names
    # a hidden line of the module binds; only those can be missing because of the reconstruction)
    def __getattr__(name):
        if not (name.startswith("__") and name.endswith("__")) or name in _GHOST_EXPORTS:
            sub = pkgdir and (_gos.path.exists(_gos.path.join(pkgdir, name + ".py"))
                              or _gos.path.isdir(_gos.path.join(pkgdir, name)))
            if not sub and (unsure is None or name in unsure):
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
        b = _GhostBuiltins()
        b._where = self._where
        d["__builtins__"] = b
        origin = getattr(module, "__file__", None) or ""
        pkgdir = _gos.path.dirname(origin) if origin.endswith("__init__.py") else None
        d["__getattr__"] = _ghost_getattr(module.__name__, self._where, pkgdir)
        facts = _ghost_facts.get(self._where)
        if facts:
            try:
                code, stale, unsure = _ghost_facts_code(self._inner.get_source(module.__name__), facts, origin)
            except Exception as ex:  # never silently: the module's facts could not be enforced
                _ghost_note("hookfail", "facts " + self._where + " " + type(ex).__name__)
            else:
                if unsure is not None:
                    mod_unsure, any_unsure = unsure
                    b._unsure = any_unsure
                    if "__getattr__" not in mod_unsure:  # a hidden __getattr__ could make any attribute
                        d["__getattr__"] = _ghost_getattr(module.__name__, self._where, pkgdir, mod_unsure)
                exec(code, d)
                for n in stale:  # their last binding is hidden: a lookup is logged as undefined
                    d.pop(n, None)
                return None
        return self._inner.exec_module(module)
    def __getattr__(self, name):
        return getattr(self._inner, name)
def _ghost_nsdirs_set():
    try:
        with open(_gos.path.join(_ghost_root, ".ghost_nsdirs")) as fh:
            return {_gos.path.realpath(_gos.path.join(_ghost_root, ln.strip())) for ln in fh if ln.strip()}
    except Exception:
        return set()
_ghost_nsdirs = _ghost_nsdirs_set() if _ghost_root else set()
class _GhostNamespaceLoader:
    # a namespace package over a directory whose __init__.py the reconstruction does not know
    def __init__(self, where, pkgdir):
        self._where = where
        self._pkgdir = pkgdir
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        module.__dict__["__getattr__"] = _ghost_getattr(module.__name__, self._where, self._pkgdir)
    def is_package(self, fullname):
        return True
_ghost_paths_seen = set()
def _ghost_check_paths():
    # A directory whose __init__.py the reconstruction does not know, put on sys.path itself:
    # something (pytest's rootdir-based import, for one) took it for a plain directory, so
    # modules below it import under other names than in the real repository, where an
    # __init__.py would make it a package. What runs then depends on a file nobody saw.
    for p in list(_gsys.path):
        if p in _ghost_paths_seen:
            continue
        _ghost_paths_seen.add(p)
        try:
            rp = _gos.path.realpath(p or _gos.getcwd())
        except Exception:
            continue
        if rp in _ghost_nsdirs:
            _ghost_note("nsinit", _gos.path.relpath(rp, _ghost_root))
class _GhostPartialFinder:
    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if _ghost_nsdirs:
            _ghost_check_paths()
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
            elif spec.loader is None and spec.submodule_search_locations is not None and _ghost_nsdirs:
                for loc in list(spec.submodule_search_locations):
                    if _gos.path.realpath(loc) in _ghost_nsdirs:
                        where = _gos.path.join(_gos.path.relpath(loc, _ghost_root), "__init__.py")
                        spec.loader = _GhostNamespaceLoader(where, loc)
                        break
            return spec
        return None
if _ghost_partial or _ghost_nsdirs:
    _gsys.meta_path.insert(0, _GhostPartialFinder)
# Who is reading or listing: the innermost frame that is not plumbing decides. The import system,
# package-metadata discovery, source display (tracebacks, linecache) and the test runner itself
# read Python files as code and list directories for their own ends ("tool"); os/pathlib/glob and
# resource readers act for whoever called them ("neutral"); any other frame, the program's code or
# a library it called, is the program reading data.
_ghost_tool_parts = tuple(x.replace("/", _gos.sep) for x in (
    "/_pytest/", "/pluggy/", "/coverage/", "/importlib/metadata", "/importlib_metadata/",
    "/importlib/_bootstrap", "/py/_path/", "/linecache.py", "/tokenize.py", "/traceback.py"))
_ghost_neutral_parts = tuple(x.replace("/", _gos.sep) for x in (
    "/os.py", "/posixpath.py", "/ntpath.py", "/genericpath.py", "/pathlib.py", "/pathlib/", "/glob.py",
    "/fnmatch.py", "/shutil.py", "/_pyio.py", "/io.py", "/codecs.py", "/functools.py", "/contextlib.py",
    "/importlib/resources", "/importlib/readers.py", "/importlib/_adapters.py", "/importlib/_common.py",
    "/importlib/abc.py", "/importlib_resources/", "/pkg_resources/"))
def _ghost_by_importer():
    try:
        f = _gsys._getframe(1)
    except Exception:
        return False
    rootp = _gos.path.realpath(_ghost_root) + _gos.sep if _ghost_root else None
    while f is not None:
        fn = f.f_code.co_filename
        if fn != _ghost_here:
            if fn.startswith("<frozen "):
                if fn.startswith(("<frozen importlib", "<frozen zipimport")):
                    return True
            elif rootp and _gos.path.realpath(fn).startswith(rootp):
                return False  # the repository's own code (or its tests)
            elif any(x in fn for x in _ghost_tool_parts):
                return True
            elif not any(x in fn for x in _ghost_neutral_parts):
                return False
        f = f.f_back
    return True  # no program frame at all: the interpreter itself (e.g. printing a traceback)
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
            if parts[-1].startswith("<") and parts[-1].endswith(">"):
                return  # a pseudo-file of compiled code ("<unknown>", "<string>") that a traceback probes
            if parts[-1].endswith(".py") and "__pycache__" not in parts:
                # a reconstructed module read as text (a license-header check, a source scan)
                if _gos.path.realpath(path) in _ghost_data and not _ghost_by_importer():
                    _ghost_note("datagap", rel)
                return
            if (parts[-1].endswith((".py", ".pyc")) or "__pycache__" in parts
                    or any(x in ("tests", "test", "testing") or x.endswith((".egg-info", ".dist-info"))
                           for x in parts[:-1])):
                return  # tests are whole; package metadata is probed by importlib.metadata
            if _gos.path.realpath(path) in _ghost_data:
                _ghost_note("datagap", rel)
            elif not _gos.path.exists(path):
                _ghost_note("nofile", rel)
        except Exception:
            pass
    _gsys.addaudithook(_ghost_open_hook)
# Listings the reconstruction does not have whole: a directory of the repository that the ghost
# holds only some entries of lists short (plugin discovery, template scans), so listing it is
# logged ("dirgap") unless it is known complete. Test directories are copied whole.
_ghost_cd_manifest = _gos.path.join(_ghost_root, ".ghost_complete_dirs") if _ghost_root else None
if _ghost_cd_manifest and _gos.path.exists(_ghost_cd_manifest):
    try:
        with open(_ghost_cd_manifest) as _gfh:
            _ghost_cdirs = {_gos.path.realpath(_gos.path.join(_ghost_root, _ln.rstrip("\\n")))
                            for _ln in _gfh if _ln.strip()}
    except Exception:
        _ghost_cdirs = set()
    _ghost_rootr = _gos.path.realpath(_ghost_root)
    def _ghost_list_hook(ev, args):
        if ev != "os.listdir" and ev != "os.scandir":
            return
        try:
            p = args[0] if args else None
            if isinstance(p, int):
                return
            rp = _gos.path.realpath(_gos.fsdecode(_gos.fspath(p)) if p is not None else ".")
            if rp in _ghost_cdirs or not (rp == _ghost_rootr or rp.startswith(_ghost_rootr + _gos.sep)):
                return
            rel = _gos.path.relpath(rp, _ghost_rootr)
            if any(x in ("tests", "test", "testing", "__pycache__") or x.endswith((".egg-info", ".dist-info"))
                   for x in rel.split(_gos.sep)):
                return
            if _gos.path.isdir(rp) and not _ghost_by_importer():
                _ghost_note("dirgap", rel)
        except Exception:
            pass
    _gsys.addaudithook(_ghost_list_hook)
"""


FACTS_MANIFEST = ".ghost_facts.json"  # static facts (ghostrepo.scope) of partial modules, by path

# Static facts (ghostrepo/scope.py): names and line numbers a data owner disclosed about a file,
# enforced on its partial reconstruction at import. Hidden lines change what witnessed lines mean
# without running (a hidden yield, decorator, binding or declaration); the loader rewrites the
# module's tree so it means what the real file means, or stands in for what it cannot know.
_FACTS_HOOKS = r'''
import types as _gtypes
_ghost_facts = {}
if _ghost_root and _gos.path.exists(_gos.path.join(_ghost_root, ".ghost_facts.json")):
    try:
        import json as _gjson
        with open(_gos.path.join(_ghost_root, ".ghost_facts.json")) as _gfh:
            _ghost_facts = _gjson.load(_gfh)
    except Exception:
        _ghost_note("hookfail", "facts manifest")
def __ghost_gap_at__(path, line):
    raise __GhostGap__(line, _ghost_at=str(path) + ":" + str(line))
def __ghost_note_at__(path, line):
    # a hidden statement that does more than bind names ran, or may have: log it, run on
    _ghost_note("gap", str(path) + ":" + str(line))
def _gx_codes(*fs):
    # the code objects of the given functions, with the ones nested in them (3.9's comprehensions)
    out, todo = set(), [getattr(f, "__code__", None) for f in fs]
    while todo:
        c = todo.pop()
        if isinstance(c, _gtypes.CodeType) and c not in out:
            out.add(c)
            todo.extend(c.co_consts)
    return out
_gx_rootp = (tuple({_gos.path.abspath(_ghost_root) + _gos.sep, _gos.path.realpath(_ghost_root) + _gos.sep})
             if _ghost_root else ())
def _gx_in_repo(f):
    # whether a frame runs the repository's own code (or its tests), not a library's
    fn = f.f_code.co_filename
    return (bool(_gx_rootp) and fn != _ghost_here and "-packages" + _gos.sep not in fn
            and _gos.path.abspath(fn).startswith(_gx_rootp))
def _gx_class(self):
    # isinstance() falls back on __class__: the repository's own code asking a stand-in what it is
    # (a scan of vars(cls) for Field objects) gets a gap; library code (dataclasses, enum, inspect,
    # mock, pytest) gets the stand-in's own class
    if _gx_in_repo(_gsys._getframe(1)):
        raise __GhostGap__(0, _ghost_at=object.__getattribute__(self, "_ghost_at_"))
    return type(self)
class _GhostObj(object):
    """A definition whose decorator was never witnessed: the decorator may have replaced it with
    anything, so every use of it is a gap."""
    __slots__ = ("_ghost_at_",)
    def __init__(self, at):
        object.__setattr__(self, "_ghost_at_", at)
    def _gx(self, *a, **k):
        raise __GhostGap__(0, _ghost_at=object.__getattribute__(self, "_ghost_at_"))
    __call__ = __get__ = __getitem__ = __setitem__ = __iter__ = __len__ = __bool__ = _gx
    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = __hash__ = __contains__ = _gx
    __enter__ = __exit__ = __await__ = __aiter__ = __int__ = __float__ = __index__ = _gx
    __class__ = property(_gx_class)
    def __getattr__(self, name):
        self._gx()
    def __setattr__(self, name, value):
        self._gx()
    def __repr__(self):
        _ghost_note("gap", object.__getattribute__(self, "_ghost_at_"))
        return "<ghost of an undisclosed definition>"
def __ghost_deco__(path, line):
    at = str(path) + ":" + str(line)
    def deco(obj):
        return _GhostObj(at)
    return deco
def _gx_abc_probes():
    # the code that reads a class attribute only to ask whether it is an abstract method: ABCMeta's
    # (its C helper reads each abstract name of the bases through the new class) and, since 3.10,
    # abc.update_abstractmethods' (a dataclass calls it)
    a = _gsys.modules.get("abc")
    fs = (getattr(getattr(a, "ABCMeta", None), "__new__", None), getattr(a, "update_abstractmethods", None))
    return [f.__code__ for f in fs if hasattr(f, "__code__")]
def _gx_scans():
    # the code that reads class attributes only to tell methods from values: ABCMeta's probes, and
    # mock's spec and autospec and pytest's fixture scan (safe_getattr) over dir(cls)
    m, p = _gsys.modules.get("unittest.mock"), _gsys.modules.get("_pytest.compat")
    return set(_gx_abc_probes()) | _gx_codes(getattr(getattr(m, "NonCallableMock", None), "_mock_add_spec", None),
                                             getattr(m, "create_autospec", None), getattr(p, "safe_getattr", None))
class _GhostValue(object):
    """What a class-level line that was never witnessed bound, for code that takes it from the
    class __dict__ (and skips the descriptor): every operation on it is a gap."""
    __slots__ = ("_ghost_at_",)
    def _gx(self, *a, **k):
        raise __GhostGap__(0, _ghost_at=object.__getattribute__(self, "_ghost_at_"))
    __getitem__ = __setitem__ = __delitem__ = __iter__ = __reversed__ = __fspath__ = __dir__ = _gx
    __len__ = __bool__ = __contains__ = __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = __hash__ = _gx
    __int__ = __float__ = __complex__ = __index__ = __round__ = __trunc__ = __floor__ = __ceil__ = _gx
    __bytes__ = __format__ = __reduce__ = __reduce_ex__ = __copy__ = __deepcopy__ = _gx
    __add__ = __radd__ = __iadd__ = __sub__ = __rsub__ = __isub__ = __mul__ = __rmul__ = __imul__ = _gx
    __matmul__ = __rmatmul__ = __imatmul__ = __truediv__ = __rtruediv__ = __itruediv__ = _gx
    __floordiv__ = __rfloordiv__ = __ifloordiv__ = __mod__ = __rmod__ = __imod__ = __divmod__ = __rdivmod__ = _gx
    __pow__ = __rpow__ = __ipow__ = __lshift__ = __rlshift__ = __ilshift__ = __rshift__ = __rrshift__ = _gx
    __irshift__ = __and__ = __rand__ = __iand__ = __xor__ = __rxor__ = __ixor__ = __or__ = __ror__ = __ior__ = _gx
    __neg__ = __pos__ = __abs__ = __invert__ = __instancecheck__ = __subclasscheck__ = _gx
    __setattr__ = __delattr__ = _gx
    __class__ = property(_gx_class)
    def __repr__(self):
        _ghost_note("gap", object.__getattribute__(self, "_ghost_at_"))
        return "<ghost of an undisclosed class attribute>"
    __str__ = __repr__
class _GhostAttr(_GhostValue):
    """A class attribute whose last binding was never witnessed (and is no plain function): reading
    it through the class or an instance is a gap, and so is every use of the object itself. It has
    no __set_name__, so creating the class runs nothing; ABCMeta only asks whether it is abstract,
    which the static facts tell."""
    __slots__ = ("_ghost_abstract_",)
    def __init__(self, at, abstract=False):
        object.__setattr__(self, "_ghost_at_", at)
        object.__setattr__(self, "_ghost_abstract_", abstract)
    def __get__(self, obj, typ=None):
        if obj is None and _gsys._getframe(1).f_code in _gx_abc_probes():
            return self
        self._gx()
    def __getattr__(self, name):
        if name == "__isabstractmethod__":
            if object.__getattribute__(self, "_ghost_abstract_"):
                return True
            raise AttributeError(name)
        self._gx()
    __call__ = __next__ = __enter__ = __exit__ = __aenter__ = __aexit__ = _GhostValue._gx
    __await__ = __aiter__ = __anext__ = _GhostValue._gx
    __doc__ = __module__ = property(_GhostValue._gx)
class _GhostDataAttr(_GhostAttr):
    # a decorated definition (a property, say): setting or deleting it on an instance is a gap too
    __slots__ = ()
    __set__ = __delete__ = _GhostAttr._gx
    __doc__ = __module__ = _GhostAttr.__dict__["__doc__"]  # a class statement sets its own
_gx_value_names = frozenset().union(*(dir(t) for t in (int, float, complex, str, bytes, bool, type(None),
                                                        type(Ellipsis), tuple, list, dict, set, frozenset)))
def _gx_idict(obj):
    # an instance's own __dict__, or None
    try:
        d = object.__getattribute__(obj, "__dict__")
    except Exception:
        return None
    return d if type(d) is dict else None
class _GhostLiteral(_GhostValue):
    """A class attribute whose last binding was never witnessed and binds a literal (TIMEOUT = 30):
    reading it through the class or an instance is a gap, and so is every use of the object, but
    to code that tells methods from values (callable(), inspect, mock's spec, pytest's and
    doctest's collectors) it is a value. An instance can shadow it, as it could the real one."""
    __slots__ = ("_ghost_name_",)
    def __init__(self, at, name):
        object.__setattr__(self, "_ghost_at_", at)
        object.__setattr__(self, "_ghost_name_", name)
    def __get__(self, obj, typ=None):
        if obj is not None:
            d = _gx_idict(obj)
            name = object.__getattribute__(self, "_ghost_name_")
            if d is not None and name in d:
                return d[name]
        if _gsys._getframe(1).f_code in _gx_scans():
            return self
        self._gx()
    def __set__(self, obj, value):
        d = _gx_idict(obj)
        if d is None:
            self._gx()
        d[object.__getattribute__(self, "_ghost_name_")] = value
    def __delete__(self, obj):
        d = _gx_idict(obj)
        name = object.__getattribute__(self, "_ghost_name_")
        if d is None or name not in d:
            raise AttributeError(name)
        del d[name]
    def __getattr__(self, name):
        if name in _gx_value_names:  # what a literal has; not __wrapped__, __isabstractmethod__...
            self._gx()
        raise AttributeError(name)
def __ghost_attr__(path, line, data=False, abstract=False, literal=None):
    at = str(path) + ":" + str(line)
    if literal:
        return _GhostLiteral(at, literal)
    return (_GhostDataAttr if data else _GhostAttr)(at, abstract)
class _GhostAnnotations(dict):
    """The annotations of a definition the gap filler stands in for: reading them is a gap."""
    __slots__ = ("_ghost_at_",)
    def __init__(self, at):
        dict.__init__(self)
        self._ghost_at_ = at
    def _gx(self, *a, **k):
        raise __GhostGap__(0, _ghost_at=self._ghost_at_)
    __getitem__ = __iter__ = __len__ = __contains__ = __eq__ = __ne__ = __reversed__ = _gx
    keys = values = items = get = copy = __or__ = __ror__ = __reduce__ = __reduce_ex__ = _gx
    def __repr__(self):
        _ghost_note("gap", self._ghost_at_)
        return "<ghost of undisclosed annotations>"
class _GhostSig(_GhostAttr):
    # a filler's docstring or signature: code that asks what it is (inspect.signature and getdoc,
    # doctest) wants it, whoever runs it
    __slots__ = ()
    __class__ = property(_GhostValue._gx)
def __ghost_sig__(path, line):
    # the gap filler's function for a definition hidden under a witnessed decorator: the decorator
    # sees its name and kind; its signature, annotations and docstring are gaps, like its calls
    def deco(f):
        at = str(path) + ":" + str(line)
        f.__doc__ = f.__signature__ = _GhostSig(at)
        f.__annotations__ = _GhostAnnotations(at)
        return f
    return deco
def _gx_builds(cls):
    # whether more than type.__new__ took the class from its namespace: a metaclass other than
    # ABCMeta and the Protocol ones of typing and its backport (which ask a stand-in only whether
    # it is abstract), the class a typing.NamedTuple or TypedDict statement makes instead, or a
    # base's __init_subclass__
    try:
        quiet, plain = [type], (object,)
        a = _gsys.modules.get("abc")
        if a is not None:
            quiet.append(a.ABCMeta)
        for t in (_gsys.modules.get("typing"), _gsys.modules.get("typing_extensions")):
            if t is not None:
                quiet += [getattr(t, "_ProtocolMeta", type)]
                plain += tuple(getattr(t, n) for n in ("Generic", "Protocol") if hasattr(t, n))
        if type(cls) not in quiet:
            return True
        ob = cls.__dict__.get("__orig_bases__", ())
        for b in ob:
            me = None if isinstance(b, type) else getattr(b, "__mro_entries__", None)
            if me is not None and any(type(e) not in quiet for e in me(ob)):
                return True
        return any("__init_subclass__" in vars(b) for b in cls.__mro__[1:] if b not in plain)
    except Exception:
        return True
_gx_ran = set()  # (path, line) of hidden field lines in a witnessed branch whose branch ran
def __ghost_field_at__(path, line):
    _gx_ran.add((path, line))
def __ghost_built__(path, line, decorated, branch=()):
    # A hidden line binds the class something besides a plain function, or annotates a field:
    # what a decorator, a metaclass or a base's __init_subclass__ built from the namespace
    # (dataclass fields, Enum members, NamedTuple defaults, collected descriptors) may be wrong.
    # line: the first such line the class body runs whenever it runs (None if none); branch:
    # those in witnessed branches, which count only if their branch ran (if TYPE_CHECKING: never)
    def deco(cls):
        ran = [L for L in branch if (path, L) in _gx_ran]
        _gx_ran.difference_update((path, L) for L in branch)
        at = min(([line] if line is not None else []) + ran, default=None)
        if at is not None and (decorated or _gx_builds(cls)):
            _ghost_note("gap", str(path) + ":" + str(at))
        return cls
    return deco
_gx_stdlib = _gos.path.dirname(_gos.path.realpath(_gos.__file__)) + _gos.sep
_gx_stdmods = {}
def _gx_stdmod(name):
    # whether a module comes with Python (or is typing's backport): its metaclasses and hooks
    # register nothing of the repository's
    if not isinstance(name, str):
        return False
    top = name.split(".")[0]
    if top in _gx_stdmods:
        return _gx_stdmods[top]
    if top in ("builtins", "typing_extensions") or top in _gsys.builtin_module_names:
        return True
    m = _gsys.modules.get(top)
    if m is None:
        return False
    f = _gos.path.realpath(getattr(m, "__file__", None) or "")
    _gx_stdmods[top] = f.startswith(_gx_stdlib) and "-packages" not in f[len(_gx_stdlib):]
    return _gx_stdmods[top]
def _gx_modname(c):
    return type.__dict__["__module__"].__get__(c)
def _gx_std(c):
    try:
        return _gx_stdmod(_gx_modname(c))
    except Exception:
        return False
def _gx_faithful(c):
    # a class of one of the reconstruction's partial modules is the real one only if the loader had
    # the module's facts (else a hidden __init_subclass__ of it is just missing)
    try:
        f = getattr(_gsys.modules.get(_gx_modname(c)), "__file__", None)
        return (not f or _gos.path.realpath(f) not in _ghost_partial
                or _gos.path.relpath(f, _ghost_root) in _ghost_facts)
    except Exception:
        return False
_gx_none = object()
def _gx_lookup(f, dotted):
    # what a name or attribute chain is bound to where frame f runs, running nothing (no
    # __getattr__, no descriptor); _gx_none if it is not there
    parts = dotted.split(".")
    for ns in (f.f_locals, f.f_globals, builtins.__dict__):
        if parts[0] in ns:
            obj = ns[parts[0]]
            break
    else:
        return _gx_none
    for p in parts[1:]:
        if isinstance(obj, _gtypes.ModuleType):
            obj = obj.__dict__.get(p, _gx_none)
        elif isinstance(obj, type):
            obj = next((c.__dict__[p] for c in obj.__mro__ if p in c.__dict__), _gx_none)
        else:
            return _gx_none
    return obj
def _gx_hooks(f, bases, keywords):
    # Whether making a class with these bases and keywords where frame f runs would run code from
    # outside the standard library (a metaclass's, a base's __init_subclass__ or
    # __class_getitem__): True, False, or None if unknown (a name the reconstruction may lack, a
    # computed base, a class of a partial module without facts); and the classes it would
    # subclass, as far as known.
    objs, known = [], bases is not None
    for b in bases or ():
        o = _gx_none if b is None else _gx_lookup(f, b[:-2] if b.endswith("[]") else b)
        if o is _gx_none:
            known = False
        elif isinstance(o, type) and b.endswith("[]") and any(
                "__class_getitem__" in c.__dict__ and not _gx_std(c) for c in o.__mro__):
            return True, [o]
        else:
            objs.append(o)
    ents = []
    for o in objs:
        if isinstance(o, type):
            ents.append(o)
            continue
        # a typing construct (NamedTuple, TypedDict, Dict) stands for what its __mro_entries__
        # gives; anything else's may be code that registers the class
        if not (known and _gx_std(type(o)) and (type(o) is not _gtypes.FunctionType or _gx_stdmod(o.__module__))):
            return None, ents
        ents.extend(e for e in o.__mro_entries__(tuple(objs)) if isinstance(e, type))
    metas = [type(e) for e in ents]
    for k, v in keywords or ():
        if k != "metaclass":
            return True, ents  # for an __init_subclass__ (object's takes no keyword)
        m = _gx_none if v is None else _gx_lookup(f, v)
        if m is _gx_none:
            known = False
        else:
            metas.append(m)
    if any(m is not type and not (isinstance(m, type) and _gx_std(m)) for m in metas):
        return True, ents
    if any("__init_subclass__" in c.__dict__ and not _gx_std(c) for e in ents for c in e.__mro__[:-1]):
        return True, ents
    if not known or not all(_gx_faithful(c) for e in ents + metas for c in getattr(e, "__mro__", ())):
        return None, ents
    return False, ents
_gx_subs = {}  # id(class) -> (class, [(where, own __subclasshook__)]): hidden class statements subclassing it
_gx_type_subclasses = type.__dict__["__subclasses__"]
def _gx_abc_checks():
    # the code that asks a class for its subclasses only to answer isinstance or issubclass:
    # ABCMeta's, and typing's Protocol checks, which call ABCMeta's C helpers themselves
    ms = [getattr(_gsys.modules.get(m), n, None) for m, n in (
        ("abc", "ABCMeta"), ("_py_abc", "ABCMeta"), ("typing", "_ProtocolMeta"),
        ("typing_extensions", "_ProtocolMeta"))]
    return _gx_codes(*(vars(m).get(k) for m in ms if isinstance(m, type)
                       for k in ("__subclasscheck__", "__instancecheck__")))
class _GhostSubclasses(object):
    """Stands for type.__subclasses__ on a class that class statements the reconstruction lacks
    subclass: asking it for its subclasses (plugin discovery) is a gap at each of them, since the
    answer would list them. ABCMeta asks too, to answer isinstance, but a hidden subclass changes
    that answer only through a __subclasshook__ of its own. A data descriptor, so that a scan of
    vars(cls) does not take it for a method; an instance keeps any attribute of its own."""
    __slots__ = ()
    def __get__(self, obj, typ=None):
        if obj is not None:
            if not isinstance(obj, type):
                d = _gx_idict(obj)
                if d is not None and "__subclasses__" in d:
                    return d["__subclasses__"]
                raise AttributeError("__subclasses__")
            typ = obj
        real = _gx_type_subclasses.__get__(typ, type(typ))
        e = _gx_subs.get(id(typ))
        if e is None or e[0] is not typ:
            return real
        probe = _gsys._getframe(1).f_code in _gx_abc_checks()
        ats = [at for at, hook in e[1] if hook or not probe]
        if not ats:
            return real
        def __subclasses__():
            for at in ats:
                _ghost_note("gap", at)
            return real()
        return __subclasses__
    def __set__(self, obj, value):
        d = _gx_idict(obj)
        if d is None:
            raise AttributeError("__subclasses__")
        d["__subclasses__"] = value
    def __delete__(self, obj):
        d = _gx_idict(obj)
        if d is None or "__subclasses__" not in d:
            raise AttributeError("__subclasses__")
        del d["__subclasses__"]
_GX_SUBCLASSES = _GhostSubclasses()
def _gx_subclassed(b, at, hook):
    # note a hidden class statement on a class it subclasses (not on the standard library's)
    if b is object or _gx_std(b):
        return
    e = _gx_subs.get(id(b))
    if e is None or e[0] is not b:
        if b.__dict__.get("__subclasses__") is not _GX_SUBCLASSES:
            if "__subclasses__" in b.__dict__:
                return  # its own
            try:
                type.__setattr__(b, "__subclasses__", _GX_SUBCLASSES)
            except Exception:
                return  # a type whose attributes cannot be set
        e = _gx_subs[id(b)] = (b, [])
    e[1].append((at, hook))
def __ghost_class_at__(path, line, bases, keywords, effect, static, hook):
    # A class statement the reconstruction lacks would run here. Making the class may run code
    # that registers it: a metaclass's or a base's __init_subclass__ (looked up where the
    # statement runs; where they cannot be, the static facts' answer stands), or its own body's
    # (effect). Then it is logged. Code that asks a base for its subclasses would find it: noted
    # on the base (_GhostSubclasses).
    at = str(path) + ":" + str(line)
    try:
        hooked, ents = _gx_hooks(_gsys._getframe(1), bases, keywords)
    except Exception:
        hooked, ents = None, ()
    if effect or (static if hooked is None else hooked):
        _ghost_note("gap", at)
    for b in ents:
        try:
            _gx_subclassed(b, at, hook)
        except Exception:
            pass
builtins.__ghost_gap_at__ = __ghost_gap_at__
builtins.__ghost_note_at__ = __ghost_note_at__
builtins.__ghost_deco__ = __ghost_deco__
builtins.__ghost_attr__ = __ghost_attr__
builtins.__ghost_sig__ = __ghost_sig__
builtins.__ghost_built__ = __ghost_built__
builtins.__ghost_field_at__ = __ghost_field_at__
builtins.__ghost_class_at__ = __ghost_class_at__
def _gx_own(A, scope):
    # the nodes evaluated in scope's own namespace (see ghostrepo.scope._own)
    stack = list(getattr(scope, "body", []))
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, (A.FunctionDef, A.AsyncFunctionDef)):
            stack.extend(n.decorator_list)
            stack.extend(n.args.defaults)
            stack.extend(d for d in n.args.kw_defaults if d is not None)
        elif isinstance(n, A.ClassDef):
            stack.extend(n.decorator_list)
            stack.extend(n.bases)
            stack.extend(k.value for k in n.keywords)
        elif isinstance(n, A.Lambda):
            stack.extend(n.args.defaults)
            stack.extend(d for d in n.args.kw_defaults if d is not None)
        elif isinstance(n, (A.ListComp, A.SetComp, A.DictComp, A.GeneratorExp)):
            stack.append(n.generators[0].iter)
            stack.extend(x.target for x in A.walk(n) if isinstance(x, A.NamedExpr))
        else:
            stack.extend(A.iter_child_nodes(n))
def _gx_header(A, st):
    # the parts of a statement evaluated where it stands, without its nested statement lists
    if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef)):
        a = st.args
        return list(st.decorator_list) + list(a.defaults) + [d for d in a.kw_defaults if d is not None]
    if isinstance(st, A.ClassDef):
        return list(st.decorator_list) + list(st.bases) + [k.value for k in st.keywords]
    if isinstance(st, (A.If, A.While)):
        return [st.test]
    if isinstance(st, (A.For, A.AsyncFor)):
        return [st.target, st.iter]
    if isinstance(st, (A.With, A.AsyncWith)):
        return [x for it in st.items for x in (it.context_expr, it.optional_vars) if x is not None]
    if type(st).__name__ in ("Try", "TryStar"):
        return [h.type for h in st.handlers if h.type is not None]
    if type(st).__name__ == "Match":
        return [st.subject] + [x for c in st.cases for x in (c.pattern, c.guard) if x is not None]
    return [st]
def _gx_names(A, nodes):
    # names the given expression/statement nodes bind in their scope, and whether they yield
    names, yields = set(), False
    stack = list(nodes)
    while stack:
        n = stack.pop()
        if isinstance(n, A.Name) and isinstance(n.ctx, (A.Store, A.Del)):
            names.add(n.id)
        elif isinstance(n, (A.Import, A.ImportFrom)):
            names.update(a.asname or a.name.split(".")[0] for a in n.names if a.name != "*")
        elif isinstance(n, (A.Yield, A.YieldFrom)):
            yields = True
        elif type(n).__name__ in ("MatchAs", "MatchStar") and getattr(n, "name", None):
            names.add(n.name)
        elif type(n).__name__ == "MatchMapping" and getattr(n, "rest", None):
            names.add(n.rest)
        if isinstance(n, A.Lambda):
            stack.extend(n.args.defaults)
            continue
        if isinstance(n, (A.ListComp, A.SetComp, A.DictComp, A.GeneratorExp)):
            stack.append(n.generators[0].iter)
            stack.extend(x.target for x in A.walk(n) if isinstance(x, A.NamedExpr))
            continue
        if isinstance(n, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
            names.add(n.name)
            stack.extend(_gx_header(A, n))
            continue
        stack.extend(A.iter_child_nodes(n))
    return names, yields
def _gx_stmt_lists(A, scope):
    # every statement list in scope's own namespace (not in nested functions or classes)
    out, todo = [], [scope.body]
    while todo:
        lst = todo.pop()
        out.append(lst)
        for st in lst:
            if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
                continue
            for f in ("body", "orelse", "finalbody"):
                sub = getattr(st, f, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], A.stmt):
                    todo.append(sub)
            for h in getattr(st, "handlers", None) or []:
                todo.append(h.body)
            for c in getattr(st, "cases", None) or []:
                todo.append(c.body)
    return out
def _gx_at(A, path, line, where):
    st = A.Expr(A.Call(A.Name("__ghost_gap_at__", A.Load()), [A.Constant(path), A.Constant(line)], []))
    return A.copy_location(st, where)
def _gx_bound(A, scope, patched, namespace):
    # name -> lines where scope's own statements (outside patched lines) bind it
    out = {}
    for lst in _gx_stmt_lists(A, scope):
        for st in lst:
            nodes = _gx_header(A, st)
            if namespace and isinstance(st, A.AnnAssign) and st.value is None:
                continue
            names, _ = _gx_names(A, nodes)
            if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
                names.add(st.name)
            for h in getattr(st, "handlers", None) or []:
                if h.name:
                    names.add(h.name)
            for n in names:
                out.setdefault(n, []).append(st.lineno)
    return out
def _gx_func(A, node, f, path, patched):
    a = node.args
    params = {x.arg for x in list(getattr(a, "posonlyargs", [])) + a.args + a.kwonlyargs + [a.vararg, a.kwarg]
              if x is not None}
    rdecl = {n: v[0] for n, v in f.get("decls", {}).items()}
    rlocal = set(f.get("locals", {}))
    ryield = bool(f.get("yields"))
    lists = _gx_stmt_lists(A, node)
    # declarations the real function does not make (code placed here from a hidden scope)
    for lst in lists:
        for i, st in enumerate(lst):
            if isinstance(st, (A.Global, A.Nonlocal)) and st.lineno not in patched:
                kind = "global" if isinstance(st, A.Global) else "nonlocal"
                keep = [n for n in st.names if rdecl.get(n) == kind]
                if len(keep) != len(st.names):
                    if keep:
                        st.names = keep
                    else:
                        lst[i] = _gx_at(A, path, st.lineno, st)
    gdecl = set()
    pnames, pyield = set(), False
    for lst in lists:
        for st in lst:
            if isinstance(st, (A.Global, A.Nonlocal)):
                gdecl.update(st.names)
            elif st.lineno in patched:
                nm, y = _gx_names(A, _gx_header(A, st))
                pnames |= nm
                pyield = pyield or y
    # bindings and yields the real function does not have
    spurious = set()
    for n in _gx_bound(A, node, patched, False):
        if n not in rlocal and n not in params and n not in rdecl and n not in gdecl and n not in pnames:
            spurious.add(n)
    gen_spurious = not ryield and not pyield
    gyield = False
    for lst in lists:
        for i, st in enumerate(lst):
            if st.lineno in patched or isinstance(st, (A.Global, A.Nonlocal)):
                continue
            nm, y = _gx_names(A, _gx_header(A, st))
            if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
                nm.add(st.name)
            if (nm & spurious) or (y and gen_spurious):
                lst[i] = _gx_at(A, path, st.lineno, st)
                continue
            gyield = gyield or y
            for h in getattr(st, "handlers", None) or []:
                if h.name in spurious:
                    h.name = None
                    h.body = [_gx_at(A, path, h.lineno, h)]
    gyield = gyield or pyield
    # declarations, locals and generator-ness the real function has and this one lacks
    head = 1 if (node.body and isinstance(node.body[0], A.Expr) and isinstance(node.body[0].value, A.Constant)
                 and isinstance(node.body[0].value.value, str)) else 0
    where = node.body[min(head, len(node.body) - 1)]
    for kind, cls in (("global", A.Global), ("nonlocal", A.Nonlocal)):
        lost = sorted(n for n, k in rdecl.items() if k == kind and n not in gdecl)
        if lost:
            node.body.insert(head, A.copy_location(cls(lost), where))
    dead = [A.Assign([A.Name(n, A.Store())], A.Constant(None)) for n in sorted(rlocal - params - set(rdecl))]
    if ryield and not gyield:
        dead.append(A.Expr(A.Yield(None)))
    if dead:
        last = node.body[-1]
        node.body.append(A.copy_location(A.If(A.Constant(False), dead, []), last))
def _gx_bindlines(A, scope):
    # name -> lines where scope's own namespace binds (or deletes) it (ghostrepo.scope._bindings)
    out = {}
    bare = set()
    for n in _gx_own(A, scope):
        if isinstance(n, A.AnnAssign) and n.value is None and isinstance(n.target, A.Name):
            bare.add(id(n.target))
    for n in _gx_own(A, scope):
        names = ()
        if isinstance(n, A.Name) and isinstance(n.ctx, (A.Store, A.Del)):
            names = () if id(n) in bare else (n.id,)
        elif isinstance(n, (A.Import, A.ImportFrom)):
            names = [a.asname or a.name.split(".")[0] for a in n.names if a.name != "*"]
        elif isinstance(n, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
            names = (n.name,)
        elif isinstance(n, A.ExceptHandler) and n.name:
            names = (n.name,)
        elif type(n).__name__ in ("MatchAs", "MatchStar") and getattr(n, "name", None):
            names = (n.name,)
        elif type(n).__name__ == "MatchMapping" and getattr(n, "rest", None):
            names = (n.rest,)
        for x in names:
            out.setdefault(x, set()).add(n.lineno)
    return out
def _gx_unsure(names, ghost_bind):
    # the names a namespace binds on a line the reconstruction lacks
    return {n for n, ls in names.items() if any(L not in ghost_bind.get(n, ()) for L in ls)}
_GX_COMPOUND = ("If", "For", "AsyncFor", "While", "With", "AsyncWith", "Try", "TryStar", "Match")
def _gx_ghostly(A, x):
    # an expression the gap filler or this loader wrote (it calls or raises a __ghost name)
    return any(isinstance(y, A.Name) and y.id.startswith("__ghost") for y in A.walk(x))
def _gx_filler(A, st):
    # a statement the gap filler or this loader wrote: a pass, or a header that is _gx_ghostly
    return isinstance(st, A.Pass) or any(_gx_ghostly(A, h) for h in _gx_header(A, st))
def _gx_effects(A, scope):
    # lines of scope's own statements that do more than bind names (ghostrepo.scope._effects),
    # leaving out what the filler wrote: a hidden effect's line may hold the filler's pass. The
    # lines of definitions that may register themselves are their decorators' and the class line:
    # all of them are listed here, and the facts say which matter.
    out = set()
    def visit(body, top):
        for i, st in enumerate(body):
            if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
                out.update(d.lineno for d in st.decorator_list if not _gx_ghostly(A, d))
                if isinstance(st, A.ClassDef):
                    out.add(st.lineno)
                continue
            t = getattr(st, "test", None)
            if (isinstance(st, A.If) and isinstance(t, A.Compare) and isinstance(t.left, A.Name)
                    and t.left.id == "__name__" and len(t.comparators) == 1
                    and isinstance(t.comparators[0], A.Constant) and t.comparators[0].value == "__main__"):
                continue
            if not _gx_filler(A, st):
                if isinstance(st, A.Expr):
                    if not isinstance(st.value, A.Constant):
                        out.add(st.lineno)
                elif isinstance(st, (A.Assign, A.AugAssign, A.AnnAssign, A.Delete)):
                    targets = st.targets if isinstance(st, (A.Assign, A.Delete)) else [st.target]
                    if any(isinstance(x, (A.Attribute, A.Subscript)) for tg in targets for x in A.walk(tg)):
                        out.add(st.lineno)
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(st, field, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], A.stmt):
                    visit(sub, False)
            for h in getattr(st, "handlers", None) or []:
                visit(h.body, False)
            for c in getattr(st, "cases", None) or []:
                visit(c.body, False)
    visit(list(getattr(scope, "body", [])), True)
    return out
def _gx_heads(A, scope):
    # line -> compound statement of scope's own namespace starting there; the filler's own
    # openers (their headers call a __ghost name) stand for hidden code and are left out
    out = {}
    for lst in _gx_stmt_lists(A, scope):
        for st in lst:
            if type(st).__name__ not in _GX_COMPOUND:
                continue
            if _gx_filler(A, st):
                continue
            out[st.lineno] = st
    return out
def _gx_clause(A, st, key):
    # the statement list of st's clause (ghostrepo.scope._where), or None if st has none such
    if key == "body":
        return st.body
    if key in ("orelse", "finalbody"):
        if key == "orelse" and type(st).__name__ in ("Try", "TryStar") and not st.handlers:
            return None  # an else needs an except clause
        return getattr(st, key, None)
    kind, line = key[:1], int(key[1:])
    for c in (getattr(st, "handlers", None) or []) if kind == "h" else (getattr(st, "cases", None) or []):
        if (c.lineno if kind == "h" else c.pattern.lineno) == line:
            return c.body
    return None
def _gx_spot(A, heads, chain, line):
    # where hidden code at line runs in the reconstruction: the clause of the innermost compound
    # statement around it whose header was witnessed, and the line its hidden code starts at in
    # that clause (a hidden header stands for its whole statement); None at the top level
    at = line
    for c in chain:
        st = heads.get(c[0])
        if st is not None and type(st).__name__ == c[2]:
            lst = _gx_clause(A, st, c[1])
            if lst is not None:
                return st, lst, at
        at = c[0]
    return None
def _gx_located(A, st, loc):
    for x in A.walk(st):
        if "lineno" in x._attributes:
            A.copy_location(x, loc)
    return st
def _gx_note(A, path, line, hook="__ghost_note_at__"):
    return A.Expr(A.Call(A.Name(hook, A.Load()), [A.Constant(path), A.Constant(line)], []))
def _gx_insert(A, anchor, lst, at, sts):
    # into a witnessed clause, after its statements up to line at (where the hidden code starts)
    i = 0
    while i < len(lst) and lst[i].lineno <= at:
        i += 1
    loc = lst[i - 1] if i else anchor
    lst[i:i] = [_gx_located(A, st, loc) for st in sts]
def _gx_top(A, node):
    # name -> the last line where a top-level statement of the reconstruction's body binds it (a
    # del does not count: it needs the binding before it)
    top = {}
    for st in node.body:
        if (type(st).__name__ in _GX_COMPOUND or isinstance(st, A.Delete)
                or (isinstance(st, A.AnnAssign) and st.value is None)):
            continue
        nm, _ = _gx_names(A, _gx_header(A, st))
        if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)):
            nm.add(st.name)
        for n in nm:
            top[n] = max(top.get(n, 0), st.lineno)
    return top
def _gx_plain(scopes, line, name):
    # the facts of the undecorated function that line defines under that name, or None
    s = scopes.get(str(line))
    if s and s.get("name") == name and s.get("kind") in ("def", "async") and not s.get("decorators"):
        return s
    return None
def _gx_standin(A, f, scopes, path, name, at, final):
    # Statements that bind a class name whose last binding (on line final) is hidden. A plain def
    # becomes a function of the same kind whose every call is a gap (and its signature and
    # docstring): it stays a function for whatever tells functions apart (type slots, Enum, ABC,
    # mock, registries that filter on inspect.isfunction). Anything else becomes a _GhostAttr.
    # __module__ and __qualname__ must stay strings: their binding is signalled where it runs.
    if name in ("__module__", "__qualname__"):
        return [_gx_note(A, path, at)]
    s = _gx_plain(scopes, final, name)
    if s is not None:
        src = ("async def " if s["kind"] == "async" else "def ") + name + "(*args, **kwargs):\n"
        src += "    __ghost_gap_at__(%r, %d)\n" % (path, at) + ("    yield\n" if s.get("yields") else "")
        src += "%s.__doc__ = %s.__signature__ = __ghost_attr__(%r, %d)\n" % (name, name, path, at)
    else:
        d = scopes.get(str(final)) or {}
        data = d.get("name") == name and d.get("kind") in ("def", "async")  # a decorated definition
        lit = name if final in f.get("literals", ()) else None  # a literal: a value, not a method
        src = "%s = __ghost_attr__(%r, %d, %r, %r, %r)\n" % (name, path, at, data, name in f.get("abstract", ()), lit)
    return A.parse(src).body
def _gx_pure(scopes, f, line, name):
    # whether line defines name as a method whose decorators are all pure (a property, a
    # classmethod): the class machinery the loader logs for (dataclass, Enum, NamedTuple) makes
    # no field or member of it
    s = scopes.get(str(line)) or {}
    return (s.get("name") == name and s.get("kind") in ("def", "async")
            and not set(s.get("decorators", ())) & set(f.get("effects", ())))
def _gx_fields(A, node, f, scopes):
    # Hidden lines that bind a class name to something besides a method (plain, or with pure
    # decorators only), or annotate one without a value: what a dataclass, NamedTuple, Enum or
    # metaclass builds the class from. Returns the first of them that runs whenever the class body
    # does (None if none), and the spots of those in witnessed branches, which only count if their
    # branch runs.
    gb, top, heads, where = _gx_bindlines(A, node), _gx_top(A, node), _gx_heads(A, node), f.get("where", {})
    hidden = {L for n, ls in f.get("names", {}).items() for L in ls
              if L not in gb.get(n, ()) and top.get(n, 0) <= L and not _gx_pure(scopes, f, L, n)}
    ann = {x.lineno for x in _gx_own(A, node) if isinstance(x, A.AnnAssign) and x.value is None}
    hidden |= {L for L in f.get("annotations", ()) if L not in ann}
    first, branch = None, []
    for L in sorted(hidden):
        spot = _gx_spot(A, heads, where.get(str(L)) or [], L)
        if spot is not None:
            branch.append((spot, L))
        elif first is None:
            first = L
    return first, branch
def _gx_namespace(A, node, f, path, top_notes, scopes=None, classes=None):
    # A module or class name the reconstruction binds keeps its witnessed value unless hidden code
    # rebinds it later. Hidden code inside a branch whose header was witnessed runs only when the
    # branch does: it is signalled there. Hidden code at the top level of the body (or under
    # hidden headers only) may run on every import: the name is then stale, unless a top-level
    # statement the reconstruction has rebinds it after. A class name that only hidden lines bind
    # (``scopes``, the module's definitions, is given for a class body) would resolve to an
    # inherited one, or to the metaclass's: it gets a stand-in (_gx_standin), in the branch its
    # binding sits in or, like a stale name, in the body. Returns the stale (line, name, line of
    # the name's last hidden binding); hidden side effects (assumption A1), and the hidden class
    # statements in ``classes`` (line -> the statement that stands in for it), are placed like
    # hidden bindings in branches, or listed in top_notes.
    names = f.get("names", {})
    where = f.get("where", {})
    gb = _gx_bindlines(A, node)
    top = _gx_top(A, node)
    heads = _gx_heads(A, node)
    stale, notes, binds = [], [], []
    for n, ls in sorted(names.items()):
        mine = gb.get(n, ())
        if not mine and scopes is None:
            continue  # a module name never bound here: a lookup of it is logged as undefined
        spots = []
        for L in ls:
            if L in mine or top.get(n, 0) > L:
                continue  # the reconstruction has it, or rebinds the name unconditionally after it
            spot = _gx_spot(A, heads, where.get(str(L)) or [], L)
            if spot is None:
                stale.append((L, n, max(x for x in ls if x >= L and x not in mine)))
                break
            spots.append((spot, L))
        else:
            if mine:
                notes.extend(spots)
            else:
                binds.extend((spot, L, n) for spot, L in spots)
    have = _gx_effects(A, node)
    classes = classes or {}
    for L in sorted(set(f.get("effects", ())) - have | set(classes)):
        spot = _gx_spot(A, heads, where.get(str(L)) or [], L)
        if spot is None:
            top_notes.append(L)
        elif L in classes:
            _gx_insert(A, spot[0], spot[1], spot[2] - 1, [classes[L]])  # before a filler def there
        else:
            notes.append((spot, L))
    placed = set()
    for (st, lst, at), L in notes:
        if (id(lst), at) not in placed:
            placed.add((id(lst), at))
            _gx_insert(A, st, lst, at, [_gx_note(A, path, L)])
    for (st, lst, at), L, n in binds:
        _gx_insert(A, st, lst, at, _gx_standin(A, f, scopes, path, n, L, L))
    return stale
def _gx_fillers(A, tree, scopes, patched, path):
    # The gap filler's def for a definition hidden under a witnessed decorator (named for its own
    # line) takes the definition's name, kind and line: a registry keyed by name gets the right
    # key, and a call of it is a gap, as are its signature, annotations and docstring
    # (__ghost_sig__); a hidden class becomes a _GhostObj. Returns the ids of the class ones.
    deco_of = {d: k for k, f in scopes.items() for d in f.get("decorators", ())}
    nodes = list(A.walk(tree))
    have = {(n.lineno, n.name) for n in nodes if isinstance(n, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef))}
    out = set()
    for n in nodes:
        if not (isinstance(n, A.FunctionDef) and n.decorator_list and n.name == "__ghost_fn_%d__" % n.lineno):
            continue
        k = deco_of.get(n.decorator_list[-1].lineno)
        f = scopes.get(k) or {}
        L = int(k) if k is not None else 0
        if L < n.lineno or L in patched or (L, f.get("name")) in have:
            continue
        have.add((L, f["name"]))
        n.name, n.lineno, n.end_lineno = f["name"], L, max(L, n.end_lineno or L)
        hook = "__ghost_deco__" if f.get("kind") == "class" else "__ghost_sig__"
        call = A.Call(A.Name(hook, A.Load()), [A.Constant(path), A.Constant(L)], [])
        n.decorator_list.append(A.copy_location(call, n))
        if f.get("kind") == "class":
            out.add(id(n))
        elif f.get("kind") == "async":
            new = A.copy_location(A.AsyncFunctionDef(**{x: getattr(n, x) for x in n._fields
                                                        if getattr(n, x, None) is not None}), n)
            for p in nodes:
                for x in p._fields:
                    v = getattr(p, x, None)
                    if isinstance(v, list) and any(y is n for y in v):
                        v[[y is n for y in v].index(True)] = new
    return out
def _gx_folded(scopes, key):
    # whether a class body, or the body of a class it defines, does more than bind names
    f = scopes.get(key) or {}
    return bool(f.get("effects")) or any(
        _gx_folded(scopes, str(L)) for n, ls in f.get("names", {}).items() for L in ls
        if str(L) != key and (scopes.get(str(L)) or {}).get("kind") == "class" and scopes[str(L)].get("name") == n)
def _gx_classes(A, facts, defs, patched, path, mod_unsure, cls_unsure, star):
    # The class statements the reconstruction lacks, by the scope whose namespace they run in (""
    # for the module; one inside a function runs only when the function does, which is a gap):
    # line -> the __ghost_class_at__ call that stands in for it. A base or metaclass name that a
    # hidden line of the scope (or of the module) binds is passed as unknown.
    scopes, out = facts.get("scopes", {}), {}
    for key, f in scopes.items():
        L, name = int(key), f.get("name")
        if f.get("kind") != "class" or L in patched or (L, name) in defs:
            continue
        if L in facts.get("names", {}).get(name, ()):
            parent, effects, bad = "", facts.get("effects", ()), mod_unsure
        else:
            parent = next((k for k, s in scopes.items() if k != key and s.get("kind") == "class"
                           and L in s.get("names", {}).get(name, ())), None)
            if parent is None:
                continue
            effects, bad = scopes[parent].get("effects", ()), mod_unsure | cls_unsure.get(parent, set())

        def known(d):
            return None if d is None or star or d.split(".")[0].split("[")[0] in bad else d
        bases = tuple(known(b) for b in f["bases"]) if "bases" in f else None
        kws = tuple((k, known(v)) for k, v in f.get("keywords", ()))
        src = "__ghost_class_at__(%r, %d, %r, %r, %r, %r, %r)\n" % (
            path, L, bases, kws, _gx_folded(scopes, key), L in effects, "__subclasshook__" in f.get("names", {}))
        out.setdefault(parent, {})[L] = A.parse(src).body[0]
    return out
def _ghost_facts_code(src, facts, filename):
    import ast as A
    import __future__ as F
    tree = A.parse(src, filename)
    patched = set(facts.get("patched", ()))
    scopes = facts.get("scopes", {})
    fillers = _gx_fillers(A, tree, scopes, patched, filename)
    defs = {}
    for n in A.walk(tree):
        if isinstance(n, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)) and id(n) not in fillers:
            defs[(n.lineno, n.name)] = n
    # names a hidden line of the module, or of one of its classes, binds: a lookup that misses
    # anything else misses in the real module too (unless a star import may bind it: then None)
    mod_unsure = _gx_unsure(facts.get("names", {}), _gx_bindlines(A, tree))
    any_unsure, cls_unsure = set(mod_unsure), {}
    for key, f in scopes.items():
        if f.get("kind") == "class":
            node = defs.get((int(key), f.get("name")))
            cls_unsure[key] = (_gx_unsure(f.get("names", {}), _gx_bindlines(A, node)) if node is not None
                               else set(f.get("names", {})))
            any_unsure |= cls_unsure[key]
    star = bool(facts.get("star", [0]))
    unsure = None if star else (mod_unsure, any_unsure)
    classes = _gx_classes(A, facts, defs, patched, filename, mod_unsure, cls_unsure, star)
    for key, f in scopes.items():
        node = defs.get((int(key), f.get("name")))
        if node is None or node.lineno in patched:
            continue
        have = {d.lineno for d in node.decorator_list}
        for d in f.get("decorators", ()):
            if d not in have:
                call = A.Call(A.Name("__ghost_deco__", A.Load()), [A.Constant(filename), A.Constant(d)], [])
                pos = sum(1 for x in node.decorator_list if x.lineno < d)
                node.decorator_list.insert(pos, A.copy_location(call, node))
        if f.get("kind") == "class":
            top_notes, mine = [], classes.get(key, {})
            first, branch = _gx_fields(A, node, f, scopes)
            decorated = any(not _gx_ghostly(A, d) for d in node.decorator_list)
            dels = {t.id for x in _gx_own(A, node) if isinstance(x, A.Delete)
                    for t in x.targets if isinstance(t, A.Name)}
            for at, n, final in _gx_namespace(A, node, f, filename, top_notes, scopes, mine):
                sts = _gx_standin(A, f, scopes, filename, n, at, final)
                d = scopes.get(str(final)) or {}
                if n in dels or (d.get("name") == n and d.get("kind") in ("def", "async")):
                    # a hidden method is bound where it is defined: the body after it may use it
                    # (__radd__ = __add__; an Enum's _generate_next_value_). So is any name the
                    # body deletes: a witnessed `del _tmp` needs the binding before it.
                    _gx_insert(A, node, node.body, at, sts)
                else:
                    loc = node.body[-1]
                    node.body.extend(_gx_located(A, st, loc) for st in sts)
            for L in top_notes:
                _gx_insert(A, node, node.body, L - 1 if L in mine else L, [mine.get(L) or _gx_note(A, filename, L)])
            for (st, lst, at), L in branch:
                _gx_insert(A, st, lst, at, [_gx_note(A, filename, L, "__ghost_field_at__")])
            if first is not None or branch:  # innermost: it sees the class the class statement made
                call = A.Call(A.Name("__ghost_built__", A.Load()),
                              [A.Constant(filename), A.Constant(first), A.Constant(decorated),
                               A.Tuple([A.Constant(L) for _, L in branch], A.Load())], [])
                node.decorator_list.append(A.copy_location(call, node))
        else:
            _gx_func(A, node, f, filename, patched)
    top_notes, mine = [], classes.get("", {})
    stale = [n for _, n, _ in _gx_namespace(A, tree, facts, filename, top_notes, classes=mine)]
    for L in top_notes:
        # where the hidden statement would run: after the statements before its line (the
        # docstring and __future__ imports stay first), so not when a witnessed raise ends the
        # import before it; a class statement before the filler def that stands for it, if any
        st = mine.get(L) or _gx_note(A, filename, L)
        if tree.body:
            _gx_insert(A, tree.body[0], tree.body, L - 1 if L in mine else L, [st])
        else:
            tree.body.append(st)
    A.fix_missing_locations(tree)
    flags = 0
    for name in facts.get("future", ()):
        feat = getattr(F, name, None)
        if feat is not None:
            flags |= feat.compiler_flag
    return compile(tree, filename, "exec", flags=flags, dont_inherit=True), stale, unsure
'''


SITECUSTOMIZE = f'''import builtins, os as _gos, sys as _gsys
_ghost_log = _gos.environ.get("GHOST_HIT_LOG")
_ghost_root = _gos.environ.get("GHOST_ROOT")
# The log is written through os-level calls bound now: a test that patches builtins.open (mock_open)
# or os.open later must neither swallow a record nor see an extra call.
_g_osopen, _g_oswrite, _g_osclose = _gos.open, _gos.write, _gos.close
_g_flags = _gos.O_WRONLY | _gos.O_APPEND | _gos.O_CREAT
def _ghost_note(kind, what):
    if _ghost_log:
        try:
            fd = _g_osopen(_ghost_log, _g_flags, 0o644)
            try:
                _g_oswrite(fd, (kind + " " + str(what) + "\\n").encode("utf-8", "surrogateescape"))
            finally:
                _g_osclose(fd)
        except Exception:
            pass
def _ghost_where(depth=2):
    # the first frame outside this file: the ghost line that reached the gap, not a helper here
    try:
        f = _gsys._getframe(depth)
        while f is not None and f.f_code.co_filename == _ghost_here:
            f = f.f_back
        return "?" if f is None else f.f_code.co_filename + ":" + str(f.f_lineno)
    except Exception:
        return "?"
_ghost_here = _ghost_where.__code__.co_filename
class {GAP_EXC}(BaseException):
    """Raised when code that the trace never witnessed is executed in a ghost repo.

    A BaseException, so ``except Exception`` handlers and ``pytest.raises(Exception)`` cannot
    swallow it and turn missing code into a silent pass."""
    def __init__(self, *args, **kw):
        at = kw.pop("_ghost_at", None)  # a stand-in for code elsewhere names where that code is
        super().__init__(*args)
        _ghost_note("gap", at or _ghost_where())
def {PRELUDE_NAME}(n):
    raise {GAP_EXC}(n)
class _GhostEmpty(dict):
    """What an unwitnessed part of a literal evaluated outside any function stands for: nothing
    (an empty iterable and mapping, neutral in + concatenation). Evaluating it is logged."""
    __slots__ = ()
    def __add__(self, other):
        return other
    def __radd__(self, other):
        return other
def __ghost_tryexit__(n):
    """The ``finally`` that closes a try statement whose remaining clauses were never witnessed:
    any way out of it (an exception, return, break, continue) may run unwitnessed handlers."""
    _ghost_note("tryexit", _ghost_where())
def __ghost_reraise__(n):
    """The handler that closes a module-level try statement whose handlers were never witnessed:
    log the exception they may have caught, and let it propagate."""
    _ghost_note("gap", _ghost_where())
    raise
def {DATAGAP_NAME}(n):
    _ghost_note("datagap", _ghost_where())
    return _GhostEmpty()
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
builtins.{DATAGAP_NAME} = {DATAGAP_NAME}
builtins.__ghost_tryexit__ = __ghost_tryexit__
builtins.__ghost_reraise__ = __ghost_reraise__
builtins.__ghost_missing__ = __ghost_missing__
_gsys.meta_path.append(_GhostMissingFinder)
# A child interpreter that does not load these hooks (a cleaned environment, or -S/-I/-E) runs the
# reconstruction blind: a gap there is a NameError and nothing is logged ("child"). Other programs
# started from a test are noted as "extproc": they may read the reconstruction's files unmonitored.
_ghost_site = _gos.path.dirname(_gos.path.abspath(_ghost_here))
def _ghost_is_python(prog):
    b = _gos.path.basename(prog)
    if b.startswith("python") and all(c.isdigit() or c == "." for c in b[6:]):
        return True
    try:
        return _gos.path.realpath(prog) == _gos.path.realpath(_gsys.executable)
    except Exception:
        return False
def _ghost_blind_flags(argv):
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--" or not a.startswith("-") or a == "-":
            return False
        if a.startswith("--"):
            i += 1
            continue
        j = 1
        while j < len(a):
            c = a[j]
            if c in "SIE":
                return True
            if c in "cm":
                return False
            if c in "WX":
                if j == len(a) - 1:
                    i += 1  # the option's argument is the next word
                break
            j += 1
        i += 1
    return False
def _ghost_child_hook(ev, args):
    try:
        if ev == "subprocess.Popen":
            exe, argv, env = args[0], args[1], args[3]
        elif ev in ("os.exec", "os.posix_spawn"):
            exe, argv, env = args[0], args[1], args[2]
        elif ev == "os.spawn":
            exe, argv, env = args[1], args[2], args[3]
        elif ev == "os.system":
            _ghost_note("extproc", "system")
            return
        else:
            return
        if isinstance(argv, (str, bytes)):
            argv = [argv]
        argv = [_gos.fsdecode(a) if isinstance(a, (bytes, _gos.PathLike)) else str(a) for a in (argv or ())]
        prog = _gos.fsdecode(exe) if exe is not None else (argv[0] if argv else "")
        if not _ghost_is_python(prog):
            _ghost_note("extproc", _gos.path.basename(prog))
            return
        blind = _ghost_blind_flags(argv)
        if not blind and env is not None:
            def g(k):
                v = env.get(k)
                if v is None:
                    v = env.get(k.encode())
                return _gos.fsdecode(v) if isinstance(v, bytes) else v
            pp = (g("PYTHONPATH") or "").split(_gos.pathsep)
            blind = (g("GHOST_ROOT") != _ghost_root or g("GHOST_HIT_LOG") != _ghost_log
                     or not any(p and _gos.path.abspath(p) == _ghost_site for p in pp))
        if blind:
            _ghost_note("child", _gos.path.basename(prog) + " " + " ".join(argv[1:4]))
    except Exception:
        pass
if _ghost_root and _ghost_log:
    _gsys.addaudithook(_ghost_child_hook)
''' + _PARTIAL_HOOKS + _FACTS_HOOKS


def _parents(d: str) -> list[str]:
    out = []
    while d:
        out.append(d)
        d = os.path.dirname(d)
    return out


@dataclass
class GhostRepo:
    files: dict[str, GhostFile] = field(default_factory=dict)
    dirs: set = field(default_factory=set)  # directories known to exist
    complete_dirs: set = field(default_factory=set)  # directories whose listing the ghost has whole
    facts: dict = field(default_factory=dict)  # path -> static facts (ghostrepo.scope), if disclosed

    @staticmethod
    def from_world(lines: dict[str, dict[int, str]], lengths: dict[str, int], exists: set[str],
                   files_exist: Iterable[str] = (), dirs_exist: Iterable[str] = (),
                   complete_dirs: Iterable[str] = (), facts: Optional[dict] = None) -> "GhostRepo":
        """``exists``: paths known to exist (a trace's ``ls`` does not say which are directories, so
        only names with an extension become files). ``files_exist`` / ``dirs_exist``: paths known to
        be regular files / directories. ``complete_dirs``: directories known to hold nothing else
        (listing any other directory of the repository is logged as a ``dirgap``). ``facts``: the
        static facts of Python files (``ghostrepo.scope.scope_facts``), enforced on the ones that
        are reconstructed in part."""
        g = GhostRepo()
        g.dirs = set(dirs_exist)
        g.complete_dirs = set(complete_dirs)
        g.facts = dict(facts or {})
        for path, d in lines.items():
            total = lengths.get(path)
            kept = len(d)
            module_gap = False
            kept_lines = None
            if path.endswith(".py") and total == 0:
                src, kind = "", "exact"  # a file known to be empty (e.g. a Django models.py)
            elif path.endswith(".py"):
                src, kind = build_python_file(d, total, (g.facts.get(path) or {}).get("indent"))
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
        dirs = {os.path.dirname(p) for p in list(lines) + list(exists)}
        dirs |= {d2 for d in list(dirs) for d2 in _parents(d)}
        for path in exists:
            if path in g.files or path in dirs:
                continue
            if not path.endswith(".py"):
                base = os.path.basename(path)
                if "." in base.lstrip(".") and not base.endswith((".egg-info", ".dist-info")):
                    # known to exist, never shown: present (so existence checks agree with the real
                    # repository) and empty, and reading it is logged as a data gap
                    g.files[path] = GhostFile(path, "", "nonpy", witnessed=0, total=None)
                continue
            if path.endswith("__init__.py"):
                # known to exist, never seen: empty, but its names are unknown (re-exports, __all__,
                # __version__), so lookups of names it lacks are logged like a partial module's
                g.files[path] = GhostFile(path, "", "init_stub", module_gap=True)
            else:
                g.files[path] = GhostFile(path, STUB_SRC, "stub")
        for path in files_exist:
            if path in g.files or path in dirs:
                continue
            if path.endswith("__init__.py"):
                g.files[path] = GhostFile(path, "", "init_stub", module_gap=True)
            elif path.endswith(".py"):
                g.files[path] = GhostFile(path, STUB_SRC, "stub")
            else:
                g.files[path] = GhostFile(path, "", "nonpy", witnessed=0, total=None)
        # every package directory that holds a ghost .py file gets an __init__.py if one was
        # witnessed to exist; otherwise leave it as a namespace package
        return g

    def write(self, root: str) -> None:
        os.makedirs(root, exist_ok=True)
        for d in sorted(self.dirs):
            try:
                os.makedirs(os.path.join(root, d), exist_ok=True)
            except OSError:
                pass
        with open(os.path.join(root, COMPLETE_DIRS_MANIFEST), "w") as fh:
            fh.write("".join(d + "\n" for d in sorted(self.complete_dirs)))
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
        # data the ghost has only in part, including reconstructed modules (read as text, they
        # are not the real source)
        partial_data = sorted(p for p, gf in self.files.items()
                              if (gf.kind == "nonpy" and (gf.total is None or gf.witnessed < gf.total))
                              or (p.endswith(".py") and gf.kind in ("filled", "stub", "init_stub")))
        with open(os.path.join(root, PARTIAL_DATA_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p in partial_data))
        known = {p: {"kept": gf.kept_lines, "total": gf.total}
                 for p, gf in self.files.items() if gf.kind == "filled" and gf.kept_lines is not None}
        with open(os.path.join(root, KNOWN_SIDECAR), "w") as fh:
            json.dump(known, fh)
        facts = {p: self.facts[p] for p in partial if self.facts.get(p) and self.files[p].kind == "filled"}
        fpath = os.path.join(root, FACTS_MANIFEST)
        if facts:
            with open(fpath, "w") as fh:
                json.dump(facts, fh)
        elif os.path.exists(fpath):
            os.remove(fpath)

    def summary(self) -> dict:
        kinds: dict[str, int] = {}
        for gf in self.files.values():
            kinds[gf.kind] = kinds.get(gf.kind, 0) + 1
        return kinds


def write_unknown_inits(root: str, absent: Iterable[str] = ()) -> list[str]:
    """List the package directories under ``root`` that hold Python files but no ``__init__.py``,
    in UNKNOWN_INIT_MANIFEST. Call it once every file of a reconstruction is in place, and only when
    the file list is not known to be complete: such a directory imports as a namespace package,
    but the real one may have an ``__init__.py`` with re-exports the reconstruction never saw, so
    names it lacks are logged (see the import hooks). Test directories are copied whole and the
    top-level ``src`` directory is an import root, not a package. ``absent``: directories known
    to have no ``__init__.py``."""
    absent = {a.strip("/") for a in absent}
    found = set()
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(x for x in dns if not x.startswith(".") and x != "__pycache__"
                        and x not in ("tests", "test", "testing"))
        rel = os.path.relpath(dp, root)
        if rel == "." or not any(f.endswith(".py") for f in fns):
            continue
        parts = rel.split(os.sep)
        for k in range(len(parts), 0, -1):  # the directory and every package above it
            d = os.sep.join(parts[:k])
            if d == "src" or d in absent or os.path.exists(os.path.join(root, d, "__init__.py")):
                continue
            found.add(d)
    out = sorted(found)
    with open(os.path.join(root, UNKNOWN_INIT_MANIFEST), "w") as fh:
        fh.write("".join(x + "\n" for x in out))
    return out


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
            elif ln.startswith(("GIT binary patch", "Binary files ")):
                cur["binary"] = True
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
    gaps). Removed positions disappear. An added line becomes known only where its context is
    known: right after a known line, or at the top of the file. Right after an unknown line it may
    continue a statement the reconstruction never saw (a keyword argument of a hidden call reads as
    an assignment, which would make the name local to the whole function), so it joins the gap
    instead, and running it is loud. A context line shows the real base line, so one the
    reconstruction did not have is learned from the patch, under the same condition. Returns the
    patched knowledge and its length."""
    cells: list[Optional[str]] = [known.get(k) for k in range(1, total + 1)]
    for start, length, ops in sorted(hunks, key=lambda h: -h[0]):
        s0 = start - 1 if length > 0 else start
        while len(cells) < s0 + length:
            cells.append(None)
        out: list[Optional[str]] = []
        i = s0
        prev_known = s0 == 0 or cells[s0 - 1] is not None
        for op, txt in ops:
            if op == "+":
                out.append(txt if prev_known else None)
            elif op == "-":
                i += 1
            else:
                cur = cells[i] if cells[i] is not None else (txt if prev_known else None)
                out.append(cur)
                prev_known = cur is not None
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
    pdata_path = os.path.join(root, PARTIAL_DATA_MANIFEST)
    try:
        with open(pdata_path) as fh:
            pdata = {ln.rstrip("\n") for ln in fh if ln.strip()}
    except OSError:
        pdata = set()
    pdata0 = set(pdata)
    facts_path = os.path.join(root, FACTS_MANIFEST)
    facts_all: dict = {}
    if os.path.exists(facts_path):
        try:
            with open(facts_path) as fh:
                facts_all = json.load(fh)
        except (OSError, ValueError):
            facts_all = {}
    facts0 = json.dumps(facts_all, sort_keys=True)
    for old_path, info in split_patch_ops(patch).items():
        if info["path"] in skip or old_path in skip:
            continue
        if info.get("binary"):
            # a binary change cannot be applied as text edits: the ghost's bytes are not the
            # patched file's, so reading it is a data gap
            pdata.discard(old_path)
            pdata.add(info["path"])
            continue
        dst = os.path.join(root, info["path"])
        entry = side.pop(old_path, None)
        f_old = facts_all.pop(old_path, None)
        if info["deleted"]:
            if os.path.exists(dst):
                os.remove(dst)
            pdata.discard(old_path)
            continue
        src = os.path.join(root, old_path)
        if entry is not None and info["hunks"] and os.path.exists(src):
            with open(src, encoding="utf-8", errors="surrogateescape") as fh:
                glines = fh.read().split("\n")
            total = entry.get("total") or len(glines)
            known = {k: glines[k - 1] for k in entry["kept"] if 1 <= k <= len(glines)}
            new_known, new_total = edit_known(known, total, info["hunks"])
            f_new = remap_facts(f_old, total, info["hunks"]) if f_old is not None else None
            built, kind = (build_python_file(new_known, new_total, (f_new or {}).get("indent"))
                           if new_known else (None, "stub"))
            if built is not None:
                if old_path != info["path"] and os.path.exists(src):
                    os.remove(src)
                os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
                with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
                    fh.write(built)
                if kind == "filled":
                    side[info["path"]] = {"kept": build_python_file.last_kept_lines, "total": new_total}
                    if f_new is not None:
                        facts_all[info["path"]] = f_new
                if partial is None:
                    try:
                        with open(partial_path) as fh:
                            partial = {ln.strip() for ln in fh if ln.strip()}
                    except OSError:
                        partial = set()
                partial.discard(old_path)
                if kind == "filled" and build_python_file.last_module_gap:
                    partial.add(info["path"])
                pdata.discard(old_path)
                if kind == "filled":
                    pdata.add(info["path"])
                wrote.append(info["path"])
                continue
    for old_path, info in split_patch_ops(patch).items():
        if (info["path"] in skip or old_path in skip or info["path"] in wrote or info["deleted"]
                or info.get("binary")):
            continue
        dst = os.path.join(root, info["path"])
        src = os.path.join(root, old_path)
        fragment = False
        if info["new"] or not os.path.exists(src):
            text = None if (not info["new"] and dst.endswith(".py")) else ""
            # edits to a data file the reconstruction never had only produce a fragment of it
            fragment = not info["new"]
        else:
            with open(src, encoding="utf-8", errors="surrogateescape") as fh:
                text = fh.read()
        if text is None or (text == STUB_SRC and dst.endswith(".py")):
            # a patch to a module the reconstruction never saw: it stays unknown (and loud), since
            # positional edits on a stub would only produce a fragment of the real file
            new = STUB_SRC
            fragment = True
        else:
            new = apply_edits(text, info["hunks"]) if info["hunks"] else text
        if old_path != info["path"] and os.path.exists(src):
            os.remove(src)
        os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
        with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(new)
        if fragment or old_path in pdata:
            pdata.discard(old_path)
            pdata.add(info["path"])
        wrote.append(info["path"])
    if os.path.exists(side_path):
        with open(side_path, "w") as fh:
            json.dump(side, fh)
    if partial is not None:
        with open(partial_path, "w") as fh:
            fh.write("".join(p + "\n" for p in sorted(partial)))
    if pdata != pdata0:
        with open(pdata_path, "w") as fh:
            fh.write("".join(p + "\n" for p in sorted(pdata)))
    if json.dumps(facts_all, sort_keys=True) != facts0:
        with open(facts_path, "w") as fh:
            json.dump(facts_all, fh)
    return wrote


def remap_facts(facts: dict, n_old: int, hunks: list[tuple[int, int, list[tuple[str, str]]]]) -> dict:
    """A file's static facts carried through a patch: every line renumbered for the patched file;
    a fact whose line the patch removed is dropped (the patch's own lines are visible, so the
    reconstruction sees what it put there), and a definition whose header the patch rewrote loses
    its facts. ``patched`` lists the lines the patch added: the loader never overrides them.

    Where a line sits (``where``) is kept only if the patch changed nothing between the outermost
    statement around it and the line itself: an added ``else:`` moves the unchanged lines after it
    into another branch. Without it the loader treats the line as top level, which is safe."""
    origin = line_origins(n_old, hunks)
    new_of = {o: i + 1 for i, o in enumerate(origin) if o is not None}
    added = sorted(i + 1 for i, o in enumerate(origin) if o is None)
    touched, last_o = [], 0  # patched-file lines the patch added, or that follow lines it removed
    for i, o in enumerate(origin):
        if o is None:
            touched.append(i + 1)
            continue
        if o != last_o + 1:
            touched.append(i + 1)
        last_o = o

    def where(d: dict) -> dict:
        out = {}
        for key, chain in d.items():
            heads = [c[0] for c in chain]
            if int(key) not in new_of or any(h not in new_of for h in heads):
                continue
            lo, hi = min(new_of[h] for h in heads), new_of[int(key)]
            if any(lo <= t <= hi for t in touched):
                continue
            # unchanged lines between the header and the line: a handler's or case's line too
            try:
                out[str(hi)] = [[new_of[h], k if k[:1] not in ("h", "c") else k[:1] + str(new_of[int(k[1:])]), typ]
                                for h, k, typ in chain]
            except (KeyError, ValueError):
                continue
        return out

    def ls(xs):
        return [new_of[x] for x in xs if x in new_of]

    def names(d: dict) -> dict:
        out = {}
        for n, xs in d.items():
            ys = ls(xs)
            if ys or not xs:
                out[n] = ys
        return out

    out = {"future": list(facts.get("future", [])), "all": facts.get("all", False),
           "names": names(facts.get("names", {})), "effects": ls(facts.get("effects", [])),
           "where": where(facts.get("where", {})),
           "patched": sorted({new_of[x] for x in facts.get("patched", []) if x in new_of} | set(added)),
           "scopes": {}}
    if "star" in facts:  # absent: unknown, which the loader treats as a star import
        out["star"] = ls(facts["star"])
    old_ind = facts.get("indent")
    if old_ind is not None and len(old_ind) == n_old:
        # unchanged lines before the first edit tokenize as before; after it an edit may have
        # opened or closed a bracket or string around them, so their profile is unknown (None)
        first = min(touched) if touched else len(origin) + 1
        out["indent"] = [old_ind[o - 1] if (o is not None and i + 1 < first) else None
                         for i, o in enumerate(origin)]
    for key, f in facts.get("scopes", {}).items():
        a = int(key)
        if a not in new_of:
            continue
        g = dict(f)
        span = ls(range(a, f.get("end", a) + 1))
        g["end"] = max(span) if span else new_of[a]
        g["decorators"] = ls(f.get("decorators", []))
        if f.get("kind") == "class":
            g["names"] = names(f.get("names", {}))
            g["effects"] = ls(f.get("effects", []))
            g["where"] = where(f.get("where", {}))
            if "annotations" in f:
                g["annotations"] = ls(f["annotations"])
            if "literals" in f:
                g["literals"] = ls(f["literals"])
            if "abstract" in f:  # a name stays abstract only while the patch keeps its last binding
                g["abstract"] = [n for n in f["abstract"] if (f.get("names", {}).get(n) or [0])[-1] in new_of]
            h = f.get("head", a)  # the header's bases hold only while the patch left all its lines
            if h in new_of and not any(new_of[a] < t <= new_of[h] for t in touched):
                if "head" in f:
                    g["head"] = new_of[h]
            else:
                for k in ("bases", "keywords", "head"):
                    g.pop(k, None)
        else:
            g["yields"] = ls(f.get("yields", []))
            g["decls"] = {n: [k, new_of[x]] for n, (k, x) in f.get("decls", {}).items() if x in new_of}
            g["locals"] = names(f.get("locals", {}))
        out["scopes"][str(new_of[a])] = g
    return out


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


def rewritten_lines(hunks: list[tuple[int, int, list[tuple[str, str]]]], selected_new: Iterable[int]) -> set[int]:
    """The base lines a patch removed in every hunk whose patched region (its added and context
    lines, numbered in the patched file) meets ``selected_new``. A run of the patched file that
    executed such a region ran the patch's version of those lines; a patch shaped differently runs
    the base version, so a footprint taken on the patched tree must disclose them too."""
    sel = set(selected_new)
    out: set[int] = set()
    offset = 0
    for start, length, ops in sorted(hunks, key=lambda h: h[0]):
        s = start - 1 if length > 0 else start  # 0-based index of the hunk's first old line
        old_i, new_i = s, s + offset
        removed: list[int] = []
        touched = False
        for op, _ in ops:
            if op == "-":
                removed.append(old_i + 1)
                old_i += 1
            else:
                touched = touched or (new_i + 1) in sel
                new_i += 1
                if op == " ":
                    old_i += 1
        if removed and touched:
            out.update(removed)
        offset = new_i - old_i
    return out
