.text
.global _start
_start:
    movq (%rsp), %rax
    movq %rax, axiom_argc(%rip)
    leaq 8(%rsp), %rax
    movq %rax, axiom_argv(%rip)
    call user_main
    movq %rax, %rdi
    movq $60, %rax
    syscall
.global boot_newline
boot_newline:
    pushq $10
    movq %rsp, %rsi
    movq $1, %rax
    movq %rax, %rdi
    movq %rax, %rdx
    syscall
    popq %rax
    ret
.global boot_div
boot_div:
    testq %rcx, %rcx
    jz axiom_div_zero
    cmpq $-1, %rcx
    jne 1f
    movabsq $0x8000000000000000, %rdx
    cmpq %rdx, %rax
    je axiom_div_overflow
1:  cqo
    idivq %rcx
    ret
.include "build/bootstrap_runtime.s"
