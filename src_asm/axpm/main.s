.include "src_asm/include/axiom_defs.inc"

.section .data
axpm_banner:
    .ascii "================================================================================\n"
    .ascii "  📦 AXPM: Axiom Package & Dependency Manager (v1.0.0 — Pure x86_64 ASM)\n"
    .ascii "  ⚡ Direct Kernel Syscalls | Native build | Optional project tools\n"
    .ascii "================================================================================\n"
axpm_banner_len = . - axpm_banner

axpm_usage:
    .ascii " Команды:\n"
    .ascii "   axpm init [project_name]   - Создать новый проект с манифестом axiom.pkg\n"
    .ascii "   axpm build                 - Собрать проект чистым ASM компилятором\n"
    .ascii "   axpm run                   - Собрать и мгновенно запустить бинарник\n"
    .ascii "   axpm test                  - Запустить tests/main.axl\n"
    .ascii "   axpm lock | tree | check   - Local dependency graph (Python 3.11+)\n"
    .ascii "   axpm build|run|test --locked   - Verify axiom.lock before building\n"
    .ascii "   axpm test --all             - Discover tests/**/*.axl\n"
    .ascii "   axpm audit [--locked] [--policy FILE] - Static MIR effects in JSON\n"
    .ascii "   axpm prove [--locked] [--contracts FILE] [--policy FILE] - Symbolic integer MIR checks\n"
    .ascii "   axpm diff --baseline DIR [--locked] [--contracts FILE] - Compare bounded results and effects\n"
    .ascii "   axpm contracts [--locked] [--contracts FILE] - Bounded MIR contract checks\n"
    .ascii "   axpm verify [--locked] [--policy FILE] [--contracts FILE] [--json] - Compare executions\n"
axpm_usage_len = . - axpm_usage

python_bin: .asciz "/usr/bin/python3"
isolated: .asciz "-I"
project_name: .asciz "project.py"
cmd_lock: .asciz "lock"
cmd_check: .asciz "check"
cmd_prove: .asciz "prove"
cmd_diff: .asciz "diff"
cmd_contracts: .asciz "contracts"
cmd_audit: .asciz "audit"
cmd_verify: .asciz "verify"
cmd_tree: .asciz "tree"
str_cmd_init:  .asciz "init"
str_cmd_build: .asciz "build"
str_cmd_run:   .asciz "run"
str_cmd_test:  .asciz "test"

pkg_manifest_name: .asciz "axiom.pkg"

default_manifest_template:
    .ascii "[package]\n"
    .ascii "name = \""
manifest_prefix_len = . - default_manifest_template
default_name: .ascii "my_axiom_project"
manifest_suffix: .ascii "\"\n"
    .ascii "version = \"1.0.0\"\n"
    .ascii "entry = \"src/main.axl\"\n"
    .ascii "memory_model = \"mca\" # Mandate Capability Arena\n"
    .ascii "\n[dependencies]\n"
    .ascii "# Pure standalone dependencies\n"
suffix_len = . - manifest_suffix

default_src_dir:  .asciz "src"
default_main_axl: .asciz "src/main.axl"
test_entry: .asciz "tests/main.axl"

default_main_code:
    .ascii "require [Memory, IO]\n\n"
    .ascii "intent \"Initialized pure Axiom project\"\n"
    .ascii "cap memory [Scope: Arena, Max: 64KB]\n\n"
    .ascii "fn main() {\n"
    .ascii "    println(\"[✓] Hello from Pure ASM AxiomLang Package!\")\n"
    .ascii "}\n"
default_main_code_len = . - default_main_code

msg_init_ok:
    .ascii " [✓] Проект инициализирован! Создан манифест axiom.pkg и src/main.axl\n"
msg_init_ok_len = . - msg_init_ok

msg_build_start:
    .ascii " [*] AXPM: Запуск компиляции проекта...\n"
msg_build_start_len = . - msg_build_start

msg_test_pass:
    .ascii " [✓] AXPM Test: tests/main.axl завершился с кодом 0.\n"
msg_test_pass_len = . - msg_test_pass

msg_test_fail:
    .ascii " [!] AXPM Test: Проверка завершилась с ошибкой (FAIL).\n"
msg_test_fail_len = . - msg_test_fail

exe_link: .asciz "/proc/self/exe"
compiler_name: .asciz "axlc_asm"
run_flag_str:      .asciz "-run"

compiler_argv_build:
    .quad compiler_bin_path, default_main_axl, 0

compiler_argv_run:
    .quad compiler_bin_path, default_main_axl, run_flag_str, 0

compiler_argv_test:
    .quad compiler_bin_path, test_entry, run_flag_str, 0

.section .bss
cmd_argc:     .quad 0
cmd_argv:     .quad 0
wait_status:  .long 0
compiler_bin_path: .skip 4112
manifest_buf: .skip 4096
entry_path:   .skip 256

.section .text
.global _start

_start:
    movq (%rsp), %r12        # argc
    movq %r12, cmd_argc(%rip)
    leaq 8(%rsp), %r13       # argv
    movq %r13, cmd_argv(%rip)

    # Resolve the compiler next to this executable, independent of caller cwd.
    movq $89, %rax
    leaq exe_link(%rip), %rdi
    leaq compiler_bin_path(%rip), %rsi
    movq $4096, %rdx
    syscall
    cmpq $4096, %rax
    jae init_error
.L_basename:
    decq %rax
    js init_error
    cmpb $47, (%rsi,%rax)
    jne .L_basename
    leaq 1(%rsi,%rax), %rdi
    movq %rdi, %r15
    leaq compiler_name(%rip), %rsi
    movq $9, %rcx
    rep movsb
    # Keep machine-readable project reports free of banner text.
    cmpq $2, %r12
    jl .L_banner
    movq 8(%r13), %rdi
    leaq cmd_prove(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
    leaq cmd_diff(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
    leaq cmd_contracts(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
    leaq cmd_audit(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
    leaq cmd_verify(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
.L_banner:
    # Print Header Banner
    movq $SYS_WRITE, %rax
    movq $STDOUT_FILENO, %rdi
    leaq axpm_banner(%rip), %rsi
    movq $axpm_banner_len, %rdx
    syscall

    cmpq $2, %r12
    jl show_usage_and_exit

    # Check command
    movq 8(%r13), %rdi       # argv[1]

    leaq str_cmd_init(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_init

    cmpq $2, %r12
    jg handle_project
    leaq cmd_check(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
    leaq cmd_lock(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project
    leaq cmd_tree(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_project

    leaq str_cmd_build(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_build

    leaq str_cmd_run(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_run

    leaq str_cmd_test(%rip), %rsi
    call strcmp
    testl %eax, %eax
    jz handle_test

# Keep plain build/run/test freestanding. The sibling project tool receives
# the original arguments after argv[0] and a standard isolated Python runtime.
handle_project:
    movq %r15, %rdi
    leaq project_name(%rip), %rsi
    movq $11, %rcx
    rep movsb
    leaq 8(%r13,%r12,8), %rdx
    leaq compiler_bin_path(%rip), %rax
    movq %rax, (%r13)
    leaq isolated(%rip), %rax
    movq %rax, -8(%r13)
    leaq python_bin(%rip), %rdi
    movq %rdi, -16(%r13)
    leaq -16(%r13), %rsi
    movq $59, %rax
    syscall
    jmp init_error

show_usage_and_exit:
    movq $SYS_WRITE, %rax
    movq $STDOUT_FILENO, %rdi
    leaq axpm_usage(%rip), %rsi
    movq $axpm_usage_len, %rdx
    syscall
    movq $SYS_EXIT, %rax
    movq $1, %rdi
    syscall

# ------------------------------------------------------------------------------
# Subcommand: init
# ------------------------------------------------------------------------------
handle_init:
    leaq default_name(%rip), %r15
    movq $16, %rbx
    cmpq $3, cmd_argc(%rip)
    jl .L_init_open
    movq cmd_argv(%rip), %rax
    movq 16(%rax), %r15
    xorq %rbx, %rbx
.L_name:
    movzbl (%r15,%rbx), %eax
    testb %al, %al
    jz .L_init_open
    cmpq $128, %rbx
    jae init_error
    incq %rbx
    cmpb $45, %al
    je .L_name
    cmpb $95, %al
    je .L_name
    subb $48, %al
    cmpb $9, %al
    jbe .L_name
    addb $48, %al
    orb $32, %al
    subb $97, %al
    cmpb $25, %al
    jbe .L_name
    jmp init_error
.L_init_open:
    testq %rbx, %rbx
    jz init_error
    movq $SYS_OPEN, %rax
    leaq pkg_manifest_name(%rip), %rdi
    movq $(O_WRONLY | O_CREAT | O_EXCL), %rsi
    movq $0644, %rdx
    syscall
    cmpq $0, %rax
    jl init_error
    movq %rax, %r14

    movq $SYS_WRITE, %rax
    movq %r14, %rdi
    leaq default_manifest_template(%rip), %rsi
    movq $manifest_prefix_len, %rdx
    syscall
    cmpq %rdx, %rax
    jne .L_rollback
    movq $SYS_WRITE, %rax
    movq %r15, %rsi
    movq %rbx, %rdx
    syscall
    cmpq %rdx, %rax
    jne .L_rollback
    movq $SYS_WRITE, %rax
    leaq manifest_suffix(%rip), %rsi
    movq $suffix_len, %rdx
    syscall
    cmpq %rdx, %rax
    jne .L_rollback

    movq $SYS_CLOSE, %rax
    movq %r14, %rdi
    syscall

    movq $83, %rax           # sys_mkdir
    leaq default_src_dir(%rip), %rdi
    movq $0755, %rsi
    syscall

    movq $SYS_OPEN, %rax
    leaq default_main_axl(%rip), %rdi
    movq $(O_WRONLY | O_CREAT | O_EXCL), %rsi
    movq $0644, %rdx
    syscall
    cmpq $0, %rax
    jl .L_rollback
    movq %rax, %r14

    movq $SYS_WRITE, %rax
    movq %r14, %rdi
    leaq default_main_code(%rip), %rsi
    movq $default_main_code_len, %rdx
    syscall
    cmpq %rdx, %rax
    je .L_src_ok
    movq $87, %rax
    leaq default_main_axl(%rip), %rdi
    syscall
    jmp .L_rollback
.L_src_ok:

    movq $SYS_CLOSE, %rax
    movq %r14, %rdi
    syscall

    movq $SYS_WRITE, %rax
    movq $STDOUT_FILENO, %rdi
    leaq msg_init_ok(%rip), %rsi
    movq $msg_init_ok_len, %rdx
    syscall

    movq $SYS_EXIT, %rax
    xorq %rdi, %rdi
    syscall

.L_rollback:
    movq $87, %rax
    leaq pkg_manifest_name(%rip), %rdi
    syscall
init_error:
    movq $SYS_EXIT, %rax
    movq $2, %rdi
    syscall

# ------------------------------------------------------------------------------
# Subcommand: build
# ------------------------------------------------------------------------------
handle_build:
    call resolve_manifest_entry
    movq $SYS_WRITE, %rax
    movq $STDOUT_FILENO, %rdi
    leaq msg_build_start(%rip), %rsi
    movq $msg_build_start_len, %rdx
    syscall

    movq $57, %rax            # sys_fork
    syscall
    testq %rax, %rax
    jnz wait_child_and_exit

    movq $59, %rax            # sys_execve
    leaq compiler_bin_path(%rip), %rdi
    leaq compiler_argv_build(%rip), %rsi
    xorq %rdx, %rdx
    syscall
    movq $SYS_EXIT, %rax
    movq $127, %rdi
    syscall

# ------------------------------------------------------------------------------
# Subcommand: run
# ------------------------------------------------------------------------------
handle_run:
    call resolve_manifest_entry
    movq $57, %rax            # sys_fork
    syscall
    testq %rax, %rax
    jnz wait_child_and_exit

    movq $59, %rax            # sys_execve
    leaq compiler_bin_path(%rip), %rdi
    leaq compiler_argv_run(%rip), %rsi
    xorq %rdx, %rdx
    syscall
    movq $SYS_EXIT, %rax
    movq $127, %rdi
    syscall

wait_child_and_exit:
    movq %rax, %rdi
    call wait_child_status
    movq %rax, %rdi
    movq $SYS_EXIT, %rax
    syscall

wait_child_status:
    # %rdi = pid -> returns exit code in %rax
    movl $0, wait_status(%rip)
    leaq wait_status(%rip), %rsi
    xorq %rdx, %rdx
    xorq %r10, %r10
    movq $61, %rax            # sys_wait4
    syscall
    movl wait_status(%rip), %eax
    movl %eax, %ecx
    andl $0x7f, %ecx
    jnz .L_wcs_sig
    shrl $8, %eax
    andl $0xff, %eax
    ret
.L_wcs_sig:
    movq $128, %rax
    addq %rcx, %rax
    ret

# ------------------------------------------------------------------------------
# Explicit project test entry only. Never execute the application as a test.
handle_test:
    leaq compiler_argv_test(%rip), %r12

.L_exec_test:
    movq $57, %rax            # sys_fork
    syscall
    testq %rax, %rax
    jnz .L_test_wait

    movq $59, %rax            # sys_execve
    leaq compiler_bin_path(%rip), %rdi
    movq %r12, %rsi
    xorq %rdx, %rdx
    syscall
    movq $SYS_EXIT, %rax
    movq $127, %rdi
    syscall

.L_test_wait:
    movq %rax, %rdi
    call wait_child_status
    testq %rax, %rax
    jnz .L_test_failed

    movq $SYS_WRITE, %rax
    movq $STDOUT_FILENO, %rdi
    leaq msg_test_pass(%rip), %rsi
    movq $msg_test_pass_len, %rdx
    syscall
    movq $SYS_EXIT, %rax
    xorq %rdi, %rdi
    syscall

.L_test_failed:
    movq $SYS_WRITE, %rax
    movq $STDERR_FILENO, %rdi
    leaq msg_test_fail(%rip), %rsi
    movq $msg_test_fail_len, %rdx
    syscall
    movq $SYS_EXIT, %rax
    movq $1, %rdi
    syscall

# ------------------------------------------------------------------------------
# strcmp(str1: %rdi, str2: %rsi) -> %eax (0 if equal)
# ------------------------------------------------------------------------------
strcmp:
    xorq %rcx, %rcx
strcmp_loop:
    movb (%rdi, %rcx), %al
    movb (%rsi, %rcx), %dl
    cmpb %al, %dl
    jne strcmp_diff
    testb %al, %al
    jz strcmp_equal
    incq %rcx
    jmp strcmp_loop
strcmp_equal:
    xorl %eax, %eax
    ret
strcmp_diff:
    movl $1, %eax
    ret

# ------------------------------------------------------------------------------
# resolve_manifest_entry(): reads axiom.pkg and extracts entry = "..."
# ------------------------------------------------------------------------------
.section .rodata
pat_entry_key: .ascii "entry"
.section .text
resolve_manifest_entry:
    movq $SYS_OPEN, %rax
    leaq pkg_manifest_name(%rip), %rdi
    movq $O_RDONLY, %rsi
    xorq %rdx, %rdx
    syscall
    testq %rax, %rax
    js .L_rme_done
    movq %rax, %r12

    movq $SYS_READ, %rax
    movq %r12, %rdi
    leaq manifest_buf(%rip), %rsi
    movq $4095, %rdx
    syscall
    movq %rax, %r13          # bytes read
    movq $SYS_CLOSE, %rax
    movq %r12, %rdi
    syscall
    cmpq $8, %r13
    jl .L_rme_done

    leaq manifest_buf(%rip), %rbx
    xorq %rcx, %rcx
.L_rme_scan:
    cmpq %r13, %rcx
    jge .L_rme_done
    cmpb $'e', (%rbx, %rcx)
    jne .L_rme_next
    # Check "entry"
    cmpb $'n', 1(%rbx, %rcx)
    jne .L_rme_next
    cmpb $'t', 2(%rbx, %rcx)
    jne .L_rme_next
    cmpb $'r', 3(%rbx, %rcx)
    jne .L_rme_next
    cmpb $'y', 4(%rbx, %rcx)
    jne .L_rme_next
    addq $5, %rcx
    # Find opening '"'
.L_rme_q1:
    cmpq %r13, %rcx
    jge .L_rme_done
    cmpb $'"', (%rbx, %rcx)
    je .L_rme_copy
    incq %rcx
    jmp .L_rme_q1
.L_rme_copy:
    incq %rcx
    leaq entry_path(%rip), %rdi
    xorq %rdx, %rdx
.L_rme_cp_lp:
    cmpq %r13, %rcx
    jge .L_rme_done
    cmpq $255, %rdx
    jge .L_rme_done
    movb (%rbx, %rcx), %al
    cmpb $'"', %al
    je .L_rme_fin
    movb %al, (%rdi, %rdx)
    incq %rcx
    incq %rdx
    jmp .L_rme_cp_lp
.L_rme_fin:
    movb $0, (%rdi, %rdx)
    leaq compiler_argv_build(%rip), %rax
    movq %rdi, 8(%rax)
    leaq compiler_argv_run(%rip), %rax
    movq %rdi, 8(%rax)
    ret
.L_rme_next:
    incq %rcx
    jmp .L_rme_scan
.L_rme_done:
    ret
