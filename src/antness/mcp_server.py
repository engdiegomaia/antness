"""Deprecated compatibility alias for :mod:`antness.mcp.server`.

``antness.mcp_server.create_server`` was published in ``docs/reference/PUBLIC_API.md``,
so the name keeps working. It now forwards to the single canonical MCP server. New code
should import from :mod:`antness.mcp.server` directly; this module will be removed in a
future release.
"""
from __future__ import annotations

import warnings

from antness.mcp.server import (
    DEFAULT_MCP_CONTEXT_RESULTS,
    MAX_MCP_CONTEXT_RESULTS,
    ContextSearchRequest,
    ContextSearchResponse,
    ProjectDiagnosticsResult,
    ProjectInspectionResult,
    ProjectValidationResult,
    create_server,
    run_server,
)

__all__ = [
    "DEFAULT_MCP_CONTEXT_RESULTS",
    "MAX_MCP_CONTEXT_RESULTS",
    "ContextSearchRequest",
    "ContextSearchResponse",
    "ProjectDiagnosticsResult",
    "ProjectInspectionResult",
    "ProjectValidationResult",
    "create_server",
    "run_server",
]

warnings.warn(
    "antness.mcp_server is deprecated; import antness.mcp.server instead.",
    DeprecationWarning,
    stacklevel=2,
)
