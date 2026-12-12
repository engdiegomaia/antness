"""Argument parser construction for the public Antness command surface."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from antness import __version__
from antness.cli.availability import is_available


def _add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project", default=argparse.SUPPRESS, help="project directory")
    parser.add_argument("--track", choices=("mcu", "linux"), default=argparse.SUPPRESS)
    parser.add_argument("--target", default=argparse.SUPPRESS)
    parser.add_argument("--format", choices=("text", "json"), default=argparse.SUPPRESS)
    parser.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS)
    parser.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    parser.add_argument("--no-banner", action="store_true", default=argparse.SUPPRESS)


def _context_arguments(leaf: argparse.ArgumentParser, action: str) -> None:
    """Arguments for the local knowledge-base commands (DEX-13..16)."""
    if action == "add":
        leaf.add_argument("path", help="file or directory inside the project")
        leaf.add_argument("--title")
        for name in ("revision", "vendor", "provenance", "license"):
            leaf.add_argument(f"--{name}", help=f"declared {name} (default: unknown)")
        leaf.add_argument(
            "--confidentiality", choices=("local-only", "shareable"), default="local-only"
        )
        leaf.add_argument(
            "--applies-to", action="append", metavar="TARGET_ID", help="target ID (repeatable)"
        )
    elif action == "index":
        leaf.add_argument("--dry-run", action="store_true", help="report the inventory only")
        mode = leaf.add_mutually_exclusive_group()
        mode.add_argument("--incremental", action="store_true", help="default behaviour")
        mode.add_argument("--rebuild", action="store_true", help="re-index every document")
        leaf.add_argument("--pdftotext", help="path to a trusted Poppler pdftotext")
        leaf.add_argument("--pdftotext-version", help="exact expected pdftotext version")
    elif action == "search":
        leaf.add_argument("query")
        leaf.add_argument("--revision")
        leaf.add_argument("--document", metavar="DOCUMENT_ID")
        leaf.add_argument("--limit", type=int, default=10)
    elif action in ("inspect", "remove"):
        leaf.add_argument("document_id")
    elif action == "target":
        leaf.add_argument("target_id")


def _leaf(
    group: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    help_text: str,
    *,
    parent: str | None = None,
) -> argparse.ArgumentParser:
    """Register one command leaf, marking availability from the authoritative model."""
    available = is_available(parent, name) if parent else is_available(name)
    parser = group.add_parser(name, help=help_text if available else f"{help_text} (unavailable)")
    _add_common_options(parser)
    return parser


def build_parser() -> argparse.ArgumentParser:
    """Build the stable command tree without performing application work."""
    parser = argparse.ArgumentParser(
        prog="antness",
        description="Antness — hardware-aware embedded development framework",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--project", default=".", help="project directory")
    parser.add_argument("--track", choices=("mcu", "linux"))
    parser.add_argument("--target")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument("--no-banner", action="store_true", help="disable startup artwork")
    parser.add_argument("--version", action="version", version=f"Antness {__version__}")

    commands = parser.add_subparsers(dest="command", required=True)
    update = _leaf(
        commands,
        "update",
        "fetch remote Git refs and tags for the Antness SDK checkout",
    )
    update.add_argument(
        "--checkout",
        type=Path,
        help="SDK source checkout (inferred from this installation when possible)",
    )
    update.add_argument("--remote", default="origin", help="Git remote to fetch (default: origin)")
    init = _leaf(
        commands,
        "init",
        "preview or create Antness configuration and project agent guidance",
    )
    init.add_argument("--apply", action="store_true", help="write the displayed files")
    init.add_argument(
        "--profile", action="append", help="engineering profile to install (repeatable)"
    )
    adopt = _leaf(
        commands,
        "adopt",
        "preview, apply, or remove Antness guidance in an existing project",
    )
    adopt.add_argument(
        "--profile", action="append", help="engineering profile to install (repeatable)"
    )
    adopt_mode = adopt.add_mutually_exclusive_group()
    adopt_mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    adopt_mode.add_argument("--diff", action="store_true", help="preview with unified diffs")
    adopt_mode.add_argument("--apply", action="store_true", help="write the planned changes")
    adopt_mode.add_argument(
        "--uninstall", action="store_true", help="remove unmodified Antness-managed files"
    )
    setup = _leaf(commands, "setup", "inspect or prepare the local Antness environment")
    setup.add_argument(
        "--profile", action="append", help="engineering profile to plan for (repeatable)"
    )
    setup_mode = setup.add_mutually_exclusive_group()
    setup_mode.add_argument("--dry-run", action="store_true", help="report only (default)")
    setup_mode.add_argument(
        "--apply", action="store_true", help="create a missing .antness/project.json"
    )
    doctor = _leaf(commands, "doctor", "diagnose project tools and setup")
    doctor.add_argument(
        "--profile", action="append",
        help="check tools for this engineering profile (repeatable; default: profiles in target_facts)",
    )
    diagnose = _leaf(commands, "diagnose", "run registered read-only target diagnostics")
    diagnose_actions = diagnose.add_subparsers(dest="subcommand", required=True)
    _leaf(diagnose_actions, "list", "list registered diagnostics", parent="diagnose")
    _leaf(diagnose_actions, "workflows", "list diagnostic workflows", parent="diagnose")
    dwf = _leaf(diagnose_actions, "workflow", "run a diagnostic workflow", parent="diagnose")
    dwf.add_argument("name")
    dwf.add_argument("--confirm", metavar="TOKEN", help="token from the plan, for workflows that contact a target")
    dwf.add_argument("--file", type=Path, help="input file (device tree)")
    dwf.add_argument("--case", type=Path, help="attach the summary to this engineering case")
    linux = _leaf(
        diagnose_actions, "linux", "SSH diagnostics for a configured target", parent="diagnose"
    )
    containers = _leaf(
        diagnose_actions, "containers", "read-only Docker runtime report", parent="diagnose"
    )
    containers.add_argument("target_id")
    containers.add_argument("--logs", action="append", metavar="CONTAINER",
                            help="also read the last 200 log lines of this container (repeatable)")
    containers.add_argument("--dry-run", action="store_true", help="show the plan; no connection")
    containers.add_argument("--confirm", metavar="TOKEN", help="token printed for the reviewed plan")
    container = _leaf(commands, "container", "inspect container configuration offline")
    container_actions = container.add_subparsers(dest="subcommand", required=True)
    container_inspect = _leaf(
        container_actions, "inspect", "static Compose inspection", parent="container"
    )
    container_inspect.add_argument(
        "--project-dir", type=Path, help="directory holding the Compose file, inside the project"
    )
    camera = _leaf(
        diagnose_actions, "camera", "read-only V4L2/media camera report", parent="diagnose"
    )
    camera.add_argument("target_id")
    camera.add_argument("--dry-run", action="store_true", help="show the plan; no connection")
    camera.add_argument("--confirm", metavar="TOKEN", help="token printed for the reviewed plan")
    linux.add_argument("target_id")
    linux.add_argument("--dry-run", action="store_true", help="show the plan; no connection")
    linux.add_argument(
        "--diagnostic", action="append", help="registered diagnostic to run (repeatable)"
    )
    linux.add_argument("--confirm", metavar="TOKEN", help="token printed for the reviewed plan")
    linux.add_argument(
        "--profile", action="append", help="add the diagnostics of a profile (repeatable)"
    )
    capabilities = _leaf(
        commands,
        "capabilities",
        "list SDK capabilities, their interfaces, and their availability",
    )
    capabilities.add_argument(
        "--available-only", action="store_true", help="show only available capabilities"
    )

    profile = _leaf(commands, "profile", "list and inspect engineering profiles")
    profile_actions = profile.add_subparsers(dest="subcommand", required=True)
    _leaf(profile_actions, "list", "list bundled engineering profiles", parent="profile")
    _leaf(
        profile_actions, "inspect", "show a resolved engineering profile", parent="profile"
    ).add_argument("profile_id")

    project = _leaf(commands, "project", "inspect and validate project configuration")
    project.add_argument("action", nargs="?", default="inspect", choices=("inspect", "validate"))

    for command in ("build", "test"):
        _leaf(commands, command, f"run configured {command} command").add_argument(
            "--args", nargs=argparse.REMAINDER, help="arguments passed to the existing tool"
        )
    for command in ("clean", "flash"):
        _leaf(commands, command, f"{command.capitalize()} a configured target")
    monitor = _leaf(commands, "monitor", "capture or wait on a target's serial console (R2, token)")
    monitor.add_argument("--list", action="store_true", help="list serial ports (no port is opened)")
    monitor.add_argument("--duration", type=float, help="capture for N seconds (default 10)")
    monitor.add_argument("--pattern", help="wait until this pattern appears")
    monitor.add_argument("--timeout", type=float, help="with --pattern: give up after N seconds")
    monitor.add_argument("--baud", type=int)
    monitor.add_argument("--confirm", metavar="TOKEN")
    debug = _leaf(commands, "debug", "probe discovery and authorized read-only debug inspection")
    debug_actions = debug.add_subparsers(dest="subcommand", required=True)
    _leaf(debug_actions, "probes", "list connected debug probes", parent="debug")
    for action in ("info", "registers"):
        leaf = _leaf(debug_actions, action, f"read target {action} through the probe (R2, token)", parent="debug")
        leaf.add_argument("--backend", required=True, choices=["jlink", "openocd", "probe-rs", "pyocd"])
        leaf.add_argument("--confirm", metavar="TOKEN")
    report = _leaf(commands, "report", "show latest operation evidence")
    report.add_argument("--engineering", action="store_true",
                        help="write a Markdown+JSON engineering report from recorded evidence")
    report.add_argument("--sanitize", action="store_true",
                        help="with --engineering: mask addresses, e-mails, home paths and --redact terms")
    report.add_argument("--redact", action="append", default=[], metavar="TERM",
                        help="extra term to mask in a sanitized report (repeatable)")
    case = _leaf(commands, "case", "organize an engineering investigation")
    case_actions = case.add_subparsers(dest="subcommand", required=True)
    case_create = _leaf(case_actions, "create", "create a case workspace", parent="case")
    case_create.add_argument("case_id")
    case_create.add_argument("--title", required=True)
    for name in ("problem", "expected", "observed"):
        case_create.add_argument(f"--{name}")
    _leaf(case_actions, "list", "list cases here and in subdirectories", parent="case")
    case_status = _leaf(case_actions, "status", "show or set the case status", parent="case")
    case_status.add_argument("--set", dest="set_status",
                             choices=("open", "investigating", "resolved", "abandoned"))
    case_status.add_argument("--summary")
    case_observe = _leaf(case_actions, "observe", "record a note or attach evidence", parent="case")
    observe_kind = case_observe.add_mutually_exclusive_group(required=True)
    observe_kind.add_argument("--note")
    observe_kind.add_argument("--result", help="evidence file inside the case (e.g. a report.json)")
    case_observe.add_argument("--summary")
    case_hyp = _leaf(case_actions, "hypothesis", "add or update a hypothesis", parent="case")
    case_hyp.add_argument("hyp_action", choices=("add", "update"))
    case_hyp.add_argument("value", help="hypothesis text (add) or id such as H-1 (update)")
    case_hyp.add_argument("--state", choices=("proposed", "under_investigation", "supported",
                                              "rejected", "inconclusive"))
    case_hyp.add_argument("--evidence", action="append", default=[], metavar="OBSERVATION_ID")
    case_hyp.add_argument("--reviewer", help="person who reviewed the evidence")
    case_hyp.add_argument("--note")
    case_finding = _leaf(case_actions, "finding", "record a reviewed finding", parent="case")
    case_finding.add_argument("text")
    case_finding.add_argument("--evidence", action="append", default=[], metavar="OBSERVATION_ID",
                              required=True)
    case_finding.add_argument("--reviewer", required=True)
    case_report = _leaf(case_actions, "report", "write the case report", parent="case")
    case_report.add_argument("--sanitize", action="store_true")
    case_report.add_argument("--redact", action="append", default=[], metavar="TERM")

    simulate = _leaf(commands, "simulate", "run managed simulator scenarios (never hardware validation)")
    simulate_actions = simulate.add_subparsers(dest="subcommand", required=True)
    _leaf(simulate_actions, "list", "List managed scenarios and simulator availability", parent="simulate")
    sim_run = _leaf(simulate_actions, "run", "Run one managed scenario", parent="simulate")
    sim_run.add_argument("scenario")
    sim_run.add_argument("--artifact", help="project-relative disk image or executable")
    sim_run.add_argument("--expect", help="regular expression that marks success on the console")
    sim_run.add_argument("--machine", default="pc", choices=["pc", "q35"])
    sim_run.add_argument("--timeout", type=int, default=30)

    artifact = _leaf(commands, "artifact", "list, inspect and validate build artifacts (never executed)")
    artifact_actions = artifact.add_subparsers(dest="subcommand", required=True)
    _leaf(artifact_actions, "list", "List build artifacts and record their digests", parent="artifact")
    art_inspect = _leaf(artifact_actions, "inspect", "Inspect an artifact (ELF, HEX, MAP, DTB, image)",
                        parent="artifact")
    art_inspect.add_argument("artifact_id", help="artifact ID from `artifact list`, or a project-relative path")
    art_validate = _leaf(artifact_actions, "validate", "Check an artifact against its recorded digest",
                         parent="artifact")
    art_validate.add_argument("artifact_id")
    art_validate.add_argument("--expect-sha256", help="authorized digest the bytes must match")

    evidence = _leaf(commands, "evidence", "query, inspect and export recorded evidence")
    evidence_actions = evidence.add_subparsers(dest="subcommand", required=True)
    ev_list = _leaf(evidence_actions, "list", "List evidence with filters", parent="evidence")
    for flag in ("kind", "operation", "status", "environment", "workflow", "origin", "since", "until"):
        ev_list.add_argument(f"--{flag}")
    ev_list.add_argument("--limit", type=int, default=50)
    ev_list.add_argument("--offset", type=int, default=0)
    ev_inspect = _leaf(evidence_actions, "inspect", "Show one evidence record", parent="evidence")
    ev_inspect.add_argument("evidence_id")
    ev_export = _leaf(evidence_actions, "export", "Export one evidence record or bundle", parent="evidence")
    ev_export.add_argument("evidence_id")
    ev_export.add_argument("--as", dest="export_format", choices=["json", "markdown", "junit"], default="json")
    ev_export.add_argument("--bundle", action="store_true", help="sanitized bundle with manifest and logs")
    ev_export.add_argument("--redact", action="append", default=[], metavar="TERM")
    ev_retention = _leaf(evidence_actions, "retention", "Report old evidence (never deletes)", parent="evidence")
    ev_retention.add_argument("--older-than", type=int, required=True, metavar="DAYS")

    workflow = _leaf(commands, "workflow", "inspect and run configured workflows")
    workflow_actions = workflow.add_subparsers(dest="subcommand", required=True)
    _leaf(workflow_actions, "list", "List configured workflows", parent="workflow")
    wf_status = _leaf(workflow_actions, "status", "Show a workflow run (or list runs)", parent="workflow")
    wf_status.add_argument("run_id", nargs="?")
    wf_cancel = _leaf(workflow_actions, "cancel", "Request cancellation of a running workflow", parent="workflow")
    wf_cancel.add_argument("run_id")
    wf_resume = _leaf(workflow_actions, "resume", "Resume an interrupted, failed or waiting run", parent="workflow")
    wf_resume.add_argument("run_id")
    wf_resume.add_argument("--approve", action="append", default=[], metavar="STEP",
                           help="approve a step awaiting approval (requires --reviewer)")
    wf_resume.add_argument("--reviewer", help="person approving; recorded in the run")
    wf_reconcile = _leaf(workflow_actions, "reconcile", "Record the outcome of a step with uncertain effects",
                         parent="workflow")
    wf_reconcile.add_argument("run_id")
    wf_reconcile.add_argument("step_id")
    wf_reconcile.add_argument("--outcome", required=True, choices=["completed", "not_applied"])
    wf_reconcile.add_argument("--reviewer", required=True)
    wf_reconcile.add_argument("--note", default="")
    for action in ("plan", "run"):
        leaf = _leaf(
            workflow_actions, action, f"{action.capitalize()} a named workflow", parent="workflow"
        )
        leaf.add_argument("name", help="configured workflow, 'engineering', 'system', or a name with --definition")
        leaf.add_argument("--definition", type=Path, help="declarative workflow definition (JSON)")
        if action == "run":
            leaf.add_argument("--dry-run", action="store_true", help="show planned steps without executing")
            leaf.add_argument("--parallel", type=int, default=1,
                              help="max steps per batch when resource claims allow (default 1)")

    yocto = _leaf(commands, "yocto", "inspect and build Yocto/kas projects explicitly")
    yocto_actions = yocto.add_subparsers(dest="subcommand", required=True)
    yocto_inspect = _leaf(yocto_actions, "inspect", "static build-directory inspection", parent="yocto")
    yocto_inspect.add_argument("--build-dir", type=Path, help="build directory inside the project")
    yocto_kas = _leaf(yocto_actions, "kas", "declared kas configuration and repo pins", parent="yocto")
    yocto_kas.add_argument("kas_file")
    yocto_pre = _leaf(yocto_actions, "preflight", "host prerequisites; runs nothing", parent="yocto")
    yocto_pre.add_argument("--kas", dest="kas_file", help="also check this kas file's pins")
    yocto_build = _leaf(yocto_actions, "build", "run the configured kas build", parent="yocto")
    yocto_build.add_argument("--dry-run", action="store_true", help="show the plan; run nothing")
    yocto_build.add_argument("--confirm", metavar="TOKEN", help="token printed for the reviewed plan")
    dt = _leaf(commands, "dt", "inspect, validate and compare Device Tree files offline")
    dt_actions = dt.add_subparsers(dest="subcommand", required=True)
    for action, summary in (
        ("inspect", "show declared nodes, references, status and overlays"),
        ("validate", "structural check with dtc; binding check with dt-validate when available"),
        ("compare", "report node and property differences between two trees"),
    ):
        leaf = _leaf(dt_actions, action, summary, parent="dt")
        leaf.add_argument("path", type=Path)
        if action == "compare":
            leaf.add_argument("other", type=Path)
        leaf.add_argument("-I", "--include", action="append", type=Path, default=[],
                          help="include directory for #include and /include/ (repeatable)")
        if action == "inspect":
            leaf.add_argument("--node", help="show one node's decoded properties")
            leaf.add_argument("--origin", choices=("file", "build-output", "running-capture"),
                              default="file", help="where the file came from (recorded, not verified)")
        if action == "validate":
            leaf.add_argument("--schema", type=Path, help="processed dtschema file for dt-validate")

    command_groups = {
        "device": ("list", "inspect", "reserve", "release"),
        "agent": ("list", "run", "resume", "status", "cancel"),
        "skill": ("list", "search", "inspect", "install", "update", "validate"),
        "context": ("add", "index", "search", "list", "inspect", "remove", "status", "target"),
        "harness": ("detect", "install", "configure", "validate"),
    }
    help_text = {
        "device": "discover and manage target reservations",
        "agent": "inspect and run agent sessions",
        "skill": "inspect and validate agent skills",
        "context": "index and search project context",
        "harness": "inspect compatible agent harnesses",
    }
    for group_name, actions in command_groups.items():
        group = _leaf(commands, group_name, help_text[group_name])
        action_parsers = group.add_subparsers(dest="subcommand", required=True)
        for action in actions:
            leaf = _leaf(
                action_parsers,
                action,
                f"{action.capitalize()} {group_name}",
                parent=group_name,
            )
            if group_name == "agent" and action == "run":
                leaf.add_argument("task")
            elif group_name == "agent" and action in ("resume", "status", "cancel"):
                leaf.add_argument("session_id")
            elif group_name == "skill" and action in ("inspect", "install"):
                leaf.add_argument("skill")
                if action == "install":
                    leaf.add_argument("--dry-run", action="store_true")
            elif group_name == "skill" and action == "search":
                leaf.add_argument("query")
            elif group_name == "skill" and action == "update":
                leaf.add_argument("--dry-run", action="store_true")
            elif group_name == "context":
                _context_arguments(leaf, action)
            elif group_name == "device" and action in ("inspect", "reserve"):
                leaf.add_argument("target_id")
                if action == "reserve":
                    leaf.add_argument("--ttl-seconds", type=int, default=900)
            elif group_name == "device" and action == "release":
                leaf.add_argument("lease_id")
            if group_name == "harness" and action in ("configure", "validate"):
                leaf.add_argument("client", choices=("claude", "codex"))
                if action == "configure":
                    mode = leaf.add_mutually_exclusive_group()
                    mode.add_argument("--dry-run", action="store_true", help="preview (default)")
                    mode.add_argument("--apply", action="store_true", help="write the entry")
            if group_name == "harness" and action == "install":
                leaf.add_argument("--dry-run", action="store_true")
                leaf.add_argument(
                    "--action",
                    choices=("preview", "diff", "manifest", "update", "uninstall"),
                    default="preview",
                    help="managed generated-adapter operation (default: preview)",
                )

    mcp = _leaf(commands, "mcp", "run the local engineering tools protocol server")
    mcp_actions = mcp.add_subparsers(dest="subcommand", required=True)
    serve = _leaf(
        mcp_actions, "serve", "serve Antness tools over an agent protocol", parent="mcp"
    )
    serve.add_argument("--transport", choices=("stdio",), default="stdio")
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments independently from command dispatch."""
    return build_parser().parse_args(argv)
