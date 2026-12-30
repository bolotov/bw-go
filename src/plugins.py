import ast
import functools
import sys
from typing import Any, Callable

from bw.base_types import DispatchTable


class GoTranspilerPlugins:
    _usings: set[str] = set()

    def visit_range(self, node: ast.AST, vargs: list[str]) -> str:
        """
        In Go, range() is usually optimized away by visit_For.
        If used as an expression, it currently returns a placeholder.
        """
        return f"range({', '.join(vargs)}) /* range() as expression not fully supported in Go backend */"

    def visit_print(self, node: ast.Call, vargs: list[str]) -> str:
        self._usings.add('"fmt"')
        if not vargs:
            return 'fmt.Println("")'
        
        placeholders: list[str] = ["%v"] * len(vargs)
        placeholders_str = " ".join(placeholders)
        vargs_str = ", ".join(vargs)
        return f'fmt.Printf("{placeholders_str}\\n", {vargs_str})'

    def visit_min_max(
        self, node: ast.Call, vargs: list[str], is_max: bool
    ) -> str:
        min_max = "math.Max" if is_max else "math.Min"
        self._usings.add('"math"')
        vargs_str = ", ".join(vargs)
        return f"{min_max}({vargs_str})"

    @staticmethod
    def visit_cast(node: ast.Call, vargs: list[str], cast_to: str) -> str:
        if not vargs:
            if cast_to == "float64":
                return "0.0"
        return f"{cast_to}({vargs[0]})"

    def visit_floor(self, node: ast.Call, vargs: list[str]) -> str:
        self._usings.add('"math"')
        return f"math.Floor({vargs[0]})"

    def visit_exit(self, node: ast.Call, vargs: list[str]) -> str:
        self._usings.add('"os"')
        return f"os.Exit({vargs[0]})"


# small one-liners are inlined here as lambdas
SMALL_DISPATCH_MAP: DispatchTable = {
    "str": lambda n, vargs: f"String({vargs[0]})" if vargs else '""',
    "int": lambda n, vargs: f"int({vargs[0]})" if vargs else "0",
    "bool": lambda n, vargs: f"({vargs[0]} != 0)" if vargs else "false",
    "float": functools.partial(
        GoTranspilerPlugins.visit_cast, cast_to="float64"
    ),
}

SMALL_USINGS_MAP: dict[str, str] = {}

DISPATCH_MAP: DispatchTable = {
    "max": functools.partial(GoTranspilerPlugins.visit_min_max, is_max=True),
    "min": functools.partial(GoTranspilerPlugins.visit_min_max, is_max=False),
    "range": GoTranspilerPlugins.visit_range,
    "xrange": GoTranspilerPlugins.visit_range,
    "print": GoTranspilerPlugins.visit_print,
    "floor": GoTranspilerPlugins.visit_floor,
}

MODULE_DISPATCH_TABLE: dict[str, str] = {}
DECORATOR_DISPATCH_TABLE: dict[str, str] = {}
CLASS_DISPATCH_TABLE: dict[Any, Callable[..., Any]] = {}
ATTR_DISPATCH_TABLE: DispatchTable = {
    "sys.argv": lambda self, node, value, attr: (
        self._usings.add('"os"'),
        "os.Args",
    )[1],
}

CONSTANTS_MAP = {
    None: "nil",
    True: "true",
    False: "false",
}

FuncType = Callable[..., object] | str

FUNC_DISPATCH_TABLE: dict[
    Callable[..., str], tuple[Callable[..., str], bool]
] = {
    sys.exit: (GoTranspilerPlugins.visit_exit, True),
}
