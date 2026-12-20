"""AXPM local package graph. Only explicitly requested project commands use Python."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

COMPILER = Path(__file__).resolve().with_name("axlc_asm")
NAME = re.compile(r"[A-Za-z0-9_-]+")
IMPORT = re.compile(r'^\s*import\s+"([^"]+)"\s*;?\s*(?://.*)?$')


def inside(root, path):
    if not isinstance(path, str) or Path(path).is_absolute():
        raise ValueError(f"expected relative path in {root}")
    p = (root / path).resolve(strict=True)
    if not p.is_relative_to(root):
        raise ValueError(f"file outside package: {p}")
    return p


def expand(root, entry, origins=None, package=None):
    """Flatten imports once, relative to the package root, retaining source order."""
    seen, active, lines = set(), set(), []

    def visit(path):
        if path in active:
            raise ValueError(f"import cycle at {path}")
        if path in seen:
            return
        active.add(path)
        for number, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
            match = IMPORT.fullmatch(line)
            if match:
                visit(inside(root, match[1]))
            elif re.match(r'^\s*import\b', line):
                raise ValueError(f"invalid import in {path}: {line}")
            else:
                lines.append(line)
                if origins is not None:
                    origins.append(dict(package=package, file=str(path.relative_to(root)), line=number))
        active.remove(path)
        seen.add(path)

    visit(entry)
    if origins is not None:
        if not lines:
            origins.append(None)
        origins.append(None)  # separator inserted when joining package sources
    return "\n".join(lines) + "\n"


def graph(root, origins=None):
    active, packages, names, sources, records = [], {}, {}, [], []

    def visit(folder):
        if folder in active:
            raise ValueError("dependency cycle: " + " -> ".join(map(str, active + [folder])))
        if folder in packages:
            return packages[folder]
        active.append(folder)
        manifest = inside(folder, "axiom.pkg").read_bytes()
        data = tomllib.loads(manifest.decode())
        pkg = data['package']
        name, version = pkg['name'], pkg['version']
        if not NAME.fullmatch(name) or not isinstance(version, str) or not version:
            raise ValueError(f"invalid name or version at {folder}")
        if name in names:
            raise ValueError(f"multiple locations for {name}")
        names[name] = folder
        deps = data.get('dependencies', {})
        for alias, spec in sorted(deps.items()):
            if isinstance(spec, str):
                spec = {"path": spec}
            if set(spec) - {'path', 'version'} or Path(spec['path']).is_absolute():
                raise ValueError(f"{alias}: expected a relative local dependency")
            child, release = visit((folder / spec['path']).resolve(strict=True))
            if child != alias or spec.get("version", release) != release:
                raise ValueError(f"{alias}: name/version mismatch, found {child} {release}")
        source = expand(folder, inside(folder, pkg["entry"]), origins, name)
        if folder != root:
            if re.search(r'(?m)^\s*fn\s+main\s*\(', source):
                raise ValueError(f"{name}: dependency cannot define main")
            sources.append(source)
            records.append(dict(name=name, version=version, path=os.path.relpath(folder, root),
                                dependencies=sorted(deps), manifest=hashlib.sha256(manifest).hexdigest(),
                                source=hashlib.sha256(source.encode()).hexdigest()))
        else:
            sources.append(source)
            records.append(dict(name=name, version=version, dependencies=sorted(deps),
                                manifest=hashlib.sha256(manifest).hexdigest()))
        active.pop()
        packages[folder] = (name, version)
        return name, version

    name, _ = visit(root)
    return name, records, sources


def main():
    parser = argparse.ArgumentParser(prog="axpm")
    parser.add_argument("command", choices=["prove", "diff", "contracts", "audit", "verify", "lock", "tree", "check", "build", "run", "test"])
    parser.add_argument("--locked", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--contracts", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if (args.command == 'diff') != (args.baseline is not None):
        parser.error('diff requires --baseline DIR')

    if args.json and args.command != 'verify':
        parser.error('--json is for verify, audit and contracts already emit JSON')
    if args.contracts and args.command not in ('contracts', 'verify', 'diff', 'prove'):
        parser.error('--contracts requires contracts, verify, diff or prove')
    if args.command in ('contracts','prove') and not args.contracts:
        args.contracts = Path('contracts.toml')
    if args.policy and args.command not in ('audit', 'verify', 'contracts', 'prove'):
        parser.error('--policy requires audit, contracts, prove or verify')
    root = Path.cwd()
    origins = [] if args.command == 'diff' else None
    name, records, sources = graph(root, origins)
    lock = root / "axiom.lock"
    snapshot = json.dumps(dict(format=1, packages=records), sort_keys=True, indent=2) + "\n"
    if args.command == "lock":
        with tempfile.TemporaryDirectory(dir=root) as d:
            candidate = Path(d) / "lock"
            candidate.write_text(snapshot)
            candidate.replace(lock)
        return 0
    if args.command == "tree":
        for record in records:
            print(record["name"], record["version"], "->", *record["dependencies"])
        return 0
    if args.locked and (not lock.is_file() or lock.read_text() != snapshot):
        raise ValueError("missing or stale axiom.lock, review changes and run axpm lock")
    if args.command in ('verify', 'audit', 'contracts', 'diff', 'prove'):
        library = COMPILER.parent / 'axpm_lib'
        sys.path.insert(0, str(library))
        sys.dont_write_bytecode = True
        source = "\n".join(sources)
        if args.command == 'diff':
            from revision_diff import compare_revisions
            base = args.baseline.resolve(strict=True)
            if base == root:
                raise ValueError('expected a separate baseline directory')
            old_name, old_records, old_sources = graph(base)
            if name != old_name:
                raise ValueError('project names differ')
            old_snapshot = json.dumps(dict(format=1, packages=old_records), sort_keys=True, indent=2) + "\n"
            if args.locked and (base/'axiom.lock').read_text() != old_snapshot:
                raise ValueError('stale baseline axiom.lock')
            spec = args.contracts or (base/'contracts.toml')
            diff = compare_revisions("\n".join(old_sources), source, spec.read_bytes(), origins)
            diff.update(project=name, locked=args.locked,
                        baseline_graph_sha256=hashlib.sha256(old_snapshot.encode()).hexdigest(),
                        candidate_graph_sha256=hashlib.sha256(snapshot.encode()).hexdigest())
            print(json.dumps(diff, sort_keys=True, indent=2))
            return {'PASS': 0, 'FAIL': 1, 'UNKNOWN': 2}[diff['status']]
        evidence = dict(format='axl.verify.v1', project=name, locked=args.locked,
                        source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                        graph_sha256=hashlib.sha256(snapshot.encode()).hexdigest(),
                        policy=None, contracts=None, executions={})

        def finish(status, code):
            evidence['status'] = status
            print(json.dumps(evidence, sort_keys=True, indent=2))
            return code

        if args.command == 'audit' or args.policy:
            from effect_audit import audit
            report = audit(source, args.policy.read_bytes() if args.policy else None)
            report.update(project=name, locked=args.locked)
            evidence['policy'] = report
            if args.command == 'audit' or report['status'] != 'PASS':
                if args.json:
                    return finish(report['status'], 1 if report['status'] == 'FAIL' else 2)
                print(json.dumps(report, sort_keys=True, indent=2))
                return {'PASS': 0, 'INVENTORY': 0, 'FAIL': 1, 'UNKNOWN': 2}[report['status']]
        if args.contracts:
            if args.command == 'prove':
                from symbolic import prove as check
            else:
                from contract_check import check
            result = check(source, args.contracts.read_bytes())
            result.update(project=name, locked=args.locked)
            evidence['contracts'] = result
            if args.policy:
                result['policy_sha256'] = report['policy_sha256']
            if args.command in ('contracts','prove') or result['status'] != 'PASS':
                if args.json:
                    return finish(result['status'], 1 if result['status'] == 'FAIL' else 2)
                print(json.dumps(result, sort_keys=True, indent=2))
                return {'PASS': 0, 'FAIL': 1, 'UNKNOWN': 2}[result['status']]
        from mir import compare, Divergence
        try:
            status, output = compare(source, COMPILER, library/'bootrt.o',
                                     observations=evidence['executions'] if args.json else None)
        except Divergence:
            if not args.json:
                raise
            evidence['error'] = 'execution mismatch'
            return finish('FAIL', 1)
        except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as err:
            if not args.json:
                raise
            evidence['error'] = str(err)
            return finish('UNKNOWN', 2)
        if args.json:
            evidence['agree'] = True
            return finish('PASS' if status == 0 else 'FAIL', status)
        print(f'{name}: four executions agree, exit {status}, stdout {len(output)} bytes')
        return status
    units = [(name, sources[-1])]
    if args.command == "test":
        paths = sorted((root / 'tests').rglob('*.axl')) if args.all else [root / 'tests/main.axl']
        if not paths:
            raise ValueError("no tests discovered")
        units = [(str(p.relative_to(root)), expand(root, inside(root, str(p.relative_to(root))))) for p in paths]
    for unit, text in units:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "unit.axl"
            path.write_text("\n".join(sources[:-1] + [text]))
            target = Path(d) / "program"
            subprocess.run([COMPILER, path, "-o", target], check=True)
            if args.command == 'build':
                out = root / 'target'
                out.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=out) as staging:
                    result = Path(staging) / "program"
                    result.write_bytes(target.read_bytes())
                    result.chmod(0o755)
                    result.replace(out / name)
            if args.command in ('run', 'test'):
                code = subprocess.run([target], timeout=30 if args.command == 'test' else None).returncode
                if code:
                    print(f"{unit}: exit {code}", file=sys.stderr)
                    return code if code > 0 else 128 - code
                if args.command == 'test':
                    print(f"PASS {unit}")
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError, RecursionError, subprocess.SubprocessError) as err:
        if sys.argv[1:2] == ['prove']:
            print(json.dumps(dict(format='axl.prove.v1', status='UNKNOWN', error=str(err))))
        elif sys.argv[1:2] == ['diff']:
            print(json.dumps(dict(format='axl.diff.v1',status='UNKNOWN',error=str(err))))
        elif sys.argv[1:2] == ['verify'] and '--json' in sys.argv:
            print(json.dumps(dict(format='axl.verify.v1', status='UNKNOWN', error=str(err))))
        elif sys.argv[1:2] == ['contracts']:
            print(json.dumps(dict(format='axl.contracts.v1', status='UNKNOWN', error=str(err))))
        elif sys.argv[1:2] == ['audit']:
            print(json.dumps(dict(format='axl.effects.v1', status='UNKNOWN', error=str(err))))
        else:
            print(f"axpm: {err}", file=sys.stderr)
        sys.exit(2)
