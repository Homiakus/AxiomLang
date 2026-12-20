"""Regenerate expected results independently with python3 reference.py > cases.json."""
import json
import math

sizes = dict(integer=10_000_000, fib=35, float=8_000_000, power=12_000_000,
             gcd=600_000, collatz=150_000, lookup=15_000_000, sqrt=5_000_000,
             branch=6_000_000, polynomial=20_000_000)


def signed(x):
    return (x + (1 << 63)) % (1 << 64) - (1 << 63)


def reference(case, n):
    if case == 'integer':
        return 17 * pow(48271, n, 2147483647) % 2147483647
    if case == 'fib':
        a, b = 0, 1
        for _ in range(n):
            a, b = b, a+b
        return a
    if case == 'float':
        x = 1.0
        for _ in range(n):
            x += 1/x
        return int(x * 1_000_000)
    if case == 'power':
        x = -17
        for i in range(n):
            x = math.trunc((i - x*7)/8)
        return x
    if case == 'gcd':
        return sum(math.gcd(i,104729) for i in range(1,n))
    if case == 'collatz':
        count = 0
        for x in range(1,n):
            while x > 1:
                x = x//2 if x%2 == 0 else 3*x+1
                count += 1
        return count
    if case == 'lookup':
        cycle = [3,1,6,2,4,5,7,0]
        return sum(cycle)*(n//8) + sum(cycle[:n%8])
    if case == 'sqrt':
        x = 0.0
        for i in range(n):
            x = math.sqrt(x+i)
        return int(x * 1_000_000)
    if case == 'branch':
        x, count = 17, 0
        for _ in range(n):
            x = signed(x*31+7)
            count += 1 if x > 0 else -1
        return count
    if case == 'polynomial':
        x = 13
        for i in range(n):
            x = signed(x*x+i)
        return x
    raise ValueError(case)


if __name__ == '__main__':
    cases = {}
    for case, size in sizes.items():
        inputs = [33,34,35] if case == 'fib' else [size//4+1, size//2+3, size]
        cases[case] = [[n,reference(case,n)] for n in inputs]
    print(json.dumps(cases, indent=2))
