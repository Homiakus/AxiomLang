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
