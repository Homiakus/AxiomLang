"""Installed AXPM integration and conservative policy checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from verify import BIN, ROOT, run, equal

demo = ROOT / 'examples/effect_policy'


def check(folder, *args, code=0, command='audit'):
    return json.loads(run(BIN/'axpm',command,*args,code=code,cwd=folder))


equal(check(demo)['status'], 'INVENTORY')
equal(check(demo, '--locked','--policy','allow.toml')['status'], 'PASS')
denied = check(demo,'--locked','--policy','deny.toml',code=1)
equal(denied['violations'], [dict(function='execute', effect='IO',
                                  path=['execute','report','println'])])
equal(check(demo,'--locked','--policy','deny.toml',code=1,command='verify'), denied)
equal(b'four executions agree' in run(BIN/'axpm','verify','--locked','--policy','allow.toml',cwd=demo), True)
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/'axiom.pkg').write_bytes((demo/'axiom.pkg').read_bytes())
    source = root/'main.axl'
    policy = root/'rules.toml'
    args = ('--policy',policy)
    source.write_text('fn a(){b()} fn b(){a() println(1)} fn main(){a()}')
    policy.write_text('allow=[]\n[functions]\na=["IO"]')
    result = check(root,*args,code=1)
    equal(result['violations'][-1]['path'], ['main','a','b','println'])
    equal(len(result['violations']),3)
    equal(check(root,*args,code=1),result)
    for stmt, effects in [
        ('let x = "a" + "b"', ['Memory']),
        ('let mut x = [1] x[0] = 2', ['Memory','Mutation']),
        ('let m = map_create(2) map_set(m,"k",1)', ['Memory','Mutation']),
        ('let x = read_file("missing")', ['FileRead','IO','Memory']),
        ('let x = arg(1)', ['Args']), ('exit(1)', ['Exit']),
    ]:
        source.write_text('fn main(){' + stmt + '}')
        equal(check(root)['functions']['main']['effects'],effects)
    source.write_text('fn main(){time_ns()}')
    equal(check(root,code=2)['status'],'UNKNOWN')
    source.write_text('fn main(){}')
    for invalid in ['allow=["Io"]','allow=[]\n[functions]\nmissing=[]','other=[]','']:
        policy.write_text(invalid)
        equal(check(root,*args,code=2)['status'],'UNKNOWN')
    source.write_text('fn main(){println(1)}')
    policy.write_text('allow=[]')
    equal(check(root,*args,code=1,command='verify')['status'],'FAIL')
    equal(check(root,'--locked',code=2)['status'],'UNKNOWN')
print('Effect inventory, policy, recursion and verification gate passed')
