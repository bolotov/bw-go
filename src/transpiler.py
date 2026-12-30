# File: transpiler.py

import ast

from bw.ast_utils import get_id
from bw.ast_helpers import get_scopes, find_variable_definition
from bw.ast_predicates import (
    is_void_function,
    is_global,
    is_number,
    defined_before,
)
from bw.base_types import LanguageTraits
from bw.clike import AUTO_INVOKED
from bw.exceptions import AstClassUsedBeforeDeclaration, AstCouldNotInfer
from .clike import GoTranspilerBase
from .inference import get_inferred_go_type
from .plugins import (
    ATTR_DISPATCH_TABLE,
    CLASS_DISPATCH_TABLE,
    CONSTANTS_MAP,
    DISPATCH_MAP,
    FUNC_DISPATCH_TABLE,
    MODULE_DISPATCH_TABLE,
    SMALL_DISPATCH_MAP,
    SMALL_USINGS_MAP,
)


class GoTranspiler(GoTranspilerBase):
    _default_type = None
    _constants_map = CONSTANTS_MAP
    _traits = LanguageTraits(import_separator="/")

    def __init__(self):
        super().__init__()
        self._dispatch_map = DISPATCH_MAP
        self._small_dispatch_map = SMALL_DISPATCH_MAP
        self._small_usings_map = SMALL_USINGS_MAP
        self._func_dispatch_table = FUNC_DISPATCH_TABLE
        self._attr_dispatch_table = ATTR_DISPATCH_TABLE
        self._class_dispatch_table = CLASS_DISPATCH_TABLE

    def headers(self, meta: ast.Module) -> str:
        """Generate Go package-level headers."""
        return "\n".join(self.get_headers())

    def usings(self) -> str:
        """Generate Go import block."""
        buf = "package main\n\n"  # TODO: Handle actual package naming
        usings = self.get_usings()
        if usings:
            buf += "import (\n"
            buf += "\n".join([f"{using}" for using in usings])
            buf += ")\n"
        return buf + "\n\n"

    def _combine_value_index(self, value_type: str, index_type: str) -> str:
        return f"{value_type}{index_type}"

    def comment(self, text: str) -> str:
        return f"// {text}\n"

    def visit_FunctionDef(self, node: ast.FunctionDef) -> str:
        # Filtering out empty/None statements
        body = "\n".join(stmt for n in node.body if (stmt := self.visit(n)))

        typenames: list[str]
        args: list[str]
        typenames, args = self.visit_arguments(node.args)

        self_type: str | None = self.meta(node).self_type
        if typenames and typenames[0] in {None, ""} and self_type:
            typenames[0] = self_type

        args_list: list[str] = []
        typed_cls: list[str] = []

        index = 0
        for typename, arg in zip(typenames, args):
            if typename == "T":
                typename = f"T{index} any"
                typed_cls.append(typename)
                index += 1

            args_list.append(f"{arg} {typename}")

        return_type = ""
        if not is_void_function(node):
            if node.returns:
                try:
                    ret_type = self.typename_from_annotation(
                        node, attr="returns"
                    )
                    if isinstance(ret_type, str):
                        return_type = f" {ret_type}"
                except AstCouldNotInfer:
                    pass
            else:
                return_type = " interface{}"

        template = f"[{', '.join(typed_cls)}]" if typed_cls else ""
        args_string = ", ".join(args_list)

        return (
            f"func {node.name}{template}({args_string}){return_type} {{\n"
            f"{body}\n"
            f"}}\n\n"
        )

    def visit_Return(self, node: ast.Return) -> str:
        node_value = getattr(node, "value", None)
        if node_value:
            ret = self.visit(node_value)
            fn_def = None
            scopes = get_scopes(node)
            for scope in scopes:
                if isinstance(scope, ast.FunctionDef):
                    fn_def = scope
                    break
            if fn_def:
                return_type = None
                try:
                    return_type = self.typename_from_annotation(
                        fn_def, attr="returns"
                    )
                except AstCouldNotInfer:
                    pass
                if node_value is not None:
                    value_type = get_inferred_go_type(node_value)
                    if return_type != value_type and value_type is not None:
                        return f"return {return_type}({ret})"
            return f"return {ret}"
        return "return"

    def visit_arg(self, node: ast.arg) -> tuple[str | None, str | None]:
        arg_id = get_id(node)
        if arg_id == "self":
            return None, "self"
        typename = "T"
        if self.meta(node).annotation:
            typename = self.typename_from_annotation(node) or typename
        return typename, arg_id

    def visit_Lambda(self, node: ast.Lambda) -> str:
        visited_args = self.visit(node.args)
        # Avoid string unpacking typing errors
        if isinstance(visited_args, tuple) and len(visited_args) == 2:
            _, args_list = self.visit_arguments(node.args)
        else:
            args_list = [visited_args]

        inferred_typenames = ["int"] * len(args_list)
        return_type = "int"
        formatted_args = [
            f"{name} {tn}" for name, tn in zip(args_list, inferred_typenames)
        ]
        args_string = ", ".join(formatted_args)
        body = self.visit(node.body)
        return f"func({args_string}) {return_type} {{ return {body} }}"

    def visit_Attribute(self, node: ast.Attribute) -> str:
        return super().visit_Attribute(node)

    def _visit_struct_literal(
            self, node: ast.Call | None, fname: str, fn_def: ast.ClassDef
    ) -> str:
        if node is None:
            return ""

        vargs: list[str] = []
        fn_def_meta = self.meta(fn_def)

        # Guard against using a struct before its layout/fields are declared
        if fn_def_meta.declarations is None:
            raise AstClassUsedBeforeDeclaration(fn_def, node)


        # 1. Map positional Python arguments to named Go struct fields
        node_args = getattr(node, "args", [])
        if node_args:
            fn_def_declarations = fn_def_meta.declarations
            for arg, decl in zip(node_args, fn_def_declarations.keys()):
                visited_arg = self.visit(arg)
                vargs.append(f"{decl}: {visited_arg}")

        # 2. Map keyword arguments directly to Go struct fields
        node_keywords = getattr(node, "keywords", [])
        if node_keywords is not None:
            for kw in node_keywords:
                value = self.visit(kw.value)
                vargs.append(f"{kw.arg}: {value}")

        # Join into a clean, comma-separated Go struct literal
        args = ", ".join(vargs)
        return f"{fname}{{{args}}}"

    def visit_Call(self, node: ast.Call) -> str:
        fname = self.visit(node.func)
        scopes = get_scopes(node)
        fn_def = find_variable_definition(scopes, fname) if scopes else None
        node_keywords = getattr(node, "keywords", None)

        if isinstance(fn_def, ast.ClassDef):
            return self._visit_struct_literal(node, fname, fn_def)

        vargs: list[str] = []
        if node.args:
            vargs += [self.visit(a) for a in node.args]
        if node_keywords is not None:
            vargs += [self.visit(kw.value) for kw in node_keywords]

        ret = self._dispatch(node, fname, vargs)
        if ret is not None:
            return ret
        if vargs:
            args = ", ".join(vargs)
        else:
            args = ""
        return f"{fname}({args})"

    def visit_For(self, node: ast.For) -> str:
        target = self.visit(node.target)
        body = "\n".join([self.visit(c) for c in node.body])

        # Optimize range() loops to idiomatic Go
        if isinstance(node.iter, ast.Call) and get_id(node.iter.func) == "range":
            args = node.iter.args
            if len(args) == 1:
                stop = self.visit(args[0])
                # Go 1.23+ idiomatic range over integer: for i := range n
                return f"for {target} := range {stop} {{\n{body}\n}}"
            elif len(args) == 2:
                start = self.visit(args[0])
                stop = self.visit(args[1])
                # C-style for loop for range(start, stop)
                return f"for {target} := {start}; {target} < {stop}; {target}++ {{\n{body}\n}}"
            elif len(args) == 3:
                start = self.visit(args[0])
                stop = self.visit(args[1])
                step = self.visit(args[2])
                # C-style for loop for range(start, stop, step)
                return f"for {target} := {start}; {target} < {stop}; {target} += {step} {{\n{body}\n}}"

        it = self.visit(node.iter)
        return self._visit_range_iter(target, it, body)

    @staticmethod
    def _visit_range_iter(target: str, it: str, body: str) -> str:
        buf: list[str] = []
        if target == "_":
            buf.append(f"for range {it} {{")
        else:
            # For slices and maps, we use for _, v := range it
            buf.append(f"for _, {target} := range {it} {{")
            # Dummy assign to silence the compiler on unused vars
            if target.startswith("_"):
                buf.append(f"_ = {target}")
        buf.append(body)
        buf.append("}")
        return "\n".join(buf)

    def visit_While(self, node: ast.While, use_parens: bool = True) -> str:
        buf: list[str] = [f"for {self.visit(node.test)} {{"]
        buf.extend([self.visit(c) for c in node.body])
        buf.append("}")
        return "\n".join(buf)

    def render_bytes(self, value: bytes) -> str:
        try:
            decoded = value.decode("utf-8")
            return f'"{decoded}"'
        except UnicodeDecodeError:
            return f'[]byte("{str(value)}")'

    def _visit_container_compare(self, node: ast.Compare) -> str:
        left = self.visit(node.left)
        op = self.visit(node.ops[0])
        right = self.visit(node.comparators[0])
        if op == "==":
            return f"cmp.Equal({left}, {right})"
        return super().visit_Compare(node)

    def visit_Compare(self, node: ast.Compare) -> str:
        left = node.left
        if not node.comparators or not node.ops:
            return super().visit_Compare(node)
        right = node.comparators[0]
        left_ann = self.meta(left).annotation
        right_ann = self.meta(right).annotation
        if left_ann is not None or right_ann is not None:
            if left_ann:
                self.typename_from_annotation(left_ann)
            if right_ann:
                self.typename_from_annotation(right_ann)
            op = self.visit(node.ops[0])
            if (
                    hasattr(left, "container_type")
                    or hasattr(right, "container_type")
                    and op != "in"
            ):
                self._usings.add('"github.com/google/go-cmp/cmp"')
                return self._visit_container_compare(node)
        return super().visit_Compare(node)

    def visit_Name(self, node: ast.Name) -> str:
        if node.id == "None":
            return "nil"
        else:
            return super().visit_Name(node)

    def visit_If(self, node: ast.If, use_parens: bool = False) -> str:
        node_meta = self.meta(node)
        body_vars: dict[str, ast.AST]
        or_else_vars: dict[str, ast.AST]
        body_vars = {
            vid: v for v in (node_meta.body_vars or []) if (vid := get_id(v)) is not None
        }
        or_else_vars = {
            vid: v for v in (node_meta.orelse_vars or []) if (vid := get_id(v)) is not None
        }

        node_common_vars = set(body_vars.keys()).intersection(
            set(or_else_vars.keys())
        )
        node_meta.common_vars = node_common_vars
        types = [
            self.typename_from_annotation(body_vars[v])
            for v in node_common_vars
        ]
        common_vars = "\n".join(
            [f"var {v} {t}" for v, t in zip(node_common_vars, types)]
        )
        if common_vars:
            return common_vars + "\n" + super().visit_If(node)
        else:
            return super().visit_If(node)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> str:
        if isinstance(node.op, ast.USub):
            if isinstance(node.operand, ast.Call) or is_number(node.operand):
                # Shortcut if parenthesis are not needed
                return f"-{self.visit(node.operand)}"
            else:
                return f"-({self.visit(node.operand)})"
        else:
            return super().visit_UnaryOp(node)

    def _render_field(self, name: str, typename: str, node: ast.ClassDef) -> str:
        return f"{name} {typename}"

    def _render_class_template(
        self, node: ast.ClassDef, fields: list[str], body: list[str]
    ) -> str:
        fields_joined = "\n".join(fields)
        body_joined = "\n".join(body)
        return (
            f"type {node.name} struct {{\n{fields_joined}\n}}\n{body_joined}\n"
        )

    @staticmethod
    def _visit_enum(
            node: ast.ClassDef, typename: str, members: list[tuple[str, str]]
    ) -> str:
        ret = f"type {node.name} {typename}\n\n"
        fields: list[str] = []
        for i, (member, var) in enumerate(members):
            typename = f" {node.name}" if i == 0 else ""
            if var == AUTO_INVOKED:
                fields.append(f"{member}{typename} = iota")
            else:
                fields.append(f"{member}{typename} = {var}")
        fields_joined = "\n".join(fields)
        return f"{ret} const (\n{fields_joined}\n)\n\n"

    def visit_IntEnum(self, node: ast.ClassDef) -> str:
        members = self._prepare_enum_fields(node, auto_style="iota")
        return self._visit_enum(node, "int", members)

    def visit_IntFlag(self, node: ast.ClassDef) -> str:
        members = self._prepare_enum_fields(node, auto_style="1 << iota")
        return self._visit_enum(node, "int", members)

    def visit_StrEnum(self, node: ast.ClassDef) -> str:
        members: list[tuple[str, str]] = []
        node_class_assignments: dict[str, ast.AST] = (
                self.meta(node).class_assignments or {}
        )

        for raw_member, var in node_class_assignments.items():
            # Guarantee member is a str for static typing and safe execution
            member: str = raw_member if raw_member not in {"", None} else ""

            var_visited: str = self.visit(var)
            members.append((member, var_visited))
        return self._visit_enum(node, "string", members)

    def _import(self, name: str) -> str:
        return f'import ("{name}")'

    def _import_from(
            self, module_name: str, names: list[str], level: int = 0
    ) -> str:
        res = []
        for name in names:
            lookup = f"{module_name}.{name}"
            if lookup in MODULE_DISPATCH_TABLE:
                dispatch_val = MODULE_DISPATCH_TABLE[lookup]
                if isinstance(dispatch_val, tuple) and len(dispatch_val) >= 2:
                    go_module_name, go_name = dispatch_val[0], dispatch_val[1]
                else:
                    go_module_name, go_name = str(dispatch_val), name
                go_module_name = self._traits.format_import_path(
                    go_module_name
                )
                res.append(f'import ("{go_module_name}/{go_name}")')
            else:
                mod_path = self._traits.format_import_path(module_name)
                res.append(f'import ("{mod_path}/{name}")')
        return "\n".join(res)

    def visit_List(self, node: ast.List | None) -> str:
        if node is None:
            return "[]interface{}"
        _ = self.typename_from_annotation(node)
        element_type = self._default_type
        if hasattr(node, "container_type"):
            element_type = getattr(
                node, "container_type", (None, self._default_type)
            )[1]
        elements = [self.visit(e) for e in node.elts]
        elements_str = ", ".join(elements)
        return f"[]{element_type}{{{elements_str}}}"

    def visit_Set(self, node: ast.Set | None) -> str:
        if node is None:
            return "map[interface{}]bool{}"
        _ = self.typename_from_annotation(node)
        element_type = self._default_type
        if hasattr(node, "container_type"):
            element_type = getattr(
                node, "container_type", (None, self._default_type)
            )[1]
            if element_type is None:
                element_type = self._default_type
        elements = [self.visit(e) for e in node.elts]
        kv_pairs = ", ".join([f"{k}: true" for k in elements])
        return f"map[{element_type}]bool{{{kv_pairs}}}"

    def visit_Dict(self, node: ast.Dict | None) -> str:
        if node is None:
            return "map[interface{}]interface{}{}"
        keys = [self.visit(k) if k is not None else "nil" for k in node.keys]
        values = [
            self.visit(v) if v not in {"", None} else "nil"
            for v in node.values
        ]
        kv_pairs = ", ".join([f"{k}: {v}" for k, v in zip(keys, values)])

        _ = self.typename_from_annotation(node)
        key_typename = "interface{}"
        value_typename = "interface{}"

        if hasattr(node, "container_type"):
            container_info = self.meta(node).container_type
            if container_info and len(container_info) >= 2:
                element_type = container_info[1]
                parts = [t.strip() for t in element_type.split(",")]
                if len(parts) >= 2:
                    key_typename, value_typename = parts[0], parts[1]
                elif len(parts) == 1:
                    key_typename = parts[0]

        if key_typename == self._default_type or not key_typename:
            key_typename = "string"  # Go maps cannot use interface{} easily without constraints
        return f"map[{key_typename}]{value_typename}{{{kv_pairs}}}"

    def visit_Subscript(self, node: ast.Subscript | None) -> str:
        if node is None:
            return "interface{}"
        return super().visit_Subscript(node)

    def visit_Index(self, node: ast.AST | None) -> str:
        # Index is deprecated in Python 3.9+ and subscripts use the slice field directly,
        # WE DO NOT need to handle it for older ASTs
        if node is None:
            return "interface{}"
        # Directly use the node as the value since Index is deprecated
        return self.visit(node)

    def visit_Slice(self, node: ast.Slice | None) -> str:
        if node is None:
            return "interface{}"  # IS this is correct

        lower: str | None = getattr(node, "lower", "")
        upper: str | None = getattr(node, "lower", "")

        return f"{lower}..{upper}"

    def visit_Tuple(self, node: ast.Tuple | None) -> str:
        if node is None:
            return "interface{}"
        elements = [self.visit(e) for e in node.elts]
        elements_joined = ", ".join(elements)
        if hasattr(node, "is_annotation"):
            return elements_joined
        return f"{elements_joined}"

    def visit_Assert(self, node: ast.Assert | None) -> str:
        if node is None:
            return ""
        condition = self.visit(node.test)
        return f'if !({condition}) {{ panic("assert") }}'

    def visit_AnnAssign(self, node: ast.AnnAssign) -> str:
        if node is None:
            return ""
        target = self.visit(node.target)
        type_str = self.typename_from_annotation(node)
        node_value = getattr(node, "value", None)
        val = self.visit(node_value) if node_value not in {None, ""} else None
        if type_str is not self._default_type:
            return f"var {target} {type_str} = {val}"
        else:
            return f"var {target} = {val}"

    def _needs_cast(self, left: ast.AST | None, right: ast.AST | None) -> bool:
        """Determine if a Go type cast is needed between left and right expressions."""
        if left is None or right is None:
            return False

        # 1. Safely extract annotations or underlying nodes
        left_annotation = self.meta(left).annotation
        if left_annotation is None:
            return False

        # 2. Correctly pass the annotation to the resolver
        left_type = self.typename_from_annotation(left_annotation)
        right_type: str | None = get_inferred_go_type(right)

        # 3. Handle Go's strict type system
        # If types are inherently different, Go *always* needs a cast,
        # even if one of them matches a default internal parser type.
        if left_type != right_type:
            # Optional: Add an exception if 'right' is an untyped literal
            # that Go can implicitly assign (e.g., var x float64 = 1)
            return True

        return False

    def _visit_AssignOne(
            self,
            node: ast.AST,
            target: ast.AST,
    ) -> str:
        value_node = getattr(node, "value", None)
        value = self.visit(value_node) if value_node else ""

        match target:
            case ast.Tuple():
                # Tuple unpacking: var x, y = value
                elements = [self.visit(e) for e in target.elts]
                elements_str = ", ".join(elements)
                return f"var {elements_str} = {value}"

            case ast.Subscript() | ast.Attribute():
                # Container/attribute assignment
                scopes = get_scopes(node)

                # Check if in `If` statement's common_vars
                if scopes and isinstance(scopes[-1], ast.If):
                    outer_if = scopes[-1]
                    target_id = self.visit(target)
                    if target_id in (self.meta(outer_if).common_vars or set()):
                        return f"{target_id} = {value}"

                target_str = self.visit(target)
                if value in {None, ""}:
                    value = "None"
                return f"{target_str} = {value}"

            case ast.Name():
                # Variable assignment
                typename: str | None = self.typename_from_annotation(target)
                needs_cast: bool = self._needs_cast(target, value_node) if value_node else False
                target_str = self.visit(target)

                if needs_cast and typename not in {None, ""}:
                    value = f"{typename}({value})"

                scopes = get_scopes(node)
                name_target_id: str = get_id(target) or target_str

                definition = find_variable_definition(scopes, name_target_id)

                if definition is not None and defined_before(definition, node):
                    # Variable already defined, reassign
                    return f"{target_str} = {value}"
                else:
                    # New variable declaration
                    if typename is not None:
                        # Dummy assign to silence the compiler on unused vars
                        maybe_tail = ""
                        if target_str.startswith("_") and target_str != "_":
                            maybe_tail = f"\n_ = {target_str}"
                        if target_str == "_":
                            return f"{target_str} = {value}"
                        return f"var {target_str} {typename} = {value}{maybe_tail}"

                    if is_global(node):
                        return f"var {target_str} = {value}"
                    return f"{target_str} := {value}"

            case _:
                # Fallback
                return ""

    def visit_Print(self, node: ast.AST | None) -> str:
        if node is None:
            return ""
        buf: list[str] = []
        self._usings.add('"fmt"')
        for n in getattr(node, "values", []):
            value = self.visit(n)
            buf.append(f'fmt.Printf("%v\n",{value})')
        return "\n".join(b for b in buf if b not in {"", None})

