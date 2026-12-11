# Simulation scenarios

`antness simulate` runs **managed scenarios**: fixed definitions maintained by
Antness. Antness never runs simulator scripts you supply, such as `.resc` files or
arbitrary QEMU command lines. You provide only explicit, validated inputs: an artifact
inside the project, an expected console pattern, a machine from an allowlist, and a
timeout of at most 300 s.

```bash
antness simulate list
antness simulate run qemu-x86-bootsector
antness simulate run qemu-x86-disk --artifact build/disk.img --expect "login:" --timeout 120
antness simulate run native-sim --artifact build/zephyr/zephyr.exe --expect "Hello World"
```

| Scenario | What runs | Limitations |
|---|---|---|
| `qemu-x86-bootsector` | Antness generates a 512-byte boot sector that writes `ANTNESS-GUEST-OK` to COM1. QEMU boots it, so guest code executes. | Proves that the simulator path works, not that your firmware does. |
| `qemu-x86-disk` | Your raw disk image on `pc` or `q35`. Writes go to a QEMU snapshot and are discarded; there is no network, no host share, and no graphics. | Generic PC hardware; no board peripherals, and timing is not real-time. |
| `native-sim` | A host-native simulation executable your build produced, such as Zephyr `native_sim`. It must be an ELF file inside the project. | POSIX architecture: no real interrupts, peripherals or timing. |
| `renode` | Not run. Antness prints setup instructions. | Not offered until it can be validated against a Renode installation. |

The run stops as soon as the expected pattern appears on the console, or when the
timeout expires. QEMU's serial port is captured through an unbuffered file chardev.
Each run writes `serial.log` and `result.json` under
`.antness/results/simulation/<stamp>-<scenario>/`. The result records the argv, the
simulator version, the artifact SHA-256, the machine and the scenario's limitations.

Results report `validated_on: simulator`, and `antness evidence` lists them with origin
`simulation`. A simulated pass never satisfies physical qualification and is never
reported as hardware validation.

The earlier narrow checks still exist: QEMU machine initialization (guest paused),
Renode core initialization, and Twister report parsing. The scenarios above extend
them; they do not replace them.
