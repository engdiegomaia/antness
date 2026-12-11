# Verdin physical pilot (DEX-30) — operator procedure

**Status: pending.** No physical target has been used to validate the Embedded Linux
workflow. Every DEX-21 to DEX-29 result so far is host-only: fake process executors,
representative tool output, and a real OpenSSH client against a closed local port.
Mocked output does not satisfy this pilot.

Preferred target: Verdin iMX95 on a Dahlia carrier board. Any Verdin running Torizon OS
or a Toradex BSP reference image is acceptable. Record which one you used.

## Safety boundary

The procedure only reads. It does not write flash, eMMC, partitions, the bootloader
environment, fuses or production services, and it does not start, stop or deploy
containers. Every command below is either local to the host or one of the registered
read-only diagnostics. If you need anything else, stop and record it as a finding.

## Prerequisites (operator)

1. The target is powered, on the bench network, and has a console attached for recovery.
2. You read the SSH host key fingerprint on the serial console:
   `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`
   Then add the matching line to a dedicated `known_hosts` file yourself.
3. You have a key pair whose public key is in the target user's `authorized_keys`.
4. On the host: `antness` (this branch), `ssh`, `dtc`.

## Procedure

```bash
# 0. Case workspace
antness --project ~/pilot case create verdin-pilot --title "Verdin physical pilot" --target verdin-1
cd ~/pilot/verdin-pilot
# Declare the target in .antness/project.json (kind "board", vendor/model, target_facts
# with "source": "user-declared"). Put ssh_targets.verdin-1 in .antness/local.json.

# 1. Host and target identities (local only)
antness device inspect verdin-1
antness case observe --note "Host: $(uname -a); module: <SoM label>; carrier: <rev>"

# 2-4. Connection, OS, kernel, logs, memory, storage
antness diagnose linux verdin-1 --profile verdin            # prints token
antness diagnose linux verdin-1 --profile verdin --confirm <token>
antness case observe --result .antness/results/diagnostics/<stamp>-verdin-1/report.json

# 5. Device Tree: copy the running tree yourself (as root on the target), then offline:
#    ssh <user>@<host> 'sudo cat /sys/firmware/fdt' > logs/running.dtb
antness dt inspect logs/running.dtb --origin running-capture --format json > logs/dt.json
antness case observe --result logs/dt.json

# 6. Multimedia (if a camera or display is fitted)
antness diagnose camera verdin-1 --confirm <token>
antness case observe --result .antness/results/diagnostics/<stamp>-verdin-1/report.json

# 7. Container runtime (Torizon OS)
antness diagnose containers verdin-1 --confirm <token>
antness case observe --result .antness/results/diagnostics/<stamp>-verdin-1/report.json

# 8-9. Report
antness case report
antness case report --sanitize --redact <anything confidential>
```

## Acceptance checks

- [ ] `diagnose linux` returns `validated_on: hardware`, with at least `kernel`,
      `os_release` and `memory` reported `ok`.
- [ ] A wrong `known_hosts` entry produces `host_key_rejected` and the run stops. Test
      once with a deliberately wrong file.
- [ ] Missing tools on the image show `missing_command`, not `failed`.
- [ ] `kernel_log` without privileges shows `privilege_required`.
- [ ] Camera and container stages match what the board actually has. Record every
      mismatch as a defect.
- [ ] The report lists the evidence as `intact`, and the sanitized copy contains no lab
      addresses.
- [ ] No step changed target state. Confirm, for example, that uptime keeps increasing
      and that no container restarted.

Attach the sanitized report and the checklist to the qualification record. Then change
the DEX-30 row in `docs/roadmap/DEX_STATUS.md` to the observed outcome, naming the
module, carrier, OS version and date.
