# PCI and PCIe device drivers

Writing an endpoint driver, and the embedded-specific side: the SoC host bridge, link
training and reset sequencing.

## Contents
- [Topology and terminology](#topology-and-terminology)
- [Address spaces and configuration space](#address-spaces-and-configuration-space)
- [Driver structure](#driver-structure)
- [The probe sequence](#the-probe-sequence)
- [Managed (pcim_) vs unmanaged](#managed-pcim_-vs-unmanaged)
- [Interrupts: INTx, MSI, MSI-X](#interrupts-intx-msi-msi-x)
- [DMA](#dma)
- [Capabilities, reset and power states](#capabilities-reset-and-power-states)
- [The embedded host-bridge side](#the-embedded-host-bridge-side)
- [Debugging](#debugging)
- [Pitfalls](#pitfalls)

## Topology and terminology

| Term | Meaning |
|---|---|
| Root complex (RC) | The SoC's PCIe host bridge; the root of the tree |
| Endpoint (EP) | A device: NVMe, Wi-Fi, FPGA, Ethernet controller |
| Switch / bridge | Fans one link out to several |
| Link | A point-to-point serial connection, ×1/×2/×4/… lanes, Gen1–Gen5 |
| BDF | `domain:bus:device.function`, e.g. `0000:01:00.0` |

Unlike classic PCI, PCIe is point-to-point and switched; each link has exactly two ends.
"Bus 0" is the root complex itself; devices behind it are enumerated onto higher bus numbers.

PCI is **discoverable**: firmware or the kernel walks config space, reads the vendor/device
IDs, sizes and assigns the BARs, and the driver core matches drivers by ID. This is the
opposite of the device-tree model used for on-SoC peripherals — on an embedded board you
usually have a DT node for the *host bridge* and nothing for the endpoints.

## Address spaces and configuration space

Three spaces: **configuration**, **memory**, and **I/O**. On ARM SoCs I/O space is either
absent or emulated through a memory window; ignore it unless porting x86 code.

Configuration space header fields that matter: vendor ID, device ID, subsystem vendor/device
ID (which actually identifies the board, not just the chip), class code, command register
(memory/IO/bus-master enables), and six BARs. Beyond the 64-byte header is a linked list of
capabilities, and beyond 0x100 the PCIe extended capabilities.

```c
pci_read_config_word(pdev, PCI_DEVICE_ID, &id);
pci_read_config_dword(pdev, offset, &val);
pci_write_config_byte(pdev, offset, val);
```

Do not poke BARs or the command register directly — the core owns them.

## Driver structure

```c
static const struct pci_device_id my_ids[] = {
        { PCI_DEVICE(VENDOR_ID, DEVICE_ID) },
        { PCI_DEVICE_SUB(VENDOR_ID, DEVICE_ID, SUBVEN, SUBDEV) },
        { 0, }
};
MODULE_DEVICE_TABLE(pci, my_ids);

static struct pci_driver my_driver = {
        .name     = "my_pci",
        .id_table = my_ids,
        .probe    = my_probe,
        .remove   = my_remove,
        .driver   = { .pm = pm_ptr(&my_pm_ops) },
};
module_pci_driver(my_driver);
```

`MODULE_DEVICE_TABLE(pci, ...)` is what makes the module auto-load from the PCI modalias.
Without it the device appears in `lspci` and nothing binds.

## The probe sequence

Order is not cosmetic — each step enables the next.

```c
static int my_probe(struct pci_dev *pdev, const struct pci_device_id *id)
{
        ret = pcim_enable_device(pdev);          /* power up, enable memory decoding */
        if (ret)
                return ret;

        ret = pcim_iomap_regions(pdev, BIT(0), KBUILD_MODNAME);  /* request + map BAR0 */
        if (ret)
                return ret;
        st->base = pcim_iomap_table(pdev)[0];

        pci_set_master(pdev);                    /* enable bus mastering == DMA */

        ret = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(64));
        if (ret)
                ret = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
        if (ret)
                return ret;

        ret = pci_alloc_irq_vectors(pdev, 1, nvec,
                                    PCI_IRQ_MSIX | PCI_IRQ_MSI | PCI_IRQ_INTX);
        if (ret < 0)
                return ret;

        ret = devm_request_irq(&pdev->dev, pci_irq_vector(pdev, 0), my_isr,
                               pdev->msi_enabled ? 0 : IRQF_SHARED, "my_pci", st);
        ...
        pci_set_drvdata(pdev, st);
        return 0;
}
```

`pci_set_master()` is the one everyone forgets. Without it the device's bus-master bit stays
clear, every DMA write is dropped on the floor, and the symptom is a descriptor ring that
never advances with no error anywhere. Also remember `pci_clear_master()` on teardown if you
are not using managed resources.

Unmanaged remove runs the mirror image: free IRQs, `pci_free_irq_vectors()`,
`pci_clear_master()`, `pci_iounmap()`, `pci_release_regions()`, `pci_disable_device()`.

Useful accessors: `pci_resource_start/end/len/flags(pdev, bar)`, `pci_ioremap_bar()`,
`pci_iomap()`.

## Managed (pcim_) vs unmanaged

`pcim_enable_device()` switches the device to devres: regions and mappings are released
automatically on unbind. It also changes the behaviour of `pci_request_regions()` on that
device (it becomes managed too), which is why mixing managed and unmanaged calls on the same
device leads to double-frees or leaks. Pick one style per driver and stay with it.

## Interrupts: INTx, MSI, MSI-X

| Mode | Shared? | Notes |
|---|---|---|
| INTx | Yes — level-triggered, wired-OR | Legacy; needs `IRQF_SHARED` and a handler that can return `IRQ_NONE` |
| MSI | No | Message-signalled, up to 32 vectors, must be a power of two |
| MSI-X | No | Up to 2048 independently addressed vectors; preferred for multi-queue devices |

```c
nvec = pci_alloc_irq_vectors(pdev, 1, want, PCI_IRQ_MSIX | PCI_IRQ_MSI | PCI_IRQ_INTX);
irq  = pci_irq_vector(pdev, index);
...
pci_free_irq_vectors(pdev);
```

`pci_alloc_irq_vectors()` tries the modes in descending preference and reports how many
vectors it got. It replaced `pci_enable_msi()`, `pci_enable_msi_range()` and
`pci_enable_msix_range()`, which are deprecated or gone. Note the flag `PCI_IRQ_LEGACY` was
renamed `PCI_IRQ_INTX`; older code uses the old name — verify against your tree.

MSI/MSI-X vectors are **not shared**, so passing `IRQF_SHARED` for them is wrong (and with a
NULL `dev_id` it fails). Branch on `pdev->msi_enabled` / `pdev->msix_enabled` as above, or
use `pci_request_irq()` which handles the detail.

MSI also removes the need to read a status register just to find out whether the interrupt
was yours — a real latency win on high-rate devices.

## DMA

Use the generic DMA API on `&pdev->dev`. The old `pci_alloc_consistent()`,
`pci_map_single()`, `pci_dma_mapping_error()` wrappers are deprecated/removed; use
`dma_alloc_coherent()`, `dma_map_single()`, `dma_mapping_error()`. See `memory-and-dma.md`
for the coherent-vs-streaming decision and the cache ownership rules.

PCI-specific points:

- `dma_set_mask_and_coherent()` must succeed before any mapping. A 32-bit-capable device on a
  64-bit system means either an IOMMU translation or SWIOTLB bounce buffers — the latter
  costs a memcpy per transfer and shows up as unexpectedly low throughput.
- Descriptor rings live in coherent memory; payload buffers are usually streaming mappings.
- **Ordering before a doorbell**: descriptor writes must be visible to the device before you
  write the doorbell register. Use `dma_wmb()` after filling a coherent descriptor, then
  `writel()` (which carries its own barrier) to ring. Getting this wrong produces a device
  that processes a stale descriptor roughly once per million transfers.
- PCIe writes are **posted**: `writel()` returns before the device has seen it. If you need
  to know the write landed (e.g. before releasing a reset), read back a register from the
  same device to flush.
- Relaxed ordering and no-snoop, if enabled, weaken the coherency you may assume — do not
  turn them on without understanding the platform.

## Capabilities, reset and power states

- `pci_find_capability(pdev, PCI_CAP_ID_EXP)` / `pci_find_ext_capability()` to walk the
  capability lists.
- `pcie_get_speed_cap()` / `pcie_get_width_cap()` and the `LnkSta` register to check the
  negotiated link, which is frequently lower than designed.
- `pci_reset_function()` performs a Function Level Reset when the device supports it — useful
  to recover a wedged endpoint without rebooting.
- Power states D0–D3: `pci_save_state()`, `pci_set_power_state()`, `pci_restore_state()`.
  A PCI driver's `.suspend` typically quiesces DMA, saves state and goes to D3hot; `.resume`
  restores. Use the generic `dev_pm_ops` as described in `power-management.md`.
- SR-IOV (`pci_enable_sriov()`) splits a physical function into virtual functions for
  pass-through; rarely relevant on embedded SoCs.
- AER / error recovery: implement `struct pci_error_handlers`
  (`error_detected`/`slot_reset`/`resume`) if the platform reports PCIe errors and you want
  recovery instead of a wedged device.
- `vfio-pci` / `uio_pci_generic` let a userspace driver own the device — the usual route for
  FPGA data-plane work.

## The embedded host-bridge side

The SoC's PCIe controller is itself a platform device with a device tree node. Typical
properties: `reg` (controller registers and config space), `ranges` (how PCI memory windows
map into CPU space), `bus-range`, `num-lanes`, `clocks`, `resets`, `interrupt-map` for INTx,
`msi-parent`, plus board-level `reset-gpios`/`perst-gpios` and a `vpcie3v3-supply` regulator.

Bring-up order on a custom board, which is where most embedded PCIe time is spent:

1. Reference clock present and within spec at the endpoint (scope it; many boards use a
   separate clock generator that must be enabled first).
2. Power rails up and stable **before** PERST# is released, with the datasheet's delay.
3. PERST# deasserted after the power-good delay.
4. Link training completes — the controller driver logs "link up" (or times out).
5. Enumeration: `lspci` shows the endpoint.

`PCIe link training failed` / `phy link never came up` / an empty `lspci` are all the same
class of problem: clock, power, reset timing, or a lane/polarity swap on the PCB. The driver
is rarely at fault at this stage.

## Debugging

| Command | Shows |
|---|---|
| `lspci -nn` | BDF, vendor:device IDs — the IDs to put in your `pci_device_id` table |
| `lspci -t` | Topology tree |
| `lspci -vv -s 0000:01:00.0` | Capabilities, `LnkCap`/`LnkSta` (negotiated speed/width), BAR sizes, MSI/MSI-X enable state, command register (Bus Master bit!) |
| `lspci -k` | Which driver is bound, which modules match |
| `setpci` | Raw config-space poking (dangerous, but definitive) |
| `/proc/interrupts` | Is the vector firing at all? |
| `/sys/bus/pci/devices/*/` | `enable`, `resource`, `remove`, `rescan` for bind/unbind experiments |
| `dmesg` | Enumeration, BAR assignment failures ("no space for resource"), link-up messages |

"BAR assignment failed / no space for resource" on an embedded host usually means the
`ranges` window in the host-bridge DT node is too small for the endpoint's BARs.

## Pitfalls

- Missing `pci_set_master()` — DMA silently does nothing.
- `IRQF_SHARED` with MSI, or a shared INTx handler that never returns `IRQ_NONE`.
- Mixing `pcim_*` and plain `pci_*` resource calls on the same device.
- Using the deprecated `pci_alloc_consistent`/`pci_map_single` wrappers.
- No barrier between descriptor writes and the doorbell.
- Assuming a `writel()` has reached the device without a read-back flush.
- Forgetting `MODULE_DEVICE_TABLE(pci, ...)`, so the module never auto-loads.
- Ignoring the negotiated link width/speed in `LnkSta` and chasing a performance problem in
  software when the link trained at ×1 Gen1.
- Treating a link-training failure as a driver bug rather than a clock/reset/power problem.

Sources: *Mastering Linux Device Driver Development*, chapter 11. This reference is an original domain-knowledge synthesis rather than a direct summary of that chapter; verify APIs and subsystem behavior against the target kernel.
