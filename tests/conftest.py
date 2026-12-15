"""The interpreters a reconstruction's hooks are tested on."""

import sys

import pytest

from _pythons import find_python39

PY39, NO_PY39 = find_python39()


@pytest.fixture(params=[pytest.param(sys.executable, id="python"),
                        pytest.param(PY39, id="python3.9", marks=[] if PY39 else [pytest.mark.skip(reason=NO_PY39)])])
def py(request):
    """This Python, and a CPython 3.9: the task environments run 3.9, and the hooks must work there
    as well as here (on 3.9 the interpreter reads some builtins from a frame's dict; see
    test_fix_ezyrb.py). Without a 3.9 its cases are skipped, with the reason."""
    return request.param
