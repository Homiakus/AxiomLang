"""Translate acyclic signed integer MIR to exact SMT integer constraints."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from contract_check import prepare
from effect_audit import audit
from mir import MIN, Fault, Lower, Machine

OPERATORS = {ast.Add:'+', ast.Sub:'-', ast.Mult:'*', ast.Eq:'=', ast.NotEq:'distinct',
             ast.Lt:'<', ast.Gt:'>', ast.LtE:'<=', ast.GtE:'>='}
PRELUDE = """
(define-fun wrap ((x Int)) Int
  (- (mod (+ x 9223372036854775808) 18446744073709551616) 9223372036854775808))
(define-fun mag ((x Int)) Int (ite (< x 0) (- x) x))
(define-fun quot ((a Int) (b Int)) Int
  (let ((q (div (mag a) (mag b)))) (ite (= (< a 0) (< b 0)) q (- q))))
"""


def number(x):
    return str(x) if x >= 0 else f'(- {-x})'


def condition(text, env):
    # prepare() already validated the predicate. Only internal names enter SMT.
    def emit(node):
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, ast.Constant):
            return number(node.value)
        if isinstance(node, ast.UnaryOp):
            op = 'not' if isinstance(node.op,ast.Not) else '-'
            return f'({op} {emit(node.operand)})'
        if isinstance(node, ast.BoolOp):
            op = 'and' if isinstance(node.op,ast.And) else 'or'
            return '(' + op + ' ' + ' '.join(map(emit,node.values)) + ')'
        if isinstance(node, ast.Compare):
            return f'({OPERATORS[type(node.ops[0])]} {emit(node.left)} {emit(node.comparators[0])})'
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return f'({OPERATORS[type(node.op)]} {emit(node.left)} {emit(node.right)})'
        raise ValueError('unsupported predicate, including division in specifications')
    return emit(ast.parse(text, mode='eval').body)


def translate(fn, ranges, checks):
    if checks['invariant'] or any(t != 'i64' for t in fn['types'].values()):
        raise ValueError('only acyclic integer MIR is supported')
    inputs = {name:f'p{i}' for i,name in enumerate(fn['params'])}
    base = [PRELUDE]
    for var, span in zip(inputs.values(),ranges,strict=True):
        base.append(f'(declare-const {var} Int)')
        base.append(f'(assert (<= {number(span.start)} {var} {number(span.stop-1)}))')
    for text,_ in checks['requires']:
        base.append(f'(assert {condition(text,inputs)})')
    bad, definitions = [], []
    todo = [(0, list(inputs.values()), {}, 'true', frozenset())]
    paths = steps = 0
    while todo:
        index, args, regs, guard, seen = todo.pop()
        if index in seen:
            raise ValueError('loop in symbolic target')
        block = fn['blocks'][index]
        regs.update(zip(block['params'].values(),args,strict=True))
        steps += 1 + len(block['code'])
        if steps > 4096 or paths >= 128:
            raise ValueError('symbolic path budget exceeded')
        for dst,op,*ids in block['code']:
            if op == 'const':
                value = number(ids[0])
            elif op == 'rebind':
                value = regs[ids[1]]
            elif op in ('+', '-', '*', '/', '==','!=','<','>','<=','>='):
                x,y = map(regs.__getitem__,ids)
                if op in ('+','-','*'):
                    value = f'(wrap ({op} {x} {y}))'
                elif op == '/':
                    trap = f'(or (= {y} 0) (and (= {x} {number(MIN)}) (= {y} (- 1))))'
                    bad.append(f'(and {guard} {trap})')
                    value = f'(quot {x} {y})'
                else:
                    cmp = {'==':'=', '!=':'distinct'}.get(op,op)
                    value = f'(ite ({cmp} {x} {y}) 1 0)'
            else:
                raise ValueError(f'unsupported MIR operation {op}')
            var = f'v{len(definitions)}'
            definitions.append(f'(declare-const {var} Int)(assert (= {var} {value}))')
            regs[dst] = var
        term = block['term']
        if term[0] == 'return':
            paths += 1
            env = dict(inputs,result=regs[term[1]])
            for text,_ in checks['ensures']:
                bad.append(f'(and {guard} (not {condition(text,env)}))')
            continue
        if term[0] == 'branch':
            test = f'(= {regs[term[1]]} 0)'
            edges = [(term[2],f'(and {guard} (not {test}))'), (term[3],f'(and {guard} {test})')]
        elif term[0] == 'jump':
            edges = [(term[1],guard)]
        else:
            raise ValueError('unsupported control flow')
        for (target,ids), path in edges:
            todo.append((target,[regs[i] for i in ids],regs.copy(),path,seen | {index}))
    if not paths:
        raise ValueError('no return path')
    definitions.append('(assert (or ' + ' '.join(bad) + '))')
    query = dict(base='\n'.join(base),bad='\n'.join(definitions),arity=len(inputs))
    if len(query['bad']) > 1000000:
        raise ValueError('symbolic formula too large')
    return query, paths


def replay(ir, name, args, ranges, checks):
    env = dict(zip(ir['functions'][name]['params'],args,strict=True))
    if not all(v in r for v,r in zip(args,ranges,strict=True)) or not all(
            test(env) for _,test in checks['requires']):
        raise ValueError('model outside contract domain')
    try:
        value = Machine(ir).call(name,args)
    except Fault as fault:
        return dict(function=name,inputs=env,kind='trap',code=fault.args[0])
    for text,test in checks['ensures']:
        if not test(dict(env,result=value)):
            return dict(function=name,inputs=env,kind='ensures',condition=text,result=value)
    raise ValueError('model did not reproduce in MIR')


def prove(source, raw):
    report = dict(format='axl.prove.v1', status='UNKNOWN', mode='symbolic-mir',
                  source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                  contracts_sha256=hashlib.sha256(raw).hexdigest(), functions={})
    try:
        inventory = audit(source)
        if inventory['status'] != 'INVENTORY':
            raise ValueError(inventory['error'])
        ir = Lower(source).parse()
        specs = prepare(ir, inventory['functions'], raw, symbolic=True)
        if len(specs) > 16:
            raise ValueError('maximum 16 symbolic targets')
        for name,(ranges,checks) in specs.items():
            report['target'] = name
            query, paths = translate(ir['functions'][name], ranges, checks)
            payload = json.dumps(query,sort_keys=True).encode()
            worker = Path(__file__).with_name('smt_worker.py')
            proc = subprocess.run([sys.executable,'-I',worker],input=payload,
                                  capture_output=True,timeout=9,check=True)
            answer = json.loads(proc.stdout)
            if answer.get('answer') not in ('sat','unsat'):
                raise ValueError(answer.get('error','solver failure'))
            report['solver'] = answer['version']
            report['functions'][name] = dict(paths=paths, violation_query=answer['answer'],
                                              query_sha256=hashlib.sha256(payload).hexdigest())
            if answer['answer'] == 'sat':
                witness = replay(ir,name,answer['inputs'],ranges,checks)
                report.update(status='FAIL',counterexample=witness,replayed=True)
                return report
        del report['target']
        report['status'] = 'PASS'
    except (ValueError, KeyError, TypeError, IndexError, RecursionError, OSError,
            ArithmeticError, subprocess.SubprocessError) as err:
        report['error'] = str(err)
    return report
