"""Typed AxiomLang reference frontend. SSA blocks have positional parameters."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from typed_ir import BUILTINS, I, S, F, builtin, infer

TOKEN = re.compile(r'"[^"\\\n]*"|\.\.|\|>|\s+|//[^\n]*|#[^\n]*|[A-Za-z_]\w*|[0-9]+|->|==|!=|<=|>=|&&|\|\||.', re.ASCII)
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
        self.declarations = {}
        self.calls = []
        self.constraints = []
        self.structs = {}
        self.named_types = set()
        self.fields = {}

    def annotation(self):
        kind = self.name()
        if kind not in ('int','str','string','f64'):
            self.named_types.add(kind)
            return kind
        return {'int':I,'str':S,'string':S,'f64':F}[kind]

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

    def structure(self):
        name = self.name()
        if name in ('int', 'str', 'string', 'f64', 'i64'):
            self.error('reserved struct name')
        if name in self.structs:
            self.error('duplicate struct')
        self.need('{')
        fields = {}
        while not self.accept('}'):
            field = self.name()
            if field in self.fields:
                self.error('ambiguous field name')
            self.need(':')
            kind = self.annotation()
            self.fields[field] = (name, len(fields), kind)
            fields[field] = kind
            if not self.accept(','):
                self.need('}')
                break
        if not fields:
            self.error('empty struct')
        self.structs[name] = fields

    def record(self):
        items = {}
        while not self.accept('}'):
            field = self.name()
            if field in items:
                self.error('duplicate field')
            self.need(':')
            items[field] = self.expr()
            if not self.accept(','):
                self.need('}')
                break
        for name, fields in self.structs.items():
            if list(items) == list(fields):
                for field, value in items.items():
                    self.constraints.append(((self.fn,value),fields[field]))
                result = self.emit('record', *items.values())
                self.constraints.append(((self.fn,result),name))
                return result
        self.error('expected declared fields in layout order')

    def field(self, obj, store=False):
        name = self.name()
        if name not in self.fields:
            self.error(f'unknown field {name}')
        owner, offset, kind = self.fields[name]
        self.constraints.append(((self.fn,obj),owner))
        index = self.emit('const',offset)
        if store:
            self.need('=')
            value = self.expr()
            self.emit('field_set',obj,index,value)
        else:
            value = self.emit('field_get',obj,index)
        self.constraints.append(((self.fn,value),kind))
        return value

    def parse(self):
        grants = None
        while self.accept('require'):
            clause = set()
            self.need('[')
            if not self.accept(']'):
                clause.add(self.name())
                while self.accept(','):
                    clause.add(self.name())
                self.need(']')
            grants = clause if grants is None else grants & clause
        # Collect layouts before lowering any body, including forward references.
        start = self.pos
        layouts = {}
        depth = 0
        while self.token:
            if depth == 0 and self.token == 'struct':
                declaration = self.pos
                self.pos += 1
                self.structure()
                layouts[declaration] = self.pos
                continue
            depth += (self.token == '{') - (self.token == '}')
            self.pos += 1
        self.pos = start
        while self.token:
            if self.pos in layouts:
                self.pos = layouts[self.pos]
                continue
            if self.accept('intent'):
                if not self.token.startswith('"'):
                    self.error('expected intent description')
                self.pos += 1
                continue
            self.need('fn')
            fn = self.name()
            self.declarations[fn] = self.tokens[self.pos-1][1]
            if fn in self.functions or fn in BUILTINS or fn in ('print', 'println'):
                self.error(f'duplicate or reserved function {fn}')
            self.need('(')
            params, annotations = [], {}
            self.fn = fn
            while not self.accept(')'):
                if params:
                    self.need(',')
                param = self.name()
                if param in params or len(params) >= 6:
                    self.error('duplicate or excess parameter')
                params.append(param)
                if self.accept(':'):
                    annotations[param] = self.annotation()
            typed = self.accept('->')
            if typed:
                self.constraints.append(((fn,0),self.annotation()))
            self.seq, self.blocks, self.mutable = 0, [], set()
            self.function = dict(params=params, blocks=self.blocks, effects=set(), calls=set())
            self.functions[fn] = self.function
            self.enter(self.new(params))
            for param,kind in annotations.items():
                self.constraints.append(((fn,self.env[param]),kind))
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
        unknown = self.named_types.difference(self.structs)
        if unknown:
            self.error(f'unknown record types {sorted(unknown)}')
        infer(self.functions,self.constraints,self.structs)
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
                self.error(f'missing capabilities: {sorted(f["effects"] - grants)}')
            for key in ('effects', 'calls'):
                f[key] = sorted(f[key])
        return dict(format='axl.typed.v2', structs=self.structs, functions=self.functions)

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
                kind = self.annotation() if self.accept(':') else None
                self.need('=')
                value = self.expr()
                if kind:
                    self.constraints.append(((self.fn,value),kind))
                self.env[name] = value
                if mutable:
                    self.mutable.add(name)
            elif self.accept('return'):
                value = self.expr()
                self.block['term'] = ['return', value]
            elif self.accept('for'):
                self.for_loop()
            elif self.accept('while'):
                header = self.new(self.env)
                self.jump(header)
                self.enter(header)
                self.block['while_header'] = True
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
                    old = self.env[name]
                    value = self.expr()
                    self.env[name] = self.emit('rebind', old, value)
                elif self.accept('.'):
                    if name not in self.mutable:
                        self.error(f'cannot mutate {name}')
                    self.field(self.env[name],store=True)
                elif self.accept('['):
                    if name not in self.mutable:
                        self.error(f'cannot mutate {name}')
                    idx = self.expr()
                    self.need(']')
                    self.need('=')
                    self.emit('set', self.env[name], idx, self.expr())
                else:
                    self.call(name, statement=True)
            self.accept(';')
        self.mutable = outer

    def for_loop(self):
        name = self.name()
        if name in self.env:
            self.error('duplicate loop name')
        self.need('in')
        first = self.expr()
        outer = tuple(self.env)
        is_range = self.accept('..')
        end = self.expr() if is_range else self.emit('builtin','len',first)
        key = '$counter' + str(self.fresh())
        self.env[key] = first if is_range else self.emit('const',0)
        header = self.new(self.env)
        self.jump(header)
        self.enter(header)
        cond = self.emit('<',self.env[key],end)
        work, done = self.new(self.env), self.new(outer)
        self.block['term'] = ['branch', cond, self.edge(work), self.edge(done)]
        self.enter(work)
        self.env[name] = self.env[key] if is_range else self.emit('get',first,self.env[key])
        self.body()
        if self.block['term'] is None:
            self.env[key] = self.emit('+', self.env[key], self.emit('const',1))
            self.jump(header)
        self.enter(done)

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

    def call(self, name, statement=False, pipe=None):
        args = [] if pipe is None else [pipe]
        if self.accept('('):
            if not self.accept(')'):
                args.append(self.expr())
                while self.accept(','):
                    args.append(self.expr())
                self.need(')')
        elif pipe is None:
            self.error('expected call arguments')
        if name in ('print', 'println'):
            if not statement or len(args) != 1:
                self.error('expected one output argument')
            self.function['effects'].add('IO')
            return self.emit(name, *args)
        if name in BUILTINS:
            if len(args) != len(BUILTINS[name][0]):
                self.error(f'invalid builtin arity: {name}')
            return self.emit('builtin',name,*args)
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
        elif self.accept('{'):
            x = self.record()
        elif self.accept('['):
            items = []
            while not self.accept(']'):
                if items:
                    self.need(',')
                items.append(self.expr())
            if not items:
                self.error('empty array has no element type')
            x = self.emit('array', *items)
        elif self.token.startswith('"') and len(self.token)>1:
            x = self.emit('text',self.token[1:-1])
            self.pos += 1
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
        while self.token in ('[','.'):
            if self.accept('.'):
                x = self.field(x)
            else:
                self.need('[')
                x = self.emit('get',x,self.expr())
                self.need(']')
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
        if threshold == 1:
            while self.accept('|>'):
                x = self.call(self.name(),pipe=x)
        return x


class Machine:
    def __init__(self, ir, budget=1000000, argv=None, files=None):
        self.maps = []
        self.argv = argv if argv is not None else [b'program']
        self.files = files or {}
        self.functions = ir['functions']
        self.remaining = budget
        self.output = []

    def loop(self, name, block, regs):
        """Hook for invariant checks before evaluating a while condition."""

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
            if block.get('while_header'):
                self.loop(name, block, regs)
            for dest, op, *a in block['code']:
                if op == 'const':
                    v = a[0]
                elif op == 'text':
                    v = a[0].encode()
                elif op == 'rebind':
                    v = regs[a[1]]
                elif op in ('array','record'):
                    v = [regs[i] for i in a]
                elif op in ('get','set','field_get','field_set'):
                    arr, idx = regs[a[0]], regs[a[1]]
                    if not 0 <= idx < len(arr):
                        raise Fault(1)
                    if op in ('set','field_set'):
                        arr[idx] = regs[a[2]]
                    v = arr[idx]
                elif op == 'builtin':
                    if a[0] == 'exit':
                        raise Fault(regs[a[1]] & 255)
                    v = builtin(self,a[0],[regs[i] for i in a[1:]])
                elif op == 'call':
                    v = self.call(a[0], [regs[i] for i in a[1:]])
                elif op in ('print', 'println'):
                    item = regs[a[0]]
                    self.output.append((item if isinstance(item,bytes) else str(item).encode()) +
                                       (b'\n' if op == 'println' else b''))
                    v = 0
                else:
                    left,right = regs[a[0]],regs[a[1]]
                    if isinstance(left,bytes):
                        v = left+right if op=='+' else int((left==right) == (op=='=='))
                    else:
                        v = calculate(op,left,right)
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
        return status, b''.join(self.output)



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
                    if dst in used or op in ('print', 'println', 'call', '/', 'array', 'set', 'get', 'builtin', 'record', 'field_get', 'field_set'):
                        live.add(dst)
                        changed = True
                        if op not in ('const','text'):
                            used.update(args[1:] if op in ('call','builtin') else args)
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
                elif op == 'text':
                    data = args[0].encode()
                    label = f'.Lstr_{name}_{dst}'
                    emit('.pushsection .rodata')
                    emit(f'{label}: .quad {len(data)}, {label}+16')
                    emit('.byte '+','.join(map(str,[*data,0])))
                    emit('.popsection')
                    emit(f'leaq {label}(%rip), %rax')
                elif op == 'rebind':
                    emit(f'movq {slot(args[1])}, %rax')
                elif op in ('array','record'):
                    emit(f'movq ${8*(len(args)+1)}, %rdi')
                    emit('call axiom_rt_alloc')
                    emit(f'movq ${len(args)}, (%rax)')
                    for i, arg in enumerate(args,1):
                        emit(f'movq {slot(arg)}, %rcx')
                        emit(f'movq %rcx, {8*i}(%rax)')
                elif op in ('set','get','builtin','field_get','field_set'):
                    for reg, i in zip(regs, args[1:] if op=='builtin' else args):
                        emit(f'movq {slot(i)}, {reg}')
                    if op != 'builtin':
                        emit('call axiom_array_'+op.removeprefix('field_'))
                    elif args[0]=='len':
                        emit('movq (%rdi), %rax')
                    elif args[0]=='exit':
                        emit('movq $60, %rax')
                        emit('syscall')
                    else:
                        emit('call '+BUILTINS[args[0]][2])
                elif op in ('print', 'println'):
                    emit(f'movq {slot(args[0])}, %rdi')
                    emit('call axiom_print_str' if fn['types'][str(args[0])]==S else 'call axiom_print_i64')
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
                    if fn['types'][str(args[0])] == S:
                        emit('movq %rax, %rdi')
                        emit('movq %rcx, %rsi')
                        emit('call axiom_str_concat' if op=='+' else 'call axiom_str_eq')
                        if op == '!=':
                            emit('xorq $1, %rax')
                    elif op in ops:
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


class Divergence(ValueError):
    pass


def compare(source, compiler, runtime='build/bootrt.o', *, observations=None):
    def observe(engine, outcome):
        if observations is not None:
            import hashlib
            status, stdout = outcome
            observations[engine] = dict(exit=status, stdout_bytes=len(stdout),
                                        stdout_sha256=hashlib.sha256(stdout).hexdigest())
        return outcome

    ir = Lower(source).parse()
    # Differential mode must share inputs across engines. A real process can
    # observe its filename and host files, while the VM has an explicit fixture.
    for f in ir['functions'].values():
        for b in f['blocks']:
            for row in b['code']:
                if row[1] == 'builtin' and row[2] in ('arg','read_file'):
                    raise ValueError('file and argv input require a dedicated test fixture')
    expected = observe('mir', Machine(ir).run())
    optimized = optimize(ir)
    if observe('optimized_mir', Machine(optimized).run()) != expected:
        raise Divergence('optimizer changed interpreter result')
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/'unit.axl'
        exe = Path(d)/'unit'
        path.write_text(source)
        subprocess.run([compiler, path, '-o', exe], stdout=subprocess.DEVNULL, check=True, timeout=10)
        native = subprocess.run([exe], capture_output=True, timeout=10)
        if observe('axlc', (native.returncode, native.stdout)) != expected:
            raise Divergence(f'expected {expected}, got {(native.returncode, native.stdout)}')
        link(optimized, exe, runtime)
        generated = subprocess.run([exe], capture_output=True, timeout=10)
        if observe('optimized_native', (generated.returncode, generated.stdout)) != expected:
            raise Divergence(f'optimized MIR expected {expected}, got {(generated.returncode, generated.stdout)}')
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
