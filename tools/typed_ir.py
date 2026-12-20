"""Whole-program scalar and aggregate type constraints for AxiomLang SSA."""
from collections import defaultdict, deque
import math
import re

from contracts import CONTRACTS

I, S, F = 'i64', 'str', 'f64'
TYPES = frozenset((I, S, F))
KINDS = {'i': I, 's': S, 'f': F, 'l': None}
BUILTINS = {
    name: (tuple(KINDS[k] for k in args), KINDS[result], symbol, caps.split())
    for name,(args,result,caps,symbol) in CONTRACTS.items() if symbol is not None
}


def infer(functions, constraints, structs):
    """Propagate finite type domains across back edges, forward calls and returns."""
    if TYPES.intersection(structs):
        raise ValueError('struct has a reserved type name')
    # Track base types separately from array rank. Each edge fixes the
    # difference in rank, even across calls and loop back edges.
    kinds = TYPES.union(structs)
    edges = defaultdict(list)
    scalars = set()
    sized = set()
    domains = defaultdict(lambda: kinds)
    relations = []
    watch = defaultdict(list)

    def restrict(key, allowed):
        scalars.add(key)
        narrow(key, allowed)

    def narrow(key, allowed):
        options = domains[key].intersection(allowed)
        if not options:
            raise ValueError(f'{key[0]}: incompatible types for %{key[1]}: '
                             f'{sorted(domains[key])} vs {sorted(allowed)}')
        if options != domains[key]:
            domains[key] = options
            return True
        return False

    def relate(keys, choices):
        for key in keys:
            watch[key].append(len(relations))
        relations.append((keys, choices))

    identity = tuple((t,t) for t in kinds)

    def unify(a, b, delta=0):
        edges[a].append((b, -delta))
        edges[b].append((a, delta))
        relate((a,b), identity)

    restrict(('main',0), [I])
    for key, kind in constraints:
        restrict(key, [kind])
    for name, f in functions.items():
        def key(i):
            return name, i
        for block in f['blocks']:
            for dst, op, *args in block['code']:
                out = key(dst)
                if op in ('const','text'):
                    restrict(out, [S if op == 'text' else I])
                elif op in ('print','println'):
                    restrict(key(args[0]), [I,S])
                    restrict(out, [I])
                elif op == 'call':
                    target = functions[args[0]]
                    unify(out, (args[0],0))
                    for arg, param in zip(args[1:], target['blocks'][0]['params'].values(), strict=True):
                        unify(key(arg), (args[0],param))
                elif op == 'builtin':
                    params, result, _, effects = BUILTINS[args[0]]
                    f['effects'].update(effects)
                    restrict(out,[result])
                    for arg, kind in zip(args[1:], params, strict=True):
                        if kind:
                            restrict(key(arg), [kind])
                        else:
                            sized.add(key(arg))
                elif op == 'rebind':
                    unify(out, key(args[0]))
                    unify(out, key(args[1]))
                elif op == 'record':
                    f['effects'].add('Memory')
                elif op in ('field_get','field_set'):
                    if op == 'field_set':
                        restrict(out,[I])
                elif op == 'array':
                    f['effects'].add('Memory')
                    for item in args:
                        unify(out, key(item), 1)
                elif op in ('get','set'):
                    restrict(key(args[1]),[I])
                    unify(key(args[0]), out if op == 'get' else key(args[2]), 1)
                    if op == 'set':
                        restrict(out,[I])
                elif op in ('+', '==', '!='):
                    scalars.update((key(args[0]), key(args[1]), out))
                    relate((key(args[0]), key(args[1]), out), [(I,I,I),(S,S,S if op=='+' else I)])
                else:
                    for i in [dst,*args]:
                        restrict(key(i),[I])
            term = block['term']
            if term[0] == 'return':
                unify(key(0),key(term[1]))
            if term[0] == 'branch':
                restrict(key(term[1]),[I])
            if term[0] in ('jump','branch'):
                for dest, ids in term[1 if term[0]=='jump' else 2:]:
                    for arg, param in zip(ids, f['blocks'][dest]['params'].values(), strict=True):
                        unify(key(arg),key(param))
    ranks = {}
    for root in edges:
        if root in ranks:
            continue
        relative = {root: 0}
        pending = [root]
        while pending:
            a = pending.pop()
            for b, step in edges[a]:
                rank = relative[a] + step
                if b not in relative:
                    relative[b] = rank
                    pending.append(b)
                elif relative[b] != rank:
                    raise ValueError(f'{b}: inconsistent array rank')
        low = min(relative.values())
        for node, rank in relative.items():
            if node in scalars and rank != low:
                raise ValueError(f'{node}: expected scalar, got array')
            ranks[node] = rank - low
    for node in sized:
        if not ranks.get(node):
            narrow(node, [S])
    queue = deque(range(len(relations)))
    while queue:
        keys, choices = relations[queue.popleft()]
        possible = [choice for choice in choices if all(t in domains[k] for k,t in zip(keys,choice))]
        if not possible:
            raise ValueError(f'{keys[0][0]}: no compatible signature for {keys}')
        for i,k in enumerate(keys):
            if narrow(k,{row[i] for row in possible}):
                queue.extend(watch[k])
    for name,f in functions.items():
        def resolve(i):
            candidates = domains[name,i]
            suffix = "[]" * ranks.get((name,i), 0)
            if len(candidates)==1:
                return next(iter(candidates)) + suffix
            if I in candidates:
                return I + suffix
            raise ValueError(f'{name}: ambiguous type for %{i}')
        f['result'] = resolve(0)
        f['types'] = {}
        for b in f['blocks']:
            for i in b['params'].values():
                f['types'][str(i)] = resolve(i)
            for dst,op,*args in b['code']:
                f['types'][str(dst)] = resolve(dst)
                if op == '+' and resolve(dst)==S:
                    f['effects'].add('Memory')


def builtin(vm, name, args):
    """Reference operations on bytes. File input is injected by the caller."""
    if name == 'args_count':
        return len(vm.argv)
    a = args[0]
    if name == 'arg':
        return vm.argv[a] if 0 <= a < len(vm.argv) else b''
    if name == 'read_file':
        return vm.files.get(a,b'')[:65536]
    if name == 'len':
        return len(a)
    if name == 'substr':
        return a[args[1]:args[1]+args[2]] if min(args[1:]) >= 0 else b''
    if name == 'char_at':
        return a[args[1]] if 0 <= args[1] < len(a) else -1
    if name == 'int_to_str':
        return str(a).encode()
    if name == 'to_int':
        match = re.match(rb'-?[0-9]+', a)
        return (int(match[0]) + 2**63) % 2**64 - 2**63 if match else 0
    if name == 'map_create':
        vm.maps.append({})
        return len(vm.maps)
    if name.startswith('map_'):
        if not 1 <= a <= len(vm.maps):
            raise ValueError('invalid map handle')
        table = vm.maps[a-1]
        if name == 'map_set':
            table[args[1]] = args[2]
            return 1
        if name == 'map_has':
            return int(args[1] in table)
        return table.get(args[1],0)
    if name == 'f64_from_int':
        return float(a)
    if name == 'f64_to_int':
        return int(a) if -(2**63) <= a < 2**63 else -(2**63)
    if name == 'f64_sqrt':
        return math.sqrt(a) if a >= 0 else math.nan
    if name == 'f64_to_str':
        if not math.isfinite(a) or abs(a) >= 2**63:
            raise ValueError('non-finite or out-of-range float formatting')
        x = abs(a)
        return (('-' if a<0 else '') + f'{int(x)}.{int((x-int(x))*1000000):06d}').encode()
    b = args[1]
    if name == 'f64_add':
        return a+b
    if name == 'f64_sub':
        return a-b
    if name == 'f64_mul':
        return a*b
    if name == 'f64_lt':
        return int(a<b)
    if name == 'f64_div':
        if b == 0:
            return math.nan if a == 0 else math.copysign(math.inf,a*math.copysign(1,b))
        return a/b
    raise ValueError(name)
