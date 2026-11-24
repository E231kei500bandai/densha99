"""The hardware path of the twin may not divide, take a remainder, raise to a
power, touch a float, or import math/random. Only tables.py (the offline
builder) may. Architecture §9, roadmap Stage 0."""
import ast
import os

import pytest

from conftest import ROOT

PKG = os.path.join(ROOT, "tools", "densha")
HARDWARE_PATH = ["consts.py", "view.py", "render.py", "hw.py", "fixtures.py"]
BANNED_OPS = (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
BANNED_MODULES = {"math", "cmath", "random", "fractions", "decimal", "statistics"}
BANNED_NAMES = {"float", "round", "divmod", "pow"}


def violations(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        line = getattr(node, "lineno", 0)
        if isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, BANNED_OPS):
            found.append((line, type(node.op).__name__))
        elif isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
            found.append((line, "float literal %r" % node.value))
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in BANNED_MODULES:
                    found.append((line, "import " + a.name))
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in BANNED_MODULES:
                found.append((line, "from %s import" % node.module))
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            found.append((line, node.id))
        elif isinstance(node, ast.Attribute) and node.attr in ("true_divide", "floor_divide",
                                                              "divide", "mod", "power", "float64",
                                                              "float32", "remainder"):
            found.append((line, "numpy " + node.attr))
    return found


@pytest.mark.parametrize("name", HARDWARE_PATH)
def test_hardware_path_is_integer_only(name):
    path = os.path.join(PKG, name)
    if not os.path.exists(path):
        pytest.skip(name + " not written yet")
    with open(path) as f:
        bad = violations(f.read())
    assert bad == [], "%s: %s" % (name, bad)


def test_lint_catches_each_banned_form():
    samples = ["a / b", "a // b", "a % b", "a ** 2", "x = 1.5", "import math",
               "from random import randint", "a /= 2", "float(a)", "round(a)",
               "np.true_divide(a, b)"]
    for s in samples:
        assert violations(s), s


def test_lint_allows_integer_forms():
    assert violations("a = (b * c) >> 11\nd = e & 0x3F\nf = ~g | h ^ i\nj -= 1") == []
