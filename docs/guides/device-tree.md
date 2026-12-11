# Inspecting, validating and comparing Device Trees offline

`antness dt` works on files on your workstation. It never contacts a target and never
applies an overlay.

```bash
antness dt inspect arch/arm64/boot/dts/freescale/board.dts -I include -I arch/arm64/boot/dts
antness dt inspect board.dtb --node /soc@0/bus@30800000/i2c@30a20000
antness dt inspect my-overlay.dtso
antness dt validate board.dts -I include [--schema processed-schema.json]
antness dt compare board-rev-a.dts board-rev-b.dts -I include
```

## What happens to each file

| Input | Processing | `analysis_level` |
|---|---|---|
| `.dtb`, `.dtbo` | parsed directly by the bounded FDT parser | `compiled-blob` |
| `.dts`, `.dtsi`, `.dtso` | compiled with host `dtc -@`; with `#include`/`#define`, first run through `cpp -nostdinc` using only the `-I` directories you pass | `compiled-from-source` |
| source that cannot be compiled (missing include, syntax error) | regex scan of compatibles, labels, references, includes and status values | `source-lexical` (status `partial`) |

Needs `dtc` (package `device-tree-compiler`) and, for kernel-style sources, `cpp`.

## What `inspect` reports

Everything below is what the tree **declares**. It does not establish physical wiring.

- Model, root compatible, the node list, and every compatible string.
- Nodes whose `status` is not `okay`. A node without `status` is enabled.
- References resolved to node paths: clocks, regulators (`*-supply`), GPIOs (`*-gpios`),
  pinctrl, and others such as `interrupt-parent`, `phy-handle` and `memory-region`.
  Specifier arguments are split using the provider's `#clock-cells`, `#gpio-cells` and
  so on. When the provider is missing, the reference is marked `unresolved` instead of
  guessed.
- Interrupt cells, with the effective `interrupt-parent`, inherited from ancestors.
- Children with a `reg` under a bus node, `remote-endpoint` pairs, `/aliases`, and labels
  from `__symbols__`.
- For overlays: each fragment's target (path, phandle, or the label waiting in
  `__fixups__`) and the unresolved labels.

`--node PATH` prints one node's properties decoded: strings, `<cells>`, `&/target [args]`.

`--origin running-capture` records that a blob came from a running target, for example
one you copied yourself from `/sys/firmware/fdt` as root. The report notes that Antness
did not acquire the blob and cannot vouch for when it was taken.

## Validation levels

`antness dt validate` reports three separate levels:

| Level | How | Note |
|---|---|---|
| `structural` | `dtc` compile with warnings (or FDT parse + `dtc -I dtb` for blobs) | syntax, references, dtc checks |
| `binding_schema` | `dt-validate -s SCHEMA`, only if `dt-validate` is installed and `--schema` is given | otherwise `not_performed`, with the reason |
| `running_state` | never, offline | always `not_observed` |

A structural pass is not binding validation.

## Compare

`dt compare A B` lists added and removed nodes, plus added, removed and changed
properties. Phandle numbers differ between builds, so references are compared by the
node path they resolve to, and `phandle` properties and the label and fixup tables are
ignored. A source and the blob compiled from it compare as identical.
