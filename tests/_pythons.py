"""Where the tests find a CPython 3.9, the version the task environments run, and pytest for it
(see conftest.py)."""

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


def with_pytest(py: str, where: str, spec: str = "pytest>=8") -> tuple[str, str]:
    """An interpreter like ``py`` that imports pytest as ``spec`` (a requirement on pytest >= 8)
    asks, as a task environment's does: ``py`` itself if it imports pytest >= 8 and ``spec`` is
    that, else a virtual environment made from it in ``where`` with uv, its pytest taken from uv's
    cache (``--offline``: nothing is downloaded). Returns the interpreter and "", or ``py`` and why
    no such environment could be made (the cases that need pytest on it are then skipped)."""
    if spec == "pytest>=8" and _has_pytest8(py):
        return py, ""
    uv = os.environ.get("GHOST_UV") or shutil.which("uv")
    if not uv:
        return py, "no uv to make a virtual environment with pytest from " + py
    venv = os.path.join(where, "venv")
    # as runner.TaskEnv.make_venv: uv's settings for which Pythons it may take do not apply to a path
    env = {k: v for k, v in os.environ.items()
           if k not in ("UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON", "UV_PYTHON_PREFERENCE")}
    vpy = os.path.join(venv, "bin", "python")
    for cmd in ([uv, "venv", "-q", "--python", py, venv],
                [uv, "pip", "install", "-q", "--offline", "--python", vpy, spec]):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)
        except (OSError, subprocess.SubprocessError) as ex:
            return py, f"{' '.join(cmd[:3])} failed: {ex}"
        if p.returncode:
            return py, f"{' '.join(cmd[:3])} failed ({spec} not in uv's cache?): {p.stderr.strip()[-300:]}"
    return (vpy, "") if _has_pytest8(vpy) else (py, f"{vpy} does not import pytest >= 8")


def _has_pytest8(py: str) -> bool:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}  # as the tests run it
    try:
        p = subprocess.run([py, "-c", "import pytest, sys; sys.exit(int(pytest.__version__.split('.')[0]) < 8)"],
                           capture_output=True, timeout=120, env=env)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0
