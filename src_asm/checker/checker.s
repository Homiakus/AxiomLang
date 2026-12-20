.include "src_asm/include/axiom_defs.inc"
.include "src_asm/include/mca_memory.inc"
.include "src_asm/include/ast_defs.inc"

.equ TYPE_UNKNOWN, 0
.equ TYPE_INT,     1
.equ TYPE_STR,     2
.equ TYPE_ARR,     3
.equ RECORD_BASE, 256  # even IDs are records, odd IDs their arrays
.equ TYPE_STR_ARR, 6

.section .data
.include "src_asm/include/contracts.inc"
.equ CONTRACT_SIZE, 48
.equ TYPE_F64, 5
# 7 and 8 are reserved for builtin argument classes.
.equ TYPE_INT_ARR, 9
.equ TYPE_F64_ARR, 10
# Higher ranks retain the original rank-one type in the low word.
.equ ARRAY_LEVEL, 65536


.section .bss
# Keep in sync with register_struct_fields in compiler.s
record_nodes: .skip 512 * 8
field_nodes: .skip 512 * 8
field_owners: .skip 512 * 8
record_count: .quad 0
field_count: .quad 0
chk_effects: .quad 0
.align 8
.global chk_err_code, chk_err_line
chk_err_code:   .quad 0
chk_err_line:   .quad 0

chk_deny_mem:   .quad 0

chk_fn_ptrs:    .skip 4096 * 8
chk_fn_lens:    .skip 4096 * 8
chk_fn_ret_types: .skip 4096 * 8
chk_fn_param_cnt: .skip 4096 * 8
chk_fn_params:  .skip 4096 * 8
chk_fn_cnt:     .quad 0

chk_var_ptrs:   .skip 4096 * 8
chk_var_lens:   .skip 4096 * 8
chk_var_types:  .skip 4096 * 8
chk_mut: .skip 4096
chk_return: .quad 0
chk_var_cnt:    .quad 0

.section .text
.global checker_verify_program
.global checker_validate_bounds
.global chk_get_fn_ret_type
.global chk_get_var_type

# ==============================================================================
# checker_verify_program(ast_root: %rdi) -> %rax (0 = VALID, 1 = INVARIANT_FAIL)
# ==============================================================================
checker_verify_program:
    pushq %rbp
    movq %rsp, %rbp
    pushq %r12

    testq %rdi, %rdi
    jz .L_chk_fail
    cmpq $AST_PROGRAM, AST_OFF_TYPE(%rdi)
    jne .L_chk_fail

    movq %rdi, %r12
    movq $0, chk_err_code(%rip)
    movq $0, chk_err_line(%rip)
    movq $-1, chk_effects(%rip)

    movq $0, chk_deny_mem(%rip)
    movq $0, chk_fn_cnt(%rip)
    movq $0, chk_var_cnt(%rip)

    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call collect_records
    testq %rax, %rax
    jnz .L_chk_fail

    # Pass 1: Collect all fn names and require [...] capabilities
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_collect_top

    # Pass 2: Full recursive semantic, type, capability & invariant check
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list

    popq %r12
    leave
    ret

.L_chk_fail:
    movq $1, %rax
    popq %r12
    leave
    ret

# Find a named node from %rdi in table %r9 of length %r10.
# Return index in %r11, matching node or zero in %rax.
lookup_node:
    movq AST_OFF_NAME_LEN(%rdi), %rsi
    movq AST_OFF_NAME_PTR(%rdi), %rdi
    xorq %r11, %r11
.L_lookup_loop:
    cmpq %r10, %r11
    jae .L_lookup_none
    movq (%r9,%r11,8), %rax
    movq AST_OFF_NAME_PTR(%rax), %rdx
    movq AST_OFF_NAME_LEN(%rax), %rcx
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_lookup_hit
    incq %r11
    jmp .L_lookup_loop
.L_lookup_hit:
    movq (%r9,%r11,8), %rax
    ret
.L_lookup_none:
    xorq %rax, %rax
    ret

lookup_field:
    leaq field_nodes(%rip), %r9
    movq field_count(%rip), %r10
    jmp lookup_node

collect_records:
    pushq %r12
    pushq %r13
    movq %rdi, %r12
    movq $0, record_count(%rip)
    movq $0, field_count(%rip)
.L_record_loop:
    testq %r12, %r12
    jz .L_records_ok
    cmpq $AST_STRUCT, AST_OFF_TYPE(%r12)
    jne .L_record_next
    cmpq $255, AST_OFF_VAL(%r12)
    je .L_record_bad
    cmpq $0, AST_OFF_NAME_LEN(%r12)
    je .L_record_bad
    movq %r12, %rdi
    leaq record_nodes(%rip), %r9
    movq record_count(%rip), %r10
    cmpq $512, %r10
    jae .L_record_bad
    call lookup_node
    testq %rax, %rax
    jnz .L_record_bad
    movq %r12, (%r9,%r10,8)
    incq record_count(%rip)
    movq AST_OFF_CHILD_PTR(%r12), %r13
    testq %r13, %r13
    jz .L_record_bad
.L_register_field:
    cmpq $255, AST_OFF_VAL(%r13)
    je .L_record_bad
    movq %r13, %rdi
    call lookup_field
    testq %rax, %rax
    jnz .L_record_bad
    cmpq $512, %r10
    jae .L_record_bad
    movq %r13, (%r9,%r10,8)
    movq record_count(%rip), %rax
    leaq RECORD_BASE-2(,%rax,2), %rax
    movq %rax, field_owners(,%r10,8)
    incq field_count(%rip)
    movq AST_OFF_NEXT_PTR(%r13), %r13
    testq %r13, %r13
    jnz .L_register_field
.L_record_next:
    movq AST_OFF_NEXT_PTR(%r12), %r12
    jmp .L_record_loop
.L_record_bad:
    movq AST_OFF_LINE(%r12), %rax
    movq %rax, chk_err_line(%rip)
    movq $6, chk_err_code(%rip)
    movq $1, %rax
    jmp .L_records_done
.L_records_ok:
    # Resolve every signature before collecting function return types.
    movq pending_annotations(%rip), %r12
.L_resolve_annotation:
    testq %r12, %r12
    jz .L_annotations_done
    movq %r12, %rdi
    leaq record_nodes(%rip), %r9
    movq record_count(%rip), %r10
    call lookup_node
    testq %rax, %rax
    jz .L_record_bad
    leaq RECORD_BASE(,%r11,2), %rax
    movq AST_OFF_RIGHT_PTR(%r12), %rdx
    orq %rax, AST_OFF_VAL(%rdx)
    movq AST_OFF_NEXT_PTR(%r12), %r12
    jmp .L_resolve_annotation
.L_annotations_done:
    # A field with no annotation is still zero after deferred resolution.
    movq field_count(%rip), %rcx
.L_validate_fields:
    testq %rcx, %rcx
    jz .L_fields_done
    decq %rcx
    movq field_nodes(,%rcx,8), %r12
    cmpq $0, AST_OFF_VAL(%r12)
    je .L_record_bad
    jmp .L_validate_fields
.L_fields_done:
    xorq %rax, %rax
.L_records_done:
    popq %r13
    popq %r12
    ret

# %rax receiver type, %rdi field node. Resolve reads and writes identically.
checked_field:
    pushq %rax
    call lookup_field
    popq %rdx
    testq %rax, %rax
    jz .L_field_bad
    testq %rdx, %rdx
    jz .L_field_ok
    cmpq field_owners(,%r11,8), %rdx
    jne .L_field_bad
.L_field_ok:
    movq AST_OFF_VAL(%rax), %rax
    ret
.L_field_bad:
    xorq %rax, %rax
    ret

checker_collect_top:
    pushq %r12
    movq %rdi, %r12
.L_cct_loop:
    testq %r12, %r12
    jz .L_cct_done
    movq AST_OFF_TYPE(%r12), %rax
    cmpq $AST_REQUIRE, %rax
    jne .L_cct_fn
    movq AST_OFF_RIGHT_PTR(%r12), %rax
    andq %rax, chk_effects(%rip)
.L_cct_mem:
    movq AST_OFF_RIGHT_PTR(%r12), %rcx
    testq $0x10000, %rcx
    jz .L_cct_next
    testq $2, %rcx
    jnz .L_cct_next
    movq $1, chk_deny_mem(%rip)
    jmp .L_cct_next
.L_cct_fn:
    cmpq $AST_FN, %rax
    jne .L_cct_next
    movq chk_fn_cnt(%rip), %rcx
    cmpq $4096, %rcx
    jge .L_cct_next
    movq AST_OFF_NAME_PTR(%r12), %rax
    leaq chk_fn_ptrs(%rip), %rdx
    movq %rax, (%rdx, %rcx, 8)
    movq AST_OFF_NAME_LEN(%r12), %rax
    leaq chk_fn_lens(%rip), %rdx
    movq %rax, (%rdx, %rcx, 8)
    movq AST_OFF_VAL(%r12), %rax
    testq %rax, %rax
    jnz .L_ret_known
    # Infer only for unannotated functions
    pushq %rcx
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call chk_infer_fn_body_ret
    popq %rcx
.L_ret_known:
    leaq chk_fn_ret_types(%rip), %rdx
    movq %rax, (%rdx, %rcx, 8)
    # Count parameters in AST_OFF_RIGHT_PTR(%r12)
    xorq %rax, %rax
    movq AST_OFF_RIGHT_PTR(%r12), %rdx
.L_cct_pcnt:
    testq %rdx, %rdx
    jz .L_cct_pdone
    incq %rax
    movq AST_OFF_NEXT_PTR(%rdx), %rdx
    jmp .L_cct_pcnt
.L_cct_pdone:
    leaq chk_fn_param_cnt(%rip), %rdx
    movq %rax, (%rdx, %rcx, 8)
    movq AST_OFF_RIGHT_PTR(%r12), %rax
    leaq chk_fn_params(%rip), %rdx
    movq %rax, (%rdx, %rcx, 8)
    incq chk_fn_cnt(%rip)
.L_cct_next:
    movq AST_OFF_NEXT_PTR(%r12), %r12
    jmp .L_cct_loop
.L_cct_done:
    popq %r12
    ret

checker_walk_list:
    pushq %rbp
    movq %rsp, %rbp
    pushq %r12
    movq %rdi, %r12
.L_wl_loop:
    testq %r12, %r12
    jz .L_wl_ok
    movq %r12, %rdi
    call checker_check_node
    testq %rax, %rax
    jnz .L_wl_fail
    movq AST_OFF_NEXT_PTR(%r12), %r12
    jmp .L_wl_loop
.L_wl_ok:
    xorq %rax, %rax
    popq %r12
    leave
    ret
.L_wl_fail:
    movq $1, %rax
    popq %r12
    leave
    ret

checker_check_node:
    pushq %rbp
    movq %rsp, %rbp
    pushq %r12
    pushq %r13
    movq %rdi, %r12

    movq AST_OFF_TYPE(%r12), %rax
    cmpq $1, %rax
    jl .L_cn_err_syntax
    cmpq $AST_REGION, %rax
    je .L_cn_region
    cmpq $25, %rax
    jg .L_cn_err_syntax

    cmpq $AST_FN, %rax
    je .L_cn_fn
    cmpq $AST_ACTOR, %rax
    je .L_cn_actor_skip
    cmpq $AST_STRUCT, %rax
    je .L_cn_actor_skip
    cmpq $AST_REQUIRE, %rax
    je .L_cn_actor_skip
    cmpq $AST_CAP, %rax
    je .L_cn_actor_skip
    cmpq $AST_BLOCK, %rax
    je .L_cn_scope
    cmpq $AST_WHILE, %rax
    je .L_cn_scope
    cmpq $AST_RETURN, %rax
    je .L_cn_return
    cmpq $AST_LET, %rax
    je .L_cn_let
    cmpq $AST_FOR, %rax
    je .L_cn_for
    cmpq $AST_ASSIGN, %rax
    je .L_cn_assign
    cmpq $AST_INDEX, %rax
    je .L_cn_index
    cmpq $AST_IDENT, %rax
    je .L_cn_ident
    cmpq $AST_CALL, %rax
    je .L_cn_call
    cmpq $AST_ARRAY, %rax
    je .L_cn_array
    cmpq $AST_STRUCT_LIT, %rax
    je .L_check_literal
    cmpq $AST_FIELD, %rax
    je .L_check_field
    cmpq $AST_UNARY, %rax
    je .L_cn_unary
    cmpq $AST_EXPR_BIN, %rax
    je .L_cn_bin
    jmp .L_cn_children

.L_cn_actor_skip_if_ok:
    testq %rax, %rax
    jnz .L_cn_err
.L_cn_actor_skip:
    xorq %rax, %rax
    popq %r13
    popq %r12
    leave
    ret

.L_check_field:
    cmpq $0, AST_OFF_CHILD_PTR(%r12)
    je .L_cn_actor_skip  # assignment target checked by its parent
    movq %r12, %rdi
    call checker_infer_type
    testq %rax, %rax
    jz .L_cn_err_type
    jmp .L_cn_children

.L_check_literal:
    movq %r12, %rdi
    call checker_infer_type
    testq %rax, %rax
    jz .L_cn_err_type
    subq $RECORD_BASE, %rax
    shrq $1, %rax
    movq record_nodes(,%rax,8), %rax
    movq AST_OFF_CHILD_PTR(%rax), %r13
    movq AST_OFF_CHILD_PTR(%r12), %r9
.L_check_members:
    testq %r9, %r9
    jz .L_check_end
    testq %r13, %r13
    jz .L_cn_err_type
    movq AST_OFF_NAME_PTR(%r9), %rdi
    movq AST_OFF_NAME_LEN(%r9), %rsi
    movq AST_OFF_NAME_PTR(%r13), %rdx
    movq AST_OFF_NAME_LEN(%r13), %rcx
    call chk_slice_eq
    testq %rax, %rax
    jz .L_cn_err_type
    movq AST_OFF_CHILD_PTR(%r9), %rdi
    testq %rdi, %rdi
    jz .L_cn_err_type
    pushq %r9
    call checker_infer_type
    popq %r9
    testq %rax, %rax
    jz .L_member_next
    cmpq AST_OFF_VAL(%r13), %rax
    jne .L_cn_err_type
.L_member_next:
    movq AST_OFF_NEXT_PTR(%r9), %r9
    movq AST_OFF_NEXT_PTR(%r13), %r13
    jmp .L_check_members
.L_check_end:
    testq %r13, %r13
    jnz .L_cn_err_type
    jmp .L_cn_alloc_chk

.L_cn_array:
    cmpq $0, chk_deny_mem(%rip)
    jne .L_cn_err_mem
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list
    testq %rax, %rax
    jnz .L_cn_err
    movq AST_OFF_CHILD_PTR(%r12), %r13
    testq %r13, %r13
    jz .L_cn_actor_skip
    pushq $TYPE_UNKNOWN
.L_element_next:
    movq %r13, %rdi
    call checker_infer_type
    testq %rax, %rax
    jz .L_element_advance
    cmpq $TYPE_UNKNOWN, (%rsp)
    je .L_element_remember
    cmpq (%rsp), %rax
    je .L_element_advance
    popq %rax
    jmp .L_cn_err_type
.L_element_remember:
    movq %rax, (%rsp)
.L_element_advance:
    movq AST_OFF_NEXT_PTR(%r13), %r13
    testq %r13, %r13
    jnz .L_element_next
.L_elements_done:
    popq %rax
    jmp .L_cn_actor_skip

.L_cn_alloc_chk:
    cmpq $0, chk_deny_mem(%rip)
    jne .L_cn_err_mem
    jmp .L_cn_children

.L_cn_region:
    cmpq $0, chk_deny_mem(%rip)
    jne .L_cn_err_mem
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call region_effect
    testq %rax, %rax
    jns .L_cn_scope
    movq $12, %rax
    jmp .L_cn_set_err

.L_cn_scope:
    movq chk_var_cnt(%rip), %r13
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list
    movq %r13, chk_var_cnt(%rip)
    testq %rax, %rax
    jnz .L_cn_err
    movq AST_OFF_RIGHT_PTR(%r12), %rdi
    call checker_walk_list
    movq %r13, chk_var_cnt(%rip)
    jmp .L_cn_actor_skip_if_ok

.L_cn_return:
    cmpq $0, chk_return(%rip)
    je .L_cn_children
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    testq %rdi, %rdi
    jz .L_cn_err_type
    call checker_infer_type
    cmpq chk_return(%rip), %rax
    jne .L_cn_err_type
    jmp .L_cn_children

.L_cn_fn:
    # The process entry point is invoked with no arguments and returns a status.
    cmpq $4, AST_OFF_NAME_LEN(%r12)
    jne .L_fn_signature
    movq AST_OFF_NAME_PTR(%r12), %rax
    cmpl $0x6e69616d, (%rax)
    jne .L_fn_signature
    cmpq $0, AST_OFF_RIGHT_PTR(%r12)
    jne .L_cn_err_type
    cmpq $TYPE_INT, AST_OFF_VAL(%r12)
    ja .L_cn_err_type
.L_fn_signature:
    movq AST_OFF_VAL(%r12), %rax
    cmpq $255, %rax
    je .L_cn_err_type
    movq %rax, chk_return(%rip)
    testq %rax, %rax
    jz .L_fn_enter
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call chk_returns
    testq %rax, %rax
    jz .L_cn_err_type
.L_fn_enter:
    movq chk_var_cnt(%rip), %r13
    movq $0, chk_var_cnt(%rip)

    movq AST_OFF_RIGHT_PTR(%r12), %rdi
.L_fn_p_loop:
    testq %rdi, %rdi
    jz .L_fn_body
    cmpq $6, chk_var_cnt(%rip)
    jae .L_cn_err_type
    cmpq $255, AST_OFF_VAL(%rdi)
    je .L_cn_err_type
    pushq %rdi
    movq AST_OFF_NAME_LEN(%rdi), %rsi
    movq AST_OFF_NAME_PTR(%rdi), %rdi
    call chk_has_var
    popq %rdi
    testq %rax, %rax
    jnz .L_cn_err_type
    pushq %rdi
    movq AST_OFF_NAME_PTR(%rdi), %rax
    movq AST_OFF_NAME_LEN(%rdi), %rsi
    movq AST_OFF_VAL(%rdi), %rdx
    movq %rax, %rdi
    call chk_add_var
    popq %rdi
    movq AST_OFF_NEXT_PTR(%rdi), %rdi
    jmp .L_fn_p_loop

.L_fn_body:
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list
    movq $0, chk_return(%rip)
    movq %r13, chk_var_cnt(%rip)
    popq %r13
    popq %r12
    leave
    ret

.L_cn_let:
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_has_var
    testq %rax, %rax
    jnz .L_cn_err_type
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list
    testq %rax, %rax
    jnz .L_cn_err

    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_infer_type
    movzwq AST_OFF_VAL(%r12), %rcx
    testq %rcx, %rcx
    jz .L_bind
    cmpq %rcx, %rax
    jne .L_cn_err_type
.L_bind:
    movq %rax, %rdx
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_add_var
    testq $LET_MUTABLE, AST_OFF_VAL(%r12)
    jz .L_bound
    movq chk_var_cnt(%rip), %rcx
    movb $1, chk_mut-1(%rcx)
.L_bound:
    xorq %rax, %rax
    popq %r13
    popq %r12
    leave
    ret

.L_cn_for:
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_has_var
    testq %rax, %rax
    jnz .L_cn_err_type
    movq chk_var_cnt(%rip), %r13
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list
    testq %rax, %rax
    jnz .L_cn_err
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_infer_type
    movq AST_OFF_CHILD_PTR(%r12), %rcx
    cmpq $AST_EXPR_BIN, AST_OFF_TYPE(%rcx)
    jne .L_for_collection
    cmpq $TOK_DOTDOT, AST_OFF_VAL(%rcx)
    movq $TYPE_INT, %rdx
    je .L_cnf_add
.L_for_collection:
    call chk_collection_element
    testq %rax, %rax
    js .L_cn_err_type
    movq %rax, %rdx
.L_cnf_add:
    # Preserve element kind until codegen, after the checker has left this scope.
    movq %rdx, AST_OFF_VAL(%r12)
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_add_var
    movq AST_OFF_RIGHT_PTR(%r12), %rdi
    call checker_walk_list
    movq %r13, chk_var_cnt(%rip)
    popq %r13
    popq %r12
    leave
    ret

.L_cn_assign:
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_has_var
    testq %rax, %rax
    jz .L_cn_err_var
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_get_var_type
    cmpb $0, chk_mut(%r8)
    je .L_cn_err_type
    movq AST_OFF_RIGHT_PTR(%r12), %rcx
    testq %rcx, %rcx
    jz .L_assign_plain
    cmpq $AST_INDEX, AST_OFF_TYPE(%rcx)
    je .L_assign_index
    movq %rcx, %rdi
    call checked_field
    testq %rax, %rax
    jz .L_cn_err_type
    jmp .L_assign_plain
.L_assign_index:
    call chk_collection_element
    testq %rax, %rax
    js .L_cn_err_type
    jmp .L_assign_plain
.L_assign_plain:
    movq %rax, %r13
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_infer_type
    testq %rax, %rax
    jz .L_cn_children
    testq %r13, %r13
    jz .L_cn_children
    cmpq %rax, %r13
    jne .L_cn_err_type
    jmp .L_cn_children

.L_cn_index:
    # Assignment targets have the base name on the parent, but share
    # the same index expression layout with reads.
    movq AST_OFF_RIGHT_PTR(%r12), %rdi
    call checker_infer_type
    cmpq $TYPE_INT, %rax
    ja .L_cn_err_type
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    testq %rdi, %rdi
    jz .L_cn_children
    call checker_infer_type
    call chk_collection_element
    testq %rax, %rax
    js .L_cn_err_type
    movq %rax, AST_OFF_VAL(%r12)
    jmp .L_cn_children

# Decode a collection in %rax. Unknown parameters stay unconstrained.
# This routine is also called by inference outside a checker frame.
chk_collection_element:
    cmpq $ARRAY_LEVEL, %rax
    jae chk_element_type
    cmpq $RECORD_BASE, %rax
    jb .L_scalar_collection
    testq $1, %rax
    jnz chk_element_type
    movq $-1, %rax
    ret
.L_scalar_collection:
    testq %rax, %rax
    jz .L_cit_unk
    cmpq $TYPE_ARR, %rax
    je .L_cit_unk
    cmpq $TYPE_STR_ARR, %rax
    jae chk_element_type
    movq $-1, %rax
    ret
chk_element_type:
    cmpq $ARRAY_LEVEL, %rax
    jb .L_rank_one
    subq $ARRAY_LEVEL, %rax
    ret
.L_rank_one:
    cmpq $TYPE_STR_ARR, %rax
    je .L_cit_str
    cmpq $TYPE_INT_ARR, %rax
    je .L_cit_int
    cmpq $RECORD_BASE, %rax
    jb .L_float_array
    testq $1, %rax
    jz .L_cit_unk
    decq %rax
    ret
.L_float_array:
    cmpq $TYPE_F64_ARR, %rax
    jne .L_cit_unk
    movq $TYPE_F64, %rax
    ret
.L_cn_ident:
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_has_var
    testq %rax, %rax
    jz .L_cn_err_var
    xorq %rax, %rax
    popq %r13
    popq %r12
    leave
    ret

# Input: AST_CALL in %rdi. Return contract pointer or zero.
lookup_builtin:
    pushq %r12
    pushq %r13
    movq %rdi, %r12
    leaq builtin_contracts(%rip), %r13
.L_contract:
    movq (%r13), %rdx
    testq %rdx, %rdx
    jz .L_contract_none
    movq 8(%r13), %rcx
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_contract_hit
    addq $CONTRACT_SIZE, %r13
    jmp .L_contract
.L_contract_hit:
    movq %r13, %rax
    jmp .L_contract_ret
.L_contract_none:
    xorq %rax, %rax
.L_contract_ret:
    popq %r13
    popq %r12
    ret

.L_cn_call:
    movq %r12, %rdi
    call lookup_builtin
    testq %rax, %rax
    jz .L_cn_beta_done
    movq %rax, %r13
.L_builtin:
    movq chk_effects(%rip), %rax
    cmpq $-1, %rax
    jne .L_mask
    # Legacy sources without require never get raw system calls implicitly.
    movq $59, %rax
.L_mask:
    notq %rax
    andq 24(%r13), %rax
    testq $1, %rax
    jnz .L_cn_err_cap
    testq $2, %rax
    jnz .L_cn_err_mem
    testq %rax, %rax
    jnz .L_missing_effect
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    xorq %rcx, %rcx
.L_arg_count:
    testq %rdi, %rdi
    jz .L_arg_done
    incq %rcx
    movq AST_OFF_NEXT_PTR(%rdi), %rdi
    jmp .L_arg_count
.L_arg_done:
    cmpq 16(%r13), %rcx
    jne .L_cn_err_type
    movq 40(%r13), %rcx
    movq AST_OFF_CHILD_PTR(%r12), %rdi
.L_arg_types:
    testq %rcx, %rcx
    jz .L_arg_pass
    pushq %rcx
    pushq %rdi
    call checker_infer_type
    popq %rdi
    popq %rcx
    testb %cl, %cl
    jz .L_arg_next
    testq %rax, %rax
    jz .L_arg_next
    cmpb $7, %cl
    je .L_sized
    cmpb $8, %cl
    je .L_printable
    cmpq $RECORD_BASE, %rax
    jae .L_cn_err_type
    cmpb %cl, %al
    jne .L_cn_err_type
    jmp .L_arg_next
.L_sized:
    cmpq $ARRAY_LEVEL, %rax
    jae .L_arg_next
    cmpq $RECORD_BASE, %rax
    jb .L_scalar_size
    testq $1, %rax
    jz .L_cn_err_type
    jmp .L_arg_next
.L_scalar_size:
    cmpq $TYPE_STR, %rax
    je .L_arg_next
    cmpq $TYPE_ARR, %rax
    je .L_arg_next
    cmpq $TYPE_STR_ARR, %rax
    jb .L_cn_err_type
    jmp .L_arg_next
.L_printable:
    cmpq $TYPE_INT, %rax
    je .L_arg_next
    cmpq $TYPE_STR, %rax
    jne .L_cn_err_type
.L_arg_next:
    shrq $8, %rcx
    movq AST_OFF_NEXT_PTR(%rdi), %rdi
    jmp .L_arg_types
.L_arg_pass:
    leaq kw_contract___axiom_spawn(%rip), %rax
    cmpq (%r13), %rax
    je .L_worker
    leaq kw_contract_thread_spawn(%rip), %rax
    cmpq (%r13), %rax
    jne .L_cn_children
.L_worker:
    movq AST_OFF_CHILD_PTR(%r12), %rcx
    cmpq $AST_IDENT, AST_OFF_TYPE(%rcx)
    jne .L_cn_err_fn
    movq AST_OFF_NAME_PTR(%rcx), %rdi
    movq AST_OFF_NAME_LEN(%rcx), %rsi
    call chk_has_fn
    testq %rax, %rax
    jz .L_cn_err_fn
    movq AST_OFF_CHILD_PTR(%r12), %rcx
    movq AST_OFF_NEXT_PTR(%rcx), %rdi
    testq %rdi, %rdi
    jnz .L_worker_arg
    movq AST_OFF_RIGHT_PTR(%r12), %rdi
.L_worker_arg:
    call checker_walk_list
    jmp .L_cn_actor_skip_if_ok
.L_missing_effect:
    bsfq %rax, %rax
    addq $6, %rax
    jmp .L_cn_set_err
.L_cn_beta_done:

    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_has_fn
    testq %rax, %rax
    jz .L_cn_err_fn
    # Verify argument count matches declared parameter count
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_get_fn_param_cnt
    movq %rax, %rcx          # expected param count
    xorq %rax, %rax          # actual arg count
    movq AST_OFF_CHILD_PTR(%r12), %rdx
.L_cnc_acnt:
    testq %rdx, %rdx
    jz .L_cnc_achk
    incq %rax
    movq AST_OFF_NEXT_PTR(%rdx), %rdx
    jmp .L_cnc_acnt
.L_cnc_achk:
    cmpq %rcx, %rax
    jne .L_cn_err_type
    # Check argument types against declared parameter types
    movq AST_OFF_NAME_PTR(%r12), %rdi
    movq AST_OFF_NAME_LEN(%r12), %rsi
    call chk_get_fn_params
    movq %rax, %r13          # param node
    movq AST_OFF_CHILD_PTR(%r12), %rbx  # arg node
.L_cnc_tloop:
    testq %r13, %r13
    jz .L_cn_children
    testq %rbx, %rbx
    jz .L_cn_children
    movq AST_OFF_VAL(%r13), %rcx
    testq %rcx, %rcx
    jz .L_cnc_tnext
    pushq %rcx
    movq %rbx, %rdi
    call checker_infer_type
    popq %rcx
    testq %rax, %rax
    jnz .L_compare_arg
    # An opaque word cannot safely satisfy a named record parameter.
    cmpq $RECORD_BASE, %rcx
    jae .L_cn_err_type
    jmp .L_cnc_tnext
.L_compare_arg:
    cmpq %rcx, %rax
    jne .L_cn_err_type
.L_cnc_tnext:
    movq AST_OFF_NEXT_PTR(%r13), %r13
    movq AST_OFF_NEXT_PTR(%rbx), %rbx
    jmp .L_cnc_tloop

.L_cn_unary:
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_infer_type
    cmpq $TYPE_STR, %rax
    jge .L_cn_err_type
    jmp .L_cn_children

.L_cn_bin:

    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_infer_type
    pushq %rax               # left type [0(%rsp)]
    movq AST_OFF_RIGHT_PTR(%r12), %rdi
    call checker_infer_type
    movq %rax, %rcx          # right type
    popq %rax                # left type

    # Check string + string, string == string, string != string
    movq AST_OFF_VAL(%r12), %rdx
    cmpq $TOK_PLUS, %rdx
    je .L_cnb_str_ok
    cmpq $TOK_EQ, %rdx
    je .L_cnb_str_ok
    cmpq $TOK_NEQ, %rdx
    je .L_cnb_str_ok
    jmp .L_cnb_num_only

.L_cnb_str_ok:
    cmpq $TYPE_STR, %rax
    jne .L_cnb_chk_r_str
    cmpq $TYPE_STR, %rcx
    je .L_string_pair
    cmpq $TYPE_UNKNOWN, %rcx
    je .L_cn_children
    jmp .L_cn_err_type
.L_cnb_chk_r_str:
    cmpq $TYPE_STR, %rcx
    jne .L_cnb_num_only
    cmpq $TYPE_UNKNOWN, %rax
    je .L_cn_children
    jmp .L_cn_err_type

.L_string_pair:
    cmpq $TOK_PLUS, AST_OFF_VAL(%r12)
    je .L_cn_alloc_chk
    jmp .L_cn_children
.L_cnb_num_only:
    cmpq $TYPE_STR, %rax
    jge .L_cn_err_type
    cmpq $TYPE_STR, %rcx
    jge .L_cn_err_type

    cmpq $TOK_SLASH, AST_OFF_VAL(%r12)
    jne .L_cn_children
    movq AST_OFF_RIGHT_PTR(%r12), %rcx
    testq %rcx, %rcx
    jz .L_cn_err_syntax
    movq %rcx, %rdi
    call constant_integer
    testq %rdx, %rdx
    jz .L_cn_children
    testq %rax, %rax
    jz .L_cn_err_div0

.L_cn_children:
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_walk_list
    testq %rax, %rax
    jnz .L_cn_err

    movq AST_OFF_RIGHT_PTR(%r12), %rdi
    call checker_walk_list
    testq %rax, %rax
    jnz .L_cn_err

    xorq %rax, %rax
    popq %r13
    popq %r12
    leave
    ret

.L_cn_err_syntax: movq $1, %rax; jmp .L_cn_set_err
.L_cn_err_div0:   movq $2, %rax; jmp .L_cn_set_err
.L_cn_err_var:    movq $3, %rax; jmp .L_cn_set_err
.L_cn_err_fn:     movq $4, %rax; jmp .L_cn_set_err
.L_cn_err_cap:    movq $5, %rax; jmp .L_cn_set_err
.L_cn_err_type:   movq $6, %rax; jmp .L_cn_set_err
.L_cn_err_mem:    movq $7, %rax
.L_cn_set_err:
    cmpq $0, chk_err_code(%rip)
    jne .L_cn_err
    movq %rax, chk_err_code(%rip)
    movq AST_OFF_LINE(%r12), %rcx
    movq %rcx, chk_err_line(%rip)
.L_cn_err:
    movq $1, %rax
    popq %r13
    popq %r12
    leave
    ret

# ==============================================================================
# checker_infer_type(node: %rdi) -> %rax (TYPE_*)
# ==============================================================================
checker_infer_type:
    testq %rdi, %rdi
    jz .L_cit_unk
    movq AST_OFF_TYPE(%rdi), %rax
    cmpq $AST_INDEX, %rax
    jne .L_cit_scalar
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
    call checker_infer_type
    jmp chk_element_type
.L_cit_scalar:
    cmpq $AST_FIELD, %rax
    jne .L_not_field
    pushq %rdi
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
    call checker_infer_type
    popq %rdi
    jmp checked_field
.L_not_field:
    cmpq $AST_INT, %rax
    je .L_cit_int
    cmpq $AST_EXPR_BIN, %rax
    je .L_cit_bin
    cmpq $AST_UNARY, %rax
    je .L_cit_int
    cmpq $AST_STRING, %rax
    je .L_cit_str
    cmpq $AST_ARRAY, %rax
    je .L_cit_arr
    cmpq $AST_STRUCT_LIT, %rax
    je .L_cit_struct
    cmpq $AST_CALL, %rax
    je .L_cit_call
    cmpq $AST_IDENT, %rax
    je .L_cit_ident
.L_cit_unk:
    movq $TYPE_UNKNOWN, %rax
    ret
.L_cit_call:
    pushq %rdi
    call lookup_builtin
    popq %rdi
    testq %rax, %rax
    jz .L_user_result
    movq 32(%rax), %rax
    ret
.L_user_result:
    movq AST_OFF_NAME_LEN(%rdi), %rsi
    movq AST_OFF_NAME_PTR(%rdi), %rdi
    jmp chk_get_fn_ret_type

chk_infer_fn_body_ret:
    # %rdi = stmt list -> %rax = TYPE_*
    pushq %r12
    movq %rdi, %r12
.L_cifr_loop:
    testq %r12, %r12
    jz .L_cifr_int
    cmpq $AST_RETURN, AST_OFF_TYPE(%r12)
    je .L_cifr_hit
    movq AST_OFF_NEXT_PTR(%r12), %r12
    jmp .L_cifr_loop
.L_cifr_hit:
    movq AST_OFF_CHILD_PTR(%r12), %rdi
    call checker_infer_type
    popq %r12
    ret
.L_cifr_int:
    movq $TYPE_INT, %rax
    popq %r12
    ret

chk_get_fn_ret_type:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    movq %rsi, %r13
    xorq %r14, %r14
.L_cgfr_loop:
    cmpq chk_fn_cnt(%rip), %r14
    jge .L_cgfr_int
    leaq chk_fn_ptrs(%rip), %rax
    movq (%rax, %r14, 8), %rdx
    leaq chk_fn_lens(%rip), %rax
    movq (%rax, %r14, 8), %rcx
    movq %r12, %rdi
    movq %r13, %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_cgfr_hit
    incq %r14
    jmp .L_cgfr_loop
.L_cgfr_hit:
    leaq chk_fn_ret_types(%rip), %rax
    movq (%rax, %r14, 8), %rax
    popq %r14
    popq %r13
    popq %r12
    ret
.L_cgfr_int:
    movq $TYPE_INT, %rax
    popq %r14
    popq %r13
    popq %r12
    ret

chk_get_fn_param_cnt:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    movq %rsi, %r13
    xorq %r14, %r14
.L_cgfp_loop:
    cmpq chk_fn_cnt(%rip), %r14
    jge .L_cgfp_zero
    leaq chk_fn_ptrs(%rip), %rax
    movq (%rax, %r14, 8), %rdx
    leaq chk_fn_lens(%rip), %rax
    movq (%rax, %r14, 8), %rcx
    movq %r12, %rdi
    movq %r13, %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_cgfp_hit
    incq %r14
    jmp .L_cgfp_loop
.L_cgfp_hit:
    leaq chk_fn_param_cnt(%rip), %rax
    movq (%rax, %r14, 8), %rax
    popq %r14
    popq %r13
    popq %r12
    ret
.L_cgfp_zero:
    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    ret

chk_get_fn_params:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    movq %rsi, %r13
    xorq %r14, %r14
.L_cgfpl_loop:
    cmpq chk_fn_cnt(%rip), %r14
    jge .L_cgfpl_zero
    leaq chk_fn_ptrs(%rip), %rax
    movq (%rax, %r14, 8), %rdx
    leaq chk_fn_lens(%rip), %rax
    movq (%rax, %r14, 8), %rcx
    movq %r12, %rdi
    movq %r13, %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_cgfpl_hit
    incq %r14
    jmp .L_cgfpl_loop
.L_cgfpl_hit:
    leaq chk_fn_params(%rip), %rax
    movq (%rax, %r14, 8), %rax
    popq %r14
    popq %r13
    popq %r12
    ret
.L_cgfpl_zero:
    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    ret
.L_cit_int:
    movq $TYPE_INT, %rax
    ret
.L_cit_bin:
    cmpq $TOK_PLUS, AST_OFF_VAL(%rdi)
    jne .L_cit_int
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
    jmp checker_infer_type
.L_cit_str:
    movq $TYPE_STR, %rax
    ret
.L_cit_arr:
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
.L_array_probe:
    testq %rdi, %rdi
    jz .L_cit_arr_plain
    pushq AST_OFF_NEXT_PTR(%rdi)
    call checker_infer_type
    popq %rdi
    testq %rax, %rax
    jz .L_array_probe
    movq $TYPE_STR_ARR, %rdx
    cmpq $TYPE_STR, %rax
    je .L_array_result
    movq $TYPE_INT_ARR, %rdx
    cmpq $TYPE_INT, %rax
    je .L_array_result
    movq $TYPE_F64_ARR, %rdx
    cmpq $TYPE_F64, %rax
    je .L_array_result
    cmpq $ARRAY_LEVEL, %rax
    jae .L_nested_array
    cmpq $RECORD_BASE, %rax
    jb .L_nested_array
    testq $1, %rax
    jnz .L_nested_array
    leaq 1(%rax), %rdx
    jmp .L_array_result
.L_nested_array:
    leaq ARRAY_LEVEL(%rax), %rdx
.L_array_result:
    movq %rdx, %rax
    ret
.L_cit_arr_plain:
    movq $TYPE_ARR, %rax
    ret
.L_cit_struct:
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
    testq %rdi, %rdi
    jz .L_cit_unk
    call lookup_field
    testq %rax, %rax
    jz .L_cit_unk
    movq field_owners(,%r11,8), %rax
    ret
.L_cit_ident:
    movq AST_OFF_NAME_LEN(%rdi), %rsi
    movq AST_OFF_NAME_PTR(%rdi), %rdi
    jmp chk_get_var_type

chk_add_var:
    # %rdi = ptr, %rsi = len, %rdx = type
    movq chk_var_cnt(%rip), %rcx
    cmpq $4096, %rcx
    jge .L_cav_done
    leaq chk_var_ptrs(%rip), %rax
    movq %rdi, (%rax, %rcx, 8)
    leaq chk_var_lens(%rip), %rax
    movq %rsi, (%rax, %rcx, 8)
    leaq chk_var_types(%rip), %rax
    movq %rdx, (%rax, %rcx, 8)
    movb $0, chk_mut(%rcx)
    incq chk_var_cnt(%rip)
.L_cav_done:
    ret

chk_get_var_type:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    movq %rsi, %r13
    movq chk_var_cnt(%rip), %r14
    decq %r14
.L_cgvt_loop:
    cmpq $0, %r14
    jl .L_cgvt_none
    leaq chk_var_ptrs(%rip), %rax
    movq (%rax, %r14, 8), %rdx
    leaq chk_var_lens(%rip), %rax
    movq (%rax, %r14, 8), %rcx
    movq %r12, %rdi
    movq %r13, %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_cgvt_hit
    decq %r14
    jmp .L_cgvt_loop
.L_cgvt_hit:
    movq %r14, %r8
    leaq chk_var_types(%rip), %rax
    movq (%rax, %r14, 8), %rax
    popq %r14
    popq %r13
    popq %r12
    ret
.L_cgvt_none:
    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    ret

chk_has_var:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    movq %rsi, %r13
    xorq %r14, %r14
.L_chv_loop:
    cmpq chk_var_cnt(%rip), %r14
    jge .L_chv_no
    leaq chk_var_ptrs(%rip), %rax
    movq (%rax, %r14, 8), %rdx
    leaq chk_var_lens(%rip), %rax
    movq (%rax, %r14, 8), %rcx
    movq %r12, %rdi
    movq %r13, %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_chv_yes
    incq %r14
    jmp .L_chv_loop
.L_chv_yes:
    movq $1, %rax
    popq %r14
    popq %r13
    popq %r12
    ret
.L_chv_no:
    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    ret

chk_has_fn:
    pushq %r12
    pushq %r13
    pushq %r14
    movq %rdi, %r12
    movq %rsi, %r13
    xorq %r14, %r14
.L_chf_loop:
    cmpq chk_fn_cnt(%rip), %r14
    jge .L_chv_no
    leaq chk_fn_ptrs(%rip), %rax
    movq (%rax, %r14, 8), %rdx
    leaq chk_fn_lens(%rip), %rax
    movq (%rax, %r14, 8), %rcx
    movq %r12, %rdi
    movq %r13, %rsi
    call chk_slice_eq
    testq %rax, %rax
    jnz .L_chv_yes
    incq %r14
    jmp .L_chf_loop

chk_slice_eq:
    cmpq %rcx, %rsi
    jne .L_cse_ne
    xorq %r8, %r8
.L_cse_loop:
    cmpq %rsi, %r8
    jge .L_cse_eq
    movb (%rdi, %r8), %al
    cmpb (%rdx, %r8), %al
    jne .L_cse_ne
    incq %r8
    jmp .L_cse_loop
.L_cse_eq:
    movq $1, %rax
    ret
.L_cse_ne:
    xorq %rax, %rax
    ret

checker_validate_bounds:
    cmpq %rsi, %rdi
    jae bounds_violation
    xorq %rax, %rax
    ret

bounds_violation:
    movq $1, %rax
    ret

# Conservative total return check for the structured subset. A loop may run zero times.
.section .text
chk_returns:
    testq %rdi, %rdi
    jz .L_missing_return
    cmpq $AST_RETURN, AST_OFF_TYPE(%rdi)
    je .L_has_return
    cmpq $AST_IF, AST_OFF_TYPE(%rdi)
    jne .L_next_return
    pushq %rdi
    movq AST_OFF_RIGHT_PTR(%rdi), %rdi
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
    call chk_returns
    popq %rdi
    testq %rax, %rax
    jz .L_next_return
    pushq %rdi
    movq AST_OFF_RIGHT_PTR(%rdi), %rdi
    movq AST_OFF_RIGHT_PTR(%rdi), %rdi
    call chk_returns
    popq %rdi
    testq %rax, %rax
    jnz .L_has_return
.L_next_return:
    movq AST_OFF_NEXT_PTR(%rdi), %rdi
    jmp chk_returns
.L_missing_return:
    xorq %rax, %rax
    ret
.L_has_return:
    movq $1, %rax
    ret

# Non-mutating constant evaluator for divisor proofs. %rdx = known, %rax = value.
constant_integer:
    testq %rdi, %rdi
    jz .L_unknown
    cmpq $AST_INT, AST_OFF_TYPE(%rdi)
    je .L_literal
    cmpq $AST_EXPR_BIN, AST_OFF_TYPE(%rdi)
    jne .L_unknown
    pushq %rdi
    movq AST_OFF_CHILD_PTR(%rdi), %rdi
    call constant_integer
    popq %rdi
    testq %rdx, %rdx
    jz .L_unknown
    pushq AST_OFF_VAL(%rdi)
    pushq %rax
    movq AST_OFF_RIGHT_PTR(%rdi), %rdi
    call constant_integer
    popq %rcx
    popq %r8
    testq %rdx, %rdx
    jz .L_unknown
    cmpq $TOK_PLUS, %r8
    je .L_add_const
    cmpq $TOK_MINUS, %r8
    je .L_sub_const
    cmpq $TOK_ASTERISK, %r8
    jne .L_unknown
    imulq %rcx, %rax
    ret
.L_add_const:
    addq %rcx, %rax
    ret
.L_sub_const:
    subq %rax, %rcx
    movq %rcx, %rax
    ret
.L_literal:
    movq AST_OFF_VAL(%rdi), %rax
    movq $1, %rdx
    ret
.L_unknown:
    xorq %rdx, %rdx
    ret
