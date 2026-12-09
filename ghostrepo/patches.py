"""Unified-diff parsing: which base lines a patch reads, deletes, or inserts next to."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DIFF_FILE = re.compile(r"^diff --git a/(.+?) b/(.+?)\s*$")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FilePatch:
    old_path: str
    new_path: str
    is_new: bool = False
    is_deleted: bool = False
    removed: set[int] = field(default_factory=set)  # base line numbers deleted/replaced
    context: set[int] = field(default_factory=set)  # base line numbers shown as context
    insert_after: set[int] = field(default_factory=set)  # base line numbers an insertion follows
    hunks: list[tuple[int, int]] = field(default_factory=list)  # (old_start, old_len)

    @property
    def touched(self) -> set[int]:
        """Base lines a patch must see to be written: removed lines plus insertion anchors."""
        t = set(self.removed)
        for a in self.insert_after:
            if a >= 1:
                t.add(a)
        return t


def parse_patch(text: str) -> dict[str, FilePatch]:
    files: dict[str, FilePatch] = {}
    cur: FilePatch | None = None
    old = 0
    rem_old = rem_new = 0  # lines still expected in the current hunk
    for ln in (text or "").split("\n"):
        m = DIFF_FILE.match(ln)
        if m:
            cur = FilePatch(m.group(1), m.group(2))
            files[cur.old_path] = cur
            rem_old = rem_new = 0
            continue
        if cur is None:
            continue
        m = HUNK.match(ln)
        if m:
            old = int(m.group(1))
            rem_old = int(m.group(2)) if m.group(2) is not None else 1
            rem_new = int(m.group(4)) if m.group(4) is not None else 1
            cur.hunks.append((old, rem_old))
            # for a pure insertion hunk (old_len 0) git reports the line *before* the insertion
            if rem_old == 0:
                old = old + 1
            continue
        if rem_old <= 0 and rem_new <= 0:
            if ln.startswith("new file mode"):
                cur.is_new = True
            elif ln.startswith("deleted file mode"):
                cur.is_deleted = True
            continue
        if ln.startswith("\\"):
            continue
        if ln.startswith("-"):
            cur.removed.add(old)
            old += 1
            rem_old -= 1
        elif ln.startswith("+"):
            cur.insert_after.add(old - 1)
            rem_new -= 1
        else:  # context (a blank context line may have lost its leading space)
            cur.context.add(old)
            old += 1
            rem_old -= 1
            rem_new -= 1
    return files
