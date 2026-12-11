# Diagnosing an Embedded Linux target over SSH

`antness diagnose linux` runs a fixed set of read-only commands on a configured
target over OpenSSH. It does not accept arbitrary commands, does not open a shell,
does not use `sudo`, and is not exposed as an MCP tool.

## 1. Declare the target (versioned)

`.antness/project.json`:

```json
"targets": [{"target_id": "verdin-1", "kind": "board", "vendor": "Toradex", "model": "Verdin iMX8M Plus"}]
```

## 2. Configure reachability (machine-local, never committed)

`.antness/local.json`:

```json
{
  "schema_version": 1,
  "ssh_targets": {
    "verdin-1": {
      "hostname": "192.168.1.50",
      "username": "torizon",
      "known_hosts": "~/.ssh/known_hosts.lab",
      "identity_file": "~/.ssh/id_ed25519_lab"
    }
  }
}
```

Optional keys: `port` (22), `connect_timeout_seconds` (10, max 30),
`operation_timeout_seconds` (60, max 300), `max_output_bytes` (128000 per stream).

The host key must already be in `known_hosts`. Antness never accepts an unknown key.
To record it, verify the fingerprint out of band (for example on the serial console:
`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`), then add the matching line yourself.
The identity file must be owned by you with mode `0600`. Password, keyboard-interactive,
agent, proxy and forwarding options are all disabled.

## 3. Inspect, plan, run

```bash
antness device inspect verdin-1            # local view only; nothing is contacted
antness diagnose list                      # registered diagnostics, commands, privileges
antness diagnose linux verdin-1 --dry-run  # the exact plan; no connection
antness diagnose linux verdin-1            # prints the plan and a confirmation token
antness diagnose linux verdin-1 --confirm <token>
```

The token is bound to the target, host, port, user, `known_hosts` digest, key digest
and the selected diagnostics. Change any of them and you get a new token. Select a
subset with repeated `--diagnostic NAME`.

If someone else holds a reservation (`antness device reserve`) on the target, the run is
refused. Your own reservation is honoured; otherwise a lease is held for each command.

## 4. Read the result

Each diagnostic reports one status:

| Status | Meaning |
|---|---|
| `ok` | Ran; a structured `observation` is included when the output parses |
| `missing_command` | The command is not installed on the target (exit 127) |
| `privilege_required` | The command ran but was refused (for example `dmesg` with `dmesg_restrict=1`) |
| `failed` | Other non-zero exit |
| `host_key_rejected`, `authentication_failed`, `communication_failure`, `timed_out` | Connection problem; the remaining diagnostics are `not_run` |

Partial results are kept. Raw, bounded and redacted output for each command is stored in
`.antness/results/diagnostics/<timestamp>-<target>/`, along with a `report.json`. Values of
`key=value` pairs whose key looks like a secret (`password`, `token`, `key`, ...) are
masked, for example in `/proc/cmdline`.

`validated_on` is `hardware` only when at least one command actually ran on a `board`
target.

## Camera and multimedia report

```bash
antness diagnose camera verdin-1 --dry-run
antness diagnose camera verdin-1 --confirm <token>
```

This runs `v4l2-ctl --list-devices`, `v4l2-ctl -d /dev/video0 --list-formats-ext`,
`media-ctl -d /dev/media0 -p`, `gst-inspect-1.0`, the I2C client list, loaded modules and
the kernel log. The result is reported per stage:

| Stage | Observed from |
|---|---|
| `sensor_discovery` | camera-related kernel log lines (I2C clients alone do not count) |
| `driver_binding` | V4L2 devices and their bus |
| `media_graph` | media-ctl entities and links; links that are not enabled are listed |
| `format_negotiation` | formats the driver *offers* on `/dev/video0`; nothing is set |
| `streaming_validation` | always `not_performed` |
| `image_acquisition` | always `not_performed` |

Several things are reported under `missing_evidence` rather than as camera faults:
missing tools (`v4l-utils`, GStreamer tools), missing `/dev/video0` or `/dev/media0`, and
a restricted kernel log. The report never claims the camera works. Opening the video
node can wake the device through runtime PM. No control, format, link or streaming state
is changed. Only index 0 of each device type is queried.

## Containers

Static configuration, on your workstation:

```bash
antness --project ~/work/torizon-app container inspect [--project-dir app]
```

This reports each Compose service: image, restart policy, resources, devices, volumes,
privileges, health check, networks, and environment variable *names*. Values and
`env_file` contents are never read into the report. When the `docker compose` plugin is
installed, it also runs `docker compose config --quiet --no-interpolate` as a syntax
check. Nothing is started, and a valid file is not evidence that a deployment works.

Runtime state, on a configured target:

```bash
antness diagnose containers verdin-1 [--logs web] --dry-run
antness diagnose containers verdin-1 [--logs web] --confirm <token>
```

This uses `docker version`, `docker compose version`, `docker ps --all` with explicit
`--format` fields, `docker stats --no-stream`, `docker network ls`, and the last 200
lines of each container named with `--logs`. Container names are validated, and the
token covers them. `docker inspect` is never used, because it returns each container's
environment. As a result, runtime device mappings and limits are not reported; compare
them against the static inspection instead.

These commands need access to the Docker socket, which is root-equivalent. Antness never
adds users to the `docker` group or escalates privileges. If access is missing, the
result is `privilege_required`. `up`, `down`, `rm`, `prune`, `push` and deployment are
not part of the registry.

## Diagnostic workflows

`antness diagnose workflows` lists the reusable workflows. Each one combines
diagnostics Antness already registers, declares its prerequisites, runs every probe
independently, keeps partial results and lists what it could not determine:

| Workflow | Contacts target | What it combines |
|---|---|---|
| `linux-system` | yes (token) | device configuration plus the default SSH set |
| `ssh-connection` | yes (token) | local SSH configuration plus a single `uname` |
| `camera` / `containers` | yes (token) | the camera or Docker sets plus their reports |
| `devicetree` | no | `dt inspect` + `dt validate` on `--file` |
| `yocto-build` | no | kas pins, host preflight, last recorded build failure |
| `mcu-build` | no | detection, toolchain checks, error lines from the last build log |
| `serial` | no | port mapping, presence, permissions, lock files; never opens the port |

```bash
antness --target verdin-1 diagnose workflow linux-system            # plan + token
antness --target verdin-1 diagnose workflow linux-system --confirm TOKEN --case ~/cases/cam-1
antness diagnose workflow devicetree --file build/board.dtb
```

The summary is written to `.antness/results/troubleshoot/<stamp>-<name>/summary.json`.
`--case` also copies it into the case `logs/` directory and records it as an
observation. `suggestions` are notes for a person; Antness performs no corrective
action, and a suggestion does not authorize one.
