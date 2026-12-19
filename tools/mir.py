"""Scalar AxiomLang reference frontend. SSA blocks have positional parameters."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TOKEN = re.compile(r'\s+|//[^\n]*|#[^\n]*|[A-Za-z_]\w*|[0-9]+|->|==|!=|<=|>=|&&|\|\||.', re.ASCII)
PREC = {'||': 1, '&&': 2, '==': 3, '!=': 3, '<': 4, '>': 4, '<=': 4,
        '>=': 4, '+': 5, '-': 5, '*': 6, '/': 6}
MIN = -(1 << 63)


def signed(n):
    return ((n - MIN) % (1 << 64)) + MIN


class Fault(Exception):
    pass


def calculate(op, x, y):
    if op == '+':
        return signed(x+y)
    if op == '-':
        return signed(x-y)
    if op == '*':
        return signed(x*y)
    if op == '/':
        if y == 0:
            raise Fault(70)
        if x == MIN and y == -1:
            raise Fault(72)
        q = abs(x) // abs(y)
        return -q if (x < 0) != (y < 0) else q
    return int({'==': x == y, '!=': x != y, '<': x < y, '>': x > y,
                '<=': x <= y, '>=': x >= y}[op])


class Lower:
    def __init__(self, source):
        self.tokens = [(m.group(), m.start()) for m in TOKEN.finditer(source)
                       if not m.group().isspace() and not m.group().startswith(('//', '#'))]
        self.tokens.append(('', len(source)))
        self.source = source
        self.pos = 0
        self.functions = {}
        self.calls = []

    def error(self, text):
        line = self.source.count('\n', 0, self.tokens[self.pos][1]) + 1
        raise ValueError(f'line {line}: {text}')

    @property
    def token(self):
        return self.tokens[self.pos][0]

    def accept(self, value):
        if self.token != value:
            return False
        self.pos += 1
        return True

    def need(self, value):
        if not self.accept(value):
            self.error(f'expected {value!r}, got {self.token!r}')

    def name(self):
        word = self.token
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', word):
            self.error('expected name')
        self.pos += 1
        return word

    def fresh(self):
        self.seq += 1
        return self.seq

    def new(self, keys):
        self.blocks.append(dict(params={k: self.fresh() for k in keys}, code=[], term=None))
        return len(self.blocks)-1

    def enter(self, i):
        self.block = self.blocks[i]
        self.env = self.block['params'].copy()

    def emit(self, op, *args):
        dest = self.fresh()
        self.block['code'].append([dest, op, *args])
        return dest

    def edge(self, i):
        return [i, [self.env[k] for k in self.blocks[i]['params']]]

    def jump(self, i):
        if self.block['term'] is None:
            self.block['term'] = ['jump', self.edge(i)]

    def parse(self):
        grants = None
        if self.accept('require'):
            grants = set()
            self.need('[')
            if not self.accept(']'):
                grants.add(self.name())
                while self.accept(','):
                    grants.add(self.name())
                self.need(']')
        while self.token:
            self.need('fn')
            fn = self.name()
            if fn in self.functions or fn in ('print', 'println'):
                self.error(f'duplicate or reserved function {fn}')
            self.need('(')
            params = []
            while not self.accept(')'):
                if params:
                    self.need(',')
                param = self.name()
                if param in params or len(params) >= 6:
                    self.error('duplicate or excess parameter')
                params.append(param)
                if self.accept(':'):
                    self.need('int')
            typed = self.accept('->')
            if typed:
                self.need('int')
            self.seq, self.blocks, self.mutable = 0, [], set()
            self.function = dict(params=params, blocks=self.blocks, effects=set(), calls=set())
            self.functions[fn] = self.function
            self.enter(self.new(params))
            self.body()
            if self.block['term'] is None:
                if typed:
                    self.error('missing return')
                self.block['term'] = ['return', self.emit('const', 0)]
        if 'main' not in self.functions or self.functions['main']['params']:
            self.error('expected fn main()')
        for name, arity in self.calls:
            if name not in self.functions or len(self.functions[name]['params']) != arity:
                self.error(f'invalid call to {name}/{arity}')
        changed = True
        while changed:
            changed = False
            for f in self.functions.values():
                for callee in f['calls']:
                    old = len(f['effects'])
                    f['effects'].update(self.functions[callee]['effects'])
                    changed |= old != len(f['effects'])
        for f in self.functions.values():
            if grants is not None and f['effects'] - grants:
                self.error('missing IO capability')
            for key in ('effects', 'calls'):
                f[key] = sorted(f[key])
        return dict(format='axl.scalar.v1', type='i64', functions=self.functions)

    def body(self):
        self.need('{')
        outer = self.mutable.copy()
        while not self.accept('}'):
            if self.block['term'] is not None:
                self.error('unreachable statement')
            if self.accept('let'):
                mutable = self.accept('mut')
                name = self.name()
                if name in self.env:
                    self.error('duplicate binding')
                if self.accept(':'):
                    self.need('int')
                self.need('=')
                value = self.expr()
                self.env[name] = value
                if mutable:
                    self.mutable.add(name)
            elif self.accept('return'):
                value = self.expr()
                self.block['term'] = ['return', value]
            elif self.accept('while'):
                header = self.new(self.env)
                self.jump(header)
                self.enter(header)
                cond = self.expr()
                work, done = self.new(self.env), self.new(self.env)
                self.block['term'] = ['branch', cond, self.edge(work), self.edge(done)]
                self.enter(work)
                self.body()
                self.jump(header)
                self.enter(done)
            elif self.accept('if'):
                self.branch()
            else:
                name = self.name()
                if self.accept('='):
                    if name not in self.mutable:
                        self.error(f'cannot assign {name}')
                    value = self.expr()
                    self.env[name] = value
                else:
                    self.call(name, statement=True)
            self.accept(';')
        self.mutable = outer

    def branch(self):
        cond = self.expr()
        yes, no, join = self.new(self.env), self.new(self.env), self.new(self.env)
        self.block['term'] = ['branch', cond, self.edge(yes), self.edge(no)]
        self.enter(yes)
        self.body()
        closed = self.block['term'] is not None
        self.jump(join)
        self.enter(no)
        if self.accept('else'):
            if self.accept('if'):
                self.branch()
            else:
                self.body()
        closed &= self.block['term'] is not None
        self.jump(join)
        self.enter(join)
        if closed:
            self.block['term'] = ['unreachable']

    def call(self, name, statement=False):
        self.need('(')
        args = []
        while not self.accept(')'):
            if args:
                self.need(',')
            args.append(self.expr())
        if name in ('print', 'println'):
            if not statement or len(args) != 1:
                self.error('expected one output argument')
            self.function['effects'].add('IO')
            return self.emit(name, *args)
        self.calls.append((name, len(args)))
        self.function['calls'].add(name)
        return self.emit('call', name, *args)

    def expr(self, threshold=1):
        if self.accept('('):
            x = self.expr()
            self.need(')')
        elif self.accept('-'):
            x = self.emit('-', self.emit('const', 0), self.expr(7))
        elif self.accept('!'):
            x = self.emit('==', self.expr(7), self.emit('const', 0))
        elif self.token.isdigit():
            x = self.emit('const', signed(int(self.token)))
            self.pos += 1
        else:
            name = self.name()
            if self.token == '(':
                x = self.call(name)
            elif name in ('true', 'false'):
                x = self.emit('const', int(name == 'true'))
            elif name in self.env:
                x = self.env[name]
            else:
                self.error(f'unknown variable {name}')
        while PREC.get(self.token, 0) >= threshold:
            op = self.token
            self.pos += 1
            if op in ('&&', '||'):
                rhs = self.new(self.env)
                key = '$' + str(x)
                self.env[key] = self.emit('const', int(op == '||'))
                end = self.new(self.env)
                targets = (rhs, end) if op == '&&' else (end, rhs)
                self.block['term'] = ['branch', x, *map(self.edge, targets)]
                self.enter(rhs)
                y = self.expr(PREC[op]+1)
                self.env[key] = self.emit('!=', y, self.emit('const', 0))
                self.jump(end)
                self.enter(end)
                x = self.env.pop(key)
            else:
                x = self.emit(op, x, self.expr(PREC[op]+1))
        return x


class Machine:
    def __init__(self, ir, budget=1000000):
        self.functions = ir['functions']
        self.remaining = budget
        self.output = []

    def call(self, name, args):
        blocks = self.functions[name]['blocks']
        index, values = 0, args
        regs = {}
        while True:
            block = blocks[index]
            regs.update(zip(block['params'].values(), values, strict=True))
            self.remaining -= 1 + len(block['code'])
            if self.remaining < 0:
                raise ValueError('MIR execution budget exceeded')
            for dest, op, *a in block['code']:
                if op == 'const':
                    v = a[0]
                elif op == 'call':
                    v = self.call(a[0], [regs[i] for i in a[1:]])
                elif op in ('print', 'println'):
                    self.output.append(str(regs[a[0]]) + ('\n' if op == 'println' else ''))
                    v = 0
                else:
                    v = calculate(op, regs[a[0]], regs[a[1]])
                regs[dest] = v
            term = block['term']
            if term[0] == 'return':
                return regs[term[1]]
            if term[0] == 'unreachable':
                raise ValueError('unexpected unreachable terminator')
            index, ids = term[1] if term[0] == 'jump' else term[2 if regs[term[1]] else 3]
            values = [regs[i] for i in ids]

    def run(self):
        try:
            status = self.call('main', []) & 255
        except Fault as err:
            status = err.args[0]
        return status, ''.join(self.output).encode()



def optimize(ir):
    """Fold constant scalars and remove unused, non-trapping local arithmetic."""
    from copy import deepcopy
    result = deepcopy(ir)
    for fn in result['functions'].values():
        used = set()
        for block in fn['blocks']:
            const = {}
            for row in block['code']:
                dst, op, *args = row
                if op in PREC and all(i in const for i in args):
                    try:
                        value = calculate(op, *[const[i] for i in args])
                    except Fault:
                        continue  # Leave faults in the original control-flow path.
                    row[:] = [dst, 'const', value]
                if row[1] == 'const':
                    const[dst] = row[2]
            term = block['term']
            if term[0] in ('return', 'branch'):
                used.add(term[1])
            if term[0] in ('jump', 'branch'):
                for _, ids in term[1 if term[0] == 'jump' else 2:]:
                    used.update(ids)
        # Definitions from a dominating block may be used in a later continuation.
        # Iterate liveness to a fixed point, independent of block numbering.
        live = set()
        changed = True
        while changed:
            changed = False
            for block in fn['blocks']:
                for dst, op, *args in reversed(block['code']):
                    if dst in live:
                        continue
                    if dst in used or op in ('print', 'println', 'call', '/'):
                        live.add(dst)
                        changed = True
                        if op != 'const':
                            used.update(args[1:] if op == 'call' else args)
        for block in fn['blocks']:
            block['code'] = [row for row in block['code'] if row[0] in live]
    return result


def assembly(ir):
    """Lower scalar SSA to GNU x86-64 assembly using stack slots per SSA ID."""
    regs = ['%rdi', '%rsi', '%rdx', '%rcx', '%r8', '%r9']
    ops = {'+': 'addq', '-': 'subq', '*': 'imulq'}
    cc = {'==': 'e', '!=': 'ne', '<': 'l', '>': 'g', '<=': 'le', '>=': 'ge'}
    lines = ['.text', '.global user_main']
    emit = lines.append

    def slot(i):
        return f'-{8*i}(%rbp)'

    for name, fn in ir['functions'].items():
        blocks = fn['blocks']
        highest = max([0] + [v for b in blocks for v in b['params'].values()] +
                      [r[0] for b in blocks for r in b['code']])
        frame = ((8*highest + 15)//16)*16
        emit(f'user_{name}:')
        emit('pushq %rbp')
        emit('movq %rsp, %rbp')
        emit(f'subq ${frame}, %rsp')
        for reg, i in zip(regs, blocks[0]['params'].values()):
            emit(f'movq {reg}, {slot(i)}')

        def jump(edge):
            # Parallel copies: save all inputs before replacing any loop parameters.
            dest, args = edge
            for i in args:
                emit(f'pushq {slot(i)}')
            for i in reversed(list(blocks[dest]['params'].values())):
                emit(f'popq {slot(i)}')
            emit(f'jmp .L_{name}_{dest}')

        for index, block in enumerate(blocks):
            emit(f'.L_{name}_{index}:')
            for dst, op, *args in block['code']:
                if op == 'const':
                    emit(f'movabsq ${args[0]}, %rax')
                elif op in ('print', 'println'):
                    emit(f'movq {slot(args[0])}, %rdi')
                    emit('call axiom_print_i64')
                    if op == 'println':
                        emit('call boot_newline')
                    emit('xorq %rax, %rax')
                elif op == 'call':
                    for reg, i in zip(regs, args[1:]):
                        emit(f'movq {slot(i)}, {reg}')
                    emit(f'call user_{args[0]}')
                else:
                    emit(f'movq {slot(args[0])}, %rax')
                    emit(f'movq {slot(args[1])}, %rcx')
                    if op in ops:
                        emit(f'{ops[op]} %rcx, %rax')
                    elif op == '/':
                        emit('call boot_div')
                    else:
                        emit('cmpq %rcx, %rax')
                        emit(f'set{cc[op]} %al')
                        emit('movzbq %al, %rax')
                emit(f'movq %rax, {slot(dst)}')
            term = block['term']
            if term[0] == 'return':
                emit(f'movq {slot(term[1])}, %rax')
                emit('leave')
                emit('ret')
            elif term[0] == 'jump':
                jump(term[1])
            elif term[0] == 'branch':
                emit(f'cmpq $0, {slot(term[1])}')
                emit('je 1f')
                jump(term[2])
                emit('1:')
                jump(term[3])
            else:
                emit('ud2')
    return '\n'.join(lines) + '\n'


def link(ir, target, runtime):
    with tempfile.TemporaryDirectory() as d:
        src = Path(d)/'scalar.s'
        obj = Path(d)/'scalar.o'
        src.write_text(assembly(ir))
        subprocess.run(['as', '-o', obj, src], check=True, timeout=10)
        subprocess.run(['ld', '-o', target, runtime, obj], check=True, timeout=10)


def compare(source, compiler, runtime='build/bootrt.o'):
    ir = Lower(source).parse()
    expected = Machine(ir).run()
    optimized = optimize(ir)
    if Machine(optimized).run() != expected:
        raise ValueError('optimizer changed interpreter result')
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/'unit.axl'
        exe = Path(d)/'unit'
        path.write_text(source)
        subprocess.run([compiler, path, '-o', exe], stdout=subprocess.DEVNULL, check=True, timeout=10)
        native = subprocess.run([exe], capture_output=True, timeout=10)
        if (native.returncode, native.stdout) != expected:
            raise ValueError(f'expected {expected}, got {(native.returncode, native.stdout)}')
        link(optimized, exe, runtime)
        generated = subprocess.run([exe], capture_output=True, timeout=10)
        if (generated.returncode, generated.stdout) != expected:
            raise ValueError(f'optimized MIR expected {expected}, got {(generated.returncode, generated.stdout)}')
    return expected


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('mode', choices=['dump', 'run', 'compare', 'build', 'asm'])
    cli.add_argument('file', type=Path)
    cli.add_argument('--compiler', default='bin/axlc')
    cli.add_argument('-o', type=Path)
    cli.add_argument('--runtime', default='build/bootrt.o')
    opts = cli.parse_args()
    try:
        source = opts.file.read_text()
        if opts.mode == 'compare':
            compare(source, opts.compiler, opts.runtime)
            print('MIR and native output and status agree')
        elif opts.mode == 'build':
            if not opts.o or opts.o.exists():
                cli.error('provide a new output path with -o')
            link(optimize(Lower(source).parse()), opts.o, opts.runtime)
        elif opts.mode == 'asm':
            print(assembly(optimize(Lower(source).parse())))
        elif opts.mode == 'dump':
            print(json.dumps(Lower(source).parse(), indent=2))
        else:
            status, output = Machine(Lower(source).parse()).run()
            sys.stdout.buffer.write(output)
            sys.exit(status)
    except (ValueError, OSError, RecursionError, subprocess.SubprocessError) as error:
        sys.exit(f'mir: {error}')
