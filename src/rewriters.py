import ast
import textwrap
from typing import cast

from bw.analysis import IGNORED_MODULE_SET
from bw.ast_utils import get_id
from bw.ast_helpers import get_scopes, ensure_node_meta
from bw.ast_predicates import is_list, is_global
from bw.rewriters.rename_transformer import rename
from bw.utilities.case_utils import camel_case, capitalize_first


class GoMethodCallRewriter(ast.NodeTransformer):
    def visit_Call(self, node: ast.Call) -> ast.AST:
        needs_assign = False
        node_func = getattr(node, "func", None)
        node_func_value = getattr(node_func, "value", None)
        if (
            isinstance(node_func, ast.Attribute)
            and node_func_value is not None
        ):
            if is_list(node_func_value) and node_func.attr == "append":
                needs_assign = True
            value_id = get_id(node_func_value)
            if value_id not in IGNORED_MODULE_SET:

                node0: ast.expr
                if value_id:
                    node0 = ast.Name(
                        id=value_id, lineno=node.lineno, ctx=ast.Load()
                    )
                else:
                    node0 = node_func.value

                node.args = [node0] + node.args

                node_func = ast.Name(
                    id=node_func.attr, lineno=node.lineno, ctx=node_func.ctx
                )
                node.func = node_func
        if needs_assign:
            target_id = (
                getattr(node_func_value, "id", None)
                or get_id(node_func_value)
                or "obj"
            )

            ret = ast.Assign(
                targets=[ast.Name(id=target_id, ctx=ast.Store())],
                value=node,
                lineno=node.lineno,
            )
            return ret
        return node


class GoNoneCompareRewriter(ast.NodeTransformer):
    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        if not node.comparators:
            return node
        left = self.visit(node.left)
        right = self.visit(node.comparators[0])
        if (
            isinstance(right, ast.Constant)
            and right.value is None
            and isinstance(left, ast.Constant)
            and isinstance(left.value, int)
        ):
            right.value = 0
        return node


class GoVisibilityRewriter(ast.NodeTransformer):
    def visit_Name(self, node: ast.Name):
        if is_global(node):
            old_name: str | None = get_id(node)
            if old_name is not None:  # Added type safety check
                new_name = camel_case(old_name)
                if old_name != new_name:
                    scopes = get_scopes(node)
                    if scopes:
                        rename(scopes[-1], old_name, new_name)
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        scopes = get_scopes(node)
        if scopes and len(scopes) >= 2 and isinstance(scopes[-2], ast.Module):
            old_name: str | None = get_id(node)
            if old_name is not None:
                if "_" in list(old_name):
                    new_name = camel_case(old_name)
                else:
                    new_name = capitalize_first(old_name)
                if old_name != new_name:
                    rename(scopes[-2], old_name, new_name)
        return node


class GoIfExpRewriter(ast.NodeTransformer):
    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        if isinstance(node.value, ast.IfExp):
            if_stmt = ast.parse(textwrap.dedent("""\
                if True:
                    a = 1
                else:
                    a = 2""")).body[0]
            assert isinstance(if_stmt, ast.If)
            if_stmt.test = node.value.test

            # SETTING VALUES FOR "body":
            target_assign = cast(ast.Assign, if_stmt.body[0])
            target_assign.targets = node.targets
            target_assign.value = node.value.body

            # SETTING VALUES FOR "orelse":
            orelse_assign = cast(ast.Assign, if_stmt.orelse[0])
            orelse_assign.targets = node.targets
            orelse_assign.value = node.value.orelse

            if_stmt.lineno = node.lineno
            if_stmt.col_offset = node.col_offset
            ast.fix_missing_locations(if_stmt)
            return if_stmt
        return node


class GoStringJoinRewriter(ast.NodeTransformer):
    """
    Transforms Python-style string join to Go-idiomatic strings.Join().

    Transforms: "sep".join(list) → strings.Join(list, "sep")

    Go uses a function-based approach (not methods on built-in types),
    and the argument order is reversed: list first, then separator.
    """

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)

        # Check if this is a .join() call
        if isinstance(node.func, ast.Attribute) and node.func.attr == "join":
            # Check if receiver is a string constant (the separator in Python)
            if (
                getattr(node.func.value, "value", None) is not None
                and len(node.args) >= 1
            ):

                # Transform: Go function call strings.Join(list, separator)
                new_call = ast.Call(
                    func=ast.Attribute(
                        value=ast.Name(id="strings", ctx=ast.Load()),
                        attr="Join",
                        ctx=ast.Load(),
                    ),
                    args=[
                        node.args[0],  # The list/slice
                        node.func.value,  # The separator string
                    ],
                    keywords=[],
                )

                # Preserve AST properties
                new_call.lineno = node.lineno
                new_call.col_offset = node.col_offset
                new_call.func.lineno = node.lineno
                new_call.func.col_offset = node.col_offset

                # Preserve scopes if available
                node_meta = ensure_node_meta(node)
                if node_meta.scopes:
                    ensure_node_meta(new_call).scopes = node_meta.scopes
                    ensure_node_meta(new_call.func).scopes = node_meta.scopes

                ast.fix_missing_locations(new_call)
                return new_call

        return node


class GoStringSplitRewriter(ast.NodeTransformer):
    """
    Transforms Python-style string split to Go-idiomatic strings.Split().

    Transforms: "string".split(sep) → strings.Split("string", sep)

    Go uses a function-based approach with arguments: (string, separator).
    """

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)

        # Check if this is a .split() call on a string
        if isinstance(node.func, ast.Attribute) and node.func.attr == "split":
            if len(node.args) >= 1:
                # Transform: Go function call strings.Split(string, separator)
                new_call = ast.Call(
                    func=ast.Attribute(
                        value=ast.Name(id="strings", ctx=ast.Load()),
                        attr="Split",
                        ctx=ast.Load(),
                    ),
                    args=[
                        node.func.value,
                        node.args[0],
                    ],  # The string  # The separator
                    keywords=[],
                )

                # Preserve AST properties
                new_call.lineno = node.lineno
                new_call.col_offset = node.col_offset
                new_call.func.lineno = node.lineno
                new_call.func.col_offset = node.col_offset

                # Preserve scopes if available
                node_meta = ensure_node_meta(node)
                if node_meta.scopes:
                    ensure_node_meta(new_call).scopes = node_meta.scopes
                    ensure_node_meta(new_call.func).scopes = node_meta.scopes

                ast.fix_missing_locations(new_call)
                return new_call

        return node


class GoPropagateTypeAnnotation(ast.NodeTransformer):
    @staticmethod
    def _visit_assign(node: ast.AST, target: ast.AST) -> ast.AST | None:
        node_meta = ensure_node_meta(node)
        node_annotation = node_meta.annotation
        node_value = getattr(node, "value", None)
        if node_annotation and isinstance(
            node_value, (ast.List, ast.Set, ast.Dict)
        ):
            ensure_node_meta(node_value).annotation = node_annotation
        return node

    def visit_Assign(self, node: ast.Assign):
        target = node.targets[0]
        return self._visit_assign(node, target)

    def visit_AnnAssign(self, node: ast.AnnAssign):
        target = node.target
        return self._visit_assign(node, target)
