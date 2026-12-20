"""Typed lowering, machine and native ABI cross checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys

from verify import BIN, ROOT, equal

sys.path.insert(0, str(ROOT/'tools'))
from mir import Lower, Machine, compare

for number in (1,2,3,4,5,6,7,9):
    path, = (ROOT/'tests/integration').glob(f'{number:02}_*.axl')
    compare(path.read_text(), BIN/'axlc')
for number in (1,3):
    path, = (ROOT/'examples/benchmarks').glob(f'{number:02}_*.axl')
    compare(path.read_text(), BIN/'axlc')

for source, expected in [
    ('fn main() { let a = ["Ada","Lin"] println(a[1]) for x in a { println(x) } }', b'Lin\nAda\nLin\n'),
    ('fn main() { let s = "Привет" println(len(s)) println(substr(s,0,4)) }', '12\nПр\n'.encode()),
    ('fn main() { let mut word = "one" if 1 { word = "two" } println(word) }', b'two\n'),
    ('fn main() { let a = map_create(16) map_set(a,"k",41) println(map_get(a,"k")+1) }', b'42\n'),
    ('fn root(n: f64) -> f64 { return f64_sqrt(n) } fn main() { let x: f64 = f64_from_int(2) println(f64_to_str(root(x))) }', b'1.414213\n'),
    ('fn main() { let a = [0,1] let mut b = a b[1] = 42 println(a[1]) }', b'42\n'),
]:
    ir = Lower(source).parse()
    equal(Machine(json.loads(json.dumps(ir))).run(),(0,expected))
    equal(compare(source,BIN/'axlc'),(0,expected))
equal(compare('fn main() { let a = [1] let x = a[2] }',BIN/'axlc')[0],1)

with TemporaryDirectory() as folder:
    path = Path(folder)/'invalid.axl'
    for expr in ['len(7)', 'char_at(7, 0)', 'substr("ok", "x", 2)', 'f64_sqrt(1)',
                 'to_int(10)', 'int_to_str("hello")', 'map_get(1, 2)', 'f64_to_int("oops")']:
        source = f'fn main() {{ let wrong = {expr} }}'
        path.write_text(source)
        result = subprocess.run([BIN/'axlc',path,'-o',Path(folder)/'app'],capture_output=True,timeout=5)
        equal(result.returncode,2)
        equal(b'type mismatch' in result.stderr,True)
        try:
            Lower(source).parse()
        except ValueError:
            continue
        raise AssertionError(expr)

for source in ['fn main(){ let mut x = "str" x = 3 }',
               'fn main(){ let a = [1,"b"] }',
               'fn main(){ let a = [1] a[0] = 2 }',
               'fn main(){ let mut a = [1] a[0] = "s" }',
               'fn main(){ let x = f64_from_int(1) println(x + 1) }',
               'fn main(){ println(f(3)) } fn f(a: str) -> str { return a }',
               'fn main(){ let a = [1] if 1 { println(a[0]) } else { println(a["x"]) } }',
               'struct P {x: int} fn main() {let x = {x: "bad"} }',
               'require [IO] fn main(){ let x = "one" + "two" }']:
    try:
        Lower(source).parse()
    except ValueError:
        continue
    raise AssertionError(source)
print('Typed IR, ABI, aggregate and rejection checks passed')

equal(compare((ROOT/'examples/22_typed_pipeline.axl').read_text(),BIN/'axlc'),
      (0,b'Samples\n2\n5.000000\n'))

# Exercise the assembler frontend directly, independently of MIR lowering.
with TemporaryDirectory() as folder:
    path = Path(folder)/'array.axl'
    app = Path(folder)/'app'
    for body in [
        'let a = [1, f64_from_int(2)]',
        'let a = [f64_from_int(2), 1]',
        'let a = [1] println(a["x"])',
        'let mut a = [1] a[f64_from_int(0)] = 1',
        'let mut a = [1] a[0] = f64_from_int(1)',
        'let mut a = [f64_from_int(1)] a[0] = 1',
        'let a = [1] let b = a let x = f64_sqrt(b[0])',
        'let a = [f64_from_int(1)] for x in a { println(x) }',
        'let a = 7 println(a[0])',
        'let mut a = f64_from_int(2) a[0] = 1',
        'for x in 42 { println(x) }',
        'for x in 0.."bad" { println(x) }',
    ]:
        path.write_text('fn main() { ' + body + ' }')
        result = subprocess.run([BIN/'axlc',path,'-o',app], capture_output=True,timeout=5)
        if result.returncode != 2 or b'type mismatch' not in result.stderr or app.exists():
            raise AssertionError((body,result))

equal(compare('''fn main() {
    let mut a = [f64_from_int(1), f64_from_int(4)]
    a[0] = f64_sqrt(a[1])
    let x: f64 = a[0]
    println(f64_to_str(x))
    println(len(a))
    for v in a { println(f64_to_str(v)) }
}''', BIN/'axlc'), (0,b'2.000000\n2\n2.000000\n4.000000\n'))
print('Native array and range checks passed')

equal(compare((ROOT/'examples/23_record_arrays.axl').read_text(), BIN/'axlc'),
      (0, b'B\n2.000000\n'))

records = 'struct Point { x: int, y: int } struct Label { title: str } '
setup = 'let mut p = {x: 1, y: 2} let l = {title: "A"} '
bad_records = [
    'struct P { x: int, x: int } fn main() {}',
    'struct P { x: int } struct P { y: int } fn main() {}',
    'struct P { x: int } struct Q { x: str } fn main() {}',
    'struct P { x: invalid } fn main() {}',
]
for body in [
    'let q = {x: 1}', 'let q = {y: 1, x: 2}', 'let q = {x: 1, x: 2}',
    'let q = {x: 1, y: 2, title: "A"}', 'let q = {x: "bad", y: 2}',
    'let q = {missing: 1}', 'p = l', 'p.x = "bad"', 'p.title = "bad"',
    'println(p.title)', 'println(p.missing)', 'println(len(p))',
    'let a = [p, l]', 'let mut a = [p] a[0] = l',
    'for v in [p] { println(v.title) }', 'println(f64_to_str(p.x))',
]:
    bad_records.append(records + 'fn main() { ' + setup + body + ' }')
def reject_records(sources):
    """Require both frontends to reject each program before producing an ELF."""
    with TemporaryDirectory() as folder:
        path = Path(folder)/'record.axl'
        app = Path(folder)/'app'
        for source in sources:
            path.write_text(source)
            result = subprocess.run([BIN/'axlc',path,'-o',app],capture_output=True,timeout=5)
            if result.returncode != 2 or b'type mismatch' not in result.stderr or app.exists():
                raise AssertionError((source,result))
            try:
                Lower(source).parse()
            except ValueError:
                continue
            raise AssertionError(source)


reject_records(bad_records)
print(f'Native and MIR record rejection checks passed ({len(bad_records)})')

equal(compare((ROOT/'examples/24_record_functions.axl').read_text(), BIN/'axlc'),
      (0, b'B\n24\n'))
equal(compare('''
struct P { x: int }
struct Q { y: int }
fn main() { let q: Q = step({y: 42}, 3) println(q.y) }
fn step(q: Q, n: int) -> Q {
    if n == 0 { return q }
    return step(q, n - 1)
}
''', BIN/'axlc'), (0, b'42\n'))

signatures = [
    'fn f(p: Missing) {} fn main() {}',
    'fn f() -> Missing {return 1} fn main() {}',
    'fn main() {let a: Missing = 1}',
    'struct int {n: int} fn main() {}',
    'fn main(p: P) {println(p.x)}',
    'fn main() -> P {return {x: 1}}',
    'fn f(p: P) -> Q {return p} fn main() {}',
    'fn f(p: P) -> int {return p.y} fn main() {}',
    'fn f(p: P) {} fn main() {f({y: 1})}',
    'fn f(p: P) {} fn main() {f(1)}',
    'fn main() {let mut a: P = {y: 1}}',
    'fn main() {let a: P = {x: 1} a.x = 2}',
    'fn f() -> P {return {x: 1}} fn main() {let a: Q = f()}',
    'fn f() -> P {return {x: 1}} fn main() {println(f().y)}',
]
reject_records('struct P { x: int } struct Q { y: int } ' + body for body in signatures)
print(f'Named record signature checks passed ({len(signatures)} rejections)')

equal(compare((ROOT/'examples/25_nested.axl').read_text(), BIN/'axlc'),
      (0, b'Lab\n24\n4\n1\n2\n'))
equal(compare('''fn main() {
    let mut matrix = [[1,2],[3,4]]
    matrix[0] = [5,6]
    let mut row = matrix[1]
    row[0] = 7
    println(matrix[0][1] + matrix[1][0])
    let names = [[["nested"]]]
    println(names[0][0][0])
    let values = [[f64_from_int(9)]]
    println(f64_to_str(f64_sqrt(values[0][0])))
}''', BIN/'axlc'), (0, b'13\nnested\n3.000000\n'))

nested = [
    'let a = {inner: {y: 1}}',
    'let a = {inner: 1}',
    'let mut a = {inner: {x: 1}} a.inner = {y: 2}',
    'let a = {inner: {x: 1}} println(a.inner.y)',
    'let a = [[1],["bad"]]',
    'let a = [[1],[[2]]]',
    'let a = [[{x: 1}],[{y: 1}]]',
    'let mut a = [[1]] a[0] = ["bad"]',
    'let a = [[1]] println(a[0][0][0])',
    'let a = [[1]] println(len(a[0][0]))',
    'let a = [[1]] for row in a { println(row) }',
]
prefix = 'struct Wrap {inner: P} struct P {x: int} struct Q {y: int} '
reject_records(prefix + 'fn main() { ' + body + ' }' for body in nested)
print(f'Nested aggregate checks passed ({len(nested)} rejections)')

# Rank constraints must survive calls, including inconsistent recursive equations.
equal(compare('fn cell(m) {return m[0][0]} fn main() {println(cell([[42]]))}',
              BIN/'axlc'), (0, b'42\n'))
try:
    Lower('fn bad(x) {return bad([x])} fn main() {bad(1)}').parse()
except ValueError as err:
    equal('inconsistent array rank' in str(err), True)
else:
    raise AssertionError('infinite array rank accepted')
