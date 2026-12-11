# Armv8-A Security Mechanisms

These CPU features are defense-in-depth mechanisms. Their presence does not replace a correct privilege model, memory safety, verified boot, or platform-specific threat analysis. Availability depends on the specific architecture revision, processor, kernel, compiler, and userspace.

## TrustZone and secure-world transitions

Armv8-A TrustZone separates Secure and Non-secure execution states. A trusted OS or secure service can run in the Secure world, while a normal OS runs in the Non-secure world. On common systems, EL3 firmware mediates transitions using the Secure Monitor Call (SMC) convention and handles relevant exceptions.

Review the complete implementation: which stage configures the security state, which resources are assigned to each world, what calls cross the boundary, and how arguments are validated. A Secure world is not automatically safe; bugs in a trusted OS, monitor, or shared-memory interface can undermine isolation. Hardware signals and interconnect controls determine whether peripheral and memory access is actually enforced.

## PAN, PAC, and BTI

- **Privileged Access Never (PAN)** restricts privileged access to user memory in selected execution conditions, reducing some classes of unintended access. Linux configuration and system-register behavior vary by CPU and kernel.
- **Pointer Authentication (PAC)** uses cryptographic authentication codes in pointers to make certain pointer corruptions harder to exploit. Compiler, ABI, kernel, and hardware support must align; PAC is a mitigation, not pointer correctness.
- **Branch Target Identification (BTI)** marks valid indirect branch targets and can constrain some control-flow hijacks. It depends on processor support, executable markings, compiler/linker output, and kernel handling.

Check the final binary and runtime configuration rather than assuming a compiler flag enabled an effective mitigation. Assess compatibility with loaders, libraries, JIT code, and hand-written assembly.

## Memory Tagging Extension

MTE associates allocation tags with memory granules and checks pointers against memory tags, helping detect some spatial and temporal memory errors. Coverage depends on hardware, kernel and userspace configuration, allocator behavior, and selected checking mode. MTE can expose bugs and affect performance; test under representative workloads and do not treat a clean run as proof of memory safety.

## Review questions

- What hardware and software versions implement the feature?
- Which code paths are actually protected, and what is outside coverage?
- How are configuration and binary properties verified in release CI?
- What happens on unsupported hardware or mixed-feature systems?

## Sources

- *Reverse Engineering Armv8-A Systems*, chapters 14–15.
