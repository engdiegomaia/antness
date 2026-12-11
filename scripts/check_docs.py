#!/usr/bin/env python3
"""Documentation quality gate (DEX-47).

Checks README.md and docs/**/*.md for:

* broken internal links, missing anchors, missing images, and links to pages the site excludes;
* unbalanced or empty code fences;
* JSON and YAML snippets that do not parse (a snippet marked with ``...`` is illustrative);
* capability names (``antness.x.y``) that are neither registered nor an importable module;
* ``antness ...`` command lines that the real CLI parser rejects. Parsing executes nothing.

Each shell snippet is classified as executable_safe, manual, hardware_required,
external_service_required or illustrative. Only commands on a fixed read-only allowlist
are run, inside a temporary empty project, with ``--execute-safe``. Destructive and
hardware snippets are never executed.

    python3 scripts/check_docs.py [--execute-safe]
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import yaml

from antness.cli.parser import build_parser
from antness.policy.defaults import DEFAULT_RISK_ENGINE

FENCE = re.compile(r"^(\s*)(```+|~~~+)\s*([\w+-]*)")
LIQUID_URL = re.compile(r"""\{\{\s*'(/[^']*)'\s*\|\s*relative_url\s*\}\}""")
LINK = re.compile(r"(!?)\[(?:[^\]\[]|\[[^\]]*\])*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
CAPABILITY = re.compile(r"`(antness\.[a-z_]+(?:\.[a-z_]+)+)`")
SHELL_LANGS = {"bash", "sh", "shell", "console", "zsh"}
SAFE_COMMANDS = (("--version",), ("simulate", "list"), ("diagnose", "workflows"), ("evidence", "list"),
                 ("workflow", "list"), ("artifact", "list"), ("capabilities",))
HARDWARE = ("flash", "monitor", "debug", "erase", "probe_cli", "serial_cli", "ssh ", "diagnose linux",
            "--confirm", "dd ", "fw_setenv")
EXTERNAL = ("pip install", "uv tool", "curl ", "wget ", "git clone", "gh ", "docker ", "kas ", "bitbake",
            "west ", "idf.py", "claude ", "codex ")
SITE_EXCLUDED = {ROOT / "docs/README.md"}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def markdown_files() -> list[Path]:
    files = [ROOT / "README.md", ROOT / "CHANGELOG.md", *sorted((ROOT / "docs").rglob("*.md"))]
    return [p for p in files if "_site" not in p.parts and "vendor" not in p.parts]


def slug(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("`", "")
    text = re.sub(r"[^\w\- ]", "", text.strip().lower())
    return text.replace(" ", "-")


def anchors(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    if path not in cache:
        found: set[str] = set()
        counts: dict[str, int] = {}
        in_fence = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            match = HEADING.match(line)
            if match and not in_fence:
                base = slug(match.group(2))
                index = counts.get(base, 0)
                counts[base] = index + 1
                found.add(base if index == 0 else f"{base}-{index}")
            found.update(re.findall(r"""<a\s+(?:name|id)=["']([^"']+)["']""", line))
        cache[path] = found
    return cache[path]


def fences(path: Path) -> tuple[list[tuple[int, str, str]], list[Finding]]:
    blocks: list[tuple[int, str, str]] = []
    findings: list[Finding] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    rel = _rel(path)
    open_at, marker, lang, body = 0, "", "", []
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line)
        if not marker and match:
            open_at, marker, lang, body = number, match.group(2), match.group(3).lower(), []
        elif marker and line.strip().startswith(marker[0] * len(marker)) and not line.strip().strip(marker[0]):
            if not "".join(body).strip():
                findings.append(Finding(rel, open_at, "empty code block"))
            blocks.append((open_at, lang, "\n".join(body)))
            marker = ""
        elif marker:
            body.append(line)
    if marker:
        findings.append(Finding(rel, open_at, "unterminated code fence"))
    return blocks, findings


def check_links(path: Path, cache: dict[Path, set[str]]) -> list[Finding]:
    findings = []
    rel = _rel(path)
    in_fence = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if FENCE.match(line):
            in_fence = not in_fence
        if in_fence:
            continue
        # Jekyll `{{ '/page.html' | relative_url }}` links resolve to docs/page.md
        liquid = [("", "/" + m.lstrip("/").removesuffix(".html") + ".md") for m in LIQUID_URL.findall(line)
                  if m.endswith(".html")]
        # a folder URL is served from its README.md (GitHub Pages readme-index) or index.md
        liquid += [("", "/" + m.strip("/") + ("/README.md" if (ROOT / "docs" / m.strip("/") / "README.md").is_file()
                                              else "/index.md"))
                   for m in LIQUID_URL.findall(line) if m.endswith("/") and m != "/"]
        for bang, target in [*LINK.findall(re.sub(r"`[^`]*`", "", line)), *liquid]:
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("{{"):
                continue
            file_part, _, anchor = target.partition("#")
            destination = (path.parent / file_part).resolve() if file_part else path
            if file_part.startswith("/"):
                destination = (ROOT / "docs" / file_part.lstrip("/")).resolve()
            if not destination.exists():
                findings.append(Finding(rel, number, f"{'image' if bang else 'link'} target missing: {target}"))
                continue
            if destination in SITE_EXCLUDED and path.is_relative_to(ROOT / "docs") and path not in SITE_EXCLUDED:
                findings.append(Finding(rel, number, f"links to a page the site excludes: {target}"))
            if anchor and destination.suffix == ".md" and anchor not in anchors(destination, cache):
                findings.append(Finding(rel, number, f"anchor not found: {target}"))
    return findings


REACHABLE_DIRS = ("guides", "reference", "tutorials")


def _site_targets(path: Path) -> set[Path]:
    """Markdown pages a published page links to (relative, absolute and Liquid links)."""
    found: set[Path] = set()
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        if in_fence:
            continue
        targets = [t for _bang, t in LINK.findall(re.sub(r"`[^`]*`", "", line))]
        for url in LIQUID_URL.findall(line):
            stem = url.strip("/")
            targets.append("/" + (stem.removesuffix(".html") + ".md" if url.endswith(".html")
                                  else stem + "/README.md"))
        for target in targets:
            file_part = target.partition("#")[0]
            if not file_part or re.match(r"^[a-z][a-z0-9+.-]*:", file_part) or file_part.startswith("{{"):
                continue
            base = ROOT / "docs" if file_part.startswith("/") else path.parent
            resolved = (base / file_part.lstrip("/")).resolve()
            if resolved.suffix == ".md" and resolved.is_file():
                found.add(resolved)
    return found


def check_reachability() -> list[Finding]:
    """User-facing pages must be reachable from the home page, the site menu or the sidebar."""
    docs = ROOT / "docs"
    config = yaml.safe_load((docs / "_config.yml").read_text(encoding="utf-8")) or {}
    starts = [docs / "index.md", *[docs / p for p in config.get("header_pages", [])]]
    navigation = docs / "_data" / "navigation.yml"
    if navigation.is_file():  # the site-wide sidebar links every listed page
        sections = (yaml.safe_load(navigation.read_text(encoding="utf-8")) or {}).get("sections", [])
        starts += [docs / item["path"] for section in sections for item in section.get("pages", [])]
    seen: set[Path] = set()
    queue = [p.resolve() for p in starts if p.is_file()]
    while queue:
        page = queue.pop()
        if page in seen or page in SITE_EXCLUDED:
            continue
        seen.add(page)
        queue.extend(_site_targets(page) - seen)
    return [Finding(_rel(page), 1, "not reachable from the site home page or menu")
            for folder in REACHABLE_DIRS for page in sorted((docs / folder).rglob("*.md"))
            if page.resolve() not in seen]


def classify(snippet: str) -> str:
    if "..." in snippet or ("<" in snippet and ">" in snippet) or re.search(r"\[--?[a-z]", snippet):
        return "illustrative"
    lowered = snippet.lower()
    if any(word in lowered for word in HARDWARE):
        return "hardware_required"
    if any(word in lowered for word in EXTERNAL):
        return "external_service_required"
    commands = list(antness_commands(snippet))
    if commands and all(any(argv[:len(safe)] == list(safe) for safe in SAFE_COMMANDS) for argv in commands):
        return "executable_safe"
    return "manual"


def antness_commands(snippet: str) -> list[list[str]]:
    commands = []
    for raw in snippet.replace("\\\n", " ").splitlines():
        line = raw.strip().removeprefix("$ ").split(" #", 1)[0]
        if not line.startswith("antness "):
            continue
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            tokens = list(lexer)
        except ValueError:
            continue
        # pipelines, redirections, command lists and variable expansions are not a single CLI call
        if any(set(token) <= set("();<>|&") for token in tokens) or any("$" in token for token in tokens):
            continue
        commands.append(tokens[1:])
    return commands


def parses(argv: list[str]) -> bool:
    parser = build_parser()
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            parser.parse_args(argv)
        except SystemExit as exit_:
            return exit_.code == 0
    return True


def known_capability(name: str, capabilities: set[str]) -> bool:
    if re.search(r"\.(com|org|net|io|br)(\.|$)", name):
        return True  # a hostname such as antness.example.com, not a capability
    if name in capabilities or any(c.startswith(name + ".") for c in capabilities):
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        parent, _, attribute = name.rpartition(".")
        try:
            return importlib.util.find_spec(parent) is not None and bool(attribute)
        except (ImportError, ValueError):
            return False


def check_file(path: Path, cache: dict[Path, set[str]], capabilities: set[str]) -> tuple[list[Finding], dict[str, int]]:
    rel = _rel(path)
    blocks, findings = fences(path)
    findings += check_links(path, cache)
    stats: dict[str, int] = {}
    for line, lang, body in blocks:
        if lang == "json" and "..." not in body and "//" not in body:
            try:
                json.loads(body)
            except json.JSONDecodeError as error:
                try:  # a documented fragment such as `"targets": [...]` is valid inside an object
                    json.loads("{" + body + "}")
                except json.JSONDecodeError:
                    findings.append(Finding(rel, line, f"invalid JSON example: {error.msg}"))
        if lang in {"yaml", "yml"} and "..." not in body:
            try:
                list(yaml.safe_load_all(body))
            except yaml.YAMLError as error:
                findings.append(Finding(rel, line, f"invalid YAML example: {str(error).splitlines()[0]}"))
        if lang in SHELL_LANGS or (lang == "" and "antness " in body):
            kind = classify(body)
            stats[kind] = stats.get(kind, 0) + 1
            if kind != "illustrative":
                findings += [Finding(rel, line, f"CLI rejects: antness {shlex.join(argv)}")
                             for argv in antness_commands(body) if not parses(argv)]
    text = path.read_text(encoding="utf-8")
    for match in CAPABILITY.finditer(text):
        if not known_capability(match.group(1), capabilities):
            findings.append(Finding(rel, text.count("\n", 0, match.start()) + 1,
                                    f"unknown capability or module: {match.group(1)}"))
    return findings, stats


def execute_safe(files: list[Path]) -> list[Finding]:
    findings = []
    with tempfile.TemporaryDirectory(prefix="antness-docs-") as temp:
        for path in files:
            blocks, _ = fences(path)
            for line, lang, body in blocks:
                if lang not in SHELL_LANGS or classify(body) != "executable_safe":
                    continue
                for argv in antness_commands(body):
                    result = subprocess.run([sys.executable, "-m", "antness", "--project", temp, *argv],
                                            capture_output=True, text=True, timeout=60, check=False)
                    if result.returncode not in (0, 5):
                        findings.append(Finding(_rel(path), line,
                                                f"safe snippet failed ({result.returncode}): antness {shlex.join(argv)}"))
    return findings


def run(execute: bool = False) -> tuple[list[Finding], dict[str, int]]:
    from antness.application.workflow_steps import REGISTRY

    capabilities = {DEFAULT_RISK_ENGINE.registry.definition_for(op).capability.name
                    for op in DEFAULT_RISK_ENGINE.registry.operations}
    capabilities |= {name for name, _version, _handler in REGISTRY.values()}
    cache: dict[Path, set[str]] = {}
    findings: list[Finding] = []
    totals: dict[str, int] = {}
    files = markdown_files()
    for path in files:
        file_findings, stats = check_file(path, cache, capabilities)
        findings += file_findings
        for key, value in stats.items():
            totals[key] = totals.get(key, 0) + value
    findings += check_reachability()
    if execute:
        findings += execute_safe(files)
    return findings, totals


def main() -> int:
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--execute-safe", action="store_true", help="run allowlisted read-only snippets")
    options = arguments.parse_args()
    findings, totals = run(options.execute_safe)
    for finding in findings:
        print(finding)
    print("snippets: " + ", ".join(f"{k} {v}" for k, v in sorted(totals.items())), file=sys.stderr)
    print(f"{len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
