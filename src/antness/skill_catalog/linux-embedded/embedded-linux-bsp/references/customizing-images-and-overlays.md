Day-to-day customization recipes: device tree changes and overlays, Yocto and Buildroot app, kernel and U-Boot patch workflows that survive upgrades.

## Contents

- [Principle: keep changes out of upstream trees](#principle-keep-changes-out-of-upstream-trees)
- [Enabling a peripheral end to end](#enabling-a-peripheral-end-to-end)
- [Device tree overlays](#device-tree-overlays)
- [Yocto: custom app, image, kernel, U-Boot](#yocto-custom-app-image-kernel-u-boot)
- [Buildroot: external tree, app, patches](#buildroot-external-tree-app-patches)
- [Verification habits](#verification-habits)
- [Pitfalls](#pitfalls)

## Principle: keep changes out of upstream trees

Edits made directly in a vendor kernel, Poky or Buildroot checkout cannot be contributed, must be merged
by hand on every upgrade, and clutter the tree. Put everything you own in your own layer (Yocto), your own
external tree (Buildroot), or a device tree overlay. See also
[buildroot-and-yocto.md](buildroot-and-yocto.md).

## Enabling a peripheral end to end

Example from the book with an I2C ADC and DAC on a Raspberry Pi 5; the steps apply to any board.

1. Wire it and note the bus, address and supply.
2. Check the driver exists and is enabled in the kernel config (as `=m` or `=y`). If the vendor defconfig
   lacks it, add the option, rebuild, and install modules to the target (see
   [kernel-build-and-boot.md](kernel-build-and-boot.md); use `INSTALL_MOD_PATH`, then copy the
   `lib/modules/<version>` tree).
3. Read the driver's binding document under `Documentation/devicetree/bindings/` for required properties
   (compatible, reg, supplies, gain and other options).
4. Describe the device in the device tree under the right bus controller node: `compatible`, `reg` (I2C
   address, also in the node name after `@`), supplies and driver-specific properties.
5. Compile the device tree and deploy it (`make dtbs`, copy the dtb where the bootloader looks), or use
   an overlay (below).
6. Verify: the device appears under `/sys/bus/iio/devices/iio:deviceN` (or the subsystem's location),
   `of_node/name` shows your node, and reading raw and scale attributes gives expected values.
   For IIO converters the voltage is raw x scale (millivolts for the ADC example).

## Device tree overlays

Changing the board's top-level device tree has costs: you do not own the tree, you must carry the change
across upstream updates, and stacking hardware edits in one file becomes messy. An overlay is a device tree
fragment applied on top of the base tree at boot.

- Source needs `/dts-v1/;` and `/plugin/;`, includes as needed, then fragments that reference base-tree
  labels (for example `&i2c_bus { sensor@62 { compatible = "..."; reg = <0x62>; }; };`).
- Compile to a `.dtbo` with the kernel's `dtc` (`-O dtb -o name.dtbo name.dts`), or via the build system.
- Raspberry Pi style deployment (platform specific): copy the `.dtbo` to the firmware `overlays` directory
  and add a `dtoverlay=<name>` line to the firmware `config.txt`. Other platforms load overlays through
  their bootloader (for example U-Boot overlay support or a vendor-specific mechanism); verify for your board.
- Overlays suit add-on hardware (HATs, sensors) and variants; permanent core hardware belongs in the board's
  own device tree.
- Bindings define the property names; do not guess them.

## Yocto: custom app, image, kernel, U-Boot

Custom application:

1. `bitbake-layers create-layer meta-<name>`, then `bitbake-layers add-layer <path>`; confirm in
   `conf/bblayers.conf`.
2. Put the source and Makefile under `recipes-<cat>/<app>/<app>/`.
3. `recipetool create -N <app> <src-dir>` generates a template recipe; fix `SRC_URI`, `S`, and tasks.
   For a plain Makefile project use `oe_runmake` in `do_compile` and `oe_runmake install DESTDIR=${D}`
   in `do_install`. The template may use older syntax such as `FILES_${PN}`; current releases use
   `FILES:${PN}` (verify).
4. `bitbake <app>`.

Add to the image: append to the image recipe (you cannot `devtool modify` an image) with
`recipes-core/images/<image>.bbappend` containing `IMAGE_INSTALL:append = " <app>"`. Check
`tmp/work/<machine>-poky-linux/<image>/1.0-r0/rootfs/usr/bin/`.

Kernel and U-Boot patches with devtool:

| Step | Command |
|---|---|
| Sandbox | `devtool modify virtual/kernel` or `virtual/bootloader` (workspace under `build/workspace/sources/`) |
| Edit and commit | change source, `git add`, `git commit -m "..."` |
| Build | `devtool build <recipe>` (recipe names vary: `linux-raspberrypi`, `linux-yocto`, `u-boot`) |
| Save to your layer | `devtool update-recipe -a <your-layer> <recipe>` writes a `.bbappend` plus patch |

The resulting append uses `FILESEXTRAPATHS:prepend` and an added `SRC_URI` patch entry. Different machines
use different kernel recipes, so check which one your `MACHINE` selects.

## Buildroot: external tree, app, patches

Use `BR2_EXTERNAL` so customizations live outside the Buildroot checkout (it can stay a submodule):

```
external/
  external.desc      # name of the tree
  external.mk        # includes package makefiles
  Config.in          # sources package Config.in files
  configs/<name>_defconfig
  package/<app>/{Config.in, <app>.mk, src/}
  patches/{linux,uboot}/
```

- The tree's path is available as `$(BR2_EXTERNAL_<NAME>_PATH)`.
- A local-source package sets `<APP>_VERSION`, `<APP>_SITE`, `<APP>_SITE_METHOD = local`,
  `<APP>_BUILD_CMDS` (compile with `$(TARGET_CC)`), `<APP>_INSTALL_TARGET_CMDS` (install into
  `$(TARGET_DIR)`) and ends with `$(eval $(generic-package))`.
- Enable it in `menuconfig` (search with `/`), build with `make <app>` for one package or `make` for all.
- Save the whole configuration with
  `make -C buildroot savedefconfig BR2_DEFCONFIG=<external>/configs/<name>_defconfig`, and later reproduce
  it with `make -C buildroot BR2_EXTERNAL=<external> <name>_defconfig`.
- Patch kernel or U-Boot (tarball sources): build the package, `quilt new`, `quilt edit`, `quilt refresh` in
  the extracted build directory, copy the patch to `external/patches/<component>/`, and set
  `BR2_GLOBAL_PATCH_DIR="$(BR2_EXTERNAL_<NAME>_PATH)/patches"`. Remove the extracted build directory and
  rebuild that package to prove the patch applies.
- U-Boot: enable the bootloader in the Bootloaders menu and give the board defconfig name.
- To check a rootfs image, mount it with `mount -o loop rootfs.ext4 <dir>` and inspect.

## Verification habits

- Confirm customizations in the built artifact, not just in the source: file present in rootfs, string in
  boot log, node in sysfs.
- Rebuild only the touched component, then do a clean full build before release.
- Keep a saved defconfig or layer revision so another developer can reproduce the build.

## Pitfalls

- Editing the vendor kernel tree or board dts in place.
- Forgetting to commit in the devtool workspace before `update-recipe`.
- Using an overlay for core board hardware, or a base-tree edit for removable add-ons.
- Building a kernel module for a different kernel version than the one on the target.
- Skipping a clean rebuild after only incremental Buildroot rebuilds.

Sources: Embedded Linux Essentials Handbook, ch 4 (device tree, overlays, ADC and DAC examples), ch 5 (choosing Yocto vs Buildroot), ch 6 (Yocto custom layer, app, kernel and U-Boot customization), ch 7 (Buildroot external tree, quilt patches). Platform-specific overlay loading beyond the Raspberry Pi example and current-syntax notes are marked "verify".
