#!/usr/bin/env python3
"""Compatibility entry point for the packaged Antness CLI."""
from __future__ import annotations

import sys
from pathlib import Path

_SOURCE_PACKAGE = Path(__file__).resolve().parent / "src"
if str(_SOURCE_PACKAGE) not in sys.path:
    sys.path.insert(0, str(_SOURCE_PACKAGE))
_PACKAGE_ROOT = _SOURCE_PACKAGE / "antness"
# When imported as ``antness`` this compatibility module must also behave like
# the package so imports resolve to the single implementation under src/antness.
__path__ = [str(_PACKAGE_ROOT)]
exec(compile((_PACKAGE_ROOT / "__init__.py").read_text(encoding="utf-8"),
             str(_PACKAGE_ROOT / "__init__.py"), "exec"), globals())

from antness.cli.app import (  # noqa: E402
    ASCII_LOGO,
    LOGO,
    TAGLINE,
    VERSION,
    main,
    render_banner,
    show_banner,
)

__all__ = ["ASCII_LOGO", "LOGO", "TAGLINE", "VERSION", "main", "render_banner", "show_banner"]


if __name__ == "__main__":
    raise SystemExit(main())
