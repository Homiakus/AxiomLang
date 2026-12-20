"""Compare symbolic conclusions with bounded tests and concrete MIR witnesses."""
import ctypes
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import BIN, ROOT, run, equal

demo = ROOT/'examples/prove'
try:
    ctypes.CDLL('libz3.so.4')
except OSError:
    result = json.loads(run(BIN/'axpm','prove','--locked',cwd=demo,code=2))
    equal(result['status'],'UNKNOWN')
    print('Z3 unavailable: confirmed UNKNOWN, symbolic cases skipped')
    raise SystemExit(0)

flags = ('--locked','--policy','policy.toml')
result = json.loads(run(BIN/'axpm','prove',*flags,cwd=demo))
equal((result['status'], result['functions']['clamp']['paths']),('PASS',3))
equal(result['functions']['clamp']['violation_query'],'unsat')
equal(json.loads(run(BIN/'axpm','contracts',*flags,cwd=demo,code=2))['status'],'UNKNOWN')
equal(b'four executions agree' in run(BIN/'axpm','verify','--locked',cwd=demo),True)

with TemporaryDirectory() as tmp:
    folder = Path(tmp)/'demo'
    shutil.copytree(demo,folder)
    source = folder/'main.axl'
    rules = folder/'contracts.toml'

    def check(status, command='prove'):
        data = json.loads(run(BIN/'axpm',command,'--locked',cwd=folder,
                              code={'PASS':0,'FAIL':1,'UNKNOWN':2}[status]))
        equal(data['status'],status)
        if status == 'FAIL' and command == 'prove':
            equal(data['replayed'], True)
        return data

    source.write_text(source.read_text().replace('return high','return low'))
    bad = check('FAIL')['counterexample']
    equal(bad['inputs']['x'] > bad['inputs']['high'],True)
    equal(bad['result'],bad['inputs']['low'])

    def program(body, post, pre='x == x', domain='[-8,8]'):
        source.write_text('fn f(x:int) -> int {'+body+'} fn main(){}')
        rules.write_text(f'[functions.f]\ndomain={{x={domain}}}\nrequires=["{pre}"]\nensures=["{post}"]')

    full = '[-9223372036854775808,9223372036854775807]'
    program('return x+1','result == x+1',domain=full)
    counter = check('FAIL')['counterexample']
    equal((counter['inputs']['x'],counter['result']),((1<<63)-1,-(1<<63)))
    program('return x+1','result == x+1','x < 9223372036854775807',full)
    check('PASS')
    program('return x / -1','result == -x',domain=full)
    equal(check('FAIL')['counterexample']['code'],72)
    program('return x','result == x','x != x')
    check('UNKNOWN')
    for body,post,status in [
        ('return x * x','result >= 0','PASS'),
        ('return 10 / x','result == result','FAIL'),
        ('return x / 2','result * 2 <= x','FAIL'),
        ('return x != 0 && 10 / x > 0','result == 0 or result == 1','PASS'),
        ('let mut y = x if x < 0 { y = -x } return y','result >= 0','PASS'),
        ('if x > 3 {return 4} return x','result <= 3','FAIL'),
        ('if x < -9 {return 1/0} return x','result == x','PASS'),
    ]:
        program(body,post)
        check(status)
        check(status,'contracts')
    for body in ['while 0 {} return x','return f(x)','println(x) return x']:
        program(body,'result == x')
        check('UNKNOWN')
    program('return x','result == x / 1')
    check('UNKNOWN')
print('Symbolic MIR, signed overflow, guarded traps and concrete replay passed')
