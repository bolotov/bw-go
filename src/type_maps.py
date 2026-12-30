from ctypes import (
    c_int8,
    c_int16,
    c_int32,
    c_int64,
    c_uint8,
    c_uint16,
    c_uint32,
    c_uint64,
)

TYPE_MAP: dict[type, str] = {
    bool: "bool",
    int: "int",
    float: "float64",
    bytes: "[]uint8",
    str: "string",
    c_int8: "int8",
    c_int16: "int16",
    c_int32: "int32",
    c_int64: "int64",
    c_uint8: "uint8",
    c_uint16: "uint16",
    c_uint32: "uint32",
    c_uint64: "uint64",
}

CONTAINER_TYPE_MAP: dict[str, str] = {
    "List": "[]",
    "Dict": "map",
    "Set": "map",
    "Optional": "nil",
}

WIDTH_RANK = {
    "bool": 0,
    "int8": 1,
    "uint8": 2,
    "int16": 3,
    "uint16": 4,
    "int32": 5,
    "uint32": 6,
    "int64": 7,
    "uint64": 8,
    "float32": 9,
    "float64": 10,
}
