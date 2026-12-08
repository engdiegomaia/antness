# Reference projects

These small projects demonstrate Antness-supported project shapes. Host validation is
the default. None of the examples flashes, deploys, modifies a boot chain, or contacts a
physical target.

| Example | Pinned input | Build or inspection |
|---|---|---|
| [Zephyr native simulation](mcu/zephyr-native-sim/) | Zephyr v4.5.0 manifest revision | `west build -b native_sim` then run the host executable |
| [Linux host app](linux/host-app/) | Python 3.12.3; standard library only | `python3 -m unittest discover -s tests -v` |
| [Yocto layer](linux/yocto/) | Poky 6.0.4 (`yocto-6.0.4`) | `kas build kas.yml` on a supported Linux build host |
| [Torizon Compose](linux/torizon-compose/) | Torizon Debian 4.19.0 arm64 image digest | `docker compose config`; no deployment command is included |

The Yocto image build and Zephyr toolchain build were not run in this repository
environment. Use the listed upstream documentation and host prerequisites before
building. Pin any host container or SDK digest when adapting an example for production.
