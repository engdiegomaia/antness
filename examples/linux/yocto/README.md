# Yocto reference layer

This layer adds a dependency-free `antness-hello` script to a Poky minimal image for
`qemux86-64`. Poky is pinned to the Yocto Project 6.0.4 tag. `kas` and host build
dependencies must also be pinned by the environment used for a production build.

From this directory, on a supported Linux Yocto build host:

```bash
kas build kas.yml
```

The build was not run here because BitBake/kas and a Yocto build host were unavailable.
The example does not identify a physical board or change boot configuration.
