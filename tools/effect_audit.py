"""Conservative, static capability inventory for the typed MIR subset."""
from collections import deque
import hashlib
import tomllib

from contracts import CONTRACTS, EFFECTS
from mir import Lower

EXTRA = {'read_file': 'FileRead', 'arg': 'Args', 'args_count': 'Args',
         'exit': 'Exit', 'map_set': 'Mutation'}
KNOWN = set(EFFECTS) | set(EXTRA.values())


def permissions(policy, functions):
    if policy is None:
        return {}
    data = tomllib.loads(policy.decode())
    if set(data) - {'allow', 'functions'} or 'allow' not in data:
        raise ValueError('policy needs allow and optional [functions]')
    limits = data.get('functions', {})
    if not isinstance(limits, dict) or set(limits) - functions.keys():
        raise ValueError('invalid [functions] or unknown function')
    rules = {'*': data['allow'], **limits}
    for name, items in rules.items():
        if not isinstance(items, list) or any(not isinstance(x, str) or x not in KNOWN for x in items):
            raise ValueError(f'{name}: invalid effect list')
    return {k: set(v) for k,v in rules.items()}


def direct(fn):
    """Include implicit allocations and mutations, even in conditional blocks."""
    found = {}
    for block in fn['blocks']:
        for dst, op, *args in block['code']:
            if op == 'builtin':
                name = args[0]
                for effect in CONTRACTS[name][2].split():
                    found.setdefault(effect, name)
                if name in EXTRA:
                    found.setdefault(EXTRA[name], name)
            elif op in ('println', 'print'):
                found.setdefault('IO', op)
            elif op in ('array', 'record') or (op == '+' and fn['types'][str(dst)] == 'str'):
                found.setdefault('Memory', op if op != '+' else 'string_concat')
            elif op in ('set', 'field_set'):
                found.setdefault('Mutation', op)
    return found


def audit(source, policy=None, *, baseline=None, origins=None):
    report = dict(format='axl.effects.v1', status='UNKNOWN',
                  source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                  policy_sha256=hashlib.sha256(policy).hexdigest() if policy is not None else None)
    try:
        lower = Lower(source)
        ir = lower.parse()
        if origins is not None:
            locations = {}
            line, previous = 0, 0
            for name, offset in lower.declarations.items():
                line += source.count('\n', previous, offset)
                locations[name] = origins[line]
                previous = offset
            report['locations'] = locations
        functions = ir['functions']
        rules = permissions(policy, functions)
        callers = {name: [] for name in functions}
        local = {}
        for name, fn in sorted(functions.items()):
            if name in CONTRACTS:
                raise ValueError(f'reserved builtin name: {name}')
            local[name] = direct(fn)
            for callee in fn['calls']:
                callers[callee].append(name)
        # Multi-source BFS gives one shortest witness per effect, including cycles.
        via = {name: {} for name in functions}
        for effect in sorted(KNOWN):
            queue = deque()
            for name, origins in local.items():
                if effect in origins:
                    via[name][effect] = None
                    queue.append(name)
            while queue:
                callee = queue.popleft()
                for caller in callers[callee]:
                    if effect not in via[caller]:
                        via[caller][effect] = callee
                        queue.append(caller)
        inventory, violations = {}, []
        for name in sorted(functions):
            actual = set(via[name])
            if actual.intersection(EFFECTS) != set(functions[name]['effects']):
                raise ValueError(f'effect mismatch with MIR in {name}')
            inventory[name] = dict(direct=local[name], effects=sorted(actual),
                                   calls=functions[name]['calls'])
            if baseline is not None:
                allowed = set(baseline.get(name, {}).get('effects', []))
            elif rules:
                allowed = rules['*'] & rules.get(name, rules['*'])
            else:
                continue
            for effect in sorted(actual - allowed):
                path = [name]
                while via[path[-1]][effect] is not None:
                    path.append(via[path[-1]][effect])
                path.append(local[path[-1]][effect])
                violations.append(dict(function=name, effect=effect, path=path))
        status = 'INVENTORY' if not rules and baseline is None else ('FAIL' if violations else 'PASS')
        report.update(status=status, functions=inventory, violations=violations)
    except (ValueError, KeyError, TypeError, IndexError, RecursionError) as error:
        report['error'] = str(error)
    return report
