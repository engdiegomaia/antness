# West, workspaces and project structure

## Contents
- [What west is and is not](#what-west-is-and-is-not)
- [Workspace anatomy](#workspace-anatomy)
- [Application layouts](#application-layouts)
- [The manifest (`west.yml`)](#the-manifest-westyml)
- [Workspace topologies T1/T2/T3](#workspace-topologies-t1t2t3)
- [Modules](#modules)
- [The application CMakeLists.txt](#the-application-cmakeliststxt)
- [Build invocation and build directories](#build-invocation-and-build-directories)
- [Sysbuild and multi-image builds](#sysbuild-and-multi-image-builds)
- [Useful west commands](#useful-west-commands)
- [Environment and host setup](#environment-and-host-setup)
- [Pitfalls](#pitfalls)

## What west is and is not

West is a **meta-tool**: a multi-repository manager plus a thin command wrapper. It is *not* the
build system. The build is CMake + Ninja; `west build` only selects the board, locates the
application, and invokes CMake with the right environment.

Keeping that boundary clear matters when debugging: a failure in "generating a build system" is
CMake/Kconfig/devicetree; a failure in "building application" is the compiler/linker; a failure
before either is west/manifest/toolchain.

Building without west is technically possible (plain CMake with `ZEPHYR_BASE` and
`ZEPHYR_MODULES` set by hand) but you then own repository management manually. Rare in practice,
occasionally useful inside a larger corporate build system.

## Workspace anatomy

A workspace is a directory tree whose root contains `.west/`. Every west command walks *up* from
the current directory until it finds `.west/`, then operates relative to that root.

```
west-workspace/
├── .west/config          # marks the root; records manifest location + path
├── my_app/               # application + manifest repository (T2 topology)
│   ├── west.yml
│   ├── CMakeLists.txt
│   ├── prj.conf
│   ├── Kconfig           # optional: app-specific symbols
│   ├── boards/           # <board>.overlay and <board>.conf
│   ├── dts/bindings/     # custom bindings
│   └── src/
└── deps/                 # everything fetched by the manifest
    ├── zephyr/
    └── modules/
        ├── hal/...
        └── lib/...
```

Each entry fetched by the manifest is a **project** — an ordinary, independent git repository.
West never merges or rewrites them; it guarantees they exist at a known path and a known
revision. That is the whole value proposition: reproducibility. `west init` + `west update` on a
pinned manifest recreates a byte-identical dependency set.

## Application layouts

| Layout | Where the app lives | When to use |
|---|---|---|
| **Workspace application** | inside a west workspace, alongside `zephyr/` | the normal case for products |
| **Freestanding application** | anywhere on disk; found via `ZEPHYR_BASE` or an existing workspace | quick experiments, a second app reusing one workspace |
| **In-tree** (`zephyr/samples/...`) | inside the Zephyr repo | only for validating the toolchain; never for product code |

Minimal application:

```
my_app/
├── CMakeLists.txt
├── prj.conf
└── src/main.c
```

`prj.conf` must exist even if empty. `main()` runs on the automatically created *main thread*;
it is a weak symbol, so an application that does all its work from `SYS_INIT` callbacks and
statically defined threads may legitimately omit it.

Never copy application code into the Zephyr repository. It makes Zephyr upgrades a merge
exercise and breaks the licence story (Zephyr is Apache-2.0: your application on top can stay
proprietary, but modifications *to Zephyr's own files* must be marked as changed).

## The manifest (`west.yml`)

The manifest answers four questions per dependency: which repo, from where, which revision,
placed where.

```yaml
manifest:
  remotes:
    - name: zephyrproject
      url-base: https://github.com/zephyrproject-rtos

  projects:
    - name: zephyr
      remote: zephyrproject
      repo-path: zephyr
      revision: v4.4.1          # pin a tag or a full SHA, never a branch, for releases
      import:
        path-prefix: deps
        name-allowlist:
          - cmsis_6
          - hal_nxp
          - hal_stm32

    - name: my-private-module
      url: https://github.com/example/my-module
      revision: v1.2.3
      path: deps/modules/lib/my-module

  self:
    path: my_app              # where the manifest repo itself is placed
```

Key fields:

- `name` — unique id within the manifest.
- `url`, or `remote` + `repo-path` — where to fetch from. Prefer remotes; moving your git host
  then means editing one line.
- `revision` — tag, branch or SHA. **Pin tags or SHAs for anything released.**
- `path` — local placement relative to the workspace root.
- `self:` — describes the manifest repository itself.
- `import:` — pull projects defined in *another* manifest (almost always Zephyr's). With
  `name-allowlist` you get only what you need; without it you fetch the entire module set
  (several GB, dozens of HALs you will never build).
- `group-filter` / `groups` — enable or disable sets of optional projects
  (e.g. `group-filter: [-optional]`). Useful for CI versus developer workspaces.

Initialization:

```bash
west init -l .                       # manifest already on disk, in this directory
west init -m https://… -mr v4.4.1    # clone a manifest repo first
west update                          # fetch/checkout every project
west list                            # show what is managed, with revisions
west status                          # git status across all projects
```

## Workspace topologies T1/T2/T3

| | Manifest lives in | Verdict |
|---|---|---|
| **T1 — Zephyr-centric** | the Zephyr repo | Fine for learning. Bad for products: fetches everything, the application is not part of the manifest, and the workspace composition is dictated by upstream. |
| **T2 — application-centric** | your application repo | **Recommended.** The app repo pins Zephyr and the modules it needs; cloning the app repo and running `west update` reproduces the exact build environment. |
| **T3 — manifest repository** | a dedicated repo; apps, Zephyr and modules are siblings | Useful when several applications share one platform definition; more moving parts, so only adopt it when T2 genuinely does not fit. |

## Modules

A *module* is a repository that the Zephyr build system pulls into the build: extra drivers,
libraries, vendor HALs, or (usefully) your own logically separated application components. A
directory becomes a module by containing `zephyr/module.yml`:

```yaml
build:
  cmake: .          # directory containing CMakeLists.txt
  kconfig: Kconfig  # optional
settings:
  dts_root: .       # optional: makes dts/bindings here visible
```

Two ways to make the build see it:

```cmake
# Local directories, before find_package(Zephyr ...)
set(EXTRA_ZEPHYR_MODULES
    "${CMAKE_CURRENT_SOURCE_DIR}/myapps/shared"
    "${CMAKE_CURRENT_SOURCE_DIR}/myapps/app_a")
```

or list it as a project in `west.yml` — then `west update` clones it and the build picks it up
automatically. This is the clean path from "a folder in my app" to "a versioned, reusable
component": the code does not change, only how the build locates it.

Inside a module's `CMakeLists.txt`:

```cmake
zephyr_library()                    # creates a library named after the directory
zephyr_library_sources(app_a.c)
zephyr_library_include_directories(include)
zephyr_library_app_memory(part_a)   # userspace: place this library's globals in a partition
```

## The application CMakeLists.txt

```cmake
cmake_minimum_required(VERSION 3.20.0)

# Everything Zephyr reads at configure time must be set BEFORE find_package().
set(EXTRA_CONF_FILE        ${CMAKE_CURRENT_SOURCE_DIR}/variants/debug.conf)
set(EXTRA_DTC_OVERLAY_FILE ${CMAKE_CURRENT_SOURCE_DIR}/extra.overlay)
set(EXTRA_ZEPHYR_MODULES   ${CMAKE_CURRENT_SOURCE_DIR}/myapps/shared)

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(my_app)

target_sources(app PRIVATE src/main.c)
add_subdirectory_ifdef(CONFIG_TOTO toto)
```

Useful Zephyr CMake helpers:

| Helper | Effect |
|---|---|
| `target_sources(app PRIVATE …)` | add application sources |
| `zephyr_sources_ifdef(CONFIG_X a.c)` | compile a file only when a symbol is set |
| `zephyr_include_directories_ifdef(CONFIG_X include)` | conditional include path |
| `add_subdirectory_ifdef(CONFIG_X dir)` | skip a whole feature directory |
| `zephyr_library_app_memory(part)` | userspace partition placement |
| `zephyr_linker_sources(...)` | inject custom linker fragments |

`EXTRA_CONF_FILE` superseded the older `OVERLAY_CONFIG` (deprecated since Zephyr 3.4);
`EXTRA_DTC_OVERLAY_FILE` *adds* overlays while `DTC_OVERLAY_FILE` *replaces* the auto-detected
list. Verify the exact spelling against your version.

## Build invocation and build directories

```bash
west build -b <board> path/to/app              # incremental
west build -b <board> path/to/app -p auto      # pristine if config changed
west build -b <board> path/to/app -p always    # always pristine (use when in doubt)
west build -b <board> path/to/app -d build_x   # separate build dir per board
west build -b <board> app -- -DEXTRA_CONF_FILE=debug.conf   # one-off CMake args
west build -t menuconfig                        # run a build target in the existing build dir
west build -t usage                             # list available build targets
```

Board names follow **hardware model v2** since Zephyr 3.7:
`board[@revision][/soc[/cpucluster][/variant]]`, e.g. `nrf5340dk/nrf5340/cpuapp/ns`. Older
documentation using flat names like `nrf5340dk_nrf5340_cpuapp` refers to the pre-3.7 scheme.
Use separate `-d` directories when building the same app for several targets; they will
otherwise clobber each other.

Generated outputs worth knowing:

```
build/zephyr/
├── zephyr.elf / .hex / .bin / .uf2
├── zephyr.dts                                 # merged devicetree
├── zephyr.map                                 # linker map
├── .config                                    # final Kconfig
└── include/generated/zephyr/
    ├── autoconf.h                             # CONFIG_* as C macros
    └── devicetree_generated.h                 # DT_* macros
```

## Sysbuild and multi-image builds

When the product is more than one image (MCUboot + application, or multiple cores), use
**sysbuild** rather than hand-rolled parallel builds:

```bash
west build --sysbuild -b <board> app
```

Sysbuild owns a top-level Kconfig namespace (`SB_CONFIG_*`, e.g. `SB_CONFIG_BOOTLOADER_MCUBOOT`)
and builds each image as a *domain*; per-image Kconfig/overlays are addressed with the image name
(`mcuboot_CONF_FILE`, `-Dmcuboot_EXTRA_CONF_FILE=...`). It also drives signing so the application
image matches the bootloader's expectations. Sysbuild arrived in Zephyr 3.4–3.5 and replaced the
older `CONFIG_BOOTLOADER_MCUBOOT`-plus-child-image mechanism; if you meet `child_image/` in a
project, it predates sysbuild. Check current syntax against your version's documentation.

## Useful west commands

| Command | Use |
|---|---|
| `west init` / `west update` | create / synchronize the workspace |
| `west list`, `west status`, `west diff` | inspect all projects at once |
| `west forall -c "<git cmd>"` | run a command in every project |
| `west build`, `west flash`, `west debug`, `west attach` | build and run |
| `west boards`, `west shields` | discover supported targets |
| `west twister` | the test/sample build-and-run harness (CI) |
| `west sign` | sign images for MCUboot |
| `west blobs fetch` | fetch binary blobs for modules that need them |
| `west spdx` | generate an SBOM |
| `west packages pip --install` | install Zephyr's Python requirements (replaced manual `requirements.txt` installs in recent versions) |
| `west sdk install` | download/install the Zephyr SDK (recent versions; older trees use the SDK's own setup script) |

## Environment and host setup

Host tools: CMake, Ninja, Python (in a virtualenv), git, `dtc`, gperf. Install `west` into the
virtualenv so the workspace's Python dependencies stay isolated.

Environment variables the build respects:

| Variable | Meaning |
|---|---|
| `ZEPHYR_BASE` | path to the Zephyr repository |
| `ZEPHYR_SDK_INSTALL_DIR` | SDK location |
| `ZEPHYR_TOOLCHAIN_VARIANT` | `zephyr`, `gnuarmemb`, `llvm`, … |
| `EXTRA_ZEPHYR_MODULES` | extra module paths (also settable in CMake) |

A minimal SDK (one architecture, e.g. `arm-zephyr-eabi`) is enough for a single-target project
and far smaller than the full archive.

## Pitfalls

- **Importing all of Zephyr's manifest.** Without `name-allowlist` you clone every HAL and
  module. Slow, large, and it hides which dependencies you actually have.
- **Tracking a branch instead of pinning.** `revision: main` makes builds irreproducible; a
  colleague's `west update` three weeks later is a different product.
- **Running west commands outside the workspace.** West searches upward for `.west/`; from a
  sibling directory you get "not in a west installation" or, worse, act on a different workspace.
- **Setting `EXTRA_*` variables after `find_package(Zephyr)`.** Silently ignored.
- **Mixing application code into the Zephyr repo**, or editing Zephyr to add an application
  feature. Put app Kconfig in the app's `Kconfig`, app bindings in the app's `dts/bindings/`.
- **Treating the manifest as a setup script.** It is a declaration of the system's composition —
  review changes to it like architecture changes.
- **Reusing one build directory across boards.** Always `-d build_<board>`, or you will debug a
  firmware built for the other target.
