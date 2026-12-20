# AxiomLang

**AxiomLang** is an experimental Linux x86-64 systems language. Its assembly compiler invokes GNU as and ld. Programs use Linux syscalls without libc.

Scalar and [named record annotations](examples/24_record_functions.axl), arrays, functions, structs, strings, SSE2 and manual arena operations are supported. Type and capability checks are partial. Memory safety, bounded latency and cross-language performance claims have not been established. The legacy axlc_stage1 demo supports literal output only.

## Extended checks

The [typed SSA frontend](docs/mir.md) offers interpretation, constant folding, dead code elimination and x86-64 generation. Native [region blocks](examples/21_region.axl) restore temporary allocations and reject unsupported data escapes.

Use `make bootstrap` to rebuild the [self-hosting subset](docs/bootstrap.md) twice and compare assembly and ELF. The legacy literal demo remains separate. Use `make verify` and `make mutation-test` for regression and mutation checks. The [local dependency graph](docs/packages.md) supports `axpm lock`, `axpm build --locked`, `axpm verify --locked` and `axpm test --all` with Python 3.11+. Raw system calls now require explicit Syscall permission.

## Prerequisites and Building

Building the toolchain from source requires only standard `as` and `ld` utilities (from GNU `binutils`):

```bash
make
```

The build process produces two binaries in `bin/`:
- `bin/axlc_asm` — the core `.axl` compiler;
- `bin/axpm` — the project and package manager.

---

## Quickstart Guide

### 1. Initialize a Project
Create a new project workspace:
```bash
export PATH="$PWD/bin:$PATH"
mkdir my_service && cd my_service
axpm init my_service
axpm build
axpm run
mkdir tests
printf 'fn main() { return 0 }\n' > tests/main.axl
axpm test
cd ..
```

## Direct Usage of `axlc_asm`

### Fast In-Memory Execution
Compile and execute an Axiom script directly:
```bash
./bin/axlc_asm examples/01_hello_world.axl -run
```

### Compile to a Standalone Binary
Produce an optimized static binary:
```bash
./bin/axlc_asm examples/01_hello_world.axl -o app
./app
```

### Interactive Debugging with GDB
DWARF debug records allow stepping through lines directly in GDB:
```bash
gdb ./app
(gdb) break _start
(gdb) run
(gdb) stepi
```

---

## Verification

Run `make` and `make verify` with Python 3 and GNU binutils. Verification includes exit codes, reference calculations, DWARF line mappings, CLI and LSP tests.

Run installed `axpm init NAME` in an empty directory. Existing files are preserved. Place axlc_asm beside axpm. The test command requires tests/main.axl. Dependency installation is not supported.

## License

MIT License. Open for use in commercial, embedded, and research applications.
