"""Compare the three self-hosted passes with the independent assembly frontend."""
from pathlib import Path
from tempfile import TemporaryDirectory
from verify import BIN, ROOT, equal, run


def check(tmp):
    src = tmp / "input.axl"
    asm = tmp / "program.s"
    obj = tmp / "program.o"
    app = tmp / "program"
    for source, output in [
        ('fn main() { if 0 { println("NO") } println("YES") }', b"YES\n"),
        ('fn fib(n: int) -> int { if n <= 1 { return n } return fib(n-1)+fib(n-2) }'
         ' fn main() { println(fib(10)) }', b"55\n"),
        ('fn main() { let mut i = 1 let mut p = 1 while i <= 6 { p = p*i i = i+1 } println(p) }', b'720\n'),
        ('fn same(a: str, b: str) -> int { return a == b } '
         'fn main() { println(same(substr("abc",1,2),"bc")) println("hello" + " world") }', b'1\nhello world\n'),
        ('fn main() { let z = 0 println(z && 10/z) println(3 * (2+5) - 17/3) }', b'0\n16\n'),
    ]:
        src.write_text(source + '\n')
        run(BIN/'axlc', src, '-o', app)
        equal(run(app), output)
        for stage in ('boot1', 'boot2', 'boot3'):
            asm.write_bytes(run(BIN/stage, src))
            run('as', '-o', obj, asm)
            run('ld', '-o', app, ROOT/'build/bootrt.o', obj)
            equal(run(app), output)
    for source in ['fn main() { let x = 0 x = 1 }', 'fn main() { println(missing) }',
                   'fn main() { while 1 {', 'fn main() { println("a" - 1) }']:
        src.write_text(source + '\n')
        for stage in ('boot1', 'boot2', 'boot3'):
            run(BIN/stage, src, code=2)


with TemporaryDirectory() as directory:
    check(Path(directory))
print('Bootstrap assembly and ELF fixed point, executable and rejection checks passed')
