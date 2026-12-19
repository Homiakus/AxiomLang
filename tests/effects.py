from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from verify import BIN, equal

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
