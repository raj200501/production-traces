"""The interpreters a reconstruction's hooks are tested on."""

import sys

import pytest

from _pythons import find_python39, with_pytest

PY39, NO_PY39 = find_python39()


@pytest.fixture(scope="session")
def _py39(tmp_path_factory):
    """The CPython 3.9 with pytest >= 8, as in a task environment: ``with_pytest``; where it can
    make none, the cases are skipped with its reason (the bare interpreter has no pytest)."""
    py, why = with_pytest(PY39, str(tmp_path_factory.mktemp("py39")))
    if why:
        pytest.skip(why)
    return py


@pytest.fixture(params=[pytest.param(sys.executable, id="python"),
                        pytest.param(PY39, id="python3.9", marks=[] if PY39 else [pytest.mark.skip(reason=NO_PY39)])])
def py(request):
    """This Python, and a CPython 3.9: the task environments run 3.9, and the hooks must work there
    as well as here (on 3.9 the interpreter reads some builtins from a frame's dict; see
    test_fix_ezyrb.py). Without a 3.9 its cases are skipped, with the reason. The 3.9 runs in a
    virtual environment with pytest >= 8 made from it, as a task environment's does, where uv can
    make one from its cache (``_pythons.with_pytest``); otherwise its cases are skipped, with the
    reason."""
    if request.param == PY39:
        return request.getfixturevalue("_py39")
    return request.param
