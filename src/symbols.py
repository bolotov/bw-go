import ast

SYMBOLS: dict[type[ast.operator], str] = {
    ast.BitAnd: "&&",
    ast.BitOr: "||",
    ast.BitXor: "!=",
}
