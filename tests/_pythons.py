"""Where the tests find a CPython 3.9, the version the task environments run (see conftest.py)."""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Optional


def is_cpython39(path: str) -> bool:
    """Whether ``path`` runs CPython 3.9."""
    try:
        p = subprocess.run([path, "-I", "-c", "import sys; sys.exit(sys.implementation.name != 'cpython' "
                            "or sys.version_info[:2] != (3, 9))"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0


def find_python39() -> tuple[Optional[str], str]:
    """A CPython 3.9 and "", or None and why not: GHOST_PY39 if it is set, else the one ``uv python
    find 3.9`` finds (uv from GHOST_UV or PATH), else python3.9 on PATH."""
    named = os.environ.get("GHOST_PY39")
    if named:
        return (named, "") if is_cpython39(named) else (None, f"GHOST_PY39={named} is not a CPython 3.9")
    found = []
    uv = os.environ.get("GHOST_UV") or shutil.which("uv")
    if uv:
        try:
            p = subprocess.run([uv, "python", "find", "3.9"], capture_output=True, text=True, timeout=60)
            if p.returncode == 0:
                found.append(p.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    found.append(shutil.which("python3.9"))
    for path in found:
        if path and is_cpython39(path):
            return path, ""
    return None, "no CPython 3.9 found: set GHOST_PY39 to one, or install one (uv python install 3.9)"
