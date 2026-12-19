# Conservative block-local escape analysis. Return -1 if a mark cannot be
# restored, 0 for a non-allocating tree and 1 for a potentially allocating tree.
# Reject stores, unknown effects, jumps, returns and scheduler operations.
# The recursive walk covers sibling lists as well as both expression operands.
.section .rodata
region_calls:
    .quad kw_int2str_str, 10, 1
    .quad kw_substr_str,   6, 1
    .quad kw_println_str,  7, 0
    .quad kw_print_str,    5, 0
    .quad kw_len_str,      3, 0
    .quad 0, 0, 0
.section .text
.global region_effect
region_effect:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    xorq %r13, %r13
.L_region_list:
    testq %r12, %r12
    jz .L_region_done
    movq AST_OFF_TYPE(%r12), %rax
    cmpq $AST_INT, %rax
    je .L_region_next
    cmpq $AST_IDENT, %rax
    je .L_region_next
    cmpq $AST_STRING, %rax
    je .L_region_next
    cmpq $AST_LET, %rax
    je .L_region_children
    cmpq $AST_PARAM, %rax
    je .L_region_children
    cmpq $AST_UNARY, %rax
    je .L_region_children
    cmpq $AST_INDEX, %rax
    je .L_region_children
    cmpq $AST_ARRAY, %rax
    je .L_region_alloc
    cmpq $AST_STRUCT_LIT, %rax
    je .L_region_alloc
    cmpq $AST_EXPR_BIN, %rax
    je .L_region_binary
    cmpq $AST_CALL, %rax
    jne .L_region_unsafe
    leaq region_calls(%rip), %r14
.L_region_find:
    movq (%r14), %rdx
    testq %rdx, %rdx
    jz .L_region_unsafe
    movq 8(%r14), %rcx
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call slice_eq
    testq %rax, %rax
    jnz .L_region_builtin
    addq $24, %r14
    jmp .L_region_find
.L_region_builtin:
    orq 16(%r14), %r13
    jmp .L_region_children
.L_region_binary:
    # '+' can concatenate strings.
    cmpq $TOK_PLUS, AST_OFF_VAL(%r12)
    jne .L_region_children
.L_region_alloc:
    movq $1, %r13
.L_region_children:
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call region_effect
    orq %rax, %r13
    js .L_region_done
    movq AST_OFF_RIGHT_PTR(%r12), %rdi
    call region_effect
    orq %rax, %r13
    js .L_region_done
.L_region_next:
    movq AST_OFF_NEXT_PTR(%r12), %r12
    jmp .L_region_list
.L_region_unsafe:
    movq $-1, %r13
.L_region_done:
    movq %r13, %rax
    popq %r14
    popq %r13
    popq %r12
    ret
