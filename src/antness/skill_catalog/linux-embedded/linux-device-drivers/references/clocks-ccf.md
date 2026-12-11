# The Common Clock Framework (CCF)

Consuming clocks in a device driver, and writing a clock provider for an SoC clock controller.

## Contents
- [Consumer side](#consumer-side)
- [prepare vs enable](#prepare-vs-enable)
- [Rate control and the propagation trap](#rate-control-and-the-propagation-trap)
- [Device tree consumer binding](#device-tree-consumer-binding)
- [Provider side: clk vs clk_hw](#provider-side-clk-vs-clk_hw)
- [Basic clock types you get for free](#basic-clock-types-you-get-for-free)
- [struct clk_ops](#struct-clk_ops)
- [Registering the provider](#registering-the-provider)
- [clk_disable_unused and critical clocks](#clk_disable_unused-and-critical-clocks)
- [Debugging](#debugging)
- [Pitfalls](#pitfalls)

## Consumer side

Nearly every driver author only needs this half.

```c
st->clk = devm_clk_get(dev, "ipg");         /* name matches clock-names in DT */
if (IS_ERR(st->clk))
        return dev_err_probe(dev, PTR_ERR(st->clk), "no ipg clock\n");

ret = clk_prepare_enable(st->clk);
if (ret)
        return ret;
/* ...and clk_disable_unprepare() on every error path and in remove */
```

| Helper | Use |
|---|---|
| `devm_clk_get(dev, con_id)` | Required clock; `con_id` NULL means the first/only clock |
| `devm_clk_get_optional()` | Returns `NULL` (not an error) when the clock is absent — use it for clocks that only exist on some SoC variants, and note that all `clk_*` calls accept `NULL` silently |
| `devm_clk_get_enabled()` | Get + `clk_prepare_enable()` + automatic disable/unprepare on device teardown. Removes most of the error-path boilerplate. Added around 5.17 — verify against your tree |
| `devm_clk_get_optional_enabled()` | The combination of the two above |
| `devm_clk_bulk_get()` / `clk_bulk_prepare_enable()` | A device with several clocks; handles the partial-failure unwind for you |

Prefer the `_enabled` variants in new code: the classic bug is enabling a clock in probe and
forgetting `clk_disable_unprepare()` on one error branch, which leaves the clock refcount
permanently raised.

## prepare vs enable

The split exists because some clocks need a sleeping operation to come up (PLL lock delay, a
clock behind an I2C PMIC) and some must be gateable from atomic context.

| Call | Context | Does |
|---|---|---|
| `clk_prepare()` | process only, may sleep | PLL power-up, bus transaction, lock wait |
| `clk_enable()` | may be called with IRQs off, must not sleep | flip a gate bit |
| `clk_prepare_enable()` | process only | both, the normal driver call |

If you need to gate a clock from an interrupt handler, `clk_prepare()` it once in probe and
call bare `clk_enable()`/`clk_disable()` in the fast path. Calling `clk_prepare_enable()`
from atomic context is a `might_sleep()` splat (visible only with `CONFIG_DEBUG_ATOMIC_SLEEP`,
so it can hide for a long time).

Both are reference counted. Unbalanced calls either leave the clock on forever or gate it
while another consumer still needs it.

## Rate control and the propagation trap

```c
rate = clk_round_rate(clk, wanted);   /* what you would actually get */
ret  = clk_set_rate(clk, wanted);
actual = clk_get_rate(clk);           /* always re-read; never assume */
```

`clk_set_rate()` on a clock whose `CLK_SET_RATE_PARENT` flag is set will walk up and change
the **parent's** rate — which changes the rate of every sibling hanging off that parent. This
is the real-world cause of "configuring the display pixel clock broke my UART baud rate" and
"enabling the camera changed the audio sample rate". Before calling `clk_set_rate()` on a
shared SoC clock, look at `clk_summary` and know who else is on that parent.

Related:
- `clk_set_parent()` — switch a mux.
- `clk_notifier_register()` — get `PRE_RATE_CHANGE` / `POST_RATE_CHANGE` / `ABORT_RATE_CHANGE`
  callbacks so your driver can re-derive dividers when a parent moves.
- `clk_get_rate()` is a cached value unless the provider sets `CLK_GET_RATE_NOCACHE`; it is
  the framework's idea of the rate, which can differ from the silicon if firmware changed it
  behind the kernel's back.

## Device tree consumer binding

```dts
&uart1 {
        clocks = <&clks IMX8MM_CLK_UART1_ROOT>, <&clks IMX8MM_CLK_UART1_ROOT>;
        clock-names = "ipg", "per";
        assigned-clocks = <&clks IMX8MM_CLK_UART1>;
        assigned-clock-parents = <&clks IMX8MM_SYS_PLL1_80M>;
        assigned-clock-rates = <80000000>;
};
```

The ID constants come from a `include/dt-bindings/clock/<soc>.h` header shared by the DTS and
the provider driver — never open-code the numbers.

`assigned-clock-*` is applied by the driver core **before** probe, which is the right place to
express board-level parent/rate choices. Prefer it over `clk_set_parent()`/`clk_set_rate()`
calls scattered through drivers.

## Provider side: clk vs clk_hw

- `struct clk_hw` is the **provider's** handle to a clock, embedded in your private struct.
- `struct clk` is a **per-consumer** cookie returned by `clk_get()`.

New provider code uses the `clk_hw` API throughout (`clk_hw_register_*`,
`devm_clk_hw_register`, `clk_hw_get_rate`, `clk_hw_get_parent`). The older `clk_register_*`
functions returning `struct clk *` still exist but blur the two roles; `__clk_get_hw()` and
`clk_hw->clk` bridge them when you must.

```c
struct my_clk { struct clk_hw hw; void __iomem *reg; };
#define to_my_clk(_hw) container_of(_hw, struct my_clk, hw)

static const struct clk_init_data init = {
        .name = "my_pll",
        .ops = &my_pll_ops,
        .parent_data = (const struct clk_parent_data[]){ { .fw_name = "osc" } },
        .num_parents = 1,
        .flags = CLK_SET_RATE_PARENT,
};
c->hw.init = &init;
ret = devm_clk_hw_register(dev, &c->hw);
```

`parent_names` (array of strings) is the legacy way of declaring parents. `parent_data`
(`.fw_name` for the DT `clock-names` entry, `.name` for a global name) and `parent_hws`
(direct pointers, for clocks registered by the same driver) are preferred in new drivers —
they avoid global-namespace string matching. Verify which forms your kernel supports.

### Important init flags

| Flag | Effect |
|---|---|
| `CLK_SET_RATE_PARENT` | `set_rate` may ask the parent to change instead of (or as well as) dividing |
| `CLK_SET_RATE_GATE` | Rate may only change while the clock is gated |
| `CLK_SET_PARENT_GATE` | Parent may only change while gated |
| `CLK_IS_CRITICAL` | Core keeps it enabled; use for clocks whose gating hangs the SoC (DDR, main bus) |
| `CLK_IGNORE_UNUSED` | Exempt from `clk_disable_unused()` — a band-aid, see below |
| `CLK_GET_RATE_NOCACHE` | Always call `recalc_rate` instead of using the cached value |
| `CLK_OPS_PARENT_ENABLE` | Core enables the parent around ops that need it (common for muxes/dividers whose registers are only accessible when the parent runs) |

## Basic clock types you get for free

Assemble from these before writing custom ops:

| Helper | Models |
|---|---|
| `clk_hw_register_fixed_rate()` | A crystal or fixed input |
| `clk_hw_register_fixed_factor()` | A hardwired /2, ×3 |
| `clk_hw_register_gate()` | One enable bit |
| `clk_hw_register_divider()` / `_table()` | A divider field; flags `CLK_DIVIDER_ONE_BASED`, `_POWER_OF_TWO`, `_ALLOW_ZERO`, `_ROUND_CLOSEST` |
| `clk_hw_register_mux()` / `_table()` | A parent-select field |
| `clk_hw_register_composite()` | Mux + divider + gate sharing one register |

A typical SoC clock controller is 90% these primitives plus a handful of real PLL drivers.
Writing bespoke ops for a plain divider is the classic over-engineering in clock drivers.

## struct clk_ops

| Callback | Context | Notes |
|---|---|---|
| `prepare` / `unprepare` / `is_prepared` | may sleep | PLL lock, slow bus |
| `enable` / `disable` / `is_enabled` | must not sleep | register bit |
| `recalc_rate` | — | derive rate from parent rate + register state; must be side-effect free |
| `determine_rate` | — | **the modern rate negotiation callback**; can select a parent and report the achievable rate |
| `round_rate` | — | legacy predecessor of `determine_rate`; implement `determine_rate` in new drivers |
| `set_rate` | — | program the divider/PLL |
| `get_parent` / `set_parent` | — | mux |
| `init` / `terminate` | — | late setup / teardown |
| `debug_init` | — | extra debugfs entries |

Only implement what the hardware has. A gate-only clock needs `enable`/`disable`/`is_enabled`
and nothing else.

`is_enabled` matters more than it looks: without it the core cannot know the boot state and
may double-enable or wrongly gate a clock the bootloader left running.

## Registering the provider

```c
static struct clk_hw_onecell_data *data;   /* .num, .hws[] indexed by the dt-binding IDs */
...
of_clk_add_hw_provider(np, of_clk_hw_onecell_get, data);
```

- `#clock-cells = <1>` with `of_clk_hw_onecell_get` for a controller exposing many clocks.
- `#clock-cells = <0>` with `of_clk_hw_simple_get` for a single-clock node.
- `devm_of_clk_add_hw_provider()` handles removal.
- `CLK_OF_DECLARE()` / `CLK_OF_DECLARE_DRIVER()` registers very early clocks (timers, console
  UART) before the platform bus exists. Use it only when you genuinely must run before
  `platform_driver` probing.

Clocks whose parents are not yet registered become *orphans*; they attach automatically once
the parent appears. Consumers of an orphan get a clock with rate 0, which is a confusing
symptom — check `clk_summary` for an `orphan` section.

## clk_disable_unused and critical clocks

A `late_initcall` turns off every clock with a zero prepare/enable count. This is deliberate:
it catches drivers that rely on a clock the bootloader left on without calling `clk_get()`.

- Correct fix: the driver takes a proper reference.
- `CLK_IS_CRITICAL`: for clocks that must never be gated regardless of consumers (DDR, bus
  fabric, the clock feeding the running console).
- `CLK_IGNORE_UNUSED`: a bring-up band-aid. If it makes your driver work, you have a missing
  `clk_get()` somewhere.
- `clk_ignore_unused` on the kernel command line: a diagnostic, not a solution. If the symptom
  disappears with it, the problem is a missing clock reference.

## Debugging

`/sys/kernel/debug/clk/clk_summary` is the primary tool:

```
   clock              enable_cnt  prepare_cnt  protect_cnt  rate   accuracy  phase
   osc_24m                 1           1            0      24000000
      pll_audio            0           0            0     786432000
         sai1_clk          0           0            0      24576000
```

Read it as: is my clock present at all (provider probed?), is it parented where I expect,
is the rate what I asked for, and is `enable_cnt` non-zero (did my `clk_prepare_enable()`
actually run?). Also `clk_dump` for JSON, and per-clock directories with `clk_rate`,
`clk_flags`, `clk_parent`.

If the clock is missing entirely, the provider deferred or failed to probe — check
`/sys/kernel/debug/devices_deferred` and dmesg.

## Pitfalls

- Enabling in probe, missing `clk_disable_unprepare()` on one error path.
- `clk_prepare_enable()` from an interrupt handler.
- Calling `clk_set_rate()` while the clock is enabled on hardware that requires it gated
  (`CLK_SET_RATE_GATE` exists to make that a framework error rather than silent corruption).
- Assuming `clk_get_rate()` returns exactly what you requested — re-read and recompute
  dividers (baud rate, sample rate) from the actual value.
- `clk_set_rate()` on a shared parent, silently retuning other peripherals.
- Provider `recalc_rate` with side effects — the core calls it at unpredictable times.
- Registering a clock provider from a driver that probes after its consumers and not handling
  the resulting `-EPROBE_DEFER` on the consumer side.
- Gating a clock the console UART or DDR controller is using. The board goes silent with no
  oops; `CLK_IS_CRITICAL` exists for exactly this.

Sources: *Mastering Linux Device Driver Development*, chapter 4. This reference is an original domain-knowledge synthesis rather than a direct summary of that chapter; verify APIs and subsystem behavior against the target kernel.
