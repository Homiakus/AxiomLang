"""Exercise the actual regression suite against isolated compiler mutations."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

import verify

ROOT = verify.ROOT
MUTANTS = [
    ("add-to-sub", "insn_add:", "addq %rcx", "subq %rcx"),
    ("sub-to-add", "insn_sub:", "subq %rcx", "addq %rcx"),
    ("mul-to-add", "insn_mul:", "imulq %rcx", "addq %rcx"),
    ("division-guard", "insn_div:", "jz axiom_div_zero", "jnz axiom_div_zero"),
    ("overflow-guard", "insn_div:", "cmpq $-1, %rcx", "cmpq $-2, %rcx"),
]


def rebuild(folder, text):
    (folder / "src_asm/compiler.s").write_text(text)
    verify.run("make", "build-asm", cwd=folder)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copytree(ROOT / "src_asm", folder / "src_asm")
        shutil.copy(ROOT / "Makefile", folder)
        source = (folder / "src_asm/compiler.s").read_text()
        rebuild(folder, source)
        shutil.copy(verify.BIN / "axlc_stage1", folder / "bin")
        verify.BIN = folder / "bin"
        print(json.dumps({
            "revision": verify.run("git", "rev-parse", "HEAD").decode().strip(),
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "assembler": verify.run("as", "--version").decode().splitlines()[0],
            "linker": verify.run("ld", "--version").decode().splitlines()[0],
        }))
        verify.check_programs(folder)
        survived = []
        for name, label, old, new in MUTANTS:
            start = source.index(label)
            end = source.index("\ninsn_", start)
            section = source[start:end]
            verify.equal(section.count(old), 1)
            rebuild(folder, source[:start] + section.replace(old, new) + source[end:])
            try:
                verify.check_programs(folder)
            except AssertionError as err:
                print(json.dumps(dict(mutant=name, result="killed", evidence=str(err)[:500])))
            else:
                survived.append(name)
                print(json.dumps(dict(mutant=name, result="survived")))
        verify.equal(survived, [])


if __name__ == "__main__":
    main()
