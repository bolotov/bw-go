import ast

from bw.ast_helpers import recursive_expand, recursive_to_tuple
from bw.clike import CommonTranspiler
from bw.indentation import IndentationMixin
from .type_maps import TYPE_MAP, CONTAINER_TYPE_MAP, WIDTH_RANK
from .keywords import KEYWORDS
from .symbols import SYMBOLS


class GoTranspilerBase(CommonTranspiler, IndentationMixin):
    # allowed as names in Python but treated as keywords in Go
    _type_map = TYPE_MAP
    _container_type_map = CONTAINER_TYPE_MAP
    _symbols = SYMBOLS

    def __init__(self):
        super().__init__()
        self._keywords = KEYWORDS

    def promote(
        self,
        left: str,
        right: str,
        left_type: str | None,
        right_type: str | None,
    ) -> tuple[str, str]:
        left_rank = WIDTH_RANK.get(left_type or "", -1)
        right_rank = WIDTH_RANK.get(right_type or "", -1)

        if left_rank > right_rank:
            return left, f"{left_type}({right})"

        if right_rank > left_rank:
            return f"{right_type}({left})", right

        return left, right

    def visit_BinOp(self, node: ast.BinOp) -> str:
        if isinstance(node.op, ast.Pow):
            self._usings.add('"math"')
            left = self.visit(node.left)
            right = self.visit(node.right)
            return f"math.Pow({left}, {right})"

        left = self.visit(node.left)
        op = self.visit(node.op)
        right = self.visit(node.right)

        left_type = self.typename_from_annotation(node.left)
        right_type = self.typename_from_annotation(node.right)

        left, right = self.promote(left, right, left_type, right_type)

        # Multiplication and division bind tighter (have higher precedence)
        # than addition and subtraction.
        # To visually communicate this we omit spaces when multiplying
        # and dividing.
        if isinstance(node.op, (ast.Mult, ast.Div)):
            return f"({left}{op}{right})"
        else:
            return f"({left} {op} {right})"

    def visit_In_comparison(self, node: ast.Compare) -> str:
        node_left = node.left
        node_comparators = node.comparators
        element = self.visit(node_left)

        if not node_comparators:
            raise ValueError("Missing comparator for 'in' operation")

        container_node = node_comparators[0]
        self.generic_typename_from_annotation(container_node)
        container_str = self.visit(container_node)

        # Detect container type from metadata
        container_meta = self.meta(container_node)
        container_type_info = container_meta.annotation
        
        # If it's a string, use strings.Contains
        if isinstance(container_type_info, ast.Name) and container_type_info.id == "str":
            self._usings.add('"strings"')
            return f"strings.Contains({container_str}, {element})"

        generic_type = getattr(
            container_node,
            "generic_container_type",
            None,
        )

        if generic_type is not None:
            container_type, _ = generic_type

            if container_type in {"Set", "Dict"}:
                # Go map key existence check using an anonymous function
                return f"func() bool {{ _, ok := {container_str}[{element}]; return ok }}()"

            if container_type == "List":
                self._usings.add('"slices"')
                return f"slices.Contains({container_str}, {element})"

        # Fallback: assuming a slice if type is unknown
        self._usings.add('"slices"')
        return f"slices.Contains({container_str}, {element})"

    def typename_from_annotation(
        self, node: ast.AST, attr: str = "annotation"
    ) -> str | None:
        annotation_node = getattr(node, attr, None)

        if isinstance(annotation_node, ast.Subscript):
            if getattr(annotation_node.value, "id", None) == "Callable":
                raw_slice = annotation_node.slice

                expanded = recursive_expand(raw_slice)
                structure = recursive_to_tuple(expanded)

                if isinstance(structure, tuple) and len(structure) == 2:
                    params, ret_type = structure
                    # Ensure params is iterable
                    # (for Callable[[int], str] -> (['int'], 'str'))

                    if isinstance(params, (list, tuple)):
                        mapped = self._map_types([str(p) for p in params])
                        args = ", ".join(mapped)
                    else:
                        args = str(params)

                    ret_type_adjusted = (
                        None if ret_type is None else str(ret_type)
                    )
                    return f"({args}) -> {self._map_type(ret_type_adjusted)}"

                return str(structure)

        return self.normalize_typename(
            super().typename_from_annotation(node, attr)
        )
