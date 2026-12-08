# Torizon Compose reference

This is a host-inspectable Compose declaration with no devices, privileged mode,
mounts, ports, secrets, or deployment actions. It pins the Toradex Debian 4.19.0
arm64 image digest. Validate syntax without starting a container:

```bash
docker compose config --quiet
```

The configuration can also be inspected with Antness from this directory. Runtime
and target validation were not performed. The selected digest is from the Toradex
[Debian image tag listing](https://hub.docker.com/r/torizon/debian/tags).
