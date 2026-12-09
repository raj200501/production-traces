"""Witnessed world: base-state facts recovered from a trace, with provenance."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass(frozen=True)
class LineFact:
    path: str  # repo-relative POSIX path
    lineno: int  # 1-based line number in the BASE state
    text: str  # exact text of the line (no trailing newline)
    step: int  # index of the observation message in the trajectory
    source: str  # window | search_file | grep_n | cat | diff


@dataclass
class World:
    """Facts about the base state of a repository that one or more traces witnessed."""

    lines: dict[str, dict[int, str]] = field(default_factory=dict)
    lengths: dict[str, int] = field(default_factory=dict)  # base line counts
    exists: set[str] = field(default_factory=set)  # repo paths known to exist (files or dirs)
    fuzzy: dict[str, dict[int, str]] = field(default_factory=dict)  # stripped text (tracebacks)
    external: set[str] = field(default_factory=set)  # absolute paths outside the repo root
    conflicts: list[tuple[str, int, str, str]] = field(default_factory=list)
    n_facts: int = 0
    sources: dict[str, int] = field(default_factory=dict)

    def add_line(self, f: LineFact) -> None:
        d = self.lines.setdefault(f.path, {})
        prev = d.get(f.lineno)
        if prev is not None and prev != f.text:
            self.conflicts.append((f.path, f.lineno, prev, f.text))
            return
        d[f.lineno] = f.text
        self.exists.add(f.path)
        self.n_facts += 1
        self.sources[f.source] = self.sources.get(f.source, 0) + 1

    def add_length(self, path: str, n: int) -> None:
        if path in self.lengths and self.lengths[path] != n:
            self.conflicts.append((path, -1, str(self.lengths[path]), str(n)))
            return
        self.lengths[path] = n
        self.exists.add(path)

    def add_fuzzy(self, path: str, lineno: int, text: str) -> None:
        self.fuzzy.setdefault(path, {})[lineno] = text
        self.exists.add(path)

    # ---- set algebra -------------------------------------------------------------
    def line_keys(self) -> set[tuple[str, int]]:
        return {(p, n) for p, d in self.lines.items() for n in d}

    def merge(self, other: "World") -> "World":
        out = World()
        for w in (self, other):
            for p, d in w.lines.items():
                for n, t in d.items():
                    out.add_line(LineFact(p, n, t, -1, "merge"))
            for p, n in w.lengths.items():
                out.add_length(p, n)
            out.exists |= w.exists
            for p, d in w.fuzzy.items():
                for n, t in d.items():
                    out.add_fuzzy(p, n, t)
            out.external |= w.external
            out.conflicts.extend(w.conflicts)
        return out

    @staticmethod
    def union(worlds: Iterable["World"]) -> "World":
        out = World()
        for w in worlds:
            out = out.merge(w)
        return out

    def n_lines(self) -> int:
        return sum(len(d) for d in self.lines.values())

    def files_with_lines(self) -> set[str]:
        return {p for p, d in self.lines.items() if d}
