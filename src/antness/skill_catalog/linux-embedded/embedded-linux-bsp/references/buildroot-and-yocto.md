Choosing between Buildroot and Yocto, and working in each: layout, workflow, debugging and metadata syntax.

## Contents

- [Why a build system](#why-a-build-system)
- [Buildroot vs Yocto](#buildroot-vs-yocto)
- [Buildroot](#buildroot)
- [Yocto: concepts](#yocto-concepts)
- [Yocto: first build](#yocto-first-build)
- [Layers](#layers)
- [Recipes and images](#recipes-and-images)
- [Building on a vendor BSP](#building-on-a-vendor-bsp)
- [devtool workflow](#devtool-workflow)
- [Custom distro and package management](#custom-distro-and-package-management)
- [Build workflow internals](#build-workflow-internals)
- [Debugging build failures](#debugging-build-failures)
- [BitBake syntax cheat sheet](#bitbake-syntax-cheat-sheet)
- [Pitfalls](#pitfalls)

## Why a build system

A hand-built rootfs (see [rootfs-and-initramfs.md](rootfs-and-initramfs.md)) does not scale past a
prototype. A build system gives you repeatable builds from source, cross-compilation of the toolchain,
bootloader, kernel and packages in one flow, patch management, license reporting, and a single
configuration that a CI job can rebuild.

## Buildroot vs Yocto

| Aspect | Buildroot | Yocto (OpenEmbedded + BitBake) |
|---|---|---|
| Engine | GNU Make plus Kconfig | BitBake task runner, Python and shell metadata |
| Output | Kernel, bootloader, one rootfs image | Images, package feeds, SDK, license manifest |
| Learning curve | Gentle; menuconfig like the kernel | Steep; layers, recipes, overrides |
| Runtime packages | None by default (whole-image update) | rpm, deb or ipk plus a package manager |
| Build your own distro | No | Yes (distro layer) |
| Rebuild after config change | Often a clean rebuild of affected parts | Shared state cache makes incremental builds cheap |
| Fit | Small, single-product images | Product families, many machines, long-lived products |

Rule of thumb: Buildroot when one small image and speed of learning matter; Yocto when you need layers
per machine and product, runtime packages, an SDK, or vendor BSPs (most SoC vendors ship Yocto layers).

## Buildroot

- Releases come out on a fixed cadence, one every three months, named by year and month. The February
  release of each year is the long-term support one, maintained for about a year. Verify current policy.
- Start from a shipped board default: `make list-defconfigs`, then `make <board>_defconfig`, then
  `make menuconfig` and `make`.
- Results land in `output/images` (kernel, dtb, rootfs, SD image), `output/host` (host tools and the
  toolchain sysroot), and `output/legal-info` after `make legal-info`.
- Save your configuration with `make savedefconfig` and commit the small defconfig, not `.config`.

Where your own work goes:

| Location | Holds |
|---|---|
| `board/<org>/<device>/` | Kernel and U-Boot patches, out-of-tree device trees, post-build and post-image scripts, genimage config |
| `configs/<device>_defconfig` | The saved configuration for the board |
| `package/<org>/<pkg>/` | A package: `Config.in` (menu entry) plus `<pkg>.mk` (how to fetch, build, install) |
| `BR2_ROOTFS_OVERLAY` | A directory tree copied over the target rootfs (config files, scripts) |

Typical custom-board flow: copy a close board's defconfig, point the kernel and U-Boot options at your
patches and device tree, add an overlay for system files, and use `genimage` from a `post-image.sh` to
assemble a flashable `sdcard.img` with partitions and boot files.

## Yocto: concepts

| Term | Meaning |
|---|---|
| OpenEmbedded-Core | The core recipes and classes |
| BitBake | The task executor that parses metadata and runs tasks in parallel |
| Poky | The Yocto reference distribution: BitBake plus OE-Core plus reference layers |
| Layer | A directory of metadata, conventionally named `meta-*` |
| Recipe | Instructions to fetch, patch, build and package one piece of software |
| Image | A recipe that describes a complete root filesystem |
| MACHINE | The target hardware definition |
| DISTRO | Policy: libc, init system, package format, features |

Releases appear about every six months and each has a code name. A long-term support release is
designated every two years and gets multi-year maintenance. Layer branches must match the Yocto release
name you are using (for example all layers on the same code name branch). Verify the current LTS list
before choosing.

## Yocto: first build

1. Clone Poky at your chosen release branch and the BSP layers (same branch name).
2. `source oe-init-build-env <builddir>` creates the build directory and enters it.
3. Edit `conf/local.conf` (set `MACHINE`) and manage layers with `bitbake-layers add-layer`
   (which edits `conf/bblayers.conf`).
4. `bitbake core-image-minimal` (or your image).

Expect: a first build takes from tens of minutes to several hours, downloads several GB of source and
uses tens of GB of disk (the book recommends 90 GB free). Results: `tmp/deploy/images/<machine>/`;
per-recipe work and logs: `tmp/work/`.

Common stock images: `core-image-minimal` (boots to a shell), `core-image-base`, `core-image-full-cmdline`,
`core-image-x11`, plus `-dev` and initramfs variants. Standard images are machine-agnostic; BSP layers add
board-specific test images.

## Layers

- A layer needs `conf/layer.conf`; it appends itself to `BBPATH` and `BBFILES`, registers a name in
  `BBFILE_COLLECTIONS` and has a priority. If two layers provide the same recipe, higher priority wins.
- Recipes sit in `recipes-<category>/<package>/` as `<name>_<version>.bb`.
- File kinds: `.bb` recipe, `.bbappend` extends a recipe from another layer, `.inc` shared fragment,
  `.bbclass` reusable build logic, `.conf` configuration (machine, distro, layer).
- Never edit Poky or a vendor layer in place. Put changes in your own layer and use `.bbappend`.
- Minimum split for a real product: a **distro** layer (policy, features, init), a **BSP** layer
  (bootloader, kernel, device tree, machine configs), and an **application** layer (your recipes and
  image). This lets hardware revisions and product variants reuse the rest.
- Layer READMEs list dependencies and compatible release names; read them before adding a layer.

## Recipes and images

A recipe is a set of tasks written in shell and Python. Default task order:
`do_fetch`, `do_unpack`, `do_patch`, `do_configure`, `do_compile`, `do_install`, then packaging.
`do_build` runs everything. List tasks with `bitbake -c listtasks <recipe>`.

Minimal recipe ingredients:

| Variable | Role |
|---|---|
| `SRC_URI` | Where sources and patches come from (`file://` is relative to the recipe) |
| `LICENSE`, `LIC_FILES_CHKSUM` | License name and a checksum of the license text; the build stops if it changes |
| `S` | Unpacked source directory |
| `do_compile`, `do_install` | Shell tasks you override when the build system is not auto-detected |
| `DEPENDS` / `RDEPENDS:${PN}` | Build-time and runtime dependencies |

Image recipes: inherit `core-image`, add packages with `IMAGE_INSTALL`, use `IMAGE_FEATURES` and
`EXTRA_IMAGE_FEATURES` (for example an SSH server) for packaged feature sets. During early prototyping
`IMAGE_INSTALL:append` or `CORE_IMAGE_EXTRA_INSTALL` in `local.conf` works; for a team, move packages into
an image recipe in your layer. Commercial licenses are blocked by default and must be allowed
explicitly with `LICENSE_FLAGS_ACCEPTED`. Verify the variable name against your release.

## Building on a vendor BSP

1. Find the BSP layer for your board (silicon vendor, board vendor, or a community layer such as the
   Raspberry Pi layer). Clone the branch matching your release and its dependency layers.
2. Add the layers, list machines supplied by the layer, set `MACHINE` in `local.conf`.
3. Build the BSP's test image first to prove the board boots, then build your own image.
4. Images come out as `.wic` files (compressed with bz2 for example); write them to the card with a
   flashing tool or `dd`.
5. Network and Bluetooth daemons differ by BSP (connman, NetworkManager, systemd-networkd); check which
   one the layer ships before writing configuration.

## devtool workflow

`devtool` keeps iteration fast and saves your work into a layer. Always create and select your own layer first.

| Command | Use |
|---|---|
| `devtool add <url>` | Create a recipe for new upstream software; it detects Autotools or CMake and guesses `DEPENDS` |
| `devtool modify <recipe>` | Check out a recipe's source in a workspace git repo to patch it |
| `devtool upgrade <recipe> <version>` | Bump a recipe to a new upstream version and update checksums |
| `devtool build <recipe>` | Build from the workspace |
| `devtool deploy-target <recipe> <target>` | Copy the built files to a running target or QEMU over SSH |
| `devtool finish <recipe> <layer>` | Write recipe and patches back into your layer |

Tips: commit in the workspace repo with short meaningful messages (they become patch file names);
squash before `finish`; if `finish` complains of a dirty tree, clean or stage leftovers; remove the
workspace sources afterwards.

## Custom distro and package management

- Create a distro layer when you keep adding policy to `local.conf`. Add `conf/distro/<name>.conf` with
  `DISTRO_NAME` and `DISTRO_VERSION`, set options such as `TCLIBC` and init system, and select it with
  `DISTRO = "<name>"`. Poky's `defaultsetup.conf` is a useful template.
- Runtime package management trades storage and maintenance for flexibility: choose a format with
  `PACKAGE_CLASSES` (rpm, deb, ipk), add `package-management` to `EXTRA_IMAGE_FEATURES`, and serve
  `tmp/deploy/ipk` (or rpm/deb) over HTTP; point the target's package manager configuration (for opkg,
  `/etc/opkg/opkg.conf`) at the feed.
- Good for rapid development of fast-moving packages. For fielded devices prefer whole-image updates
  (see [updates-and-ota.md](updates-and-ota.md)) unless you can secure and maintain a feed.

## Build workflow internals

Seven stages: define layers, fetch, unpack/patch/compile, install into a staging area, package into a
feed, run QA, then generate the image and SDK. All but the first and last are per recipe.

- **Patching:** `do_patch` finds files via `FILESPATH` and `SRC_URI`; extend the search path with
  `FILESEXTRAPATHS:prepend` in a `.bbappend`.
- **Packaging:** each recipe emits the main package and by default splits out `-dev`, `-dbg`, `-doc`,
  `-locale` and similar. Empty packages are skipped unless `ALLOW_EMPTY` is set. `PACKAGES` lists them.
- **QA:** `do_package_qa` runs checks from `insane.bbclass`; QA errors are real findings.
- **Image:** `do_rootfs` installs `IMAGE_INSTALL` through the package manager, runs post-install scripts,
  writes a manifest, then `do_image_*` tasks produce each type in `IMAGE_FSTYPES` (ext4, squashfs,
  cpio, wic and others).
- Don't ship builds that rely on `externalsrc` or nested local sources; they tie the build to local paths
  and hurt reproducibility.

## Debugging build failures

1. Identify the failing recipe and task from the error.
2. Find the recipe: `bitbake-layers show-recipes`, or grep the layers for the package name.
3. Reproduce just that: `bitbake -c <task> <recipe>`; clean with `bitbake -c cleansstate <recipe>`.
4. Read the log: `tmp/work/<arch>/<recipe>/<ver>/temp/log.do_<task>` (symlinks without the pid point to
   the latest run).
5. Inspect variables: `bitbake -e <recipe> | less` and search for the variable (`/NAME`, then `n`).
   `bitbake -e` with no recipe dumps the global environment. Works for images too.
6. Interactive shell in the build environment: `bitbake -c devshell <recipe>` (needs a terminal
   multiplexer such as tmux). Run `./configure` or `make V=1` by hand.
7. Dependency questions: `bitbake -g <recipe>` then the task explorer (`-u taskexp`), or
   `bitbake-layers show-appends` and `show-overlayed`.
8. "How did this file get on my image?" Use `recipetool`, `oe-pkgdata-util` and `oe-pkgdata-browser`.
9. Logging from recipes: shell has `bbplain`, `bbnote`, `bbwarn`, `bberror`, `bbfatal`, `bbdebug <level>`;
   Python uses the `bb` module (`bb.note`, `bb.warn`, `bb.fatal`).

## BitBake syntax cheat sheet

| Form | Behaviour |
|---|---|
| `VAR = "x"` | Assignment; right side is expanded when VAR is used, not when set |
| `VAR ?= "x"` | Set only if still unset at parse time |
| `VAR ??= "x"` | Weak default; the last `??=` seen wins if nothing else sets VAR |
| `VAR := "x"` | Expand right side immediately |
| `VAR += "x"` / `VAR =+ "x"` | Append or prepend with a space, applied at parse time |
| `VAR .= "x"` / `VAR =. "x"` | Append or prepend with no space |
| `VAR:append = "x"` / `:prepend` | Override-style, applied after all parsing; no space added |
| `VAR:remove = "x"` | Remove an item |
| `VAR:<override> = "x"` | Choose a value when `<override>` is in `OVERRIDES` (machine, arch, `libc-musl`, ...) |

Notes:

- Variables in a `.bb` are local to the recipe; variables in `.conf` are global. An image is just a
  recipe, so it cannot change another recipe's variables.
- The `:append` form needs your own leading space in the string (`" pkg"`).
- Old releases used `_append` and `_prepend`; releases since about 3.4 use the colon form. Verify against
  your release.
- Tasks: `do_x() { shell }` or `python do_x() { ... }`; register with `addtask do_x after do_compile
  before do_build`; remove with `deltask do_x`.
- Dependencies: `DEPENDS` (build time) and `RDEPENDS:${PN}` (run time). Task-level flags (`deptask`,
  `rdeptask`, `depends`, `rdepends`) express the same ordering at task granularity; most developers
  rarely write them.

## Pitfalls

- Mixing layer branches from different releases.
- Editing Poky or a vendor layer directly instead of using `.bbappend`.
- Pasting recipe variables into `local.conf` forever instead of creating an image or distro layer.
- Forgetting that `+=` in `.conf` is applied at parse time while `:append` is applied last, so ordering
  surprises appear when both are used on one variable.
- Building out of a path with limited disk; the first build is large.
- Relying on runtime package feeds for field updates without securing or maintaining them.
- Treating `cleansstate` as routine; use it only to prove a recipe failure is not stale state.

Sources: Mastering Embedded Linux Development (4th ed.), ch 6 (Buildroot and Yocto introduction), ch 7 (Yocto BSP, devtool, distro, package server), ch 8 (Yocto architecture, debugging, BitBake syntax). Buildroot release cadence, genimage details and the colon override syntax history are summarised from the same chapters; verify against your versions.
