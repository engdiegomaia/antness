"""Local MCP stdio adapter for the SDK's implemented read-only project tools."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from antness import __version__
from antness.application.mcp import execute_mcp_operation
from antness.application.projects import diagnose_project, inspect_project, validate_config
from antness.context.search import (
    DEFAULT_MAX_QUERY_BYTES,
    DocumentSearchError,
    DocumentSearchValidationError,
    SearchResult,
    SQLiteDocumentSearch,
)

DEFAULT_MCP_CONTEXT_RESULTS = 10
MAX_MCP_CONTEXT_RESULTS = 20
_TARGET_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"


class ProjectInspectionResult(BaseModel):
    """Stable top-level result for project inspection MCP tools."""

    model_config = ConfigDict(extra="forbid")

    project: str
    tracks: list[str]
    frameworks: list[str]
    configuration: dict[str, Any] | None = None
    configuration_error: str | None = None
    configuration_errors: list[str]


class ProjectValidationResult(BaseModel):
    """Structured project configuration validation outcome."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    errors: list[str]


class ProjectDiagnosticsResult(ProjectInspectionResult):
    """Inspection facts plus host tool availability and diagnostic status."""

    tools: dict[str, str | None]
    status: Literal["ok", "incomplete"]


class ContextSearchRequest(BaseModel):
    """Strict controls for target-scoped MCP context retrieval."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query: str = Field(min_length=1, max_length=DEFAULT_MAX_QUERY_BYTES)
    target_id: str = Field(min_length=1, max_length=128, pattern=_TARGET_ID_PATTERN)
    limit: int = Field(default=DEFAULT_MCP_CONTEXT_RESULTS, ge=1, le=MAX_MCP_CONTEXT_RESULTS)


class ContextSearchResponse(BaseModel):
    """Bounded target-filtered search results with no unbounded document body."""

    model_config = ConfigDict(extra="forbid", strict=True)

    target_id: str = Field(min_length=1, max_length=128, pattern=_TARGET_ID_PATTERN)
    results: tuple[SearchResult, ...] = Field(max_length=MAX_MCP_CONTEXT_RESULTS)


def _inspection_result(inspection: dict[str, Any]) -> ProjectInspectionResult:
    return ProjectInspectionResult(
        project=inspection["project"],
        tracks=inspection["tracks"],
        frameworks=inspection["frameworks"],
        configuration=inspection.get("configuration"),
        configuration_error=inspection.get("configuration_error"),
        configuration_errors=inspection["configuration_errors"],
    )


def create_server(
    project_root: Path,
    *,
    context_search: SQLiteDocumentSearch | None = None,
) -> Any:
    """Create an MCP server scoped to one project and its optional context index."""
    root = project_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("MCP project root must be a directory")
    if context_search is not None:
        if not isinstance(context_search, SQLiteDocumentSearch):
            raise TypeError("context_search must be a validated SQLiteDocumentSearch")
        expected_path = (root / ".antness" / "state" / "context-search.sqlite3").resolve()
        actual_path = context_search.path.resolve(strict=True)
        try:
            actual_path.relative_to(root)
        except ValueError as error:
            raise ValueError("context search database must stay inside the selected project") from error
        if actual_path != expected_path:
            raise ValueError("context search must use the dedicated project context database")
    try:
        from mcp.server import MCPServer
    except ImportError as error:
        raise RuntimeError("MCP support is optional; install antness-sdk[mcp]") from error

    server = MCPServer(
        name="Antness SDK",
        version=__version__,
        instructions=(
            "Project source and configuration inspection tools. These tools do not run project "
            "commands, access targets, or perform hardware operations. Optional context search "
            "requires an indexed project-local database and an exact target ID. Each call records bounded "
            "metadata and a digest (not the result contents) in .antness/state/evidence.sqlite3."
        ),
    )

    @server.tool()
    def project_inspect() -> ProjectInspectionResult:
        """Inspect project markers and its validated Antness configuration."""
        return execute_mcp_operation(
            root,
            "project.inspect",
            lambda: _inspection_result(inspect_project(root)),
        )

    @server.tool()
    def project_validate() -> ProjectValidationResult:
        """Validate the Antness project configuration without writing changes."""
        def validate() -> ProjectValidationResult:
            inspection = inspect_project(root)
            config = inspection.get("configuration")
            errors = (
                [str(inspection["configuration_error"])]
                if "configuration_error" in inspection
                else validate_config(config) if config is not None else inspection["configuration_errors"]
            )
            return ProjectValidationResult(valid=not errors, errors=errors)

        return execute_mcp_operation(root, "project.validate", validate)

    @server.tool()
    def project_diagnose() -> ProjectDiagnosticsResult:
        """Report project markers, configuration status, and host tool availability."""
        return execute_mcp_operation(
            root,
            "doctor",
            lambda: ProjectDiagnosticsResult(**diagnose_project(root)),
        )

    if context_search is not None:
        search_store = context_search

        @server.tool(name="context_search")
        def search_project_context(
            query: Annotated[str, Field(min_length=1, max_length=DEFAULT_MAX_QUERY_BYTES)],
            target_id: Annotated[str, Field(min_length=1, max_length=128, pattern=_TARGET_ID_PATTERN)],
            limit: Annotated[int, Field(ge=1, le=MAX_MCP_CONTEXT_RESULTS)] = DEFAULT_MCP_CONTEXT_RESULTS,
        ) -> ContextSearchResponse:
            """Search only documents explicitly associated with one exact target ID."""
            try:
                request = ContextSearchRequest(query=query, target_id=target_id, limit=limit)
            except ValidationError as error:
                raise ValueError("context search request violates its bounded input contract") from error

            def search() -> ContextSearchResponse:
                try:
                    results = tuple(
                        result.model_copy(update={"target_ids": (request.target_id,)})
                        for result in search_store.search(
                            request.query,
                            target_ids=(request.target_id,),
                            limit=request.limit,
                        )
                    )
                except DocumentSearchValidationError as error:
                    raise ValueError("context search request is invalid") from error
                except DocumentSearchError as error:
                    raise ValueError("context search is unavailable") from error
                return ContextSearchResponse(target_id=request.target_id, results=results)

            return execute_mcp_operation(root, "context.search", search)

    return server


def run_server(project_root: Path) -> None:
    """Run the optional server using MCP stdio only."""
    create_server(project_root).run(transport="stdio")
