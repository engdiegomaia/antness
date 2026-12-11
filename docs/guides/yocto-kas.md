# Yocto and kas: inspection and explicit builds

Inspection is static and always available. Building runs project code, so it is gated.

## Inspect (no execution)

```bash
antness yocto inspect [--build-dir build]   # existing build directory: layers, conf hints
antness yocto kas kas.yml                   # declared machine, distro, target, repos, pins
antness yocto preflight --kas kas.yml       # host tools, disk, CPUs, UTF-8 locale, pin state
```

`yocto kas` follows local `header.includes` inside the project. Includes from other
repositories are listed but not read. Each repo is classified by how it is pinned:

| Pin | Meaning |
|---|---|
| `commit` | full commit SHA |
| `ref-in-commit-field` | a tag or other ref written in `commit:` |
| `tag` | `tag:` |
| `local` | `path:` inside the project, versioned with it |
| `branch`, `none` | moves over time, so the build is unpinned |

These are the declared values. BitBake's effective configuration is not evaluated. Use
`bitbake -e` in your own build shell for that.

## Build (explicit, trusted, confirmed)

1. Declare the build in `.antness/project.json` (versioned):

   ```json
   "tracks": {"linux": {"yocto": {
     "kas_file": "kas.yml", "target": "core-image-minimal",
     "timeout": 14400, "nice": 10, "artifact_directory": "build/tmp/deploy/images/qemux86-64"
   }}}
   ```

2. After reviewing the kas files and layers, mark the project trusted on **this machine**
   in `.antness/local.json` (gitignored): `"yocto_build_trusted": true`. A kas build runs
   recipe, class and fetcher code from every layer, as you, with network access.
   Antness never sets this flag.

3. Plan, then confirm:

   ```bash
   antness yocto build --dry-run
   antness yocto build            # prints blockers or a confirmation token
   antness yocto build --confirm <token>
   ```

The build is refused when:
- the project is not trusted;
- a repo is unpinned and there is no `kas lock` file, unless `allow_unpinned: true` is
  set (the choice is then recorded in the result);
- kas includes come from other repositories (same `allow_unpinned` override);
- `kas` is not installed.

The token covers the kas file digests, the lock file, the target, the timeout, the nice
level and the command. Edit any of them and you must confirm again.

The command is `nice -n <nice> kas build <kas_file> --target <target>`, run with your
environment, for proxies and credential helpers. No `oe-init-build-env` or other shell
script is sourced; kas sets up BitBake itself. For non-kas builds, define a reviewed
wrapper script as `tracks.linux.build.command` and use `antness build --track linux`.

Each run writes `.antness/results/yocto/<stamp>/build.log` and `result.json`. A failure
is classified from the log: `fetch`, `parse`, `dependency`, `compile`,
`install_package`, `qa`, `disk_full`, `kas_config` or `unknown`, with the failed recipes
and the last error lines. The classification is a heuristic, so read the log. On
success, the image directory is listed. Nothing is deployed or flashed.
