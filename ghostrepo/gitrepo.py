"""Ground truth: repositories at their base commits, fetched shallowly by SHA.

Ground truth is used only to *score* a reconstruction, never to build one.
"""

from __future__ import annotations

import os
import subprocess
import threading
from functools import lru_cache
from typing import Optional

TEXT_EXT_BLOCKLIST = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".tgz", ".bz2", ".xz", ".whl",
    ".so", ".dll", ".dylib", ".pyc", ".class", ".jar", ".bin", ".dat", ".pkl", ".pickle", ".npy",
    ".npz", ".h5", ".hdf5", ".parquet", ".feather", ".ttf", ".otf", ".woff", ".woff2", ".eot",
    ".mp3", ".mp4", ".wav", ".avi", ".mov", ".webm", ".ogg", ".flac", ".svgz", ".db", ".sqlite",
    ".xlsx", ".xls", ".docx", ".pptx", ".odt", ".nc", ".fits", ".tif", ".tiff", ".bmp", ".psd",
}


class RepoStore:
    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._glock = threading.Lock()

    def _git_dir(self, repo: str) -> str:
        return os.path.join(self.cache_dir, repo.replace("/", "__") + ".git")

    def _lock(self, repo: str) -> threading.Lock:
        with self._glock:
            return self._locks.setdefault(repo, threading.Lock())

    def has(self, repo: str, sha: str) -> bool:
        gd = self._git_dir(repo)
        if not os.path.isdir(gd):
            return False
        r = subprocess.run(["git", "--git-dir", gd, "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True)
        return r.returncode == 0

    def ensure(self, repo: str, sha: str, timeout: int = 300) -> bool:
        gd = self._git_dir(repo)
        with self._lock(repo):
            if self.has(repo, sha):
                return True
            if not os.path.isdir(gd):
                subprocess.run(["git", "init", "-q", "--bare", gd], check=True)
            r = subprocess.run(
                ["git", "--git-dir", gd, "fetch", "-q", "--depth", "1", f"https://github.com/{repo}", sha],
                capture_output=True, timeout=timeout,
            )
            if r.returncode != 0:
                return False
            # keep the commit reachable so gc never drops it
            subprocess.run(["git", "--git-dir", gd, "update-ref", f"refs/base/{sha}", sha], capture_output=True)
            return self.has(repo, sha)

    def ls_tree(self, repo: str, sha: str) -> dict[str, int]:
        gd = self._git_dir(repo)
        out = subprocess.run(["git", "--git-dir", gd, "ls-tree", "-r", "-l", "-z", sha], capture_output=True, check=True).stdout
        files = {}
        for rec in out.split(b"\0"):
            if not rec:
                continue
            meta, path = rec.split(b"\t", 1)
            parts = meta.split()
            if parts[1] != b"blob":
                continue
            size = int(parts[3]) if parts[3] != b"-" else 0
            files[path.decode("utf-8", "replace")] = size
        return files

    def read(self, repo: str, sha: str, path: str) -> Optional[bytes]:
        gd = self._git_dir(repo)
        r = subprocess.run(["git", "--git-dir", gd, "cat-file", "blob", f"{sha}:{path}"], capture_output=True)
        if r.returncode != 0:
            return None
        return r.stdout

    def read_many(self, repo: str, sha: str, paths: list[str]) -> dict[str, Optional[bytes]]:
        """Read many blobs with one ``git cat-file --batch`` process."""
        gd = self._git_dir(repo)
        if not paths:
            return {}
        req = "".join(f"{sha}:{p}\n" for p in paths).encode()
        r = subprocess.run(["git", "--git-dir", gd, "cat-file", "--batch"], input=req, capture_output=True)
        out: dict[str, Optional[bytes]] = {}
        buf = r.stdout
        pos = 0
        for p in paths:
            nl = buf.index(b"\n", pos)
            header = buf[pos:nl].split()
            pos = nl + 1
            if len(header) >= 2 and header[-1] == b"missing":
                out[p] = None
                continue
            size = int(header[2])
            out[p] = buf[pos : pos + size] if header[1] == b"blob" else None
            pos += size + 1
        return out

    def read_lines(self, repo: str, sha: str, path: str) -> Optional[list[str]]:
        b = self.read(repo, sha, path)
        if b is None:
            return None
        return split_lines(b)


def split_lines(b: bytes) -> list[str]:
    s = b.decode("utf-8", "replace")
    # git blobs: split on \n, drop the trailing empty element of a final newline
    lines = s.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return [ln.rstrip("\r") for ln in lines]


def is_text_path(path: str) -> bool:
    ext = os.path.splitext(path)[1].lower()
    return ext not in TEXT_EXT_BLOCKLIST


@lru_cache(maxsize=1)
def _noop() -> None:  # pragma: no cover
    return None
