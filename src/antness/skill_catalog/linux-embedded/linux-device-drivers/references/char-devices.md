# Character device drivers and the userspace file interface

How a driver gets a `/dev` node, what `struct file_operations` really contracts for, and
how to avoid shipping an ioctl ABI you will regret.

## Contents
1. [dev_t, major and minor](#1-dev_t-major-and-minor)
2. [Allocating the number range](#2-allocating-the-number-range)
3. [Registering the cdev](#3-registering-the-cdev)
4. [Getting a node in /dev](#4-getting-a-node-in-dev)
5. [misc device — prefer it for a single node](#5-misc-device--prefer-it-for-a-single-node)
6. [struct file_operations](#6-struct-file_operations)
7. [read / write contract](#7-read--write-contract)
8. [llseek](#8-llseek)
9. [Blocking, O_NONBLOCK and poll](#9-blocking-o_nonblock-and-poll)
10. [ioctl](#10-ioctl)
11. [mmap and fasync](#11-mmap-and-fasync)
12. [Concurrency and reference counting](#12-concurrency-and-reference-counting)
13. [When not to write a char device](#13-when-not-to-write-a-char-device)
14. [Pitfalls](#pitfalls)

## 1. dev_t, major and minor

`dev_t` is a 32-bit number: 12 bits major, 20 bits minor. Never pack it by hand.

| Macro | Use |
|---|---|
| `MAJOR(dev)` | extract major |
| `MINOR(dev)` | extract minor |
| `MKDEV(ma, mi)` | build a `dev_t` |
| `imajor(inode)` / `iminor(inode)` | same, straight from an inode |

The major identifies a driver (or a device class); the minor disambiguates instances or
sub-resources inside one driver. `ls -l /dev` shows `c` for char, `b` for block, and the
major/minor in the size column.

## 2. Allocating the number range

| API | When |
|---|---|
| `alloc_chrdev_region(&devt, firstminor, count, name)` | default for new drivers; kernel picks a free major |
| `register_chrdev_region(MKDEV(maj,0), count, name)` | only if a major is reserved for you in `Documentation/admin-guide/devices.txt` |
| `unregister_chrdev_region(devt, count)` | teardown, after `cdev_del()` |

Static registration fails on any machine where that major is already taken, so it is a
portability trap for out-of-tree drivers. The legacy one-shot `register_chrdev(0, name,
fops)` still exists but grabs all 256 minors of a major and hides the cdev — avoid it.

## 3. Registering the cdev

Two shapes. Pick based on whether you also want a `struct device`.

```c
/* embedded cdev, classic */
cdev_init(&priv->cdev, &my_fops);
priv->cdev.owner = THIS_MODULE;
ret = cdev_add(&priv->cdev, devt, 1);      /* device is LIVE here */
...
cdev_del(&priv->cdev);
```

`cdev_alloc()` returns a heap-allocated cdev instead; then you must set `->ops` and
`->owner` yourself and free it via `cdev_del()` (which drops the kobject reference). An
embedded `struct cdev` inside your private struct is almost always better, because it
gives you `container_of()` from `inode->i_cdev`.

**Modern pairing (since 4.11)** — if your driver has a `struct device`, use:

```c
cdev_init(&priv->cdev, &my_fops);
priv->cdev.owner = THIS_MODULE;
device_initialize(&priv->dev);
priv->dev.devt = devt;
priv->dev.class = my_class;
priv->dev.parent = &pdev->dev;
dev_set_name(&priv->dev, "mydev%d", id);
ret = cdev_device_add(&priv->cdev, &priv->dev);   /* one call, one error path */
...
cdev_device_del(&priv->cdev, &priv->dev);
```

`cdev_device_add()` ties the cdev lifetime to the device's refcount, which is what you
want when userspace can hold an fd open across hot-unplug.

Ordering rule: everything the fops can touch must be initialised **before** `cdev_add()` /
`cdev_device_add()`. The node becomes openable the instant that call returns, and udev
will often open it immediately.

## 4. Getting a node in /dev

The kernel does not create `/dev` entries; udev (or devtmpfs) does, driven by a uevent
from sysfs. So you need a class:

```c
/* kernel >= 6.4 */
my_class = class_create("my-class");
/* kernel <  6.4 */
my_class = class_create(THIS_MODULE, "my-class");
```

**Flag this.** `class_create()` lost its `struct module *owner` first argument in 6.4.
Out-of-tree code that must build on both needs a `LINUX_VERSION_CODE` guard. The class
appears under `/sys/class/<name>`.

Then either `device_create(class, parent, devt, drvdata, "name%d", i)` (creates and
registers in one go; pair with `device_destroy(class, devt)`), or the
`device_initialize()` + `cdev_device_add()` form above. For N minors, loop
`MKDEV(MAJOR(base), MINOR(base) + i)` and append the index to the name format.

Teardown order is the exact reverse: `device_destroy()` → `cdev_del()` →
`class_destroy()` → `unregister_chrdev_region()`.

## 5. misc device — prefer it for a single node

If you need exactly one node, no minor range, and no class of your own, the misc
framework collapses all of section 2–4 into one call:

```c
static struct miscdevice my_misc = {
    .minor = MISC_DYNAMIC_MINOR,
    .name  = "mydev",            /* -> /dev/mydev */
    .fops  = &my_fops,
    .parent = &pdev->dev,        /* so it shows up under the right device in sysfs */
};
ret = misc_register(&my_misc);   /* devm_ variant: devm_misc_register() */
```

All misc devices share major 10 and get a dynamic minor. Use misc when: one node, no
per-minor state, no custom class semantics. Use a raw cdev when: multiple minors, you
need a class with its own sysfs attributes, or you need per-node device objects.

In a misc `open()`, `file->private_data` is already set by the misc core to the
`struct miscdevice *`, so recover your state with
`container_of(file->private_data, struct my_priv, misc)`.

## 6. struct file_operations

`.owner = THIS_MODULE` is not decoration: the VFS takes a module reference on open
through it. Omit it and the module can be unloaded while an fd is open → use-after-free.

| Method | Backend of | If NULL |
|---|---|---|
| `open` | `open()` | open succeeds silently, driver not notified |
| `release` | last `close()` of that `struct file` | nothing happens |
| `read` / `write` | `read()` / `write()` | syscall fails `-EINVAL` |
| `llseek` | `lseek()` | position moves, but `SEEK_END` fails |
| `poll` | `poll`/`select`/`epoll` | device assumed always ready |
| `unlocked_ioctl` | `ioctl()` | `-ENOTTY` |
| `mmap` | `mmap()` | `-ENODEV` |
| `fasync` | `fcntl(F_SETFL, O_ASYNC)` | no SIGIO |

`struct inode` is the on-disk/VFS object (one per node, shared by all openers);
`struct file` is one open file description (per `open()` call, with its own `f_pos` and
`private_data`). `inode->i_cdev` points at your cdev — that is the bridge back to your
private struct.

### private_data

Set it in `open()`, use it everywhere else, so later callbacks never have to re-derive
state:

```c
static int my_open(struct inode *inode, struct file *file)
{
    struct my_priv *p = container_of(inode->i_cdev, struct my_priv, cdev);
    file->private_data = p;
    return 0;
}
```

`release()` is called on the *last* close of that description, not per `close()` — dup'd
and forked fds share one `struct file`. Undo in `release()` exactly what `open()` did.

## 7. read / write contract

`copy_to_user()` / `copy_from_user()` return the number of bytes **not** copied; 0 means
success. They may fault and therefore may sleep (demand paging, swap-in), so never call
them under a spinlock, in an IRQ handler, or in any atomic context. The `__user`
annotation is a Sparse cookie saying "do not dereference this".

Return conventions, which userspace actually depends on:

| Situation | Return |
|---|---|
| copied n bytes (n may be < count) | `n` |
| end of data, read | `0` (EOF) |
| bad user pointer | `-EFAULT` |
| write past end of a fixed-size backing store | `-EINVAL`, or clamp `count` |
| `O_NONBLOCK` and nothing available | `-EAGAIN` |
| interrupted while sleeping | `-ERESTARTSYS` |

Skeleton for a memory-backed device:

```c
static ssize_t my_read(struct file *f, char __user *buf, size_t cnt, loff_t *ppos)
{
    struct my_priv *p = f->private_data;

    if (*ppos >= p->size)
        return 0;                           /* EOF */
    if (*ppos + cnt > p->size)
        cnt = p->size - *ppos;              /* clamp, do not fail */
    if (copy_to_user(buf, p->buf + *ppos, cnt))
        return -EFAULT;
    *ppos += cnt;
    return cnt;
}
```

Advancing `*ppos` by exactly the number of bytes transferred is mandatory — short
reads/writes are legal and glibc loops on them, but only if the position moved. Returning
`count` without consuming `count` bytes silently corrupts data.

For a flat in-kernel buffer, `simple_read_from_buffer(buf, cnt, ppos, src, srclen)` does
the clamp + copy + `*ppos` update correctly; `simple_write_to_buffer()` is the mirror.
Use them instead of hand-rolling the arithmetic, especially in debugfs-style files.

## 8. llseek

Implement a `switch` on `SEEK_SET`/`SEEK_CUR`/`SEEK_END`, reject negative results with
`-EINVAL`, store into `file->f_pos`, return the new position. For fixed-size backing
stores, `fixed_size_llseek(file, offset, whence, size)` does all of that; `default_llseek`
and `generic_file_llseek` cover the common cases.

For a device where position is meaningless (a stream, an event queue):
- **Modern:** leave `.llseek` NULL and call `stream_open()` (or `nonseekable_open()`) from
  your `open()`.
- **Legacy:** `.llseek = no_llseek`. `no_llseek` was removed in the 6.12 era — verify
  against your kernel version before using it; NULL now gives the same behaviour.

Mixing `.read` that uses `*ppos` with an unimplemented `llseek` is a classic source of
"works with `cat`, breaks with `dd skip=`".

## 9. Blocking, O_NONBLOCK and poll

Wait queue pattern inside `read()`:

```c
if (!data_available(p)) {
    if (file->f_flags & O_NONBLOCK)
        return -EAGAIN;
    if (wait_event_interruptible(p->readq, data_available(p)))
        return -ERESTARTSYS;              /* signal; let the VFS restart or report EINTR */
}
```

`poll` is the backend of `poll`, `select` and `epoll`. Modern prototype returns `__poll_t`
and uses the `EPOLL*` constants (the old `unsigned int` / `POLL*` form predates 4.16):

```c
static __poll_t my_poll(struct file *f, struct poll_table_struct *wait)
{
    struct my_priv *p = f->private_data;
    __poll_t mask = 0;

    poll_wait(f, &p->readq, wait);         /* register ALL relevant queues first */
    poll_wait(f, &p->writeq, wait);

    if (data_available(p))  mask |= EPOLLIN  | EPOLLRDNORM;
    if (space_available(p)) mask |= EPOLLOUT | EPOLLWRNORM;
    return mask;
}
```

Two non-negotiable rules:

1. `poll_wait()` only *registers* the queue; it does not sleep. Call it on **every** queue
   you might wake from, unconditionally, before evaluating the condition.
2. Register first, **then** test the condition. Testing first and registering after leaves a
   window where a wakeup between the test and the registration is lost, and the process
   sleeps forever. The ordering is the whole point of the API.

Whatever makes data available (`write()`, an IRQ handler, a DMA completion) must call
`wake_up_interruptible(&p->readq)` after updating the condition, and vice versa for
writability. Update the state *before* the wakeup, or the woken task re-tests and sleeps.

## 10. ioctl

`unlocked_ioctl` is the only ioctl entry point (the BKL-era `.ioctl` is long gone). It
holds no lock for you — take your own. Return `-ENOTTY` for unknown commands; any
non-negative return is passed to userspace as-is.

Command numbers encode direction, a magic byte, a sequence number, and the argument size:

| Macro | Meaning |
|---|---|
| `_IO(magic, nr)` | no payload |
| `_IOR(magic, nr, type)` | kernel → user |
| `_IOW(magic, nr, type)` | user → kernel |
| `_IOWR(magic, nr, type)` | both (note: `_IOWR`, not `_IORW`) |

Pick a magic byte that is not already taken — the registry is
`Documentation/userspace-api/ioctl/ioctl-number.rst`, and the bit layout is in
`ioctl-decoding.rst` in the same directory (older trees: `Documentation/ioctl/*.txt`).

Put the definitions in a UAPI header that is shipped to userspace verbatim (ideally
`include/uapi/linux/...`, or a header symlinked into both trees). In that header:

- use fixed-width `__u8/__u16/__u32/__u64/__s32` — never `int`, `long`, `size_t` or
  pointers inside structs, because they differ between 32- and 64-bit userspace;
- lay fields out so natural alignment leaves no implicit padding; add explicit
  `__u32 reserved[N]` / `__u32 pad` fields and require them to be zero, so you can extend
  later;
- avoid bitfields and enums (ABI-unstable);
- never embed a pointer — pass a `__u64` holding the address and use `u64_to_user_ptr()`.

`compat_ioctl` handles 32-bit userspace on a 64-bit kernel. If every one of your commands
takes a pointer argument and your structs are already padding-free, set
`.compat_ioctl = compat_ptr_ioctl` and you are done; otherwise write a translation
function. Leaving it NULL means 32-bit apps get `-ENOTTY` on a 64-bit kernel.

**A bad ioctl ABI is forever.** Once a userspace program ships against it you cannot change
the struct layout, the direction bits, or the semantics without breaking it. Validate every
field, reject unknown flags and non-zero reserved fields explicitly (that is what makes
future extension possible), and copy with `copy_from_user()` into a kernel struct before
inspecting anything.

## 11. mmap and fasync

`mmap` lets userspace map device memory or a kernel buffer into its address space,
avoiding a copy per access — the right tool for frame buffers and large DMA rings. See the
memory-management reference for `remap_pfn_range()`, `dma_mmap_coherent()`, VMA flags and
page-protection/caching choices.

`fasync` delivers SIGIO when the device becomes ready: implement
`.fasync = my_fasync` calling `fasync_helper(fd, file, mode, &p->async_queue)`, call
`kill_fasync(&p->async_queue, SIGIO, POLL_IN)` from the same place you do the wakeup, and
call `fasync_helper(-1, file, 0, &p->async_queue)` from `release()`. Most new code should
use `poll`/`epoll` instead; SIGIO is awkward and rarely what callers want.

## 12. Concurrency and reference counting

- Nothing stops two processes opening the same node, and nothing stops one process issuing
  concurrent syscalls on one fd from several threads. Assume every fop can run in parallel
  with every other.
- Protect per-device state with a **per-device mutex** stored in your private struct, not a
  global. Mutexes are fine here: fops run in process context and `copy_*_user()` can sleep
  anyway.
- Do not use `file->f_pos` as shared state — it belongs to one open description. Concurrent
  reads on the same fd racing on `*ppos` is the caller's problem, not yours, but your
  internal cursor must be protected.
- Count openers if resources are allocated lazily, and free in `release()` only when the
  count hits zero.
- Reference-count the device object itself (`get_device()`/`put_device()`, or
  `cdev_device_add()` which does it for you) so an fd held across unbind/unplug cannot
  dereference freed memory. After unplug, make fops return `-ENODEV` rather than touching
  dead hardware.

## 13. When not to write a char device

A bespoke char device plus a private ioctl ABI means every userspace consumer needs
driver-specific code, and you own that ABI forever. Before inventing one, check whether an
existing subsystem already defines the interface:

| Device is a… | Use |
|---|---|
| ADC, sensor, accelerometer, light/pressure sensor | IIO (sysfs + buffered char dev, generic tooling) |
| key, button, touchscreen, joystick | input subsystem (`/dev/input/event*`) |
| temperature/voltage/fan monitor | hwmon (standard sysfs names, `lm-sensors` works) |
| LED, backlight, RTC, watchdog, PWM, GPIO, regulator | the matching subsystem |
| one odd node, no existing fit | misc device — simplest honest answer |

Subsystems give you a stable, documented, already-tooled userspace ABI and handle locking,
sysfs and uevents for you. Write a raw char device only when the data model genuinely does
not fit any of them.

## Pitfalls

- `cdev_add()` publishes the node before your `probe()` returns — late initialisation races
  with udev opening it.
- Forgetting `.owner = THIS_MODULE` lets the module unload with fds open.
- `copy_to_user()` under a spinlock: it can fault and sleep. Copy into a kernel buffer under
  the lock, drop the lock, then copy out.
- Checking the condition before `poll_wait()` loses wakeups and hangs the poller.
- Not advancing `*ppos`, or advancing it by `count` rather than bytes transferred.
- Returning a positive value from `write()` larger than `count` — userspace loops forever.
- `class_create()` argument change at 6.4 and `no_llseek` removal around 6.12 break
  out-of-tree builds; guard on `LINUX_VERSION_CODE` and verify against your tree.
- ioctl structs containing `long`, pointers or implicit padding break 32-on-64 compat.
- Missing `compat_ioctl` makes 32-bit userspace fail with `-ENOTTY` on a 64-bit kernel.
- Teardown in the wrong order (class destroyed before devices, region released before
  `cdev_del()`) leaves dangling sysfs entries and oopses on next load.

Sources: Linux Device Driver Development, ch 4 (Writing Character Device Drivers).
