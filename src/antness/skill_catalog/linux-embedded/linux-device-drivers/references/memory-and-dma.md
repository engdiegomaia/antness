Kernel memory allocation, MMIO register access, and DMA (coherent, streaming, dmaengine) for embedded SoC drivers.

## Contents
- [Address spaces and terminology](#address-spaces-and-terminology)
- [Lowmem / highmem, and why 64-bit makes it go away](#lowmem--highmem-and-why-64-bit-makes-it-go-away)
- [Allocator landscape](#allocator-landscape)
- [Page allocator](#page-allocator)
- [Slab/SLUB and private caches](#slabslub-and-private-caches)
- [kmalloc family](#kmalloc-family)
- [kmalloc vs vmalloc decision table](#kmalloc-vs-vmalloc-decision-table)
- [GFP flags](#gfp-flags)
- [devm_ / devres lifetime model](#devm--devres-lifetime-model)
- [I/O memory: request, ioremap, accessors](#io-memory-request-ioremap-accessors)
- [Accessors, barriers and relaxed variants](#accessors-barriers-and-relaxed-variants)
- [mmap of device memory to user space](#mmap-of-device-memory-to-user-space)
- [DMA: the cache coherency problem](#dma-the-cache-coherency-problem)
- [Addresses: virtual, physical, bus/DMA](#addresses-virtual-physical-busdma)
- [DMA masks](#dma-masks)
- [Coherent vs streaming mappings](#coherent-vs-streaming-mappings)
- [Streaming mappings and ownership rules](#streaming-mappings-and-ownership-rules)
- [What is not DMA-safe](#what-is-not-dma-safe)
- [DMAENGINE: provider vs consumer](#dmaengine-provider-vs-consumer)
- [DMAENGINE consumer sequence](#dmaengine-consumer-sequence)
- [Cyclic DMA](#cyclic-dma)
- [Teardown and residue](#teardown-and-residue)
- [Pitfalls](#pitfalls)

## Address spaces and terminology

| Term | Meaning | Convert |
|---|---|---|
| Physical address | Real RAM/bus-decoder location | `__pa(x)` / `virt_to_phys(x)` |
| Logical (linear) address | Kernel virtual address from the permanent linear map (above `PAGE_OFFSET`); fixed offset from physical | `__va(p)`, `page_address(pg)` |
| Kernel virtual address | Any kernel-space address; need not be linear (`vmalloc`, `ioremap` results) | no cheap conversion |
| Bus / DMA address | What the device issues on the bus; equals physical only when no IOMMU/offset | from the DMA API only |

Every logical address is a virtual address; the reverse is false. Never apply `virt_to_phys()`
to a `vmalloc()` or `ioremap()` pointer — the result is garbage. Use `vmalloc_to_pfn()` for
vmalloc pages; for MMIO you already know the physical address from DT/`struct resource`.

`PAGE_SIZE`/`PAGE_SHIFT` are fixed by the MMU, not choosable at runtime. ARM64 builds pick
4K/16K/64K granule at config time (`PAGE_SHIFT` 12/14/16). Do not hardcode 4096.

## Lowmem / highmem, and why 64-bit makes it go away

On 32-bit, the kernel permanently maps only the bottom slice of RAM (classically ~896 MiB on
x86; the split is config-dependent via `CONFIG_PAGE_OFFSET` / `VMSPLIT_*`). That slice is
*lowmem* and has logical addresses. RAM above it is *highmem*: no permanent mapping, reachable
only through a transient window (`kmap`/`kunmap`, or `kmap_local_page()` in current kernels —
`kmap_atomic()` is deprecated in favour of `kmap_local_page()`; verify against your kernel).

On 64-bit the address space is large enough to map all RAM linearly, so highmem does not exist
(`CONFIG_HIGHMEM` is a 32-bit-only concept, and the kernel has been actively removing highmem
support). On arm64/x86_64 embedded targets you can treat every page as directly addressable.
Practical consequence: highmem-era advice ("never `kmalloc` more than a few hundred KB",
`kmap` dances) is mostly irrelevant on Verdin/Apalis-class 64-bit SoCs, but still bites on
32-bit i.MX6/AM335x with >1 GB RAM.

Zones: `ZONE_DMA` (very low addresses, historically ISA's 16 MiB; on arm64 it is sized from the
narrowest DMA mask in the system), `ZONE_DMA32` (<4 GiB), `ZONE_NORMAL`, `ZONE_HIGHMEM` (32-bit).

## Allocator landscape

Page allocator (buddy) → slab/SLUB → `kmalloc`. `vmalloc` sits beside them, building its own
page tables over scattered frames.

## Page allocator

```c
struct page *pg = alloc_pages(GFP_KERNEL, order);   /* 2^order pages, physically contiguous */
unsigned long va = __get_free_pages(GFP_KERNEL, order);  /* same, returns logical address */
__free_pages(pg, order);
free_pages(va, order);
```

- `alloc_page()`/`__get_free_page()` are the order-0 wrappers; `get_zeroed_page()` zeroes.
- Order is capped by `MAX_ORDER` (renamed/re-based in 6.8: it used to be "one past the max",
  now it *is* the max order — check your tree before computing limits). Classic default gives
  ~4 MiB max on a 4K-page system. `kmalloc()` inherits the same ceiling.
- `__get_free_pages()` masks out highmem requests, because the returned address must be
  linearly mapped. Need highmem? `alloc_pages()` + `kmap_local_page()`.
- Fragmentation makes high-order allocations fail under load even when total free memory is
  ample. Anything above order 2-3 at runtime should have a fallback path.

## Slab/SLUB and private caches

SLUB is the default allocator (SLAB and SLOB have been removed from modern kernels). For many
same-sized objects with a hot alloc/free path, a private cache beats `kmalloc`:

```c
my_cache = kmem_cache_create("mydrv_req", sizeof(struct my_req),
                             __alignof__(struct my_req), SLAB_HWCACHE_ALIGN, NULL);
obj = kmem_cache_zalloc(my_cache, GFP_KERNEL);
kmem_cache_free(my_cache, obj);
kmem_cache_destroy(my_cache);          /* all objects must be freed first */
```

`SLAB_HWCACHE_ALIGN` matters for DMA descriptor objects: it keeps distinct objects off the same
cache line. `kmem_cache_destroy()` on a cache with live objects leaks and warns.

## kmalloc family

| Call | Use |
|---|---|
| `kmalloc(size, gfp)` | physically contiguous, contents undefined |
| `kzalloc(size, gfp)` | zeroed; prefer it whenever the buffer is exposed anywhere |
| `kmalloc_array(n, size, gfp)` | n*size with overflow check |
| `kcalloc(n, size, gfp)` | zeroed array, overflow-checked |
| `krealloc(p, newsize, gfp)` | grow/shrink |
| `kvmalloc(size, gfp)` / `kvfree()` | try contiguous, fall back to vmalloc |
| `ksize(p)` | actual usable size (slab rounds up) |

Never write `kmalloc(n * sizeof(*p), ...)` — a user-influenced `n` overflows silently and you
get a short buffer with a long length. `kmalloc_array`/`kcalloc` return NULL on overflow.
`kfree()` frees all of the above except `kvmalloc` (use `kvfree`) and vmalloc (`vfree`).

`kmalloc` returns memory that is *physically contiguous but not page-aligned*. Page alignment
matters for `remap_pfn_range()`; use the page allocator or `alloc_pages_exact()` there.

## kmalloc vs vmalloc decision table

| | `kmalloc` | `vmalloc` |
|---|---|---|
| Physically contiguous | yes | no |
| Virtually contiguous | yes | yes |
| Practical max size | ~`MAX_ORDER` pages (few MiB) | large (bounded by `VMALLOC_START..END`) |
| Cost | cheap, no page-table work | builds page tables, TLB pressure, slower |
| Usable in atomic context | yes with `GFP_ATOMIC` | no — always may sleep |
| Suitable for DMA | yes (subject to mask/zone) | **no**, not directly |
| Mapping to user space | `remap_pfn_range()` in one call | must loop page-by-page with `vmalloc_to_pfn()` |

`vmalloc()` is right for large software-only buffers (firmware images, big ring buffers read by
the CPU only). It is wrong for a DMA buffer: the frames are scattered, so there is no single bus
address. (A scatterlist built from the vmalloc pages plus `dma_map_sg()` can work on hardware
with real S/G or an IOMMU, but do not reach for it as a default.) `kvmalloc()` is the pragmatic
middle: contiguous if it can be had cheaply, vmalloc otherwise — so kvmalloc'd memory is also
not DMA-safe.

`/proc/vmallocinfo` lists all vmalloc/ioremap mappings; useful when you suspect a leak.

## GFP flags

| Flag | Can sleep | Notes |
|---|---|---|
| `GFP_KERNEL` | yes | default for process context (probe, ioctl, worker) |
| `GFP_ATOMIC` | no | IRQ handler, spinlock held; may dip into emergency reserves — do not abuse |
| `GFP_NOWAIT` | no | like ATOMIC but *no* reserves; fails readily under pressure |
| `GFP_NOIO` / `GFP_NOFS` | yes | avoid recursion into block/fs layers; use `memalloc_noio_save()` scopes instead where possible |
| `GFP_DMA` | — | forces `ZONE_DMA`. Almost never needed; the DMA mask is the correct mechanism |
| `GFP_DMA32` | — | `ZONE_DMA32`; same caveat |
| `__GFP_ZERO` | — | what `kzalloc` adds |
| `__GFP_NOWARN` | — | for allocations you expect to fail and handle |
| `__GFP_NOFAIL` | yes | retries forever; testing the return value is pointless. Avoid |

Allocating with `GFP_KERNEL` while holding a spinlock, or inside a hardirq, is a classic bug:
the sleep triggers a page fault/scheduling in atomic context. A page fault in interrupt context
escalates to a double fault and usually panics.

Do not sprinkle `GFP_DMA` "to be safe": it shrinks you to a tiny zone that other drivers need,
and on most ARM SoCs it does nothing useful. Set the mask with `dma_set_mask_and_coherent()`
and let the DMA layer pick the zone.

## devm_ / devres lifetime model

`devm_kmalloc()`, `devm_kzalloc()`, `devm_ioremap_resource()`, `devm_request_irq()`,
`dmam_alloc_coherent()` and friends attach the resource to `struct device`. The core releases
them automatically **after** `remove()` returns (and on a failed `probe()`), in exact reverse
order of acquisition.

Rules that actually bite:

- devm memory dies with the device. Anything that can outlive the device — a buffer handed to a
  subsystem that keeps a reference, a `struct` embedded in a list the core still walks — must
  not be devm.
- Never `kfree()` devm memory (or `free_irq()` a devm IRQ). You get a double free at remove.
  If you genuinely need early release, use the matching `devm_kfree()` / `devm_free_irq()`,
  which also unregisters the devres entry.
- Order matters. Resources are unwound LIFO, so if your IRQ handler touches a devm buffer,
  request the IRQ *after* allocating the buffer — then the IRQ is freed first.
- The last thing you do in `probe()` is usually registering with a subsystem (cdev, IIO, netdev).
  That registration makes the device live, and devres will not protect you from a race where
  userspace calls in before the rest of probe finishes.
- For resources with no devm variant, hook them into the same unwind:

```c
static void mydrv_put_clk(void *data) { clk_disable_unprepare(data); }
...
ret = devm_add_action_or_reset(dev, mydrv_put_clk, clk);
if (ret) return ret;   /* _or_reset already ran the action on failure */
```

Prefer `devm_add_action_or_reset()` over `devm_add_action()`: the plain version leaks the
resource if registering the action itself fails.

## I/O memory: request, ioremap, accessors

`request_mem_region()` / `release_mem_region()` are advisory only — they publish the claim in
`/proc/iomem` and stop a second driver from claiming the same range. They do not map anything
and do not enforce access.

Modern platform driver:

```c
void __iomem *base;

base = devm_platform_ioremap_resource(pdev, 0);   /* request + ioremap + devres, by index */
if (IS_ERR(base))
        return PTR_ERR(base);
```

`devm_platform_ioremap_resource_byname(pdev, "ctrl")` matches `reg-names`.
`devm_ioremap_resource(dev, res)` is the form when you already hold the resource.
These do the `request_mem_region()` for you — do not also call it.

| Variant | Mapping type |
|---|---|
| `ioremap()` | device memory, non-cached, non-posted-write-reordered. This is the default |
| `ioremap_wc()` | write-combining; for framebuffers / large streaming writes |
| `ioremap_np()` | explicitly non-posted (strongly ordered) where the arch distinguishes |
| `ioremap_cache()` | cached — only for genuine RAM-like regions (e.g. reserved memory) |

`ioremap_nocache()` was removed: `ioremap()` has always been non-cached, the alias was
redundant. If you see it in vendor code, it is pre-5.6 and should just become `ioremap()`.
`ioremap()` builds page tables, so it can sleep — never call it from an IRQ handler.

## Accessors, barriers and relaxed variants

Never dereference a `void __iomem *`. The compiler may reorder, merge, split or elide the
access, pick the wrong width, or skip it entirely. `__iomem` exists so Sparse (`make C=1`)
catches exactly this.

| Accessor | Width | Endianness | Barrier |
|---|---|---|---|
| `readl()` / `writel()` | 32-bit | little-endian (byte-swaps on BE CPUs) | yes |
| `readb/w/q`, `writeb/w/q` | 8/16/64 | LE | yes |
| `readl_relaxed()` / `writel_relaxed()` | 32-bit | LE | **no** |
| `ioread32()` / `iowrite32()` | 32-bit | LE | yes; also accept PIO cookies from `ioport_map()` |
| `ioread32be()` / `iowrite32be()` | 32-bit | big-endian | yes |
| `__raw_readl()` / `__raw_writel()` | 32-bit | **native, no swap** | **no** |

`__raw_*` is for arch/low-level code only. On a BE kernel it will read your LE peripheral's
registers byte-reversed, and with no barrier there is nothing ordering it against DMA.

The non-relaxed accessors carry barriers that order the MMIO access against *normal memory*
accesses (DMA buffers). `readl_relaxed()` drops that. The ordering you lose matters when:

- You write a descriptor into a DMA buffer, then write the "go" register. Without a barrier the
  device can fetch a stale descriptor. Use `writel()`, or `dma_wmb()` + `writel_relaxed()`.
- You read a status register in an IRQ handler and then read the DMA'd payload.
- You write a register and expect the IRQ-ack to have landed before you return (missing that
  gives you a screaming interrupt).

Relaxed accessors are safe when only register-to-register ordering on the same device matters —
MMIO accesses to the same device are still ordered with respect to each other. Use them in hot
paths (per-sample register pokes), not casually.

Barriers: `mb()` full, `rmb()` reads, `wmb()` writes (CPU/SMP ordering);
`dma_wmb()` / `dma_rmb()` order accesses to a coherent DMA buffer against each other — cheaper
than `wmb()`, and the right tool for descriptor rings.

PIO (`inb/outb`, `request_region`, `/proc/ioports`) is an x86-era separate address space.
ARM SoCs are MMIO-only; you will not write PIO code on an embedded SoC.

## mmap of device memory to user space

```c
static int my_mmap(struct file *filp, struct vm_area_struct *vma)
{
        unsigned long off  = vma->vm_pgoff << PAGE_SHIFT;
        unsigned long size = vma->vm_end - vma->vm_start;

        if (off + size > buf_size)
                return -EINVAL;

        vma->vm_page_prot = pgprot_noncached(vma->vm_page_prot);
        return io_remap_pfn_range(vma, vma->vm_start,
                                  (phys_base + off) >> PAGE_SHIFT,
                                  size, vma->vm_page_prot);
}
```

- `remap_pfn_range()` for normal RAM; `io_remap_pfn_range()` for device physical addresses
  (same signature, arch-portable). `vm_iomap_memory(vma, start, len)` is a lighter wrapper that
  derives everything from the VMA and does the bounds check for you.
- Default kernel mappings to userspace are cached and buffered. For registers that must be
  visible to the device immediately, `pgprot_noncached()`; forgetting it produces
  tens-of-milliseconds latency between a userspace write and the device seeing it.
- Flags: `VM_IO`, `VM_PFNMAP` (no `struct page` backing), `VM_DONTEXPAND | VM_DONTDUMP`.
  In kernels from 6.3 set them with `vm_flags_set(vma, ...)`, not direct `vma->vm_flags |=`.
- Never `remap_pfn_range()` a `kmalloc` pointer that is not page-aligned — you expose and can
  corrupt neighbouring slab objects. Allocate whole pages.
- vmalloc memory needs a per-page loop over `vmalloc_to_pfn()`.
- For a buffer from `dma_alloc_coherent()`, use **`dma_mmap_coherent(dev, vma, cpu_addr,
  dma_handle, size)`**. It applies the correct architecture-specific pgprot (which may be
  non-cached, write-combine, or cached-coherent depending on the platform) — hand-rolling
  `remap_pfn_range()` + `pgprot_noncached()` gets this wrong on systems where the DMA layer
  chose something else. `dma_mmap_wc()` exists for `dma_alloc_wc()` buffers.
- Implement `vma->vm_ops` with `open`/`close` if you need to refcount the mapping across fork.

## DMA: the cache coherency problem

The CPU writes through a write-back cache; the device reads RAM directly. Three failure modes:

1. **Stale device read.** CPU wrote the buffer, the data is still dirty in cache, the device
   DMAs out the old RAM contents. Fix: flush before handing the buffer to the device.
2. **Stale CPU read.** Device DMA'd new data into RAM, the CPU still has old lines cached.
   Fix: invalidate before the CPU reads.
3. **Speculative prefetch / cacheline sharing.** Even with no explicit CPU access, the core can
   speculatively pull lines into cache; and if an unrelated variable shares a cache line with
   the DMA buffer, writing that variable makes the whole line dirty — the writeback then
   clobbers data the device just DMA'd in. This is why DMA buffers must be cache-line aligned
   and must not share a line with anything else. Never DMA into a field inside a larger struct
   that the CPU touches concurrently.

Hardware-coherent interconnects (ACP ports, CCI, some i.MX8/Arm SMMU configurations marked
`dma-coherent` in DT) make this transparent; without `dma-coherent` the DMA API does explicit
cache maintenance for you. Either way, use the DMA API — never hand-roll cache ops.

## Addresses: virtual, physical, bus/DMA

The device issues a *bus address*. Without an IOMMU and without a DMA offset, that equals the
physical address. With an IOMMU/SMMU, the DMA API programs a translation and hands you a
completely different `dma_addr_t`; that is also how a 32-bit-limited master can reach buffers
above 4 GiB. Some SoC buses apply a fixed offset (`dma-ranges` in DT). Never compute a bus
address by hand — only the DMA API knows.

## DMA masks

```c
ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(40));
if (ret) {
        dev_warn(dev, "no 40-bit DMA, falling back to 32-bit\n");
        ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
        if (ret)
                return ret;
}
```

Default assumption is 32-bit. A non-zero return means the platform cannot satisfy the mask —
the correct responses are to retry with a narrower mask, disable the DMA path, or fail probe;
not to ignore it. Set the mask *before* any mapping call: `dma_alloc_coherent()` uses it to
choose a zone. `dma_set_mask()` and `dma_set_coherent_mask()` exist for the rare case where
streaming and coherent limits differ.

## Coherent vs streaming mappings

| | Coherent (consistent) | Streaming |
|---|---|---|
| API | `dma_alloc_coherent()` / `dmam_alloc_coherent()` | `dma_map_single()` / `dma_map_sg()` |
| Allocates? | yes, and maps | no — maps a buffer you already have |
| Granularity | at least one page, rounded to a power-of-2 order | arbitrary |
| Cache sync | automatic/implicit | explicit, or implicit at unmap |
| Direction | implicitly bidirectional | you must declare it |
| Lifetime | typically the life of the driver | per transfer |
| Cost | can be expensive (uncached memory on non-coherent systems → slow CPU access) | cheap map, cache maintenance per transfer |

Rule of thumb: streaming when you can, coherent when you must. Coherent fits descriptor rings
and buffers the CPU and device touch unpredictably; streaming fits "fill it, send it, done".
Note that on non-coherent ARM systems `dma_alloc_coherent()` memory is mapped uncached, so
`memcpy` into it is dramatically slower than into normal RAM — a real throughput trap.

```c
cpu_addr = dmam_alloc_coherent(dev, size, &dma_handle, GFP_KERNEL);  /* devres: auto-freed */
```

`dma_alloc_coherent()` needs the matching `dma_free_coherent(dev, size, cpu_addr, dma_handle)`
with both addresses. For many small (sub-page) coherent buffers, use a **DMA pool** instead of
burning a page each: `dma_pool_create(name, dev, size, align, boundary)`, then
`dma_pool_alloc/free()`, `dma_pool_destroy()`. `dmam_pool_create()` is the managed form.

## Streaming mappings and ownership rules

```c
dma_addr_t handle = dma_map_single(dev, buf, len, DMA_TO_DEVICE);
if (dma_mapping_error(dev, handle))
        return -ENOMEM;
...
dma_unmap_single(dev, handle, len, DMA_TO_DEVICE);
```

`dma_mapping_error()` is mandatory — the returned `dma_addr_t` is not a pointer and comparing
it to NULL is wrong. It returns non-zero on failure.

Directions, and what they mean for cache maintenance:

| Direction | Meaning | Map does | Unmap does |
|---|---|---|---|
| `DMA_TO_DEVICE` | CPU writes, device reads | clean/flush | nothing |
| `DMA_FROM_DEVICE` | device writes, CPU reads | invalidate | invalidate |
| `DMA_BIDIRECTIONAL` | both | flush | invalidate |

The ownership rule: **between map and unmap, the buffer belongs to the device.** The CPU must
not read or write it. Fill a `DMA_TO_DEVICE` buffer *before* mapping. Read a `DMA_FROM_DEVICE`
buffer *after* unmapping. Pass the same direction to unmap that you passed to map.

To reuse a mapping across several transfers without unmapping, hand ownership back and forth:

```c
dma_sync_single_for_cpu(dev, handle, len, DMA_FROM_DEVICE);   /* CPU may now read */
/* ... inspect/modify ... */
dma_sync_single_for_device(dev, handle, len, DMA_FROM_DEVICE); /* device owns it again */
```

Scatter/gather:

```c
sg_init_table(sgl, n);
sg_set_buf(&sgl[i], bufs[i], lens[i]);     /* or sg_set_page() */
nents = dma_map_sg(dev, sgl, n, DMA_TO_DEVICE);
if (!nents)                                 /* 0 means failure */
        return -ENOMEM;
```

`dma_map_sg()` returns the number of *mapped* entries, which may be **fewer than `n`** because
an IOMMU can coalesce adjacent segments. Iterate the mapped list with `for_each_sg(sgl, sg,
nents, i)` and use `sg_dma_address(sg)` / `sg_dma_len(sg)` — never `sg->length` after mapping.
Critically, `dma_unmap_sg()` must be passed the **original** `n`, not the returned `nents`.

Waiting for completion:

```c
struct completion done;
init_completion(&done);
/* ... start transfer, callback does complete(&done) ... */
if (!wait_for_completion_timeout(&done, msecs_to_jiffies(1000)))
        /* timeout: terminate the transfer, do not just return */;
```

Prefer the `_timeout` variant: a lost DMA interrupt otherwise wedges the thread forever.

## What is not DMA-safe

| Buffer | Why not |
|---|---|
| Stack (`char buf[64];`) | may be in a virtually-mapped stack (`CONFIG_VMAP_STACK` — default on arm64/x86_64), so not physically contiguous; also shares cache lines with live frame data |
| Module static / `.bss` / `.data` | may be in module vmalloc space; not guaranteed linearly mapped |
| `vmalloc()` / `kvmalloc()` | physically scattered; no single bus address |
| A field inside a bigger struct | cacheline sharing corrupts neighbours on non-coherent systems |
| Const / rodata | obvious, but seen in firmware-upload paths |

Correct source: `kmalloc`/`kzalloc` (slab objects are cacheline-aligned enough for DMA on
architectures that need it), the page allocator, `dma_alloc_coherent`, or a dma_pool.

## DMAENGINE: provider vs consumer

The DMAENGINE framework splits the DMA controller driver (**provider**, registers a
`struct dma_device` and exposes `struct dma_chan` channels, implementing `device_prep_*`,
`device_config`, `device_issue_pending`, `device_tx_status`, `device_terminate_all`,
`device_synchronize`) from the peripheral driver (**consumer**/slave, which requests a channel
and submits descriptors). Nearly all driver work is consumer-side.

Channels appear under `/sys/class/dma/dmaNchanM/`, with an `in_use` attribute — handy for
confirming a channel was actually acquired.

DT consumer binding (the controller's `#dma-cells` and the meaning of each cell are
SoC-specific; read the controller's binding doc):

```dts
uart1: serial@2020000 {
        dmas = <&sdma 25 4 0>, <&sdma 26 4 0>;
        dma-names = "rx", "tx";
};
```

## DMAENGINE consumer sequence

```c
chan = dma_request_chan(dev, "tx");          /* looks up dmas/dma-names in DT */
if (IS_ERR(chan))
        return dev_err_probe(dev, PTR_ERR(chan), "no tx DMA channel\n");

struct dma_slave_config cfg = {
        .direction      = DMA_MEM_TO_DEV,     /* informational; prep_* carries the real one */
        .dst_addr       = fifo_phys,          /* BUS address of the peripheral FIFO */
        .dst_addr_width = DMA_SLAVE_BUSWIDTH_4_BYTES,
        .dst_maxburst   = fifo_depth / 2,     /* half FIFO depth avoids over/underrun */
};
ret = dmaengine_slave_config(chan, &cfg);

desc = dmaengine_prep_slave_single(chan, dma_handle, len,
                                   DMA_MEM_TO_DEV, DMA_PREP_INTERRUPT | DMA_CTRL_ACK);
if (!desc) { /* unmap, bail */ }
desc->callback       = my_dma_done;
desc->callback_param = ctx;

cookie = dmaengine_submit(desc);              /* queues it; does NOT start it */
if (dma_submit_error(cookie)) { /* bail */ }

dma_async_issue_pending(chan);                /* actually starts the channel */
```

Notes:

- `dma_request_chan(dev, name)` is the current API. `dma_request_slave_channel()` and
  `dma_request_slave_channel_compat()` are deprecated/removed; `dma_request_channel(mask, fn,
  param)` is the capability-mask form for memcpy-style channels without a DT binding, and
  `dma_request_chan_by_mask()` is its simpler cousin. Release with `dma_release_channel()`
  (or request via `devm_dma_request_chan()` where available — verify in your tree).
- `src_addr`/`dst_addr` are the peripheral-side **bus** addresses; the memory side is ignored
  and comes from the descriptor.
- Use `dmaengine_prep_*` wrappers, not `chan->device->device_prep_*` directly — the wrappers
  sanity-check and insulate you from struct changes.
- `dmaengine_prep_slave_sg(chan, sgl, nents, dir, flags)` for scatter/gather; `nents` here is
  the value returned by `dma_map_sg()`.
- `DMA_PREP_INTERRUPT` requests the completion callback. Without it there is no callback.
- **The callback runs in tasklet (softirq/atomic) context.** No sleeping, no mutexes, no
  `GFP_KERNEL`. Do `complete()`, schedule a workqueue, or push to a ring; do the heavy lifting
  elsewhere.
- Submit does not start anything. Forgetting `dma_async_issue_pending()` is the single most
  common "my DMA never fires" bug.

## Cyclic DMA

For audio/UART-style continuous streams the buffer is a ring split into equal periods, and the
callback fires at each period boundary; the transfer never ends on its own.

```c
desc = dmaengine_prep_dma_cyclic(chan, dma_handle, buf_len, period_len,
                                 DMA_DEV_TO_MEM, DMA_PREP_INTERRUPT);
```

`buf_len` must be a multiple of `period_len`. The callback must figure out how much new data
exists: query residue with `dmaengine_tx_status(chan, cookie, &state)` and compute
`head = buf_len - state.residue`. Between CPU reads of a streaming-mapped cyclic buffer, bracket
with `dma_sync_*_for_cpu()` / `dma_sync_*_for_device()` — the ring is reused, so the implicit
sync at unmap never happens.

## Teardown and residue

| Call | Semantics |
|---|---|
| `dmaengine_terminate_async(chan)` | aborts, may return before the controller is quiescent; callable from atomic context |
| `dmaengine_synchronize(chan)` | waits for in-flight callbacks to finish; sleeps |
| `dmaengine_terminate_sync(chan)` | the two above combined; sleeps |
| `dma_async_is_tx_complete()` / `dmaengine_tx_status()` | poll a cookie; `txstate->residue` gives bytes left |

On `remove()` or error paths: `dmaengine_terminate_sync()` **before** freeing/unmapping the
buffers and before `dma_release_channel()`. Using the async form and then freeing the buffer is
a use-after-free waiting for the controller to finish its last burst. From a context that
cannot sleep (e.g. inside the callback), use `_async` and `dmaengine_synchronize()` later.

## Pitfalls

- `dma_map_sg()` returning fewer entries than you passed, then unmapping with that smaller
  count. Unmap with the original count.
- Skipping `dma_mapping_error()`; a failed map yields a plausible-looking address that DMAs
  into nowhere.
- DMA to/from a stack buffer. Works on your 4.x board, corrupts memory the moment VMAP_STACK or
  a non-coherent cache is in play.
- `kfree()` on `devm_kzalloc()` memory, or keeping devm memory alive past `remove()`.
- Mixing `request_mem_region()` with `devm_ioremap_resource()` — the latter already requests.
- `readl_relaxed()` on the register that starts a transfer, after writing the descriptor: the
  device fetches a stale descriptor. Use `writel()` or `dma_wmb()` first.
- `__raw_writel()` copied from arch code into a driver: no barrier, no endian swap.
- Forgetting `dma_async_issue_pending()`, or calling `wait_for_completion()` without a timeout.
- Sleeping (mutex, `GFP_KERNEL`, `dma_request_chan`) inside a dmaengine callback.
- Setting the DMA mask after allocating coherent memory, so the allocation used the wrong zone.
- `remap_pfn_range()` on a non-page-aligned `kmalloc` pointer, or hand-rolling an mmap for a
  coherent buffer instead of `dma_mmap_coherent()`.
- `ioremap()` from an interrupt handler — it builds page tables and can sleep.

Sources: Linux Device Driver Development (Madieu), ch. 10 (kernel memory allocation, I/O memory, remapping) and ch. 11 (DMA support and the DMA engine API).
