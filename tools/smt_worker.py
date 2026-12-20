"""One isolated Z3 context per function, called only with generated SMT-LIB."""
import ctypes as c
import json
import re
import sys


def solve(request):
    lib = c.CDLL('libz3.so.4')
    ptr, string = c.c_void_p, c.c_char_p
    for name, result, args in [
        ('Z3_mk_config', ptr, []), ('Z3_mk_context', ptr, [ptr]),
        ('Z3_del_config', None, [ptr]), ('Z3_del_context', None, [ptr]),
        ('Z3_eval_smtlib2_string', string, [ptr,string]),
    ]:
        fn = getattr(lib,name)
        fn.restype, fn.argtypes = result,args
    config = lib.Z3_mk_config()
    ctx = lib.Z3_mk_context(config)
    lib.Z3_del_config(config)

    def run(script):
        return lib.Z3_eval_smtlib2_string(ctx,script.encode()).decode().strip()

    try:
        version = run('(get-info :version)')
        answer = run('(set-option :memory_max_size 512)\n(set-option :timeout 3000)\n' + request['base'] + '\n(check-sat)')
        if answer != 'sat':
            return dict(error='empty input domain' if answer == 'unsat' else 'domain undecided')
        answer = run(request['bad'] + '\n(check-sat)')
        if answer not in ('sat','unsat'):
            return dict(error='solver undecided')
        values = []
        if answer == 'sat':
            for i in range(request['arity']):
                raw = run(f'(get-value (p{i}))')
                match = re.fullmatch(rf'\(\(p{i}\s+(?:(\d+)|\(-\s+(\d+)\))\)\)',raw)
                if not match:
                    return dict(error='unexpected model value')
                values.append(int(match[1]) if match[1] else -int(match[2]))
        return dict(answer=answer, inputs=values, version=version)
    finally:
        lib.Z3_del_context(ctx)


if __name__ == '__main__':
    try:
        print(json.dumps(solve(json.load(sys.stdin))))
    except (OSError, AttributeError):
        print(json.dumps(dict(error='Z3 unavailable, install libz3.so.4')))
