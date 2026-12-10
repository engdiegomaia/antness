# Yocto reference image

Role: `bsp-engineer`. This example builds Poky's `core-image-minimal` for the
emulated `qemux86-64` machine and adds the local `meta-antness` layer. It targets
QEMU, not a physical board. The Kas manifest pins BitBake, OpenEmbedded-Core, and
meta-yocto to the Yocto 6.0.4 release commits documented in the manifest. Kas 5.2 is
the pinned manifest tool version.

## Clean build

With Kas 5.2 and the Yocto 6.0.4 host prerequisites installed, run from the Antness
repository root. The work directory keeps fetched source and build output under the
ignored `build/` directory:

```sh
mkdir -p build/yocto && KAS_WORK_DIR="$PWD/build/yocto" kas build examples/yocto/kas.yml
```

The resulting image contains `/usr/bin/antness-reference`; run it in the QEMU image
and expect `antness-reference: ready`.

## Validation scope

The recipe and manifest are covered by the host contract tests. The manifest parsed
with temporary Kas 5.2, but BitBake was not available, so no Yocto image build or QEMU
execution is claimed. No physical hardware was accessed.
