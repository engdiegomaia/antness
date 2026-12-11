Choosing and configuring the first user-space process: BusyBox init, System V init, systemd, and watchdog supervision.

## Contents

- [What init does](#what-init-does)
- [Choosing an init](#choosing-an-init)
- [BusyBox init](#busybox-init)
- [System V init](#system-v-init)
- [systemd](#systemd)
- [Adding a service](#adding-a-service)
- [Restart and watchdog supervision](#restart-and-watchdog-supervision)
- [Selecting init in Buildroot and Yocto](#selecting-init-in-buildroot-and-yocto)
- [Pitfalls](#pitfalls)

## What init does

The kernel runs `/init` from an initramfs or `/sbin/init` from the root filesystem. It runs as root with PID 1
and is the ancestor of every other process. If it cannot start, the kernel panics.

Responsibilities: start daemons and set system parameters, optionally start `getty` on terminals, adopt
orphaned processes, reap exited children (it catches `SIGCHLD`), optionally restart daemons that die, and
run shutdown actions. systemd adds hardware events, logging and more.

## Choosing an init

| Init | Strengths | Weaknesses | Use when |
|---|---|---|---|
| BusyBox init | Smallest, simple, fastest boot with minimal scripts | Hand-written scripts, no supervision or dependencies | Few daemons; Buildroot default |
| System V init | Familiar, modular scripts, runlevels | No service monitoring or restart, serial start-up | Existing scripts, Yocto reference-distro default |
| systemd | Explicit dependencies, parallel start, restart, watchdog, resource limits, logging, mount and timer units | Larger (a minimal core build approaches 10 MB with libraries), needs glibc and a recent kernel | Complex service graphs, supervision needs, if storage allows |

Flexibility and complexity both grow from BusyBox init to systemd. If boot time is the top priority,
a minimal BusyBox init is hard to beat; systemd beats System V for comparable workloads.

## BusyBox init

Configured by `/etc/inittab`, one entry per line: `id:runlevels:action:program` in BusyBox form where
the first field names the controlling terminal. Actions:

| Action | Meaning |
|---|---|
| `sysinit` | Run at start before the others |
| `respawn` | Run and restart when it exits (typical for a login `getty`) |
| `askfirst` | Like `respawn` but prompts for Enter first (BusyBox only) |
| `once` | Run once, no restart |
| `wait` | Run and wait for completion |
| `restart` | Run when init gets `SIGHUP` |
| `ctrlaltdel` | Run on `SIGINT` (Ctrl+Alt+Del) |
| `shutdown` | Run at shutdown |

Minimal use: mount proc and sysfs at `sysinit`, then `respawn` a shell on the serial console.

Buildroot's convention: `/etc/init.d/rcS` runs at boot and executes scripts named `S<NN><name>` in numeric
order; `rcK` runs `K<NN><name>` at shutdown. Packages drop in their own scripts, and the number sets order.
Reuse this pattern for hand-built systems.

## System V init

- Extended inittab format with a runlevels field. `id:5:initdefault:` sets the default runlevel.
- Runlevels: 0 halt, 6 reboot, S single/boot, 1 to 5 general use (desktop distros use 3 for multi-user
  text and 5 for graphical). Switch with `telinit N`; `runlevel` prints previous and current. A number on
  the kernel command line overrides the default.
- The `si::sysinit` entry runs `rcS`, which enters runlevel S. Entries `l0` to `l6` run `rc` on change.
  `rc` processes `/etc/rc<N>.d/`: first `K` scripts with `stop`, then `S` scripts with `start`. These are
  symlinks to `/etc/init.d/<script>`; the two digits set order.
- On a runlevel change, running daemons without a start or kill script in the new level get `SIGTERM`.
- Embedded devices rarely use runlevels; they boot to the default and stay.
- Yocto and Buildroot strip bash-isms from scripts so they run in BusyBox `ash`. Buildroot's System V option
  only really supports 0 and 6.

**Add a daemon:** write `/etc/init.d/<name>` accepting `start` and `stop` (and ideally `status` and `help`),
use `start-stop-daemon` (`-S` start, one instance only; `-K` stop, default `SIGTERM`) from BusyBox, make it
executable, then create links `S99<name>` in the `rc<N>.d` directories you want (late start) and `K..` links
in `rc0.d` and `rc6.d` if shutdown work is needed. For testing, call the script directly. Do not edit init
scripts casually in a distro where a package manager owns them.

## systemd

Concepts:

| Concept | Meaning |
|---|---|
| Unit | A configuration file describing a service, target, mount, timer, etc. |
| Service | A daemon (`.service`) |
| Target | A group of units and a synchronisation point (`.target`), the runlevel analogue |

Unit search order (first match wins): runtime, local (`/etc/systemd/system`), then distribution
locations under `/lib/systemd/system`. Override a distro unit by placing a same-named file in
`/etc/systemd/system`; mask a unit by linking it to `/dev/null`.

Dependencies:

- Outgoing: `Requires`, `Wants`, `Conflicts` (what a unit pulls in or excludes).
- Incoming: `WantedBy` in `[Install]` (links a service into a target).
- Order: `Before` and `After`. Without them units start in parallel.

Boot: `/sbin/init` is a link to systemd; it starts `default.target` (a link to `multi-user.target` for text
or `graphical.target`). Override with `systemd.unit=<target>` on the kernel command line (the book writes
`system.unit=`; verify against your version). A typical chain is `multi-user.target` after `basic.target`
after `sysinit.target`. The `rescue.target` conflicts with `multi-user.target`.

Handy commands: `systemctl status|start|stop|enable|disable|daemon-reload`, `systemctl list-units`,
`systemctl list-dependencies`, `systemd-analyze` for boot timing, and `journalctl` for logs.

Constraints: systemd does not officially support uClibc-ng or musl, needs a recent glibc and kernel
(see its README), and tracks them closely, so an old kernel plus a new systemd will not work.

## Adding a service

Minimal unit (`/etc/systemd/system/<name>.service`):

- `[Unit]` with `Description=`, plus `After=network.target` or similar if needed.
- `[Service]` with `ExecStart=/path/to/daemon`. Set `Type=forking` only if the program daemonizes itself.
  A program that stays in the foreground needs no `Type=forking`; systemd handles it.
- `[Install]` with `WantedBy=multi-user.target`.

Then `systemctl start <name>`, check `systemctl status <name>`, and `systemctl enable <name>` to make it
persistent (this creates a link under `multi-user.target.wants/`). After editing units use
`systemctl daemon-reload`. Creating links in `<target>.target.wants/` is the same as listing a unit in
the target's wants.

## Restart and watchdog supervision

- `Restart=` accepts `no`, `on-success`, `on-failure`, `on-abnormal`, `on-watchdog`, `always`.
- Hardware watchdog: SoCs usually expose `/dev/watchdog`; if not reset within the timeout the system
  reboots. Kernel docs are under `Documentation/watchdog/`, drivers under `drivers/watchdog/`.
- Per-service software watchdog: set `WatchdogSec=` in `[Service]`; the daemon must send keepalives with
  `sd_notify(0, "WATCHDOG=1")` (reading `WATCHDOG_USEC`), at about half the timeout. If it misses,
  systemd restarts the service; with `StartLimitBurst` and `StartLimitIntervalSec` (for example more than
  four restarts in five minutes) plus `StartLimitAction=reboot`, systemd reboots the system. Verify the
  exact option names and defaults for your systemd version.
- Protect systemd and the kernel too: `RuntimeWatchdogSec=<N>` in `/etc/systemd/system.conf` makes
  systemd pet the hardware watchdog; a hang causes a hard reset with no graceful shutdown.
- This ties into update rollback (see [updates-and-ota.md](updates-and-ota.md)).

## Selecting init in Buildroot and Yocto

- Buildroot: default BusyBox init; menuconfig `System configuration -> Init system`. systemd needs glibc
  in the toolchain and meets kernel option requirements.
- Yocto: default System V; select systemd in the distro configuration (`DISTRO_FEATURES` and
  `VIRTUAL-RUNTIME_init_manager`, plus `INIT_MANAGER` in recent releases). Verify the exact variables for
  your release. The tiny distro uses BusyBox init.

## Pitfalls

- Using `Type=forking` for a program that does not fork, or omitting it for one that does.
- Expecting System V runlevels to supervise services; they do not restart anything.
- Forgetting `daemon-reload` after editing a unit.
- Putting the only critical service under a watchdog that only the kernel, not systemd, services.
- Choosing systemd on musl or on a kernel far older than the systemd release.
- Hardcoding order with sleeps in scripts instead of dependencies or numbered links.

Sources: Mastering Embedded Linux Development (4th ed.), ch 13 (init programs: BusyBox init, System V init, systemd, watchdogs). Yocto and Buildroot selection variables beyond what the chapter shows are noted as "verify".
