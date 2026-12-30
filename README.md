# Go Transpiler for [band-wagon](https://github.com/bolotov/band-wagon)

Transpiles Python AST to idiomatic Go code.

## Entry-Point & Script Strategy
- **Pattern B (Explicit Entry)**: Script targets generated with `package main`
  and `func main()`.
- Executable top-level logic is wrapped inside `func main()`.

## LanguageTraits Configuration
- `static_separator`: `"."`
- `import_separator`: `"/"`
- `list_methods`: `{"append": "append"}`

## Build & Tooling
- Compiler: `go build` / `go run`
- Formatter: `gofmt`
- Linter: `revive`
