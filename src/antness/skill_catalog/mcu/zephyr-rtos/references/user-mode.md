# User mode (userspace) in Zephyr

## Contents
- [What user mode buys you](#what-user-mode-buys-you)
- [Prerequisites](#prerequisites)
- [Enabling it](#enabling-it)
- [Memory partitions and domains](#memory-partitions-and-domains)
- [Structuring an application into isolated components](#structuring-an-application-into-isolated-components)
- [Kernel objects and permissions](#kernel-objects-and-permissions)
- [The syscall boundary](#the-syscall-boundary)
- [Debugging user-mode faults](#debugging-user-mode-faults)
- [Design guidance](#design-guidance)
- [Pitfalls](#pitfalls)

## What user mode buys you

By default every Zephyr thread runs privileged: it can read and write any memory, touch any
peripheral register, and call any kernel function directly. One bad pointer anywhere corrupts
anything.

User mode uses the MPU/MMU/PMP to run selected threads **unprivileged**, with access limited to
memory they were explicitly granted and to kernel objects they were explicitly given permission
to use. The payoff:

- A bug in a component faults *at the point of the bad access* instead of corrupting a neighbour
  and crashing somewhere unrelated hours later.
- Less trusted code (third-party libraries, scripting, customer plugins) can be contained.
- Component boundaries become enforced rather than conventional, which is what safety and
  security arguments require.

It is a containment and debuggability mechanism, not magic: a user thread can still spin forever,
exhaust a shared queue, or feed garbage through a channel it legitimately has.

## Prerequisites

The target must have memory protection hardware: an MPU on ARM Cortex-M, a PMP on RISC-V, or an
MMU. Many small Cortex-M0/M0+ parts have none and cannot support user mode.

Check the board's documentation, or look for `CONFIG_ARCH_HAS_USERSPACE` being selected by the
SoC/arch Kconfig for your target. If it is not, `CONFIG_USERSPACE=y` will simply not be settable.

Costs to budget for up front: RAM (stacks must be MPU-aligned and get a guard region, and
partitions are rounded to MPU-region granularity — on ARMv7-M that can mean power-of-two sizes
and significant padding), flash (syscall marshalling and verification stubs), and a per-syscall
runtime overhead. Enable it because you need the isolation, not reflexively.

## Enabling it

```
CONFIG_USERSPACE=y
```

```c
#include <zephyr/kernel.h>

K_THREAD_STACK_DEFINE(u_stack, 1024);
static struct k_thread u_thread;

static void u_fn(void *a, void *b, void *c)
{
        printk("user ctx: %d\n", k_is_user_context());   /* 1 */
        while (1) { k_sleep(K_SECONDS(1)); }
}

int main(void)
{
        printk("main ctx: %d\n", k_is_user_context());   /* 0 — main is always supervisor */

        k_thread_create(&u_thread, u_stack, K_THREAD_STACK_SIZEOF(u_stack),
                        u_fn, NULL, NULL, NULL,
                        5, K_USER, K_NO_WAIT);
        return 0;
}
```

Or statically: `K_THREAD_DEFINE(tid, 1024, fn, NULL, NULL, NULL, 5, K_USER, 0);`

The main thread and every `SYS_INIT`/driver init function always run in supervisor context —
that is where you do the privileged setup (creating domains, granting object access) before
handing control to user threads.

Thread options:

- `K_USER` — start the thread unprivileged.
- `K_USER | K_INHERIT_PERMS` — also inherit the creator's kernel-object permissions as they exist
  *at creation time*. Convenient; also a blunt instrument, since it grants everything the parent
  had. Prefer explicit grants when the component boundary matters.
- A supervisor thread can drop to user mode itself with `k_thread_user_mode_enter()`. The
  transition is one-way.

Important: enabling `CONFIG_USERSPACE` alone changes almost nothing semantically. Threads without
`K_USER` still run privileged, globals are still shared, and objects are still reachable. You pay
the overhead and get no isolation. The three pieces — `K_USER` threads, partitioned data, granted
objects — are all required.

## Memory partitions and domains

Two concepts:

- A **partition** (`struct k_mem_partition`) is a contiguous, MPU-protectable RAM region with
  access permissions.
- A **domain** (`struct k_mem_domain`) is a set of partitions. A thread belongs to exactly one
  domain and can access only that domain's partitions, plus its own stack and read-only program
  data.

The "automatic partition" mechanism lets the linker place variables for you:

```c
#include <zephyr/app_memory/app_memdomain.h>
#include <zephyr/sys/libc-hooks.h>

K_APPMEM_PARTITION_DEFINE(part_a);
K_APPMEM_PARTITION_DEFINE(part_b);
K_APPMEM_PARTITION_DEFINE(part_shared);

K_APP_DMEM(part_a)      int a_var = 11;   /* initialized data  (.data) */
K_APP_BMEM(part_b)      int b_var;        /* zero-initialized  (.bss)  */
K_APP_DMEM(part_shared) int s_var = 99;
```

Build the domain and attach threads — from supervisor context:

```c
static struct k_mem_domain domain_a;

static struct k_mem_partition *domain_a_parts[] = {
#ifdef CONFIG_CPU_CORTEX_M
        &z_libc_partition,      /* required for printf/malloc-backed libc on Cortex-M */
#endif
        &part_a,
        &part_shared,
};

int main(void)
{
        k_mem_domain_init(&domain_a, ARRAY_SIZE(domain_a_parts), domain_a_parts);
        k_mem_domain_add_thread(&domain_a, a_tid);
        return 0;
}
```

A thread in `domain_a` reads `a_var` and `s_var` normally; touching `b_var` raises a memory
protection fault:

```
***** MPU FAULT *****
  Data Access Violation
```

That fault is the feature working. Write a deliberate out-of-domain access once during bring-up
and confirm you get it — otherwise you have no evidence the isolation is actually in effect.

Other APIs: `k_mem_domain_add_partition()` / `k_mem_domain_remove_partition()` to adjust a domain
at runtime, and manual `K_MEM_PARTITION_DEFINE(name, start, size, attr)` when you need to protect
a specific region (external RAM, a DMA buffer, device memory) with explicit permissions. Manual
partitions are the exception; automatic placement is easier to maintain and scales with the code.

Permission attributes are architecture-specific macros
(`K_MEM_PARTITION_P_RW_U_RW`, `K_MEM_PARTITION_P_RW_U_RO`, `K_MEM_PARTITION_P_RO_U_RO`, …) —
check the ones your arch defines.

MPU hardware constrains partition count, size and alignment (classic ARMv7-M MPUs want
power-of-two, naturally aligned regions and support only 8 or 16 regions). Expect to spend some
RAM on padding, and expect a build error if you define more partitions than the hardware can map
into one domain.

## Structuring an application into isolated components

The pattern that scales: make each logical component a **Zephyr module** with its own partition.

```
my_app/
├── CMakeLists.txt
├── prj.conf                 # CONFIG_USERSPACE=y
├── src/main.c               # partitions, domains, thread→domain assignment
└── components/
    ├── app_a/
    │   ├── zephyr/module.yml
    │   ├── CMakeLists.txt
    │   └── app_a.c
    ├── app_b/   (same shape)
    └── shared/  (same shape)
```

`components/app_a/CMakeLists.txt`:

```cmake
zephyr_library()
zephyr_library_sources(app_a.c)
zephyr_library_app_memory(part_a)   # ALL globals in this library land in part_a
```

Top-level `CMakeLists.txt`, before `find_package`:

```cmake
set(EXTRA_ZEPHYR_MODULES
    "${CMAKE_CURRENT_SOURCE_DIR}/components/shared"
    "${CMAKE_CURRENT_SOURCE_DIR}/components/app_a"
    "${CMAKE_CURRENT_SOURCE_DIR}/components/app_b")
```

`src/main.c` declares the partitions (`K_APPMEM_PARTITION_DEFINE`), builds one domain per
component — each containing its own partition plus `part_shared` (plus `&z_libc_partition` on
Cortex-M) — and assigns the component's user threads with `k_mem_domain_add_thread()`.

Result: `app_a` sees its own data and the shared data; `app_b`'s private data is unreachable to
it, enforced by hardware. `zephyr_library_app_memory()` means component authors do not have to
annotate every variable — placement is a build-system property of the component.

Because each component is already a self-contained module, moving one into its own git
repository needs **no code change**: drop it from `EXTRA_ZEPHYR_MODULES`, add it as a project in
`west.yml`, and `west update`. The `zephyr/module.yml` makes the build pick up its
`CMakeLists.txt` and `Kconfig` automatically, and the memory isolation is unchanged.

## Kernel objects and permissions

Under `CONFIG_USERSPACE`, kernel objects — semaphores, mutexes, message queues, FIFOs, timers,
threads, **and devices** — are tracked by the kernel and are not usable by a user thread until
access is granted.

```c
K_SEM_DEFINE(g_sem, 0, 1);

/* from a supervisor thread */
k_object_access_grant(&g_sem, a_tid);     /* grant to one thread      */
k_object_access_all_grant(&g_sem);        /* grant to everyone — rare */
k_object_access_revoke(&g_sem, a_tid);    /* take it back             */
k_thread_access_grant(a_tid, &g_sem, &my_msgq, uart_dev);  /* several at once */
```

A granted thread uses the object normally. An ungranted thread attempting
`k_sem_take(&g_sem, …)` takes a fatal permission fault — it does not get an error code back,
because the whole point is that the thread is misbehaving.

Rules and gotchas:

- Grants must happen **before** the user thread touches the object. A 'grant after start' race
  shows up as an intermittent fault under load.
- Devices are kernel objects too: a user thread needs
  `k_object_access_grant(DEVICE_DT_GET(node), tid)` before calling `gpio_pin_toggle_dt()`.
- Objects must be **statically defined** (`K_SEM_DEFINE`, a global `struct k_sem`) or allocated
  as kernel objects with `k_object_alloc()`. A `struct k_sem` on a user thread's stack is not
  tracked and cannot be granted.
- `K_INHERIT_PERMS` at creation copies the parent's current grants.
- The full set of object types is generated into
  `build/zephyr/include/zephyr/kobj-types-enum.h` — useful when you are not sure whether
  something is tracked.
- Access can be revoked at runtime, which supports "grant during initialization, revoke
  afterwards" policies.

## The syscall boundary

A user thread cannot execute privileged code directly. Every kernel API call it makes crosses a
boundary with three layers:

```
user thread  →  z_mrsh_<call>()   marshal arguments across the boundary
             →  z_vrfy_<call>()   VALIDATE: argument sanity + object permission check
             →  z_impl_<call>()   the real kernel implementation
```

`z_vrfy_*` is where bad pointers, out-of-range arguments and missing permissions are caught —
**before** any kernel state is touched. That layering is practically useful when debugging: if
the failure is a permission or pointer problem, it faults in `z_vrfy_*`; if the arguments are
valid but the behaviour is wrong, the bug is in `z_impl_*` (or in your understanding of the API).

For supervisor threads the compiler calls `z_impl_*` directly, so there is no overhead — the
same source code is simply cheaper when privileged.

Writing your own syscall (needed when a user thread must call into a privileged service of
yours): annotate the prototype with `__syscall` in a header under `include/`, implement
`z_impl_<name>()`, and provide a `z_vrfy_<name>()` that validates every pointer with
`K_SYSCALL_MEMORY_READ`/`K_SYSCALL_MEMORY_WRITE` and every object with
`K_SYSCALL_OBJ`. Include the generated `syscalls/<header>.h` at the end of your header.
Verification code is security-critical: a `z_vrfy_` that forgets to check a user-supplied
pointer hands the user thread arbitrary kernel-memory access and defeats the entire mechanism.
Check the exact macro names against your Zephyr version — they were renamed from `Z_SYSCALL_*`
to `K_SYSCALL_*` in the 3.x series.

## Debugging user-mode faults

Typical output:

```
E: ***** MPU FAULT *****
E:   Data Access Violation
E:   MMFAR Address: 0x20001234
E: r0/a1:  0x... r1/a2: 0x...
E: Faulting instruction address (r15/pc): 0x0000a1c4
E: >>> ZEPHYR FATAL ERROR 0: CPU exception on CPU 0
E: Current thread: 0x20000abc (app_a)
```

Workflow:

1. Translate the PC to a source line:
   `arm-zephyr-eabi-addr2line -e build/zephyr/zephyr.elf 0x0000a1c4`
2. The faulting *address* tells you what it tried to touch. Find it in `build/zephyr/zephyr.map`
   to identify the variable and therefore the partition.
3. Ask whether the thread's domain should include that partition. If it should, add it; if it
   should not, the access is the bug.
4. If the fault is on a kernel API rather than a data access, it is a missing
   `k_object_access_grant()`.
5. `printf`/`malloc` faulting from a user thread on Cortex-M almost always means
   `&z_libc_partition` is missing from the domain.
6. `CONFIG_EXCEPTION_DEBUG=y` and `CONFIG_EXTRA_EXCEPTION_INFO=y` add register and stack detail.

A stack-overflow fault in a user thread looks similar but points into the stack guard region;
user-mode stacks need more room than the same code privileged, because syscall marshalling adds
frames.

## Design guidance

- **Partition along trust and failure boundaries**, not along source-file boundaries. Isolating
  two equally trusted modules that already share everything buys little.
- Keep the **shared partition small and deliberate**. Everything in it is, by construction,
  unprotected between the components that can see it — treat its contents as an API.
- Prefer **message passing over shared memory** across a domain boundary: a `k_msgq` granted to
  both sides copies the data, so neither side can corrupt the other's buffers, and the boundary
  is explicit in the code.
- Keep the supervisor surface minimal. Every custom syscall is new attack/bug surface that must
  validate its inputs.
- Add user mode **early** if you intend to use it. Retrofitting it onto a codebase full of
  cross-module globals is a large, unpleasant refactor.
- Prove the isolation with a deliberate negative test, and keep that test.

## Pitfalls

- **`CONFIG_USERSPACE=y` and nothing else.** Overhead without isolation.
- **Missing `&z_libc_partition`** on Cortex-M — `printf`/`malloc` fault immediately.
- **Kernel objects on the stack or dynamically created outside `k_object_alloc()`.** Not
  tracked, not grantable.
- **Granting access after the user thread has started.** Intermittent faults.
- **Forgetting that devices are kernel objects**, so a user thread cannot toggle a GPIO without
  a grant on the GPIO controller device.
- **Over-using `K_INHERIT_PERMS`**, which quietly re-shares everything and erases the boundary
  you were building.
- **Under-sized user stacks.** Syscall frames plus MPU alignment make them larger than the
  equivalent supervisor stack.
- **Too many partitions for the MPU.** Hardware limits region count per domain; the build fails
  or the domain cannot be configured.
- **Assuming user mode is a security boundary against a determined attacker.** It constrains
  memory and object access; it does not sandbox CPU time, nor protect against a component that
  legitimately holds a dangerous object.
