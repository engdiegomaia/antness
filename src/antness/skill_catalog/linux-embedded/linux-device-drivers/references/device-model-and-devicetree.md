# Device Tree and the Linux Device Model

How non-discoverable hardware is described (device tree), how the kernel turns that description into bound driver instances (bus/device/driver, match, probe, deferred probe), and how kobject/sysfs expose it to user space.

## Contents
- [Part 1 — Device tree](#part-1--device-tree)
  - [Files, compiler, build](#files-compiler-build)
  - [Node naming, reg, address cells](#node-naming-reg-address-cells)
  - [Labels, phandles, aliases, paths](#labels-phandles-aliases-paths)
  - [Overrides and overlays](#overrides-and-overlays)
  - [compatible and status](#compatible-and-status)
  - [Standard resource properties](#standard-resource-properties)
  - [Bindings are ABI: YAML schemas](#bindings-are-abi-yaml-schemas)
- [Part 2 — Parsing DT from a driver](#part-2--parsing-dt-from-a-driver)
  - [Matching and match data](#matching-and-match-data)
  - [Property accessors](#property-accessors)
  - [Child nodes and the refcount rule](#child-nodes-and-the-refcount-rule)
  - [Resources](#resources)
- [Part 3 — The device model](#part-3--the-device-model)
  - [bus / device / driver](#bus--device--driver)
  - [Match → probe flow](#match--probe-flow)
  - [Deferred probe](#deferred-probe)
  - [modalias, uevent, module autoloading](#modalias-uevent-module-autoloading)
  - [Manual bind/unbind](#manual-bindunbind)
- [Part 4 — kobject and sysfs](#part-4--kobject-and-sysfs)
  - [kobject / kset / ktype and release()](#kobject--kset--ktype-and-release)
  - [Attributes the right way](#attributes-the-right-way)
  - [show/store conventions](#showstore-conventions)
  - [is_visible, notify, ABI stability](#is_visible-notify-abi-stability)
- [Pitfalls](#pitfalls)

---

# Part 1 — Device tree

## Files, compiler, build

| Extension | Meaning |
|---|---|
| `.dtsi` | Include fragment. SoC-level or SoM-level description, no board specifics. |
| `.dts` | Final board source. Includes one or more `.dtsi`. |
| `.dtb` / FDT | Compiled blob handed to the kernel by the bootloader. |
| `.dtbo` | Compiled overlay. |

Layering is three-deep in practice: SoC vendor `.dtsi` → module/SoM `.dtsi` → carrier/board `.dts`. Never duplicate SoC peripherals into a board file; override them by label instead.

Two include mechanisms, and the difference matters:
- `/include/ "file.dtsi"` is dtc's own include. No preprocessor.
- `#include "file.dtsi"` goes through cpp first, so `#define`, macro constants (`IRQ_TYPE_LEVEL_HIGH`, `GPIO_ACTIVE_LOW`, clock IDs from `dt-bindings/`) work. Use this form; it is what in-tree trees use.

Build: `make dtbs` builds every DTB enabled by the current config; `make <name>.dtb` builds one. The DTB must be listed in `arch/<arch>/boot/dts/.../Makefile` under the right `CONFIG_` symbol or it is silently not built. `make dtbs_install` places them for packaging.

Reverse and inspect:
```sh
dtc -I dtb -O dts board.dtb > board.dts        # decompile
dtc -I fs  -O dts /sys/firmware/devicetree/base > live.dts   # the running tree
```
`/proc/device-tree` is a symlink to the same live tree; it is the fastest way to confirm that the DTB the board actually booted is the one you built.

## Node naming, reg, address cells

A node is `name@unit-address`. `name` is generic and describes the class of device (`i2c`, `ethernet`, `rtc`, `serial`), not the part number — the part number goes in `compatible`. The unit-address must equal the first address in `reg`: SoC offset for memory-mapped IP, bus address for I²C, chip-select index for SPI. A mismatch is a dtc warning and breaks tooling that resolves paths.

`reg` is a list of `<address... size...>` tuples whose cell widths are defined **by the parent**, via `#address-cells` and `#size-cells`. Read `#` as "number of 32-bit cells for". Consequences:

| Parent | `#address-cells` / `#size-cells` | Child `reg` |
|---|---|---|
| 32-bit SoC bus | 1 / 1 | `<0x021a0000 0x4000>` |
| 64-bit SoC bus | 2 / 2 | `<0x0 0x30a20000 0x0 0x10000>` |
| I²C controller | 1 / 0 | `<0x55>` (bus address) |
| SPI controller | 1 / 0 | `<1>` (chip-select index) |

Never interpret a `reg` without looking at the parent's cell counts. A node's own `#address-cells`/`#size-cells` affect its children, not itself. `ranges` on a bus node declares the child→parent address translation; an empty `ranges;` means 1:1. A bus with `compatible = "simple-bus"` has no driver: its direct children are simply registered as platform devices by `of_platform_populate()`.

## Labels, phandles, aliases, paths

- **Label** (`i2c1: i2c@21a0000`) exists only in source. dtc strips it and, where it was referenced, emits a generated `phandle` property plus the numeric reference.
- **phandle**: a unique u32 identifying a node. `&label` *inside* angle brackets becomes the phandle.
- **Path**: `&label` *outside* angle brackets (a bare assignment) becomes the node's full path string.
- **aliases**: a flat lookup table of path strings (`ethernet0`, `serial0`, `mmc0`). Used by bootloaders, by `stdout-path`, and to pin device numbering. `of_find_node_by_path()` resolves a path not starting with `/` through `/aliases`.

Label a node only if something references it. Labels are the override handle, so SoC `.dtsi` files label essentially every peripheral on purpose.

## Overrides and overlays

```dts
&i2c1 {
    status = "okay";
    rtc@68 { compatible = "nxp,pcf8523"; reg = <0x68>; };
};
```
Content under `&label { }` is merged into the target node at compile time; on conflict the **later** definition wins. This is how a board `.dts` enables and populates SoC peripherals without touching the vendor `.dtsi`.

Runtime overlays patch a live tree. An overlay is `/dts-v1/; /plugin/;` with `fragment@N` nodes, each carrying either `target = <&label>` or `target-path = "/path"`, plus an `__overlay__` subnode holding the additions. Overlays can add nodes and add or change properties; they **cannot delete** anything. (`/delete-node/` and `/delete-property/` work at compile time in a normal DTS, not as an overlay operation.)

Because base tree and overlay are compiled separately, phandle targets need symbol tables: compile **both** with `dtc -@`, which emits `__symbols__` in the base and `__fixups__`/`__local_fixups__` in the overlay. Only `target-path` overlays work without `-@`. In Yocto, `DEVICETREE_FLAGS += "-@"`. Requires dtc ≥ 1.4.4.

Loading at runtime needs `CONFIG_OF_OVERLAY` and `CONFIG_CONFIGFS_FS`:
```sh
mount -t configfs none /sys/kernel/config
mkdir /sys/kernel/config/device-tree/overlays/foo
cat foo.dtbo > /sys/kernel/config/device-tree/overlays/foo/dtbo
rmdir /sys/kernel/config/device-tree/overlays/foo    # unapply
```
Applying the overlay creates the devices; the matching driver still has to be loadable or built in. Many vendor BSPs (and U-Boot) apply overlays at boot instead — check which mechanism your BSP actually uses before assuming configfs is available.

## compatible and status

`compatible` is a **list, most specific first**. The kernel walks it in order and binds the first driver that claims an entry:
```dts
compatible = "toradex,verdin-imx8mp-sai", "fsl,imx8mp-sai", "fsl,imx6sx-sai";
```
Format is `"vendor,device"` where `vendor` is the prefix registered in `Documentation/devicetree/bindings/vendor-prefixes.yaml`. Fallback compatibles are a contract: listing an older-but-compatible string means "a driver written for that part will drive this one correctly". Only add a fallback when the programming model really is a superset/identical — a wrong fallback silently binds the wrong register layout.

`status` values: `"okay"` (enabled), `"disabled"` (not instantiated), plus `"fail"`/`"reserved"`. Absent `status` means enabled. Spell it `"okay"` — `"ok"` is accepted historically but is not the canonical spelling. SoC `.dtsi` files ship nearly everything `disabled`; the board file enables what is wired.

## Standard resource properties

The provider/consumer pattern: a provider node declares `#<thing>-cells = <N>`, and each consumer reference costs a phandle plus N cells of specifier. The specifier's meaning is defined by the provider's binding, not by the core.

| Consumer property | Companion names | Provider declares |
|---|---|---|
| `interrupts` + `interrupt-parent` | `interrupt-names` | `interrupt-controller;` `#interrupt-cells` |
| `interrupts-extended` | `interrupt-names` | same (phandle carried per entry) |
| `clocks` | `clock-names` | `#clock-cells` |
| `resets` | `reset-names` | `#reset-cells` |
| `dmas` | `dma-names` | `#dma-cells` |
| `<fn>-gpios` | — (name is in the prefix) | `gpio-controller;` `#gpio-cells` |
| `pinctrl-0`, `pinctrl-1`, … | `pinctrl-names` (`"default"`, `"sleep"`) | pin controller node |
| `<fn>-supply` | — | regulator node |
| `nvmem-cells` | `nvmem-cell-names` | `#nvmem-cell-cells` on the cell |

`interrupt-parent` is inherited down the tree, which makes it easy to silently target the wrong controller when you move a node. `interrupts-extended` carries the controller phandle in each entry and is the safer form when a device has lines from more than one controller.

Named resources exist because index order is not a contract: `interrupt-names = "tx", "rx"` lets the driver ask for `"rx"` regardless of declaration order. Use the `*-names` form whenever there is more than one of a kind.

## Bindings are ABI: YAML schemas

A device tree is firmware. Once shipped, old DTBs must keep working with new kernels — so a binding is an ABI and properties cannot be renamed or repurposed freely. Add new optional properties; keep old ones honoured.

Bindings live in `Documentation/devicetree/bindings/`. The old free-form `.txt` bindings are deprecated; **new and modified bindings must be YAML schemas (dtschema)**, and this is the current requirement for anything going upstream. Validate:

```sh
pip3 install dtschema          # provides dt-validate / dt-doc-validate
make dt_binding_check DT_SCHEMA_FILES=path/to/vendor,device.yaml   # schema itself is valid
make dtbs_check                                                    # DTBs match the schemas
```
Both targets must be clean for an upstream submission. `dtbs_check` on a vendor BSP will usually produce a large amount of pre-existing noise — scope it with `DT_SCHEMA_FILES=` to the binding you touched.

---

# Part 2 — Parsing DT from a driver

## Matching and match data

```c
struct chip_info { u32 fifo_depth; bool has_dma; };
static const struct chip_info chip_a = { .fifo_depth = 32, .has_dma = true };

static const struct of_device_id foo_of_match[] = {
	{ .compatible = "vendor,foo-a", .data = &chip_a },
	{ }
};
MODULE_DEVICE_TABLE(of, foo_of_match);
```
In probe, get the per-variant data with `of_device_get_match_data(dev)` — or better, `device_get_match_data(dev)`, which is firmware-agnostic and also resolves ACPI matches. The older `of_match_device()` returning the whole `of_device_id` is legacy; use it only when you genuinely need the matched compatible string.

Keep `.data` pointing at `const` per-variant structs rather than casting integers; it scales and survives adding a second field.

## Property accessors

Prefer the **firmware-agnostic** API for new drivers so the same code works under DT and ACPI, and so the driver can be probed from software nodes in tests:

| Prefer | Legacy OF-only equivalent |
|---|---|
| `device_property_present()` | `of_property_read_bool()` |
| `device_property_read_u32()` / `_u32_array()` | `of_property_read_u32()` / `_u32_array()` |
| `device_property_read_string()` / `_string_array()` | `of_property_read_string()` / `_string_array()` |
| `device_property_count_u32()` | `of_property_count_elements_of_size()` |
| `fwnode_property_*()` (when you hold an fwnode, not a device) | `of_*` on a `device_node` |
| `device_get_match_data()` | `of_device_get_match_data()` |

Return conventions are consistent and worth matching on: `0` on success, `-EINVAL` if the property does not exist, `-ENODATA` if it exists but is empty, `-EOVERFLOW` if the data is shorter than requested, `-EILSEQ` for a non-NUL-terminated string. Treat "property absent" (`-EINVAL`) as a normal path for optional properties and use a default; treat malformed data as a hard error.

For variable-length integer lists, `of_property_read_variable_u32_array(np, name, out, min, max)` returns the **number of elements read**, which avoids a separate count call. String reads hand back pointers into the DT blob, not copies — do not free them and do not assume they outlive an overlay removal; copy with `devm_kstrdup()` if you need ownership.

`of_parse_phandle(np, "list-name", index)` resolves one phandle and **returns a node with an incremented refcount**. `of_parse_phandle_with_args()` additionally decodes the `#*-cells` specifier. In almost all cases you do not want either: use the subsystem consumer API (`devm_clk_get`, `devm_reset_control_get`, `devm_gpiod_get`, `devm_regulator_get`, `dma_request_chan`, `devm_nvmem_cell_get`), which parses the phandle, handles `-EPROBE_DEFER`, and manages lifetimes for you.

## Child nodes and the refcount rule

Every `device_node` lookup that returns a node takes a reference, and you must drop it with `of_node_put()`.

```c
struct device_node *child;

for_each_available_child_of_node(dev->of_node, child) {
	u32 idx;
	if (of_property_read_u32(child, "reg", &idx)) {
		of_node_put(child);          /* early exit: drop it yourself */
		return -EINVAL;
	}
}
```
The iterator macros release the previous node on each step and on normal loop exit — but **not** when you `break`, `goto` or `return` out of the body. That leak is the single most common DT bug in review. `of_get_child_by_name()` likewise returns a referenced node.

Recent kernels add scoped variants (`for_each_available_child_of_node_scoped()`, `for_each_child_of_node_scoped()`, and `device_for_each_child_node_scoped()` on the fwnode side) that use a cleanup attribute so the reference is dropped automatically on any exit path. They are a recent addition — verify availability against your kernel version before using them in BSP code.

Prefer `for_each_available_child_of_node*` over `for_each_child_of_node*`: the former skips children whose `status` is not okay, which is nearly always what you want.

## Resources

```c
base = devm_platform_ioremap_resource(pdev, 0);          /* get + request + map */
if (IS_ERR(base))
	return PTR_ERR(base);

irq = platform_get_irq(pdev, 0);                          /* or _byname() */
if (irq < 0)
	return irq;                                       /* may be -EPROBE_DEFER */
```
Use `platform_get_irq()` / `platform_get_irq_byname()`, never `platform_get_resource(pdev, IORESOURCE_IRQ, n)`: with DT the interrupt may not be mapped into a Linux virq yet, and `platform_get_irq()` performs that mapping. It also returns a proper negative errno — including `-EPROBE_DEFER` when the interrupt controller has not probed. `platform_get_resource()` remains correct for `IORESOURCE_MEM`. There is also `platform_get_irq_optional()` for genuinely optional lines (it does not log when absent).

`devm_platform_ioremap_resource_byname()` is the named counterpart. Indices for a given resource type follow declaration order in `reg`/`interrupts`; use the `_byname` forms as soon as there are two.

---

# Part 3 — The device model

## bus / device / driver

Three structures carry the model:

- `struct bus_type` — the matcher. Holds `.name` (appears as `/sys/bus/<name>`), `.match()`, `.probe()`, and the default attribute groups `.bus_groups`, `.dev_groups`, `.drv_groups`. Each bus keeps two lists: devices on it and drivers registered with it.
- `struct device_driver` — `.name`, `.bus`, `.owner`, `.of_match_table`, `.acpi_match_table`, `.probe`, `.remove`, `.shutdown`, `.pm`, `.groups`.
- `struct device` — `.parent` (builds the topology; for a device on a bus this is the controller), `.bus`, `.driver`, `.of_node`, `.fwnode`, `.kobj`, `.platform_data`, `.driver_data`, `.release`.

You rarely touch these directly: each bus embeds them in `struct platform_device`/`platform_driver`, `struct i2c_client`/`i2c_driver`, `struct spi_device`/`spi_driver`, and so on, and provides `{bus}_register_driver()` wrappers over `driver_register()` plus `module_{bus}_driver()` to collapse module init/exit to one line. Not every bus provides the macro — check before using it.

Use `dev_get_drvdata()`/`dev_set_drvdata()` (or the bus accessors `i2c_get_clientdata()`, `spi_get_drvdata()`, `platform_get_drvdata()`) for `.driver_data`. `.platform_data` is the legacy board-file channel; with DT it stays NULL, and checking whether `of_node` or `platform_data` is set tells you how the device was instantiated.

**Version note:** in 6.x, bus types were constified — `device_driver.bus` and friends are `const struct bus_type *`, and `struct bus_type` instances are `const`. `device_driver.remove` returned `int` historically and returns `void` in current kernels; `platform_driver` went `remove` (int) → `remove_new` (void) → `remove` (void) with `remove_new` dropped. Check what your tree expects rather than copying an old example.

## Match → probe flow

1. A device is registered (`device_register()` → `device_add()`), or a driver is registered (`driver_register()`).
2. The core iterates the other list on that bus (`bus_for_each_drv()` / `bus_for_each_dev()`) and calls `bus->match(dev, drv)`.
3. A typical `match` tries, in order: `driver_override`, OF match against `of_match_table`, ACPI match, the bus `id_table`, and finally a plain name comparison. OF match wins first — which is why a DT-instantiated device binds by `compatible` even if an `id_table` entry would also match.
4. On a hit the core calls `bus->probe()`, which allocates/sets up the bus-specific device state and calls `driver->probe()`.

Binding is the association of one device with one driver. A driver's probe runs once per matching device, so probe must keep **all** per-instance state in a driver-private struct, never in statics.

## Deferred probe

Returning `-EPROBE_DEFER` from probe tells the core "my supplier is not ready; retry me later". Return it when a resource getter returns it — a regulator, clock, GPIO, reset, PHY, DMA channel or IRQ whose provider has not probed yet.

Rules that matter:
- **Propagate it unchanged.** Collapsing `-EPROBE_DEFER` into `-ENODEV` or `-EINVAL` turns a transient ordering problem into a permanent probe failure that looks like a hardware fault.
- **Do not log it as an error.** Deferral happens many times during boot; an unconditional `dev_err()` floods the console.
- Undo everything before returning. Probe will be called again from scratch; `devm_` allocations unwind automatically, non-managed ones do not.
- Deferral works per-driver attempt, not per-resource; the core re-runs probe when new drivers register.

The modern idiom handles both the logging and the return value:
```c
clk = devm_clk_get(dev, "core");
if (IS_ERR(clk))
	return dev_err_probe(dev, PTR_ERR(clk), "failed to get core clock\n");
```
`dev_err_probe()` logs at error level for real failures, logs at debug level (and records the reason) for `-EPROBE_DEFER`, and returns the error so it propagates. Available since ~5.9/5.10 — verify in older BSP trees.

Diagnose stuck deferrals with `/sys/kernel/debug/devices_deferred` (needs debugfs mounted): it lists devices still waiting and, with `dev_err_probe()` in use, the reason. `initcall_debug` on the kernel command line plus dmesg shows the probe order.

## modalias, uevent, module autoloading

A driver exposes the devices it supports through `MODULE_DEVICE_TABLE(of, foo_of_match)` (and a second one for the bus-native table, e.g. `MODULE_DEVICE_TABLE(i2c, …)`). At build time this is extracted into `/lib/modules/<ver>/modules.alias` as entries like `alias of:N*T*Cvendor,foo-a* foo_driver`.

At runtime the bus emits a uevent over netlink carrying the device's modalias string; udev matches it against `modules.alias` and `modprobe`s the module; the device is then probed. Without `MODULE_DEVICE_TABLE`, a module-built driver simply never loads on its own and the matching loop never gets a chance to run — a classic "my driver works when I insmod it manually" bug. Check `/sys/devices/.../modalias` and `/sys/class/.../uevent` when autoload fails.

## Manual bind/unbind

Every bus exposes `bind` and `unbind` under `/sys/bus/<bus>/drivers/<driver>/`:
```sh
echo 2-0068 > /sys/bus/i2c/drivers/rtc-pcf8523/unbind
echo 2-0068 > /sys/bus/i2c/drivers/rtc-pcf8523/bind
```
The token is the device name as it appears in `/sys/bus/<bus>/devices/`. This re-runs remove/probe without unloading the module and is the fastest way to iterate on probe-path changes on a running target. `driver_override` (where the bus supports it) forces a specific driver onto a device.

---

# Part 4 — kobject and sysfs

## kobject / kset / ktype and release()

`struct kobject` is the reference-counted object behind every sysfs directory. Key fields: `name` (directory name), `parent` (where the directory lands; NULL → directly under `/sys`), `kref`, `ktype`, `kset`.

- `struct kobj_type` defines behaviour: `release()`, `sysfs_ops` (the show/store dispatch), and the default attributes. **Version note:** `default_attrs` was replaced by `default_groups` (an `attribute_group **`); current kernels only have `default_groups`. Verify which your tree uses.
- `struct kset` groups related kobjects and is itself a kobject, so it also owns a directory. A kobject with `.kset` set and no `.parent` lands under the kset's directory.

Lifecycle: `kobject_init()` + `kobject_add()`, or the combined `kobject_init_and_add()`, or `kobject_create_and_add()` (which uses the kernel's `dynamic_kobj_ktype`). Reference count starts at 1. Wrap use in `kobject_get()`/`kobject_put()`. Never call `kobject_release()` yourself — `kobject_put()` calls it when the count hits zero.

**The release callback is mandatory and must free the containing structure.** A kobject embedded in a larger struct is the normal case, so `release()` does `container_of()` and `kfree()`s the outer object. Omitting it makes the kernel warn loudly, and freeing the containing struct anywhere else is a use-after-free: the kobject may still be referenced by an open sysfs file long after your remove() ran. The object's lifetime is the kobject's lifetime, not the driver's.

Two consequences in practice: do not free a kobject-bearing struct in `remove()`, and do not put a kobject in `devm_`-managed memory.

## Attributes the right way

An attribute is one sysfs file. The low-level `struct attribute` (name, mode) is always embedded in a framework-specific wrapper that supplies typed show/store: `struct kobj_attribute`, `struct device_attribute`, `struct driver_attribute`, `struct bus_attribute`, `struct class_attribute`.

Declaration macros and the variable names they produce:

| Macro | Variable | Expects |
|---|---|---|
| `DEVICE_ATTR_RO(foo)` | `dev_attr_foo` | `foo_show()`, mode 0444 |
| `DEVICE_ATTR_RW(foo)` | `dev_attr_foo` | `foo_show()`, `foo_store()`, mode 0644 |
| `DEVICE_ATTR_WO(foo)` | `dev_attr_foo` | `foo_store()`, mode 0200 |
| `DEVICE_ATTR(foo, mode, show, store)` | `dev_attr_foo` | arbitrary function names |
| `DRIVER_ATTR_RW` / `BUS_ATTR_RW` / `CLASS_ATTR_RW` | `driver_attr_foo` / `bus_attr_foo` / `class_attr_foo` | same `_show`/`_store` convention |

Group them and let the core create them:
```c
static DEVICE_ATTR_RW(threshold);
static DEVICE_ATTR_RO(temperature);

static struct attribute *foo_attrs[] = {
	&dev_attr_threshold.attr,
	&dev_attr_temperature.attr,
	NULL,
};
ATTRIBUTE_GROUPS(foo);          /* defines foo_groups */
```
Then attach `foo_groups` to `driver.dev_groups` (platform/i2c/spi drivers have this), to `bus_type.dev_groups`, to `class.dev_groups`, or pass it to `device_create_with_groups()`/`devm_device_add_group()`.

**Why this matters:** attributes attached through a `*_groups` field are created by the core *before* it emits `KOBJ_ADD`. Calling `device_create_file()` from probe creates them *after* the uevent, so udev rules and user-space code that react to the add event can see the device without its attributes — an intermittent, machine-speed-dependent failure. `device_create_file()` is still correct for attributes whose existence is only decided at runtime, but the default answer is a group.

Binary attributes (`struct bin_attribute`, `BIN_ATTR_RO/WO/RW`, `sysfs_create_bin_file()`, `bin_attrs` in a group) exist for opaque pass-through data — firmware images, EEPROM contents, PCI config space. They support `read`/`write` with an offset and optional `mmap`. Data larger than `PAGE_SIZE` arrives in page-sized chunks and sysfs gives no end-of-transfer signal, so a binary attribute that reassembles a blob must detect completion itself (size field, header, magic).

## show/store conventions

```c
static ssize_t threshold_show(struct device *dev,
			      struct device_attribute *attr, char *buf)
{
	struct foo *f = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%u\n", f->threshold);
}

static ssize_t threshold_store(struct device *dev,
			       struct device_attribute *attr,
			       const char *buf, size_t count)
{
	struct foo *f = dev_get_drvdata(dev);
	u32 val;
	int ret;

	ret = kstrtou32(buf, 0, &val);
	if (ret)
		return ret;
	if (val > FOO_MAX)
		return -EINVAL;

	f->threshold = val;
	return count;               /* consumed the whole buffer */
}
```
Conventions:
- `buf` for show is exactly one page. **Use `sysfs_emit()` / `sysfs_emit_at()`, not `sprintf`/`snprintf`/`scnprintf`** — they know the PAGE_SIZE bound and the required page alignment of `buf`. This is the current requirement for new code (`sysfs_emit()` landed in 5.10); older drivers you will read still use `scnprintf()`, and plain `sprintf()` in a show handler is a bug waiting for a long value.
- show returns bytes written or a negative errno. store returns `count` on success (returning less causes the write to be retried) or a negative errno.
- **One value per file.** Human-readable text, a trailing newline, no tables, no key=value dumps. If you have structured data, that is several attributes — or debugfs, which has no such rule and no ABI promise.
- Parse with the `kstrto*()` family, validate range, and reject bad input with `-EINVAL` rather than clamping silently.
- show/store can sleep and run concurrently with everything else; take the same lock the rest of the driver uses. They can also race with removal — hence the kobject refcount rules above.
- Use the typed wrapper's `attr` argument to share one handler across several attributes (`strcmp(attr->attr.name, ...)`), or `container_of()` to reach a richer per-attribute struct.

## is_visible, notify, ABI stability

`attribute_group.is_visible(kobj, attr, n)` is called once per attribute at creation time and returns the effective mode, or 0 to omit the file entirely. Use it for attributes that only apply to some hardware variants — it is cleaner than two groups and keeps the "file absent means unsupported" contract. `is_bin_visible()` is the binary counterpart.

For an attribute user space should wait on rather than poll:
```c
sysfs_notify(&dev->kobj, NULL, "alarm");     /* NULL = no subdirectory/group name */
```
User space opens the file, reads it once, then `poll()`/`select()`s on `POLLPRI | POLLERR`; on wake it must `lseek()` to 0 and re-read. This is the standard edge/alarm mechanism (the same one GPIO sysfs and hwmon alarms used). `sysfs_notify_dirent()` is the cheaper form when you cache the `kernfs_node`.

Everything in sysfs is **user-space ABI**. Once a file name, its units, or its format ships, it cannot change: scripts, udev rules and libraries depend on it. Document new attributes in `Documentation/ABI/testing/sysfs-*` (promoted to `stable/` once settled) with one stanza per file giving What/Date/KernelVersion/Contact/Description. If you are not ready to commit to an interface, put it in debugfs instead, which is explicitly unstable and absent on production configs.

Orientation in `/sys`: `devices/` is the real topology; `bus/` and `class/` are views made of symlinks into it; `dev/` indexes by major:minor; `firmware/devicetree/` is the live DT; `module/` and `power/` are self-explanatory. `sysfs_create_link()` makes those cross-links — note that links persist until explicitly removed, so remove yours when the device leaves.

---

## Pitfalls

| Symptom | Cause |
|---|---|
| Driver never probes, no error anywhere | Node `status` not `"okay"`, DTB not rebuilt/not the one booted, or `compatible` typo. Check `/proc/device-tree`. |
| Probes only after manual `insmod` | Missing `MODULE_DEVICE_TABLE(of, …)`, so no `modules.alias` entry and no autoload. |
| Random probe failures that disappear on retry | `-EPROBE_DEFER` swallowed or remapped to another errno. Propagate it; use `dev_err_probe()`. |
| Boot hangs with devices missing | Circular supplier dependency; inspect `/sys/kernel/debug/devices_deferred`. |
| Memory leak growing with DT rescans / overlay cycles | `of_node_put()` missing on an early `break`/`return` out of a `for_each_*_of_node` loop, or on `of_parse_phandle()`/`of_get_child_by_name()` results. |
| udev rule sometimes misses attributes | `device_create_file()` in probe races `KOBJ_ADD`; move the attributes into `.dev_groups` via `ATTRIBUTE_GROUPS`. |
| Oops after module unload / device removal | kobject `release()` missing, or the containing struct freed in `remove()` instead of in `release()`. |
| Truncated or corrupt sysfs reads | `sprintf()` in a show handler exceeding one page; use `sysfs_emit()`. |
| Wrong register window / garbage reads | `reg` interpreted without the parent's `#address-cells`/`#size-cells` (classic on 64-bit SoCs where both are 2). |
| IRQ is 0 or probe fails on interrupts | `platform_get_resource(IORESOURCE_IRQ)` used instead of `platform_get_irq()`, so the virq was never mapped. |
| Overlay build fails on undefined label | Base tree and overlay not both compiled with `dtc -@`. |
| Upstream submission rejected | Binding written as `.txt`, or `make dt_binding_check` / `make dtbs_check` not clean. |

Sources: Linux Device Driver Development, ch 5 (device tree), ch 6 (devices, drivers, platform abstraction), ch 14 (Linux device model).
