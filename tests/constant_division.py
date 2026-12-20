"""Exercise native division independently of MIR and floating-point arithmetic."""
from pathlib import Path
import random
import subprocess
import tempfile

from verify import BIN

rng = random.Random(917)
limit = 1 << 63
divisors = sorted({1, 3, 5, 7, 10, 1000, limit-1,
                   *(2**i + offset for i in range(1,63) for offset in (-1,0,1)),
                   *(rng.randrange(1,limit) for _ in range(40))})
values = [-limit, -limit+1, -1, 0, 1, limit-1]
values += [rng.randrange(-limit,limit) for _ in range(25)]


def literal(n):
    return '(-9223372036854775807 - 1)' if n == -limit else str(n)


with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp)/'div.axl'
    exe = Path(tmp)/'div'
    count = 0
    for start in range(0,len(divisors),16):
        batch = divisors[start:start+16]
        nums = values + [v for d in batch for x in (d, (limit-1)//d*d)
                         for v in (x-1,x,-x,-x-1)]
        calls = ' '.join(f'println(x / {d})' for d in batch)
        args = ','.join(map(literal,nums))
        src.write_text(f'fn probe(x: int) {{ {calls} }} fn main() {{ for v in [{args}] {{ probe(v) }} }}')
        subprocess.run([BIN/'axlc',src,'-o',exe],check=True,stdout=subprocess.DEVNULL)
        asm = subprocess.check_output(['objdump','-d','--disassemble=ax_fn_probe',exe])
        if b'<ax_fn_probe>:' not in asm or b'idiv' in asm:
            raise AssertionError('literal division was not lowered')
        out = subprocess.check_output([exe],timeout=5).splitlines()
        if len(out) != len(nums)*len(batch):
            raise AssertionError('missing quotient')
        for i, result in enumerate(out):
            x,d = nums[i//len(batch)],batch[i%len(batch)]
            expected = (abs(x)//d) * (-1 if x<0 else 1)
            if int(result) != expected:
                raise AssertionError((x,d,result,expected))
        count += len(out)
print(f'Native literal division passed: {count} quotients, {len(divisors)} divisors')

# Even x / 1 must evaluate an effectful dividend exactly once.
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp)/'effects.axl'
    exe = Path(tmp)/'effects'
    src.write_text('''fn value() -> int { println(99) return -31 }
fn main() { println(value()/1) println(value()/8) println(value()/7) }''')
    subprocess.run([BIN/'axlc',src,'-o',exe],check=True,stdout=subprocess.DEVNULL)
    actual = subprocess.check_output([exe],timeout=5)
    if actual != b'99\n-31\n99\n-3\n99\n-4\n':
        raise AssertionError(actual)
