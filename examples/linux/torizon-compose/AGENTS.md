# Torizon Compose reference

## Software

- Container: Toradex Debian 4.19.0, pinned arm64 image digest in `docker-compose.yml`.
- Target assumptions: arm64 Torizon OS; no board, peripherals, or storage are declared.

## Host validation

```bash
docker compose config --quiet
```

Do not start or deploy the service as part of host validation. Runtime validation was
not performed.
