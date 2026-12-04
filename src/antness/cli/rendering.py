"""Output and branding helpers kept separate from parsing and dispatch."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, TextIO

from antness import __version__ as VERSION

TAGLINE = "Hardware-aware. Agent-native."
_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_CHECKOUT_ROOT = Path(__file__).resolve().parents[3]
_PACKAGE_BRANDING_DIR = _PACKAGE_ROOT / "assets" / "branding"
_CHECKOUT_BRANDING_DIR = _CHECKOUT_ROOT / "assets" / "branding"
_BRANDING_DIR = _PACKAGE_BRANDING_DIR if _PACKAGE_BRANDING_DIR.is_dir() else _CHECKOUT_BRANDING_DIR


def _read_branding(name: str, fallback: str) -> str:
    """Read the canonical editable banner, retaining a legacy-install fallback."""
    try:
        artwork = (_BRANDING_DIR / name).read_text(encoding="utf-8").rstrip()
        tagline = f"  {TAGLINE}"
        if artwork.endswith(tagline):
            artwork = artwork[:-len(tagline)].rstrip()
        return artwork
    except (OSError, UnicodeError):
        return fallback


LOGO = _read_branding("logo-unicode.txt", """        ██      ██
          ██  ██
        ▄████████▄
   ██  ██ ▀██▀ ██  ██
     ▀▄ ▀██████▀ ▄▀
  ▄▄▄▄██▄██████▄██▄▄▄▄
       ▄████████▄
    ▄█▀ ████████ ▀█▄
  ██    ▀██████▀    ██

  ▄▀█ █▄ █ ▀█▀ █▄ █ █▀▀ █▀ █▀
  █▀█ █ ▀█  █  █ ▀█ ██▄ ▄█ ▄█""")
ASCII_LOGO = _read_branding("logo-ascii.txt", r"""       \     /
        \___/
       / o o \
  \___ \_____/ ___/
       /_____\
  ----|_______|----
      /       \
  ___/         \___
      \_______/

    A N T N E S S""")


def render_banner(stream: TextIO, *, no_color: bool = False, columns: int | None = None) -> str:
    """Render the approved logo without requiring external dependencies."""
    if columns is None:
        columns = shutil.get_terminal_size(fallback=(80, 24)).columns
    if columns < max(len(line) for line in LOGO.splitlines()):
        return f"Antness {VERSION}"
    encoding = getattr(stream, "encoding", None) or "ascii"
    try:
        LOGO.encode(encoding)
        artwork = LOGO
    except (UnicodeEncodeError, LookupError):
        artwork = ASCII_LOGO
    footer = f"  {TAGLINE}\n  SDK v{VERSION}"
    if not no_color and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb":
        return f"\033[92m{artwork}\033[0m\n\n{footer}"
    return f"{artwork}\n\n{footer}"


def show_banner(args: argparse.Namespace, stream: TextIO | None = None) -> None:
    """Only print artwork for interactive human-readable commands."""
    if stream is None:
        stream = sys.stdout
    if args.format == "text" and not args.no_banner and stream.isatty():
        print(render_banner(stream, no_color=args.no_color), file=stream)
        print(file=stream)


def emit_output(
    data: Any,
    output_format: str,
    *,
    text: str | None = None,
    stream: TextIO | None = None,
) -> None:
    """Write either stable JSON or a human-readable rendering to one stream."""
    if stream is None:
        stream = sys.stdout
    if output_format == "json":
        print(json.dumps(data, indent=2), file=stream)
    else:
        print(text if text is not None else json.dumps(data, indent=2), file=stream)


def unavailable_result(operation: str, detail: str) -> dict[str, str]:
    """Build a structured non-success result for a recognized unavailable command."""
    return {
        "operation": operation,
        "status": "unavailable",
        "message": detail,
        "validated_on": "host",
    }


def emit_error(message: str, output_format: str, *, code: str = "INVALID_REQUEST") -> None:
    """Keep errors on STDERR for people and emit one JSON object for automation."""
    if output_format == "json":
        emit_output({"status": "error", "error": {"code": code, "message": message}}, "json")
    else:
        print(message, file=sys.stderr)
