# Full text notifications. Decode the document before calling the compiler lexer.
.section .bss
document: .skip 65536
.section .rodata
diag_a: .ascii "\",\"diagnostics\":[{\"range\":{\"start\":{\"line\":"
diag_b: .ascii ",\"character\":"
diag_c: .ascii "},\"end\":{\"line\":"
diag_d: .ascii "}},\"severity\":1,\"message\":\"Static division by zero\"}]}}"
diag_end:
.section .text
# Append either an empty diagnostics array or the first literal zero divisor.
append_diagnostics:
    pushq %rdi
    leaq lsp_in_buf(%rip), %rsi
    movq %rsi, %rcx
    addq lsp_in_len(%rip), %rcx
.L_key:
    leaq 6(%rsi), %rax
    cmpq %rcx, %rax
    jae .L_empty
    incq %rsi
    cmpl $0x78657422, -1(%rsi)
    jne .L_key
    cmpw $0x2274, 3(%rsi)
    jne .L_key
    addq $5, %rsi
.L_value:
    cmpq %rcx, %rsi
    jae .L_empty
    lodsb
    cmpb $32, %al
    jbe .L_value
    cmpb $58, %al
    je .L_value
    cmpb $34, %al
    jne .L_key
    leaq document(%rip), %rdi
.L_decode:
    cmpq %rcx, %rsi
    jae .L_empty
    lodsb
    cmpb $34, %al
    je .L_tokens
    cmpb $92, %al
    jne .L_store
    cmpq %rcx, %rsi
    jae .L_empty
    lodsb
    cmpb $110, %al
    jne 1f
    movb $10, %al
1:  cmpb $116, %al
    jne 2f
    movb $9, %al
2:  cmpb $114, %al
    jne .L_store
    movb $13, %al
.L_store:
    stosb
    jmp .L_decode
.L_tokens:
    leaq document(%rip), %r12
    movq %rdi, %r13
    subq %r12, %r13
    xorq %rdx, %rdx
    xorq %r15, %r15
.L_token:
    cmpq %r13, %rdx
    jae .L_empty
    movq %r12, %rdi
    movq %r13, %rsi
    pushq %rdx
    call lexer_next_token
    popq %rcx
    cmpq %rcx, %rdx
    jbe .L_empty
    cmpq $TOK_SLASH, %r15
    movq %rax, %r15
    jne .L_token
    cmpq $TOK_INT, %rax
    jne .L_token
    cmpq $1, %r9
    jne .L_token
    cmpb $48, (%r12,%r8)
    jne .L_token
    xorq %r13, %r13
    xorq %r15, %r15
    xorq %rdx, %rdx
.L_count:
    cmpq %r8, %rdx
    jae .L_range
    movzbl (%r12,%rdx), %eax
    incq %rdx
    cmpb $10, %al
    jne 1f
    incq %r13
    xorq %r15, %r15
    jmp .L_count
1:  cmpb $128, %al
    jb 2f
    cmpb $192, %al
    jb .L_count
    cmpb $240, %al
    jb 2f
    incq %r15
2:  incq %r15
    jmp .L_count
.L_range:
    popq %rdi
    leaq diag_a(%rip), %rsi
    movq $diag_b-diag_a, %rcx
    rep movsb
    movq %r13, %rax
    call .L_decimal
    leaq diag_b(%rip), %rsi
    movq $diag_c-diag_b, %rcx
    rep movsb
    movq %r15, %rax
    call .L_decimal
    leaq diag_c(%rip), %rsi
    movq $diag_d-diag_c, %rcx
    rep movsb
    movq %r13, %rax
    call .L_decimal
    leaq diag_b(%rip), %rsi
    movq $diag_c-diag_b, %rcx
    rep movsb
    leaq 1(%r15), %rax
    call .L_decimal
    leaq diag_d(%rip), %rsi
    movq $diag_end-diag_d, %rcx
    rep movsb
    ret
.L_empty:
    popq %rdi
    leaq lsp_diag_ok_suf(%rip), %rsi
    movq $lsp_diag_ok_suf_len, %rcx
    rep movsb
    ret
.L_decimal:
    xorq %rdx, %rdx
    movq $10, %rcx
    divq %rcx
    pushq %rdx
    testq %rax, %rax
    jz 1f
    call .L_decimal
1:  popq %rax
    addb $48, %al
    stosb
    ret
