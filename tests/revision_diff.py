"""Compare installed AXPM project snapshots, including dependency changes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import BIN, equal, run

spec = '''[functions.score]
domain = { x = [-9,9] }
ensures = ["result >= 0"]
'''
entry = 'fn score(x:int) -> int {return inner(x)} fn main(){println(score(3))}'


def project(folder):
    lib = folder/'lib'
    lib.mkdir(parents=True)
    (lib/'axiom.pkg').write_text('[package]\nname="lib"\nversion="1"\nentry="lib.axl"')
    (folder/'axiom.pkg').write_text('[package]\nname="demo"\nversion="1"\nentry="main.axl"\n'
                                    '[dependencies]\nlib="lib"')
    (folder/'main.axl').write_text(entry)
    (folder/'contracts.toml').write_text(spec)
    (lib/'lib.axl').write_text('fn inner(x:int) -> int {return x*x}')
    run(BIN/'axpm','lock',cwd=folder)


with TemporaryDirectory() as tmp:
    base, candidate = Path(tmp)/'base', Path(tmp)/'candidate'
    project(base)
    project(candidate)
    lib = candidate/'lib/lib.axl'

    def diff(status='PASS'):
        data = json.loads(run(BIN/'axpm','diff','--baseline',base,'--locked',
                              cwd=candidate,code={'PASS':0,'FAIL':1,'UNKNOWN':2}[status]))
        equal(data['status'], status)
        return data

    equal(diff()['compared'],19)
    lib.write_text('fn inner(x:int) -> int {return 0 + x*x}')
    diff('UNKNOWN')
    run(BIN/'axpm','lock',cwd=candidate)
    result = diff()
    equal(result['baseline_sha256'] != result['candidate_sha256'], True)
    (candidate/'contracts.toml').write_text('invalid')
    lib.write_text('fn inner(x:int) -> int {return x*x+1}')
    run(BIN/'axpm','lock',cwd=candidate)
    mismatch = diff('FAIL')
    equal(mismatch['mismatches'],19)
    equal(mismatch['counterexample'],dict(function='score',inputs={'x':0},baseline=0,candidate=1))
    equal(mismatch,diff('FAIL'))
    lib.write_text('fn inner(x:int) -> int {return -1}')
    run(BIN/'axpm','lock',cwd=candidate)
    equal(diff('FAIL')['stage'],'candidate_contracts')
    lib.write_text('import "detail.axl"')
    (lib.parent/'detail.axl').write_text('\nfn inner(x:int) -> int {let data=read_file("absent") return x*x}')
    run(BIN/'axpm','lock',cwd=candidate)
    effects = diff('FAIL')
    equal(effects['stage'],'effects')
    equal(effects['locations']['inner'],dict(package='lib',file='detail.axl',line=2))
    equal(effects['locations']['score'],dict(package='demo',file='main.axl',line=1))
    equal('baseline_check' in effects,False)
    equal(dict(function='score',effect='FileRead',path=['score','inner','read_file'])
          in effects['new_effects'],True)
    lib.write_text('fn inner(x:int) -> int {return time_ns()}')
    run(BIN/'axpm','lock',cwd=candidate)
    equal(diff('UNKNOWN')['stage'],'candidate_audit')
    lib.write_text('fn inner(x:int) -> int {return x*x}')
    run(BIN/'axpm','lock',cwd=candidate)
    (candidate/'main.axl').write_text('fn main(){println(1)}')
    equal(diff('FAIL')['missing'],['score'])
    (candidate/'main.axl').write_text(entry)
    (base/'contracts.toml').write_text(spec.replace('>= 0','< 0'))
    equal(diff('UNKNOWN')['stage'],'baseline_contracts')
    (base/'axiom.lock').unlink()
    diff('UNKNOWN')
print('Revision comparison, minimal witnesses and transitive effect checks passed')
