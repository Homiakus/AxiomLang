"""Contract execution through the actual AXPM command and installed modules."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import BIN, ROOT, run, equal

demo = ROOT/'examples/contracts'
flags = ('--locked','--policy','policy.toml','--contracts','contracts.toml')
passed = json.loads(run(BIN/'axpm','contracts',*flags,cwd=demo))
equal(passed['status'],'PASS')
equal(passed['functions']['triangular'],dict(checked=101,excluded=10,invariant_visits=5151))
equal(b'four executions agree' in run(BIN/'axpm','verify',*flags,cwd=demo), True)

with TemporaryDirectory() as folder:
    root = Path(folder)
    for path in demo.iterdir():
        if path.is_file():
            (root/path.name).write_bytes(path.read_bytes())
    source, rules = root/'main.axl',root/'contracts.toml'

    def check(status, command='contracts', extra=()):
        data = json.loads(run(BIN/'axpm', command, *extra, cwd=root,
                              code={'FAIL':1,'UNKNOWN':2,'PASS':0}[status]))
        equal(data['status'],status)
        return data

    source.write_text(source.read_text().replace('return sum','return sum + 1'))
    bad = check('FAIL',extra=flags)
    equal(bad['counterexample']['inputs'],{'n':0})
    equal(bad['counterexample']['values'],{'n':0,'result':1})
    equal(bad,check('FAIL','verify',flags))
    source.write_text((demo/'main.axl').read_text().replace('sum + i','sum + i + 1'))
    bad = check('FAIL')['counterexample']
    equal(bad['kind'],'invariant')
    equal(bad['values'],{'i':1,'sum':2,'n':1})
    source.write_text('fn f(x:int) -> int {return x+1} fn main(){}')
    base = '[functions.f]\ndomain={x=[0,5]}\nensures=["result == x+1"]\n'
    rules.write_text(base)
    equal(check('PASS')['functions']['f']['checked'],6)
    for invalid in ['requires=["x<0"]','invariant=["x>0"]','requires=["unknown==1"]',
                    'requires=["open(1) == 0"]','requires=["1 / 0 == 2"]','extra=1']:
        rules.write_text(base+invalid)
        check('UNKNOWN')
    for invalid in ['[true,3]', '[4,2]', '[0,10000]', '[-9223372036854775808,9223372036854775807]']:
        rules.write_text(base.replace('[0,5]',invalid))
        check('UNKNOWN')
    rules.write_text(base.replace('[0,5]','[9223372036854775807,9223372036854775807]'))
    equal(check('FAIL')['counterexample']['values']['result'],-(1<<63))
    rules.write_text(base)
    for body in ('println(x) return x+1','while 1 {} return x','return f(x)'):
        source.write_text('fn f(x:int) -> int {'+body+'} fn main(){}')
        check('UNKNOWN')
    source.write_text('fn f(x:int) -> int {return 10/x} fn main(){}')
    equal(check('FAIL')['counterexample']['code'],70)
    source.write_text('fn f(x:int,y:int) -> int {return x/y} fn main(){}')
    rules.write_text('[functions.f]\ndomain={x=[-4,4],y=[-2,2]}\n'
                     'requires=["y != 0"]\nensures=["result == x/y"]')
    equal(check('PASS')['functions']['f']['checked'],36)
    source.write_text('fn f(x:int) -> int {return g(x)} fn g(y:int) -> int {return y} fn main(){}')
    rules.write_text(base.replace('x+1','x')+'[functions.g]\ndomain={y=[1,5]}\n'
                     'requires=["y>0"]\nensures=["result == y"]')
    bad = check('FAIL')['counterexample']
    equal((bad['kind'],bad['function'],bad['entry']),('requires','g','f'))
    source.write_text('fn f(x:int) -> int {while 0 {} if x<0 {while 0 {}} return x+1} fn main(){}')
    rules.write_text(base+'invariant=["x>=0"]')
    equal('never reached' in check('UNKNOWN')['error'], True)
    rules.unlink()
    check('UNKNOWN')
print('Bounded contracts, loop invariants, gate and counterexamples passed')

evidence = json.loads(run(BIN/'axpm','verify','--json',*flags,cwd=demo))
equal(evidence['status'],'PASS')
equal(evidence['policy']['status'],'PASS')
equal(evidence['contracts'],passed)
equal(sorted(evidence['executions']),['axlc','mir','optimized_mir','optimized_native'])
equal(len({r['stdout_sha256'] for r in evidence['executions'].values()}),1)
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    for path in demo.iterdir():
        if path.is_file():
            (root/path.name).write_bytes(path.read_bytes())
    (root/'policy.toml').write_text('allow=[]')
    denied = json.loads(run(BIN/'axpm','verify','--json',*flags,cwd=root,code=1))
    equal((denied['status'],denied['contracts'],denied['executions']),('FAIL',None,{}))
    (root/'policy.toml').write_bytes((demo/'policy.toml').read_bytes())
    (root/'contracts.toml').write_text('[functions.triangular]\ndomain={n=[1,1]}\nensures=["result == 2"]')
    failed = json.loads(run(BIN/'axpm','verify','--json',*flags,cwd=root,code=1))
    equal((failed['contracts']['counterexample']['inputs'], failed['executions']),({'n':1},{}))
    (root/'axiom.lock').unlink()
    equal(json.loads(run(BIN/'axpm','verify','--json',*flags,cwd=root,code=2))['status'],'UNKNOWN')
print('Combined JSON verification evidence passed')
