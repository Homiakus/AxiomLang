"""Independent semantic checks. Fail on wrong output or exit status."""
import json
import random
import sys
from verify import BIN, ROOT, equal

sys.path.insert(0, str(ROOT / 'tools'))
from mir import Lower, Machine, compare

source = (ROOT / 'examples/20_scalar_control.axl').read_text()
ir = Lower(source).parse()
equal(Machine(json.loads(json.dumps(ir))).run(), (0, b'88\n'))
equal(compare(source, BIN/'axlc'), (0, b'88\n'))
effects = Lower('fn main() { f() } fn f() { g() } fn g() { println(1) }').parse()
equal(effects['functions']['main']['effects'], ['IO'])
for invalid in ('require [] fn main() { f() } fn f() { println(1) }',
                'fn main() { let x = 0 x = 1 }', 'fn main() { if 0 { let x = 1 } return x }',
                'fn main() { x() }', 'fn main() { let s: int = "string" }'):
    try:
        Lower(invalid).parse()
    except ValueError:
        continue
    raise AssertionError(invalid)

for text, status in [('let d = 0 println(8/d)', 70), ('let x = -9223372036854775807 - 1 println(x / -1)', 72),
                     ('return 7', 7), ('let z = 0 println(z && (1/z)) println(1 || 1/z)', 0)]:
    equal(compare('fn main() { '+text+' }', BIN/'axlc')[0], status)

rng = random.Random(2307)
for i in range(64):
    a, b, c = [rng.randint(-4096, 4096) or 1 for _ in range(3)]
    op = rng.choice(['+', '-', '*', '/'])
    cmp = rng.choice(['<', '<=', '==', '!=', '>', '>='])
    program = f'''
fn f(a: int, b: int) -> int {{
    if a {cmp} b {{ return a {op} b }}
    return (a + b) * 3
}}
fn main() {{
    let mut x = {a}
    let mut j = 0
    while j < 5 {{
        x = f(x, {b}) + {c}
        j = j + 1
    }}
    println(x)
    return 0
}}
'''
    try:
        compare(program, BIN/'axlc')
    except Exception:
        print(program, file=sys.stderr)
        raise
print('MIR, SSA edge arguments, effects and 69 native comparisons passed')
