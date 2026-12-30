import ast

from bw.inference import (
    InferTypesTransformer,
    LanguageInferenceBase,
    get_type_info,
)
from bw.transpiler_base import TranspilerBase
from .type_maps import TYPE_MAP, CONTAINER_TYPE_MAP, WIDTH_RANK


class GoInference(LanguageInferenceBase):
    TYPE_MAP = TYPE_MAP
    CONTAINER_TYPE_MAP = CONTAINER_TYPE_MAP
    WIDTH_RANK = WIDTH_RANK

    @classmethod
    def handle_overflow(cls, op: ast.operator, left_id: str, right_id: str) -> str:
        if left_id in cls.WIDTH_RANK and right_id in cls.WIDTH_RANK:
            left_rank = cls.WIDTH_RANK[left_id]
            right_rank = cls.WIDTH_RANK[right_id]
            return left_id if left_rank >= right_rank else right_id
        return "float64"


def get_inferred_go_type(node: ast.AST):
    return GoInference.get_inferred_language_type(node)


class InferGoTypesTransformer(InferTypesTransformer):
    """Implements go type inference logic as opposed
    to python type inference logic
    """

    def __init__(self, transpiler: TranspilerBase | None = None):
        super().__init__()
        self.transpiler = transpiler

    def handle_overflow(
        self, op: ast.operator, left_id: str, right_id: str
    ) -> str:
        widened = super().handle_overflow(op, left_id, right_id)
        return GoInference.map_type(widened)

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)

        left, _ = get_type_info(node.left)
        right, _ = get_type_info(node.right)

        # 4. Streamlined Type Assignment
        if left is not None and right is not None:
            self.meta(node).result_type = self.handle_overflow(
                node.op, left, right
            )
        elif right is not None:
            # We already know 'left' is None if we reach this elif
            self.meta(node).result_type = GoInference.map_type(right)
        elif left is not None:
            # We already know 'right' is None if we reach this elif
            self.meta(node).result_type = GoInference.map_type(left)

        # Single, guaranteed exit point
        return node


def infer_go_types(
    node: ast.AST, transpiler: TranspilerBase | None = None
) -> ast.AST:
    visitor = InferGoTypesTransformer(transpiler)
    visitor.visit(node)
    return node
