"""Drive the AxiomLang compiler itself through both typed engines and the legacy chain."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from verify import ROOT, BIN, equal, run

sys.path.insert(0, str(ROOT/'tools'))
from mir import Lower, Machine, optimize, link

source = ROOT / 'bootstrap/compiler.axl'
runtime = ROOT / 'build/bootrt.o'
expected = (ROOT / 'build/pass2/compiler.s').read_bytes()
elf = (BIN/'boot3').read_bytes()
ir = Lower(source.read_text()).parse()
optimized = optimize(ir)
for program in [ir, optimized]:
    vm = Machine(program, budget=5_000_000, argv=[b'compiler', b'source.axl'],
                 files={b'source.axl': source.read_bytes()})
    equal(vm.run(), (0, expected))

with TemporaryDirectory() as folder:
    tmp = Path(folder)
    for i, program in enumerate((ir, optimized)):
        app = tmp / f'compiler{i}'
        link(program, app, runtime)
        result = run(app, source)
        if result != expected:
            raise AssertionError('bootstrap assembly differs')
        asm, obj, output = tmp/'compiler.s', tmp/'compiler.o', tmp/'compiler'
        asm.write_bytes(result)
        run('as', '-o', obj, asm)
        run('ld', '-o', output, runtime, obj)
        if output.read_bytes() != elf:
            raise AssertionError('bootstrap binary differs')
        if run(output, source) != expected:
            raise AssertionError('regenerated compiler is not a fixed point')
print(f'Cross-bootstrap passed for both IR forms: {len(expected)} assembly bytes, {len(elf)} ELF bytes')
