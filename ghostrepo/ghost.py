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
import io
import os
import re
import tokenize
from dataclasses import dataclass, field
from typing import Optional

GAP_EXC = "__GhostGap__"
PRELUDE_NAME = "__ghost_gap__"


def _indent(s: str) -> str:
    return s[: len(s) - len(s.lstrip(" \t"))]


def _context(prefix: str) -> tuple[int, bool, list[tuple[int, str]]]:
    """Tokenizer state at the end of ``prefix``: (open bracket depth, inside a triple-quoted
    string, indentation stack as [(width, kind)] where kind is 'def', 'class' or 'other')."""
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


def _width(s: str) -> int:
    return len(_indent(s).expandtabs(8))


def _logical_last(lines: list[str]) -> Optional[str]:
    for ln in reversed(lines):
        st = ln.strip()
        if st and not st.startswith("#"):
            return ln
    return None


def _gap_fill(prev_lines: list[str], next_line: Optional[str], n: int, lineno: int) -> list[str]:
    """Fill ``n`` unwitnessed lines after ``prev_lines`` and before ``next_line``."""
    if n <= 0:
        return []
    prefix = "\n".join(prev_lines) + ("\n" if prev_lines else "")
    depth, in_str, stack = _context(prefix)
    if in_str or depth > 0:
        return [""] * n
    last = _logical_last(prev_lines)
    target = _width(next_line) if (next_line is not None and next_line.strip()) else None
    widths = [w for w, _ in stack]
    in_func = any(k == "def" for _, k in stack)

    def body(width: int, kind_in_func: bool, k0: int, count: int, need_stmt: bool) -> list[str]:
        sp = " " * width
        if kind_in_func:
            return [f"{sp}raise {GAP_EXC}({lineno + k0 + k})" for k in range(count)]
        out = [""] * count
        if need_stmt and count:
            out[0] = f"{sp}pass"
        return out

    # a decorator waiting for its def/class
    if last is not None and last.lstrip().startswith("@") and not last.rstrip().endswith(":"):
        sp = _indent(last)
        first = f"{sp}def __ghost_fn_{lineno}__(*a, **k): raise {GAP_EXC}({lineno})"
        return [first] + _gap_fill(prev_lines + [first], next_line, n - 1, lineno + 1)

    if last is not None and last.rstrip().endswith(":"):
        opener = last.lstrip()
        okind = "def" if opener.startswith(("def ", "async def ")) else ("class" if opener.startswith("class ") else "other")
        bw = target if (target is not None and target > _width(last)) else _width(last) + 4
        func = okind == "def" or (okind != "class" and in_func)
        return body(bw, func, 0, n, need_stmt=True)

    cur = widths[-1]
    if target is None or target <= cur:
        w = target if (target is not None and target in widths) else cur
        func = in_func if w > 0 else False
        if w < cur:
            # dedenting: are we still inside a function at width w?
            func = any(k == "def" and wd <= w for wd, k in stack[1:]) or any(
                k == "def" and wd < w for wd, k in stack)
        return body(w, func, 0, n, need_stmt=False)
    # the next witnessed line is deeper than any open block: its opener is in the gap
    sp = " " * cur
    first = f"{sp}if __ghost_gap__({lineno}):"
    return [first] + body(target, True, 1, n - 1, need_stmt=False)


@dataclass
class GhostFile:
    path: str
    text: str
    kind: str  # exact | filled | stub | init_stub | nonpy
    witnessed: int = 0
    total: Optional[int] = None


def _assemble(lines: dict[int, str], total: Optional[int]) -> list[str]:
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
        out.extend(_gap_fill(out, nxt, j - k, k))
        k = j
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


def build_python_file(lines: dict[int, str], total: Optional[int]) -> tuple[Optional[str], str]:
    """Return (source, kind) for a partially witnessed Python file, or (None, 'stub').

    Witnessed lines are kept verbatim at their line numbers. When the assembled file does not
    parse (typically a window that starts inside a string or bracket, or inside a block whose
    opener was never witnessed), the first line of the offending witnessed segment is *demoted*
    to a gap and the file is rebuilt; ``build_python_file.last_kept`` records how many
    witnessed lines survived.
    """
    build_python_file.last_kept = 0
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
    for _ in range(MAX_REPAIRS):
        if not wit:
            return None, "stub"
        out = _assemble(wit, total)
        src = "\n".join(out) + "\n"
        try:
            ast.parse(src)
            build_python_file.last_kept = len(wit)
            return src, "filled"
        except (SyntaxError, ValueError, RecursionError) as ex:
            L = getattr(ex, "lineno", None) or len(out)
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
        del wit[target[0]]
    return None, "stub"


build_python_file.last_kept = 0


STUB_SRC = "raise ImportError('ghost repo: this module was never witnessed in the trace')\n"

SITECUSTOMIZE = f'''import builtins
class {GAP_EXC}(Exception):
    """Raised when code that the trace never witnessed is executed in a ghost repo."""
def {PRELUDE_NAME}(n):
    raise {GAP_EXC}(n)
builtins.{GAP_EXC} = {GAP_EXC}
builtins.{PRELUDE_NAME} = {PRELUDE_NAME}
'''


@dataclass
class GhostRepo:
    files: dict[str, GhostFile] = field(default_factory=dict)

    @staticmethod
    def from_world(lines: dict[str, dict[int, str]], lengths: dict[str, int], exists: set[str]) -> "GhostRepo":
        g = GhostRepo()
        for path, d in lines.items():
            total = lengths.get(path)
            if path.endswith(".py"):
                src, kind = build_python_file(d, total)
                if src is None:
                    src = "" if path.endswith("__init__.py") else STUB_SRC
                    kind = "init_stub" if path.endswith("__init__.py") else "stub"
            else:
                n = max(total or 0, max(d) if d else 0)
                src = "\n".join(d.get(k, "") for k in range(1, n + 1)) + ("\n" if n else "")
                kind = "nonpy"
            g.files[path] = GhostFile(path, src, kind, witnessed=len(d), total=total)
        for path in exists:
            if path in g.files or not path.endswith(".py"):
                continue
            if path.endswith("__init__.py"):
                g.files[path] = GhostFile(path, "", "init_stub")
            else:
                g.files[path] = GhostFile(path, STUB_SRC, "stub")
        # every package directory that holds a ghost .py file gets an __init__.py if one was
        # witnessed to exist; otherwise leave it as a namespace package
        return g

    def write(self, root: str) -> None:
        os.makedirs(root, exist_ok=True)
        for path, gf in self.files.items():
            dst = os.path.join(root, path)
            os.makedirs(os.path.dirname(dst) or root, exist_ok=True)
            with open(dst, "w", encoding="utf-8") as fh:
                fh.write(gf.text)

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
