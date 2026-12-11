Where FreeRTOS objects live, which heap scheme to pick, and how to detect stack and heap exhaustion.

## Contents

- [Three places memory comes from](#three-places-memory-comes-from)
- [Static vs dynamic creation](#static-vs-dynamic-creation)
- [Heap schemes](#heap-schemes)
- [C library interaction](#c-library-interaction)
- [Detecting problems](#detecting-problems)
- [Sizing workflow](#sizing-workflow)
- [Pitfalls](#pitfalls)

## Three places memory comes from

| Place | Holds | Notes |
|---|---|---|
| Static (`.data`/`.bss`) | Globals, `static` objects, buffers you supply | Fixed at link time, no failure at run time |
| Stack | Locals and call frames of a task or of ISRs | Each task has its own; ISRs share the main stack |
| Heap | Objects created with the dynamic APIs | FreeRTOS heap is separate from the C library heap |

The FreeRTOS heap is the array of `configTOTAL_HEAP_SIZE` bytes (or regions in heap_5) managed by
`pvPortMalloc`/`vPortFree`. The C library `malloc` uses a different heap, set by the linker script.
Mixing the two without a plan is a common source of corruption.

On Cortex-M the main stack (MSP) is used by ISRs and before the scheduler starts, and tasks use the process
stack (PSP). The linker script reserves the main stack with a symbol such as `_Min_Stack_Size`.

## Static vs dynamic creation

Every kernel object has a `...CreateStatic` form (needs `configSUPPORT_STATIC_ALLOCATION`):

- Tasks, queues, mutexes, semaphores, stream buffers, message buffers, event groups and software timers.

Static creation avoids fragmentation and removes a whole class of start-up failures. Dynamic creation is
simpler. A reasonable rule: dynamic for objects created once at start-up on a generous heap, static when
the product must never see an allocation failure or when objects are created and deleted repeatedly.

## Heap schemes

| Scheme | Frees? | Coalesces? | Use when |
|---|---|---|---|
| heap_1 | No | n/a | Everything is created at start-up and never deleted; most deterministic |
| heap_2 | Yes | No | Legacy; fragments with mixed sizes. Prefer heap_4 |
| heap_3 | Yes | Depends on libc | Wraps `malloc`/`free`; need a thread-safe libc and linker heap |
| heap_4 | Yes | Yes | General default; the book uses it |
| heap_5 | Yes | Yes | Like heap_4 across several non-contiguous memory regions |

Exactly one scheme is compiled into the build. Check which file your project links; the config macro does
not select it.

## C library interaction

- newlib and newlib-nano keep per-thread state (`errno`, `strtok`, buffered I/O). With newlib, enable
  `configUSE_NEWLIB_REENTRANT` so each task gets its own copy. Verify the exact mechanism for your toolchain
  and FreeRTOS version; newer releases changed how this is handled.
- `printf` family functions are large and may allocate. Avoid `sprintf`/`printf` in tasks with small stacks
  and in anything time-critical. A formatting call that is safe in one context may not be re-entrant in
  another.
- `malloc` from a task and from the kernel use different heaps. Do not free one with the other's `free`.

## Detecting problems

| Mechanism | Config | What it does |
|---|---|---|
| Stack overflow check | `configCHECK_FOR_STACK_OVERFLOW` 1 or 2 | 1 checks the stack pointer at switch; 2 also checks a fill pattern at the stack end (more reliable) |
| Overflow hook | `vApplicationStackOverflowHook` | Called on detection. The book shows a no-argument form; current versions pass `(TaskHandle_t, char *)`. Verify against your version |
| Malloc failed hook | `configUSE_MALLOC_FAILED_HOOK`, `vApplicationMallocFailedHook` | Called when `pvPortMalloc` returns NULL |
| Free heap now | `xPortGetFreeHeapSize()` | Current free bytes |
| Low-water mark | `xPortGetMinimumEverFreeHeapSize()` | Smallest free amount ever seen |
| Heap statistics | `vPortGetHeapStats()` | Fragmentation detail, heap_4/heap_5 only |
| Stack headroom | `uxTaskGetStackHighWaterMark()` | Minimum free stack words seen for a task |

The overflow check runs only at a context switch, so an overflow can corrupt memory before it is noticed.
Treat a corrupted kernel variable or a strange assert as a stack overflow suspect first.

## Sizing workflow

1. Start with a generous stack per task and a generous heap.
2. Run the real workload, including worst-case paths and error paths.
3. Read each task's high-water mark and the minimum-ever free heap.
4. Trim to the measured maximum plus a margin (the book does not give a fixed margin; choose one and keep
   it in a documented config).
5. Re-measure after every feature that adds call depth, logging, or floating-point printing.

## Pitfalls

- Passing a byte count as the stack depth.
- Relying on heap_1 and then deleting tasks or objects in a loop.
- Using heap_2 with variable-size allocations.
- Forgetting that interrupt handlers do not run on a task stack, so task stack size does not include ISR use
  on Cortex-M, but the main stack must still be large enough for nested interrupts.
- Calling `printf` with floats from a 128-word stack.
- Disabling the overflow check to save a few cycles.
- Treating a successful `xTaskCreate` as proof that enough heap remains for objects created later.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 14 (memory management).
