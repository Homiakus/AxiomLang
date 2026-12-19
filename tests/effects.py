from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from verify import BIN, equal, run

with TemporaryDirectory() as tmp:
    path = Path(tmp) / 'effects.axl'
    for right, expression in [
        ('IO', 'println(42)'), ('Thread', 'chan_create(2)'),
        ('Network', 'tcp_listen(0)'), ('Time', 'time_ns()'),
        ('Memory', 'int_to_str(12)'), ('Syscall', 'sys_call(39,0,0,0)'),
    ]:
        for grant in (False, True):
            rights = {'Memory','IO','Thread','Network','Time','Syscall'}
            if not grant:
                rights.remove(right)
            path.write_text('require [' + ', '.join(sorted(rights)) + ']\n'
                            'fn leaf() { '+expression+' }\nfn middle() { leaf() }\nfn main() { middle() }\n')
            res = subprocess.run([BIN/'axlc', path, '-o', Path(tmp)/'app'], capture_output=True, timeout=5)
            equal(res.returncode, 0 if grant else 2)
            if not grant:
                equal(('capability denied: '+right).encode() in res.stderr, True)
    for stmt in ['println()', 'len(1,2)', 'sys_call(39,0,0,0)', 'time_ns(1)', 'map_set(1,2)']:
        path.write_text('fn main() { '+stmt+' }\n')
        equal(subprocess.run([BIN/'axlc', path], capture_output=True, timeout=5).returncode, 2)
print('Builtin effect and arity checks passed')

with TemporaryDirectory() as tmp:
    source = Path(tmp) / "region.axl"
    app = Path(tmp) / "program"
    for body in [
        "let mut a = [1] region { a = [2] }",
        "region { let a = [1] return a }",
        "region { let a = [1] } println(a[0])",
        "region { let a = [1] arena_reset(32) }",
        "region { let a = [1] leak(a) }",
        "region { let a = [1] ",
    ]:
        source.write_text("fn leak(a) { return a }\nfn main() { " + body + " }\n")
        equal(subprocess.run([BIN/'axlc', source, '-o', app], capture_output=True, timeout=5).returncode, 2)
    source.write_text('fn main() { let p = [42] let m = arena_used() '
                      'region { let a = [2,3] println(a[0]) } '
                      'println(p[0]) println(arena_used() - m) }\n')
    run(BIN/'axlc', source, '-o', app)
    equal(run(app), b'2\n42\n0\n')
    run(BIN/'axlc', 'examples/21_region.axl', '-o', app)
    equal(run(app), b'0\n')
print('Explicit arena region checks passed')
