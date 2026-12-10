# Torizon OS reference container

Role: `bsp-engineer`. This application uses a Toradex Debian 4.20.0 arm64 base image
pinned by digest. Its Compose platform is `linux/arm64`. It has no device mappings,
privileged mode, persistent volumes, or update/deployment behavior.

## Clean build and run

With Docker Buildx and Compose available, build the arm64 container from this directory:

```sh
docker compose build
```

Run its bounded self-check without deployment:

```sh
docker compose run --rm reference --check
```

Expected output is `antness-reference: ready`.

## Validation scope

Compose syntax was validated on the host. The image was not built, and it was not
deployed to a Toradex device. The host contract test checks the pinned arm64 base
digest and confirms that the Compose service requests no hardware access.
