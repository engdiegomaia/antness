# Threat Model and Product Lifecycle

## Contents
- [Start from assets and use](#start-from-assets-and-use)
- [Model access and trust boundaries](#model-access-and-trust-boundaries)
- [Choose hardware and operating system](#choose-hardware-and-operating-system)
- [Plan the support lifecycle](#plan-the-support-lifecycle)

## Start from assets and use

Embedded products range from unattended appliances to systems managed by trained operators. Their security priorities differ. Identify data, keys, intellectual property, service availability, safety functions, and credentials. For each asset, state the consequence of disclosure, modification, or loss. Consider privacy and customer requirements alongside technical threats.

Record intended users and deployment conditions: who installs, configures, services, updates, and decommissions the product; whether it is online or air-gapped; environmental constraints; and how quickly a failed device must be restored. A threat model should influence feature scope and support policy before hardware and OS choices are locked.

## Model access and trust boundaries

Draw the path from reset to application and data: ROM or immutable boot stage, firmware, bootloader, kernel, root filesystem, privileged services, and application. Add physical ports, network services, removable media, update servers, manufacturing, and service tools. Mark where identity is checked, where code is verified, and where secrets cross boundaries.

Treat physical access as a design case when attackers can reach USB, UART, case screws, storage, or reset pins. Disabling an interface can reduce exposure, but only if the product does not need it for recovery or service. A hidden or undocumented interface is not a security boundary.

## Choose hardware and operating system

Evaluate CPU and peripheral support, memory and storage, long-term component availability, security maintenance, distribution support, and the ability to build and update the image. A nominally secure feature is not useful if the selected board lacks the required hardware root of trust, driver, cryptographic acceleration, or support lifetime.

Compare total lifecycle cost: hardware, licenses, integration, update infrastructure, security response, offline support, and replacement. Record unsupported requirements and compensating controls. Do not claim compliance from a component feature alone; certification applies to a defined scope and process.

## Plan the support lifecycle

Assign owners for component inventory, advisory monitoring, vulnerability triage, release signing, customer notification, and end-of-life. Maintain a machine-readable or otherwise queryable manifest connecting shipped images to source revisions, package versions, configuration, and build artifacts. Plan an update path for devices with intermittent or no connectivity and a recovery procedure for failed updates.

Review the threat model when deployment, connectivity, use, or support changes. Maintain a route for customer and community feedback and a process for verifying whether reported vulnerabilities affect the exact product configuration.

## Sources

- *The Embedded Linux Security Handbook*, chapters 1–4 and 11, 14.
