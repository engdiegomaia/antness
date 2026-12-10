# Process execution

The SDK host process boundary is `antness.runtime.process.ProcessExecutor`. Application
services pass a `ProcessRequest` with a non-empty argument vector, explicit existing
working directory, timeout, environment policy, and output limit. The executor always
uses `shell=False`; configured command strings are split into an argument vector before
they reach it.

The default environment inherits the current host environment and overlays explicitly
configured string values. Set `inherit_environment: false` to start with only the
provided values and Antness's deterministic locale/unbuffered defaults. Environment
values and command arguments are not written to evidence. Displayed commands redact
recognized inline and separate-argument credentials; output redaction also removes
non-empty credential values supplied through credential-named environment keys when
they are echoed without their key. Values shorter than four characters are redacted
when they appear as standalone tokens, avoiding broad substring replacement in ordinary
output. Redaction recognizes common credential names and inputs; it cannot discover
secrets a child obtains from unrelated files, services, or other sources.

Stdout and stderr have independent bounded tail captures (200,000 bytes by default,
20,000,000 bytes maximum). Output callbacks receive complete redacted lines through a
bounded queue so slow consumers do not block pipe readers indefinitely. Lines over
65,536 bytes are omitted from callback and captured output before redaction; queue drops,
unfinished callbacks, callback errors, and output-pipe readers left open by descendants
are reported in the result. JSON CLI responses never stream decorative or raw process
output to stdout.

Internal parsers may opt into `ProcessRequest.capture_stdout_verbatim` when stdout is
document content whose exact bytes must be retained. The capture remains bounded, output
callbacks remain redacted, and stderr remains redacted. Callers should use this only for
content extraction and must not publish the captured text as diagnostics.

Timeout and cancellation stop the spawned process. POSIX execution starts a new session
and sends termination to the process group. If the direct process exits while a member
remains, the executor escalates from SIGTERM to SIGKILL and checks group absence within
a bounded cleanup period. Results distinguish direct-process termination from confirmed
POSIX process-group termination. Descendants that deliberately detach into another
session are outside this boundary. On Windows, cleanup attempts to stop the direct
process and reports whether it was confirmed; native Windows behavior has not been
validated here. The result marks timeout, cancellation, nonzero-exit, and crash side
effects as uncertain. A
successful exit means the process completed; it does not prove that hardware or remote
state matches an intended postcondition. Antness never retries a timed-out or cancelled
process automatically.

The executor provides bounded execution and structured results, not an OS security
sandbox. A build may execute project-controlled code. Use OS process isolation,
filesystem permissions, network restrictions, and device access controls according to
the selected security mode. Legacy Python 3.9 MCU utilities keep using
`shared/runtime/antness_runtime/proc.py` until their adapter migration is complete.
