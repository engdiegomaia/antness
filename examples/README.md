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
| [Verdin targets](linux/verdin-targets/) | Example-only declared facts for Verdin iMX95 and iMX8M Plus | `antness device inspect`; `antness diagnose linux --profile verdin --dry-run` |
| [Knowledge base](knowledge-base/) | Synthetic ACME K1 documents (invented device) | `antness context add/index/search`; see the [datasheet tutorial](../docs/guides/datasheets-and-hardware-docs.md) |

## SDK contract examples

These offline examples exercise the SDK's agent, workflow, simulator, and HIL contracts.
They validate or plan data only: they do not start a live provider, execute a workflow,
launch a simulator, or access instruments, targets, or hardware.

Run them from the repository root with the SDK environment installed:

```bash
uv run python examples/sdk-plans/agent_event.py
uv run python examples/sdk-plans/workflow_plan.py
uv run python examples/sdk-plans/simulation_request.py
uv run python examples/sdk-plans/hil_pending_report.py
```

The [host contract test](../tests/test_sdk_examples.py) runs each command and checks its
plan-only result. These are contract demonstrations, not evidence that an agent provider,
simulator, or HIL system is integrated or available on the current host.

The Yocto image build and Zephyr toolchain build were not run in this repository
environment. Use the listed upstream documentation and host prerequisites before
building. Pin any host container or SDK digest when adapting an example for production.
