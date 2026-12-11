# Physical Interfaces and Communications

## Contents
- [Inventory interfaces](#inventory-interfaces)
- [Secure network services](#secure-network-services)
- [Certificates and trust](#certificates-and-trust)
- [Validate deployed behavior](#validate-deployed-behavior)

## Inventory interfaces

List each USB, serial, CAN, Ethernet, wireless, storage, and local UI interface. For each, state its production purpose, who can access it, what protocol is accepted, and how the device authenticates or limits actions. Legacy buses may lack native authentication or confidentiality; add controls at the system or application boundary where feasible.

Disable unused interfaces and restrict configuration or maintenance actions. Do not assume physical access implies authorized access. Keep debug and manufacturing modes distinct from field mode and ensure transitions are protected.

## Secure network services

Expose only required services. Apply firewall policy at suitable network boundaries and on the device when supported; a firewall does not replace service authentication or authorization. Restrict administrative consoles, validate input, use maintained protocol stacks, and remove default accounts and credentials.

For web or remote management, define identity, authorization, certificate validation, update behavior, and credential recovery. Avoid self-signed certificates without a defined enrollment and trust-distribution process.

## Certificates and trust

Certificates are useful only when endpoints validate the chain, name, validity, and intended use according to policy. Plan issuance, provisioning, renewal, revocation, expiry behavior, and secure private-key storage. A device fleet needs a process to replace trust anchors and handle offline units.

Do not treat a self-signed certificate as authenticated simply because TLS is enabled. Pinning or a private CA can be appropriate if deployment and rotation are designed and tested.

## Validate deployed behavior

Probe the production image from the networks and physical interfaces an attacker could reach. Check open ports, weak or legacy protocols, unauthorized commands, privilege escalation paths, and unexpected behavior after malformed or repeated input. Include hardware limitations and compensating controls in the release record.

## Sources

- *The Embedded Linux Security Handbook*, chapter 12.
