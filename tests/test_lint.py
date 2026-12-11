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
BANNED_MODULES = {"math", "cmath", "random", "fractions", "decimal", "statistics", "operator",
                  "importlib", "builtins", "functools"}
BANNED_NAMES = {"float", "round", "divmod", "pow", "__import__", "eval", "exec", "compile"}
# numpy names the hardware path may use (N2): construction, select, integer dtypes
NUMPY_ALLOWED = {"arange", "asarray", "full", "where", "zeros", "int64", "uint16"}
# the 3D engine's hardware files (tools/densha/gpu/, R40 condition 7) also shift, compare,
# and expand spans into pixel lists; its offline generators are tables.py, textures.py, meshes.py,
# route3d.py
GPU_PKG = os.path.join(PKG, "gpu")
GPU_HARDWARE_PATH = ["consts.py", "units.py", "geom.py", "raster.py", "engine.py", "scene.py",
                     "scanout.py", "sky.py", "hud.py", "hud2.py", "hudhw.py", "hudprog.py", "hudseq.py"]
GPU_OFFLINE = ["hudpack.py", "tables.py", "textures.py", "meshes.py", "route3d.py", "hudart.py", "resources.py",
               "hudart2.py"]
GPU_NUMPY_EXTRA = {"left_shift", "right_shift", "maximum", "minimum", "repeat", "cumsum", "stack",
                   "concatenate", "uint8"}
# attribute names that compute non-integer results or divide, on any object
BANNED_ATTRS = {"true_divide", "floor_divide", "divide", "mod", "fmod", "remainder", "divmod",
                "power", "float_power", "reciprocal", "mean", "average", "std", "var", "sqrt",
                "cbrt", "exp", "log", "log2", "astype", "float64", "float32", "float16",
                "longdouble"}


ARITH_DUNDERS = {"__" + n + "__" for n in (
    "truediv", "floordiv", "mod", "divmod", "pow", "rtruediv", "rfloordiv", "rmod", "rdivmod",
    "rpow", "itruediv", "ifloordiv", "imod", "ipow", "float", "complex", "round", "import")}


def _is_dunder(name):
    return name in ARITH_DUNDERS


def violations(source, extra=frozenset()):
    allowed = NUMPY_ALLOWED | set(extra)
    found = []
    tree = ast.parse(source)
    np_aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "numpy":
                    np_aliases.add(a.asname or "numpy")
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, BANNED_OPS):
            found.append((line, type(node.op).__name__))
        elif isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
            found.append((line, "float literal {!r}".format(node.value)))
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in BANNED_MODULES:
                    found.append((line, "import " + a.name))
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod in BANNED_MODULES:
                found.append((line, "from {} import".format(node.module)))
            if mod == "numpy":
                for a in node.names:
                    if a.name not in allowed:
                        found.append((line, "from numpy import " + a.name))
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            found.append((line, node.id))
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in np_aliases \
                    and node.attr not in allowed:
                found.append((line, "numpy." + node.attr))
            elif node.attr in BANNED_ATTRS:
                found.append((line, "." + node.attr))
            elif _is_dunder(node.attr):
                found.append((line, "dunder ." + node.attr))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and \
                node.value in ("float64", "float32", "float16", "f8", "f4", "float"):
            found.append((line, "float dtype string"))
    return found


@pytest.mark.parametrize("name", HARDWARE_PATH)
def test_hardware_path_is_integer_only(name):
    path = os.path.join(PKG, name)
    if not os.path.exists(path):
        pytest.skip(name + " not written yet")
    with open(path) as f:
        bad = violations(f.read())
    assert bad == [], "%s: %s" % (name, bad)


@pytest.mark.parametrize("name", GPU_HARDWARE_PATH)
def test_gpu_hardware_path_is_integer_only(name):
    path = os.path.join(GPU_PKG, name)
    if not os.path.exists(path):
        pytest.skip(name + " not written yet")
    with open(path) as f:
        bad = violations(f.read(), GPU_NUMPY_EXTRA)
    assert bad == [], "gpu/%s: %s" % (name, bad)


def test_every_gpu_file_is_classified():
    """A new file in gpu/ must be named as hardware path or offline generator."""
    names = sorted(n for n in os.listdir(GPU_PKG) if n.endswith(".py") and n != "__init__.py")
    unknown = [n for n in names if n not in GPU_HARDWARE_PATH + GPU_OFFLINE]
    assert unknown == []


def test_lint_catches_each_banned_form():
    samples = ["a / b", "a // b", "a % b", "a ** 2", "x = 1.5", "import math",
               "from random import randint", "a /= 2", "float(a)", "round(a)",
               "import numpy as np\nnp.true_divide(a, b)", "import numpy as np\nnp.divide(a, b)",
               "import numpy as np\nnp.fmod(a, b)", "import numpy as np\nnp.divmod(a, b)",
               "import numpy as np\nnp.sqrt(a)", "a.mean()", "import operator",
               "from operator import truediv", "a.__truediv__(b)", "a.astype('float64')",
               "__import__('math')", "from numpy import divide", "x.dtype == 'float64'"]
    for s in samples:
        assert violations(s), s


def test_lint_allows_integer_forms():
    assert violations("a = (b * c) >> 11\nd = e & 0x3F\nf = ~g | h ^ i\nj -= 1") == []
    assert violations("import numpy as np\nx = np.where(np.arange(3) > 1, 1, 0)") == []
