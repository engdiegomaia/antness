# Verdin targets (example configuration)

**Example data, not verified device information.** Every `target_facts` entry has
`"source": "example"`. Values you have not checked yourself are `null` or `<placeholders>`.
Replace them with what you read from your own module, for example `/etc/os-release`,
`uname -r`, and the label or EEPROM of the module and carrier board. Then set
`"source": "user-declared"`. Antness never marks these facts as verified, and a profile
name such as `verdin` or `camera` implies no hardware capability.

Two modules are declared side by side:

| Target | Module | Profiles |
|---|---|---|
| `verdin-imx95-01` | Verdin iMX95 | `verdin`, `torizon` |
| `verdin-imx8mp-01` | Verdin iMX8M Plus | `verdin`, `yocto`, `camera` |

- `.antness/project.json` is versioned. It holds identity and declared facts only.
- `local.json.example` shows the machine-local part. Copy it to `.antness/local.json`
  (gitignored) and put your lab addresses, user, `known_hosts` and key there. The
  `192.0.2.x` addresses are documentation addresses and reach nothing.

```bash
antness --project examples/linux/verdin-targets profile inspect verdin
antness --project examples/linux/verdin-targets device inspect verdin-imx8mp-01
antness --project examples/linux/verdin-targets diagnose linux verdin-imx8mp-01 \
  --profile verdin --profile camera --dry-run
```

See [Diagnosing an Embedded Linux target over SSH](../../../docs/guides/linux-diagnostics.md).
