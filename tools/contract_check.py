"""Bounded, deterministic contract tests for pure integer MIR functions."""
import ast
import hashlib
import itertools
import math
import operator
import tomllib

from effect_audit import audit
from mir import Fault, Lower, Machine, MIN, optimize

MAX_CASES = 10000
BUDGET = 2000000
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
       ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}


def quotient(a, b):
    if not b:
        raise ValueError('undefined division in contract')
    return (abs(a)//abs(b)) * (-1 if (a < 0) != (b < 0) else 1)


OPS[ast.Div] = quotient


def predicate(text, names):
    """Compile a small expression grammar to closures, never eval source."""
    if not isinstance(text, str) or len(text) > 512:
        raise ValueError('expected a predicate up to 512 characters')
    tree = ast.parse(text, mode='eval')
    if sum(1 for _ in ast.walk(tree)) > 96:
        raise ValueError('predicate too complex')

    def build(node, boolean):
        if boolean:
            if isinstance(node, ast.Compare) and len(node.ops) == 1:
                fn = OPS.get(type(node.ops[0]))
                if fn:
                    left, right = build(node.left, False), build(node.comparators[0], False)
                    return lambda env: fn(left(env), right(env))
            if isinstance(node, ast.BoolOp):
                combine = all if isinstance(node.op, ast.And) else any
                parts = [build(part, True) for part in node.values]
                return lambda env: combine(part(env) for part in parts)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                part = build(node.operand, True)
                return lambda env: not part(env)
        else:
            if isinstance(node, ast.Constant) and type(node.value) is int and node.value <= -MIN:
                return lambda env: node.value
            if isinstance(node, ast.Name) and node.id in names:
                return lambda env: env[node.id]
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
                part = build(node.operand, False)
                return lambda env: -part(env)
            if isinstance(node, ast.BinOp) and type(node.op) in OPS:
                fn = OPS[type(node.op)]
                left, right = build(node.left, False), build(node.right, False)
                return lambda env: fn(left(env), right(env))
        raise ValueError(f'unsupported expression or unknown name in {text!r}')
    return build(tree.body, True)


def prepare(ir, inventory, raw, *, symbolic=False):
    data = tomllib.loads(raw.decode())
    if set(data) != {'functions'} or not isinstance(data['functions'], dict) or not data['functions']:
        raise ValueError('expected nonempty [functions.NAME] tables')
    specs = {}
    count = 0
    for name, spec in data['functions'].items():
        fn = ir['functions'][name]
        if not isinstance(spec, dict) or set(spec) - {'domain','requires','ensures','invariant'}:
            raise ValueError(f'{name}: invalid contract fields')
        if inventory[name]['effects']:
            raise ValueError(f'{name}: effects not permitted in contract tests')
        params = fn['params']
        if 'result' in params or fn['result'] != 'i64' or any(
                fn['types'][str(i)] != 'i64' for i in fn['blocks'][0]['params'].values()):
            raise ValueError(f'{name}: expected integer signature, result is reserved')
        domain = spec.get('domain', {})
        if not isinstance(domain, dict) or set(domain) != set(params):
            raise ValueError(f'{name}: domain must cover exactly the parameters')
        ranges = []
        for param in params:
            pair = domain[param]
            if (not isinstance(pair, list) or len(pair) != 2 or
                    any(type(x) is not int or not MIN <= x < -MIN for x in pair) or pair[0] > pair[1]):
                raise ValueError(f'{name}.{param}: expected inclusive i64 interval')
            ranges.append(range(pair[0], pair[1]+1))
        count += math.prod(r.stop-r.start for r in ranges)
        if not symbolic and count > MAX_CASES:
            raise ValueError(f'domain exceeds {MAX_CASES} cases')
        checks = {}
        for kind in ('requires','ensures','invariant'):
            expressions = spec.get(kind, [])
            if not isinstance(expressions, list) or (kind == 'ensures' and not expressions):
                raise ValueError(f'{name}: expected predicate lists and at least one ensures')
            names = set(params)
            if kind == 'ensures':
                names.add('result')
            if kind == 'invariant' and expressions:
                headers = [b for b in fn['blocks'] if b.get('while_header')]
                if not headers:
                    raise ValueError(f'{name}: invariant needs a while loop')
                names = set.intersection(*[{k for k,i in b['params'].items()
                                          if fn['types'][str(i)] == 'i64'} for b in headers])
            checks[kind] = [(s,predicate(s,names)) for s in expressions]
        specs[name] = (ranges, checks)
    return specs


class Violation(Exception):
    pass


class CheckedMachine(Machine):
    def check(self, name, kind, env):
        if name in self.specs:
            for text, test in self.specs[name][1][kind]:
                if not test(env):
                    raise Violation(dict(function=name, kind=kind, condition=text, values=env))

    def call(self, name, args):
        env = dict(zip(self.functions[name]['params'], args, strict=True))
        self.check(name, 'requires', env)
        result = super().call(name, args)
        self.check(name, 'ensures', dict(env, result=result))
        return result

    def loop(self, name, block, regs):
        if name in self.specs and self.specs[name][1]['invariant']:
            self.visits[name] += 1
            self.covered.add(id(block))
            self.check(name, 'invariant', {k: regs[i] for k,i in block['params'].items()
                                           if type(regs[i]) is int})


def check(source, raw, *, observations=None):
    report = dict(format='axl.contracts.v1', status='UNKNOWN', mode='bounded-mir',
                  source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                  contracts_sha256=hashlib.sha256(raw).hexdigest(), functions={})
    try:
        inventory = audit(source)
        if inventory['status'] != 'INVENTORY':
            raise ValueError(inventory['error'])
        ir = Lower(source).parse()
        specs = prepare(ir, inventory['functions'], raw)
        machines = [CheckedMachine(program, budget=BUDGET) for program in (ir, optimize(ir))]
        for machine in machines:
            machine.specs = specs
            machine.visits = dict.fromkeys(specs, 0)
            machine.covered = set()
        for name, (ranges, checks) in specs.items():
            stats = dict(checked=0, excluded=0)
            report['functions'][name] = stats
            before = machines[0].visits[name]
            for machine in machines:
                machine.covered.clear()
            for args in itertools.product(*ranges):
                env = dict(zip(ir['functions'][name]['params'], args, strict=True))
                if not all(test(env) for _,test in checks['requires']):
                    stats['excluded'] += 1
                    continue
                values = []
                for engine, machine in zip(('mir','optimized'), machines):
                    try:
                        values.append(machine.call(name, args))
                    except Fault as fault:
                        raise Violation(dict(function=name, kind='trap', code=fault.args[0]))
                    except ArithmeticError as err:
                        raise ValueError(str(err)) from err
                if values[0] != values[1]:
                    raise Violation(dict(function=name, kind='optimizer', results=values))
                if observations is not None:
                    observations[name, tuple(env.items())] = values[0]
                stats['checked'] += 1
            stats['invariant_visits'] = machines[0].visits[name] - before
            if not stats['checked']:
                raise ValueError(f'{name}: empty domain after requires')
            for machine in machines:
                if checks['invariant'] and any(b.get('while_header') and id(b) not in machine.covered
                                               for b in machine.functions[name]['blocks']):
                    raise ValueError(f'{name}: invariant never reached at a while header')
        report['status'] = 'PASS'
    except Violation as error:
        report.update(status='FAIL', counterexample=dict(entry=name, inputs=env,
                      engine=engine, **error.args[0]))
    except (ValueError, SyntaxError, KeyError, TypeError, IndexError, RecursionError) as err:
        report['error'] = str(err)
    return report
