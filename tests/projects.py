"""Check local diamond resolution, lock drift, test discovery and install layout."""
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from verify import ROOT, equal, run


def package(folder, source, dependencies=""):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'axiom.pkg').write_text(
        f'[package]\nname = "{folder.name}"\nversion = "1"\nentry = "lib.axl"\n'
        f'[dependencies]\n{dependencies}\n')
    (folder / 'lib.axl').write_text(source + '\n')


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    run('make', 'install', f'DESTDIR={tmp}', 'INSTALL_PREFIX=/bin', cwd=ROOT)
    app = root / 'demo'
    package(root / 'common', 'fn base() { return 20 }')
    package(root / 'first', 'fn a() { return base() }', 'common = "../common"')
    package(root / 'second', 'fn b() { return base() + 2 }', 'common = "../common"')
    package(app, 'fn main() { println(a()+b()) }',
            'first = {path="../first",version="1"}\nsecond = "../second"')

    def axpm(*args, code=0):
        return run(root / 'bin/axpm', *args, code=code, cwd=app)

    axpm('build', '--locked', code=2)
    axpm('lock')
    before = (app / 'axiom.lock').read_bytes()
    axpm('lock')
    equal(before, (app / 'axiom.lock').read_bytes())
    equal(axpm('tree').count(b'common 1 ->'), 1)
    axpm('check', '--locked')
    (app/'rules.toml').write_text('allow=["IO"]\n[functions]\nbase=[]')
    report = json.loads(axpm('audit', '--locked', '--policy', 'rules.toml'))
    equal(report['status'], 'PASS')
    equal(report['functions']['base']['effects'], [])
    equal(report['functions']['main']['effects'], ['IO'])
    equal(b'four executions agree, exit 0' in axpm('verify', '--locked'), True)
    equal(b'four executions agree' in axpm('verify'), True)
    axpm('build', '--locked')
    equal(run(app/'target/demo'), b'42\n')
    equal(axpm('run', '--locked').splitlines()[-1], b'42')
    tests = app / 'tests'
    tests.mkdir()
    (tests/'one.axl').write_text('fn main() { return a()-20 }')
    (tests/'two.axl').write_text('fn main() { return b()-22 }')
    equal(axpm('test', '--all', '--locked').count(b'PASS tests/'), 2)
    (tests/'two.axl').write_text('fn main() { return 3 }')
    axpm('test', '--all', code=3)
    (root/'common/lib.axl').write_text('fn base() { return 21 }')
    axpm('run', '--locked', code=2)
    axpm('verify', '--locked', code=2)
    package(root/'common', 'fn base() { return 0 }', 'demo = "../demo"')
    axpm('lock', code=2)
    equal(before, (app/'axiom.lock').read_bytes())
print('Local graph, lock, install and test discovery checks passed')
