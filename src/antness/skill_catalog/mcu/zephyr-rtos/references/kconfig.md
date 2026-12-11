# Kconfig in Zephyr

## Contents
- [Role](#role)
- [Where configuration comes from, and in what order](#where-configuration-comes-from-and-in-what-order)
- [Reading the result](#reading-the-result)
- [Using symbols from C](#using-symbols-from-c)
- [Using symbols from CMake](#using-symbols-from-cmake)
- [Defining application symbols](#defining-application-symbols)
- [menuconfig / guiconfig workflow](#menuconfig--guiconfig-workflow)
- [Making configuration persistent](#making-configuration-persistent)
- [Build variants](#build-variants)
- [Debugging "my symbol isn't set"](#debugging-my-symbol-isnt-set)
- [Symbols worth knowing](#symbols-worth-knowing)
- [Pitfalls](#pitfalls)

## Role

Kconfig decides **which software is compiled into the image**: subsystems, driver classes,
kernel features, buffer sizes, log levels, stack sizes. It does *not* describe hardware — that is
devicetree's job. "Should the I2C subsystem exist?" is Kconfig. "Which pins is I2C1 on, and at
what speed?" is devicetree.

Everything is resolved at configure time. A disabled feature is not merely bypassed at runtime;
its code is never compiled or linked. This is why disabling debug logging genuinely shrinks the
image rather than only quieting the console.

## Where configuration comes from, and in what order

```
board <board>_defconfig        (and SoC/arch defconfigs)
        ↓
prj.conf                       (application baseline)
        ↓
boards/<board>.conf            (auto-detected if present in the app)
        ↓
extra fragments                (EXTRA_CONF_FILE, Kconfig fragments from sysbuild/snippets)
        ↓
dependency + default resolution
        ↓
build/zephyr/.config  →  build/zephyr/include/generated/zephyr/autoconf.h
```

Later inputs override earlier ones — **but** `select`, `depends on` and `range` constraints can
still force a different final value. The merge sequence is printed in the build log:

```
Parsing …/zephyr/Kconfig
Loaded configuration '…/<board>_defconfig'
Merged configuration '…/prj.conf'
Merged configuration '…/boards/<board>.conf'
Configuration saved to '…/build/zephyr/.config'
```

Read that block when precedence is in doubt — it names every file that actually contributed.

`boards/<board>.conf` needs no registration: if the file exists in the application and the board
name matches, it is merged. Keep it strictly for board policy (console UART choice, clock
settings, flash layout), not for application features.

## Reading the result

```bash
grep CONFIG_LOG build/zephyr/.config
```

Three possible states:

| In `.config` | Meaning |
|---|---|
| `CONFIG_X=y` / `=42` / `="str"` | enabled with that value |
| `# CONFIG_X is not set` | the symbol exists but is `n` |
| absent entirely | the symbol is not visible — a `depends on` is unmet, or the Kconfig file defining it was never sourced |

The third case is the one people misread. An absent symbol usually means the module/driver that
defines it is not part of this build at all.

## Using symbols from C

`autoconf.h` turns enabled symbols into macros:

```c
#define CONFIG_LOG 1
#define CONFIG_LOG_DEFAULT_LEVEL 3
```

A disabled bool symbol is **not defined at all**. Consequences:

```c
#if defined(CONFIG_LOG)          /* fine */
#if IS_ENABLED(CONFIG_LOG)       /* fine, and usable in normal expressions */
if (IS_ENABLED(CONFIG_LOG)) { }  /* preferred: type-checked, dead code eliminated */
if (CONFIG_LOG) { }              /* BROKEN when disabled: expands to `if ()` */
```

`IS_ENABLED()` always yields literal `1` or `0`, so the branch compiles either way and the
optimizer removes the dead side. Prefer it over `#ifdef` walls: the disabled branch still gets
type-checked, which catches bit-rot in rarely built configurations.

Related helpers: `IS_ENABLED`, `COND_CODE_1`/`COND_CODE_0`, `UTIL_OR`, and for integer symbols
just use them directly (`K_MSEC(CONFIG_MY_PERIOD_MS)`).

## Using symbols from CMake

Kconfig symbols are exported to CMake at configure time:

```cmake
zephyr_sources_ifdef(CONFIG_TOTO toto.c)
zephyr_include_directories_ifdef(CONFIG_TOTO include)
add_subdirectory_ifdef(CONFIG_TOTO toto)      # excludes the whole directory

if(CONFIG_TOTO)
  message(STATUS "toto enabled")
endif()
```

Use `zephyr_sources_ifdef()` for file granularity and `add_subdirectory_ifdef()` to drop an
entire optional component — the latter means the component's CMake is not even processed, so its
transitive dependencies disappear too.

## Defining application symbols

Put a `Kconfig` file at the application root (next to `CMakeLists.txt`):

```kconfig
mainmenu "My Application Configuration"

source "Kconfig.zephyr"      # MANDATORY: pulls in the whole Zephyr tree

menu "My Application Options"

config MYAPP_FEATURE
	bool "Enable the widget feature"
	default n
	help
	  Compiles in the widget subsystem and its shell commands.

config MYAPP_SAMPLE_PERIOD_MS
	int "Sampling period in milliseconds"
	default 1000
	range 10 60000
	depends on MYAPP_FEATURE

choice
	prompt "Widget transport"
	default MYAPP_TRANSPORT_UART
	depends on MYAPP_FEATURE

config MYAPP_TRANSPORT_UART
	bool "UART"
	select SERIAL

config MYAPP_TRANSPORT_BLE
	bool "Bluetooth"
	select BT

endchoice

endmenu
```

Then set values in `prj.conf` exactly like Zephyr's own symbols:

```
CONFIG_MYAPP_FEATURE=y
CONFIG_MYAPP_SAMPLE_PERIOD_MS=250
```

Conventions worth following:

- Prefix application symbols (`MYAPP_`) so they cannot collide with upstream names.
- `depends on` expresses "this option is meaningless without X"; `select` *forces* X on.
  Prefer `depends on` — `select` bypasses X's own dependencies and is a classic source of
  unsatisfiable configurations.
- Always write `help` text. It is what menuconfig shows and what the next engineer reads.
- A new `Kconfig` file requires a **pristine build** to be picked up.
- Never add application symbols to Zephyr's own Kconfig files; it makes every upgrade a merge.

For modules, the `Kconfig` referenced by `zephyr/module.yml` is sourced automatically into the
tree, so module symbols appear in menuconfig without any app-side change.

## menuconfig / guiconfig workflow

```bash
west build -t menuconfig     # terminal UI
west build -t guiconfig      # same, with a mouse
west build -t hardenconfig   # report settings that weaken a production build
```

menuconfig keys: arrows navigate, `Enter` opens, `Space`/`Y`/`N` toggle, `/` searches, `?` shows
help and — crucially — the symbol's dependencies and reverse dependencies, `D` saves a *minimal*
config, `Q` saves and quits.

A symbol that cannot be toggled has unsatisfied dependencies. `?` tells you exactly which.

The productive discovery loop:

1. Save a minimal config (`D`) of the current state.
2. Interactively enable the feature you want.
3. Save a minimal config again.
4. `diff` the two files.
5. Copy only the differing lines into `prj.conf`.

A minimal config contains only symbols whose value differs from their default, which is exactly
what belongs in version control. Copying the whole `.config` into `prj.conf` is a mistake: it
freezes hundreds of defaults and breaks the moment you change board or Zephyr version.

## Making configuration persistent

Interactive tools write **only** `build/zephyr/.config`. A pristine rebuild discards it. Persist
in one of:

| File | Scope |
|---|---|
| `prj.conf` | the application, all boards — the primary location |
| `boards/<board>.conf` | one board only, auto-detected |
| a fragment + `EXTRA_CONF_FILE` | a build variant or an optional feature set |
| `<board>_defconfig` (in a board port) | the board's own baseline |

```cmake
# before find_package(Zephyr ...) — otherwise silently ignored
set(EXTRA_CONF_FILE ${CMAKE_CURRENT_SOURCE_DIR}/variants/debug.conf)
```

or per-invocation:

```bash
west build -b <board> app -- -DEXTRA_CONF_FILE="debug.conf;tracing.conf"
```

## Build variants

A clean pattern for debug/release/test variants:

```
my_app/
├── prj.conf                 # common baseline
└── variants/
    ├── debug.conf           # CONFIG_LOG_DEFAULT_LEVEL=4, CONFIG_SHELL=y, CONFIG_ASSERT=y
    ├── release.conf         # logging trimmed, shell off, optimizations on
    └── test.conf
```

Release-hygiene symbols to check explicitly:

- `CONFIG_SHELL=n`, `CONFIG_TRACING=n`
- `CONFIG_LOG_DEFAULT_LEVEL` lowered (or `CONFIG_LOG=n`)
- `CONFIG_ASSERT=n` (but understand what you lose), `CONFIG_NO_OPTIMIZATIONS=n`
- `CONFIG_TEST_RANDOM_GENERATOR=n` — this one is a security bug if it ships
- `CONFIG_THREAD_NAME`, `CONFIG_DEBUG_THREAD_INFO`, `CONFIG_THREAD_ANALYZER` off
- run `west build -t hardenconfig` and review each finding

## Debugging "my symbol isn't set"

1. `grep` it in `build/zephyr/.config`. Absent vs. `is not set` are different diagnoses (see
   above).
2. Open menuconfig, `/`-search the symbol, press `?`: read *Depends on* and *Selected by*.
3. If it depends on a driver class, that class usually also needs a devicetree node with
   `status = "okay"` — several driver symbols have `depends on DT_HAS_<compat>_ENABLED`.
   This is the most common cause of "I set `CONFIG_FOO=y` and it stayed off".
4. Check you didn't misspell it; Kconfig does **not** error on unknown symbols in `prj.conf` by
   default — it warns. Read the configure-time warnings.
5. Rebuild pristine.

## Symbols worth knowing

| Symbol | Purpose |
|---|---|
| `CONFIG_MULTITHREADING` | can be `n` for tiny single-thread images |
| `CONFIG_MAIN_STACK_SIZE` | main thread stack — raise when enabling big subsystems |
| `CONFIG_SYSTEM_WORKQUEUE_STACK_SIZE` / `_PRIORITY` | system workqueue tuning |
| `CONFIG_ISR_STACK_SIZE`, `CONFIG_IDLE_STACK_SIZE` | kernel stacks |
| `CONFIG_NUM_PREEMPT_PRIORITIES`, `CONFIG_NUM_COOP_PRIORITIES` | priority range |
| `CONFIG_TIMESLICING`, `CONFIG_TIMESLICE_SIZE` | round-robin among equal priorities |
| `CONFIG_SYS_CLOCK_TICKS_PER_SEC` | tick rate; bounds timeout resolution |
| `CONFIG_HEAP_MEM_POOL_SIZE` | enables `k_malloc`/`k_free` |
| `CONFIG_LOG`, `CONFIG_LOG_DEFAULT_LEVEL`, `CONFIG_LOG_MODE_*` | logging |
| `CONFIG_SHELL`, `CONFIG_SHELL_BACKEND_SERIAL` | shell |
| `CONFIG_GPIO`, `CONFIG_ADC`, `CONFIG_I2C`, `CONFIG_SPI`, `CONFIG_SENSOR` | driver classes |
| `CONFIG_USERSPACE` | privilege separation |
| `CONFIG_ASSERT`, `CONFIG_HW_STACK_PROTECTION`, `CONFIG_STACK_SENTINEL` | safety nets |
| `CONFIG_THREAD_ANALYZER`, `CONFIG_INIT_STACKS` | stack usage measurement |
| `CONFIG_BOARD`, `CONFIG_SOC` | string symbols identifying the target |

## Pitfalls

- **Interactive changes are not persistent.** Always copy back into `prj.conf` / a fragment.
- **`EXTRA_CONF_FILE` after `find_package(Zephyr)`** is silently ignored.
- **Copying the whole `.config` into `prj.conf`.** Use the minimal-config diff instead.
- **Over-using `select`.** It forces a symbol on regardless of its own dependencies and produces
  circular or invalid configurations. Reach for `depends on` first.
- **Missing `source "Kconfig.zephyr"`** in an application `Kconfig` — the entire Zephyr
  configuration tree vanishes and the build fails in confusing ways.
- **Forgetting a pristine build** after adding/renaming a `Kconfig` file or a fragment.
- **Using Kconfig for hardware details.** Pin numbers, addresses and bus speeds belong in
  devicetree. A `CONFIG_MYAPP_LED_PIN=5` in a code review is a design smell.
- **Assuming a symbol exists on all boards.** `#if defined(CONFIG_X)` guards keep code portable;
  `CONFIG_X` referenced unconditionally in C breaks on boards where it is unset.
