"""Independent executable, CLI and protocol assertions for Linux x86-64."""
import json
import math
from pathlib import Path
import random
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"


def run(*args, code=0, data=None, cwd=ROOT):
    p = subprocess.run(args, capture_output=True, input=data, cwd=cwd, timeout=10)
    if p.returncode != code:
        raise AssertionError((args, p.returncode, p.stdout, p.stderr))
    return p.stdout


def equal(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def check_programs(tmp):
    source = tmp / "probe.axl"
    target = tmp / "app"

    def compile_file(path, code=0):
        target.unlink(missing_ok=True)
        run(BIN / "axlc", path, "-o", target, code=code)
        equal(target.is_file(), code == 0)

    def probe(body, expected=b"", status=0, reject=False):
        source.write_text(body + "\n")
        compile_file(source, 2 if reject else 0)
        if not reject:
            equal(run(target, code=status), expected)

    for body in [
        'let a = ["x", 1]', 'let mut a = ["x"] a[0] = 1',
        'let mut a = [1] a[0] = "x"',
        'let x: int = "a"', 'let x: string = 1', 'let x = 1 x = 2',
        'let mut x = 1 x = "bad"', 'let a = [1] a[0] = 2',
        'if 0 { let x = 1 } println(x)', 'if 1 { let x = 2 } else { println(x) }',
        'while 0 { let x = 3 } println(x)', 'println(10/0)',
    ]:
        probe('fn main() { ' + body + ' }', reject=True)
    for program in [
        'fn f() -> int { return "bad" }',
        'fn f(n: int) -> int { if n { return 1 } else { return "x" } }',
        'fn f(n: int) -> int { if n { return 1 } }',
        'require [Memory]\nfn main() { println(42) }',
    ]:
        probe(program, reject=True)
    probe('fn main() { region { let t = int_to_str(1) } let t = 42 println(t) }', b'42\n')
    probe('fn main() { let a = ["Ada", "Lin"] println(a[1]) for x in a { println(x) } }', b'Lin\nAda\nLin\n')
    probe('fn main() { let z = 0 println(10 / z) }', status=70)
    probe('fn main() { let x = -9223372036854775807 - 1 println(x / -1) }', status=72)
    probe('fn main() { println(10 / (3 - 3)) }', reject=True)
    probe('fn main() { let z = 0 println(z && 10 / z) println(1 || 10 / z) }', b'0\n1\n')
    probe('fn main() { let mut x: int = 1 x = 2 println(x) }', b'2\n')
    probe('fn main() { let m = arena_mark() if 1 { let s = int_to_str(7) } println(arena_used() - m) }', b'0\n')
    probe('fn worker(n: int) { return 0 }\nfn main() { let t = thread_spawn(worker, 1) arena_reset(32) thread_join(t) }', status=71)
    probe('fn main() { let m = arena_used() if 1 { let a = [2,3] println(a[0]) } println(arena_used() - m) }', b'2\n0\n')
    probe('fn main() { let mut a = [1] if 1 { a = [5] } let b = [7] println(a[0]) }', b'5\n')
    probe('fn main() { let m = arena_used() for i in 0..300 { let x = [i] } println(arena_used() - m) }', b'0\n')
    probe('fn id(s: str) -> string { return s }\nfn main() { println(id("ok")) }', b'ok\n')
    source.write_text('fn main() { if 0 { println("NO") } println("YES") }\n')
    out = tmp / "sample.s"
    run(BIN / "axlc_stage1", source, "-S", out, code=2)
    equal(out.exists(), False)
    probe("fn main() { let a = 53 let b = 11 println(a-b) println(b-a) }", b"42\n-42\n")
    probe("fn main() { let a = 53 let b = 11 println(a-(b*2)) }", b"31\n")
    # Signed division truncates toward zero, unlike Python floor division.
    for a, b in [(17, 5), (-17, 5), (17, -5), (-17, -5), (0, -1)]:
        q = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            q = -q
        probe(f"fn main() {{ let a = {a} let b = {b} println(a/b) }}", f"{q}\n".encode())

    probe('fn main() { let x = -9223372036854775807 let y = -1 println(x / y) }',
          b'9223372036854775807\n')
    probe('fn main() { let x = -9223372036854775807 - 1 println(x / 2) }',
          b'-4611686018427387904\n')

    # Reproducible differential checks against integer reference expressions.
    rng = random.Random(2419)
    expressions, expected = [], []
    for _ in range(64):
        a, b, c = (rng.randrange(1, 1000) for _ in range(3))
        expressions.append(f"println(({a} * {b} + {c}) / {b})")
        expected.append(str((a * b + c) // b))
    probe("fn main() {\n" + "\n".join(expressions) + "\n}", ("\n".join(expected) + "\n").encode())

    for p in sorted((ROOT / "examples").glob("*.axl")):
        compile_file(p)
    results = [b'Hello, Axiom!\nSecond line\n', b'32\n0\n', b'43008\n-3\n',
               b'42\n', b'42\n', b'499500\n0\n']
    files = sorted((ROOT / 'tests/pure_asm').glob('*.axl'))
    equal(len(files), len(results))
    for p, expected in zip(files, results):
        compile_file(p)
        equal(run(target), expected)
        if p.name.startswith("05"):
            lines = run("readelf", "--debug-dump=decodedline", target).decode()
            if not re.search(r'05_dwarf_debug.axl\s+4\s+0x', lines):
                raise AssertionError(lines)

    x, v = 1.0, 0.0
    for _ in range(1000):
        v -= .0001 / (2*x)**2
        x += v * .0001
    matrix = [[1 / ((i+j)*(i+j+1)//2+i+1) for j in range(8)] for i in range(8)]
    def mul(mat, u):
        return [sum(a*b for a, b in zip(row, u)) for row in mat]
    u = [1.] * 8
    for _ in range(20):
        v, u = u, mul(zip(*matrix), mul(matrix, u))
    norm = math.sqrt(sum(a*b for a, b in zip(u,v)) / sum(a*a for a in v))
    expected = [str(int(x*1e6)), '65535\n1572840', str(int(norm*1e6)/1e6), '2000']
    files = sorted((ROOT / 'examples/benchmarks').glob('*.axl'))
    equal(len(files), len(expected))
    for p, result in zip(files, expected):
        compile_file(p)
        equal(run(target).decode().strip(), result)


def check_package(tmp):
    tool = BIN / "axpm"
    run(tool, 'init', 'my_service', cwd=tmp)
    manifest, main = tmp / 'axiom.pkg', tmp / 'src/main.axl'
    equal(manifest.read_text().splitlines()[1], 'name = "my_service"')
    run(tool, 'test', cwd=tmp, code=1)
    (tmp / "tests").mkdir()
    entry = tmp / "tests/main.axl"
    entry.write_text("fn main() { return 3 }\n")
    run(tool, 'test', cwd=tmp, code=1)
    entry.write_text("fn main() { return 0 }\n")
    for cmd in ('build', 'run', 'test'):
        run(tool, cmd, cwd=tmp)
    manifest.write_text('user manifest')
    main.write_text('user code')
    run(tool, 'init', cwd=tmp, code=2)
    equal(manifest.read_text(), 'user manifest')
    manifest.unlink()
    run(tool, 'init', cwd=tmp, code=2)
    equal(main.read_text(), 'user code')
    equal(manifest.exists(), False)


def check_lsp():
    for line, column in [('// 10 / 0', None), ('println("10 / 0")', None),
                         ('println(10/0)', 11), ('println(10 / 0)', 13)]:
        doc = dict(uri="file:///test.axl", text="fn main() {\n"+line+"\n}")
        msg = dict(jsonrpc="2.0", method="textDocument/didOpen", params=dict(textDocument=doc))
        body = json.dumps(msg, separators=(',', ':')).encode()
        response = run(BIN/'axiom_lsp', data=b'Content-Length: %d\r\n\r\n'%len(body)+body)
        header, payload = response.split(b'\r\n\r\n', 1)
        equal(int(header.split(b':')[1]), len(payload))
        params = json.loads(payload)['params']
        equal(params['uri'], doc['uri'])
        diags = params['diagnostics']
        equal(len(diags), int(column is not None))
        if diags:
            equal(diags[0]['range'], dict(start=dict(line=1, character=column),
                                          end=dict(line=1, character=column+1)))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        check_programs(Path(folder))
        check_package(Path(folder))
        check_lsp()
    print("Regression, differential, benchmark, DWARF, package and LSP checks passed")
