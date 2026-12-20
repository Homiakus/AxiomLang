"""Paired, single-core, end-to-end runtime measurements. No timing thresholds."""
from pathlib import Path
import json
import os
import statistics
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
AXLC = HERE.parents[1] / 'bin/axlc'
CASES = [('integer', 10000000, 151227966), ('fib', 35, 9227465),
         ('float', 8000000, 4000001208)]


def measure(path, argument, expected):
    start = time.perf_counter_ns()
    out = subprocess.check_output([path, str(argument)], timeout=15)
    elapsed = time.perf_counter_ns() - start
    if out.strip() != str(expected).encode():
        raise RuntimeError(f'{path} returned {out!r}, expected {expected}')
    return round(elapsed / 1e6, 4)


def run(folder):
    cpu = min(os.sched_getaffinity(0))
    model = next(line.split(':', 1)[1].strip() for line in
                 Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name'))
    print('AXBENCH', model, 'cpu', cpu, subprocess.check_output(['rustc', '-V'], text=True).strip())
    for case, n, expected in CASES:
        programs = {'axlc': folder / (case + '-ax'), 'rust': folder / (case + '-rs')}
        subprocess.run([AXLC, HERE / (case + '.axl'), '-o', programs['axlc']],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run(['rustc', '-C', 'opt-level=3', HERE / (case + '.rs'),
                        '-o', programs['rust']], check=True)
        times = {k: [] for k in programs}
        sizes = {}
        for k, path in programs.items():
            subprocess.run(['strip', '--strip-all', path], check=True)
            sizes[k] = path.stat().st_size
        original = os.sched_getaffinity(0)
        try:
            os.sched_setaffinity(0, {cpu})
            for i in range(14):
                for k in (list(programs) if i % 2 == 0 else list(reversed(programs))):
                    ms = measure(programs[k], n, expected)
                    if i >= 2:
                        times[k].append(ms)
        finally:
            os.sched_setaffinity(0, original)
        med = {k: statistics.median(v) for k, v in times.items()}
        print('AXBENCH', json.dumps(dict(case=case, n=n, expected=expected, bytes=sizes,
              median_ms=med, ratio=med['axlc']/med['rust'], samples_ms=times)))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
