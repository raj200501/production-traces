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
* files known to exist but never shown are stubs: a module's raises on import, an
  ``__init__.py``'s defines nothing; either logs its import (a Python file whose length is known
  to be 0 is known, empty);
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
import shutil
import time
import tokenize
import warnings
from dataclasses import dataclass, field
from typing import Container, Iterable, Optional

GAP_EXC = "__GhostGap__"
PARTIAL_MANIFEST = ".ghost_partial"  # modules whose top-level code is incomplete, one per line
# per filled file: which line numbers are witnessed code ("kept") and which witnessed definition
# lines it gave up ("lost"); per file with comments disclosed blank: which lines ("withheld"; a
# file with no "kept" has all its code)
KNOWN_SIDECAR = ".ghost_known.json"
PARTIAL_DATA_MANIFEST = ".ghost_partial_data"  # non-Python files known only in part
NAME_ONLY_MANIFEST = ".ghost_name_only"  # of those, the ones known only by name: maybe directories
UNKNOWN_INIT_MANIFEST = ".ghost_nsdirs"  # package dirs whose __init__.py is unknown
UNKNOWN_INIT_IMPORT_MANIFEST = ".ghost_nsimport"  # the other dirs whose __init__.py is unknown: imports logged
COMPLETE_DIRS_MANIFEST = ".ghost_complete_dirs"  # directories whose every entry the ghost has
UNMADE_MANIFEST = ".ghost_unmade"  # paths known to exist that the ghost does not make
KNOWN_ABSENT_MANIFEST = ".ghost_known_absent"  # paths a verifier footprint's run touched that the repository lacks
REMOVED_MANIFEST = ".ghost_removed"  # paths a patch deleted or renamed away: missing after it
NOINIT_MANIFEST = ".ghost_noinit"  # package dirs known to have no __init__.py (never listed as nsdirs)
PRELUDE_NAME = "__ghost_gap__"
DATAGAP_NAME = "__ghost_datagap__"  # an unwitnessed part of a literal evaluated outside functions
# Every filler the build writes, as a reader that reads it as text without running it (a compiler
# that refuses it, a linter) quotes it: a call of a name of the hooks with the line it stands at
# (``raise __GhostGap__(n)``, ``__ghost_gap__(n)``, ``__ghost_datagap__(n)``, ``__ghost_reraise__(n)``,
# ``__ghost_tryexit__(n)``) or, after ``__file__``, the line of the definition it stands in for
# (``__ghost_gap_at__(__file__, n)``, ``__ghost_deco__(__file__, n)``), or a name it makes up with
# the line it stands at (``def __ghost_fn_n__``, a parameter ``__ghost_pn__``). Group 1 is the
# ``__file__``, the line group 2 or 3. The hooks log a quote that an exception pytest reports holds
# (_ghost_quoted), the runner one the output shows (runner.lost_records). A stub module is no
# filler: its import logs, and a read of it is a read of data. A hook's name is words joined by
# single underscores, and so is the name here: a name of any letters and underscores would run on
# through the names after it where nothing parts them (``__ghost___ghost_...``), tried from each
# of them to the end of the run, a time that grows with the square of the run's length, in a
# message or an output that can be long.
FILLER_QUOTE = r"(?:__GhostGap__|__ghost_[a-z]+(?:_[a-z]+)*__)\((__file__,\s*)?(\d+)\)|__ghost_(?:fn_|p)(\d+)__"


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
    tokens, whether it ends with a colon (a header waiting for its body), its width, the line it
    starts on, and the kind a body opened after it would have."""
    depth = 0
    stack: list[tuple[int, str]] = [(0, "module")]
    stmt_at: dict[int, Optional[str]] = {}  # width -> the compound statement last started there
    pending_kind = "other"
    n_lines = prefix.count("\n")
    after_nl, stmt_line = 1, None
    first = second = lastsig = None
    cur_w = 0
    info = {"last_first": None, "last_second": None, "last_colon": False, "last_width": None,
            "last_line": None, "pending": "other"}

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
                    last_line=stmt_line, pending=kind_of(first, second, cur_w))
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

    ``prof``: the widths at which the gap's hidden statements start, when the file's indentation
    profile is known. Nothing hidden then sits shallower than the smallest (the bound that a gap
    of one line otherwise gets from the lines around it), and none at all when it is empty."""
    prefix = "\n".join(prev_lines) + ("\n" if prev_lines else "")
    _, _, stack, _, info = _context_full(prefix)
    if prof is not None and not prof:
        return [""] * n  # blank and comment lines only: nothing runs there
    fill: list[str] = []
    if info["last_first"] == "@" and not info["last_colon"]:
        # a decorator waiting for its def or class: give it a function that raises when called
        fill.append(_ind(info["last_width"]) + _WAITING.format(lineno))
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
        reach = _reach(prof, levels) if prof else None
        if (prof and not fill and not need and reach is not None and prof[0] < b0
                and all(lv[1] != "try" for lv in levels[i_def + 1:])):
            # by the profile the first hidden statement sits outside every function the prefix
            # leaves open: they end where the witnessed code does, and falling off them returns
            # as in the real file, so the gap is closed as outside functions, with no raise (an
            # open try would need a handler in the gap: the profile then does not fit)
            fill += _module_close(levels[:i_def], run, rl[0] if rl else None, lineno)
            if len(fill) > n and not unlimited:
                return None
            return fill + [""] * max(0, n - len(fill))
        # the guard's level: the function's body, or deeper when the gap is one line that cannot
        # reach further out (nothing hidden can then sit between that level and the body)
        g_i = i_def
        if floor is not None and floor > b0:
            g_i = max(i for i, lv in enumerate(levels) if lv[0] <= floor)
        g = levels[g_i][0]
        # with the profile, a block that no hidden statement sits in directly ends as witnessed:
        # falling out of it (a loop's next iteration included) runs no hidden code, so it needs
        # no closer of its own; a block whose fall-through reaches hidden code passes it outward
        carry = False
        for idx in range(len(levels) - 1, g_i, -1):
            w, kd, nd = levels[idx]
            p = levels[idx - 1][0]
            hid = reach is None or nd or carry or w in reach
            stop = hid and (nd or kd in ("loop", "def", "finally"))
            if stop:
                fill.append(f"{_ind(w)}raise {GAP_EXC}({lineno + len(fill)})")
            if kd == "try" or (kd in ("except", "tryelse") and (reach is None or p in reach or (hid and not stop))):
                # a try body that the gap leaves needs a clause, which the gap holds
                fill.append(f"{_ind(p)}finally: __ghost_tryexit__({lineno + len(fill)})")
                stop = True
            carry = hid and not stop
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


def _reach(prof: list[int], levels: list[list]) -> Optional[set]:
    """The widths of the open blocks that a gap's hidden statements sit in directly: each width
    where the profile ``prof`` reaches a new low (a deeper hidden statement sits in a block that
    hidden code opened). None when a low is not an open block's width: the profile does not fit
    the blocks the prefix leaves open, so it bounds nothing."""
    widths = {lv[0] for lv in levels}
    out: set = set()
    low = None
    for c in prof:
        if low is None or c < low:
            if c not in widths:
                return None
            out.add(c)
            low = c
    return out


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
        more = _stmt_fill(prev_lines + [q], n - 1, lineno + 1, run, unlimited, prof)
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
                more = _stmt_fill(rest, n - 1, lineno + 1, run, unlimited, prof)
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
    name_only: bool = False  # known only to exist: a data file, or a directory with a dot in its name
    kept_lines: Optional[list] = None  # witnessed line numbers that survived repair (filled files)
    withheld: Optional[list] = None  # lines it has as blank stand-ins for comments never disclosed
    lost_lines: Optional[dict] = None  # witnessed definition lines it gave up: line number -> text


_FILL_FLAGS: dict[str, bool] = {}


def _assemble(lines: dict[int, str], total: Optional[int], indent: Optional[list] = None) -> list[str]:
    """The file with every gap filled. Witnessed lines the filler had to give up (to make room
    for the lines a sound fill needs, or because no sound stand-in exists inside a statement)
    are listed in ``_FILL_FLAGS["dropped"]``."""
    _FILL_FLAGS.clear()
    dropped: list[int] = []
    _FILL_FLAGS["dropped"] = dropped
    lines = dict(lines)
    if _tab_indented(lines, indent):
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
                back = _widen_back(out, k, lines, nxt)
                if back is not None:
                    raise _Rewind(back)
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


def _widen_back(out: list[str], k: int, lines: dict[int, str], nxt: Optional[str]) -> Optional[int]:
    """Where a gap at line ``k`` whose fill does not fit should grow back to, instead of over the
    next witnessed line ``nxt``, when that line is a statement outside the function the gap ends:
    first over the witnessed blank and comment lines before the gap (they hold nothing), then one
    statement of the function at a time. In place of a function's lines the fill raises; in
    place of what follows the function it may not: a method given up is missing from its class,
    and looking it up there logs nothing. None when ``nxt`` is inside the function, or the gap
    already reaches the function's header."""
    if nxt is None or not _has_code(nxt) or _run_lines([nxt], 10 ** 9) is None:
        return None
    depth, in_str, stack, _, info = _context_full("\n".join(out) + ("\n" if out else ""))
    i_def = next((i for i, (_, kd) in enumerate(stack) if kd == "def"), None)
    if depth or in_str or i_def is None or _width(nxt) > stack[i_def - 1][0]:
        return None  # inside a literal the fill's size is not what stops it
    s = k
    while s - 1 in lines and not _has_code(lines[s - 1]):
        s -= 1
    if s < k:
        return s
    s = info["last_line"]
    if s is None or info["last_width"] <= stack[i_def - 1][0] or any(x not in lines for x in range(s, k)):
        return None
    return s


def _tab_indented(lines: dict[int, str], indent: Optional[list]) -> bool:
    """Whether the file indents its blocks with tabs: most of the witnessed indented lines where a
    statement starts (by the profile, where known) begin with one. A docstring or continuation
    line that starts with a tab does not make a space-indented file's fills tabs, which Python
    would reject as an inconsistent mix."""
    tabs = spaces = 0
    for k, t in lines.items():
        w = indent[k - 1] if indent is not None and k <= len(indent) else None
        if (w is not None and w <= 0) or not _has_code(t):
            continue
        if t.startswith("\t"):
            tabs += 1
        elif t.startswith(" "):
            spaces += 1
    return tabs > spaces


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


_DEF_START = re.compile(r"\s*(?:@|(?:async\s+)?def\s|class\s)")
_DEF_NAME = re.compile(r"\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)")
_DECO = "__ghost_deco__(__file__, {})"  # replaces what it decorates with a _GhostObj: every use logs
_STAND_IN = _DECO + "(None)"
_WAITING = "def __ghost_fn_{0}__(*a, **k): raise " + GAP_EXC + "({0})"  # the fill's def for waiting decorators


def _defined_name(lines: dict[int, str], k: int) -> Optional[tuple[str, int]]:
    """The name that the witnessed definition line ``k`` binds, and the line of its def or class:
    ``k`` itself, or for a decorator line the def or class it decorates, if that is witnessed."""
    w = _width(lines[k])
    while k in lines:
        t = lines[k]
        m = _DEF_NAME.match(t)
        if m:
            return (m.group(1), k) if _width(t) == w else None
        if _has_code(t) and _width(t) <= w and not t.lstrip().startswith(("@", ")", "]", "}")):
            return None
        k += 1
    return None


def _block_children(n: ast.AST) -> list:
    """The statements of a compound statement's blocks (all clauses), in line order."""
    out = list(getattr(n, "body", [])) + list(getattr(n, "orelse", [])) + list(getattr(n, "finalbody", []))
    for h in list(getattr(n, "handlers", [])) + list(getattr(n, "cases", [])):
        out += h.body
    return sorted((x for x in out if isinstance(x, ast.stmt)), key=lambda x: x.lineno)


def _enclosing(tree: ast.Module, col, L: int, w: int, last: int) -> list[tuple[ast.AST, int]]:
    """The compound statements of a built file that a line ``L`` at width ``w`` would sit in, the
    outermost first, each with the last line of its region (up to the next statement outside it:
    a line after a block's last statement still belongs to it if nothing shallower comes first)."""
    out: list = []
    body, limit = tree.body, last
    while True:
        i = max((i for i, x in enumerate(body) if x.lineno < L), default=None)
        if i is None:
            return out
        n = body[i]
        end = body[i + 1].lineno - 1 if i + 1 < len(body) else limit
        kids = _block_children(n)
        if L > end or not kids or col(n) >= w:
            return out
        out.append((n, end))
        body, limit = kids, end


def _compiles(src: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(src, "<ghost>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return True


def _header_end(lines: dict[int, str], k: int) -> Optional[int]:
    """The last line of the decorator, def or class header that starts on witnessed line ``k`` (a
    signature or a decorator's call can run over several lines), or None if it does not end on
    witnessed lines, as a stale view may never."""
    text = lines[k].lstrip()
    tails = ("\ndef _(): pass",) if text.startswith("@") else ("", "\n pass")
    for e in range(k, k + 40):
        if e > k:
            if e not in lines:
                return None
            text += "\n" + lines[e]
        for t in tails:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    ast.parse(text + t)
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                continue
            return e
    return None


def _body_end(lines: dict[int, str], k: int, indent: Optional[list]) -> int:
    """The last line of the body of the def or class whose header starts on witnessed line ``k``,
    as far as the witnessed lines and the indentation profile (where known) show it: up to the
    next statement no deeper than the header. An unwitnessed line that the profile does not place
    ends it too: it may hold such a statement."""
    w = _width(lines[k])
    e = _header_end(lines, k) or k
    while True:
        y = e + 1
        v = indent[y - 1] if indent is not None and y <= len(indent) else None
        if v is None:
            if y not in lines or (_has_code(lines[y]) and _width(lines[y]) <= w):
                return e
        elif 0 <= v <= w:
            return e
        e = y


def _put_back(wit: dict, heads: list[int], lines: dict[int, str], total: Optional[int],
              indent: Optional[list], ends: dict[int, int], deadline: float) -> None:
    """Put the given-up definition lines ``heads`` (each with the rest of its header) back into
    ``wit`` where the file can keep them: it still compiles and keeps every line of code it kept.
    All at once if they fit, else one by one in line order, leaving out a line inside a def or
    class that stays given up (``ends``: the last line of each one's body), which would join
    whatever block comes before it."""
    def fits(base, extra):
        cand = dict(base)
        cand.update({x: lines[x] for x in extra})
        if not _compiles("\n".join(_assemble(cand, total, indent)) + "\n"):
            return None
        dropped = _FILL_FLAGS.get("dropped", ())
        if any(_has_code(cand[x]) for x in dropped if x in cand):
            return None
        for x in dropped:
            cand.pop(x, None)
        return cand
    groups = {k: range(k, (_header_end(lines, k) or k) + 1) for k in heads}
    got = fits(wit, [x for g in groups.values() for x in g])
    if got is None:
        got = dict(wit)
        for k in heads:
            if time.process_time() > deadline:
                break
            if not any(D < k <= e for D, e in ends.items() if D not in got):
                got = fits(got, groups[k]) or got
    wit.clear()
    wit.update(got)


def _orphans(src: str, lines: dict[int, str], kept: dict, ends: dict[int, int]) -> set[int]:
    """The kept lines that belong to a def or class outside every function whose header the build
    gave up (``ends``: the last line of each one's body): its body, and a class's decorators.
    Left in, they would join whatever block comes before (a method of the class above, a
    function the fill raises in), where a ``yield`` or a binding among them changes what that
    block means, and they would hold the place a stand-in for the definition needs."""
    out = src.split("\n")
    tree = ast.parse(src)

    def col(n):
        return len(out[n.lineno - 1][:n.col_offset].expandtabs(8))
    orphans: set[int] = set()
    for D, e in ends.items():
        w = _width(lines[D])
        if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               for n, _ in _enclosing(tree, col, D, w, len(out))):
            continue  # in a function: the fill raises before anything after it runs
        orphans |= {x for x in range(D + 1, e + 1) if x in kept}
        m = _DEF_NAME.match(lines[D])
        if m and lines[D].lstrip().startswith("class"):
            orphans |= {d for d in range(max(1, D - 40), D) if d in kept and lines[d].lstrip().startswith("@")
                        and _defined_name(lines, d) == (m.group(1), D)}
    return orphans


def _mangled(cls: str, name: str) -> str:
    """``name`` as Python stores it when a statement in class ``cls`` binds it."""
    if name.startswith("__") and not name.endswith("__") and cls.lstrip("_"):
        return "_" + cls.lstrip("_") + name
    return name


def _stand_in_lost(src: str, lost: Iterable[int], lines: dict[int, str], kept: dict,
                   ends: dict[int, int], indent: Optional[list] = None) -> Optional[str]:
    """Bind the name of each witnessed definition outside every function that the build gave up
    (``lost``: def or class lines, or decorators) to a stand-in that logs when used. Given up, a
    method would just be missing from its class: an AttributeError nobody logs.

    A def given up with no decorator, or whose decorators are kept, becomes a function that
    raises a gap at its line when called: a class that looks at the functions in its body (an
    ABC, attrs, pydantic, pytest's collection) sees one. Any other definition (a class, a def
    whose decorator was given up too or may be hidden) becomes ``__ghost_deco__``'s object, which
    raises on every use. A decorator given up before a def or class that is kept becomes one that
    stands in for it.

    A stand-in goes on a blank line from the definition's own line on, in the same blocks, before
    anything else there (a witnessed blank line taken for it is given up from ``kept``): it is
    bound when and where the definition would be, in the branch it is in. Else, for a definition
    whose blocks are all classes, unless a later statement of its scope binds the name again: on
    a blank line after the class's last statement, else at the end of the module. A module-level
    name gets one only if something else in the module could answer a lookup of it (another
    binding, a star import, a module ``__getattr__``): the partial-module hooks log every lookup
    that fails, while an ``except`` clause or an ``is`` test would use a stand-in silently. Left
    alone: a definition inside a function (the fill there raises), and one inside a def or class
    given up too (``ends``: the last line of each one's body), which stands in for it. None if the
    result does not compile."""
    lost = sorted(lost)
    if not lost:
        return src
    out = src.split("\n")[:-1]
    tree = ast.parse(src)

    def col_in(rows):  # in the filler's units: a tab reaches the next multiple of 8
        return lambda n: len(rows[n.lineno - 1][:n.col_offset].expandtabs(8))

    def blocks(t, rows, L, w):
        return [n for n, _ in _enclosing(t, col_in(rows), L, w, len(rows))]

    def place(start, w, want, text, own=None) -> bool:
        # text (own[1] on line own[0], if given) on the first blank line from start on where it
        # sits in the blocks want, before any statement shallower than w and any kept one at w
        nonlocal tree
        tries = 0
        for x in range(start, len(out) + 1):
            t = out[x - 1]
            if _has_code(t):
                if _width(t) < w or (_width(t) == w and x in kept):
                    return False
                continue
            if t.strip():
                continue
            tries += 1
            if tries > 20:
                return False
            rows = out[:x - 1] + [own[1] if own and x == own[0] else text] + out[x:]
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    nt = ast.parse("\n".join(rows) + "\n")
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                continue
            got = blocks(nt, rows, x, w)
            if [(type(n).__name__, n.lineno) for n in got] != want:
                continue
            if any(s.lineno == x for s in (_block_children(got[-1]) if got else nt.body)):
                out[x - 1] = rows[x - 1]
                kept.pop(x, None)
                tree = nt
                return True
        return False

    def hidden_deco(L, w):
        # by the profile, a hidden statement as deep as the def right above it: a decorator, maybe
        # (without the profile, assumption A3 takes hidden lines to change no definition)
        p = L - 1
        while p >= 1 and (p not in lines or not _has_code(lines[p])):
            v = indent[p - 1] if indent is not None and p <= len(indent) else None
            if p not in lines and v is not None and v >= 0:
                return v == w
            p -= 1
        return False

    def rebound(body, name, after):  # a later statement of the body binds the name again
        for x in body:
            if x.lineno <= after:
                continue
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if x.name == name:
                    return True
            elif any(isinstance(t, ast.Name) and t.id == name
                     for t in getattr(x, "targets", None) or [getattr(x, "target", None)]):
                return True
        return False

    def answered(name):  # a lookup of the module-level name could find something else
        if any(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == "__getattr__"
               for x in tree.body):
            return True
        for x in ast.walk(tree):
            if isinstance(x, (ast.Import, ast.ImportFrom)):
                if any(a.name == "*" or (a.asname or a.name.split(".")[0]) == name for a in x.names):
                    return True
            elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if x.name == name:
                    return True
            elif isinstance(x, ast.Global):
                if name in x.names:
                    return True
            elif isinstance(x, ast.Name) and x.id == name and not isinstance(x.ctx, ast.Load):
                return True
        return False

    tail: list[str] = []
    for L in lost:
        named = _defined_name(lines, L)
        if named is None or any(D < L <= e for D, e in ends.items()):
            continue
        name, at = named
        if at != L and at not in kept:
            continue  # the decorator of a definition given up too: stood in for with it
        w = _width(lines[L])
        around = blocks(tree, out, L, w)
        if w and not (around and w in {col_in(out)(x) for x in _block_children(around[-1])}):
            continue
        if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in around):
            continue
        cls = [n for n in around if isinstance(n, ast.ClassDef)]
        ind = _indent(lines[L])
        want = [(type(n).__name__, n.lineno) for n in around]
        ghost = f"{ind}{name} = {_STAND_IN.format(L)}"
        text, own, start = ghost, None, L
        if at != L:
            if out[L - 1].strip() in ("", _WAITING.format(L)) and all(
                    not _has_code(out[x - 1]) or out[x - 1].lstrip().startswith("@") for x in range(L + 1, at)):
                # in place (of the filler's def for the kept decorators above, if any): the
                # definition is never bound undecorated, not even while its scope runs
                out[L - 1] = ind + "@" + _DECO.format(L)
                continue
            node = next((s for s in (_block_children(around[-1]) if around else tree.body) if s.lineno == at), None)
            if node is None:
                continue
            start = node.end_lineno + 1
        else:
            head = lines[L].lstrip()
            decos = [d for d in range(max(1, L - 40), L) if d in lines and lines[d].lstrip().startswith("@")
                     and _defined_name(lines, d) == (name, L)]
            if not head.startswith("class") and all(d in kept for d in decos):
                fn = f"{ind}{'async def' if head.startswith('async') else 'def'} {name}(*a, **k): " \
                     f"__ghost_gap_at__(__file__, {L})"
                if decos and out[L - 1].strip() == _WAITING.format(L):
                    out[L - 1] = fn  # the def that the kept decorators wait for
                    continue
                if not decos:
                    # at its own line the loader of static facts gives it any hidden decorator
                    own = (L, fn)
                    if not hidden_deco(L, w):
                        text = fn
        if not cls and not answered(name):
            continue
        if place(start, w, want, text, own):
            continue
        if any(not isinstance(n, ast.ClassDef) for n in around) or rebound(
                cls[-1].body if cls else tree.body, name, at):
            continue  # in a branch, or bound again later: a stand-in out of place would be wrong
        if not cls:
            tail.append(text)
        elif not place(cls[-1].end_lineno + 1, w, want, text):
            path = cls[0].name + "".join("." + _mangled(p.name, c.name) for p, c in zip(cls, cls[1:]))
            tail += [f"try: {path}.{_mangled(cls[-1].name, name)} = {_STAND_IN.format(L)}",
                     f"except (Exception, {GAP_EXC}): {DATAGAP_NAME}({L})"]
    new = "\n".join(out + tail) + "\n"
    return new if _compiles(new) else None


def build_python_file(lines: dict[int, str], total: Optional[int],
                      indent: Optional[list] = None) -> tuple[Optional[str], str]:
    """Return (source, kind) for a partially witnessed Python file, or (None, 'stub').

    Witnessed lines are kept verbatim at their line numbers. When the assembled file does not
    parse (typically a window that starts inside a string or bracket, or inside a block whose
    opener was never witnessed), the first line of the offending witnessed segment is *demoted*
    to a gap and the file is rebuilt; ``build_python_file.last_kept`` records how many
    witnessed lines survived. Def and class lines (and decorators) given up that way, or to make
    room for a fill, are put back where the file can keep them; the kept body of one that cannot
    be is given up with it, and its name gets a stand-in (``_stand_in_lost``).

    ``indent``: the file's indentation profile (``ghostrepo.scope._indent_profile``; None where
    unknown), when its owner disclosed it. The filler then knows how far out each gap's hidden
    code reaches and stands in for exactly that, instead of for anything it could hold.
    """
    if indent is not None and (total is None or len(indent) != total):
        indent = None
    build_python_file.last_kept = 0
    build_python_file.last_module_gap = False
    build_python_file.last_kept_lines = None
    build_python_file.last_lost = {}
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
    tried: set[int] = set()  # definition lines given up whose putting back was tried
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
        except (SyntaxError, ValueError, RecursionError, MemoryError) as ex:
            L = getattr(ex, "lineno", None) or len(out)
            msg = str(getattr(ex, "msg", ex))
        else:
            for j in _FILL_FLAGS.get("dropped", ()):
                wit.pop(j, None)
            lost = {k: t for k, t in lines.items() if k not in wit and _DEF_START.match(t)
                    and (indent is None or k > len(indent) or indent[k - 1] != -1)}  # -1: inside a string
            ends = {D: _body_end(lines, D, indent) for D, t in lost.items() if not t.lstrip().startswith("@")}
            new = [k for k in sorted(lost) if k not in tried
                   and not any(D < k <= e for D, e in ends.items() if D in tried)]
            if new:
                tried.update(new)
                _put_back(wit, new, lines, total, indent, ends, t0 + REPAIR_SECONDS / 2)
                continue  # assemble what was put back: the file is always the last assembly
            orphans = _orphans(src, lines, wit, ends)
            if orphans:
                for j in orphans:
                    del wit[j]
                continue
            src = _stand_in_lost(_neutralize_openers(src), lost, lines, wit, ends, indent)
            if src is None:
                return None, "stub"
            build_python_file.last_kept = len(wit)
            # any gap may hide module-level statements (a dedent, then new definitions), so every
            # filled file is partial: lookups of its names that fail are logged
            build_python_file.last_module_gap = True
            build_python_file.last_kept_lines = sorted(wit)
            build_python_file.last_lost = lost
            return src, "filled"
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
build_python_file.last_lost = {}  # witnessed definition lines the build gave up, by line number


STUB_SRC = "__ghost_missing__(__name__)\n"
# A package's __init__.py known to exist whose statements the reconstruction does not know. The
# package imports (its known submodules do), with no names of its own, but what the real file runs
# is dropped: its imports and their order (two submodules that import each other may import only in
# the order it imports them), registrations, configuration. So running it is logged, as a stub
# module's import is, by the file itself: wherever it runs (a loader the hooks do not wrap too), and
# under whatever name (the record names the file where the name is not the file's: _ghost_stub_key).
INIT_STUB_SRC = "__ghost_init_stub__(__name__)\n"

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
        with open(_gp.join(_ghost_root, ".ghost_partial")) as fh:
            return {_gp.realpath(_gp.join(_ghost_root, ln.strip())) for ln in fh if ln.strip()}
    except Exception:
        return set()
_ghost_partial = _ghost_partial_set() if _ghost_root else set()
# One of those modules run as a program (python tools/tool.py, or a script whose first line runs a
# Python) runs as __main__, not through the loader below: its unknown module-level lines run as
# nothing. (python -m: see _GhostPartialLoader.get_code)
if _ghost_partial and _gsys.argv and _gsys.argv[0] not in ("", "-c", "-m"):
    try:
        _gx = _gp.realpath(_gsys.argv[0])
        if _gx in _ghost_partial:
            _ghost_note("datagap", _gp.relpath(_gx, _ghost_root))
    except Exception:
        pass
def _ghost_import(*a, **k):
    return builtins.__import__(*a, **k)
# The trampoline is a frame between an import statement and the import system: filed under the import
# system's name, which warnings skip, so a module that warns at import with stacklevel=2 still names
# its importer.
_ghost_import.__code__ = _ghost_import.__code__.replace(co_filename="<frozen importlib._bootstrap>")
class _GhostBuiltins(dict):
    # Reads the live builtins module on every lookup, so a test that patches a builtin
    # (mock.patch("builtins.open")) is seen by a partial module as by any other. Before 3.11.8 and
    # 3.12.2 (the tasks run 3.9), CPython also reads the running frame's builtins from the dict
    # itself, without __getitem__: __import__ for an import statement, and getattr, iter and
    # reversed when the module's code reduces a method or an iterator (the C pickler, a __reduce__
    # call); a dict without them fails there with a bare "AttributeError: getattr". So the dict
    # holds a copy of the builtins, taken when the module runs (a later patch of getattr, iter or
    # reversed is not seen there), and a trampoline for __import__, which tests patch.
    __slots__ = ("_where", "_unsure")
    def __init__(self):
        dict.__init__(self, builtins.__dict__, __import__=_ghost_import)
        self._unsure = None
    def __reduce_ex__(self, protocol):
        # copied, deep-copied or pickled, it is what a real module's __builtins__ is, the builtins
        # dict; by default it would be rebuilt without __init__ and its items replayed through
        # __setitem__ into the live module
        return dict, (), None, None, iter(builtins.__dict__.items())
    def __getitem__(self, key):
        try:
            return builtins.__dict__[key]
        except KeyError:
            pass
        # with the module's static facts, only a name that a hidden line of it binds (or a line a
        # patch added that the reconstruction lacks) can be missing because of the reconstruction:
        # a witnessed statement that binds or does something in the namespace, put in a def, class
        # or branch not its own, does not run (_gx_placed); any other miss is the real module's own
        # (a NameError a try/except expects, say), unless a witnessed raise, break or continue the
        # build put in another branch skipped a binding, or a line a patch added in a class sits in
        # another branch than its own (under a hidden else: _gx_placed). Without them every miss is
        # logged.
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
            sub = pkgdir and (_gp.exists(_gp.join(pkgdir, name + ".py"))
                              or _gp.isdir(_gp.join(pkgdir, name)))
            if not sub and (unsure is None or name in unsure):
                _ghost_note("undef", where + "." + name)
        raise AttributeError("module " + repr(modname) + " has no attribute " + repr(name))
    return __getattr__
class _GhostPartialLoader:
    def __init__(self, inner, where, source=None):
        self._inner = inner
        self._where = where
        self._source = source  # its reader, where the inner loader serves no source (_GhostRewrittenSource)
    def create_module(self, spec):
        return self._inner.create_module(spec)
    def exec_module(self, module):
        d = module.__dict__
        b = _GhostBuiltins()
        b._where = self._where
        d["__builtins__"] = b
        origin = getattr(module, "__file__", None) or ""
        pkgdir = _gp.dirname(origin) if origin.endswith("__init__.py") else None
        d["__getattr__"] = _ghost_getattr(module.__name__, self._where, pkgdir)
        src = self._inner if self._source is None else self._source
        fix = getattr(self._source, "fix", None)
        facts = _ghost_facts.get(self._where)
        if facts:
            try:
                known = _ghost_known_entry(self._where)
                if known is None:  # which of its lines are witnessed, and so where they stand, is unknown
                    raise LookupError(self._where)
                code, stale, unsure = _ghost_facts_code(src.get_source(module.__name__), facts, origin,
                                                        known[0], fix)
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
        code = _ghost_lost_code(src, module.__name__, origin, self._where, fix)
        if code is not None:  # stand-ins for definitions the build gave up: see _gx_lost_sigs
            exec(code, d)
            return None
        return self._inner.exec_module(module)
    def get_code(self, fullname):
        # the module's code, asked for by something other than the import system (runpy, for
        # python -m: it runs the code as __main__, not through exec_module, so the module's
        # unknown module-level lines would run as nothing)
        _ghost_note("datagap", self._where)
        return self._inner.get_code(fullname)
    def __getattr__(self, name):
        if name in ("_inner", "_where", "_source"):  # a copy or an unpickled loader has no state yet: no recursion
            raise AttributeError(name)
        return getattr(self._inner, name)
# exec_module is a frame between a module's code and the import system: filed under the import
# system's name, which warnings skip, a module that warns at import with stacklevel=2 names its
# importer (and module-scoped warning filters match) as in the real repository
_ghost_frozen_external = "<frozen importlib._bootstrap_external>"
_GhostPartialLoader.exec_module.__code__ = _GhostPartialLoader.exec_module.__code__.replace(
    co_filename=_ghost_frozen_external)
_ghost_partial_exec = _GhostPartialLoader.exec_module.__code__
def _ghost_manifest(name):
    try:
        with open(_gp.join(_ghost_root, name)) as fh:
            return {ln.rstrip("\\n") for ln in fh if ln.strip()}
    except Exception:
        return set()
_ghost_nsrel = _ghost_manifest(".ghost_nsdirs") if _ghost_root else set()
_ghost_nsdirs = {_gp.realpath(_gp.join(_ghost_root, d)) for d in _ghost_nsrel}
# The other directories whose __init__.py the reconstruction does not know (write_unknown_inits:
# one that holds no Python file, and the top-level src). Nothing takes one for a package unless the
# run imports it as one: that import, and what is asked of the package then, is logged as a
# stand-in's is, but not a probe of its file (_ghost_absent), nor its place on sys.path
# (_ghost_paths_reached). (write_unknown_inits walks no link: each is below the real root as listed.)
_ghost_nsimport = ({_gp.join(_gp.realpath(_ghost_root), d) for d in _ghost_manifest(".ghost_nsimport")}
                   if _ghost_root else set())
_ghost_ns_gone = set()
def _ghost_ns_removed(args):
    # os.remove, or os.rename away (args: the audit event's), of a stand-in's __init__.py: the real
    # directory has none afterwards either (_ghost_ns_gone, in this process). Unless the run made
    # one here, the call fails here, and in the real repository only if it has none: logged.
    try:
        fd = args[1] if len(args) == 2 else args[2]
        a = _ghost_opened(args[0], None if fd == -1 else fd)
        if a is None or _gp.basename(a) != "__init__.py":
            return
        n = _gp.realpath(_gp.dirname(a))
        if n not in _ghost_nsdirs and n not in _ghost_nsimport:
            return
        try:
            _g_lstat(a)
        except OSError:
            g = ("nsinit", _gp.relpath(n, _gp.realpath(_ghost_root)))
            noted = globals().get("_ghost_probes_noted")  # (once, with the use of it: _ghost_use_gap)
            if noted is None or g not in noted:
                _ghost_note(*g)
                if noted is not None:
                    noted.add(g)
        _ghost_ns_gone.add(n)
    except Exception:
        pass
# The real package of a namespace stand-in is a regular one: it has a file (a location, a cached
# file, a source), its loader reads its data and resources, and its names include what the file
# defines. Asking the stand-in for any of these is logged ("nsinit").
def _ghost_ns_asked(loader):
    # unless the import system or a tool asks
    try:
        if not _ghost_by_importer():
            _ghost_note("nsinit", _gp.dirname(loader._where))
    except Exception:
        pass
def _ghost_ns_getattr(modname, where, pkgdir):
    names = _ghost_getattr(modname, where, pkgdir)
    def __getattr__(name):
        if name in ("__file__", "__cached__"):
            f = _gsys._getframe(1).f_code
            # inspect.getmodule asks every module in turn, to map a file to its module
            if not (f.co_name == "getmodule" and f.co_filename.endswith("inspect.py")) and not _ghost_by_importer():
                _ghost_note("nsinit", _gp.dirname(where))
        return names(name)
    return __getattr__
class _GhostNamespaceLoader:
    # a namespace package over a directory whose __init__.py the reconstruction does not know
    def __init__(self, where, pkgdir):
        self._where = where
        self._pkgdir = pkgdir
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        # Importing the real package runs that file: what it defines, and which submodules it
        # imports in which order (two that import each other may work only in the order it
        # imports them), is unknown. So the import is logged, unless the run has removed the
        # file by now (_ghost_ns_removed): the real directory has none then either.
        self._fit(module)
        if _gp.realpath(self._pkgdir) not in _ghost_ns_gone:
            _ghost_note("nsinit", _gp.dirname(self._where))
    def _fit(self, module):
        d = module.__dict__
        d["__getattr__"] = _ghost_ns_getattr(module.__name__, self._where, self._pkgdir)
        def __dir__():
            _ghost_ns_asked(self)
            return list(d)
        d["__dir__"] = __dir__
    def is_package(self, fullname):
        return True
    def get_data(self, path):  # pkgutil.get_data
        _ghost_note("nsinit", _gp.dirname(self._where))
        import io
        with io.FileIO(path, "r") as fh:
            return fh.read()
    def get_resource_reader(self, fullname):  # importlib.resources: none, as for a namespace
        _ghost_note("nsinit", _gp.dirname(self._where))
        return None
    def __getattr__(self, name):  # get_filename, get_source, get_code
        if not name.startswith("_"):
            _ghost_ns_asked(self)
        raise AttributeError(name)
class _GhostNamespaceSpec(type(_gsys.__spec__)):
    # the stand-in has no origin (importlib.resources.files on 3.9, and importlib_resources'
    # fallback, locate the package's files from it), location or cached file
    @property
    def origin(self):
        _ghost_ns_asked(self.loader)
        return self.__dict__.get("origin")
    @origin.setter
    def origin(self, value):
        self.__dict__["origin"] = value
    @property
    def has_location(self):
        _ghost_ns_asked(self.loader)
        return self._set_fileattr
    @has_location.setter
    def has_location(self, value):
        self._set_fileattr = bool(value)
    @property
    def cached(self):
        _ghost_ns_asked(self.loader)
        return self._cached
    @cached.setter
    def cached(self, value):
        self._cached = value
_ghost_paths_real = {}
_ghost_paths_noted = set()
import _frozen_importlib_external as _gfxp
def _ghost_paths_reached(spec, path_asked):
    # A directory whose __init__.py the reconstruction does not know, put on sys.path itself:
    # something (pytest's rootdir-based import, for one) took it for a plain directory, so
    # modules below it import under other names than in the real repository, where an
    # __init__.py would make it a package. What runs then depends on a file nobody saw, once an
    # import searches the directory (one on sys.path that no import searches changes nothing).
    # A top-level import that the path-based finder was asked for searched every entry if it
    # found nothing, a namespace package or a module only a later finder knows; one that found a
    # module in an entry searched those up to it; a built-in or frozen one searched none.
    reals = []
    for p in list(_gsys.path):
        rp = ""
        if isinstance(p, str):
            try:
                k = p if _gp.isabs(p) else (p, _gosn.getcwd())  # a relative entry follows the directory
                rp = _ghost_paths_real.get(k)
                if rp is None:
                    rp = _ghost_paths_real[k] = _gp.realpath(p or _gosn.getcwd())
            except Exception:
                rp = ""
        reals.append(rp)
    pending = [i for i, rp in enumerate(reals) if rp in _ghost_nsdirs and rp not in _ghost_paths_noted]
    if not pending:
        return
    upto = len(reals) if path_asked else -1
    if spec is not None and not (spec.loader is None and spec.submodule_search_locations is not None):
        o = spec.origin
        if o and _gp.isabs(o):
            d = _gp.dirname(o)
            if spec.submodule_search_locations is not None:
                d = _gp.dirname(d)  # a package's __init__ is in its own directory
            d = _gp.realpath(d)
            upto = next((i for i, rp in enumerate(reals) if rp == d), upto)
    for i in pending:
        if i <= upto and reals[i] not in _ghost_paths_noted:
            _ghost_paths_noted.add(reals[i])
            _ghost_note("nsinit", _gp.relpath(reals[i], _ghost_root))
def _ghost_finders_after(cls):
    # the finders the import system asks after cls (all of them if cls is not on sys.meta_path):
    # the ones before it were asked already, and a finder asked twice shows it to a test
    mp = _gsys.meta_path
    i = next((k for k, f in enumerate(mp) if f is cls), -1)
    return [f for f in mp[i + 1:] if f is not _GhostMissingFinder and hasattr(f, "find_spec")]
class _GhostPartialFinder:
    # Asks the finders after it, as the import system would next (one that raises raises as it
    # would there), and fits the loader of a partial module or of a namespace stand-in to what they
    # find. Its own work never raises where the import would not (built-in modules after the run's
    # working directory was removed, say).
    @classmethod
    def find_spec(cls, name, path=None, target=None):
        asked = False
        for f in _ghost_finders_after(cls):
            asked = asked or f is _gfxp.PathFinder
            spec = f.find_spec(name, path, target)
            if spec is None:
                continue
            if path is None and _ghost_nsdirs:
                try:
                    _ghost_paths_reached(spec, asked)
                except Exception:
                    pass
            try:
                o = spec.origin
                if (o and spec.loader is not None and _gp.isabs(o)  # not "built-in" or "frozen"
                        and _gp.realpath(o) in _ghost_partial):
                    spec.loader = _GhostPartialLoader(spec.loader, _gp.relpath(o, _ghost_root))
                elif spec.loader is None and spec.submodule_search_locations is not None and (
                        _ghost_nsdirs or _ghost_nsimport):
                    for loc in list(spec.submodule_search_locations):
                        rp = _gp.realpath(loc)
                        if rp in _ghost_nsdirs or rp in _ghost_nsimport:
                            where = _gp.join(_gp.relpath(loc, _ghost_root), "__init__.py")
                            spec.loader = _GhostNamespaceLoader(where, loc)
                            spec.__class__ = _GhostNamespaceSpec
                            break
            except Exception:
                pass
            return spec
        if path is None and _ghost_nsdirs:
            try:
                _ghost_paths_reached(None, asked)
            except Exception:
                pass
        return None
if _ghost_partial or _ghost_nsdirs or _ghost_nsimport:
    _gsys.meta_path.insert(0, _GhostPartialFinder)
# A package that a namespace line of setuptools' in a .pth file made at startup, before these
# hooks, from the tree (runner._retargeted_pth_line tags the spec it made it from): over a
# directory whose __init__.py the reconstruction does not know, or one it lacks, where the real
# repository's line made the regular package of that __init__.py (not run, but with its file, its
# location and a loader that reads its data). It becomes the stand-in the finder above makes of
# such a directory, which logs what is asked of the file ("nsinit"); made so, it logs nothing: the
# real line makes its package from the spec without running the file (a reload runs it, and is
# logged). A package that the line made otherwise, or that another distribution's line made, is
# the real repository's. And a directory of the tree that such a line put into a namespace
# package's __path__ is one the real checkout has (the install wrote the line from it): where the
# reconstruction lacks it, it is known to exist and not made (_ghost_unmade, below), whether or
# not a trace showed it.
_ghost_pth_lacks = set()
def _ghost_pth_standins():
    rootp = _gp.realpath(_ghost_root)
    roots = (_gp.abspath(_ghost_root) + _gos.sep, rootp + _gos.sep)
    nsloader = getattr(_gfxp, "NamespaceLoader", None) or _gfxp._NamespaceLoader
    for mod in list(_gsys.modules.values()):
        if type(mod) is not type(_gsys):
            continue  # (module_from_spec made it; another kind may load itself when asked anything)
        try:
            for loc in list(mod.__dict__.get("__path__") or ()):
                if isinstance(loc, str) and loc.startswith(roots) and not _gp.isdir(loc):
                    _ghost_pth_lacks.add(_gp.relpath(_gp.realpath(loc), rootp))
            spec = mod.__dict__.get("__spec__")
            if not vars(spec).pop("_ghost_pth", None) or spec.origin is not None or not (
                    spec.loader is None or isinstance(spec.loader, nsloader)):
                continue
            for loc in list(spec.submodule_search_locations or ()):
                rp = _gp.realpath(loc)
                if rp.startswith(rootp + _gos.sep) and (rp in _ghost_nsdirs or rp in _ghost_nsimport
                                                        or not _gp.isdir(rp)):
                    loader = _GhostNamespaceLoader(_gp.join(_gp.relpath(rp, rootp), "__init__.py"), loc)
                    spec.loader = mod.__loader__ = loader
                    spec.__class__ = _GhostNamespaceSpec
                    if "__file__" in vars(mod) and mod.__file__ is None:
                        del mod.__file__  # (module_from_spec sets it so for a namespace package)
                    loader._fit(mod)
                    break
        except Exception:
            pass
if _ghost_root:
    _ghost_pth_standins()
# Who is reading or listing: the innermost frame that is not plumbing decides. The import system
# (with the standard library's imp.find_module, which pytest before 5 imports test modules with,
# and pkgutil.extend_path looking for a namespace package's .pkg file), package-metadata
# discovery, source display (tracebacks, linecache), the debugger (the standard library's pdb: its
# .pdbrc, which every doctest run looks for), coverage measuring (coverage, and its pytest plugin)
# and the test runner itself read Python files as code, and other files and directories, for their
# own ends ("tool"); os/pathlib/glob, py.path (in pytest's tree since pytest 7.2, but a path
# library that tests use as tmpdir, rootdir, request.fspath), resource readers, tokenize.open (how
# linters read a file), configparser (how coverage reads the configuration files it may find) and
# inspect act for whoever called them ("neutral": linecache, or a linter reading source); any other
# frame, the program's code or a library it called (one with a module named pdb.py too), is the
# program reading data.
_ghost_tool_parts = tuple(x.replace("/", _gos.sep) for x in (
    "/_pytest/", "/pluggy/", "/coverage/", "/pytest_cov/", "/importlib/metadata", "/importlib_metadata/",
    "/importlib/_bootstrap", "/linecache.py", "/traceback.py"))
_ghost_pdb = _gp.join(_gp.dirname(_gos.__file__), "pdb.py")
_ghost_imp = _gp.join(_gp.dirname(_gos.__file__), "imp.py")
_ghost_pkgutil = _gp.join(_gp.dirname(_gos.__file__), "pkgutil.py")
_ghost_tempfile = _gp.join(_gp.dirname(_gos.__file__), "tempfile.py")  # (the standard library's, not a module so named)
_ghost_importlib = _gp.join(_gp.dirname(_gos.__file__), "importlib", "__init__.py")  # (import_module, reload)
_ghost_pypath_parts = tuple(x.replace("/", _gos.sep) for x in ("/_pytest/_py/", "/py/_path/", "/py/_error.py"))
_ghost_neutral_parts = tuple(x.replace("/", _gos.sep) for x in (
    "/os.py", "/posixpath.py", "/ntpath.py", "/genericpath.py", "/pathlib.py", "/pathlib/", "/glob.py",
    "/fnmatch.py", "/shutil.py", "/_pyio.py", "/io.py", "/codecs.py", "/functools.py", "/contextlib.py",
    "/importlib/resources", "/importlib/readers.py", "/importlib/_adapters.py", "/importlib/_common.py",
    "/importlib/abc.py", "/importlib_resources/", "/pkg_resources/", "/tokenize.py", "/inspect.py",
    "/configparser.py")) + _ghost_pypath_parts
# A loader's readers serve the import (get_code compiling what it reads) and anyone else who calls
# them: pkgutil.get_data, a documentation tool's loader.get_source. They act for their caller.
_ghost_load_reads = ("get_data", "get_source", "open_resource")
# A module's code read to run it (get_code, which exec_module and load_module call) is read for
# whoever named its file: the import system, for a module an import names (it passes
# _find_and_load) or that these hooks' loaders load (only it and runpy set one up); else whoever
# made a loader of the path and runs it (spec_from_file_location and exec_module, a
# SourceFileLoader's load_module, imp.load_source), the program or a tool (pytest's importlib
# import mode, which reads its test modules so). The import system's own steps in between act for
# them, and so does imp (but its find_module, which looks for a module as the import system does).
# But the import system's own finders make no spec for a file that is not there (a FileFinder lists
# the directory first): a missing file read under _find_and_load (missing: the caller says so) was
# named by a finder someone else put on sys.meta_path, the program's (a plugin finder that maps a
# name to its file) or a library's acting for it, and is read for whoever imported it.
_ghost_load_steps = ("get_code", "exec_module", "load_module")
_ghost_by_name = ("_find_and_load", "_find_and_load_unlocked")
def _ghost_by_importer(missing=False):
    try:
        f = _gsys._getframe(1)
    except Exception:
        return False
    rootp = _gp.realpath(_ghost_root) + _gos.sep if _ghost_root else None
    load = False  # (past a module's code being read to run it)
    past = False  # (past the import that read a missing file, up to whoever imported it)
    while f is not None:
        fn = f.f_code.co_filename
        if past and (fn.startswith(("<frozen importlib", "<frozen zipimport")) or fn == _ghost_importlib):
            f = f.f_back
            continue
        past = False
        if fn == _ghost_here:
            if load:
                return True  # (a loader of these hooks: the partial loader's get_code, for runpy)
        elif fn.startswith("<frozen "):
            if fn.startswith(("<frozen importlib", "<frozen zipimport")):
                n = f.f_code.co_name
                if f.f_code is _ghost_partial_exec:
                    return True
                if load and n in _ghost_by_name:
                    if not missing:
                        return True
                    load, past = False, True
                elif n in _ghost_load_steps:
                    load = True
                elif not load and n not in _ghost_load_reads:
                    return True
        elif rootp and _gp.realpath(fn).startswith(rootp):
            return False  # the repository's own code (or its tests)
        elif (fn == _ghost_pdb or (fn == _ghost_imp and f.f_code.co_name == "find_module")
              or (fn == _ghost_pkgutil and f.f_code.co_name == "extend_path")
              or (any(x in fn for x in _ghost_tool_parts) and not any(x in fn for x in _ghost_pypath_parts))):
            return True
        elif fn != _ghost_imp and not any(x in fn for x in _ghost_neutral_parts):
            return False
        f = f.f_back
    return True  # no program frame at all: the interpreter itself (e.g. printing a traceback)
# What a missing path under the repository means. One known to exist that the reconstruction does
# not make (an ls name without an extension, see GhostRepo.from_world), or any path below one (its
# contents are unknown), or below a name with a dot known only to exist (made as an empty file, it
# may be a directory: changelog.d, conda.recipe), is a gap wherever it is probed, read, listed, run
# or used otherwise ("pathgap"), and so is the __init__.py of a package that the stand-ins above
# import as a namespace ("nsinit"). Any other missing path may be missing from the real repository
# too: programs look for optional files all the time ("nofile", the lowest tier). But a program
# that probes one (os.path.exists, a library looking for its configuration file), lists one (a
# glob in it) or reads one (opens it to read, runs it) where the real repository may hold it would
# find there what the reconstruction does not know, and go another way, as with a file it has in
# part: that probe, listing or read is a data gap (_ghost_may_hold). A module file (.py) is no
# exception: the import system looks for modules unseen by these hooks (a failed import is the
# module machinery's to log), and whoever else looks for one decides on what it finds (a script
# the tests run, isort placing an import). Tests and the verifier's other files (conftest.py,
# pytest's configuration: _ghost_given) are copied whole; caches (.pyc) and package metadata are
# not the reconstruction's to know.
_g_stat, _g_lstat, _g_access = _gos.stat, _gos.lstat, _gos.access  # unwrapped (see below)
class _GhostOsFunc:
    # A function of os that the hooks wrap (the probes below; a footprint's os.stat): an object, not
    # a function, since pathlib's accessor (Python < 3.11) takes os.stat into its class body, where
    # a function would bind as a method. To a program it is the builtin it wraps: its name, module,
    # docs, signature (through __wrapped__) and kind (inspect.isbuiltin), its copies are itself,
    # and it pickles as the attribute of os it is. What still shows: its type, and its frame, in a
    # traceback and against the recursion limit.
    __slots__ = ("_f",)
    def __init__(self, f):
        self._f = f
    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        for k in ("__module__", "__doc__"):  # a class statement sets its own
            type.__setattr__(cls, k, _GhostOsFunc.__dict__[k])
    def __call__(self, *a, **k):
        return self._f(*a, **k)
    def __getattr__(self, name):  # __name__, __qualname__, __self__, __text_signature__
        if name == "_f":  # not set yet: no recursion
            raise AttributeError(name)
        return getattr(self._f, name)
    __doc__ = property(lambda self: self._f.__doc__)
    __module__ = property(lambda self: self._f.__module__)
    __wrapped__ = property(lambda self: self._f)
    __class__ = property(lambda self: self._f.__class__)
    def __repr__(self):
        return repr(self._f)
    def __reduce__(self):
        return getattr, (_GhostImport(_gos.__name__), self._f.__name__)
    def __copy__(self):
        return self
    def __deepcopy__(self, memo):
        return self
class _GhostImport:
    # pickled, an import of the named module (a module itself cannot be pickled)
    __slots__ = ("_n",)
    def __init__(self, n):
        self._n = n
    def __reduce__(self):
        return __import__, (self._n,)
def _ghost_wrap_os(name, cls):
    # os.<name> becomes cls(os.<name>), in os, in the os.supports_* sets that say what it accepts
    # (shutil.rmtree picks its method by them), and in pathlib's accessor if pathlib was imported
    # before these hooks (a .pth file)
    f = getattr(_gos, name)
    w = cls(f)
    for s in (_gos.supports_dir_fd, _gos.supports_fd, _gos.supports_follow_symlinks, _gos.supports_effective_ids):
        if f in s:
            s.add(w)
    setattr(_gos, name, w)
    pl = _gsys.modules.get("pathlib")
    if pl is not None and hasattr(pl, "_NormalAccessor") and name in ("stat", "lstat"):
        setattr(pl._NormalAccessor, name, w)
    return w
# The "open" audit event names a path, but not the directory descriptor a relative one is relative
# to (shutil.rmtree, os.fwalk and an opener open each name below a directory so). Where a hook reads
# what is opened, os.open is wrapped to tell which descriptor the call it makes is relative to; the
# name is resolved through it (/proc/self/fd, see _ghost_opened).
import _thread as _gthread
_ghost_at = _gthread._local()
class _GhostOpenAt(_GhostOsFunc):
    __slots__ = ()
    def __call__(self, *a, **k):
        d = k.get("dir_fd")
        if d is None:
            return self._f(*a, **k)
        was = getattr(_ghost_at, "fd", None)
        _ghost_at.fd = d
        try:
            return self._f(*a, **k)
        finally:
            _ghost_at.fd = was
_ghost_open_at = []
def _ghost_track_open_at():
    if not _ghost_open_at:
        _ghost_open_at.append(_ghost_wrap_os("open", _GhostOpenAt))
_ghost_at_blind = []
def _ghost_opened(p, dir_fd=None):
    # the absolute path a path argument names: relative to dir_fd (the descriptor of the os.open
    # call being made, if none is given), else to the working directory. None if it names no path
    # in a tree: the descriptor is not open, not a directory, or a directory since removed. Where an
    # open descriptor's path cannot be read (no /proc), where the name goes is unknown: that is
    # logged once per process as a hook failure, and the open is not read either.
    p = _gosn.fsdecode(_gosn.fspath(p))
    if _gp.isabs(p):
        return _gp.normpath(p)
    if dir_fd is None:
        dir_fd = getattr(_ghost_at, "fd", None)
    if dir_fd is None:
        return _gp.abspath(p)
    try:
        base = _gosn.readlink("/proc/self/fd/%d" % dir_fd)
    except Exception as ex:
        try:
            _g_fstat(dir_fd)
        except Exception:
            return None  # not an open descriptor: the open fails
        if not _ghost_at_blind:
            _ghost_at_blind.append(dir_fd)
            _ghost_note("hookfail", "open relative to a directory descriptor " + type(ex).__name__)
        return None
    if not _gp.isabs(base) or base.endswith(" (deleted)"):
        return None
    return _gp.normpath(_gp.join(base, p))
_ghost_rootp = tuple({_gp.abspath(_ghost_root) + _gos.sep, _gp.realpath(_ghost_root) + _gos.sep}) if _ghost_root else ()
_ghost_unmade = {x.replace("/", _gos.sep) for x in _ghost_manifest(".ghost_unmade")} if _ghost_root else set()
_ghost_unmade |= _ghost_pth_lacks  # (namespace directories the install names: see _ghost_pth_standins)
_ghost_named_rel = {x.replace("/", _gos.sep) for x in _ghost_manifest(".ghost_name_only")} if _ghost_root else set()
_ghost_whole_rel = {x.replace("/", _gos.sep) for x in _ghost_manifest(".ghost_complete_dirs")} if _ghost_root else set()
# Paths a verifier footprint's run touched that the repository lacks (.ghost_known_absent): what a
# run finds at or below one is what it, a patch or the test patch made there, in the real checkout
# as here, so missing there is no gap.
_ghost_absent_rel = {x.replace("/", _gos.sep) for x in _ghost_manifest(".ghost_known_absent")} if _ghost_root else set()
_ghost_removed_rel = {x.replace("/", _gos.sep) for x in _ghost_manifest(".ghost_removed")} if _ghost_root else set()
def _ghost_rel(path):
    for r in _ghost_rootp:
        if path.startswith(r):
            return path[len(r):]
    return None
def _ghost_whole(parts):
    return any(x in ("tests", "test", "testing", "__pycache__") or x.endswith((".egg-info", ".dist-info"))
               for x in parts)
# The verifier's files outside its directories, which a build copies whole from the verifier's
# checkout wherever they are (cli.VERIFIER_FILES and is_verifier, HARNESS in scripts/dyn_run.py):
# the test runner's conftest.py and configuration files, and test modules. One missing here is
# missing from the real repository too, as anything in a test directory is (_ghost_whole)
_ghost_given_names = frozenset(("conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "tox.ini",
                                "setup.cfg", "pyproject.toml"))
def _ghost_given(name):
    return name in _ghost_given_names or (name.endswith(".py") and (name[:5] == "test_" or name.endswith("_test.py")))
def _ghost_known_absent(rel):
    # rel exists, or the deepest path above it that exists is a directory the reconstruction has
    # whole (.ghost_complete_dirs) or a regular file (one the build copied in): then a missing rel
    # is missing from the real repository too
    d = rel
    while d:
        try:
            st = _g_lstat(_gp.join(_ghost_root, d))
        except OSError:
            d = _gp.dirname(d)
            continue
        return d == rel or d in _ghost_whole_rel or st.st_mode & 0o170000 == 0o100000
    return "." in _ghost_whole_rel
def _ghost_removed(rel):
    # a path the patch deleted or renamed away, or one below it (.ghost_removed): the patched real
    # repository lacks it too
    return any(rel == r or rel.startswith(r + _gos.sep) for r in _ghost_removed_rel)
def _ghost_at_absent(rel):
    # rel is at or below a path the verifier footprint's run found missing (.ghost_known_absent)
    r = rel
    while r and _ghost_absent_rel:
        if r in _ghost_absent_rel:
            return True
        r = _gp.dirname(r)
    return False
def _ghost_absent_off():
    # What is at or below a path the verifier footprint's run found missing, the run, the patch or
    # the test patch made, in the real repository too, so listing it is no gap: not once a process
    # of the run has moved there a directory of the repository that the reconstruction may hold in
    # part, or started a program that may have (a copy whose names are not all seen, a program
    # that runs others, one these hooks do not know). The run's marker, beside its log: any
    # process of the run may have made it
    if not _ghost_log:
        return True
    try:
        _g_lstat(_ghost_log + ".absent_off")
        return True
    except OSError:
        return False
    except Exception:
        return True
def _ghost_absent_taint():
    try:
        if _ghost_log and (_ghost_absent_rel or _ghost_made_marked()):
            _g_osclose(_g_osopen(_ghost_log + ".absent_off", _gos.O_WRONLY | _gos.O_CREAT, 0o644))
    except Exception:
        pass
def _ghost_absent_moved(args):
    # os.rename of a directory of the repository (args: the audit event's) that may hold what the
    # reconstruction lacks: that goes with it, wherever it goes
    try:
        a = _ghost_opened(args[0], None if args[2] == -1 else args[2])
        if a is not None and _ghost_dir_unknown(_gp.join(_gp.realpath(_gp.dirname(a)), _gp.basename(a))):
            _ghost_absent_taint()
    except Exception:
        pass
def _ghost_dir_unknown(a):
    # a (an absolute path, any link above it resolved) is a directory of the repository that may
    # hold what the reconstruction lacks: not at or below a path the footprint's run found missing,
    # not one this process made, not known whole with all below it
    try:
        if _g_lstat(a).st_mode & 0o170000 != 0o040000:
            return False  # (a link is moved, not what it points to)
    except OSError:
        return False  # (nothing there: nothing moves)
    ra = _ghost_rel(a)
    return not (ra is None or _ghost_at_absent(ra) or _ghost_made_here(a) or _ghost_subtree_known(a))
# The directories this process made (os.mkdir, which mkdtemp and makedirs call) where nothing was:
# one renamed into place (a temporary directory, pytest's cache) holds what the run put there, and
# what is missing below one is missing from the real repository too (_ghost_may_hold), unless a
# process of the run may have moved there what the reconstruction lacks: any process of it notes
# that (_ghost_absent_taint) once one has made such a directory (the run's marker, beside its log)
_ghost_made_dirs = set()
_ghost_made_mark = []  # (this process wrote the marker)
def _ghost_made_marked():
    try:
        return bool(_ghost_made_mark) or (_ghost_log and _g_lstat(_ghost_log + ".made") is not None)
    except Exception:
        return False
def _ghost_made(args):
    try:
        a = _ghost_opened(args[0], None if args[2] == -1 else args[2])
        if a is None:
            return
        try:
            _g_lstat(a)
            return  # something is there: the call fails (makedirs' exist_ok), and it is not this process's
        except OSError:
            pass
        a = _gp.join(_gp.realpath(_gp.dirname(a)), _gp.basename(a))
        up = _gp.dirname(a)
        r, ru = _ghost_rel(a), _ghost_rel(up)
        ok = (r is None or up in _ghost_made_dirs or _ghost_at_absent(r)
              or (ru is not None and (ru in _ghost_whole_rel or _ghost_whole(ru.split(_gos.sep))))
              or up in globals().get("_ghost_cdirs", ()))
        if not ok:
            mk = getattr(getattr(_gsys.modules.get("tempfile"), "mkdtemp", None), "__code__", None)
            f = _gsys._getframe(1) if mk is not None else None
            while f is not None:
                if f.f_code is mk:  # (tempfile's own, not a function of that name)
                    ok = True
                    break
                f = f.f_back
        if ok:
            _ghost_made_dirs.add(a)
            if r is not None and _ghost_log and not _ghost_made_mark:
                _g_osclose(_g_osopen(_ghost_log + ".made", _gos.O_WRONLY | _gos.O_CREAT, 0o644))
                _ghost_made_mark.append(True)
    except Exception:
        pass
def _ghost_made_here(a):
    # a, or a directory above it in the repository, is one this process made
    while _ghost_rel(a) is not None:
        if a in _ghost_made_dirs:
            return True
        a = _gp.dirname(a)
    return False
def _ghost_subtree_known(top):
    # every directory at or below top has its entries known: a test directory (copied whole), or
    # one known complete (.ghost_complete_dirs). Listed from these hooks' own frames, which the
    # list hook does not take for the program's listings
    try:
        stack = [top]
        while stack:
            d = stack.pop()
            r = _ghost_rel(d)
            if r is None:
                return False
            if _ghost_whole(r.split(_gos.sep)):
                continue  # (and all below it)
            if r not in _ghost_whole_rel:
                return False
            with _gosn.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
        return True
    except Exception:
        return False
def _ghost_unmade_at(rel, use=False):
    # rel, or the directory above it, that is known to exist and missing from the reconstruction;
    # or a name known only to exist above rel (whatever the run made of it, the real one's contents
    # are unknown). None at or below a path the repository is known to lack: what a run finds there
    # is what it or a patch made. Making, writing or entering a path there (``use``) needs the
    # directory above the path it lacks as well, which the real repository may have where the
    # reconstruction does not (one a patch emptied, or one known only to exist): that one is asked
    # as any other path is. A known-absent path vouches for itself, not for what is above it.
    r = rel
    while r and _ghost_absent_rel:
        if r in _ghost_absent_rel:
            return _ghost_lacks_above(r) if use else None
        r = _gp.dirname(r)
    below = False
    r = rel
    while r:
        if r in _ghost_unmade:
            try:
                _g_lstat(_gp.join(_ghost_root, r))
            except OSError:
                return r
            # it exists: the build copied a file in below it (a verifier's, a binary one, one the
            # install wrote) or the run made it (which was logged), and its other entries are as
            # unknown as before, unless rel is there or the directory it is missing from is whole
            return None if _ghost_known_absent(rel) else r
        if below and r in _ghost_named_rel:
            return r
        below = True
        r = _gp.dirname(r)
    return None
def _ghost_lacks_above(k):
    # the directory above k (a path the repository lacks), if the reconstruction does not have it
    # as a directory and the real one may: a directory known to exist that is missing here or holds
    # it with its entries unknown, or a name known only to exist, at or above it. A use of a path at
    # or below k (making, writing, entering it) fails here where the real one may succeed
    up = _gp.dirname(k)
    if not up:
        return None
    try:
        if _g_lstat(_gp.join(_ghost_root, up)).st_mode & 0o170000 == 0o040000:
            return None
    except OSError:
        pass
    r = up
    while r:
        if r in _ghost_unmade or r in _ghost_named_rel:
            return r
        r = _gp.dirname(r)
    return None
_ghost_imports_noted = set()
def _ghost_import_gap(name, path):
    # A module no finder found (_GhostMissingFinder) where the reconstruction does not know what is
    # there: a top-level name whose directory (under the root or src) the world knows only by name,
    # which the reconstruction does not make, or a submodule whose path is at or below such a name
    # or a directory whose entries are unknown (_ghost_unmade_at). The real repository may have it,
    # and an import that a test or the program catches would otherwise log nothing ("pathgap").
    # A top-level name below a directory known only by name is no gap: every optional dependency's
    # failed import would be one.
    last = name.rpartition(".")[2]
    if path is None:
        hit = [r for r in (last, _gp.join("src", last)) if r in _ghost_unmade and _ghost_unmade_at(r) == r]
    else:
        hit = []
        for loc in list(path):
            rel = _ghost_rel(_gp.join(_gp.abspath(loc), last)) if isinstance(loc, str) else None
            if rel is not None and not _ghost_whole(rel.split(_gos.sep)):
                u = _ghost_unmade_at(rel)
                if u:
                    hit.append(u)
    for u in hit:
        if u not in _ghost_imports_noted:
            _ghost_imports_noted.add(u)
            _ghost_note("pathgap", u)
def _ghost_absent(rel):
    # (kind, what) to log for a missing path, or None
    parts = rel.split(_gos.sep)
    if _ghost_whole(parts) or _ghost_given(parts[-1]) or (parts[-1].startswith("<") and parts[-1].endswith(">")):
        return None  # even if a trace seemed to show it (a traceback's "<string>", say)
    # finding missing what the patch removed is no gap: the real run finds it missing too (making,
    # entering or importing it still is one: _ghost_used, _ghost_import_gap)
    u = None if _ghost_removed(rel) else _ghost_unmade_at(rel)
    if u:
        return "pathgap", u
    if parts[-1] == "__init__.py" and _gp.dirname(rel) in _ghost_nsrel:
        return "nsinit", _gp.dirname(rel)
    if parts[-1].endswith(".pyc"):
        return None
    return "nofile", rel
# The paths under the root this process removed (os.remove of a file, shutil.rmtree of a directory,
# as the call found them), or a program it ran (rm, unlink: _ghost_ext_removes), each with the
# directory it was removed from: missing afterwards in the real repository too, whatever it held
# there, as long as nothing is there again (a move, a link or a copy, by this process or another,
# may have put there what the reconstruction lacks) and the directory above it is the same one. A
# directory removed otherwise may not be empty there, and the call fail.
_ghost_gone = {}
def _ghost_still_gone(r):
    try:
        _g_lstat(_gp.join(_ghost_root, r))
        return False
    except OSError:
        pass
    try:
        st = _g_stat(_gp.join(_ghost_root, _gp.dirname(r)))
    except OSError:
        return False
    return (st.st_dev, st.st_ino) == _ghost_gone[r]
def _ghost_may_hold(rel):
    # whether the real repository may hold rel, a missing path that is no gap by itself ("nofile"): not
    # if this process or the patch removed it or what is above it, nor if the deepest path above it
    # that is here is a directory the reconstruction has whole or a regular file
    # (_ghost_known_absent), nor if it is at or below a path the verifier footprint's run found
    # missing or a directory this process made where the real repository has nothing
    # (_ghost_made), unless a process of the run may have moved there what the reconstruction lacks
    # (_ghost_absent_off)
    r = rel
    while r:
        if r in _ghost_gone and _ghost_still_gone(r):
            return False
        r = _gp.dirname(r)
    if _ghost_removed(rel) or _ghost_known_absent(rel):
        return False
    made = _ghost_at_absent(rel) or (_ghost_made_mark and _ghost_made_here(_gp.join(_gp.realpath(_ghost_root), rel)))
    return not (made and not _ghost_absent_off())
# Other uses of a path than probing, reading or listing it: entering it (chdir, a child's cwd),
# making, writing, changing, moving or removing it or something in it, a database there. By event:
# where its paths are, each with where its directory descriptor is (-1 if none; a path relative to
# one, as shutil.rmtree passes them, is not relative to the working directory).
_ghost_path_args = {"os.chdir": ((0, None),), "os.mkdir": ((0, 2),), "os.rmdir": ((0, 1),),
                    "os.remove": ((0, 1),), "os.rename": ((0, 2), (1, 3)), "os.link": ((0, 2), (1, 3)),
                    "os.symlink": ((1, 2),), "os.truncate": ((0, None),), "os.chmod": ((0, 2),),
                    "os.chown": ((0, 3),), "os.utime": ((0, 3),), "sqlite3.connect": ((0, None),),
                    "subprocess.Popen": ((2, None),)}
def _ghost_in_rmtree():
    # shutil.rmtree lists a directory through a descriptor to remove what it finds, then removes
    # the directory: it is gone afterwards in the real repository too, whatever the listing held
    # (the last rmdir is rmtree's own before Python 3.12)
    f = _gsys._getframe(2)
    while f is not None:
        c = f.f_code
        if (c.co_name.startswith("_rmtree") or c.co_name == "rmtree") and c.co_filename.endswith("shutil.py"):
            return True
        f = f.f_back
    return False
# Data the reconstruction does not fully know. Reading a non-Python file that the ghost has only in
# part ("datagap"), or a path it does not have at all (see above), is logged: such a read can fail
# or return wrong content that looks like an ordinary bug.
_ghost_data_manifest = _gp.join(_ghost_root, ".ghost_partial_data") if _ghost_root else None
_ghost_data = set()
_ghost_data_orig = frozenset()  # (of them, those the reconstruction wrote)
_ghost_data_moved = {}  # (and the names a run moved or linked one to, with what moved there: below)
_ghost_data_held = set()  # (of those names, the ones seen holding what moved there)
_ghost_data_cleared = {}  # (and the names this process has since written anew or removed)
_ghost_data_pending = []  # moves asked for, the call perhaps not returned: (thread, kind, where, what, names)
_ghost_data_dirs = set()  # the directories above any of them,
_ghost_data_names = set()  # and the last part of their paths and of those directories'
_ghost_data_rdirs = set()  # (those of the directories in the repository, or below where a run moved or
                           # linked one outside it: a program that reads the files below one reads it)
_ghost_data_top = _gp.realpath(_ghost_root) if _ghost_root else _gos.sep
_ghost_data_tops = {_ghost_data_top}  # (the root, and each directory a run moved or linked one into
                                      # outside it: a program that reads all below one above any reads it)
def _ghost_data_up(d, top):
    # d and the directories above it, for the follow; those at or below top, for the programs
    while d:
        below = top == _gos.sep or d == top or d.startswith(top + _gos.sep)
        if d in _ghost_data_dirs and (not below or d in _ghost_data_rdirs):
            return
        _ghost_data_dirs.add(d)
        _ghost_data_names.add(_gp.basename(d))
        if below:
            _ghost_data_rdirs.add(d)
        if _gp.dirname(d) == d:
            return
        d = _gp.dirname(d)
def _ghost_data_index(x, top=None):
    # x: a file known in part, in the repository (up to its root), or outside it where the run moved
    # it (up to top, the directory it went into)
    _ghost_data_names.add(_gp.basename(x))
    if top is None or x.startswith(_ghost_data_top + _gos.sep):
        top = _ghost_data_top
    _ghost_data_tops.add(top)
    _ghost_data_up(_gp.dirname(x), top)
def _ghost_same_file(rp, ident):
    try:
        st = _g_lstat(rp)
    except OSError:
        return False
    return (st.st_dev, st.st_ino) == ident
def _ghost_data_here(rp):
    # whether the file at rp (a real path) is one the reconstruction has in part: "moved" (one the
    # run moved or linked there, seen there), "orig" (one it wrote), or None (nothing is there).
    # A name stays so until this process writes it anew or removes it (_ghost_data_clear): what
    # another process put there may be what it read of the file (a copy back, a rewrite), and no
    # process logged that
    try:
        st = _g_lstat(rp)
    except OSError:
        return None
    if rp in _ghost_data_held:
        return "moved"
    v = _ghost_data_moved.get(rp)
    if v and (st.st_dev, st.st_ino) in v:
        _ghost_data_held.add(rp)  # (the move took place)
        return "moved"
    if rp in _ghost_data_cleared and _ghost_data_truncated(rp, st) is False:
        _ghost_data_cleared.pop(rp, None)  # (the write went elsewhere: it is as it was)
    if rp in _ghost_data_cleared:
        left = _ghost_data_cleared[rp]
        if left == "?":
            _ghost_data_cleared[rp] = (st.st_dev, st.st_ino)
            return None
        if left == (st.st_dev, st.st_ino):
            return None
        return "orig" if rp in _ghost_data_orig else "moved"  # (another process put it there)
    if rp in _ghost_data_orig:
        return "orig"
    return None
def _ghost_data_truncated(rp, st):
    # for a name this process opened to write where a file was: True once it is seen truncated (it
    # is then what this process left), False if it is as it was, None if not such a name
    left = _ghost_data_cleared.get(rp)
    if not (isinstance(left, tuple) and len(left) == 4 and left[0] == "t"):
        return None
    if ((st.st_dev, st.st_ino) == left[1] and st.st_ctime_ns == left[2] and st.st_size == left[3]):
        return False
    _ghost_data_cleared[rp] = (st.st_dev, st.st_ino) if (st.st_dev, st.st_ino) == left[1] else "x"
    return True
def _ghost_data_clear(rp, left=None):
    # this process wrote rp anew or removed it: what is there now is not what was known in part
    if rp in _ghost_data:
        _ghost_data_held.discard(rp)
        _ghost_data_moved.pop(rp, None)
        _ghost_data_cleared[rp] = left
def _ghost_data_settle():
    # The moves this thread asked for (the audit event comes before the call), now that the call
    # has returned: where what moved is, it moved; where it is not, the call failed (a link onto a
    # name that exists, a directory onto one not empty), and the name holds what it held
    try:
        me = _gthread.get_ident()
        for p in tuple(_ghost_data_pending):
            if p[0] != me:
                continue
            try:
                _ghost_data_pending.remove(p)
            except ValueError:
                continue
            if p[1] == "wrote":
                try:
                    if _ghost_data_truncated(p[2], _g_lstat(p[2])) is False:
                        _ghost_data_cleared.pop(p[2], None)
                except OSError:
                    pass
                if _ghost_data_cleared.get(p[2]) == "?":
                    try:
                        st = _g_lstat(p[2])
                        _ghost_data_cleared[p[2]] = (st.st_dev, st.st_ino)
                    except OSError:
                        _ghost_data_cleared[p[2]] = None
                continue
            if _ghost_same_file(p[2], p[3]):
                if p[1] == "clear":
                    _ghost_data_clear(p[2], p[3])
                else:
                    _ghost_data_held.update(p[4])
    except Exception:
        pass
def _ghost_data_link(target, link):
    # A link made at link to target (as the link holds it: relative to the link's directory): one
    # to a file known in part, or to a directory that holds one, is read through by a program
    # given the directory the link is in (cp -rL, tar -h, zip -r, a glob)
    try:
        if not _ghost_data:
            return
        d = _gp.realpath(_gp.dirname(link))
        t = _gp.realpath(target if _gp.isabs(target) else _gp.join(d, target))
        if (t in _ghost_data and _ghost_data_here(t)) or t in _ghost_data_rdirs:
            top = _ghost_data_top if d == _ghost_data_top or d.startswith(_ghost_data_top + _gos.sep) else d
            _ghost_data_tops.add(top)
            _ghost_data_up(d, top)
    except Exception:
        pass
if _ghost_data_manifest and _gp.exists(_ghost_data_manifest):
    try:
        with open(_ghost_data_manifest) as _gfh:
            _ghost_data = {_gp.realpath(_gp.join(_ghost_root, _ln.rstrip("\\n")))
                           for _ln in _gfh if _ln.strip()}
    except Exception:
        _ghost_data = set()
    _ghost_data_orig = frozenset(_ghost_data)
    for _gx in _ghost_data:
        _ghost_data_index(_gx)
    _ghost_probes_noted = set()  # once each: a path may be probed again and again (a polling loop)
    # A file the reconstruction has in part, moved or linked to a new name (os.rename, os.replace,
    # os.link, also a directory holding one), is still known in part there, wherever that is. The
    # audit event comes before the call: what moved is told once it has returned, by the file's
    # identity (device, inode) at its new name (_ghost_data_settle). A rename or link that failed
    # moved nothing; a file not known in part moved onto such a name (an atomic write) clears it.
    # A module whose top-level code is incomplete, moved, is logged at once: imported under its
    # new name, its loader would not know it.
    def _ghost_data_follow(args, rename):
        try:
            names = []
            for i, d in ((0, 2), (1, 3)):
                a = _ghost_opened(args[i], None if args[d] == -1 else args[d])
                if a is None:
                    return
                names.append(_gp.normpath(a))
            if (_gp.basename(names[0]) not in _ghost_data_names
                    and _gp.basename(names[1]) not in _ghost_data_names):
                return  # it names nothing known in part, nor a directory above one
            # the name itself, not what it points to: a link is moved, not its target
            src, dst = [_gp.join(_gp.realpath(_gp.dirname(a)), _gp.basename(a)) for a in names]
            try:
                st = _g_lstat(src)
            except OSError:
                return  # (nothing moves: the call fails)
            ident = (st.st_dev, st.st_ino)
            isdir = st.st_mode & 0o170000 == 0o040000
            if src in _ghost_data and _ghost_data_here(src):
                moved = [src]
            elif rename and isdir and src in _ghost_data_dirs:
                pre = src + _gos.sep
                moved = [x for x in tuple(_ghost_data) if x.startswith(pre) and _ghost_data_here(x)]
            else:
                moved = []
            me = _gthread.get_ident()
            if not moved:
                if dst in _ghost_data:
                    _ghost_data_pending.append((me, "clear", dst, ident, ()))
                return
            top = dst if isdir else _gp.dirname(dst)
            ys = []
            for x in moved:
                try:
                    sx = _g_lstat(x)
                except OSError:
                    continue
                y = dst + x[len(src):]
                _ghost_data.add(y)
                _ghost_data_moved.setdefault(y, set()).add((sx.st_dev, sx.st_ino))
                _ghost_data_index(y, top)
                ys.append(y)
                if x in _ghost_partial:
                    r = _ghost_rel(x)
                    _ghost_note("datagap", r if r is not None else x)
            _ghost_data_pending.append((me, "move", dst, ident, tuple(ys)))
        except Exception:
            pass
    def _ghost_data_written(p, mode, flags):
        # this process opens p to write it anew (truncated, or made where nothing was)
        try:
            if isinstance(mode, str):
                anew, excl = mode[:1] in ("w", "x"), mode[:1] == "x"
                made = mode[:1] == "a"
            elif isinstance(flags, int):
                excl = bool(flags & getattr(_gos, "O_CREAT", 64) and flags & getattr(_gos, "O_EXCL", 128))
                anew = excl or bool(flags & getattr(_gos, "O_TRUNC", 512))
                made = bool(flags & getattr(_gos, "O_CREAT", 64))
            else:
                return
            a = _ghost_opened(p) if anew or made else None
            if a is None:
                return
            if excl:
                try:
                    _g_lstat(a)
                    return  # something is there: the call fails
                except OSError:
                    pass
            ra = _gp.realpath(a)
            if ra not in _ghost_data:
                return
            if not anew:
                # opened to append, or made if it is not there (a log, Path.touch): what is there
                # stays known in part; where nothing is, what the call makes is this process's
                try:
                    _g_lstat(ra)
                except OSError:
                    _ghost_data_clear(ra, "?")
                    _ghost_data_pending.append((_gthread.get_ident(), "wrote", ra, None, ()))
                return
            try:
                st = _g_lstat(ra)
                _ghost_data_clear(ra, ("t", (st.st_dev, st.st_ino), st.st_ctime_ns, st.st_size))
                _ghost_data_pending.append((_gthread.get_ident(), "wrote", ra, None, ()))
            except OSError:
                _ghost_data_clear(ra, "?")
                _ghost_data_pending.append((_gthread.get_ident(), "wrote", ra, None, ()))
        except Exception:
            pass
    def _ghost_data_removed(args):
        # os.remove, os.unlink: the name itself, not what a link points to
        try:
            a = _ghost_opened(args[0], None if args[1] == -1 else args[1])
            if a is not None:
                _ghost_data_clear(_gp.join(_gp.realpath(_gp.dirname(a)), _gp.basename(a)))
        except Exception:
            pass
    def _ghost_removing(args, tree):
        # os.remove of a regular file, or shutil.rmtree (tree) of a directory, that is here under
        # the root as such (_ghost_gone): not a name known only to exist, which may be a directory
        try:
            d = args[1] if len(args) > 1 else None
            a = _ghost_opened(args[0], None if d is None or d == -1 else d)
            if a is None:
                return
            a = _gp.join(_gp.realpath(_gp.dirname(a)), _gp.basename(a))  # (the name itself, where it is)
            r = _ghost_rel(a)
            if r is None or r in _ghost_named_rel or len(_ghost_gone) >= 65536:
                return
            if _g_lstat(a).st_mode & 0o170000 == (0o040000 if tree else 0o100000):
                st = _g_stat(_gp.dirname(a))
                _ghost_gone[r] = (st.st_dev, st.st_ino)
        except Exception:
            pass
    def _ghost_data_symlink(args):
        try:
            a = _ghost_opened(args[1], None if args[2] == -1 else args[2])
            if a is not None:
                _ghost_data_link(_gosn.fsdecode(_gosn.fspath(args[0])), a)
        except Exception:
            pass
    # A use of a path at or below one known to exist that the reconstruction lacks (_ghost_path_args)
    # can fail where the real one succeeds, or succeed where it fails (an exclusive create, a mkdir
    # of a directory that exists). So can removing a directory made with its entries unknown, or
    # renaming another onto it (the real one is not empty), and moving it moves what it holds.
    def _ghost_used(p, itself=False):
        if p is None or isinstance(p, int):
            return
        a = _ghost_opened(p)
        rel = None if a is None else _ghost_rel(a)
        u = rel is not None and not _ghost_whole(rel.split(_gos.sep)) and _ghost_unmade_at(rel, True)
        if not u and itself and rel in _ghost_unmade and _gp.isdir(a) and not _ghost_in_rmtree():
            u = rel  # (shutil.rmtree removes what it holds first, in the real repository too)
        if u and ("pathgap", u) not in _ghost_probes_noted:
            _ghost_probes_noted.add(("pathgap", u))
            _ghost_note("pathgap", u)
    # A use of a missing path that comes out as what the real repository holds there decides: making
    # it (mkdir, an exclusive create, a link's new name, a directory renamed onto it: they fail
    # where something is), opening it to add to it (append, os.open's O_CREAT without O_TRUNC,
    # Path.touch, sqlite3.connect: what is there is kept), or changing, moving, linking, removing or
    # entering it (it fails here, and may not there); and making anything in a directory missing
    # here. Where the real repository may hold what is missing, that is a data gap, as a probe of
    # it is (_ghost_probed); else it is noted ("nofile"), once. Making anew ("w", O_TRUNC, a file
    # renamed onto it) comes out the same either way, and so does making a directory that may be
    # there (makedirs' exist_ok and the directories above the one it makes, pathlib's exist_ok and
    # parents), removing what may not be there (missing_ok, rmtree's ignore_errors) and making a
    # name tempfile picks (it picks another); a tool's own use is quiet. By event (as
    # _ghost_path_args): where each of its paths is, where its directory descriptor is, and whether
    # the path itself must be there ("self"), be there or not as the real repository has it
    # ("made") or neither ("put", the directory above it must be there for the last two), and
    # whether that follows a link at it
    _ghost_uses = {"os.mkdir": ((0, 2, "made", False),), "os.rmdir": ((0, 1, "self", False),),
                   "os.remove": ((0, 1, "self", False),), "os.rename": ((0, 2, "self", False), (1, 3, "put", False)),
                   "os.link": ((0, 2, "self", True), (1, 3, "made", False)), "os.symlink": ((1, 2, "made", False),),
                   "os.truncate": ((0, None, "self", True),), "os.chmod": ((0, 2, "self", True),),
                   "os.chown": ((0, 3, "self", True),), "os.utime": ((0, 3, "self", True),),
                   "os.chdir": ((0, None, "self", True),), "sqlite3.connect": ((0, None, "made", True),),
                   "subprocess.Popen": ((2, None, "self", True),)}
    _ghost_os_files = ("<frozen os>", _gp.join(_gp.dirname(_gos.__file__), "os.py"))
    def _ghost_use_context(f):
        # what the frames that made a use say of its outcome (f: the one whose call raised the
        # event), past the path libraries: None if it comes out the same whatever is there, else
        # (whether the path itself counts, whether the directory above it does)
        itself = up = True
        while f is not None:
            c = f.f_code
            fn = c.co_filename
            if fn == _ghost_tempfile:
                return None
            if not (fn.startswith("<frozen ") or any(x in fn for x in _ghost_neutral_parts)):
                break
            n = c.co_name
            if n == "makedirs" and fn in _ghost_os_files:
                if f.f_back is not None and f.f_back.f_code is c or f.f_locals.get("exist_ok"):
                    return None  # (a directory above the one it makes: it is there, or made, either way)
                up = False
            elif n in ("mkdir", "unlink", "touch") and "pathlib" in fn:
                k = f.f_locals
                if n == "unlink" and k.get("missing_ok"):
                    return None
                if n == "mkdir":
                    itself = itself and not k.get("exist_ok")
                    up = up and not k.get("parents")
            elif n == "rmtree" and fn.endswith(_gos.sep + "shutil.py") and f.f_locals.get("ignore_errors"):
                return None
            f = f.f_back
        return itself, up
    def _ghost_use_gap(a):
        # a (an absolute path) is missing where a use needs it: what is logged, once. A gap by
        # itself (below a directory whose entries are unknown, a stand-in's __init__.py) whoever
        # uses it, as for a probe of it (_ghost_used logs the same path gap for a Python's uses)
        rel = _ghost_rel(a)
        gap = None if rel is None else _ghost_absent(rel)
        if gap is None or gap[0] == "nofile":
            rp = _gp.realpath(a)  # (where it leads through the links on it)
            r = _ghost_rel(rp) if rp != a else None
            if r is not None:
                gap = _ghost_absent(r) or gap
        if not gap or gap in _ghost_probes_noted:
            return
        if gap[0] == "nofile":
            if _ghost_may_hold(gap[1]):
                gap = ("datagap", gap[1])
            if gap in _ghost_probes_noted or _ghost_by_importer():
                return
        _ghost_probes_noted.add(gap)
        _ghost_note(*gap)
    def _ghost_rmdir(a):
        # rmdir of a (an absolute path; a directory here: os.rmdir, a shell's rmdir) removes it only
        # if it is empty, which is what a listing of it finds (_ghost_list_check): a directory that
        # may hold more in the real repository than here is a gap, a path gap where it is known to
        # exist and the reconstruction does not make it (as _ghost_used logs). Not where this
        # process made it where nothing was (unless a process of the run may have moved there what
        # the reconstruction lacks), nor below shutil.rmtree, which removes what it holds first
        rp = _gp.realpath(a)
        rel = _ghost_rel(rp)
        if rel is None or _ghost_in_rmtree() or (_ghost_made_here(rp) and not _ghost_absent_off()):
            return
        if rel in _ghost_unmade:
            if ("pathgap", rel) not in _ghost_probes_noted:
                _ghost_probes_noted.add(("pathgap", rel))
                _ghost_note("pathgap", rel)
            return
        check = globals().get("_ghost_list_check")
        if check is not None:
            check(rp)
    def _ghost_use(ev, spots, args, f):
        # the uses the event ev makes (spots: as _ghost_uses has them) of the paths in its args, made
        # by the frame f
        ctx = _ghost_use_context(f)
        if ctx is None:
            return
        for i, d, how, follow in spots:
            p = args[i]
            if p is None or isinstance(p, int):
                continue
            if ev == "sqlite3.connect":
                n = _gosn.fsdecode(_gosn.fspath(p))
                if n in ("", ":memory:") or n.startswith("file:"):
                    continue  # (a database in memory, or one a URI names)
            a = _ghost_opened(p, None if d is None or args[d] == -1 else args[d])
            if a is None:
                continue
            if ev == "os.rename" and how == "put":
                s = _ghost_opened(args[0], None if args[2] == -1 else args[2])
                if s is not None and _gp.isdir(s) and not _gp.islink(s):
                    how = "made"  # (a directory renamed onto a directory that is not empty fails)
            up = _gp.dirname(a)
            if how != "self" and ctx[1] and not _gp.exists(up):
                _ghost_use_gap(up)
            elif how != "put" and ctx[0] and not (_gp.exists(a) if follow else _gp.lexists(a)):
                _ghost_use_gap(a)
            elif ev == "os.rmdir" and _gp.isdir(a) and not _gp.islink(a) and not _gosn.listdir(a):
                _ghost_rmdir(a)  # (one that holds something here fails, as there)
    def _ghost_open_use(p, mode, flags, f):
        # an open of p to write it (the open event's mode and flags): made if missing and kept if
        # there (O_CREAT), made only where nothing is (O_EXCL), made anew (O_TRUNC), or neither (it
        # must be there)
        if isinstance(flags, int):
            creat = flags & getattr(_gos, "O_CREAT", 64)
            anew = flags & getattr(_gos, "O_TRUNC", 512) and not flags & getattr(_gos, "O_EXCL", 128)
        elif isinstance(mode, str):
            creat, anew = mode[:1] in "wxa", mode[:1] == "w"
        else:
            return
        how = ("put" if anew else "made") if creat else "self"
        _ghost_use("open", ((0, None, how, True),), (p,), f)
    # What a thread's _ghost_open_hook runs raises events of its own (sys._getframe and
    # object.__getattr__ for the frame it reads; a finalizer the collector runs then): they come
    # before the event that is being looked at takes effect, so they settle nothing
    _ghost_busy = set()
    def _ghost_open_hook(ev, args):
        me = _gthread.get_ident()
        if me in _ghost_busy:
            _ghost_open_event(ev, args)
            return
        _ghost_busy.add(me)
        try:
            if _ghost_data_pending:
                _ghost_data_settle()
            _ghost_open_event(ev, args)
        finally:
            _ghost_busy.discard(me)
    def _ghost_open_event(ev, args):
        if ev != "open":
            if ev == "os.rename" and (_ghost_absent_rel or _ghost_made_marked()):
                _ghost_absent_moved(args)
            elif ev == "os.mkdir":
                _ghost_made(args)
            elif ev == "os.remove" or ev == "shutil.rmtree":
                _ghost_removing(args, ev == "shutil.rmtree")
            if (ev == "os.remove" or ev == "os.rename") and (_ghost_nsdirs or _ghost_nsimport):
                _ghost_ns_removed(args)
            if _ghost_data:
                if ev == "os.rename" or ev == "os.link":
                    _ghost_data_follow(args, ev == "os.rename")
                elif ev == "os.remove":
                    _ghost_data_removed(args)
                elif ev == "os.symlink":
                    _ghost_data_symlink(args)
            w = _ghost_path_args.get(ev)
            if w is not None and (_ghost_unmade or _ghost_named_rel):
                try:
                    for i, d in w:
                        if d is None or args[d] == -1:
                            _ghost_used(args[i], ev == "os.rmdir" or ev == "os.rename")
                except Exception:
                    pass
            if ev in _ghost_relinks:
                _ghost_probes_done.clear()  # (a path outside the tree may lead into it now)
            w = _ghost_uses.get(ev)
            if w is not None:
                try:
                    f = _gsys._getframe(2)  # (past _ghost_open_hook)
                    if f.f_code.co_filename != _ghost_here:
                        _ghost_use(ev, w, args, f)
                except Exception:
                    pass
            return
        if not args:
            return
        try:
            mode = args[1] if len(args) > 1 else "r"
            flags = args[2] if len(args) > 2 else 0
            if isinstance(mode, str):
                write = any(c in mode for c in "wax")  # ("r+", "br" read what is there)
            else:
                # os.open: read only, made if missing (O_CREAT) or not; or read and write, neither
                # made nor truncated, as "r+" (it reads what is there)
                acc = flags & 3 if isinstance(flags, int) else None
                write = not (mode is None and (
                    (acc == 0 and not flags & getattr(_gos, "O_CREAT", 64))
                    or (acc == 2 and not flags & (getattr(_gos, "O_CREAT", 64) | getattr(_gos, "O_TRUNC", 512)))))
            p = args[0]
            if write and _ghost_data and not isinstance(p, int):
                _ghost_data_written(p, mode, flags)
            if isinstance(p, int):
                return
            f = _gsys._getframe(2)  # (past _ghost_open_hook)
            if f.f_code is _GhostOpenAt.__call__.__code__:
                f = f.f_back  # the program's os.open, through the wrapper above
            if f is None or f.f_code.co_filename == _ghost_here:
                return  # these hooks reading (a script's first line) or logging
            if write:
                if _ghost_unmade or _ghost_named_rel:
                    _ghost_used(p)
                _ghost_open_use(p, mode, flags, f)
                return
            path = _ghost_opened(p)
            rel = None if path is None else _ghost_rel(path)
            if rel is None:
                # outside the tree: a file known in part that the run moved or linked there, or a
                # missing one whose path leads into the tree (a link a run made to a file there)
                if (path is not None and _ghost_data_moved and not path.endswith(".pyc")
                        and _ghost_data_here(_gp.realpath(path)) == "moved"
                        and not (path.endswith(".py") and _ghost_by_importer())):
                    _ghost_note("datagap", path)
                elif path is not None and not path.endswith(".pyc") and not _gp.exists(path):
                    _ghost_missing_read(path, None)
                return
            parts = rel.split(_gos.sep)
            if parts[-1].startswith("<") and parts[-1].endswith(">"):
                return  # a pseudo-file of compiled code ("<unknown>", "<string>") that a traceback probes
            if parts[-1].endswith(".py") and "__pycache__" not in parts:
                # a reconstructed module read as text (a license-header check, a source scan)
                rp = _gp.realpath(path)
                if rp in _ghost_data and _ghost_data_here(rp) and not _ghost_by_importer():
                    _ghost_note("datagap", rel)
                    return
            elif not parts[-1].endswith(".pyc") and _gp.realpath(path) in _ghost_data:
                # tests are whole; package metadata is probed by importlib.metadata. Where the file
                # is, not the path to it (a link from a test directory), and not one known in part
                # that the run moved there
                rp = _gp.realpath(path)
                here = _ghost_data_here(rp)
                rr = _ghost_rel(rp)
                if here == "moved" or (here and (rr is None or not _ghost_whole(rr.split(_gos.sep)[:-1]))):
                    _ghost_note("datagap", rel)
                    return
            gap = _ghost_absent(rel)
            if gap and not _gp.exists(path):
                _ghost_missing_read(path, gap)
            elif gap is None and not parts[-1].endswith(".pyc") and not _gp.exists(path):
                # missing in what the reconstruction has whole (a test directory, copied with its
                # links), unless the path leads elsewhere through a link
                _ghost_missing_read(path, None)
        except Exception:
            pass
    def _ghost_missing_read(path, gap):
        # A read of path (absolute) where nothing is, or a link to nothing; gap: what
        # _ghost_absent says of path itself (None outside the tree). Where the path leads through
        # the links on it decides (a link a run made, in the tree or outside it, to a file there),
        # unless path itself is a gap already. A read of what the real repository may hold there
        # would read it there: a data gap, as a probe or a listing of it is (_ghost_probed,
        # _ghost_list_check; a directory opened to list it too), unless a tool reads its own file
        # (not the import system: what it reads missing a finder of someone else's named)
        if gap is None or gap[0] == "nofile":
            rp = _gp.realpath(path)
            r = _ghost_rel(rp) if rp != path else None
            if r is not None:
                gap = _ghost_absent(r) or gap
        if not gap:
            return
        if gap[0] == "nofile" and _ghost_may_hold(gap[1]) and not _ghost_by_importer(True):
            gap = ("datagap", gap[1])
        _ghost_note(*gap)
    _ghost_track_open_at()
    _gsys.addaudithook(_ghost_open_hook)
    # Probes raise no audit event (os.path.exists and friends, pathlib's, os.access): the stat
    # family is wrapped. A call that finds its path costs one extra call and nothing else.
    def _ghost_pytest_aside(f):
        # pytest >= 8 asks every entry of a directory it collects whether it is a virtual
        # environment to ignore (8.0.0 looks for activate scripts in a bin/ below it, 8.3.2 and
        # 8.4.2 for a pyvenv.cfg or conda-meta/history: README.md/bin, README.md/pyvenv.cfg for a
        # file), and every subdirectory whether it is a package, then drops the ones that neither
        # lead to nor lie under a path it was given: there the answer changes nothing
        c = f.f_code
        if _gos.sep + "_pytest" + _gos.sep not in c.co_filename:
            return False
        try:
            if c.co_name == "pytest_collect_directory":
                p, s = f.f_locals["path"], f.f_locals["parent"].session
            elif c.co_name == "_in_venv":
                p, g = f.f_locals["path"], f.f_back
                while g.f_code.co_name != "collect" or _gos.sep + "_pytest" + _gos.sep not in g.f_code.co_filename:
                    g = g.f_back  # up to the directory's collector (none: an AttributeError)
                s = g.f_locals["self"].session
            else:
                return False
            return not (s.isinitpath(p, with_parents=True) or any(i in p.parents for i in s._initialpaths))
        except Exception:
            return False
    _ghost_probes_done = set()  # absolute paths whose probes can log nothing more (a polling loop)
    # Where a path outside the tree leads changes with a link made or moved (os.symlink, os.rename,
    # which os.replace and shutil.move call), here or by a program this process starts (ln -s,
    # mv): those it had settled are asked again. A link made by another process, or later by a
    # program this one started that is still running, is not seen here.
    _ghost_relinks = frozenset(("os.symlink", "os.rename", "subprocess.Popen", "os.system", "os.exec",
                                "os.posix_spawn", "os.spawn"))
    def _ghost_probes_settle(a, rel):
        # remember a: it is outside the root, or what a probe of it logs cannot change (no directory
        # it is in is one the run could make or remove: see _ghost_unmade_at)
        r = rel
        while r:
            if r in _ghost_unmade:
                return
            r = _gp.dirname(r)
        if len(_ghost_probes_done) >= 4096:
            _ghost_probes_done.clear()
        _ghost_probes_done.add(a)
    # A probe decides what the program does as a read does, whoever makes it: the program's own code,
    # or a library that looks on its behalf (a plotting library for a configuration file in the
    # working directory, a compiler for its own, isort for the module an import names), all of
    # which are the program here (_ghost_by_importer). So a probe that finds missing a path the
    # real repository may hold is a data gap, as such a read is (_ghost_missing_read), and where
    # the path leads through the links on it decides. Quiet are the tools that probe for their own
    # ends, where the harness gives the answer or it decides nothing a verdict rests on: the import
    # system, the test runner (its configuration and conftest files, which every regime has whole:
    # _ghost_given), coverage measuring, source display and package metadata; and so are these
    # hooks' own probes. What a probe logs is settled once it is a gap. A missing path the real
    # repository is not known to hold may come to be held (this process or another moves or links
    # there a directory the reconstruction has in part, makes a directory above it, or taints a
    # footprint's known_absent: _ghost_may_hold), and where a path in the tree leads may change:
    # asked again, it is decided again. Outside the tree, a path that leads nowhere in it is
    # settled as it is
    def _ghost_probe_same(f):
        # A probe that a call makes for itself, whose answer changes how the call goes but not what
        # comes of it, unless the real repository holds a file where a directory is made:
        # os.makedirs looking whether a directory above the one it makes is there (it makes it if
        # not), shutil.rmtree with ignore_errors looking at what it removes (nothing is there after
        # it either way). What the call itself does is a use (_ghost_use); the probe is noted only
        c = f.f_code
        if c.co_name == "makedirs":
            return c.co_filename in _ghost_os_files
        return (c.co_name == "rmtree" and c.co_filename.endswith(_gos.sep + "shutil.py")
                and bool(f.f_locals.get("ignore_errors")))
    def _ghost_probed(p, k):
        try:
            if isinstance(p, int) or k.get("dir_fd") is not None:
                return
            if type(p) is str and p[:1] != "." and _gos.sep + "." not in p and _gos.sep + _gos.sep not in p:
                # what abspath answers, without its work: no part of p is "." or ".." or empty (and
                # the working directory is a normalized absolute path)
                if p[:1] != _gos.sep:
                    c = _gosn.getcwd()
                    p = (c if c != _gos.sep else "") + _gos.sep + p
                a = p[:-1] if len(p) > 1 and p[-1] == _gos.sep else p
            else:
                a = _gp.abspath(_gosn.fsdecode(_gosn.fspath(p)))
            if a in _ghost_probes_done:
                return
            rel = _ghost_rel(a)
            gap = _ghost_absent(rel) if rel is not None else None
            if gap is None and a.endswith(".pyc") or gap and gap[0] != "nofile" and gap in _ghost_probes_noted:
                _ghost_probes_settle(a, rel)
                return
            f = _gsys._getframe(2)  # who called the wrapper, past the path libraries (frozen in 3.11+)
            same = False  # (whether what the probe finds changes what comes of the call that makes it)
            while f is not None and (f.f_code.co_filename.startswith("<frozen ")
                                     or any(x in f.f_code.co_filename for x in _ghost_neutral_parts)):
                same = same or _ghost_probe_same(f)
                f = f.f_back
            if f is None or f.f_code.co_filename == _ghost_here or _ghost_pytest_aside(f):
                return  # these hooks probing (a submodule's file, a manifest), or pytest looking aside
            if gap is None or gap[0] == "nofile":
                rp = _gp.realpath(a)
                r = _ghost_rel(rp) if rp != a else None
                if r is not None:
                    gap = _ghost_absent(r) or gap
                if gap is None:
                    if rel is None:
                        _ghost_probes_settle(a, rel)
                    return
                if gap[0] == "nofile":
                    if not same and _ghost_may_hold(gap[1]):
                        if _ghost_by_importer():
                            return  # a tool's own probe
                        gap = ("datagap", gap[1])
                    elif gap in _ghost_probes_noted or _ghost_by_importer():
                        return  # (noted already, or a tool's own probe)
            if gap not in _ghost_probes_noted:
                _ghost_probes_noted.add(gap)
                _ghost_note(*gap)
            if gap[0] != "nofile":
                _ghost_probes_settle(a, rel)
        except Exception:
            pass
    class _GhostProbe(_GhostOsFunc):
        # os.stat, os.lstat, os.access or os.readlink: a probe of a path the reconstruction lacks is
        # noted
        __slots__ = ()
        def __call__(self, *a, **k):
            try:
                r = self._f(*a, **k)
            except (FileNotFoundError, NotADirectoryError):
                _ghost_probed(a[0] if a else k.get("path"), k)
                raise
            if r is False and k.get("dir_fd") is None:  # os.access answers instead of raising
                p = a[0] if a else k.get("path")
                try:
                    _g_stat(p)
                except (FileNotFoundError, NotADirectoryError):
                    _ghost_probed(p, k)
                except Exception:
                    pass
            return r
    for _gn in ("stat", "lstat", "access", "readlink"):  # (readlink: a probe of a link)
        _ghost_wrap_os(_gn, _GhostProbe)
    # zipimport.zipimporter looks for the archive its path names through posix.stat, which the
    # wrappers above do not see: an archive missing here that the program (or a library for it)
    # makes one of is probed. Not by the import system's path hooks, which make one for each entry
    # of sys.path, nor by pkgutil.get_importer, which does the same for runpy (it reads the file
    # itself next: a read) and for pkgutil's walks of the path
    try:
        import zipimport as _gzi
        _g_zi_init = _gzi.zipimporter.__init__
        def _ghost_zi_init(self, path, *a, **k):
            try:
                return _g_zi_init(self, path, *a, **k)
            except _gzi.ZipImportError:
                try:  # (no frame calls it when the interpreter asks whether its script is an archive)
                    c = _gsys._getframe(1).f_code.co_filename
                    if not (c.startswith("<frozen ") or c == _ghost_pkgutil):
                        _g_stat(path)
                except (FileNotFoundError, NotADirectoryError):
                    _ghost_probed(path, {})
                except Exception:
                    pass
                raise
        _gzi.zipimporter.__init__ = _ghost_zi_init
    except Exception:
        pass
    if _gsys.version_info < (3, 10):
        # importlib.resources.is_resource asks the package's loader, which stats through posix
        import _frozen_importlib_external as _gfx
        _g_is_resource = _gfx.FileLoader.is_resource
        def _ghost_is_resource(self, name):
            r = _g_is_resource(self, name)
            if not r and _gos.sep not in name:
                p = _gp.join(_gp.dirname(self.path), name)
                try:
                    _g_stat(p)
                except (FileNotFoundError, NotADirectoryError):
                    _ghost_probed(p, {})
                except Exception:
                    pass
            return r
        _gfx.FileLoader.is_resource = _ghost_is_resource
# Listings the reconstruction does not have whole: a directory of the repository that the ghost
# holds only some entries of lists short (plugin discovery, template scans), so listing it is
# logged ("dirgap") unless it is known complete. Test directories are copied whole. Listing one the
# ghost does not have is logged as a missing path.
_ghost_cd_manifest = _gp.join(_ghost_root, ".ghost_complete_dirs") if _ghost_root else None
if _ghost_cd_manifest and _gp.exists(_ghost_cd_manifest):
    try:
        with open(_ghost_cd_manifest) as _gfh:
            _ghost_cdirs = {_gp.realpath(_gp.join(_ghost_root, _ln.rstrip("\\n")))
                            for _ln in _gfh if _ln.strip()}
    except Exception:
        _ghost_cdirs = set()
    try:
        with open(_gp.join(_ghost_root, ".ghost_name_only")) as _gfh:
            _ghost_named = {_gp.realpath(_gp.join(_ghost_root, _ln.rstrip("\\n")))
                            for _ln in _gfh if _ln.strip()}
    except Exception:
        _ghost_named = set()
    _ghost_named_base = {_gp.basename(_gx) for _gx in _ghost_named}
    _ghost_rootr = _gp.realpath(_ghost_root)
    def _ghost_list_hook(ev, args):
        if ev != "os.listdir" and ev != "os.scandir":
            return
        try:
            if _gsys._getframe(1).f_code.co_filename == _ghost_here:
                return  # these hooks looking below a directory (one moved, one a program lists)
            p = args[0] if args else None
            if isinstance(p, int):
                # a listing through a descriptor (os.fwalk, os.scandir(fd)) is of the directory the
                # descriptor is open on (/proc/self/fd, as for an open relative to one)
                if _ghost_in_rmtree():
                    return
                p = _ghost_opened(".", p)
                if p is None:
                    return
            _ghost_list_check(_gp.realpath(_gosn.fsdecode(_gosn.fspath(p)) if p is not None else "."))
        except Exception:
            pass
    def _ghost_list_check(rp):
        # a listing of rp (a real path) by the program, or by one it started (ls, find, a shell's
        # glob): what is logged. True if something was
        if rp in _ghost_named:
            # a name a trace showed with a dot in it is written as an empty file, but it may be a
            # directory of the repository (changelog.d): listing it is a gap, not an error
            if not _ghost_by_importer():
                _ghost_note("dirgap", _gp.relpath(rp, _ghost_rootr))
                return True
            return False
        if rp in _ghost_cdirs or not (rp == _ghost_rootr or rp.startswith(_ghost_rootr + _gos.sep)):
            return False
        rel = _gp.relpath(rp, _ghost_rootr)
        if not _gp.isdir(rp):
            # a directory missing here: where the real repository may hold it, the listing would
            # find there what the reconstruction does not know (an empty glob, a walk of nothing),
            # a data gap as a probe of it is (_ghost_probed), whichever call made it
            gap = None if _gp.exists(rp) else _ghost_absent(rel)
            if not gap or gap[0] == "nofile" and _ghost_by_importer():
                return False
            if gap[0] == "nofile" and _ghost_may_hold(gap[1]):
                gap = ("datagap", gap[1])
            _ghost_note(*gap)
            return True
        if _ghost_by_importer():
            return False
        if _ghost_at_absent(rel):
            # what the run, the patch or the test patch made there: the same in the real checkout,
            # in a test directory or not, unless the run may have moved or copied there what the
            # reconstruction holds in part (_ghost_absent_off)
            if not _ghost_absent_off():
                return False
        elif _ghost_whole(rel.split(_gos.sep)):
            return False
        _ghost_note("dirgap", rel)
        return True
    _gsys.addaudithook(_ghost_list_hook)
    # A compiled module a trace named is written empty like any name with a dot, but loading it is
    # no read (dlopen raises no "open" event): it fails where the real one loads, and a package that
    # falls back to its Python code on ImportError runs other code. It imports as a stub does.
    import _imp as _gimp
    _ghost_named_ext = {p for p in _ghost_named if p.endswith(tuple(_gimp.extension_suffixes()))}
    if _ghost_named_ext:
        import _frozen_importlib_external as _gfx
        _g_ext_create = _gfx.ExtensionFileLoader.create_module
        def _ghost_ext_create(self, spec):
            if _gos.path.realpath(self.path) in _ghost_named_ext:
                __ghost_missing__(spec.name)
            return _g_ext_create(self, spec)
        _gfx.ExtensionFileLoader.create_module = _ghost_ext_create
"""


FACTS_MANIFEST = ".ghost_facts.json"  # static facts (ghostrepo.scope) of partial modules, by path

# Static facts (ghostrepo/scope.py): names and line numbers a data owner disclosed about a file,
# enforced on its partial reconstruction at import. Hidden lines change what witnessed lines mean
# without running (a hidden yield, decorator, binding or declaration); the loader rewrites the
# module's tree so it means what the real file means, or stands in for what it cannot know.
_FACTS_HOOKS = r'''
import types as _gtypes
_ghost_facts = {}
if _ghost_root and _gp.exists(_gp.join(_ghost_root, ".ghost_facts.json")):
    try:
        import json as _gjson
        with open(_gp.join(_ghost_root, ".ghost_facts.json")) as _gfh:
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
_gx_rootp = (tuple({_gp.abspath(_ghost_root) + _gos.sep, _gp.realpath(_ghost_root) + _gos.sep})
             if _ghost_root else ())
def _gx_in_repo(f):
    # whether a frame runs the repository's own code (or its tests), not a library's. Code with no
    # file (frozen modules, code compiled from a string: dataclasses' and attrs' methods) is no
    # file of it, whatever the working directory; a doctest's examples are its own.
    fn = f.f_code.co_filename
    if fn.startswith("<doctest "):
        return True
    return (bool(_gx_rootp) and fn != _ghost_here and "-packages" + _gos.sep not in fn
            and _gp.isabs(fn) and _gp.abspath(fn).startswith(_gx_rootp))
def _gx_class(self):
    # isinstance() falls back on __class__: the repository's own code asking a stand-in what it is
    # (a scan of vars(cls) for Field objects) gets a gap; library code (dataclasses, enum, inspect,
    # mock, pytest) gets the stand-in's own class. An ABC's or a protocol's __instancecheck__ asks
    # for whoever called isinstance.
    f, checks = _gsys._getframe(1), _gx_abc_checks()
    while f is not None and f.f_code in checks:
        f = f.f_back
    if f is not None and _gx_in_repo(f):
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
_gx_stdlib = _gp.dirname(_gp.realpath(_gos.__file__)) + _gos.sep
_gx_stdmods = {}
def _gx_file(m):
    # a module's file. A plain module's is read from its namespace: getattr would run its module
    # __getattr__ when it has none, and a namespace stand-in's logs the program asking for the
    # package's file (nsinit), which these hooks asking is not
    try:
        if type(m) is _gtypes.ModuleType:
            return m.__dict__.get("__file__")
        return getattr(m, "__file__", None)
    except Exception:
        return None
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
    f = _gp.realpath(_gx_file(m) or "")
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
        f = _gx_file(_gsys.modules.get(_gx_modname(c)))
        return (not f or _gp.realpath(f) not in _ghost_partial
                or _gp.relpath(f, _ghost_root) in _ghost_facts)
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
    # note a hidden class statement on a class it subclasses (not on the standard library's, nor
    # on a typing.Protocol: every name in a protocol's __dict__ is a member that a runtime check
    # asks an object for, and no object has __subclasses__)
    if b is object or _gx_std(b) or b.__dict__.get("_is_protocol"):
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
def _gx_lost_line(A, st):
    # The line of the definition st stands in for, if it is one of the build's stand-ins for a
    # definition it gave up (ghostrepo.ghost._stand_in_lost): `def name(*a, **k):
    # __ghost_gap_at__(__file__, L)`, or `name = __ghost_deco__(__file__, L)(None)` (`Cls.name = `
    # after the module's last line); None for any other statement.
    if isinstance(st, (A.FunctionDef, A.AsyncFunctionDef)) and len(st.body) == 1:
        a, hook = st.args, "__ghost_gap_at__"
        if (getattr(a, "posonlyargs", None) or a.args or a.kwonlyargs or a.defaults or a.kw_defaults
                or a.vararg is None or a.vararg.arg != "a" or a.kwarg is None or a.kwarg.arg != "k"
                or a.vararg.annotation is not None or a.kwarg.annotation is not None or st.returns is not None):
            return None
        c = st.body[0].value if isinstance(st.body[0], A.Expr) else None
    elif (isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], (A.Name, A.Attribute))
          and isinstance(st.value, A.Call) and not st.value.keywords and len(st.value.args) == 1
          and isinstance(st.value.args[0], A.Constant) and st.value.args[0].value is None):
        c, hook = st.value.func, "__ghost_deco__"
    else:
        return None
    if (isinstance(c, A.Call) and isinstance(c.func, A.Name) and c.func.id == hook and not c.keywords
            and len(c.args) == 2 and isinstance(c.args[0], A.Name) and c.args[0].id == "__file__"
            and isinstance(c.args[1], A.Constant) and type(c.args[1].value) is int):
        return c.args[1].value
    return None
def _gx_lost_sigs(A, tree):
    # The build's stand-in for a def it gave up (`def name(*a, **k): __ghost_gap_at__(__file__, L)`,
    # ghostrepo.ghost._stand_in_lost) gets __ghost_sig__ as its innermost decorator, as the filler's
    # function for a hidden def does: what its kept decorators, or anything else, read of its
    # signature, annotations and docstring is the given-up def's, a gap like a call. Returns how
    # many it found.
    n = 0
    for f in A.walk(tree):
        L = _gx_lost_line(A, f) if isinstance(f, (A.FunctionDef, A.AsyncFunctionDef)) else None
        if L is None:
            continue
        call = A.Call(A.Name("__ghost_sig__", A.Load()), [A.Name("__file__", A.Load()), A.Constant(L)], [])
        f.decorator_list.append(A.fix_missing_locations(A.copy_location(call, f)))
        n += 1
    return n
def _gx_placed(A, tree, facts, patched, kept, path, src=None):
    # Witnessed statements the build put in a def or class that is not theirs. It places a line by
    # its indentation in the blocks the lines before it leave open, so under a def or class header
    # it never saw the line lands in another body as deep: a class's methods in the class above,
    # a function's lines in a class body. There it runs, and a name it misses there may be one the
    # real module binds, which is not logged (_GhostBuiltins). Such a statement becomes a gap where
    # it stands, with all it holds. A statement's own def or class is the innermost one whose body
    # holds its first line (decorators and a header run outside it, a simple statement on the
    # header's line inside); a stand-in for a definition the build gave up stands for that line.
    # Below a def whose own line is not witnessed (the filler's, never called) no witnessed line is
    # checked: the loader takes its names and effects for hidden ones. A def or class whose header
    # the patch rewrote is the one the facts list under the line the patch put in its place
    # (remap_facts: rewritten); where the patch put no def or class line there, the lines left of
    # its body are in one the facts do not know (unplaced). A line the patch added is where the
    # patch put it, which the facts show only inside a definition (one ending in added lines does
    # not span them): it is out of place where no def or class around it here is the one they
    # show (one the build lacks the line of, around one here, aside: the filler's def stands for
    # it), or where one around it here has ended before it, a statement coming between its last
    # line (its own line, for one the patch added) and the line: a def or class line of the facts,
    # or one on a line the build lacks at or left of its column. Where a statement starts on such
    # a line, the facts' indentation profile shows (a method added after the last line of a class
    # whose header is not witnessed lands in the class above, and so does a line added after the
    # comments that end a hidden `if` below a class), as does the width the facts give a line the
    # patch added, or a def or class line; past the patch's first edit the profile does not say
    # (an edit may open a bracket or string around the lines after it): any other line there that
    # the build lacks may hold one. Below a def of the filler's, which stands for a hidden header,
    # an added line is out of place too, unless a def the build lacks runs it (one the facts show
    # around it: around), or it only binds names in a class the build lacks, which the loader
    # stands in for. Where it stands it becomes a gap; where that runs only in a def it is not in
    # (or never, the filler's), a gap before the outermost def or class around it that it is not
    # in runs where it does: in the body holding that one, on import, or in the def that runs it
    # (the innermost one around it that has not ended, here or by the facts), when that is
    # called. A statement the patch added at or left of the column of a witnessed header ends that
    # def or class where the facts still span it: the lines from its first line on (its first
    # decorator, if it has one) are in another block (a def added in the middle of a method takes
    # the method's last lines). A decorated definition is the patch's if the patch added every line
    # of it down to its def or class line; else it is placed as a witnessed one. In a module or
    # class body a witnessed statement is out of place too where its bindings and effects sit in
    # other compound statements than the facts show (where): under a clause header the build never
    # saw (an else, an except) it lands in another branch of the statement above, and runs when
    # that one does. Where the patch changed the statements around one, the facts do not say where
    # it sits: it is in place if the build has every line from the outermost statement around it to
    # it. The facts never say where an added line sits among the compound statements of its body,
    # and list no name or effect of it: one that lands in another branch (under a hidden else) is
    # not checked (a name it binds in the module is unsure all the same: _ghost_facts_code; what
    # else it does, or a name it binds in a class, is not). In a function nothing hidden runs
    # unguarded (the fill raises before the lines after a gap), nor below an opener of the filler's
    # outside one (it logs first). kept: the witnessed lines (None: all); src: the source, whose
    # tabs widen the columns as the profile's do.
    if kept is None:
        return
    scopes, unplaced, prof = facts.get("scopes", {}), facts.get("unplaced", ()), facts.get("indent")
    put, text = facts.get("widths", {}), src.split("\n") if isinstance(src, str) else None

    def col(n):
        # the width n's line is indented by, a tab reaching the next multiple of 8 as in the facts
        t = text[n.lineno - 1][:n.col_offset] if text is not None and 0 < n.lineno <= len(text) else None
        return len(t.expandtabs(8)) if t is not None and not t.strip(" \t\f") else n.col_offset

    cols = {(n.lineno, n.name): col(n) for n in A.walk(tree)
            if isinstance(n, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)) and n.lineno in kept
            and _gx_lost_line(A, n) is None}
    # the statements whose first line the patch added (a decorated one's is its first decorator's)
    cut = [(L, col(n)) for n in A.walk(tree) if isinstance(n, A.stmt)
           for L in [min([d.lineno for d in getattr(n, "decorator_list", ())] + [n.lineno])] if L in patched]
    inner, heads, ends, kinds, marks, gaps = {}, {}, {}, {}, {}, {}
    for k, f in sorted(scopes.items(), key=lambda x: int(x[0])):
        s = heads[int(k)] = (int(k), f.get("name"))
        kinds[s] = f.get("kind")
        ends[s] = min([f.get("end", 0)] + [L - 1 for L, c in cut if s in cols and s[0] < L and c <= cols[s]])
        for L in range(s[0] + 1, ends[s] + 1):
            inner[L] = s

    def width(x):
        # the width a statement on line x starts at (-1: none starts there; None: not known): a
        # line the patch added shows it, any other the profile, which past the patch's first edit
        # does not say (remap_facts), or else the text of a line the build has (any code on it may
        # start one, though it continues one)
        w = put.get(str(x), prof[x - 1] if isinstance(prof, list) and 0 < x <= len(prof) else None)
        if w is None and x in kept and text is not None and 0 < x <= len(text):
            t = text[x - 1].lstrip(" \t\f")
            w = len(text[x - 1][:len(text[x - 1]) - len(t)].expandtabs(8)) if t and t[0] != "#" else -1
        return w

    def starts(x, c):
        # whether a statement at or left of column c may start on line x
        w = width(x)
        return w is None or 0 <= w <= c

    def ended(s, line):
        # whether s ended before line: a statement between its last line and line is not in it.
        # Only the lines the build lacks are looked at: one it has would end s here as well. One
        # the patch added has no last line in the facts: it is looked at from its own line (a def
        # or class line of the facts below it may be one it holds, as a class it adds around them)
        e = ends.get(s, s[0])
        return ((s in ends and (any(e < h < line for h in heads) or any(e < lo <= line for lo, _ in unplaced)))
                or any(x not in kept and starts(x, cols.get(s, 10 ** 9)) for x in range(e + 1, line)))

    def around(line):
        # the innermost def or class of the facts around line, a line the patch added: by its span
        # or, for one whose own line the build lacks, past its span (the facts do not span the
        # lines a patch adds after a def's last), where the line is deeper than the def's line and
        # no line between them starts a statement at or left of that
        w, t = width(line), inner.get(line)
        for s in heads.values():
            c = width(s[0]) if s[0] not in kept else None
            if ((t is None or s[0] > t[0]) and ends[s] < line and c is not None and w is not None and 0 <= c < w
                    and not any(starts(x, c) for x in range(ends[s] + 1, line))):
                t = s
        return t

    def escaped(line, st, outer):
        # The outermost of outer (the defs and classes around st, a statement the patch added on
        # line, here, the filler's defs as None, each with the body it stands in and the statement
        # of that body holding it) that the line is not in: one that ended before it, or a def of
        # the filler's. Only those below the def that runs the line count, the innermost one
        # around it that has not ended, here or by the facts (around); where the build lacks that
        # def (its line is hidden), none here runs when it does, and a lookup of its name that
        # misses is logged. None too where st only binds names (no effect: _gx_effects) in a class
        # the build lacks the line of, the innermost def or class of the facts around it (and no
        # line the patch added that the build lacks may end it before): they are looked up through
        # the class, a lookup of which is logged (_gx_classes).
        t = around(line)
        if t is not None and kinds.get(t) == "class" and t[0] not in kept and t[0] not in patched:
            c, w = width(t[0]), width(line)
            if (not any(x in patched and x not in kept and (c is None or starts(x, c)) for x in range(t[0] + 1, line))
                    and (c is None or (w is not None and w > c)) and not _gx_effects(A, A.Module([st], []))):
                return None
        while t is not None and kinds.get(t) not in ("def", "async"):
            t = inner.get(t[0])
        runs = [e[0] for e in outer if e[0] is not None and e[1] and not ended(e[0], line)] + [t] * (t is not None)
        top = max(runs, key=lambda x: x[0], default=None)
        keys = [e[0] for e in outer]
        if top is not None and top not in keys:
            return None
        return next((e for e in outer[keys.index(top) + 1 if top is not None else 0:]
                     if e[0] is None or ended(e[0], line)), None)

    def above(r, chain):
        # whether r, a def or class of the facts whose line the build lacks (the filler's def
        # stands for it), is around one of chain by its span: whether a line the patch added after
        # the last line of that one is still in it is for ended to say
        return r[0] not in kept and any(r[0] < c[0] <= ends.get(r, r[0]) for c in chain)

    def whose(line, r, q):
        # r, unless line is in what is left of a body within r whose header the patch replaced
        # with no def or class line: the facts do not say which def or class that is. It is q, the
        # one around it here, if the build has every line from q's to it; else none here is.
        for lo, hi in unplaced:
            if lo <= line <= hi and (r is None or r[0] < lo):
                return q if q is not None and all(x in kept for x in range(q[0], line)) else (lo, None)
        return r

    def misplaced(lines, ns, branch):
        # whether one of lines binds a name of the namespace or has an effect there (ns: its
        # facts; None in a function) in other compound statements than branch, those around it
        # here (innermost first)
        if ns is None:
            return False
        if id(ns) not in marks:
            marks[id(ns)] = ({L for ls in ns.get("names", {}).values() for L in ls}
                             | set(ns.get("effects", ())) | set(ns.get("annotations", ())))
        where = ns.get("where", {})
        for L in lines:
            w = where.get(str(L))
            if L in patched or (w is None and (L not in marks[id(ns)] or not branch)):
                continue
            if w is None:
                # nested here, where the patch changed what is around it (remap_facts drops where):
                # in place if the build has every line from the outermost statement around it here
                # to it, so no clause or header it lacks comes between
                if any(x not in kept for x in range(branch[-1][0], L)):
                    return True
            # a header the build wrote (a try for a witnessed except) stands for a hidden one
            elif len(w) != len(branch) or any(c != gc or t != gt or (h != gh if gh in kept else h in kept)
                                              for (h, c, t), (gh, gc, gt) in zip(w, branch)):
                return True
        return False

    def visit(lst, q, chain, ns, branch, outer, body, top):
        # q: the innermost def or class around lst that the facts show (one whose line the patch
        # added is where the patch put it); chain: all of them; ns, branch: see misplaced; outer,
        # body, top: the defs and classes around lst here (see escaped), the body of the innermost
        # of them (the module's), and that body's statement holding lst (None: lst is the body)
        filler = any(e[0] is None for e in outer)
        for i, st in enumerate(lst):
            hold = st if top is None else top
            defn = isinstance(st, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef))
            decos = [d.lineno for d in getattr(st, "decorator_list", ())]
            lost = _gx_lost_line(A, st)
            if lost is not None:
                line, r, added, lines = lost, whose(lost, inner.get(lost), q), lost in patched, [lost]
                tg = st.targets[0] if isinstance(st, A.Assign) else None
                if isinstance(tg, A.Attribute):
                    # bound after the module's last line in the class its path names: in place if
                    # the classes around the line have those names (mangled as the build wrote them)
                    got, x = [], tg.value
                    while isinstance(x, A.Attribute):
                        got[:0], x = [x.attr], x.value
                    want, s = [], r
                    while s is not None:
                        want[:0], s = [s[1]], inner.get(s[0])
                    want = [n if not (n.startswith("__") and not n.endswith("__") and p.lstrip("_"))
                            else "_" + p.lstrip("_") + n for p, n in zip([""] + want, want)]
                    r, lines = (q if [getattr(x, "id", None)] + got == want else ()), ()
            elif st.lineno in kept or kept.intersection(decos):
                # the patch's if it added every line of it down to its own (a decorated def's): a
                # witnessed decorator, or a def line under added decorators, places it as witnessed
                line, added = min(decos + [st.lineno]), all(x in patched for x in decos + [st.lineno])
                one = not defn and type(st).__name__ not in _GX_COMPOUND and line in heads
                r = heads[line] if one else whose(line, inner.get(line), q)  # one: `def f(): return 1`
                # what it runs where it stands: its lines up to its first block (a header, its
                # decorators; a def's line binds its name even with its body on it) that the build
                # has: a hidden line before the first statement of a block it has is in the block
                first = min([x.lineno for x in A.iter_child_nodes(st) if isinstance(x, (A.stmt, A.excepthandler))]
                            + [c.pattern.lineno for c in getattr(st, "cases", None) or []] + [st.end_lineno + 1])
                lines = [x for x in range(line, max(first, st.lineno + 1) if defn else first) if x in kept]
            else:
                line = None  # the filler's
            esc = escaped(line, st, outer) if line is not None and added else None
            if line is not None and (((r is not None and r not in chain and not above(r, chain))
                                      or any(ended(s, line) for s in chain)
                                      or esc is not None) if added
                                     else (not filler and (r != q or misplaced(lines, ns, branch)))):
                lst[i] = _gx_at(A, path, line, st)
                if esc is not None:  # the first such line's, before the statement holding that def or class
                    gaps.setdefault((id(esc[2]), id(esc[3])), (esc[2], esc[3], _gx_at(A, path, line, esc[3])))
            elif defn:
                if lost is None and st.lineno in kept:
                    s = (st.lineno, st.name)
                    f = scopes.get(str(st.lineno)) if heads.get(st.lineno) == s else None
                    sub = f if isinstance(st, A.ClassDef) and f is not None and f.get("kind") == "class" else None
                    visit(st.body, s if st.lineno not in patched or f is not None else q, chain | {s}, sub, (),
                          outer + [(s, not isinstance(st, A.ClassDef), body, hold)], st.body, None)
                elif lost is None:  # the filler's: only the lines the patch added below it are looked at
                    visit(st.body, q, chain, None, (), outer + [(None, True, body, hold)], st.body, None)
            else:
                # below an opener of the filler's (`if __ghost_datagap__(k):`, before a witnessed
                # else) nothing runs before it logs
                T, sub_ns = type(st).__name__, None if _gx_filler(A, st) else ns
                for fld in ("body", "orelse", "finalbody"):
                    sub = getattr(st, fld, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], A.stmt):
                        visit(sub, q, chain, sub_ns, ((st.lineno, fld, T),) + branch, outer, body, hold)
                for h in getattr(st, "handlers", None) or []:
                    visit(h.body, q, chain, sub_ns, ((st.lineno, "h%d" % h.lineno, T),) + branch, outer, body, hold)
                for c in getattr(st, "cases", None) or []:
                    visit(c.body, q, chain, sub_ns, ((st.lineno, "c%d" % c.pattern.lineno, T),) + branch, outer, body,
                          hold)
    visit(tree.body, None, frozenset(), facts, (), [], tree.body, None)
    for lst, st, gap in gaps.values():
        lst.insert([x is st for x in lst].index(True), gap)
def _ghost_lost_code(loader, name, filename, where, fix=None):
    # The code of a partial module without static facts that holds such a stand-in, compiled as
    # the import compiles it but with __ghost_sig__ (_gx_lost_sigs); None for any other module, or
    # one that does not compile, which the loader runs (or fails on) itself. Its bytes are looked
    # at first: decoding them imports tokenize. ``fix``: what the import would do to the tree as
    # well (_GhostRewrittenSource.fix).
    try:
        data = loader.get_data(filename)
        if not isinstance(data, bytes) or b"__ghost_gap_at__(__file__, " not in data:
            return None
        src = loader.get_source(name)
    except Exception:
        return None
    if not isinstance(src, str):
        return None
    try:
        import ast as A
        try:
            tree = A.parse(src, filename)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None
        if not _gx_lost_sigs(A, tree):
            return None
        if fix is not None:
            fix(tree)
        try:
            return compile(tree, filename, "exec", dont_inherit=True)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None
    except Exception as ex:  # never silently: the stand-ins' signatures could not be enforced
        _ghost_note("hookfail", "lost " + str(where) + " " + type(ex).__name__)
        return None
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
def _ghost_facts_code(src, facts, filename, kept, fix=None):
    # ``kept``: the module's witnessed lines (_ghost_known_entry); ``fix``: what the import would do
    # to the tree as well (_GhostRewrittenSource.fix), applied last
    import ast as A
    import __future__ as F
    tree = A.parse(src, filename)
    patched = set(facts.get("patched", ()))
    scopes = facts.get("scopes", {})
    _gx_placed(A, tree, facts, patched, kept, filename, src)  # first: what follows takes the defs for real ones
    _gx_lost_sigs(A, tree)  # before _gx_func below changes their bodies
    fillers = _gx_fillers(A, tree, scopes, patched, filename)
    defs = {}
    for n in A.walk(tree):
        if isinstance(n, (A.FunctionDef, A.AsyncFunctionDef, A.ClassDef)) and id(n) not in fillers:
            defs[(n.lineno, n.name)] = n
    # names a hidden line of the module, or of one of its classes, binds, those a line the
    # reconstruction lacks or cannot place may bind (remap_facts: unsure), and those a statement
    # the patch added binds in the module inside a compound statement here, which may be another
    # branch than its own (_gx_placed): a lookup that misses anything else misses in the real
    # module too (unless a star import may bind it: then None)
    extra, bind, tops = set(facts.get("unsure", ())), _gx_bindlines(A, tree), {st.lineno for st in tree.body}
    mod_unsure = (_gx_unsure(facts.get("names", {}), bind) | (extra - {"*"})
                  | {n for n, ls in bind.items() if any(L in patched and L not in tops for L in ls)})
    any_unsure, cls_unsure = set(mod_unsure), {}
    for key, f in scopes.items():
        if f.get("kind") == "class":
            node = defs.get((int(key), f.get("name")))
            cls_unsure[key] = (_gx_unsure(f.get("names", {}), _gx_bindlines(A, node)) if node is not None
                               else set(f.get("names", {})))
            any_unsure |= cls_unsure[key]
    star = bool(facts.get("star", [0])) or "*" in extra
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
    if fix is not None:
        fix(tree)
    flags = 0
    for name in facts.get("future", ()):
        feat = getattr(F, name, None)
        if feat is not None:
            flags |= feat.compiler_flag
    return compile(tree, filename, "exec", flags=flags, dont_inherit=True), stale, unsure
'''


# Code read without being run. The filler logs only when it runs; a reader that takes a function's
# code instead of running it gets the filler in place of the real code, and nothing is logged.
# numba compiles functions from their bytecode and never compiles filler (it refuses the gap
# exception and cannot type the gap helpers), so compiling filler is a gap where it stands, and a
# global the module may lack is looked up as running code would look it up. inspect.getsourcelines
# (and getsource) hands source to its caller: a span with a line the reconstruction does not know,
# or has only as a blank in place of a comment, is a data gap, unless a tool reads it (pytest
# showing a failure). Two readers take more or less than the span: before 3.13 inspect finds a
# class by name, so a class of that name the reconstruction lacks may be the one it would return;
# typeguard reads the whole module to compile one function, which needs only the code of the scopes
# around it. Whole-file readers, linters reading through tokenize.open among them, go through the
# open hook. Patched on import, in reconstructions, also where pytest's assertion rewriter does the
# import. Any other reader that refuses the filler and quotes it, a compiler the hooks do not know,
# fails a test with that quote: an exception pytest reports that quotes the filler is a gap too.
_READ_HOOKS = r'''
_ghost_open = open  # bound now: a test may mock open later
_ghost_known = None
def _ghost_relreal(path):
    return _gp.relpath(_gp.realpath(path), _gp.realpath(_ghost_root)).replace(_gos.sep, "/")
def _ghost_known_entry(rel):
    # what KNOWN_SIDECAR says of the file at rel (from the root): the lines the reconstruction has
    # verbatim (None: all of its code) and those it has blank in place of comments; None if it
    # lists no such file, or cannot be read
    global _ghost_known
    if _ghost_known is None:
        import json
        try:
            with _ghost_open(_gp.join(_ghost_root, ".ghost_known.json")) as fh:
                _ghost_known = {p: (set(e["kept"]) if "kept" in e else None, set(e.get("withheld", ())))
                                for p, e in json.load(fh).items()}
        except Exception:
            _ghost_known = {}
    return _ghost_known.get(rel)
def _ghost_unknown(path, ks, text=True):
    # the first of the lines ks of path whose code the reconstruction lacks, or with text, whose
    # text: it writes blank lines in place of comments never disclosed; None if it has them all
    if _gp.realpath(path) not in _ghost_data:
        return None
    kept, held = _ghost_known_entry(_ghost_relreal(path)) or (set(), ())
    for k in ks:
        if (kept is not None and k not in kept) or (text and k in held):
            return k
    return None
_ghost_tg = _gos.sep + "typeguard" + _gos.sep
def _ghost_compiled_alone():
    # typeguard's @typechecked (its instrument(f)) reads the whole module and compiles f alone from
    # its tree; f for that reader, None for any other
    f = _gsys._getframe(1)
    while f is not None and (f.f_code.co_filename == _ghost_here
                             or f.f_code.co_filename.endswith(_gos.sep + "inspect.py")):
        f = f.f_back
    if f is not None and f.f_code.co_name == "instrument" and _ghost_tg in f.f_code.co_filename:
        fn = f.f_locals.get("f")
        return fn if hasattr(fn, "__code__") else None
    return None
def _ghost_alone_lines(path, first, n):
    # what compiling the definition that starts at line ``first`` alone takes from the module: all
    # but the other definitions, which typeguard drops or (nested off the path to it) compiles
    # apart; their names it keeps. Only static facts tell definitions from hidden code around
    # them; None without facts of the file
    fx = _ghost_facts.get(_ghost_relreal(path)) or {}
    spans = [(min([int(k)] + list(s.get("decorators", ()))), s.get("end", int(k)), int(k))
             for k, s in fx.get("scopes", {}).items()]
    ends = [e for a, e, _ in spans if a == first]
    if not ends:
        return None
    end, skip = max(ends), set()
    for a, e, k in spans:
        if not (a <= first <= e or first <= a <= e <= end):  # neither around it nor inside it
            skip.update(j for j in range(a, e + 1) if j != k)
    return [k for k in range(1, n + 1) if k not in skip]
def _ghost_rival_lines(mod, path, cls, lines, lnum):
    # Before 3.13 inspect finds a class by name in the module text, not by where it was defined:
    # the first class of its qualname (an older inspect: the first top-level line a regex matches,
    # else the least indented). The lines that may hold a class it would take instead: with static
    # facts, the lines of the classes of that name and of the definitions around them (they make
    # the qualname); without, every line one could be on
    upto = lnum if (hasattr(mod, "_ClassFinder") or not lines[0][:1].isspace()) else 1 << 30
    fx = _ghost_facts.get(_ghost_relreal(path))
    if fx is None:
        import linecache
        return range(1, min(upto, len(linecache.getlines(path)) + 1))
    sc = [(int(k), s) for k, s in fx.get("scopes", {}).items()]
    rivals = [k for k, s in sc if s.get("kind") == "class" and s.get("name") == cls.__name__ and k < upto]
    return sorted({k for k, s in sc for r in rivals if k <= r <= s.get("end", k)})
def _ghost_read_gap(mod, obj, path, lines, lnum):
    # the first line the reconstruction lacks of what getsourcelines hands its caller
    if not lnum:  # a whole module
        fn = _ghost_compiled_alone()
        if fn is None:
            return _ghost_unknown(path, range(1, len(lines) + 1))
        ks = None
        if _gp.realpath(fn.__code__.co_filename) == _gp.realpath(path):
            ks = _ghost_alone_lines(path, fn.__code__.co_firstlineno, len(lines))
        return _ghost_unknown(path, range(1, len(lines) + 1) if ks is None else ks, text=False)  # a tree
    k = _ghost_unknown(path, range(lnum, lnum + len(lines)))
    if k is None and _gsys.version_info < (3, 13) and mod.isclass(obj):
        k = _ghost_unknown(path, _ghost_rival_lines(mod, path, obj, lines, lnum), text=False)
    return k
def _ghost_like(f, orig):
    # a patched function answers to the real one's name: pickle (by reference) finds it there
    for a in ("__module__", "__name__", "__qualname__", "__doc__"):
        if hasattr(orig, a):
            setattr(f, a, getattr(orig, a))
    return f
def _ghost_patch_inspect(mod):
    orig = mod.getsourcelines
    def getsourcelines(object):
        lines, lnum = orig(object)
        try:
            obj = mod.unwrap(object)
            path = mod.getsourcefile(obj)
            k = path and _ghost_read_gap(mod, obj, path, lines, lnum)
            if k and not _ghost_by_importer():
                _ghost_note("datagap", _gp.realpath(path) + ":" + str(k))
        except Exception as ex:
            _ghost_note("hookfail", "getsource " + type(ex).__name__)
        return lines, lnum
    mod.getsourcelines = _ghost_like(getsourcelines, orig)
_ghost_compiled = set()
_ghost_gaps_read = set()
def _ghost_gap_read(path, line):
    # a gap that code read without running it, logged once whichever check below found it
    try:
        k = _gp.realpath(path) + ":" + str(line)
    except Exception:
        k = path + ":" + str(line)
    if k not in _ghost_gaps_read:
        _ghost_gaps_read.add(k)
        _ghost_note("gap", path + ":" + str(line))
def _ghost_compile_check(code, glb):
    # numba compiles ``code`` and the code nested in it: log what running it would log first
    import dis
    b = glb.get("__builtins__") if isinstance(glb, dict) else None
    b = b if isinstance(b, _GhostBuiltins) else None
    todo = [code]
    while todo:
        co = todo.pop()
        if co in _ghost_compiled:
            continue
        _ghost_compiled.add(co)
        todo.extend(c for c in co.co_consts if isinstance(c, type(code)))
        if b is None and not any(x.startswith(("__GhostGap__", "__ghost_")) for x in co.co_names):
            continue
        line, gap = co.co_firstlineno, None
        for ins in dis.get_instructions(co):
            k = getattr(ins, "line_number", ins.starts_line)  # 3.13 made starts_line a flag
            if k is not None:
                line = k
            if ins.opname not in ("LOAD_GLOBAL", "LOAD_NAME"):
                continue
            if ins.argval.startswith(("__GhostGap__", "__ghost_")):
                gap = line if gap is None else gap
            elif b is not None and ins.argval not in glb:
                try:
                    b[ins.argval]  # logs the miss of a name a hidden line may bind
                except KeyError:
                    pass
        if gap is not None:
            _ghost_gap_read(co.co_filename, gap)
def _ghost_patch_numba(mod):
    # FunctionIdentity.from_function: numba's one way to a function's bytecode, for every compile
    fi = mod.FunctionIdentity
    orig = fi.from_function.__func__
    def from_function(cls, pyfunc):
        self = orig(cls, pyfunc)
        try:
            _ghost_compile_check(self.code, getattr(self.func, "__globals__", None))
        except Exception as ex:
            _ghost_note("hookfail", "numba " + type(ex).__name__)
        return self
    fi.from_function = classmethod(_ghost_like(from_function, orig))
_ghost_quote = _ghost_raised = _ghost_refs = None
def _ghost_quoted(exc):
    # (see _ghost_patch_runner) logs the gaps whose filler an exception pytest reports quotes, or
    # its causes and contexts, or what a doctest failure (exc_info, failures; got, the example's
    # output, where it shows another exception than the one documented) or a group holds: in its
    # message (a SyntaxError's line, its notes too), or in a line of its traceback. None for one
    # the filler raised (or that a doctest's output shows it raised): it was logged when raised.
    # A quote names the line of a file that holds its text, and the same filler (a number is a
    # line, and files known in part share them) may stand in another file at a line the run never
    # reached, or at the quote's number where a patch moved the one quoted. So the file is the one
    # the message names (a compiler's or a traceback's 'File "...", line N', a linter's path.py:N, a
    # SyntaxError's file), else one the exception's traceback passes through, else one the
    # traceback of another exception of the report passes through (a cause, a context), else any
    # that holds the text; in it the line named, else the line the filler's number names, else
    # any that holds it. A filler that names its line after __file__ (a stand-in for a definition
    # the build gave up) is logged at that line, as running it logs.
    global _ghost_quote, _ghost_raised, _ghost_refs
    if not _ghost_data:  # no file known in part: no filler anywhere
        return
    if _ghost_quote is None:
        import re
        _ghost_quote = re.compile(_ghost_fillers)
        _ghost_raised = re.compile(r"(?m)^(?:\w+\.)*__GhostGap__(?::|$)")  # a traceback's last line
        # a linter's path starts a word (one found from inside a word is found from its start):
        # tried from inside words too, it would be tried from each character of a long word (a
        # literal's repr, a blob) to the word's end, a time that grows with the square of the
        # word's length, here in pytest's report
        _ghost_refs = re.compile(r'File "([^"\n]+)", line (\d+)|(?<![^\s"\'()<>\[\]])([^\s"\'()<>\[\]]+\.py):(\d+)')
    texts = {}
    def lines(p):
        if p not in texts:
            try:
                with _ghost_open(p, encoding="utf-8", errors="replace") as fh:
                    texts[p] = fh.read().split("\n")
            except Exception:
                texts[p] = []
        return texts[p]
    def line(p, n):
        ls = lines(p)
        return ls[n - 1] if n and 0 < n <= len(ls) else ""
    def known(p):
        # the real path of the Python file known in part that a message names (a relative path:
        # from the working directory, as numba writes it, or from the root), else None
        try:
            for x in ([p] if _gp.isabs(p) else [_gp.join(_gosn.getcwd(), p), _gp.join(_ghost_root, p)]):
                r = _gp.realpath(x)
                if r in _ghost_data and r.endswith(".py"):
                    return r
        except Exception:
            pass
        return None
    def spots(files, text, n):
        # where the first of the files that hold the text hold it: at the line the filler's
        # number names, else at any line (a patch moved it)
        fs = [p for p in dict.fromkeys(files) if p]
        return ([(p, n) for p in fs if text in line(p, n)]
                or [(p, k) for p in fs for k, s in enumerate(lines(p), 1) if text in s])
    todo, seen, quoted, places, partly, passed = [exc], set(), [], [], {}, []
    while todo:
        e = todo.pop()
        if not isinstance(e, BaseException) or id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, __GhostGap__):
            return
        todo += [e.__cause__, e.__context__]
        msg, named = "", []
        try:  # the program's own code (a message, a property) may fail, or reach a gap
            for a in ("exc_info", "failures", "exceptions"):
                x = getattr(e, a, None)
                if isinstance(x, (tuple, list)):
                    todo += x
            t, notes, got = getattr(e, "text", None), getattr(e, "__notes__", None), getattr(e, "got", None)
            if isinstance(got, str) and _ghost_raised.search(got):
                return
            msg = "\n".join([str(e)] + [s for s in [t, got] + (notes if isinstance(notes, list) else [])
                                        if isinstance(s, str)])
            f, k = getattr(e, "filename", None), getattr(e, "lineno", None)  # a SyntaxError's
            if isinstance(f, str) and isinstance(k, int):
                named.append((f, k))
        except (Exception, __GhostGap__):
            pass
        own = []  # the files known in part that its traceback passes through
        tb = e.__traceback__
        while tb is not None:
            p, n = tb.tb_frame.f_code.co_filename, tb.tb_lineno
            try:
                if p not in partly:
                    r = _gp.realpath(p)
                    partly[p] = r if r in _ghost_data else None
                if partly[p]:
                    own.append(partly[p])
                    if _ghost_quote.search(line(p, n)):
                        places.append((p, n))
            except Exception:
                pass
            tb = tb.tb_next
        passed += own
        qs = list(_ghost_quote.finditer(msg))
        if qs:
            named += [(m.group(1) or m.group(3), int(m.group(2) or m.group(4))) for m in _ghost_refs.finditer(msg)]
            refs = [(r, k) for r, k in ((known(f), k) for f, k in named) if r]
            quoted += [(m.group(0), int(m.group(2) or m.group(3)), m.group(1) is not None, refs, own) for m in qs]
    data = sorted(p for p in _ghost_data if p.endswith(".py")) if quoted else []
    for text, n, fixed, refs, own in quoted:
        found = ([(p, k) for p, k in refs if text in line(p, k)] or spots([p for p, _ in refs], text, n)
                 or spots(own, text, n) or spots(passed, text, n) or spots(data, text, n))
        places += [(p, n if fixed else k) for p, k in found] or [("?", None)]
    for p, n in places:
        if n is not None:
            _ghost_gap_read(p, n)
        elif "?" not in _ghost_gaps_read:
            _ghost_gaps_read.add("?")
            _ghost_note("gap", "?")
def _ghost_patch_runner(mod):
    # A reader that refuses the filler (numba's compiler: "unsupported exception constant") fails
    # the test that called it, and what of its exception the output shows depends on pytest's
    # --tb style and version: with --tb=line before pytest 9, the first line of the message, for
    # numba a pipeline step and not the line. Every exception pytest reports, in a test's setup,
    # call or teardown or in collecting, passes check_interactive_exception (whether --pdb stops
    # there; called with or without it): one that quotes the filler is logged there, whatever the
    # output shows.
    orig = mod.check_interactive_exception
    def check_interactive_exception(call, report):
        try:
            if call.excinfo is not None:
                _ghost_quoted(call.excinfo.value)
        except Exception as ex:
            _ghost_note("hookfail", "pytest " + type(ex).__name__)
        return orig(call, report)
    mod.check_interactive_exception = _ghost_like(check_interactive_exception, orig)
def _ghost_patch_rewrite(mod):
    # pytest's assertion rewriter finds and loads the modules it rewrites itself, from ahead of the
    # finders below, which never see them: python_files = *.py has it rewrite every module the run
    # imports, numba's among them and the reconstruction's own (so are a module named on the
    # command line, a plugin and a module registered for rewriting). What those finders do with the
    # module an import finds is done there too: the directories a top-level import searched are
    # noted, a module patched on import gets the patching loader, and a partial module the partial
    # loader, around the rewriter's (_GhostRewrittenSource). Before pytest 5 the rewriter is a
    # finder and loader of the old protocol (find_module), which compiles the module when it finds
    # it: a partial module is left to the finders below, its asserts not rewritten.
    hook = mod.AssertionRewritingHook
    if hasattr(hook, "find_spec"):
        orig = hook.find_spec
        def find_spec(self, name, path=None, target=None):
            spec = orig(self, name, path, target)
            if spec is None or spec.loader is not self:
                return spec
            where = _ghost_rewriter_found(spec, path)
            if where is not None:
                spec.loader = _GhostPartialLoader(self, where, _GhostRewrittenSource(self, mod, spec))
            patch = _ghost_patches.get(name)
            if patch is not None:
                spec.loader = _GhostPatchLoader(spec.loader, patch)
            return spec
        hook.find_spec = _ghost_like(find_spec, orig)
    else:
        orig_find = hook.find_module
        def find_module(self, name, path=None):
            loader = orig_find(self, name, path)
            if loader is not self:
                return loader
            co = getattr(self, "modules", {}).get(name, (None,))[0]  # what it compiled, to load next
            if co is not None:
                import importlib.util
                if _ghost_rewriter_found(importlib.util.spec_from_file_location(name, co.co_filename), path):
                    self.modules.pop(name, None)
                    return None
            patch = _ghost_patches.get(name)
            return loader if patch is None else _GhostPatchOldLoader(self, patch)
        hook.find_module = _ghost_like(find_module, orig_find)
def _ghost_rewriter_found(spec, path):
    # (see _ghost_patch_rewrite) notes the directories a top-level import that pytest's rewriter
    # found ``spec`` for searched, as the partial finder does; the partial module it found, if any
    try:
        if path is None and _ghost_nsdirs:
            _ghost_paths_reached(spec, True)
        o = spec.origin
        if o and _gp.realpath(o) in _ghost_partial:
            return _gp.relpath(o, _ghost_root)
    except Exception:
        pass
    return None
class _GhostRewrittenSource:
    # The partial loader's reader of a module pytest's rewriter loads, which serves no source: the
    # module's file. The code the partial loader compiles itself (static facts, the stand-ins'
    # signatures) is what the rewriter would load: its asserts rewritten, and the module one the
    # rewriter loaded (register_assert_rewrite asks it, and its resource reader looks it up).
    def __init__(self, hook, mod, spec):
        self._hook = hook
        self._mod = mod  # _pytest.assertion.rewrite
        self._name = spec.name
        self._path = spec.origin
    def _file(self):
        import importlib.machinery
        return importlib.machinery.SourceFileLoader(self._name, self._path)
    def get_source(self, name):
        return self._file().get_source(name)
    def get_data(self, path):
        return self._file().get_data(path)
    def fix(self, tree):
        f = self._file()
        self._mod.rewrite_asserts(tree, f.get_data(f.path), f.path, self._hook.config)
        done = self._hook._rewritten_names
        if isinstance(done, dict):  # pytest 7 on: the module's file, by name
            import pathlib
            done[f.name] = pathlib.Path(f.path)
        else:
            done.add(f.name)
class _GhostPatchOldLoader:
    # _GhostPatchLoader for a loader of the old protocol (load_module): pytest's rewriter before 5
    def __init__(self, inner, patch):
        self._inner = inner
        self._patch = patch
    def load_module(self, fullname):
        module = self._inner.load_module(fullname)
        try:
            self._patch(module)
        except Exception as ex:  # never silently: what the module reads goes unchecked
            _ghost_note("hookfail", "patch " + fullname + " " + type(ex).__name__)
        return module
    def __getattr__(self, name):
        if name in ("_inner", "_patch"):  # a copy or an unpickled loader has no state yet: no recursion
            raise AttributeError(name)
        return getattr(self._inner, name)
_GhostPatchOldLoader.load_module.__code__ = _GhostPatchOldLoader.load_module.__code__.replace(
    co_filename=_ghost_frozen_external)  # as the partial loader's
# patched when imported (numba.bytecode: numba before 0.49)
_ghost_patches = {"inspect": _ghost_patch_inspect, "numba.core.bytecode": _ghost_patch_numba,
                  "numba.bytecode": _ghost_patch_numba, "_pytest.runner": _ghost_patch_runner,
                  "_pytest.assertion.rewrite": _ghost_patch_rewrite}
class _GhostPatchLoader:
    def __init__(self, inner, patch):
        self._inner = inner
        self._patch = patch
    def create_module(self, spec):
        return self._inner.create_module(spec)
    def exec_module(self, module):
        self._inner.exec_module(module)
        try:
            self._patch(module)
        except Exception as ex:  # never silently: what the module reads goes unchecked
            _ghost_note("hookfail", "patch " + module.__name__ + " " + type(ex).__name__)
    def __getattr__(self, name):
        if name in ("_inner", "_patch"):  # a copy or an unpickled loader has no state yet: no recursion
            raise AttributeError(name)
        return getattr(self._inner, name)
_GhostPatchLoader.exec_module.__code__ = _GhostPatchLoader.exec_module.__code__.replace(
    co_filename=_ghost_frozen_external)  # as the partial loader's
class _GhostPatchFinder:
    # asks the finders after it, the partial finder among them (a repository's own numba is
    # reconstructed too), so a name being found here is left to it
    _busy = set()
    @classmethod
    def find_spec(cls, name, path=None, target=None):
        patch = _ghost_patches.get(name)
        if patch is None or name in cls._busy:
            return None
        cls._busy.add(name)
        try:
            for f in _ghost_finders_after(cls):
                spec = f.find_spec(name, path, target)
                if spec is not None:
                    if hasattr(spec.loader, "exec_module"):
                        spec.loader = _GhostPatchLoader(spec.loader, patch)
                    return spec
        finally:
            cls._busy.discard(name)
        return None
if _ghost_data or _ghost_nsdirs:  # (the namespace stand-ins: what pytest's rewriter imports searched)
    for _gname, _gpatch in _ghost_patches.items():
        if _gname in _gsys.modules:
            _gpatch(_gsys.modules[_gname])
    _gsys.meta_path.insert(0, _GhostPatchFinder)
'''


_CHILD_HOOKS = r'''
# A child interpreter that does not load these hooks (a cleaned environment, or -S/-I/-E) runs the
# reconstruction blind: a gap there is a NameError and nothing is logged ("child"). Other programs
# started from a test are noted as "extproc": they may read the reconstruction's files unmonitored.
# A child given no environment (env=None, os.system, os.execv, multiprocessing's spawn and
# forkserver start methods) gets os.environ as the test has left it: that is what is checked then.
_ghost_site = _gp.dirname(_gp.abspath(_ghost_here))
_ghost_environ = _gos.environ
def _ghost_is_python(prog):
    b = _gp.basename(prog)
    if b.startswith("python") and all(c.isdigit() or c == "." for c in b[6:]):
        return True
    try:
        return _gp.realpath(prog) == _gp.realpath(_gsys.executable)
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
# Only in a reconstruction (it holds the manifests GhostRepo.write makes) do the hooks look into the
# scripts a run starts; in the real checkout they read nothing (a footprint would count the read).
_ghost_in_ghost = bool(_ghost_root) and _gp.exists(_gp.join(_ghost_root, ".ghost_partial_data"))
def _ghost_shebang(prog, env, cwd):
    # The interpreter command a script's first line names, if it is a Python: console scripts
    # (flake8, pytest, black) are Python children too. A missing script that the real repository
    # has (an ls name the reconstruction does not make) is a gap, as is one it may have, which runs
    # there (a data gap, as a read of it: _ghost_ext_missing), and so is a file of the repository
    # that cannot run: the reconstruction writes files without knowing their mode.
    if not _ghost_in_ghost:
        return None
    try:
        if _gp.dirname(prog):
            c = _gp.join(_gosn.fsdecode(cwd), prog) if cwd is not None else prog
            if not _gp.isfile(c):
                rel = _ghost_rel(_gp.abspath(c))
                gap = rel is not None and _ghost_absent(rel)
                if gap and gap[0] == "pathgap":
                    _ghost_note(*gap)
                elif not _gp.exists(c):
                    _ghost_ext_missing([_gp.abspath(c)], None)  # (where it leads, as a read of it)
                return None
        else:
            for c in (_gp.join(d, prog) for d in _gosn.get_exec_path(_gos.environ if env is None else env)):
                if _gp.isfile(c):
                    break
            else:
                return None
        rel = _ghost_rel(_gp.abspath(c))
        if rel is not None and not _ghost_whole(rel.split(_gos.sep)) and not _g_access(c, _gos.X_OK):
            _ghost_note("pathgap", rel)
            return None
        fd = _g_osopen(c, _gos.O_RDONLY)
        try:
            head = _gosn.read(fd, 8192).split(b"\n", 2)
        finally:
            _g_osclose(fd)
        words = []
        if head[0].startswith(b"#!"):
            words = _gosn.fsdecode(head[0][2:]).split()
        if words == ["/bin/sh"] and len(head) == 3 and head[1].startswith(b"'" * 3 + b"exec' "):
            # what pip and uv write when the interpreter's path is too long for #! or has spaces
            import shlex
            words = shlex.split(_gosn.fsdecode(head[1][9:]))
            if words[-2:] == ["$0", "$@"]:
                words = words[:-2]
        elif words and _gp.basename(words[0]) == "env":
            words = words[1:]
            while words and (words[0].startswith("-") or "=" in words[0]):
                words = words[1:]  # env's own options and assignments
        py = words if words and _ghost_is_python(words[0]) else None
        real = _gp.realpath(c)
        if real in _ghost_data and _ghost_data_here(real) and (py is None or not real.endswith(".py")):
            # a file the reconstruction has in part runs as it is here, its unknown lines too (a
            # reconstructed module that a Python runs: a gap in a function logs when it runs, and
            # the Python, as __main__, logs one whose top-level code is incomplete)
            r = _ghost_rel(real)
            _ghost_note("datagap", r if r is not None else rel)
        return py
    except Exception:
        return None
def _ghost_env_text(env, k):
    # k's value in an environment (keys and values str or bytes), as text; None if it is not set
    for key in (k, k.encode()):
        try:
            v = env.get(key)
        except Exception:  # os.environ refuses a bytes key
            continue
        if v is not None:
            return _gosn.fsdecode(v) if isinstance(v, bytes) else str(v)
    return None
def _ghost_env_blind(env):
    # whether a Python given the environment env (None: this process's own) runs without these
    # hooks: it loads them from PYTHONPATH, and they log to GHOST_HIT_LOG about GHOST_ROOT
    if env is None:
        env = _ghost_environ
    pp = (_ghost_env_text(env, "PYTHONPATH") or "").split(_gos.pathsep)
    return (_ghost_env_text(env, "GHOST_ROOT") != _ghost_root
            or _ghost_env_text(env, "GHOST_HIT_LOG") != _ghost_log
            or not any(p and _gp.abspath(p) == _ghost_site for p in pp))
def _ghost_py_script(argv):
    # the script a Python's words argv run (the first word past its options), or None: none with
    # -c, -m or "-" (a command, a module, standard input), nor past a word not known ("?")
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ("?", "-"):
            return None
        if a == "--" or not a.startswith("-"):
            s = argv[i + 1] if a == "--" and i + 1 < len(argv) else a
            return None if s in ("?", "-", "--") else s
        if a.startswith("--"):
            i += 2 if a == "--check-hash-based-pycs" else 1
            continue
        for j in range(1, len(a)):
            if a[j] in "cm":
                return None
            if a[j] in "WX":
                if j == len(a) - 1:
                    i += 1  # the option's argument is the next word
                break
        i += 1
    return None
def _ghost_python_child(prog, argv, env, cwd, blind_env):
    # whether prog is a Python, or a script whose first line runs one; and if it is, a "child"
    # record when it runs without these hooks (its flags, or blind_env(): its environment). The
    # script a Python runs, missing here, is read where the real repository may hold it, as one a
    # shell runs is (_ghost_shebang): a data gap (_ghost_ext_missing)
    interp = argv if _ghost_is_python(prog) else _ghost_shebang(prog, env, cwd)
    if interp is None:
        return False
    if interp is argv:
        s = _ghost_py_script(argv)
        if s is not None:
            _ghost_ext_missing([s], cwd)
    if _ghost_blind_flags(interp) or blind_env():
        _ghost_note("child", _gp.basename(prog) + " " + " ".join(argv[1:4]))
    return True
# What a shell runs (os.system, shell=True, sh -c ...): the command line is read as POSIX sh reads
# it, as far as each simple command's program and the environment it gets (assignments, export,
# unset, cd, env, and programs that run a command after their own options). A Python found there
# is checked as one started directly. A program, or an environment, that depends on what this does
# not read (a command substitution, eval, source) is taken to run without the hooks when the
# environment it would have does not load them, or is not known.
_GHOST_SH_SEPS = frozenset((";", "&", "&&", "||", "|", "|&", "(", ")", ";;", ";&"))
_GHOST_SH_OPS = ("<<<", "<<-", "&&", "||", ";;", ";&", "|&", ">>", "<<", ">&", "<&", ">|", "<>", "&>")
_GHOST_SH_KEYWORDS = frozenset(("!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while",
                                "until"))
_GHOST_SH_HEADERS = frozenset(("for", "case", "select", "function", "esac"))
_GHOST_SH_QUIET = frozenset(("true", "false", ":", "echo", "printf", "test", "[", "[[", "set", "shift",
                             "exit", "return", "wait", "trap", "umask", "read", "alias", "unalias", "type",
                             "hash", "ulimit", "pwd", "break", "continue", "let", "shopt", "getopts", "jobs",
                             "kill"))
_GHOST_SH_SETS = frozenset(("export", "readonly", "declare", "typeset", "local"))
_GHOST_SH_SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh"))
# programs that run the rest of their words as a command: (their options that take a value, how
# many words they take before the command)
_GHOST_SH_WRAPPERS = {
    "nohup": ((), 0), "setsid": ((), 0), "exec": (("-a",), 0), "command": ((), 0), "builtin": ((), 0),
    "nice": (("-n", "--adjustment"), 0), "time": (("-f", "--format", "-o", "--output"), 0),
    "timeout": (("-s", "--signal", "-k", "--kill-after"), 1), "chrt": ((), 1), "taskset": ((), 1), "busybox": ((), 0),
    "stdbuf": (("-i", "-o", "-e", "--input", "--output", "--error"), 0),
    "ionice": (("-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"), 0),
    "xargs": (("-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-L", "-n", "--max-args", "-P",
               "--max-procs", "-s", "--max-chars"), 0)}
def _ghost_sh_name(s):
    return bool(s) and (s[0].isalpha() or s[0] == "_") and all(c.isalnum() or c == "_" for c in s)
def _ghost_sh_skip(s, i, close):
    # past the close that ends what was opened before s[i] (nested pairs counted, quoted text
    # skipped); -1 if nothing does
    depth, n = 1, len(s)
    opener = {")": "(", "}": "{"}.get(close)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if close != "`" and c in "'\"":
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if (c == '"' and s[j] == "\\") else 1
            if j >= n:
                return -1
            i = j + 1
            continue
        if c == close:
            depth -= 1
            if depth == 0:
                return i + 1
        elif c == opener:
            depth += 1
        i += 1
    return -1
def _ghost_sh_dollar(s, i):
    # the expansion at s[i] == "$": (part, the index past it); None if it does not end
    n = len(s)
    c = s[i + 1] if i + 1 < n else ""
    if c == "(":
        j = _ghost_sh_skip(s, i + 2, ")")
        return None if j < 0 else (("unk", s[i:j]), j)
    if c == "{":
        j = _ghost_sh_skip(s, i + 2, "}")
        if j < 0:
            return None
        name = s[i + 2:j - 1]
        return (("var", name) if _ghost_sh_name(name) else ("unk", s[i:j])), j
    if c.isalpha() or c == "_":
        j = i + 1
        while j < n and (s[j].isalnum() or s[j] == "_"):
            j += 1
        return ("var", s[i + 1:j]), j
    if c and (c.isdigit() or c in "@*#?$!-"):
        return ("unk", s[i:i + 2]), i + 2
    return ("lit", "$"), i + 1
def _ghost_sh_lex(s):
    # the tokens of a command line, and the command substitutions in it ($(...), `...`): tokens
    # are ("op", text), and ("word", parts, text, glob) where parts are ("lit", text), ("var",
    # name) and ("unk", text) (an expansion not done here), and glob tells an unquoted pattern
    # (*, ?, [...]). None if the line does not parse (an open quote: the shell runs nothing of it)
    toks, subs, n, i = [], [], len(s), 0
    w = {"parts": [], "lit": [], "start": None, "doc": None, "glob": False, "lb": False}  # the word being read
    docs = []  # here-documents whose bodies follow the next newline: (delimiter, tabs stripped)
    def put(part):
        if w["lit"]:
            w["parts"].append(("lit", "".join(w["lit"])))
            w["lit"] = []
        w["parts"].append(part)
        t = part[1]
        if part[0] == "unk" and t[:2] == "$(" and t[:3] != "$((":
            subs.append((len(toks), t[2:-1]))
        elif part[0] == "unk" and t[:1] == "`":
            subs.append((len(toks), t[1:-1].replace("\\\\", "\0").replace("\\`", "`").replace("\\$", "$").replace("\0", "\\")))
    def end(at):
        if w["start"] is not None:
            if w["lit"]:
                w["parts"].append(("lit", "".join(w["lit"])))
            toks.append(("word", w["parts"], s[w["start"]:at], w["glob"]))
            if w["doc"] is not None:
                docs.append(("".join(t for k, t in w["parts"] if k == "lit"), w["doc"]))
                w["doc"] = None
        w["parts"], w["lit"], w["start"], w["glob"], w["lb"] = [], [], None, False, False
    while i < n:
        c = s[i]
        if c in " \t":
            end(i)
            i += 1
            continue
        if c == "\n":
            end(i)
            toks.append(("op", ";"))
            i += 1
            for d, tabs in docs:
                while i < n:
                    j = s.find("\n", i)
                    line = s[i:] if j < 0 else s[i:j]
                    i = n if j < 0 else j + 1
                    if (line.lstrip("\t") if tabs else line) == d:
                        break
            del docs[:]
            continue
        if c == "#" and w["start"] is None:
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c in ";&|()<>":
            if (c in "<>" and w["start"] is not None and not w["parts"] and w["lit"]
                    and "".join(w["lit"]).isdigit()):
                w["lit"], w["start"] = [], None  # a redirection's descriptor (2>/dev/null)
            end(i)
            op = next((o for o in _GHOST_SH_OPS if s.startswith(o, i)), c)
            toks.append(("op", op))
            i += len(op)
            if op in ("<<", "<<-"):
                w["doc"] = op == "<<-"
            continue
        if w["start"] is None:
            w["start"] = i
        if c == "\\":
            if i + 1 < n and s[i + 1] != "\n":
                w["lit"].append(s[i + 1])
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                return None
            w["lit"].append(s[i + 1:j])
            i = j + 1
        elif c == '"':
            i += 1
            while i < n and s[i] != '"':
                ch = s[i]
                if ch == "\\" and i + 1 < n and s[i + 1] in "$`\"\\\n":
                    if s[i + 1] != "\n":
                        w["lit"].append(s[i + 1])
                    i += 2
                elif ch == "$":
                    e = _ghost_sh_dollar(s, i)
                    if e is None:
                        return None
                    if e[0][0] == "lit":
                        w["lit"].append(e[0][1])
                    else:
                        put(e[0])
                    i = e[1]
                elif ch == "`":
                    j = _ghost_sh_skip(s, i + 1, "`")
                    if j < 0:
                        return None
                    put(("unk", s[i:j]))
                    i = j
                else:
                    w["lit"].append(ch)
                    i += 1
            if i >= n:
                return None
            i += 1
        elif c == "$":
            e = _ghost_sh_dollar(s, i)
            if e is None:
                return None
            if e[0][0] == "lit":
                w["lit"].append(e[0][1])
            else:
                put(e[0])
            i = e[1]
        elif c == "`":
            j = _ghost_sh_skip(s, i + 1, "`")
            if j < 0:
                return None
            put(("unk", s[i:j]))
            i = j
        else:
            if c in "*?" or (c == "]" and w["lb"]):
                w["glob"] = True
            elif c == "[":
                w["lb"] = True
            w["lit"].append(c)
            i += 1
    end(n)
    return toks, subs
def _ghost_sh_pwd(t, env):
    # "$(pwd)", `pwd`: where the shell is, as cd keeps PWD; None if not known
    w = (t[2:-1] if t[:2] == "$(" and t[:3] != "$((" else (t[1:-1] if t[:1] == "`" else "")).split()
    if env is None or not w or w[0] != "pwd" or any(a not in ("-L", "-P") for a in w[1:]):
        return None
    v = env.get("PWD")
    if not isinstance(v, str) or not _gp.isabs(v):
        return None
    return _gp.realpath(v) if "-P" in w[1:] else v
def _ghost_sh_value(parts, env, sv):
    # a word's value with the shell's environment env and its own variables sv; None if it is not
    # known (an expansion not done here, or a variable whose value is not known)
    out = []
    for k, t in parts:
        if k == "lit":
            out.append(t)
        elif k == "var" and env is not None:
            v = sv[t] if t in sv else env.get(t, "")
            if v is None or isinstance(v, tuple):
                return None  # (a loop's variable: one of several values)
            out.append(v)
        elif k == "unk" and _ghost_sh_pwd(t, env) is not None:
            out.append(_ghost_sh_pwd(t, env))
        else:
            return None
    return "".join(out)
def _ghost_sh_f5a(parts, env, sv, cwd):
    # a word not known only for a variable that read set, or a loop over words the hooks do not
    # take as the shell does (_ghost_sh_plain), or over more values than they keep, may name any
    # file below the directory its known start names: cat "data/$f", "$D/$f", < "$PWD/data/$f"
    if not parts or _ghost_sh_value(parts, env, sv) is not None:
        return
    pre, n = [], 0
    for k, t in parts:
        if k == "lit":
            pre.append(t)
        elif k == "var":
            v = sv[t] if t in sv else (None if env is None else env.get(t, ""))
            if v is None or isinstance(v, tuple):
                break
            pre.append(v)
        elif k == "unk" and _ghost_sh_pwd(t, env) is not None:
            pre.append(_ghost_sh_pwd(t, env))
        else:
            return  # (a substitution: what a command prints is not read here)
        n += 1
    else:
        return
    inexact, size = sv.get(" inexact", ()), 1
    loops = {t for k, t in parts[n:] if k == "var" and isinstance(sv.get(t), tuple)}
    for t in loops:
        size *= max(1, len(sv[t]))
    if not (any(k == "var" and sv.get(t, "") is None for k, t in parts[n:]) or size > 256
            or any(None in sv[t] or t in inexact for t in loops)):
        return  # (each value is known and taken: _ghost_sh_each)
    lit = "".join(pre)
    if _gos.sep in lit:
        _ghost_ext_reads([lit[:lit.rindex(_gos.sep) + 1]], cwd)
def _ghost_sh_assignment(parts, env, sv):
    # (name, value) if a word is an assignment NAME=value (value None if it is not known)
    if parts and parts[0][0] == "lit" and "=" in parts[0][1]:
        name, first = parts[0][1].split("=", 1)
        if _ghost_sh_name(name):
            return name, _ghost_sh_value([("lit", first)] + list(parts[1:]), env, sv)
    return None
def _ghost_sh_blind(env):
    # whether a Python given the environment env runs without the hooks; also when env, or what it
    # holds of PYTHONPATH, GHOST_ROOT and GHOST_HIT_LOG, is not known (None)
    if env is None or any(k in env and env[k] is None for k in ("PYTHONPATH", "GHOST_ROOT", "GHOST_HIT_LOG")):
        return True
    return _ghost_env_blind(env)
def _ghost_sh_unknown(words, env):
    # a program this does not know runs: it may be a Python, which runs blind if env does not load
    # the hooks (or is not known); and it may copy or move what the reconstruction has in part
    if _ghost_sh_blind(env):
        _ghost_note("child", " ".join(words[:4])[:200])
    _ghost_sh_lost()
import _thread as _gsh_thread
_ghost_sh_ran = {}  # a thread's shell lines being read, inner last: whether a program ran in one yet
# A line is read before any of it runs: what a command in it finds is what the commands before it
# leave, which is not what is here now where they moved, copied or linked something (mv, cp, ln,
# git mv: what was at the old name is at the new one), made it (mkdir, touch) or removed it (rm,
# rmdir). Those changes are noted as the line is read, in order, for its outermost line and what
# runs in it ("to": where, what was there; "mv": the same, and the old name is gone; "made":
# where, whether a directory; "gone": where), and a command that may change the tree in ways not
# followed here (a program not known, a Python, a script, make, tar, unzip, rsync, git checkout)
# as "lost": what a command after it finds missing it may find there (_ghost_sh_then). A change
# by a command that may not run (in a branch, a loop, a function, a pipe or a subshell that may
# not run, after ||, or after && once its chain ends) leaves a name as the line found it, as it
# does there, or holds there what it put (_ghost_sh_maybe)
_ghost_sh_evs = {}
_ghost_sh_unsure = {}  # (a thread's commands being read that may not run)
def _ghost_sh_maybe(e):
    # what is known after a change e that may not have been made: a name made or removed is as the
    # line found it (made or removed there too, or not), and what is at a name something was moved,
    # copied or linked to is not known ("lost" there)
    return [e] if e[0] == "lost" else ([("lost", e[1])] if e[0] in ("to", "mv") else [])
def _ghost_sh_note(*e):
    me = _gsh_thread.get_ident()
    evs = _ghost_sh_evs.get(me)
    if evs is not None:
        evs.extend(_ghost_sh_maybe(e) if _ghost_sh_unsure.get(me) else [e])
def _ghost_sh_lost():
    # a program that may change the tree in ways not followed here: it may copy or move what the
    # reconstruction holds in part, and the commands after it in the line may find anything
    _ghost_absent_taint()
    _ghost_sh_note("lost")
def _ghost_sh_then(p):
    # where p (an absolute normalized path) that a command of the line names was before the line ran,
    # past the changes the commands before it in the line make: (that path, None), or (p, "made")
    # (a command before it made it: it is there), (p, "gone") (one removed it, or moved it away:
    # missing in the real repository too), (that path, "lost") (one may have changed the tree, or
    # what is at or above that path, in ways not followed here)
    for e in reversed(_ghost_sh_evs.get(_gsh_thread.get_ident()) or ()):
        if e[0] == "lost":
            if len(e) == 1 or p == e[1] or p.startswith(e[1] + _gos.sep):
                return p, "lost"
            continue
        a = e[1]
        if p == a or p.startswith(a + _gos.sep):
            if e[0] in ("to", "mv"):
                p = e[2] + p[len(a):]
            elif e[0] == "gone" or p == a:
                return p, e[0]
        elif e[0] == "mv" and (p == e[2] or p.startswith(e[2] + _gos.sep)):
            return p, "gone"
        elif e[0] == "made" and a.startswith(p + _gos.sep):
            return p, "made"  # (a directory above one made: mkdir -p)
    return p, None
def _ghost_sh_mark():
    # a program runs in the line: what git finds after it is not known now (_ghost_git_norepo)
    r = _ghost_sh_ran.get(_gsh_thread.get_ident())
    if r:
        r[-1] = True
def _ghost_sh_line(cmd, env, cwd, depth, sv0=None):
    # what a shell runs of cmd, started with the environment env (a dict of text; None if not
    # known) in the directory cwd (None if not known)
    me = _gsh_thread.get_ident()
    r = _ghost_sh_ran.setdefault(me, [])
    if not r:
        _ghost_sh_evs[me], _ghost_sh_unsure[me] = [], 0
    r.append(False)
    try:
        _ghost_sh_line1(cmd, env, cwd, depth, sv0)
    finally:
        ran = r.pop()
        if ran and r:
            r[-1] = True
        elif not r:
            _ghost_sh_ran.pop(me, None)
        if not r:
            _ghost_sh_evs.pop(me, None)
            _ghost_sh_unsure.pop(me, None)
_GHOST_SH_OPENS = frozenset(("if", "while", "until", "for", "select", "{"))
_GHOST_SH_CLOSES = frozenset(("fi", "done", "}"))
def _ghost_sh_line1(cmd, env, cwd, depth, sv0):
    lexed = _ghost_sh_lex(cmd)
    if lexed is None:
        return
    toks, subs = lexed
    if env is not None and env.get("PWD") != cwd:
        env = dict(env)
        env["PWD"] = cwd  # (a shell sets it to where it starts: not known where that is not)
    subs_at = {}
    for k, sub in subs:
        subs_at.setdefault(k, []).append(sub)
    # The simple commands, each with the separator before and after it, and whether it is in a
    # branch, a loop, a function's body or a case's: one that may not run there (a cd that may
    # not take place). A case's patterns are not commands, and the ")" that ends one does not end
    # a subshell
    cmds, cur, target, ins, idx, before, ctl, modes = [], [], None, [], [], None, 0, []
    head = True  # (the words so far are keywords: a command starts at the next)
    test = False  # (in [[ ]]: && || ( ) < > are its words)
    for k, t in enumerate(toks):
        top = modes[-1] if modes else None
        if top == "pat":  # a case's patterns, up to the ")" that ends one
            if t[0] == "op" and t[1] == ")":
                modes[-1], before = "body", None
            elif t[0] == "word" and _ghost_sh_lit(t) == "esac":
                modes.pop()
            continue
        if test and t[0] == "op" and t[1] in ("&&", "||", "(", ")", "<", ">"):
            t = ("word", [("lit", t[1])], t[1], False)
        if t[0] == "op":
            test = False
            if t[1] in _GHOST_SH_SEPS:
                if cur or ins or idx:
                    cmds.append((cur, ins, idx, before, t[1], ctl > 0 or "body" in modes))
                cur, target, ins, idx, before, head = [], None, [], [], t[1], True
                if top == "body" and t[1] in (";;", ";&"):
                    modes[-1] = "pat"
                elif t[1] == "(":
                    modes.append("(")
                    cmds.append((None, "(", None, None, None, False))  # (a subshell: what it changes it keeps)
                    before = None
                elif t[1] == ")":
                    if "(" in modes:
                        while modes.pop() != "(":
                            pass
                    cmds.append((None, ")", None, None, None, False))
            else:
                target = ">>" if target == "&>" and t[1] == ">" else t[1]  # a redirection: the next word is its file
        elif target is not None:
            if target in ("<", "<>"):
                ins.append((t, target == "<"))  # a file given on standard input (< opens it to read)
            if target in (">", ">>", ">|", "&>", "<>") or (target == ">&" and not (
                    (_ghost_sh_lit(t) or "x").isdigit() or _ghost_sh_lit(t) == "-")):
                ins.append((t, ">>" if target == "<>" else target))  # (one written: made anew, or kept and added to)
            target = None
            idx.append(k)
        else:
            w = _ghost_sh_lit(t)
            test = (test or (head and w == "[[")) and w != "]]"
            if head:  # (where a command starts)
                head = w in _GHOST_SH_KEYWORDS
                if w == "esac" and top == "body":
                    modes.pop()
                    continue
                if w in _GHOST_SH_OPENS:
                    ctl += 1
                elif w in _GHOST_SH_CLOSES:
                    ctl = max(0, ctl - 1)
                elif w == "case":
                    modes.append("case")
            cur.append(t)
            idx.append(k)
            if w == "in" and top == "case" and len(cur) >= 3:
                cmds.append((cur, ins, idx, before, None, ctl > 0 or "body" in modes))  # (case WORD in)
                cur, target, ins, idx, before, head = [], None, [], [], None, True
                modes[-1] = "pat"
    if cur or ins or idx:
        cmds.append((cur, ins, idx, before, None, ctl > 0 or "body" in modes))
    sv = dict(sv0) if sv0 else {}  # the shell's own variables (not exported)
    stack = []
    alts = []  # where the line may also be: before a cd that may not have taken place
    # (chain: where in the line's notes the changes begin of the commands of an && chain that run
    # only if one before them did; last: the separator after the last command)
    me = _gsh_thread.get_ident()
    evs, chain, last = _ghost_sh_evs.get(me), None, None
    for words, ins, idx, before, after, inner in cmds:
        if chain is not None and before != "&&":
            evs[chain:] = [x for e in evs[chain:] for x in _ghost_sh_maybe(e)]  # (past the chain)
            chain = None
        if words is None:
            if ins == "(":  # (a subshell after && or ||, or in a pipe, may not run)
                stack.append((env, cwd, dict(sv), list(alts), last in ("&&", "||", "|", "|&")))
            elif stack:
                env, cwd, sv, alts = stack.pop()[:4]
            continue
        last = after
        if before == "&&" and chain is None and evs is not None:
            chain = len(evs)
        unsure = (inner or before in ("||", "|", "|&") or after in ("||", "&", "|", "|&")
                  or any(x[4] for x in stack))
        _ghost_sh_unsure[me] = _ghost_sh_unsure.get(me, 0) + unsure
        for k in idx:  # (a command substitution's commands run first, where its command runs)
            for sub in subs_at.get(k, ()):
                if depth >= 4:
                    _ghost_sh_unknown([sub], env)
                    continue
                _ghost_sh_line(sub, env, cwd, depth + 1, sv)
                _ghost_sh_unsure[me] += 1  # (where it runs is one of them)
                for e, c in alts:
                    if c != cwd:
                        _ghost_sh_line(sub, e, c, depth + 1, sv)
                _ghost_sh_unsure[me] -= 1
        for t, read in ins:  # what reads it (sh, read, a filter) reads it as it is here
            if read not in (True, False):  # (a file written: there for the commands after it)
                for v in _ghost_sh_each(t[1], env, sv):
                    p = None if not v or "\0" in v else (v if _gp.isabs(v) else cwd and _gp.join(cwd, v))
                    if p:
                        _ghost_sh_use(_gp.normpath(p), "made" if read == ">>" else "put")
                        _ghost_sh_note("made", _gp.normpath(p), False)
                continue
            for v in _ghost_sh_each(t[1], env, sv):
                if v:
                    _ghost_ext_reads([v], cwd, False)
                    if read:
                        _ghost_ext_missing([v], cwd)
            _ghost_sh_f5a(t[1], env, sv, cwd)
        if words:
            env1, cwd1 = _ghost_sh_simple(words, env, sv, cwd, depth)
            if cwd1 != cwd and cwd is not None and len(alts) < 4 and all(c != cwd for e, c in alts) and (
                    inner or before in ("||", "|", "|&", "&&") or after in ("&", "|", "|&")
                    or (cwd1 is not None and not _gp.isdir(cwd1))):
                alts.append((env, cwd))  # (one in a branch, after || or &&, in a pipe, or into what is not here)
            env, cwd = env1, cwd1
        _ghost_sh_unsure[me] -= unsure
    if chain is not None:
        evs[chain:] = [x for e in evs[chain:] for x in _ghost_sh_maybe(e)]
def _ghost_sh_fresh(parts, sv):
    # whether a word names a directory made anew for the run, or one below it: "$(mktemp -d)", or a
    # variable the line set to one. Nothing of the repository is there
    parts = [x for x in parts if x != ("lit", "")]
    if not parts or any(k != "lit" or ".." in t for k, t in parts[1:]):
        return False
    k, t = parts[0]
    if k == "var":
        return t in sv.get(" fresh", ())
    if k != "unk":
        return False
    w = (t[2:-1] if t[:2] == "$(" else (t[1:-1] if t[:1] == "`" else "")).split()
    if not w or w[0] != "mktemp":
        return False
    for a in w[1:]:
        if a == "--":
            break
        if a in ("-d", "--directory") or (a[:1] == "-" and a[:2] != "--" and "d" in a[1:].split("p")[0]):
            return True
    return False
def _ghost_sh_fresh_text(w):
    # the same, for a word's text
    try:
        lx = _ghost_sh_lex(w)
        return bool(lx) and len(lx[0]) == 1 and lx[0][0][0] == "word" and _ghost_sh_fresh(lx[0][0][1], {})
    except Exception:
        return False
def _ghost_sh_prog(argv):
    # the program a command's words run, past env and the programs that run a command after their
    # options (nice rm): its name; None if it is not known
    i = 0
    while i < len(argv):
        b = _gp.basename(argv[i] or "")
        if not b:
            return None
        if b == "env":
            i += 1
            while i < len(argv) and argv[i] is not None and (argv[i][:1] == "-" or "=" in argv[i][1:]):
                if argv[i].startswith(("-S", "--split-string")):
                    return None
                i += 2 if argv[i] in ("-u", "--unset", "-C", "--chdir") else 1
            continue
        if b in _GHOST_SH_WRAPPERS:
            opts, npos = _GHOST_SH_WRAPPERS[b]
            i += 1
            while i < len(argv) and argv[i] is not None and argv[i][:1] == "-" and argv[i] != "-":
                if argv[i] == "--":
                    i += 1
                    break
                i += 2 if argv[i] in opts else 1
            i += npos
            continue
        return b
    return None
def _ghost_sh_lit(word):
    return "".join(t for _, t in word[1]) if all(k == "lit" for k, _ in word[1]) else None
def _ghost_sh_plain(word):
    # a word the shell takes as it is written: literal text, with no expansion (the hooks neither
    # split a variable's value nor expand a brace), no tilde and no pattern
    return (all(k == "lit" for k, _ in word[1]) and not (len(word) > 3 and word[3])
            and not any(c in word[2] for c in "{}~*?["))
def _ghost_sh_simple(words, env, sv, cwd, depth):
    # one simple command of a shell: the shell's environment and directory after it
    i = 0
    while i < len(words) and _ghost_sh_lit(words[i]) in _GHOST_SH_KEYWORDS:
        i += 1
    if i < len(words) and _ghost_sh_lit(words[i]) in _GHOST_SH_HEADERS:
        if _ghost_sh_lit(words[i]) in ("for", "select") and i + 1 < len(words):
            # the loop's variable takes each of its words in turn: a word that uses it stands for one
            # word for each (_ghost_sh_each); without "in", the shell's arguments (not known)
            n = _ghost_sh_lit(words[i + 1])
            if n and _ghost_sh_name(n):
                rest = words[i + 2:]
                g = set(sv.get(" inexact", ()))
                g.discard(n)
                if rest and _ghost_sh_lit(rest[0]) == "in":
                    vals = _ghost_sh_words(rest[1:], env, sv, cwd, prog=False)[0]
                    sv[n] = tuple(vals[:256])
                    if len(vals) > 256 or not all(_ghost_sh_plain(x) for x in rest[1:]):
                        g.add(n)  # (values the shell may split or expand into others, or that it
                        # takes as a pattern's names, which the hooks hold as full paths)
                else:
                    sv[n] = None
                sv[" inexact"] = frozenset(g)
        return env, cwd
    assigned, fresh = [], set(sv.get(" fresh", ()))
    while i < len(words):
        a = _ghost_sh_assignment(words[i][1], env, sv)
        if a is None:
            break
        assigned.append(a)
        if _ghost_sh_fresh([("lit", words[i][1][0][1].split("=", 1)[1])] + list(words[i][1][1:]), sv):
            fresh.add(a[0])
        else:
            fresh.discard(a[0])
        i += 1
    if i == len(words):  # assignments alone: an exported variable stays exported
        for name, v in assigned:
            if env is not None and name in env:
                env = dict(env)
                env[name] = v
            else:
                sv[name] = v
        sv[" fresh"] = frozenset(fresh)  # (the names set to a directory made anew)
        return env, cwd
    cenv = env
    if assigned and env is not None:
        cenv = dict(env)
        cenv.update(assigned)
    argv = [_ghost_sh_value(x[1], env, sv) for x in words[i:]]
    raw = [x[2] for x in words[i:]]
    name = argv[0]
    if name in _GHOST_SH_SETS:
        env = None if env is None else dict(env)
        export = name == "export" or any(a and a[:1] == "-" and "x" in a for a in argv[1:])
        for x, v in zip(words[i + 1:], argv[1:]):
            a = _ghost_sh_assignment(x[1], env, sv)
            if a is not None:
                f = set(sv.get(" fresh", ()))
                if _ghost_sh_fresh([("lit", x[1][0][1].split("=", 1)[1])] + list(x[1][1:]), sv):
                    f.add(a[0])
                else:
                    f.discard(a[0])
                sv[" fresh"] = frozenset(f)
                if env is not None and (export or a[0] in env):
                    env[a[0]] = a[1]
                    sv.pop(a[0], None)
                else:
                    sv[a[0]] = a[1]
            elif v is None:
                env = None
            elif export and _ghost_sh_name(v) and v in sv and env is not None:
                env[v] = sv.pop(v)
        return env, cwd
    if name == "unset":
        env = None if env is None else dict(env)
        for v in argv[1:]:
            if v is None:
                return None, cwd
            if not v.startswith("-"):
                sv.pop(v, None)
                if env is not None:
                    env.pop(v, None)
        return env, cwd
    if name in ("cd", "pushd", "popd"):
        # cd's operand is past its options (-L, -P, -e, -@, --). pushd goes there too and keeps
        # where it was for popd to go back to (" dirs": the directories it left, last first; None
        # if not known), and pushd alone swaps the two; with -n they change only that list, and
        # one of its entries by number (+1, -0) is not followed here
        k = 1
        while (k < len(argv) and argv[k] is not None and argv[k][:1] == "-" and argv[k] != "-"
               and not argv[k][1:].isdigit()):
            k += 1
            if argv[k - 1] == "--":
                break
        t = argv[k] if k < len(argv) else "~"
        back = sv.get(" dirs", ())
        if name != "cd":
            if "-n" in argv[1:k]:
                sv[" dirs"] = None
                return env, cwd
            if t is not None and t[:1] in ("+", "-") and t[1:].isdigit():
                sv[" dirs"], t = None, None
            elif name == "popd" or k == len(argv):
                if back == ():
                    return env, cwd  # (nothing to go back to: it fails)
                sv[" dirs"] = None if back is None else back[:-1] + ((cwd,) if name == "pushd" else ())
                if back is not None:
                    if env is not None:
                        env = dict(env)
                        env["OLDPWD"], env["PWD"] = cwd, back[-1]
                    return env, back[-1]
                t = None
            else:
                sv[" dirs"] = None if back is None else back + (cwd,)
        if t is None and len(words) > i + k and _ghost_sh_fresh(words[i + k][1], sv):
            if cwd is not None:
                sv[" known"] = cwd  # (where it was: a way back that is not known leads there)
            if env is not None:
                env = dict(env)
                env["OLDPWD"], env["PWD"] = cwd, None
            return env, None  # (a directory made anew: the words after it name nothing of the repository)
        if t is not None and env is not None and (t == "~" or t[:2] == "~/") and env.get("HOME"):
            t = env["HOME"] + t[1:]
        elif t is not None and (t == "-" or t == "~-" or t[:3] == "~-/") and env is not None and env.get("OLDPWD"):
            t = env["OLDPWD"] + t[2:]  # (bash's ~- too)
        if (t is None or t[:1] in ("-", "~", "")
                or (cwd is None and not _gp.isabs(t) and _gos.pardir in t.split(_gos.sep))):
            # one not known ("$(pwd)", ~, -): the words after it are taken where it was. From a
            # directory made anew (or above it: ..), where the line was before it: "$orig", cd -
            # with the environment not known
            if cwd is None and sv.get(" known"):
                cwd = sv[" known"]
                if env is not None:
                    env = dict(env)
                    env["OLDPWD"], env["PWD"] = None, cwd
            elif env is not None:
                env = dict(env)
                env["OLDPWD"] = cwd  # (cd - comes back here, where the words were taken)
            return env, cwd
        if cwd is None and not _gp.isabs(t):
            return env, None  # (below a directory made anew)
        d = _gp.normpath(_gp.join(cwd or _gos.sep, t))
        _ghost_sh_use(d, "self")  # (it fails here where d is missing, and may not there)
        if env is not None:
            env = dict(env)
            env["OLDPWD"], env["PWD"] = cwd, d
        return env, d
    if name in ("eval", ".", "source"):
        if name != "eval" and len(argv) > 1:
            _ghost_ext_reads(argv[1:2], cwd, False)  # the script the shell runs itself
            _ghost_ext_missing(argv[1:2], cwd)
        _ghost_sh_unknown(raw, cenv)
        _ghost_sh_mark()
        return None, cwd  # what it ran may have changed the environment
    prog0 = _ghost_sh_prog(argv)
    argv, raw = _ghost_sh_words(words[i:], env, sv, cwd, prog0 not in ("rm", "rmdir", "unlink"))
    if not (prog0 in _GHOST_NAME_ONLY or prog0 in _GHOST_SH_QUIET or (prog0 and _ghost_is_python(prog0))):
        # (a Python logs what it reads itself, or runs blind and says so)
        for x in words[i + 1:]:
            _ghost_sh_f5a(x[1], env, sv, cwd)
    if name == "read":
        for a in argv[1:]:
            if a is not None and _ghost_sh_name(a):
                sv[a] = None  # (what it reads)
        return env, cwd
    if name in _GHOST_SH_QUIET:
        _ghost_ext_missing(_ghost_ext_probes(name, argv[1:]), cwd)  # ([ -f x ]: what it probes)
        return env, cwd
    if argv and argv[0] is None:
        vals0 = _ghost_sh_each(words[i][1], env, sv)
        if len(vals0) > 1 or vals0[0] is not None:
            for v0 in vals0:
                if v0 not in _GHOST_SH_QUIET:
                    _ghost_run_argv([v0] + argv[1:], raw, cenv, cwd, depth)
                    _ghost_sh_mark()
            if len(vals0) >= 256:
                _ghost_sh_unknown(raw, cenv)  # (it may take more values than these)
            return env, cwd
    _ghost_run_argv(argv, raw, cenv, cwd, depth)
    _ghost_sh_mark()
    return env, cwd
def _ghost_sh_words(words, env, sv, cwd, look=True, prog=True):
    # a command's words as the shell gives them (None: one not known), and their text. An unquoted
    # pattern (*, ?, [...]) gives the names it matches: the directories the shell lists for it are
    # checked as a program's listings are (look; not for rm, which only takes names away). A word
    # that uses a loop's variable stands for one word for each of its values, but the program's
    # (prog: the first word)
    argv, raw = [], []
    for n, x in enumerate(words):
        vals = [_ghost_sh_value(x[1], env, sv)] if prog and n == 0 else _ghost_sh_each(x[1], env, sv)
        for v in vals:
            got = _ghost_sh_glob(v, cwd, look) if v is not None and len(x) > 3 and x[3] else [v]
            argv.extend(got)
            raw.extend([x[2]] * len(got))
    return argv, raw
def _ghost_sh_each(parts, env, sv):
    # a word's values: one, or one for each value a loop's variable in it takes (at most 256)
    for k, t in parts:
        if k == "var" and isinstance(sv.get(t), tuple):
            out, s2 = [], dict(sv)
            for c in sv[t]:
                s2[t] = c
                out.extend(_ghost_sh_each(parts, env, s2))
                if len(out) >= 256:
                    break
            return out[:256] or [None]
    return [_ghost_sh_value(parts, env, sv)]
def _ghost_sh_glob(pat, cwd, look=True):
    # the paths a pattern matches (sorted; the pattern itself if none, as the shell gives it); [None]
    # if the directory it is taken from is not known
    try:
        full = pat if _gp.isabs(pat) else (None if cwd is None else _gp.join(cwd, pat))
        if full is None:
            return [None]
        import fnmatch as _gfn
        check = globals().get("_ghost_list_check") if look else None
        paths = [_gos.sep if full.startswith(_gos.sep) else ""]
        comps = [c for c in full.split(_gos.sep) if c]
        for k, comp in enumerate(comps):
            last, out = k == len(comps) - 1, []
            for p in paths:
                if not any(ch in comp for ch in "*?["):
                    q = _gp.join(p, comp) if p else comp
                    if _gp.lexists(q) if last else _gp.isdir(q):
                        out.append(q)
                    continue
                d = p or "."
                if check is not None:
                    check(_gp.realpath(d))
                try:
                    with _gosn.scandir(d) as it:  # (these hooks' own listing: the list hook lets it be)
                        names = [e.name for e in it]
                except OSError:
                    continue
                for nm in names:
                    if (nm[:1] != "." or comp[:1] == ".") and _gfn.fnmatchcase(nm, comp):
                        q = _gp.join(p, nm) if p else nm
                        if last or _gp.isdir(q):
                            out.append(q)
            paths = out
            if not paths:
                break
        return sorted(paths) or [pat]
    except Exception:
        return [pat]
def _ghost_env_args(argv, i, env, cwd=None, raw=None):
    # past env's options and assignments in argv[i:]: (the index of its command, the command's
    # environment, its directory: -C); None where they cannot be followed (-S splits a string into
    # more words). A directory not known ("$(pwd)") leaves the words taken where env started
    env = None if env is None else dict(env)
    while i < len(argv):
        a = argv[i]
        if a is None:
            w = raw[i] if raw is not None and i < len(raw) else ""
            if w.startswith(("--chdir=", "-C")):
                if _ghost_sh_fresh_text(w[8:] if w[:2] == "--" else w[2:]):
                    cwd = None  # (a directory made anew)
                i += 1
                continue
            if w.startswith(("--unset=", "-u")):
                env = None
                i += 1
                continue
            return i, env, cwd
        if a in ("-i", "-", "--ignore-environment"):
            env = {}
        elif a in ("-u", "--unset"):
            i += 1
            u = argv[i] if i < len(argv) else None
            if u is None:
                env = None
            elif env is not None:
                env.pop(u, None)
        elif a.startswith("--unset=") or (a.startswith("-u") and not a.startswith("--")):
            if env is not None:
                env.pop(a[8:] if a.startswith("--") else a[2:], None)
        elif a in ("-C", "--chdir"):
            i += 1
            t = argv[i] if i < len(argv) else None
            if t is not None and cwd is not None:
                cwd = _gp.normpath(_gp.join(cwd, t))
            elif t is None and raw is not None and i < len(raw) and _ghost_sh_fresh_text(raw[i]):
                cwd = None  # (a directory made anew)
        elif a.startswith("--chdir=") or (a.startswith("-C") and not a.startswith("--")):
            t = a[8:] if a.startswith("--") else a[2:]
            cwd = None if cwd is None else _gp.normpath(_gp.join(cwd, t))
        elif a.startswith(("-S", "--split-string")):
            return None
        elif a == "--":
            pass
        elif a.startswith("-"):
            pass
        elif "=" in a[1:]:
            k, v = a.split("=", 1)
            if env is not None:
                env[k] = v
        else:
            break
        i += 1
    return i, env, cwd
def _ghost_sh_dash_c(argv, i):
    # the index of the command string a shell's -c runs, among argv[i + 1:]; -1 if it has none
    j = i + 1
    while j < len(argv):
        a = argv[j]
        if a is None or a in ("-", "--") or a[:1] not in ("-", "+"):
            return -1
        if a in ("-o", "+o", "-O", "+O"):
            j += 2
            continue
        if not a.startswith("--") and "c" in a[1:]:
            return j + 1 if j + 1 < len(argv) else -1
        j += 1
    return -1
def _ghost_sh_script(argv, i):
    # the script a shell (argv[i]) with no -c runs, as a list of the one word that names it; none if
    # it reads its commands from its standard input (-s, no operand), runs a command string (a -c
    # that _ghost_sh_dash_c did not find) or the word is not known. Each o or O among its option
    # letters takes the next word (-euo pipefail), as --rcfile does
    j = i + 1
    while j < len(argv):
        a = argv[j]
        if a is None or a == "-":
            return []
        if a == "--":
            j += 1
            break
        if a[:1] not in ("-", "+"):
            break
        if a in ("--rcfile", "--init-file"):
            j += 2
        elif a[:2] == "--":
            j += 1
        elif "s" in a[1:] or "c" in a[1:]:
            return []
        else:
            j += 1 + a.count("o", 1) + a.count("O", 1)
    return [argv[j]] if j < len(argv) and argv[j] is not None else []
def _ghost_ext_reads(args, cwd, tree=True, up=False):
    # words given a program other than a Python with these hooks, as paths it reads (cat, a shell's
    # script, diff): a file the reconstruction has in part among them is read as it is here, unknown
    # lines too, and nothing else logs it ("datagap"); so is a directory that holds one, if the
    # program reads all below a directory it is given (tree: grep -r, cp -r, tar, one not known),
    # and one above the root or above where a run moved or linked one, if the program is known to
    # read all below (up: grep -r .., tar -C "$tmp" ., not a program this does not know, whose
    # words may be any)
    if not _ghost_data:
        return
    for a in args:
        if not a or len(a) > 4096 or "\0" in a:
            continue  # (no path: the program cannot open it either)
        if a[0] == "-":
            if "=" not in a:
                continue
            a = a.split("=", 1)[1]  # --config=setup.cfg
            if not a:
                continue
        try:
            p = a if _gp.isabs(a) else (_gp.join(cwd, a) if cwd is not None else None)
            if p is not None:
                p, how = _ghost_sh_then(_gp.normpath(p))
                if how == "gone":
                    continue
            real = None if p is None else _gp.realpath(p)
            if real is None:
                continue
            if real in _ghost_data:
                hit = _ghost_data_here(real)
            else:
                hit = tree and _gp.isdir(real) and (real in _ghost_data_rdirs or (up and any(
                    t.startswith(real.rstrip(_gos.sep) + _gos.sep) for t in tuple(_ghost_data_tops))))
        except Exception:
            continue
        if hit:
            r = _ghost_rel(real)
            _ghost_note("datagap", r if r is not None else a)
def _ghost_ext_missing(args, cwd):
    # words that a program other than a Python with these hooks opens as files to read (cat's and
    # diff's operands, a shell's script, what < gives it, make's makefile: _ghost_ext_opened) or
    # probes (test -f, stat: _ghost_ext_probes): one missing here is read or probed where the real
    # repository may hold it, as a Python's open or os.stat of it is (_ghost_missing_read,
    # _ghost_probed), a data gap. Only in a reconstruction
    read = globals().get("_ghost_missing_read")
    if read is None or not _ghost_in_ghost:
        return
    for a in args:
        if not a or a == "-" or len(a) > 4096 or "\0" in a:
            continue
        try:
            p = a if _gp.isabs(a) else (_gp.join(cwd, a) if cwd is not None else None)
            if p is None:
                continue
            p, how = _ghost_sh_then(_gp.normpath(p))  # (as the commands before it in the line leave it)
            if how in ("made", "gone") or _gp.exists(p):
                continue
            r = _ghost_rel(p)
            gap = None if r is None else _ghost_absent(r)
            if how == "lost" and gap and gap[0] == "nofile":
                gap = ("datagap", gap[1])  # (what a command before it may have put there)
            read(p, gap)
        except Exception:
            continue
# The tests of test, [ and [[ that probe the file their operand names (not -t: a descriptor)
_GHOST_TEST_FILES = frozenset(("-a", "-b", "-c", "-d", "-e", "-f", "-g", "-h", "-k", "-p", "-r", "-s", "-u", "-w",
                               "-x", "-G", "-L", "-N", "-O", "-S"))
# ls's long options that take a value (its short ones: -I, -T, -w)
_GHOST_LS_VALUED = ("--block-size", "--format", "--hide", "--ignore", "--indicator-style", "--quoting-style", "--sort",
                    "--tabsize", "--time", "--time-style", "--width")
def _ghost_ext_probes(b, args):
    # the words of the program b (a basename: test, [ and [[ the shell's own too) with the words
    # args that name paths it probes: the operand of a file test (-a only where an expression
    # starts: elsewhere it is "and"), both of -nt, -ot and -ef, stat's operands and ls -d's
    if b == "stat":
        return _ghost_opts(args, "c", ("--format", "--printf", "--cached"))[2]
    if b in ("readlink", "realpath"):  # (a link's target, or what is there: but with -m)
        o, v, ops = _ghost_opts(args, "", ("--relative-to", "--relative-base"))
        return [] if "-m" in o or "--canonicalize-missing" in o else ops
    if b in ("ls", "dir", "vdir"):  # (with -d, what is there: not what a directory holds)
        o, v, ops = _ghost_opts(args, "ITw", _GHOST_LS_VALUED)
        return ops if "-d" in o or "--directory" in o else []
    if b not in ("test", "[", "[["):
        return []
    if b != "test" and args and args[-1] == ("]" if b == "[" else "]]"):
        args = args[:-1]
    out = []
    for j, a in enumerate(args):
        if j + 1 < len(args) and a in _GHOST_TEST_FILES and (
                a != "-a" or j == 0 or args[j - 1] in ("!", "(", "-a", "-o", "&&", "||")):
            out.append(args[j + 1])
        elif 0 < j < len(args) - 1 and a in ("-nt", "-ot", "-ef"):
            out += [args[j - 1], args[j + 1]]
    return out
def _ghost_ext_removes(b, args, cwd):
    # what the program b (a basename) removes by the names its words args give: rm's operands (a
    # directory whole with -r) and unlink's, noted as what this process removes is (_ghost_gone):
    # missing afterwards in the real repository too
    gone = globals().get("_ghost_removing")
    if gone is None or cwd is None or b not in ("rm", "unlink"):
        return
    o, v, ops = _ghost_opts(args)
    deep = b == "rm" and ("-r" in o or "-R" in o or "--recursive" in o)
    for a in ops:
        if not a or len(a) > 4096 or "\0" in a:
            continue
        try:
            p = _gp.normpath(a if _gp.isabs(a) else _gp.join(cwd, a))
            gone((p,), deep and _gp.isdir(p) and not _gp.islink(p))
        except Exception:
            continue
def _ghost_sh_srcdst(b, args):
    # mv's, cp's and ln's words: (their options, the sources, where they go, whether that is a
    # directory they go into: True with -t, several sources or ln's one operand, False with -T,
    # None: as it is then; whether what is at a new name is kept: ln without -f, mv and cp with
    # -n). A last "/" makes no directory of what is not one: mv d/ o/ renames d to o there
    o, v, ops = _ghost_opts(args, "tS", ("--target-directory", "--suffix"))
    keep = ("-f" not in o and "--force" not in o) if b == "ln" else ("-n" in o or "--no-clobber" in o)
    into = (v.get("-t", []) + v.get("--target-directory", []))[-1:]
    if into:
        return o, ops, into[0], True, keep
    if b == "ln" and len(ops) == 1:
        return o, ops, ".", True, keep
    flat = "-T" in o or "--no-target-directory" in o
    return o, ops[:-1], (ops[-1] if ops else None), (False if flat else (True if len(ops) > 2 else None)), keep
def _ghost_sh_there(p, isdir=False):
    # whether p is there (a directory, with isdir) when a command of the line runs, as the commands
    # before it leave it; None if one may have changed the tree in ways not followed here
    q, how = _ghost_sh_then(p)
    if how == "made":
        return not isdir or any(e[0] == "made" and (e[1].startswith(q + _gos.sep) or (e[1] == q and e[2]))
                                for e in _ghost_sh_evs.get(_gsh_thread.get_ident(), ()))
    return None if how == "lost" else how != "gone" and (_gp.isdir(q) if isdir else _gp.lexists(q))
def _ghost_sh_isdir(p):
    # whether p is a directory when a command of the line runs, as the commands before it leave it
    return bool(_ghost_sh_there(p, True))
def _ghost_sh_removes(p, rmdir):
    # whether rm without -r, or unlink (rmdir: rmdir), removes p (an absolute normalized path) when
    # it runs, as the commands before it in the line leave it, in the real repository as here: what
    # is there and not a directory (a link to one is not), or for rmdir a directory that holds
    # nothing. Not what is missing here, which the real repository may hold (a directory rm leaves
    # there, a full one rmdir leaves: a use of it is logged, _ghost_ext_uses), nor a name a trace
    # showed only by name (it may be a directory there)
    q, how = _ghost_sh_then(p)
    if how not in (None, "made") or not (how == "made" or _gp.lexists(q)):
        return False
    if _gp.lexists(q) and _ghost_rel(q) in _ghost_named_rel:
        return False
    full = _gp.isdir(q) and not _gp.islink(q)
    if not rmdir:
        return not (full or (how == "made" and _ghost_sh_isdir(p)))
    if not (full or _ghost_sh_isdir(p)):
        return False
    me = _gsh_thread.get_ident()
    if any(e[0] in ("to", "mv", "made") and e[1].startswith(p + _gos.sep) for e in _ghost_sh_evs.get(me, ())):
        return False  # (a command before it put something in it)
    try:
        names = _gosn.listdir(q) if full else []
    except OSError:
        return False
    return len(names) <= 4096 and all(_ghost_sh_there(_gp.join(p, n)) is False for n in names)
def _ghost_ext_changed(b, args):
    # the names chmod, chown and chgrp change: their operands past the mode or the owner (none
    # with --reference); chmod's mode may look like an option (-x)
    ops, ref, opts, k = [], False, ("cfvR" if b == "chmod" else "cfvRHLPh"), 0
    while k < len(args):
        a = args[k]
        k += 1
        if a == "--":
            ops.extend(args[k:])
            break
        if a is not None and a[:2] == "--":
            ref = ref or a.startswith("--reference")
            k += a in ("--reference", "--from")
        elif not (a is not None and len(a) > 1 and a[0] == "-" and all(c in opts for c in a[1:])):
            ops.append(a)
    return ops if ref else ops[1:]
def _ghost_ext_uses(b, args, cwd):
    # What the program b does with the names its words args give, run in cwd, that comes out as
    # what the real repository holds there decides, as a Python's own uses (_ghost_use): mkdir
    # without -p (the name, and the directory above it), rm without -f, rmdir and unlink (the name),
    # mv's sources and a hard link's (cp reads its own: _ghost_ext_reads), where mv, cp and ln put
    # them (a directory there takes them in; ln without -f, and mv and cp with -n, keep what is
    # there), chmod, chown and chgrp (the names), touch and truncate (made if missing and kept if
    # there; with -c changed only if there), and the files tee writes (added to with -a). Each as
    # the commands before it in the line leave it (_ghost_sh_then). Only in a reconstruction
    if b == "git":  # (git mv: as mv)
        cwd, j, named = _ghost_git_cmd(args, cwd)
        if j >= len(args) or args[j] != "mv":
            return
        b, args = "mv", args[j + 1:]
    if cwd is None:
        return
    spots = []
    if b in ("mkdir", "touch", "truncate"):
        o, v, ops = _ghost_opts(args, {"mkdir": "mZ", "touch": "drt", "truncate": "rs"}[b],
                                ("--mode", "--context", "--date", "--reference", "--time", "--size"))
        if not (b == "mkdir" and ("-p" in o or "--parents" in o)):
            spots = [(x, "self" if "-c" in o or "--no-create" in o else "made") for x in ops]
    elif b in ("rm", "rmdir", "unlink"):
        o, v, ops = _ghost_opts(args)
        if not ("-f" in o or "--force" in o):
            spots = [(x, "self") for x in ops]
        if b == "rmdir" or (b == "rm" and ("-d" in o or "--dir" in o)
                            and not ("-r" in o or "-R" in o or "--recursive" in o)):
            # (a directory there is removed only if it is empty: _ghost_rmdir; with -p, the ones
            # above it in the name too)
            up = b == "rmdir" and ("-p" in o or "--parents" in o)
            for x in ops:
                while x and len(x) <= 4096 and "\0" not in x:
                    _ghost_sh_rmdir(_gp.normpath(_gp.join(cwd, x)))
                    x = _gp.dirname(x.rstrip(_gos.sep)) if up else None
    elif b == "tee":
        o, v, ops = _ghost_opts(args)
        spots = [(x, "made" if "-a" in o or "--append" in o else "put") for x in ops]
    elif b in ("mv", "cp", "ln"):
        o, srcs, dst, into, keep = _ghost_sh_srcdst(b, args)
        if b == "mv" or (b == "ln" and not ("-s" in o or "--symbolic" in o)):
            spots = [(x, "self") for x in srcs]
        if dst is not None:
            d = _gp.join(cwd, dst)
            if into or (into is None and _ghost_sh_isdir(_gp.normpath(d))):
                spots += [(_gp.join(d, _gp.basename(x.rstrip(_gos.sep))), "made" if keep else "put") for x in srcs if x]
            else:
                spots.append((d, "made" if keep or into is None else "put"))
    elif b in ("chmod", "chown", "chgrp"):
        spots = [(x, "self") for x in _ghost_ext_changed(b, args)]
    for x, how in spots:
        if x and len(x) <= 4096 and "\0" not in x:
            _ghost_sh_use(_gp.normpath(_gp.join(cwd, x)), how)
def _ghost_sh_rmdir(p):
    # rmdir of p (an absolute normalized path) by a program of the line, of a directory that is
    # empty as the commands before it leave it (_ghost_sh_removes: one that holds something fails,
    # as there), and here before the line ran (_ghost_rmdir: one that may hold more in the real
    # repository is a gap); not of one the line made where nothing is here
    check = globals().get("_ghost_rmdir")
    if check is None or not _ghost_in_ghost:
        return
    try:
        q, how = _ghost_sh_then(p)
        if how in (None, "made") and _gp.isdir(q) and not _gp.islink(q) and _ghost_sh_removes(p, True):
            check(q)
    except Exception:
        pass
def _ghost_sh_use(p, how):
    # a use of p (an absolute normalized path) by a program of the line, as the commands before it
    # leave the tree: "self" (p must be there), "made" (p is made, or added to: the directory above
    # it must be there, and what comes of it is what the real repository holds at p), "put" (p is
    # made anew: the directory above it must be there). What is logged (_ghost_use_gap)
    use, read = globals().get("_ghost_use_gap"), globals().get("_ghost_missing_read")
    if use is None or read is None or not _ghost_in_ghost:
        return
    try:
        for q, itself in ((_gp.dirname(p), False), (p, True)):
            if (how == "self" and not itself) or (how == "put" and itself):
                continue
            q, there = _ghost_sh_then(q)
            if there == "gone":
                return  # (it fails, or comes out the same, in the real repository too)
            if there == "made" or (_gp.lexists(q) if itself else _gp.exists(q)):
                continue
            if there == "lost":
                r = _ghost_rel(q)
                gap = None if r is None else _ghost_absent(r)
                read(q, ("datagap", gap[1]) if gap and gap[0] == "nofile" else gap)
            else:
                use(q)
            return
    except Exception:
        pass
# What a program does to the tree that the commands after it in the line find (_ghost_sh_then):
# those that may change it in ways not followed here, and git's commands that change the tree
_GHOST_SH_MAKES = frozenset(("rsync", "scp", "tar", "gtar", "bsdtar", "unzip", "7z", "7za", "7zr", "cpio", "patch",
                             "install", "dd", "split", "csplit", "zip", "make", "gmake"))
_GHOST_GIT_MAKES = frozenset(("checkout", "switch", "restore", "reset", "merge", "rebase", "cherry-pick", "revert",
                              "pull", "stash", "clean", "rm", "apply", "am", "clone", "init", "worktree", "submodule",
                              "archive", "bisect", "read-tree", "checkout-index", "format-patch", "sparse-checkout"))
def _ghost_sh_changes(b, args, cwd):
    # what the program b (a basename: not a Python) changes in the tree by the names its words args
    # give, run in cwd, for the commands after it in the line; whether that is followed here
    me = _gsh_thread.get_ident()
    if b == "git":
        d, j, named = _ghost_git_cmd(args, cwd)
        sub = args[j] if j < len(args) else None
        if sub != "mv":
            if sub in _GHOST_GIT_MAKES:
                _ghost_sh_note("lost")
            return sub in _GHOST_GIT_MAKES
        b, args, cwd = "mv", args[j + 1:], d
    if b in _GHOST_SH_MAKES:
        _ghost_sh_note("lost")
        return True
    if b not in ("mv", "cp", "ln", "mkdir", "touch", "truncate", "tee", "rm", "rmdir", "unlink"):
        return False
    if me not in _ghost_sh_evs:
        return True
    def at(x):
        return None if x is None or (cwd is None and not _gp.isabs(x)) else _gp.normpath(_gp.join(cwd or _gos.sep, x))
    if b in ("mv", "cp", "ln"):
        o, srcs, dst, into, keep = _ghost_sh_srcdst(b, args)
        d = at(dst)
        if d is None or not srcs or any(at(x) is None for x in srcs):
            _ghost_sh_note("lost")
            return True
        if into is None:
            into = _ghost_sh_isdir(d)
        sym = b == "ln" and ("-s" in o or "--symbolic" in o)
        rel = not ("-r" in o or "--relative" in o)
        for x in srcs:
            new = _gp.normpath(_gp.join(d, _gp.basename(x.rstrip(_gos.sep)) or x)) if into else d
            old = at(x)
            t = _ghost_sh_there(new) if keep else False
            ok = (_ghost_sh_there(_gp.dirname(new), True), sym or _ghost_sh_there(old), None if t is None else not t)
            if not into and dst.endswith("/"):
                # (a name that ends in "/" and is no directory takes only a directory, where nothing
                # is: mv d o/ and cp -r d o/ make o; ln, and a file, fail)
                t = _ghost_sh_there(new)
                ok += (b != "ln" and _ghost_sh_there(old, True) and (None if t is None else not t),)
            if False in ok:
                continue  # (it fails here, or keeps what is there: so it does there, or a gap is logged)
            if None in ok:
                _ghost_sh_note("lost", new)  # (whether it does is not known)
                continue
            if sym and rel and not _gp.isabs(x):
                old = _gp.normpath(_gp.join(_gp.dirname(new), x))  # (a link's target: from where the link is)
            _ghost_sh_note("mv" if b == "mv" else "to", new, old)
        return True
    o, v, ops = _ghost_opts(args, {"mkdir": "mZ", "touch": "drt", "truncate": "rs"}.get(b, ""),
                            ("--mode", "--context", "--date", "--reference", "--time", "--size"))
    if b in ("touch", "truncate") and ("-c" in o or "--no-create" in o):
        return True  # (it makes nothing)
    deep = "-r" in o or "-R" in o or "--recursive" in o
    for x in ops:
        p = at(x)
        if p is None:
            _ghost_sh_note("lost")
        elif b in ("mkdir", "touch", "truncate", "tee"):
            _ghost_sh_note("made", p, b == "mkdir")
        elif deep or _ghost_sh_removes(p, b == "rmdir"):
            _ghost_sh_note("gone", p)  # (rm of a directory, without -r, leaves it there)
    return True
def _ghost_ext_lists(dirs, deep, cwd, sized=False):
    # the directories a program lists (ls, find, du, cp -r), and all below them if deep: checked as
    # this process's own listings are (the list hook), with the sizes of the files in them (sized:
    # ls -l); a directory above the repository's root, listed all below, is listed at the root. One
    # record at most
    check = globals().get("_ghost_list_check")
    if check is None or not _ghost_root:
        return
    top = _gp.realpath(_ghost_root)
    nb = globals().get("_ghost_named_base", ())
    for a in dirs:
        if not a or len(a) > 4096 or "\0" in a:
            continue
        try:
            p = a if _gp.isabs(a) else (None if cwd is None else _gp.join(cwd, a))
            if p is None:
                continue
            p, how = _ghost_sh_then(_gp.normpath(p))  # (as the commands before it in the line leave it)
            if how == "gone" or (how == "made" and not _gp.lexists(p)):
                continue
            if how == "lost" and not _gp.lexists(p):
                _ghost_ext_missing([p], None)  # (what a command before it may have put there)
                return
            if _gp.basename(p) not in nb:
                try:
                    if _gosn.lstat(p).st_mode & 0o170000 == 0o100000:
                        continue  # (a file, not one a trace showed only by name: it lists nothing)
                except OSError:
                    pass
            rp = _gp.realpath(p)
            if rp != top and top.startswith(rp.rstrip(_gos.sep) + _gos.sep):
                if not deep:
                    continue  # (it names the root, not what is in it)
                rp = top
            elif not (rp == top or rp.startswith(top + _gos.sep)):
                continue
            if sized and _ghost_ext_sized(rp, deep):
                return
            stack = [rp]
            while stack:
                d = stack.pop()
                if check(d):
                    return
                if deep and _gp.isdir(d):
                    with _gosn.scandir(d) as it:  # (these hooks' own listing: the list hook lets it be)
                        for e in it:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
        except Exception:
            continue
def _ghost_ext_sized(d, deep):
    # a file the reconstruction has in part in the directory d (or below it, deep), whose size a
    # listing shows
    pre = d.rstrip(_gos.sep) + _gos.sep
    for x in tuple(_ghost_data):
        if x.startswith(pre) and (deep or _gp.dirname(x) == d) and _ghost_data_here(x):
            r = _ghost_rel(x)
            _ghost_note("datagap", r if r is not None else x)
            return True
    return False
# What a program other than a Python with these hooks does with its words, as far as the
# reconstruction goes (_ghost_ext_words): the files it reads, those it reads all below (a directory
# that holds a file known in part), the directories it lists, and whether it may copy or move
# what the reconstruction holds in part to names not seen here (_ghost_absent_taint).
# Programs that use their words as names only (remove, make or touch them): what a file holds does
# not change what they do; but --reference (chmod, touch -r) takes what another holds of it
_GHOST_NAME_ONLY = frozenset(("rm", "rmdir", "unlink", "mkdir", "touch", "chmod", "chown", "chgrp", "basename",
                              "dirname", "realpath", "readlink", "mktemp", "which", "whereis", "truncate"))
# Programs that read the files their words name, but not what is below a directory word (cat data,
# wc -l data: an error, here as there); their other words (cut -d /, sort -t ., a pattern) name no
# file, or none known in part. None of them copies to names it makes up, but those that may also
# run others or write where what they read tells them (_GHOST_COPY_SOME)
_GHOST_FILES_ONLY = frozenset((
    "cat", "tac", "head", "tail", "cut", "tr", "sort", "uniq", "wc", "nl", "fold", "fmt", "paste", "join",
    "comm", "column", "rev", "shuf", "split", "csplit", "expand", "unexpand", "od", "xxd", "hexdump",
    "strings", "file", "stat", "md5sum", "sha1sum", "sha224sum", "sha256sum", "sha384sum", "sha512sum",
    "b2sum", "cksum", "sum", "base32", "base64", "basenc", "iconv", "dos2unix", "unix2dos", "cmp",
    "unzip", "patch", "jq", "yq", "xmllint", "uname", "sleep", "date", "id", "whoami", "hostname", "nproc",
    "getconf", "locale", "lscpu", "lsb_release", "arch", "free", "uptime", "ldconfig", "ldd", "fc-list",
    "fc-match", "gcc", "cc", "g++", "c++", "clang", "clang++", "ld", "ld.bfd", "ld.gold", "objdump", "nm",
    "readelf", "as", "ar", "strip", "pkg-config", "tee", "seq", "expr", "yes", "printenv", "tput", "stty",
    "tty", "df", "ps", "pgrep", "pkill", "logger", "getent", "sync", "awk", "gawk", "mawk", "nawk", "sed",
    "make", "gmake"))
_GHOST_COPY_SOME = frozenset(("awk", "gawk", "mawk", "nawk", "sed", "make", "gmake"))
# Of the programs that read the files their words name, the ones that open each file an operand
# names to read it (cat LICENSE, head -n 5 README, cmp a b): the letters and the names of their
# options that take a value, and how many of their operands are such files (None: all; uniq's
# second is its output, cmp's third a count). The other words of a program may be anything (a
# pattern, a count, a set, an output): one missing here is not taken for a file it reads
# (_ghost_ext_opened)
_GHOST_OPENS = {
    "cat": ("", (), None), "tac": ("s", ("--separator",), None), "rev": ("", (), None),
    "nl": ("bdfhilnsvw", ("--body-numbering", "--section-delimiter", "--footer-numbering", "--header-numbering",
                          "--line-increment", "--join-blank-lines", "--number-format", "--number-separator",
                          "--starting-line-number", "--number-width"), None),
    "head": ("cn", ("--bytes", "--lines"), None),
    "tail": ("cns", ("--bytes", "--lines", "--pid", "--sleep-interval", "--max-unchanged-stats"), None),
    "wc": ("", (), None), "sum": ("", (), None), "cksum": ("al", ("--algorithm", "--length"), None),
    "md5sum": ("", (), None), "sha1sum": ("", (), None), "sha224sum": ("", (), None), "sha256sum": ("", (), None),
    "sha384sum": ("", (), None), "sha512sum": ("", (), None), "b2sum": ("l", ("--length",), None),
    "base32": ("w", ("--wrap",), None), "base64": ("w", ("--wrap",), None), "basenc": ("w", ("--wrap",), None),
    "od": ("AjNSt", ("--address-radix", "--skip-bytes", "--read-bytes", "--format", "--endian"), None),
    "hexdump": ("efns", (), None),
    "strings": ("enstT", ("--encoding", "--bytes", "--output-separator", "--radix", "--target"), None),
    "file": ("efFmP", ("--exclude", "--files-from", "--separator", "--magic-file", "--parameter"), None),
    "cmp": ("in", ("--ignore-initial", "--bytes"), 2),
    "sort": ("kotST", ("--key", "--output", "--field-separator", "--buffer-size", "--temporary-directory",
                       "--files0-from", "--batch-size", "--compress-program", "--parallel", "--random-source",
                       "--sort"), None),
    "uniq": ("fsw", ("--skip-fields", "--skip-chars", "--check-chars"), 1),
    "cut": ("bcdf", ("--bytes", "--characters", "--delimiter", "--fields", "--output-delimiter"), None),
    "paste": ("d", ("--delimiters",), None), "join": ("12aejotv", (), 2), "comm": ("", ("--output-delimiter",), 2),
    "fold": ("w", ("--width",), None), "fmt": ("gpw", ("--goal", "--prefix", "--width"), None),
    "expand": ("t", ("--tabs",), None), "unexpand": ("t", ("--tabs",), None),
    "iconv": ("fto", ("--from-code", "--to-code", "--output"), None),
    "split": ("abClnt", ("--suffix-length", "--bytes", "--line-bytes", "--lines", "--number", "--separator",
                         "--additional-suffix", "--filter"), 1),
    "csplit": ("bfn", ("--suffix-format", "--prefix", "--digits"), 1)}
# Programs whose words that _ghost_ext_words takes for what they read (files, and trees they read
# all below) are each such a file or tree: grep's past its pattern, diff's, what cp or tar copies
_GHOST_OPENS_READ = frozenset(("grep", "egrep", "fgrep", "rgrep", "zgrep", "zegrep", "zfgrep", "diff", "diff3",
                               "sdiff", "cp", "rsync", "scp", "install", "tar", "gtar", "bsdtar", "7z", "7za",
                               "7zr", "dd"))
# git's commands that read nothing of the working tree but what git already holds (what "add" put
# there, read then)
_GHOST_GIT_KEEP = frozenset((
    "rev-parse", "version", "describe", "log", "show", "config", "init", "branch", "tag", "remote",
    "symbolic-ref", "var", "help", "cat-file", "ls-remote", "rev-list", "for-each-ref", "show-ref", "name-rev",
    "check-ref-format", "update-ref", "reflog", "shortlog", "count-objects", "ls-tree", "merge-base", "cherry",
    "whatchanged", "verify-commit", "verify-tag", "fsck", "gc", "prune", "repack", "pack-refs", "notes",
    "checkout", "switch", "restore", "reset", "merge", "rebase", "cherry-pick", "revert", "pull", "fetch",
    "push", "am", "format-patch", "archive", "bisect", "worktree", "submodule", "clone", "commit-tree",
    "write-tree", "read-tree", "mktree", "diff-tree", "range-diff", "maintenance", "stripspace",
    "interpret-trailers", "column", "credential", "rm"))
def _ghost_opts(args, short_v="", long_v=()):
    # a program's words: (its options, the values of those that take one (short_v: letters, long_v:
    # names), its operands, in order); a word not known (None) is an operand, and so is each after --
    opts, vals, ops = set(), {}, []
    i, n = 0, len(args)
    while i < n:
        a = args[i]
        i += 1
        if a is None or a == "-" or a[:1] != "-":
            ops.append(a)
            continue
        if a == "--":
            ops.extend(args[i:])
            break
        if a[:2] == "--":
            k, eq, v = a.partition("=")
            opts.add(k)
            if eq:
                vals.setdefault(k, []).append(v)
            elif k in long_v:
                vals.setdefault(k, []).append(args[i] if i < n else None)
                i += 1
            continue
        for j in range(1, len(a)):
            opts.add("-" + a[j])
            if a[j] in short_v:
                v = a[j + 1:]
                if not v:
                    v = args[i] if i < n else None
                    i += 1
                vals.setdefault("-" + a[j], []).append(v)
                break
    return opts, vals, ops
def _ghost_ext_words(b, args, cwd, env=None):
    # what the program b (a basename) does with its words args (None: one not known), run in cwd:
    # (files it reads, files and directories it reads all below, directories it lists, whether it
    # lists all below them, whether it shows the sizes of the files in them, whether it may copy or
    # move what the reconstruction holds in part to names not seen here)
    none = ([], [], [], False, False, False)
    if b in _GHOST_NAME_ONLY:
        if b in ("touch", "chmod", "chown", "chgrp", "truncate"):
            o, v, ops = _ghost_opts(args, {"touch": "rdt", "truncate": "rs"}.get(b, ""), ("--reference",))
            refs = v.get("--reference", []) + (v.get("-r", []) if b in ("touch", "truncate") else [])
            return refs, [], [], False, False, False
        return none
    if b in ("ls", "dir", "vdir"):
        o, v, ops = _ghost_opts(args, "ITw", _GHOST_LS_VALUED)
        sized = (any(x in o for x in ("-l", "-s", "-S", "-g", "-n", "-o", "--size", "--dired"))
                 or any(x in ("long", "verbose", "size") for k in ("--format", "--sort") for x in v.get(k, ())))
        ops = ops or ["."]
        if "-d" in o or "--directory" in o:
            return (ops if sized else []), [], [], False, False, False
        return (ops if sized else []), [], ops, "-R" in o or "--recursive" in o, sized, False
    if b == "ln":
        return _ghost_ln_words(args, cwd)
    if b == "git":
        return _ghost_git_words(args, cwd, env)
    if b in ("tar", "gtar", "bsdtar"):
        return _ghost_tar_words(args, cwd)
    if b in ("grep", "egrep", "fgrep", "rgrep", "zgrep", "zegrep", "zfgrep"):
        o, v, ops = _ghost_opts(args, "efmABCdD", ("--regexp", "--file", "--max-count", "--after-context",
                                                    "--before-context", "--context", "--directories", "--devices",
                                                    "--include", "--exclude", "--exclude-dir", "--exclude-from",
                                                    "--label", "--binary-files", "--group-separator"))
        pats = v.get("-f", []) + v.get("--file", [])
        if not (pats or v.get("-e") or v.get("--regexp")):
            ops = ops[1:]  # (the pattern)
        pats = pats + v.get("--exclude-from", [])
        if (b == "rgrep" or any(x in o for x in ("-r", "-R", "--recursive", "--dereference-recursive"))
                or "recurse" in v.get("-d", []) + v.get("--directories", [])):
            ops = ops or ["."]
            return pats, ops, ops, True, False, False
        return pats + ops, [], [], False, False, False
    if b in ("rg", "ag", "ack", "ack-grep"):
        if b == "rg":
            o, v, ops = _ghost_opts(args, "efgtTmABCjMrEd", (
                "--regexp", "--file", "--glob", "--iglob", "--type", "--type-not", "--type-add", "--max-count",
                "--after-context", "--before-context", "--context", "--threads", "--max-columns", "--replace",
                "--encoding", "--max-depth", "--max-filesize", "--ignore-file", "--path-separator", "--pre",
                "--pre-glob", "--colors", "--sort", "--sortr"))
            pats = v.get("-f", []) + v.get("--file", [])
            if not (pats or v.get("-e") or v.get("--regexp")):
                ops = ops[1:]
            pats = pats + v.get("--ignore-file", [])
            run = "--pre" in o
            if any(x in o for x in ("--version", "-V", "--type-list", "--help", "-h")):
                return none  # (it tells its version, its types or its usage)
        else:
            o, v, ops = _ghost_opts(args)
            ops, pats, run = ops[1:], [], False
        ops = ops or ["."]
        return pats, ops, ops, True, False, run
    if b in ("cp", "mv", "rsync", "scp"):
        o, v, ops = _ghost_opts(args, {"cp": "tS", "mv": "tS", "rsync": "efTB", "scp": "cFiJlPoS"}[b], (
            "--target-directory", "--suffix", "--rsh", "--filter", "--temp-dir", "--exclude", "--include",
            "--exclude-from", "--include-from", "--files-from", "--link-dest", "--compare-dest", "--copy-dest",
            "--backup-dir", "--chmod", "--log-file", "--partial-dir"))
        into = v.get("-t", []) + v.get("--target-directory", []) if b in ("cp", "mv") else []
        srcs = ops if into else ops[:-1]
        if b in ("rsync", "scp"):
            srcs = [s for s in srcs if s is None or ":" not in s.split(_gos.sep, 1)[0]]  # (host:path)
        if b == "mv":
            return [], srcs, [], False, False, any(s is None or _ghost_mv_unknown(s, cwd) for s in srcs)
        names = v.get("--files-from", [])
        unknown = bool(names) or any(s is None for s in srcs)
        if any(x in o for x in ("-r", "-R", "-a", "--recursive", "--archive")):
            return names, srcs, srcs, True, False, unknown
        return names + srcs, [], [], False, False, unknown
    if b == "install":
        o, v, ops = _ghost_opts(args, "gmoSt", ("--group", "--mode", "--owner", "--suffix", "--target-directory",
                                                 "--strip-program"))
        if "-d" in o or "--directory" in o:
            return none
        srcs = ops if (v.get("-t") or v.get("--target-directory")) else ops[:-1]
        return srcs, [], [], False, False, any(s is None for s in srcs)
    if b == "find":
        j = 0
        while j < len(args) and args[j] in ("-H", "-L", "-P"):
            j += 1
        starts = []
        while j < len(args):
            a = args[j]
            if a is not None and ((a[:1] == "-" and a != "-") or a in ("(", "!", ",", ")")):
                break
            starts.append(a)
            j += 1
        expr = [a for a in args[j:] if a is not None]
        starts = starts or ["."]
        run = any(a in ("-exec", "-execdir", "-ok", "-okdir") and (k + 1 >= len(expr)
                  or _gp.basename(expr[k + 1]) not in _GHOST_NAME_ONLY) for k, a in enumerate(expr))
        reads = any(a in ("-exec", "-execdir", "-ok", "-okdir") and (k + 1 >= len(expr)
                    or _gp.basename(expr[k + 1]) not in _GHOST_NAME_ONLY
                    and _gp.basename(expr[k + 1]) not in ("echo", "printf", "true", "false", ":"))
                    for k, a in enumerate(expr))  # (rm, chmod, echo {}: the names, not what they hold)
        content = reads or any(a in ("-size", "-empty", "-ls", "-fls", "-printf", "-fprintf", "-used")
                             or a.startswith(("-newer", "-anewer", "-cnewer")) for a in expr)
        depth = None
        for k in range(len(expr) - 1):
            if expr[k] == "-maxdepth" and expr[k + 1].isdigit():
                depth = int(expr[k + 1])
        if depth == 0:  # (the starting points themselves, not what is in them)
            return (starts if content else []), [], [], False, False, run
        return [], (starts if content else []), starts, depth is None or depth > 1, False, run
    if b == "tree":
        o, v, ops = _ghost_opts(args, "LPIoHT", ("--filelimit", "--timefmt", "--charset", "--sort"))
        ops = ops or ["."]
        sized = any(x in o for x in ("-s", "-h", "--du", "--si"))
        return [], [], ops, True, sized, False
    if b == "du":
        o, v, ops = _ghost_opts(args, "BdtX", ("--block-size", "--max-depth", "--threshold", "--exclude-from",
                                                "--exclude", "--files0-from", "--time-style"))
        ops = ops or ["."]
        return v.get("-X", []) + v.get("--exclude-from", []) + v.get("--files0-from", []), ops, ops, True, False, False
    if b in ("diff", "diff3", "sdiff"):
        o, v, ops = _ghost_opts(args, "xXIFLSCUWDo", ("--exclude", "--exclude-from", "--ignore-matching-lines",
                                                       "--show-function-line", "--label", "--starting-file",
                                                       "--ifdef", "--width", "--output"))
        ops = ops + v.get("--from-file", []) + v.get("--to-file", [])
        return (v.get("-X", []) + v.get("--exclude-from", []), ops, ops,
                "-r" in o or "--recursive" in o, False, False)
    if b == "zip":
        archive, srcs, rec, names, skip, pats = None, [], False, False, 0, False
        for a in args:
            if skip:
                skip -= 1
                continue
            if a is not None and a[:1] == "-" and a != "-":
                pats = a in ("-x", "-i", "--exclude", "--include")
                if a in ("-b", "-n", "-t", "-tt", "-P", "-Z", "-O", "-s", "-sp", "-lf", "-TT", "-ds", "-db"):
                    skip = 1
                elif a == "-@":
                    names = True
                elif a in ("-r", "-R", "--recurse-paths") or (a[:2] != "--" and "r" in a[1:]):
                    rec = True
            elif pats:
                continue  # (a pattern of -x, -i)
            elif archive is None:
                archive = a if a is not None else ""
            else:
                srcs.append(a)
        unknown = names or any(s is None for s in srcs)
        return ([], srcs, srcs, True, False, unknown) if rec else (srcs, [], [], False, False, unknown)
    if b in ("7z", "7za", "7zr"):
        o, v, ops = _ghost_opts(args)
        cmd, rest = (ops[0], ops[1:]) if ops else (None, [])
        if cmd in ("a", "u"):
            lists = [x for x in rest[1:] if x is None or x[:1] != "@"]
            names = [x[1:] for x in rest[1:] if x is not None and x[:1] == "@"]
            return names, lists, lists, True, False, bool(names) or None in lists
        return rest[:1], [], [], False, False, False
    if b == "cpio":
        return [], [], [], False, False, True  # (the names it copies come on its standard input)
    if b == "dd":
        return [a[3:] for a in args if a is not None and a.startswith("if=")], [], [], False, False, False
    if b == "patch":
        o, v, ops = _ghost_opts(args, "dipoBrDVYzFg", ("--directory", "--input", "--strip", "--output",
                                                        "--prefix", "--reject-file", "--ifdef", "--version-control",
                                                        "--basename-prefix", "--suffix", "--fuzz", "--get"))
        dirs = v.get("-d", []) + v.get("--directory", [])
        if dirs:
            return [a for a in args if a not in dirs], dirs, [], False, False, False
    if b in ("gcc", "cc", "g++", "c++", "clang", "clang++"):
        dirs = [args[k + 1] for k in range(len(args) - 1)
                if args[k] in ("-I", "-iquote", "-isystem", "-idirafter")]
        for a in args:
            for o in ("-I", "-iquote", "-isystem", "-idirafter"):
                if a is not None and a.startswith(o) and len(a) > len(o):
                    dirs.append(a[len(o):])  # (-Iinc)
                    break
        if dirs:
            return list(args), dirs, [], False, False, False
    if b in _GHOST_FILES_ONLY:
        return list(args), [], [], False, False, b in _GHOST_COPY_SOME
    if len(args) == 1 and args[0] in ("--version", "-version", "version", "-V"):
        return [], [], [], False, False, False  # (it tells its version)
    return [], list(args), [], False, False, True  # (a program not known here)
def _ghost_ext_opened(b, args, reads):
    # the words of the program b (a basename) with the words args that name files it opens to read
    # (reads: what _ghost_ext_words takes it to read), as far as that is known; sed's and awk's
    # first operand is their script, unless an option gives it, and awk's NAME=value an assignment
    spec = _GHOST_OPENS.get(b)
    if spec is not None:
        o, v, ops = _ghost_opts(args, spec[0], spec[1])
        return ops if spec[2] is None else ops[:spec[2]]
    if b == "sed":
        o, v, ops = _ghost_opts(args, "efl", ("--expression", "--file", "--line-length"))
        given = v.get("-f", []) + v.get("--file", [])
        return given + (ops if given or v.get("-e") or v.get("--expression") else ops[1:])
    if b in ("awk", "gawk", "mawk", "nawk"):
        o, v, ops = _ghost_opts(args, "efFv", ("--file", "--source", "--field-separator", "--assign"))
        given = v.get("-f", []) + v.get("--file", [])
        ops = ops if given or v.get("-e") or v.get("--source") else ops[1:]
        return given + [x for x in ops if x is None or not _ghost_sh_name(x.split("=", 1)[0]) or "=" not in x]
    return list(reads) if b in _GHOST_OPENS_READ else []
def _ghost_mv_unknown(a, cwd):
    # mv of a: a directory of the repository that may hold what the reconstruction lacks, as for
    # os.rename (_ghost_absent_moved)
    try:
        p = a if _gp.isabs(a) else (None if cwd is None else _gp.join(cwd, a))
        if p is None:
            return True
        p = p.rstrip(_gos.sep) or _gos.sep
        f = globals().get("_ghost_dir_unknown")
        return f is not None and f(_gp.join(_gp.realpath(_gp.dirname(p)), _gp.basename(p)))
    except Exception:
        return True
def _ghost_ln_words(args, cwd):
    # ln: a hard link is the file under a new name, which this does not follow in another program
    # (read now); a symbolic link to a file known in part, or to a directory that holds one, is read
    # through by a program given the directory it is in (cp -rL, tar -h, zip -r, a glob)
    o, v, ops = _ghost_opts(args, "St", ("--suffix", "--target-directory"))
    into = (v.get("-t", []) + v.get("--target-directory", []))[-1:]
    if into:
        srcs, dst = ops, into[0]
    elif len(ops) == 1:
        srcs, dst = ops, "."
    else:
        srcs, dst = ops[:-1], (ops[-1] if ops else None)
    if not ("-s" in o or "--symbolic" in o):
        return srcs, [], [], False, False, False
    link = globals().get("_ghost_data_link")
    if link is None or dst is None or cwd is None:
        return [], [], [], False, False, False
    d = _gp.join(cwd, dst)
    flat = "-T" in o or "--no-target-directory" in o or (("-n" in o or "--no-dereference" in o) and _gp.islink(d))
    as_dir = bool(into) or len(ops) == 1 or (_gp.isdir(d) and not flat)
    for t in srcs:
        if t is None:
            continue
        at = _gp.join(d, _gp.basename(t.rstrip(_gos.sep)) or t) if as_dir else d
        if ("-r" in o or "--relative" in o) and not _gp.isabs(t):
            t = _gp.join(cwd, t)  # (relative to where ln runs: it makes it relative to the link)
        link(t, at)
    return [], [], [], False, False, False
_GHOST_TAR_MODES = {"--create": "c", "--append": "r", "--update": "u", "--catenate": "A", "--concatenate": "A",
                    "--diff": "d", "--compare": "d", "--extract": "x", "--get": "x", "--list": "t", "--delete": "D"}
_GHOST_TAR_LV = ("--file", "--directory", "--files-from", "--exclude-from", "--exclude", "--transform", "--xform",
                 "--owner", "--group", "--mode", "--mtime", "--newer", "--after-date", "--newer-mtime", "--format",
                 "--blocking-factor", "--label", "--use-compress-program", "--listed-incremental",
                 "--strip-components", "--suffix", "--to-command", "--checkpoint-action", "--info-script",
                 "--new-volume-script", "--index-file", "--tape-length", "--record-size", "--starting-file",
                 "--volno-file", "--rsh-command", "--level", "--sort", "--occurrence")
def _ghost_tar_words(args, cwd):
    # tar, in the order of its words: its mode (c, r, u, A: what it archives is read, all below;
    # x, t, d, --delete: the archive is), -C (the directory of the words after it), -f (the
    # archive), -T (names from a file)
    args = list(args)
    seq = []  # (option letter or long name, its value) and ("", operand), in order
    i = 0
    if args and args[0] is not None and args[0][:1] not in ("-", ""):
        first, i = args[0], 1  # the old style, tar czf a.tgz dir: values follow in order
        for c in first:
            if c in "fCTXbHKLNgVIF":
                seq.append((c, args[i] if i < len(args) else None))
                i += 1
            else:
                seq.append((c, None))
    while i < len(args):
        a = args[i]
        i += 1
        if a is None or a == "-" or a[:1] != "-":
            seq.append(("", a))
        elif a == "--":
            seq.extend(("", x) for x in args[i:])
            break
        elif a[:2] == "--":
            k, eq, val = a.partition("=")
            if not eq and k in _GHOST_TAR_LV:
                val = args[i] if i < len(args) else None
                i += 1
            seq.append((k, val if (eq or k in _GHOST_TAR_LV) else None))
        else:
            for j in range(1, len(a)):
                c = a[j]
                if c in "fCTXbHKLNgVIF":
                    val = a[j + 1:]
                    if not val:
                        val = args[i] if i < len(args) else None
                        i += 1
                    seq.append((c, val))
                    break
                seq.append((c, None))
    mode, d, archive, members, names, run, lost = None, cwd, None, [], [], False, False
    excl = []
    for k, val in seq:
        if k == "":
            members.append(None if (val is None or (d is None and not _gp.isabs(val)))
                           else (val if _gp.isabs(val) else _gp.join(d, val)))
        elif k in "crutxdA" and len(k) == 1:
            mode = k
        elif k in _GHOST_TAR_MODES:
            mode = _GHOST_TAR_MODES[k]
        elif k in ("f", "--file"):
            archive = val
        elif k in ("C", "--directory"):
            if val is None:
                lost = True  # (one not known: the words after it are taken where tar started)
            elif d is not None or _gp.isabs(val):
                d = _gp.normpath(_gp.join(d or _gos.sep, val))
        elif k in ("T", "--files-from"):
            names.append(val)
        elif k in ("X", "--exclude-from"):
            excl.append(val)
        elif k in ("F", "--to-command", "--checkpoint-action", "--info-script", "--new-volume-script"):
            run = True
    if mode in ("c", "r", "u", "A"):
        if mode == "A":
            return members, [], [], False, False, run
        unknown = run or lost or bool(names) or None in members or d is None
        return [x for x in names + excl if x not in (None, "-")], members, members, True, False, unknown
    if mode in ("x", "t", "d", "D"):
        arch = [archive] if archive not in (None, "-") else []
        ex = [x for x in excl if x not in (None, "-")]  # (-X: what it skips, read from a file)
        if mode == "d":
            return arch + ex, [x for x in members if x is not None] or ([d] if d else []), [], False, False, run
        return arch + ex, [], [], False, False, run or (mode == "x" and not arch)
    return [], [], [], False, False, run
def _ghost_gitignores(paths, d):
    # the .gitignore files git reads to tell what it ignores at paths (from d; None: not known, as
    # --stdin): those of the directories from each up to the top, and below each
    out = []
    for x in tuple(_ghost_data):
        if _gp.basename(x) != ".gitignore" or not _ghost_data_here(x):
            continue
        gd = _gp.dirname(x)
        for p in (paths if paths is not None else [None]):
            q = None if p is None or (d is None and not _gp.isabs(p)) else _gp.realpath(_gp.join(d or "", p))
            if q is None or q == gd or q.startswith(gd + _gos.sep) or gd.startswith(q + _gos.sep):
                out.append(x)
                break
    return out
_ghost_git_made = []  # (a git init or clone seen: a repository may be made where none is now)
def _ghost_git_norepo(d, env, named):
    # whether git, run in d with env, finds no repository, so that status, clean, ls-files, diff and
    # stash exit at once: no .git at or above d, none named (GIT_DIR, GIT_WORK_TREE, --git-dir,
    # --work-tree), and none that a git init, a clone or a program not known here may have made,
    # nor one that a program run before it in the same shell line may make (a Python's git init,
    # cp -r of a .git): the line is read before any of it runs
    if named or d is None or env is None or "GIT_DIR" in env or "GIT_WORK_TREE" in env or _ghost_git_made:
        return False
    if any(_ghost_sh_ran.get(_gsh_thread.get_ident(), ())):
        return False
    try:
        if _ghost_absent_off():
            return False
        p = _gp.realpath(d)
        while True:
            if _gp.lexists(_gp.join(p, ".git")):
                return False
            q = _gp.dirname(p)
            if q == p:
                return True
            p = q
    except Exception:
        return False
def _ghost_git_cmd(args, cwd):
    # git's options before its command: (the directory of its words (-C), the index of the command
    # or of the first word not known, whether a repository is named)
    d, j, named = cwd, 0, False
    while j < len(args):
        a = args[j]
        if a is None:
            break
        if a == "-C":
            t = args[j + 1] if j + 1 < len(args) else None
            if t is not None and d is not None:
                d = _gp.normpath(_gp.join(d, t))
            j += 2  # (one not known, "$(pwd)": its words are taken where git started)
            continue
        if a in ("-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"):
            named = named or a in ("--git-dir", "--work-tree")
            j += 2
            continue
        if a[:1] == "-":
            named = named or a.startswith(("--git-dir=", "--work-tree=", "--bare"))
            j += 1
            continue
        break
    return d, j, named
def _ghost_git_words(args, cwd, env=None):
    # git: its options before the command (-C: the directory of its words), then the command
    d, j, named = _ghost_git_cmd(args, cwd)
    if j < len(args) and args[j] is None:
        return [], list(args[j:]), [], False, False, True
    if j >= len(args):
        return [], [], [], False, False, False  # (git --version)
    sub, rest = args[j], args[j + 1:]
    def at(xs):
        return [x if (x is None or d is None or _gp.isabs(x)) else _gp.join(d, x) for x in xs]
    if sub in ("init", "clone"):
        _ghost_git_made.append(sub)
    if sub in _GHOST_GIT_KEEP:
        if sub in ("config", "am", "tag", "notes", "merge", "commit-tree", "interpret-trailers"):
            o, v, ops = _ghost_opts(rest, {"config": "f", "tag": "Fmu", "notes": "FmCc", "merge": "FmsX",
                                           "commit-tree": "Fmp", "am": "CpS"}.get(sub, ""),
                                    ("--file", "--message", "--trailer", "--where", "--if-exists", "--if-missing"))
            fl = v.get("-f" if sub == "config" else "-F", []) + v.get("--file", [])
            if sub in ("am", "interpret-trailers"):
                fl = fl + ops
            return at([x for x in fl if x not in (None, "-")]), [], [], False, False, False
        return [], [], [], False, False, False
    if sub == "check-ignore":
        o, v, ops = _ghost_opts(rest)
        return _ghost_gitignores(None if "--stdin" in o else ops, d), [], [], False, False, False
    if sub in ("status", "clean", "ls-files"):
        if _ghost_git_norepo(d, env, named):
            return [], [], [], False, False, False  # (no repository: it exits at once)
        o, v, ops = _ghost_opts(rest, "xXe" if sub == "ls-files" else "e", ("--exclude", "--exclude-from"))
        if sub == "ls-files" and not any(x in o for x in ("-o", "--others", "-i", "--ignored", "-m", "--modified",
                                                           "-d", "--deleted", "-k", "--killed")):
            return [], [], [], False, False, False  # (what git holds)
        ops = ops or ["."]
        files = _ghost_gitignores(ops, d) + at(v.get("-X", []) + v.get("--exclude-from", []))
        trees = at(ops) if any(x in o for x in ("-m", "--modified", "-d", "--deleted", "-k", "--killed")) else []
        return files, trees, at(ops), True, False, False
    if sub in ("add", "stash", "diff", "diff-files", "diff-index", "grep", "commit", "apply", "mv", "blame",
               "annotate", "hash-object", "update-index"):
        o, v, ops = _ghost_opts(rest, {"commit": "mFCct", "grep": "efmABC", "apply": "pC", "blame": "LS"}.get(sub, ""),
                                ("--message", "--file", "--reuse-message", "--reedit-message", "--template",
                                 "--author", "--date", "--fixup", "--squash", "--trailer", "--cleanup", "--regexp",
                                 "--max-count", "--max-depth", "--exclude", "--include", "--directory", "--contents",
                                 "--chmod", "--pathspec-from-file"))
        files = at(v.get("-F", []) + v.get("--file", []) + v.get("-t", []) + v.get("--template", [])
                   + v.get("--contents", []) + v.get("--pathspec-from-file", []))
        if sub == "grep":
            files = files + at(v.get("-f", []))
        if sub == "mv":
            return files, at(ops[:-1]), [], False, False, any(s is None or _ghost_mv_unknown(s, d) for s in ops[:-1])
        if sub in ("blame", "annotate", "hash-object", "update-index"):
            return files + at(ops), [], [], False, False, False
        if sub == "apply":
            return files + at(ops), at(["."]), [], False, False, False
        if sub == "grep":
            if not (v.get("-e") or v.get("--regexp") or v.get("-f")):
                ops = ops[1:]
            if "--cached" in o:
                return files, [], [], False, False, False
            return files, at(ops or ["."]), [], False, False, False
        if sub == "stash" and ops[:1] and ops[0] in ("list", "show", "drop", "clear", "pop", "apply", "branch",
                                                     "store"):
            return [], [], [], False, False, False
        if sub in ("diff", "diff-index") and ("--cached" in o or "--staged" in o) and "--no-index" not in o:
            return files, [], [], False, False, False
        if sub == "diff" and "--no-index" in o:
            return files, at(ops), [], False, False, False
        if sub in ("stash", "diff", "diff-files", "diff-index") and None not in ops and _ghost_git_norepo(d, env,
                                                                                                         named):
            if sub == "diff" and len(ops) == 2:
                return files, at(ops), [], False, False, False  # (outside a repository: --no-index)
            return files, [], [], False, False, False  # (no repository: it exits at once)
        if sub == "commit" and not ops and not ("-a" in o or "--all" in o):
            return files, [], [], False, False, False
        if sub == "add" and not ops and not any(x in o for x in ("-A", "--all", "-u", "--update")):
            return files, [], [], False, False, False
        whole = sub in ("stash", "diff", "diff-files", "diff-index") or not ops
        return files + _ghost_gitignores(None if whole else ops, d), at(["."] if whole else ops), [], False, False, False
    return [], at(rest), [], False, False, True  # (a command this does not know: an alias, git-foo)
def _ghost_make_reads(args, cwd):
    # make reads the makefiles -f names in its directory (-C), else the first of GNUmakefile,
    # makefile and Makefile there: a word names none of those. Where the reconstruction has none of
    # them, the real repository may hold any (_ghost_ext_missing)
    d, j, named = cwd, 0, []
    while j < len(args):
        a = args[j]
        if a is None:
            return
        if a in ("-f", "--file", "--makefile"):
            named.append(args[j + 1] if j + 1 < len(args) else None)
            j += 2
            continue
        if a.startswith(("--file=", "--makefile=")) or (a.startswith("-f") and a[:2] != "--"):
            named.append(a.split("=", 1)[1] if a[:2] == "--" else a[2:])
            j += 1
            continue
        if a in ("-C", "--directory"):
            t = args[j + 1] if j + 1 < len(args) else None
            d = None if t is None or d is None else _gp.normpath(_gp.join(d, t))
            j += 2
            continue
        if a.startswith("--directory=") or (a.startswith("-C") and a[:2] != "--"):
            t = a[12:] if a.startswith("--") else a[2:]
            d = None if d is None else _gp.normpath(_gp.join(d, t))
        j += 1
    if d is None:
        return
    if named:
        _ghost_ext_missing(named, d)
        return
    for n in ("GNUmakefile", "makefile", "Makefile"):
        if _gp.isfile(_gp.join(d, n)):
            _ghost_ext_reads([_gp.join(d, n)], d)
            return
    _ghost_ext_missing(["GNUmakefile", "makefile", "Makefile"], d)
def _ghost_run_argv(argv, raw, env, cwd, depth):
    # a program started with the words argv (None: a word not known) and the environment env (a
    # dict of text; None if not known) in cwd: a "child" record for a Python that runs without
    # the hooks, past env and the programs that run a command after their options, into what a
    # shell's -c runs. Whether argv[0] itself is a Python (or a script that runs one)
    i = 0
    while True:
        if i >= len(argv):
            return False
        prog = argv[i]
        if prog is None:
            _ghost_sh_unknown(raw[i:], env)
            return False
        b = _gp.basename(prog)
        if b == "env" and i + 1 < len(argv):
            r = _ghost_env_args(argv, i + 1, env, cwd, raw)
            if r is None:
                _ghost_sh_unknown(raw[i:], env)
                return False
            i, env, cwd = r
            continue
        if b in _GHOST_SH_WRAPPERS and i + 1 < len(argv):
            if b == "command" and argv[i + 1] in ("-v", "-V"):
                return False  # it asks where a program is
            if b == "xargs":
                _ghost_sh_lost()  # (it runs its command with names it reads: not seen here)
            opts, npos = _GHOST_SH_WRAPPERS[b]
            i += 1
            while i < len(argv) and argv[i] is not None and argv[i][:1] == "-" and argv[i] != "-":
                if argv[i] == "--":
                    i += 1
                    break
                if b == "xargs" and (argv[i] in ("-a", "--arg-file") or argv[i].startswith(("--arg-file=", "-a"))):
                    f = argv[i + 1] if argv[i] in ("-a", "--arg-file") and i + 1 < len(argv) else (
                        argv[i][11:] if argv[i][:2] == "--" else argv[i][2:])
                    _ghost_ext_reads([f], cwd, False)  # (the file it reads its words from)
                    _ghost_ext_missing([f], cwd)
                i += 2 if argv[i] in opts else 1
            i += npos
            continue
        if b in _GHOST_SH_SHELLS:
            c = _ghost_sh_dash_c(argv, i)
            if c >= 0:
                if argv[c] is None or depth >= 4:
                    _ghost_sh_unknown(raw[c:], env)
                else:
                    _ghost_sh_line(argv[c], env, cwd, depth + 1)
                _ghost_ext_reads(argv[c + 1:], cwd)  # its $0 and arguments, which the line may read
            else:
                _ghost_ext_reads(argv[i + 1:], cwd)  # the script it runs, and its words
                _ghost_ext_missing(_ghost_sh_script(argv, i), cwd)
                _ghost_sh_lost()  # (what the script runs is not read here)
            return False
        if cwd is None and _gp.dirname(prog) and not _gp.isabs(prog):
            _ghost_sh_unknown(raw[i:], env)  # a path relative to a directory not known
            return False
        words = [prog] + [a if a is not None else "?" for a in argv[i + 1:]]
        if _ghost_python_child(prog, words, env, cwd, lambda: _ghost_sh_blind(env)):
            _ghost_sh_note("lost")  # (what it does is logged as it does it, not as the line is read)
            return i == 0
        _ghost_ext_missing(_ghost_ext_probes(b, argv[i + 1:]), cwd)  # (test -f, stat: what they probe)
        _ghost_ext_uses(b, argv[i + 1:], cwd)
        _ghost_ext_removes(b, argv[i + 1:], cwd)
        if b in _GHOST_SH_QUIET:
            return False  # (echo, test: words, not what a file holds)
        try:
            files, trees, lists, deep, sized, taint = _ghost_ext_words(b, argv[i + 1:], cwd, env)
            opened = _ghost_ext_opened(b, argv[i + 1:], files + trees)
        except Exception:
            files, trees, lists, deep, sized, taint = [], argv[i + 1:], [], False, False, True
            opened = []
        _ghost_ext_reads(files, cwd, False)
        _ghost_ext_reads(trees, cwd, True, deep or b in ("mv", "patch"))  # (deep: it reads all below)
        _ghost_ext_missing(opened, cwd)
        if lists:
            _ghost_ext_lists(lists, deep, cwd, sized)
        if b in ("make", "gmake"):
            _ghost_make_reads(argv[i + 1:], cwd)
        if not _ghost_sh_changes(b, argv[i + 1:], cwd) and taint:
            _ghost_sh_lost()  # it may copy or move what the reconstruction has in part
        elif taint:
            _ghost_absent_taint()  # (a move followed in the line, of what may hold what the reconstruction lacks)
        return False
def _ghost_env_dict(env):
    # an environment as a dict of text (None: this process's own, as it is now); None if it
    # cannot be read
    try:
        if env is None:
            return dict(_ghost_environ)
        return {_gosn.fsdecode(k): _gosn.fsdecode(v) for k, v in env.items()}
    except Exception:
        return None
def _ghost_here_dir(cwd):
    # the directory a child starts in (cwd None: this process's); None if it cannot be told
    try:
        here = _gosn.getcwd()
        return here if cwd is None else _gp.normpath(_gp.join(here, _gosn.fsdecode(cwd)))
    except Exception:
        return None
def _ghost_shell(cmd, env, cwd):
    # a command line a shell runs (os.system, shell=True)
    try:
        _ghost_sh_line(_gosn.fsdecode(cmd), _ghost_env_dict(env), _ghost_here_dir(cwd), 0)
    except Exception:
        pass
def _ghost_child_hook(ev, args):
    try:
        cwd = None
        if ev == "subprocess.Popen":
            exe, argv, cwd, env = args[0], args[1], args[2], args[3]
        elif ev in ("os.exec", "os.posix_spawn"):
            exe, argv, env = args[0], args[1], args[2]
        elif ev == "os.spawn":
            exe, argv, env = args[1], args[2], args[3]
        elif ev == "os.system":
            _ghost_shell(args[0], None, None)
            _ghost_note("extproc", "system")
            return
        else:
            return
        if isinstance(argv, (str, bytes)):
            argv = [argv]
        argv = [_gosn.fsdecode(a) if isinstance(a, (bytes, _gos.PathLike)) else str(a) for a in (argv or ())]
        prog = _gosn.fsdecode(exe) if exe is not None else (argv[0] if argv else "")
        words = [prog] + argv[1:]
        if not _ghost_run_argv(words, words, _ghost_env_dict(env), _ghost_here_dir(cwd), 0):
            _ghost_note("extproc", _gp.basename(prog))
    except Exception:
        pass
def _ghost_watch_spawn():
    # multiprocessing's spawn and forkserver start methods start a Python, with this process's
    # environment, through multiprocessing.util.spawnv_passfds: no audit event is raised
    try:
        import _posixsubprocess as _gpx
        orig = _gpx.fork_exec
    except Exception:
        return
    mp_util = _gos.sep + "multiprocessing" + _gos.sep + "util.py"
    def fork_exec(*a, **k):
        try:
            f = _gsys._getframe(1)
            if f.f_code.co_name == "spawnv_passfds" and f.f_code.co_filename.endswith(mp_util):
                argv = [_gosn.fsdecode(x) for x in a[0]]
                prog = _gosn.fsdecode(a[1][0]) if a[1] else argv[0]
                if _ghost_blind_flags(argv) or _ghost_env_blind(None):
                    _ghost_note("child", _gp.basename(prog) + " " + " ".join(argv[1:4]))
        except Exception:
            pass
        return orig(*a, **k)
    fork_exec.__name__ = fork_exec.__qualname__ = orig.__name__
    _gpx.fork_exec = fork_exec
if _ghost_root and _ghost_log:
    _gsys.addaudithook(_ghost_child_hook)
    _ghost_watch_spawn()
'''


SITECUSTOMIZE = f'''import builtins, os as _gos, sys as _gsys
_ghost_log = _gos.environ.get("GHOST_HIT_LOG")
_ghost_root = _gos.environ.get("GHOST_ROOT")
# The log is written through os-level calls bound now: a test that patches builtins.open (mock_open)
# or os.open later must neither swallow a record nor see an extra call.
_g_osopen, _g_oswrite, _g_osclose = _gos.open, _gos.write, _gos.close
_g_flags = _gos.O_WRONLY | _gos.O_APPEND | _gos.O_CREAT
# Everything else these hooks do with paths and files runs on copies of os and os.path made now:
# their functions are copied, with globals in which os is the copy. A test that patches os.getcwd,
# os.lstat, os.read or os.path.isfile later (wraps= to count calls, a side_effect list to script
# answers) then neither sees a call of the hooks nor feeds them its answers, and the hooks' own
# probes do not pass through the stat family that they wrap below for the program.
def _ghost_bound_os():
    import genericpath, types
    o, p = types.ModuleType(_gos.__name__), types.ModuleType(_gos.path.__name__)
    for m, srcs in ((o, (_gos,)), (p, (genericpath, _gos.path))):
        g = m.__dict__
        for s in srcs:
            g.update(s.__dict__)
        g["os"], g["path"] = o, p
        for k, v in list(g.items()):
            if type(v) is types.FunctionType and any(v.__globals__ is s.__dict__ for s in srcs):
                c = types.FunctionType(v.__code__, g, v.__name__, v.__defaults__, v.__closure__)
                c.__kwdefaults__ = v.__kwdefaults__
                g[k] = c
    return o
_gosn = _ghost_bound_os()
_gp = _gosn.path
# A descriptor of the log opened now, for a record that cannot open the log (every descriptor in
# use: EMFILE). It is kept out of the program's way (a high number, closed on exec) and written to
# only while it is still the log: a test may close it and the number be reused.
_g_fstat, _g_pstat = _gos.fstat, _gos.stat
def _ghost_spare_fd():
    try:
        fd = _g_osopen(_ghost_log, _g_flags | getattr(_gos, "O_CLOEXEC", 0), 0o644)
    except Exception:
        return None
    try:
        import fcntl
        hi = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 1000)
        _g_osclose(fd)
        fd = hi
    except Exception:
        pass
    try:
        st = _g_fstat(fd)
        return fd, st.st_dev, st.st_ino
    except Exception:
        return None
_ghost_spare = _ghost_spare_fd() if _ghost_log else None
def _ghost_note(kind, what):
    if not _ghost_log:
        return
    try:
        rec = (kind + " " + str(what) + "\\n").encode("utf-8", "surrogateescape")
        fd = _g_osopen(_ghost_log, _g_flags, 0o644)
        try:
            _g_oswrite(fd, rec)
            return
        finally:
            _g_osclose(fd)
    except Exception:
        pass
    try:
        fd, dev, ino = _ghost_spare
        st, at = _g_fstat(fd), _g_pstat(_ghost_log)
        if (st.st_dev, st.st_ino) == (dev, ino) == (at.st_dev, at.st_ino):
            _g_oswrite(fd, rec)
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
_ghost_fillers = {FILLER_QUOTE!r}  # what a reader quotes of a filler (ghostrepo.ghost.FILLER_QUOTE)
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
def _ghost_stub_key(name):
    # What the record of a stub's run names: its module, where the stub is that module's file under
    # the root or src/ (as the owner's checkout maps the name: ask.Oracle), and the file that ran
    # otherwise. Run under a name that is not its own (a plugin loader's spec_from_file_location,
    # runpy.run_path, a script's __main__), a record of the name would be answered "the repository
    # has no such module" and dropped (ask.drop_answered), though the file is there and what it runs
    # is unknown. A stub runs as a module's own code (STUB_SRC, INIT_STUB_SRC); the hooks' own code
    # stands in for a compiled module by its name (_ghost_ext_create), wherever the hooks are
    try:
        code = _gsys._getframe(2).f_code
        rel = _ghost_rel(_gp.realpath(code.co_filename)) if code.co_name == "<module>" else None
    except Exception:
        rel = None
    if rel is None:
        return name  # (a copy outside the reconstruction, or the hooks' stand-in)
    rel = rel.replace(_gos.sep, "/")
    base = str(name).replace(".", "/")
    if rel in (base + ".py", base + "/__init__.py", "src/" + base + ".py", "src/" + base + "/__init__.py"):
        return name
    return rel
def __ghost_missing__(name):
    key = _ghost_stub_key(name)
    _ghost_note("stub", key)
    raise ImportError("ghost repo: module " + str(key) + " was never witnessed in the trace")
def __ghost_init_stub__(name):
    """What an __init__.py runs whose statements the reconstruction does not know (INIT_STUB_SRC):
    nothing, logged as a stub module's import. The package still imports."""
    _ghost_note("stub", _ghost_stub_key(name))
class _GhostMissingFinder:
    """Last on sys.meta_path: consulted only when no other finder can import a name. Notes
    imports that fail under a package directory the reconstruction has, and logs a gap where the
    reconstruction does not know what is there (_ghost_import_gap: a path known only to exist, or
    one below a directory whose entries are unknown)."""
    @staticmethod
    def find_spec(name, path=None, target=None):
        parts = name.split(".")
        if _ghost_root and not any(
                x in ("tests", "test", "testing", "conftest") or x.startswith("test_") for x in parts):
            # test modules are copied whole into every reconstruction: a missing one is really missing
            if "." in name:
                top = parts[0]
                for base in (_ghost_root, _gp.join(_ghost_root, "src")):
                    if _gp.isdir(_gp.join(base, top)):
                        _ghost_note("nomodule", name)
                        break
        if _ghost_root and not any(x in ("tests", "test", "testing") for x in parts[:-1]):
            # unless every file the module could be is a verifier file, which every reconstruction
            # has whole: one below a test directory. A module named test_* or conftest need not be
            # one: a package of that name (test_support) is not.
            try:  # (defined with the read hooks, below: an import that fails before then logs no gap)
                _ghost_import_gap(name, path)
            except Exception:
                pass
        return None
builtins.{GAP_EXC} = {GAP_EXC}
builtins.{PRELUDE_NAME} = {PRELUDE_NAME}
builtins.{DATAGAP_NAME} = {DATAGAP_NAME}
builtins.__ghost_tryexit__ = __ghost_tryexit__
builtins.__ghost_reraise__ = __ghost_reraise__
builtins.__ghost_missing__ = __ghost_missing__
builtins.__ghost_init_stub__ = __ghost_init_stub__
_gsys.meta_path.append(_GhostMissingFinder)
''' + _CHILD_HOOKS + _PARTIAL_HOOKS + _FACTS_HOOKS + _READ_HOOKS


def _parents(d: str) -> list[str]:
    out = []
    while d:
        out.append(d)
        d = os.path.dirname(d)
    return out


# What a checkout holds besides the repository's own files: version control, and the caches,
# virtual environments and package metadata that installs and test runs leave behind. No
# reconstruction makes them.
_CHECKOUT_STATE = frozenset((".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".mypy_cache",
                             ".ruff_cache", ".hypothesis", ".tox", ".nox", ".eggs", ".coverage", ".cache",
                             "venv", ".venv", "PKG-INFO"))


def _checkout_state(path: str) -> bool:
    return any(x in _CHECKOUT_STATE or x.endswith((".egg-info", ".dist-info")) for x in path.split("/"))


def _install_state(path: str) -> bool:
    """What a trace can show of its own checkout that is not the repository's, so that ``from_world``
    builds none of it: a path through ``.git``, where git tracks nothing (and the checkouts tests run
    in have no ``.git``), and the metadata a setuptools install writes for the project,
    ``<name>.egg-info`` directly in the root or in ``src/``. Where the real install writes one too,
    the build has the real one whole (``scripts/dyn_run.py``'s ``install_outputs``); where it writes
    none, importlib.metadata would read the trace's version from the trace's. (A project whose
    ``package_dir`` is another directory has its egg-info written there, and a file a trace showed
    whole there is built.)

    A repository can track package metadata elsewhere (a vendored package's ``*.dist-info``), and a
    git repository can track ``.hg`` or ``.svn``: what a trace showed there is built. The hooks log no
    read below a ``*.egg-info`` or ``*.dist-info`` (importlib.metadata reads there), so a file a trace
    showed there in part is not built (``_in_metadata``), and a file not built there is lost silently,
    as is a ``<name>.egg-info`` in the root or ``src/`` that a repository tracks."""
    parts = path.split("/")
    top = parts[1] if parts[0] == "src" and len(parts) > 1 else parts[0]
    return ".git" in parts or top.endswith(".egg-info")


def _in_metadata(path: str) -> bool:
    """A path below package metadata, where the hooks take what is there for whole."""
    return any(x.endswith((".egg-info", ".dist-info")) for x in path.split("/")[:-1])


def _shown_whole(shown: dict, total: Optional[int]) -> bool:
    return total is not None and all(k in shown for k in range(1, total + 1))


def _misread(path: str) -> bool:
    """What a listing's parser can take for a name although it is none: an ``ls -R`` header
    ("dir:"), a quoted word of an error message ("'X':", "--help'"), a traceback's pseudo-file
    ("<string>")."""
    return any(x.endswith(":") or "'" in x or '"' in x or (x.startswith("<") and x.endswith(">"))
               for x in path.split("/"))


# The other words of a failed ls's message ("ls: cannot access 'src': No such file or directory",
# "Try 'ls --help' for more information.") and of a command's timeout notice. Parses of traces
# made before the parser skipped such output took them for entries of the directory listed.
_LS_NOISE = frozenset(("cannot", "access", "open", "directory", "No", "such", "file", "or", "Not", "a",
                       "Permission", "denied", "invalid", "unrecognized", "option", "--", "Try", "for",
                       "more", "information.", "EXECUTION", "TIMED", "OUT"))


def _listing_noise(exists: Iterable[str]) -> set[str]:
    """The names in ``exists`` that are words of such a message: those in ``_LS_NOISE`` of a
    directory listed with the message's quoted operand (which may hold a slash: 'src/pkg':) or
    with the timeout notice. A listing's own names are never quoted, nor are ``ls -R``'s headers."""
    names: dict[str, set[str]] = {}
    shown = set()
    for p in exists:
        names.setdefault(os.path.dirname(p), set()).add(os.path.basename(p))
        parts = p.split("/")
        i = next((i for i, x in enumerate(parts) if "'" in x or '"' in x), None)
        if i is not None:
            shown.add("/".join(parts[:i]))
    shown |= {d for d, ns in names.items() if {"EXECUTION", "TIMED", "OUT"} <= ns}
    return {os.path.join(d, n) for d in shown for n in names.get(d, set()) & _LS_NOISE}


def through_file(path: str, files: Container[str] = ()) -> bool:
    """Whether a component of ``path`` before its last is a file: one of ``files``, or a name
    ending in ``.py``, which the builder takes for a module. No real path runs through a file, but
    a trace can yield one (``ls FILE`` read as a listing of a directory), and taking its parents
    for directories turns the file into a directory."""
    parts = path.split("/")
    return any(parts[i].endswith(".py") or "/".join(parts[: i + 1]) in files for i in range(len(parts) - 1))


@dataclass
class GhostRepo:
    files: dict[str, GhostFile] = field(default_factory=dict)
    dirs: set = field(default_factory=set)  # directories known to exist
    complete_dirs: set = field(default_factory=set)  # directories whose listing the ghost has whole
    facts: dict = field(default_factory=dict)  # path -> static facts (ghostrepo.scope), if disclosed
    # paths known to exist that the ghost does not make, and directories it makes without their
    # entries (open_dirs)
    unmade: set = field(default_factory=set)
    known_absent: set = field(default_factory=set)  # paths known to be missing from the repository

    @staticmethod
    def from_world(lines: dict[str, dict[int, str]], lengths: dict[str, int], exists: set[str],
                   files_exist: Iterable[str] = (), dirs_exist: Iterable[str] = (),
                   complete_dirs: Iterable[str] = (), facts: Optional[dict] = None,
                   withheld: Optional[dict] = None, open_dirs: Iterable[str] = (),
                   known_absent: Iterable[str] = (), whole: Iterable[str] = ()) -> "GhostRepo":
        """``exists``: paths known to exist (a trace's ``ls`` does not say which are directories, so
        only names with an extension become files; the others are ``unmade``, and a run that finds
        one missing logs a ``pathgap``). ``files_exist`` / ``dirs_exist``: paths known to
        be regular files / directories. ``complete_dirs``: directories known to hold nothing else
        (listing any other directory of the repository is logged as a ``dirgap``). ``open_dirs``:
        directories known to exist whose entries are unknown (an owner's listing of the directory
        above named them, ``ask.disclose``): made, so that the directory above lists as the real
        one does, and ``unmade``, so that a path missing below one is a gap, and so that
        ``write_unknown_inits`` lists it as a package whose ``__init__.py`` is unknown (a cache, a
        virtual environment or package metadata is not made, as a name a trace listed there is not).
        A directory of ``dirs_exist`` that is not complete and below which nothing is known is
        unmade too: the real one holds files (git tracks no empty directory) that the
        reconstruction knows nothing of; ``whole``: the files the build copies in whole after the
        reconstruction is written (a regime's whole files), which are known there as lines are.
        ``known_absent``: paths the repository lacks (a verifier footprint's run probed, opened,
        made or removed them: ``footprint.access_facts``). What a run finds at or below one is
        what it, a patch or the test patch made there, so finding it missing is no gap; one the
        world shows something at or below (a trace's own run made it) is dropped, as is one
        through a file. ``facts``: the static facts of Python files
        (``ghostrepo.scope.scope_facts``), enforced on the ones that are reconstructed in part. A
        path through a file of ``lines`` or ``files_exist``, or through a ``.py`` name, is malformed
        and dropped (``through_file``); other names in ``exists`` may be directories
        (``changelog.d``). ``withheld``: {path: lines} disclosed blank whose real text is not
        (comments between statements): no code, but a program reading the file as text reads
        something else there, so such a read is logged."""
        files_exist = set(files_exist)
        # a Python file whose length is known to be 0 is known whole, empty (a trace shows an empty
        # file's length and no line of it): known only to exist, it would be a stub
        lines = {**{p: {} for p, n in lengths.items() if n == 0 and p.endswith(".py")}, **lines}
        known = set(lines) | files_exist
        # what a trace read of its own install's metadata (the egg-info its pip install -e wrote) or
        # of git's directory is no more the repository's than a name it listed there (see below);
        # below other package metadata a file shown in part is not built, as a read of it logs nothing
        lines = {p: d for p, d in lines.items() if not through_file(p, known) and not _install_state(p)
                 and not (_in_metadata(p) and not _shown_whole(d, lengths.get(p)))}
        exists = {p for p in exists if not through_file(p, known)}
        files_exist = {p for p in files_exist if not through_file(p, known)}
        g = GhostRepo()
        # an owner's checkout has caches and package metadata too: they are not made (see below)
        open_dirs = {d for d in open_dirs if d and not through_file(d, known) and not _checkout_state(d)}
        g.dirs = {d for d in dirs_exist if not through_file(d, known)} | open_dirs
        g.complete_dirs = set(complete_dirs)
        g.facts = dict(facts or {})
        for path, d in lines.items():
            total = lengths.get(path)
            kept = len(d)
            module_gap = False
            kept_lines = lost_lines = None
            if path.endswith(".py") and total == 0:
                src, kind = "", "exact"  # a file known to be empty (e.g. a Django models.py)
            elif path.endswith(".py"):
                src, kind = build_python_file(d, total, (g.facts.get(path) or {}).get("indent"))
                kept = build_python_file.last_kept
                module_gap = build_python_file.last_module_gap
                kept_lines = build_python_file.last_kept_lines
                lost_lines = build_python_file.last_lost
                if src is None:
                    src = INIT_STUB_SRC if path.endswith("__init__.py") else STUB_SRC
                    kind = "init_stub" if path.endswith("__init__.py") else "stub"
                    module_gap = kind == "init_stub"
            else:
                n = max(total or 0, max(d) if d else 0)
                src = "\n".join(d.get(k, "") for k in range(1, n + 1)) + ("\n" if n else "")
                kind = "nonpy"
            held = None
            if kind in ("exact", "filled") and (withheld or {}).get(path):
                # only lines the file has blank: in a union of worlds another one may show the text
                has = set(kept_lines) if kind == "filled" else set(range(1, (total or 0) + 1))
                held = sorted(k for k in set(withheld[path]) if k in has and d.get(k) == "") or None
            g.files[path] = GhostFile(path, src, kind, witnessed=len(d), total=total, kept=kept,
                                      module_gap=kind in ("filled", "init_stub") and module_gap,
                                      kept_lines=kept_lines if kind == "filled" else None, withheld=held,
                                      lost_lines=lost_lines if kind == "filled" else None)
        exists = {p for p in exists if not _misread(p)} - _listing_noise(exists)
        dirs = {os.path.dirname(p) for p in list(lines) + list(exists)}
        dirs |= {d2 for d in dirs | g.dirs for d2 in _parents(d)}
        # Version control, caches and package metadata are what an install or a run left in the
        # checkout a trace listed (egg-info files, bytecode), not the repository: the hooks take what
        # is there for whole, so an empty file made for such a name would stand in for what the
        # install wrote, silently (importlib.metadata finding no entry points)
        for path in exists:
            if path in g.files or path in dirs or _checkout_state(path):
                continue
            if not path.endswith(".py"):
                base = os.path.basename(path)
                if "." in base.lstrip("."):
                    # known to exist, never shown: present (so existence checks agree with the real
                    # repository) and empty, and reading it is logged as a data gap. It may be a
                    # directory (changelog.d, conda.recipe): listing it is logged too
                    g.files[path] = GhostFile(path, "", "nonpy", witnessed=0, total=None, name_only=True)
                continue
            if path.endswith("__init__.py"):
                # known to exist, never seen: running it is logged (INIT_STUB_SRC), and its names are
                # unknown (re-exports, __all__, __version__), so lookups of names it lacks are logged
                # like a partial module's
                g.files[path] = GhostFile(path, INIT_STUB_SRC, "init_stub", module_gap=True)
            else:
                g.files[path] = GhostFile(path, STUB_SRC, "stub")
        for path in files_exist:
            if path in g.files or path in dirs or _checkout_state(path):
                continue
            if path.endswith("__init__.py"):
                # (a footprint discloses one whose source has no statements as lines: known empty)
                g.files[path] = GhostFile(path, INIT_STUB_SRC, "init_stub", module_gap=True)
            elif path.endswith(".py"):
                g.files[path] = GhostFile(path, STUB_SRC, "stub")
            else:
                g.files[path] = GhostFile(path, "", "nonpy", witnessed=0, total=None)
        # A name without an extension may be a file or a directory, so it is not made (nor is a
        # directory above only such names). Finding one missing at run time is a gap ("pathgap"),
        # not the real repository's answer, and so is finding a path missing below an open directory.
        made = set(g.files) | {d for p in g.files for d in _parents(os.path.dirname(p))}
        made |= {d2 for d in g.dirs for d2 in _parents(d)}
        g.unmade = {p for p in ((set(exists) | dirs) - made) | open_dirs if p and not _checkout_state(p)}
        # A directory known to exist that the build makes with nothing known below it (a verifier
        # footprint's dirs_exist: one its run probed, or one in a directory it listed) and that is not
        # known whole holds files in the real repository, since git tracks no empty directory, and the
        # reconstruction knows none of them. Like an open directory it is unmade: a path missing below
        # it is a gap, and so is a failed import below it, and it imports as a package whose
        # __init__.py is unknown (write_unknown_inits), not as an empty namespace package on which a
        # lookup (hasattr) logs nothing. Test directories are copied whole.
        below = {d for p in list(g.files) + list(whole) for d in _parents(os.path.dirname(p))}
        g.unmade |= {d for d in g.dirs - below - g.complete_dirs
                     if d and d != "." and not _checkout_state(d)
                     and not any(x in ("tests", "test", "testing") for x in d.split("/"))}
        # what the repository lacks, as far as nothing the world shows is there (only the topmost)
        shown = {d for p in set(g.files) | g.dirs | g.unmade | set(whole) for d in _parents(p)}
        absent = {os.path.normpath(p) for p in known_absent if p and not os.path.isabs(p)}
        absent = {p for p in absent if p != "." and not p.startswith("..") and p not in shown
                  and not _checkout_state(p) and not through_file(p, set(g.files) | set(whole))}
        g.known_absent = {p for p in absent if not any(d in absent for d in _parents(os.path.dirname(p)))}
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
        with open(os.path.join(root, UNMADE_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p in sorted(self.unmade)))
        with open(os.path.join(root, KNOWN_ABSENT_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p in sorted(self.known_absent)))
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
        with open(os.path.join(root, NAME_ONLY_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p, gf in sorted(self.files.items()) if gf.name_only))
        # data the ghost has only in part, including reconstructed modules (read as text, they
        # are not the real source)
        partial_data = sorted(p for p, gf in self.files.items()
                              if (gf.kind == "nonpy" and (gf.total is None or gf.witnessed < gf.total))
                              or (p.endswith(".py") and gf.kind in ("filled", "stub", "init_stub")) or gf.withheld)
        with open(os.path.join(root, PARTIAL_DATA_MANIFEST), "w") as fh:
            fh.write("".join(p + "\n" for p in partial_data))
        known = {p: _known_entry(gf.kept_lines, gf.total, gf.lost_lines)
                 for p, gf in self.files.items() if gf.kind == "filled" and gf.kept_lines is not None}
        for p, gf in self.files.items():
            if gf.withheld:  # an exact file's entry has no "kept"
                known.setdefault(p, {"total": gf.total})["withheld"] = gf.withheld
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


def _manifest_set(root: str, name: str) -> set[str]:
    try:
        with open(os.path.join(root, name)) as fh:
            return {ln.rstrip("\n") for ln in fh if ln.strip()}
    except OSError:
        return set()


def _lacked(path: str, lacked: Container[str]) -> bool:
    """Whether ``path`` is at or below one of ``lacked`` (KNOWN_ABSENT_MANIFEST's paths)."""
    return any(d in lacked for d in _parents(path))


def write_unknown_inits(root: str, absent: Iterable[str] = ()) -> list[str]:
    """List the package directories under ``root`` that hold Python files but no ``__init__.py``,
    in UNKNOWN_INIT_MANIFEST. Call it once every file of a reconstruction is in place, and only when
    the file list is not known to be complete: such a directory imports as a namespace package,
    but the real one may have an ``__init__.py`` with re-exports the reconstruction never saw, so
    names it lacks are logged (see the import hooks). Test directories are copied whole and the
    top-level ``src`` directory is an import root, not a package. ``absent``: directories known
    to have no ``__init__.py``, recorded in NOINIT_MANIFEST so that a patch writing in one does not
    list it either (``apply_patch_edits``).

    A directory whose entries are unknown (in UNMADE_MANIFEST, which the reconstruction's ``write``
    has written: an open directory, which an owner's listing named, or a path known only to exist
    that a file copied in below it made) may hold Python files the reconstruction never saw, and
    imports as an empty namespace package: it is listed too, whether or not it holds any. Unlisted,
    a lookup on it (``hasattr``, its ``__file__``) would log nothing where the real package may
    define the name. Not one whose ``__init__.py`` the repository is known to lack
    (KNOWN_ABSENT_MANIFEST, at or above it), nor one known whole (COMPLETE_DIRS_MANIFEST): a listing
    showed every entry, and an ``__init__.py`` among them would be here. Importing one that is
    listed is logged, as what the real file does there is unknown.

    Every other directory whose ``__init__.py`` is unknown in the same way, one that holds no
    Python file at or below it (data, templates) and the top-level ``src``, is listed in
    UNKNOWN_INIT_IMPORT_MANIFEST: nothing takes it for a package unless a run imports it as one,
    which runs the real file, so that import is logged, and so is what is asked of the package
    then; a probe of the file is not, as a probe of any Python file the reconstruction does not
    know to exist is not (a walk for packages would log every data directory)."""
    absent = {a.strip("/") for a in absent}
    try:
        with open(os.path.join(root, UNMADE_MANIFEST)) as fh:
            unknown = {ln.rstrip("\n").strip("/").replace("/", os.sep) for ln in fh if ln.strip()}
    except OSError:
        unknown = set()
    try:
        with open(os.path.join(root, COMPLETE_DIRS_MANIFEST)) as fh:
            whole = {ln.rstrip("\n").strip("/").replace("/", os.sep) for ln in fh if ln.strip()}
    except OSError:
        whole = set()
    lacked = _manifest_set(root, KNOWN_ABSENT_MANIFEST)

    def known(d: str) -> bool:
        """Whether it is known if ``d`` has an __init__.py: it is here, or known not to be."""
        return (d in absent or d in whole or os.path.exists(os.path.join(root, d, "__init__.py"))
                or _lacked(d.replace(os.sep, "/") + "/__init__.py", lacked))

    found = set()
    walked = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(x for x in dns if not x.startswith(".") and x != "__pycache__"
                        and x not in ("tests", "test", "testing"))
        rel = os.path.relpath(dp, root)
        if rel == ".":
            continue
        walked.append(rel)
        if not (rel in unknown or any(f.endswith(".py") for f in fns)):
            continue
        parts = rel.split(os.sep)
        for k in range(len(parts), 0, -1):  # the directory and every package above it
            d = os.sep.join(parts[:k])
            if d == "src" or known(d):
                continue
            found.add(d)
    out = sorted(found)
    with open(os.path.join(root, UNKNOWN_INIT_MANIFEST), "w") as fh:
        fh.write("".join(x + "\n" for x in out))
    with open(os.path.join(root, UNKNOWN_INIT_IMPORT_MANIFEST), "w") as fh:
        fh.write("".join(x + "\n" for x in sorted(walked) if x not in found and not known(x)))
    # kept, so that a patch applied to the reconstruction (apply_patch_edits) does not list them
    # either when it writes in one
    noinit = os.path.join(root, NOINIT_MANIFEST)
    if absent:
        with open(noinit, "w") as fh:
            fh.write("".join(x + "\n" for x in sorted(absent) if x))
    elif os.path.exists(noinit):
        os.remove(noinit)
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
    """{old_path: {'path', 'new', 'deleted', 'hunks': [(old_start, old_len, [(op, text)])]}}, and
    where a part has them: 'binary' ("git" for a GIT binary patch part, "plain" for a 'Binary files
    ... differ' line), 'copy' (a copy part: copy from / copy to), 'mode' (the mode a 'new file mode'
    or 'new mode' line gives it), 'index_mode' (the mode on its 'index' line: the file's, which the
    part leaves as it is), 'old_nonl' / 'new_nonl' (the old / new file's last line has no newline:
    a '\\ No newline at end of file' line follows it), and 'bad': why the part cannot be read here
    (a header whose paths git quoted, one that ends in CR, or a second part with the same old path).

    Unlike :func:`split_patch`, each hunk keeps its operations, so a patch can be applied as
    *edits only*: context lines are taken from the target file, not from the patch. Applying a
    patch written against the real file to a ghost must not smuggle the patch's context lines
    (real code the ghost never witnessed) into the ghost."""
    out: dict[str, dict] = {}
    cur = None
    rem_old = rem_new = 0
    for ln in (patch or "").split("\n"):
        if ln.startswith("diff --git "):
            m = FILE_RE.match(ln)
            key = m.group(1) if m else ln
            cur = {"new": False, "deleted": False, "hunks": [], "path": m.group(2) if m else ln}
            if not m:
                # git quotes a path with a byte outside ASCII ("a/caf\303\251.txt"): read as no part,
                # its lines would go to the part before it
                cur["bad"] = "a header whose paths are not read here (git quoted them)"
            elif ln.endswith("\r"):
                cur["bad"] = "a header that ends in CR (GNU patch strips the CR of every line then)"
            elif key in out:
                # two parts from one old path: a copy and a change of its source (git diff -C), or a
                # file and a link that replaces it; keyed by old path, one would hide the other
                cur["bad"] = "a second part with the same old path"
            out[key] = cur
            rem_old = rem_new = 0
            continue
        if cur is None:
            continue
        if ln.startswith("\\"):
            # '\ No newline at end of file', after the last line of the old file ('-'), of the new
            # one ('+') or of both (a context line)
            ops = cur["hunks"][-1][2] if cur["hunks"] else []
            if ops:
                if ops[-1][0] != "+":
                    cur["old_nonl"] = True
                if ops[-1][0] != "-":
                    cur["new_nonl"] = True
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
                cur["mode"] = ln.split()[-1]
            elif ln.startswith("deleted file mode"):
                cur["deleted"] = True
            elif ln.startswith("new mode "):
                cur["mode"] = ln.split()[-1]
            elif ln.startswith("index ") and len(ln.split()) == 3:
                cur["index_mode"] = ln.split()[-1]
            elif ln.startswith("GIT binary patch"):
                cur["binary"] = "git"  # the patch's bytes, which git apply writes
            elif ln.startswith("Binary files "):
                cur["binary"] = "plain"  # no bytes: git apply refuses it, GNU patch takes it
            elif ln.startswith("copy from "):
                cur["copy"] = True  # the source stays (git diff -C)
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


def apply_edits(text: str, hunks: list[tuple[int, int, list[tuple[str, str]]]],
                old_nonl: bool = False, new_nonl: bool = False) -> str:
    """Apply hunks by position as edits only: removed lines are deleted and added lines inserted
    at the positions the hunk names; the target's own lines stand in for context lines. The result
    ends as the patch says the new file ends: with no newline after its last line (``new_nonl``),
    with one where the old file had none (``old_nonl``), and otherwise as ``text`` ends."""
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
    if not lines:
        return ""
    return "\n".join(lines) + ("" if new_nonl else "\n" if old_nonl or trailing else "")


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


def _known_entry(kept: list, total: Optional[int], lost: Optional[dict]) -> dict:
    """A filled file's KNOWN_SIDECAR entry: the witnessed lines it has verbatim, its length, and
    the text of the witnessed definition lines the build gave up."""
    out = {"kept": kept, "total": total}
    if lost:
        out["lost"] = {str(k): t for k, t in sorted(lost.items())}
    return out


class PatchFailed(Exception):
    """A patch that cannot be applied to a reconstruction as it stands. ``path`` is the patch's
    path that failed. What was applied before it stays, so the tree is not the patched program
    and no verdict may come from a run of it (``runner.SIGNAL_CORE``'s "patchfail")."""

    def __init__(self, path: str, why: str):
        super().__init__(f"{path}: {why}")
        self.path = path


def _is_exec(path: str) -> bool:
    """Whether ``path`` is a regular file (not a link) with an execute bit."""
    try:
        m = os.lstat(path).st_mode
    except OSError:
        return False
    return m & 0o170000 == 0o100000 and bool(m & 0o111)


def _set_exec(path: str, on: bool) -> None:
    """Make a regular file executable or not, as git makes one: an execute bit where a read bit is,
    or none; the other bits as the file was made. Anything else (a link, a directory) is left."""
    try:
        m = os.lstat(path).st_mode
    except OSError:
        return
    if m & 0o170000 != 0o100000:
        return
    m &= 0o7777
    os.chmod(path, (m | ((m & 0o444) >> 2)) if on else (m & ~0o111))


def apply_patch_edits(root: str, patch: str, skip: frozenset = frozenset()) -> list[str]:
    """Apply a unified diff to a directory as positional edits. Returns the paths it wrote.

    For a ghost file whose witnessed lines are recorded in KNOWN_SIDECAR the patch is applied to
    that knowledge and the file is rebuilt, so the gap filler sees the patched structure: a patch
    that turns a statement into an ``if`` header gets an indented body under it, instead of the
    filler lines that were guessed for the unpatched file.

    A directory the patch writes in must be one in the real repository for the patch to apply
    there: a path the reconstruction holds as a name known only to exist (NAME_ONLY_MANIFEST,
    written empty) or does not make (UNMADE_MANIFEST) becomes a directory. What else it holds is
    unknown, as in any directory whose entries are unknown: it is not whole (listing it is logged
    as a gap, dirgap), and it stays in UNMADE_MANIFEST, or is put there, so that finding another of
    its entries missing, or an import failing below it, is a gap too (pathgap). What the patch
    wrote there is present; a path it deletes or renames away, there or anywhere, is missing from
    the patched repository too (REMOVED_MANIFEST), so a probe or a read that finds it missing is no
    gap. Such a directory, and the package of a module the patch puts below one, is a package whose
    __init__.py is unknown (UNKNOWN_INIT_MANIFEST: a name it lacks logs undef, its file nsinit),
    unless known to have none (NOINIT_MANIFEST). A directory known whole stays whole. Each
    directory above a path the patch deletes or renames away that holds nothing here (bytecode
    caches aside), and a name known only to exist that the patch shows to be a directory, is
    removed and unmade, known whole or not: git apply removes a directory it empties, but the real
    one may hold what the reconstruction never saw, or bytecode the install compiled there. The
    directory above it is no longer whole. Unless it was known whole, it stays a package whose
    __init__.py is unknown (unless the patch removed that file, or it is known to have none): a
    file the run restores below it (the test patch's) brings it back.
    A binary part with no data ('Binary files ... differ'), which git apply refuses, is taken as GNU
    patch takes it: a file it creates is made empty where nothing is there, one it renames is moved
    with its bytes (over a file that is there), one it changes is left as it is. A rename that
    changes nothing moves the file, with what is known of it; an edit keeps the bytes of the lines
    it does not touch, and ends the file as the patch ends it ('\\ No newline at end of file'). A
    file keeps its execute bit through a rename, and takes the one a 'new file mode' or 'new mode'
    line gives it.
    A file the patch creates must be missing there, or empty: one the reconstruction holds empty
    or as a stub (known only to exist) is replaced. Any part of the patch that cannot be made
    raises PatchFailed: a file the reconstruction knows where the patch needs a directory, one
    whose text it knows (or a link) where the patch creates a file, a directory where it creates
    or edits one, binary data (GIT binary patch: git apply writes bytes not decoded here), a copy
    part (git apply keeps its source), a link or a submodule (mode 120000 or 160000) the patch
    makes or changes, a rename between a path in ``skip`` (the test patch's, which the run restores)
    and one outside it, and a part that cannot be read here: a header whose paths git quoted (a
    byte outside ASCII), one that ends in CR (GNU patch strips every line's CR then), or a second
    part from the same old path."""
    at: list[str] = []  # the patch's paths, as each is applied
    try:
        return _apply_patch_edits(root, patch, skip, at)
    except PatchFailed:
        raise
    except Exception as ex:
        raise PatchFailed(at[-1] if at else "", f"{type(ex).__name__}: {ex}") from ex


def _apply_patch_edits(root: str, patch: str, skip: frozenset, at: list[str]) -> list[str]:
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
    partial0: Optional[set] = None

    def get_partial() -> set:
        nonlocal partial, partial0
        if partial is None:
            partial = _manifest_set(root, PARTIAL_MANIFEST)
            partial0 = set(partial)
        return partial

    manifests = (PARTIAL_DATA_MANIFEST, UNMADE_MANIFEST, NAME_ONLY_MANIFEST, COMPLETE_DIRS_MANIFEST,
                 UNKNOWN_INIT_MANIFEST, REMOVED_MANIFEST, UNKNOWN_INIT_IMPORT_MANIFEST)
    sets = []
    for name in manifests:
        try:
            with open(os.path.join(root, name)) as fh:
                sets.append({ln.rstrip("\n") for ln in fh if ln.strip()})
        except OSError:
            sets.append(set())
    before = [set(s) for s in sets]
    pdata, unmade, name_only, complete, nsdirs, removed, nsimport = sets
    whole0 = before[3]  # known whole before the patch: whether each holds an __init__.py is known
    opened: set[str] = set()  # directories the patch writes in whose entries are unknown
    lacked = _manifest_set(root, KNOWN_ABSENT_MANIFEST)
    try:
        with open(os.path.join(root, NOINIT_MANIFEST)) as fh:
            noinit = {ln.rstrip("\n").strip("/") for ln in fh if ln.strip()}
    except OSError:
        noinit = set()

    def ns_ok(d: str) -> bool:
        """Whether a package directory ``d`` without an __init__.py here is one whose __init__.py
        is unknown, as write_unknown_inits lists them: not the top-level src, nor one known to have
        none (or known whole before the patch), nor one in a hidden or test directory or a bytecode
        cache."""
        return (d != "src" and d not in noinit and d not in whole0 and not _lacked(d + "/__init__.py", lacked)
                and not any(x.startswith(".") or x in ("__pycache__", "tests", "test", "testing")
                            for x in d.split("/")))

    def creatable(rel: str) -> None:
        """A part that creates ``rel`` applies in the real checkout only where nothing is there or
        an empty file is (git apply refuses any; patch, the usual fallback, rejects the hunk
        unless the file is empty). A file the reconstruction has there with text it knows (not
        written empty, nor a stub) is taken to be in the real checkout too: an install's output
        is; one an agent made, which a trace showed, is not, and costs a verdict."""
        full = os.path.join(root, rel)
        if os.path.islink(full):
            raise PatchFailed(rel, "the patch creates it, and it is there, a link")
        if not os.path.isfile(full):
            return  # missing, or a directory, which writing it fails on
        n = os.path.getsize(full)
        if n in (len(STUB_SRC), len(INIT_STUB_SRC)):
            with open(full, encoding="utf-8", errors="surrogateescape") as fh:
                if fh.read() in (STUB_SRC, INIT_STUB_SRC):
                    return
        if n:
            raise PatchFailed(rel, "the patch creates it, and it is there, not empty")

    def make_dirs(rel: str) -> None:
        """Make the directories ``rel`` is in. Each is one in the real repository if the patch
        applies there: one the reconstruction holds as a name known only to exist, or does not
        make, becomes a directory whose other entries are unknown (``opened``). It is unmade, as
        an open directory is: the hooks take a path missing below it for a gap unless it is there
        (what the patch writes) or the directory is whole (``_ghost_unmade_at``), or the patch
        removed it (``removed``: the real one lacks it too). One known whole (``complete``) stays
        whole: what it lacks the real one lacks too, and what the patch writes there is known."""
        parts = rel.split("/")
        for i in range(1, len(parts)):
            d = "/".join(parts[:i])
            full = os.path.join(root, d)
            if os.path.lexists(full) and not os.path.isdir(full):
                if d not in name_only:
                    raise PatchFailed(rel, d + " is a file")
                os.remove(full)
            elif d not in unmade:
                continue
            elif d in complete:
                unmade.discard(d)
                continue
            for s in (pdata, name_only, complete):
                s.discard(d)
            # it stays unmade (or, a name known only to exist, becomes so): dropped, a caught
            # import of a module the real directory holds, or a probe of a file there, logged
            # nothing at the main tier once the patch had written in it
            unmade.add(d)
            opened.add(d)
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)

    facts_path = os.path.join(root, FACTS_MANIFEST)
    facts_all: dict = {}
    if os.path.exists(facts_path):
        try:
            with open(facts_path) as fh:
                facts_all = json.load(fh)
        except (OSError, ValueError):
            facts_all = {}
    facts0 = json.dumps(facts_all, sort_keys=True)
    parts = split_patch_ops(patch)
    for old_path, info in parts.items():
        if info.get("bad"):
            # which paths it names, and so whether they are test-patch paths, is not known
            raise PatchFailed(info["path"], info["bad"])
        if (info["path"] in skip) != (old_path in skip):
            # git apply moves the file, and the run then restores the test-patch side only
            raise PatchFailed(info["path"], "a rename to or from a test-patch path is not applied here")
        if info["path"] in skip:
            continue
        at.append(info["path"])
        if info.get("copy"):
            # git apply and GNU patch keep a copy's source; taken for a rename, it would be gone
            raise PatchFailed(info["path"], "a copy part (copy from, copy to) is not applied here")
        if info.get("binary") == "git":
            # git apply writes the part's bytes (GNU patch refuses the part, so a patch the real
            # checkout took with one went through git apply): they are not decoded here
            raise PatchFailed(info["path"], "binary data (GIT binary patch) is not applied here")
        kind = info.get("mode") or info.get("index_mode")
        if kind in ("120000", "160000") and not info["deleted"]:
            # a link's text is where it points, a submodule's a commit: edited as a file's, it would
            # be written through the link
            raise PatchFailed(info["path"], f"a link or a submodule (mode {kind}) is not applied here")
        if info["new"] and not info.get("binary"):  # patch takes a binary part over any file
            creatable(info["path"])
        if info["deleted"] or info["path"] != old_path:
            unmade.discard(old_path)  # the patched repository lacks it too
            removed.add(old_path)
        src = os.path.join(root, old_path)
        dst = os.path.join(root, info["path"])
        if info.get("binary"):
            # A 'Binary files ... differ' part has no bytes: git apply refuses the whole patch, and
            # GNU patch, with which the real checkout then takes it, leaves a file it changes as it
            # is, moves one it renames (its bytes unchanged), creates one it adds where nothing is
            # there, empty (and leaves one that is there), and refuses a deletion (the checkout
            # cannot take the patch, which is not graded then). The same is done here.
            if info["deleted"]:
                if os.path.lexists(src) and not os.path.isdir(src):
                    os.remove(src)
                pdata.discard(old_path)
                name_only.discard(old_path)
            elif info["path"] != old_path:
                if os.path.islink(src) or not os.path.isfile(src):
                    raise PatchFailed(info["path"], "a binary rename of a file the reconstruction lacks")
                if os.path.isdir(dst) and not os.path.islink(dst):
                    raise PatchFailed(info["path"], "a binary rename onto a directory")
                unknown = old_path in pdata or old_path in name_only
                make_dirs(info["path"])
                os.replace(src, dst)  # GNU patch moves it over a file that is there
                side.pop(info["path"], None)
                facts_all.pop(info["path"], None)
                for x in (pdata, name_only):
                    x.discard(old_path)
                    x.discard(info["path"])
                if unknown:
                    pdata.add(info["path"])  # bytes unknown here, as before the move
                unmade.discard(info["path"])
                wrote.append(info["path"])
            elif info["new"] and not os.path.lexists(dst):
                make_dirs(info["path"])
                open(dst, "wb").close()  # what GNU patch writes: exact
                for x in (unmade, name_only, pdata):
                    x.discard(info["path"])
                wrote.append(info["path"])
            continue
        entry = side.pop(old_path, None)
        f_old = facts_all.pop(old_path, None)
        if info["deleted"]:
            if os.path.lexists(dst):  # a link too, wherever it points
                os.remove(dst)
            pdata.discard(old_path)
            name_only.discard(old_path)
            continue
        if (not info["hunks"] and not info["new"] and info["path"] == old_path
                and os.path.lexists(src) and not os.path.isdir(src)):
            # nothing to edit (its mode alone changes): it stays as it is, with what is known of it
            if entry is not None:
                side[old_path] = entry
            if f_old is not None:
                facts_all[old_path] = f_old
            wrote.append(info["path"])
            continue
        if (info["path"] != old_path and not info["hunks"] and not info["new"]
                and os.path.lexists(src) and not os.path.isdir(src)):
            # a rename that changes nothing: git apply moves the file, bytes and all, and so does
            # this, with what the reconstruction knows of it (the lines it kept, its static facts,
            # whether it is partial)
            creatable(info["path"])
            make_dirs(info["path"])
            if os.path.lexists(dst):
                os.remove(dst)
            os.replace(src, dst)
            if entry is not None:
                side[info["path"]] = entry
            if f_old is not None:
                facts_all[info["path"]] = f_old
            if old_path in get_partial():
                partial.discard(old_path)
                partial.add(info["path"])
            if old_path in pdata or old_path in name_only:
                pdata.add(info["path"])  # a name known only to exist is in pdata already
            for x in (pdata, name_only):
                x.discard(old_path)
            unmade.discard(info["path"])
            wrote.append(info["path"])
            continue
        if entry is not None and "kept" not in entry:
            # all of its code known, comments withheld: edited as text below, the lines carried
            origin = line_origins(entry.get("total") or 0, info["hunks"])
            held = set(entry.get("withheld", ()))
            held = [i + 1 for i, o in enumerate(origin) if o in held]
            if held:
                side[info["path"]] = {"total": len(origin), "withheld": held}
            else:
                pdata.discard(old_path)
            continue
        if entry is not None and info["hunks"] and os.path.exists(src):
            with open(src, encoding="utf-8", errors="surrogateescape") as fh:
                glines = fh.read().split("\n")
            total = entry.get("total") or len(glines)
            known = {k: glines[k - 1] for k in entry["kept"] if 1 <= k <= len(glines)}
            # the definitions the build gave up are witnessed too: the rebuild may keep them, and
            # if not, stands in for them again
            known.update({int(k): t for k, t in entry.get("lost", {}).items() if 1 <= int(k) <= total})
            new_known, new_total = edit_known(known, total, info["hunks"])
            f_new = remap_facts(f_old, total, info["hunks"]) if f_old is not None else None
            built, kind = (build_python_file(new_known, new_total, (f_new or {}).get("indent"))
                           if new_known else (None, "stub"))
            if built is not None:
                xbit = old_path != info["path"] and _is_exec(src)  # git apply keeps the mode
                if old_path != info["path"] and os.path.lexists(src):
                    os.remove(src)
                make_dirs(info["path"])
                with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
                    fh.write(built)
                if xbit:
                    _set_exec(dst, True)
                has = set(build_python_file.last_kept_lines or ()) if kind == "filled" else None
                held = set(entry.get("withheld", ()))
                held = [i + 1 for i, o in enumerate(line_origins(total, info["hunks"]))
                        if o in held and (has is None or i + 1 in has)]
                if kind == "filled":
                    side[info["path"]] = _known_entry(build_python_file.last_kept_lines, new_total,
                                                      build_python_file.last_lost)
                    if f_new is not None:
                        # what the lines the patch added and the rebuild lacks may bind (remap_facts)
                        lacking = {i + 1 for i, o in enumerate(line_origins(total, info["hunks"]))
                                   if o is None and i + 1 not in has}
                        facts_all[info["path"]] = (remap_facts(f_old, total, info["hunks"], lacking)
                                                   if lacking else f_new)
                if held:
                    side.setdefault(info["path"], {"total": new_total})["withheld"] = held
                get_partial().discard(old_path)
                if kind == "filled" and build_python_file.last_module_gap:
                    partial.add(info["path"])
                pdata.discard(old_path)
                if kind == "filled" or held:
                    pdata.add(info["path"])
                wrote.append(info["path"])
                continue
    for old_path, info in parts.items():
        if (info["path"] in skip or old_path in skip or info["path"] in wrote or info["deleted"]
                or info.get("binary")):
            continue
        at.append(info["path"])
        dst = os.path.join(root, info["path"])
        src = os.path.join(root, old_path)
        fragment = False
        if info["new"] or not os.path.exists(src):
            text = None if (not info["new"] and dst.endswith(".py")) else ""
            # edits to a data file the reconstruction never had only produce a fragment of it
            fragment = not info["new"]
        else:
            # as git apply does, the bytes of what the patch does not touch are kept (a CR too)
            with open(src, encoding="utf-8", errors="surrogateescape", newline="") as fh:
                text = fh.read()
        if text is None or (text in (STUB_SRC, INIT_STUB_SRC) and dst.endswith(".py")):
            # a patch to a module the reconstruction never saw: it stays unknown (and loud), since
            # positional edits on a stub would only produce a fragment of the real file (one of an
            # __init__.py would run the patch's lines and none of the file's, with nothing logged)
            new = text or STUB_SRC
            fragment = True
        else:
            new = (apply_edits(text, info["hunks"], info.get("old_nonl", False), info.get("new_nonl", False))
                   if info["hunks"] else text)
        xbit = old_path != info["path"] and _is_exec(src)  # git apply keeps the mode
        if old_path != info["path"] and os.path.lexists(src):
            os.remove(src)
        make_dirs(info["path"])
        with open(dst, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.write(new)
        if xbit:
            _set_exec(dst, True)
        unmade.discard(info["path"])
        name_only.difference_update((old_path, info["path"]))  # gone, or a file whatever it holds
        if info["new"]:
            pdata.discard(info["path"])  # it replaced one known only to exist: its text is the patch's
        elif fragment or old_path in pdata:
            pdata.discard(old_path)
            pdata.add(info["path"])
        if (info["new"] or old_path != info["path"]) and old_path in get_partial():
            # a module whose top-level code is incomplete stays so where the patch moves it; one the
            # patch creates (over a stub) is the patch's text
            partial.discard(old_path)
            if not info["new"]:
                partial.add(info["path"])
        wrote.append(info["path"])
    # what the patch deleted or renamed away is missing from the patched repository too, unless the
    # patch puts something there: the hooks take a probe or a read of it that finds it missing for
    # no gap (_ghost_absent), as the real run finds it missing too
    removed.difference_update(info["path"] for info in parts.values() if not info["deleted"])
    # A directory the patch leaves empty is gone from the real checkout: git apply (and GNU patch)
    # remove it, and each directory above it that it leaves empty. But the real one may hold what
    # the reconstruction does not: entries it never saw, or bytecode the install compiled there (a
    # setup.py that imports its own package; the regimes do not copy it). So each directory above a
    # path the patch deleted or renamed away that holds nothing here (bytecode caches aside) is
    # removed and unmade, known whole or not: whether the real one is there is a gap (pathgap). So
    # is such a directory that the reconstruction never made, and a name known only to exist (written
    # empty) that the patch shows to be a directory. The directory above each of them may or may not
    # list it, so it is not whole: listing it is a gap (dirgap). Left in place, the directory would
    # exist where the real one may not, and import as an empty namespace package, with nothing
    # logged; or, known whole, it would be gone where install bytecode keeps the real one.
    above = set()
    for old_path, info in parts.items():
        if (old_path in skip or info["path"] in skip
                or not (info["deleted"] or info["path"] != old_path)):
            continue
        d = os.path.dirname(old_path)
        while d:
            above.add(d)
            d = os.path.dirname(d)
    # what was known whole before the pass: removing a directory below one takes the one above out
    # of ``complete``, though what it held is still known (a parent the patch empties too)
    complete0 = set(complete)
    for d in sorted(above, key=lambda x: (-x.count("/"), x)):
        full = os.path.join(root, d)
        if os.path.islink(full):
            continue
        if os.path.isdir(full):
            if any(e != "__pycache__" for e in os.listdir(full)):
                continue
            shutil.rmtree(full)
        elif os.path.lexists(full):
            if d not in name_only:
                raise PatchFailed(d, "the patch removes a path below it, and it is a file here")
            os.remove(full)
        whole = d in complete0
        unmade.add(d)
        for x in (complete, name_only, pdata, removed):
            x.discard(d)
        complete.discard(os.path.dirname(d) or ".")
        # A file the run puts below it (the test patch's, which dyn_run restores) brings it back: as
        # any directory whose entries are unknown, it is then a package whose __init__.py is unknown,
        # on which a lookup logs undef (left out, it imports as an empty namespace package with nothing
        # logged). Not one known whole (what it held is known: no __init__.py, or one the patch removed),
        # nor one whose __init__.py the patch removed or that is known to have none.
        if not whole and ns_ok(d) and d + "/__init__.py" not in removed:
            nsdirs.add(d)
        else:
            nsdirs.discard(d)
    # A directory the patch writes in whose entries are unknown (``opened``), and each package above
    # it, may have an __init__.py the reconstruction never saw: it is listed as write_unknown_inits
    # lists an unmade directory, whatever the patch put there (a data file alone makes it an empty
    # namespace package, on which a lookup would log nothing), and so is the package of a module the
    # patch puts below one. Not one known to have none (NOINIT_MANIFEST): write_unknown_inits left it
    # out, and a patch must not bring back the stand-in an owner's answer removed.
    chains = [o.split("/") for o in opened]
    chains += [p.split("/")[:-1] for p in wrote
               if p.endswith(".py") and any(p.startswith(o + "/") for o in opened)]
    for chain in chains:
        if any(x.startswith(".") or x in ("__pycache__", "tests", "test", "testing") for x in chain):
            continue
        for k in range(len(chain), 0, -1):
            d = "/".join(chain[:k])
            if (ns_ok(d) and os.path.isdir(os.path.join(root, d))
                    and not os.path.exists(os.path.join(root, d, "__init__.py"))):
                nsdirs.add(d)
    # one whose __init__.py the patch removed has none in the patched repository either: it imports
    # as a namespace package there too
    nsdirs.difference_update([d for d in nsdirs if d + "/__init__.py" in removed])
    nsimport.difference_update([d for d in nsimport if d + "/__init__.py" in removed])
    # the mode a part gives its file ('new file mode', 'new mode'), as git apply and GNU patch set it:
    # executable or not (a mode on an 'index' line is the file's own, which both keep)
    for old_path, info in parts.items():
        mode = info.get("mode")
        if mode not in ("100644", "100755") or info["deleted"] or info["path"] in skip:
            continue
        _set_exec(os.path.join(root, info["path"]), mode == "100755")
    if os.path.exists(side_path):
        with open(side_path, "w") as fh:
            json.dump(side, fh)
    if partial is not None and partial != partial0:
        with open(partial_path, "w") as fh:
            fh.write("".join(p + "\n" for p in sorted(partial)))
    for name, s, s0 in zip(manifests, sets, before):
        if s != s0:
            with open(os.path.join(root, name), "w") as fh:
                fh.write("".join(p + "\n" for p in sorted(s)))
    if json.dumps(facts_all, sort_keys=True) != facts0:
        with open(facts_path, "w") as fh:
            json.dump(facts_all, fh)
    return wrote


def remap_facts(facts: dict, n_old: int, hunks: list[tuple[int, int, list[tuple[str, str]]]],
                lacking: Container[int] = ()) -> dict:
    """A file's static facts carried through a patch: every line renumbered for the patched file;
    a fact whose line the patch removed is dropped (the patch's own lines are visible, so the
    reconstruction sees what it put there), and a definition whose header the patch rewrote loses
    what its header decides. ``patched`` lists the lines the patch added: the loader never
    overrides them.

    The lines left of such a definition's body are still in the def or class whose line the patch
    put in place of the header, the last one as deep as the header among the lines it added there:
    that one is listed (``rewritten``) with its kind, name and the body's span, and for a class the
    body's names, effects and where, for the loader to tell which def or class each witnessed line
    runs in. Where the patch put no such line there, which def or class those lines are in is
    unknown (``unplaced``: their first and last line), and a lookup of a name of such a class is
    logged (``unsure``: names the loader cannot place, ``*`` for any).

    Where a line sits (``where``) is kept only if the patch changed nothing between the outermost
    statement around it and the line itself: an added ``else:`` moves the unchanged lines after it
    into another branch. Without it the loader treats a hidden line as top level, and a witnessed
    one in a branch as out of place, which is safe.

    ``lacking``: the lines the patch added that the reconstruction does not have (put after a hidden
    line, they join its gap). Each is a hidden line of the patched file, and may bind any name it
    mentions: those names are ``unsure`` too (``*`` if it imports one). A module or class name
    whose binding the patch rewrote there (a line that bound it is gone, and a line the patch put
    in its place that the reconstruction lacks mentions it) is bound on that line.

    The indentation profile holds past the patch's first edit no more (an edit may open or close a
    bracket or string around the lines after it); ``widths`` gives the width of each line the patch
    added, -1 for a blank or comment line: a statement that starts on it starts there, which tells
    the loader whether such a line the reconstruction lacks can end a def or class above it. It
    gives the width of each def or class line of the facts too, which the scopes hold to be one
    there as well."""
    origin = line_origins(n_old, hunks)
    new_of = {o: i + 1 for i, o in enumerate(origin) if o is not None}
    added = sorted(i + 1 for i, o in enumerate(origin) if o is None)
    put, gone = hunk_texts(hunks)
    run_of = {}  # base line the patch removed -> the patched-file lines it added in that place
    prev_o, prev_i = 0, -1
    for i, o in enumerate(origin + [n_old + 1]):
        if o is not None:
            for x in range(prev_o + 1, o):
                run_of[x] = range(prev_i + 2, i + 1)
            prev_o, prev_i = o, i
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

    def names(d: dict, hidden: bool = True) -> dict:
        # hidden: a lacking line that took the place of a binding of a name, and mentions it, binds
        # it (not for a function's locals: a name local in the reconstruction alone reads wrong)
        out = {}
        for n, xs in d.items():
            ys = ls(xs)
            if hidden:
                said = re.compile(r"\b%s\b" % re.escape(n))
                ys = sorted(set(ys) | {p for x in xs if x not in new_of for p in run_of.get(x, ())
                                       if p in lacking and said.search(put.get(p, ""))})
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
    widths = {str(new_of[int(k)]): w for k, w in facts.get("widths", {}).items() if int(k) in new_of}
    widths.update((str(p), _width(t) if _has_code(t) else -1) for p, t in put.items())
    unplaced = [[min(r), max(r)] for lo, hi in facts.get("unplaced", ()) for r in [ls(range(lo, hi + 1))] if r]
    unsure, rewritten = set(facts.get("unsure", ())), {}
    for p in lacking:
        t = put.get(p, "")
        unsure.update(x for x in re.findall(r"[^\W\d]\w*", t) if not keyword.iskeyword(x))
        if re.search(r"\bimport\s*\*", t):
            unsure.add("*")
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
            span = ls(range(a + 1, f.get("end", a) + 1))
            if not span:
                continue
            w = _width(gone[a]) if a in gone else None
            heads = [p for p in run_of.get(a, ()) if p in put and _DEF_NAME.match(put[p]) and _width(put[p]) == w]
            if heads and str(heads[-1]) not in rewritten:
                p, t = heads[-1], put[heads[-1]].lstrip()
                kind = "class" if t.startswith("class") else "async" if t.startswith("async") else "def"
                g = {"kind": kind, "name": _DEF_NAME.match(t).group(1), "end": max(span), "decorators": [],
                     "rewritten": True}
                if kind == f.get("kind") == "class":
                    g.update(names=names(f.get("names", {})), effects=ls(f.get("effects", [])),
                             where=where(f.get("where", {})))
                    if "annotations" in f:
                        g["annotations"] = ls(f["annotations"])
                rewritten[str(p)] = g
            else:
                unplaced.append([min(span), max(span)])
                if f.get("kind") == "class":
                    unsure.update(f.get("names", {}))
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
            g["locals"] = names(f.get("locals", {}), False)
        out["scopes"][str(new_of[a])] = g
        w = old_ind[a - 1] if old_ind is not None and len(old_ind) == n_old else None
        if isinstance(w, int) and w >= 0:  # remapped before, the facts' profile may not say (None)
            widths[str(new_of[a])] = w
    out["scopes"].update(rewritten)  # under lines the patch added: no other definition's line
    if widths:
        out["widths"] = widths
    if unplaced:
        out["unplaced"] = unplaced
    if unsure:
        out["unsure"] = sorted(unsure)
    return out


def hunk_texts(hunks: list[tuple[int, int, list[tuple[str, str]]]]) -> tuple[dict[int, str], dict[int, str]]:
    """The text of each line a patch adds, by its number in the patched file (as
    :func:`line_origins` numbers them), and of each line it removes, by its number in the base."""
    put: dict[int, str] = {}
    gone: dict[int, str] = {}
    off = 0
    for start, length, ops in sorted(hunks, key=lambda h: h[0]):
        o = start - 1 if length > 0 else start
        n = o + off
        for op, txt in ops:
            if op == "+":
                n += 1
                put[n] = txt
            elif op == "-":
                o += 1
                gone[o] = txt
            else:
                o, n = o + 1, n + 1
        off = n - o
    return put, gone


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
