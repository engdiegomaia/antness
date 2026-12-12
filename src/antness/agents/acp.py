"""Bounded ACP v1 stdio client primitives.

This module does not launch agent processes. Callers provide already-open byte
streams and remain responsible for sandboxing the agent process itself.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from antness import __version__

ACP_PROTOCOL_VERSION = 1
_MAX_MESSAGE_BYTES = 1_048_576
_SUPPORTED_UPDATES = frozenset(
    {
        "user_message_chunk",
        "agent_message_chunk",
        "agent_thought_chunk",
        "tool_call",
        "tool_call_update",
        "plan",
        "plan_update",
        "plan_removed",
        "available_commands_update",
        "current_mode_update",
        "config_option_update",
        "session_info_update",
        "usage_update",
        "notice",
    }
)
_PERMISSION_KINDS = frozenset({"allow_once", "allow_always", "reject_once", "reject_always"})


class ACPError(RuntimeError):
    """Base error for ACP contract, transport, and remote failures."""


class ACPProtocolError(ACPError):
    """The peer sent a message outside the supported ACP v1 subset."""


class ACPRemoteError(ACPError):
    """The ACP peer returned a JSON-RPC error response."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class ACPReader(Protocol):
    async def readline(self) -> bytes: ...


class ACPWriter(Protocol):
    def write(self, data: bytes) -> Any: ...

    async def drain(self) -> None: ...


@dataclass(frozen=True, slots=True)
class ACPAgentInfo:
    """Self-reported peer information; never suitable for security decisions."""

    name: str | None = None
    version: str | None = None


@dataclass(frozen=True, slots=True)
class ACPAgentCapabilities:
    """Capabilities understood by this bounded adapter."""

    load_session: bool = False


@dataclass(frozen=True, slots=True)
class ACPPermissionRequest:
    """Untrusted display data for one agent-originated tool permission request."""

    session_id: str
    tool_call_id: str
    tool_call: dict[str, Any]
    options: tuple[dict[str, str], ...]


PermissionHandler = Callable[[ACPPermissionRequest], Awaitable[str | None] | str | None]
UpdateHandler = Callable[[dict[str, Any]], Awaitable[None] | None]


class ACPStdioClient:
    """An ACP v1 client over injected newline-delimited UTF-8 streams.

    The default permission behavior is denial. A supplied permission handler is
    an authorization boundary and must itself be trusted; only one-shot options
    can be selected. File, terminal, elicitation, and arbitrary command tools
    are not advertised or implemented.
    """

    def __init__(
        self,
        reader: ACPReader,
        writer: ACPWriter,
        *,
        permission_handler: PermissionHandler | None = None,
        update_handler: UpdateHandler | None = None,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._permission_handler = permission_handler
        self._update_handler = update_handler
        self._write_lock = asyncio.Lock()
        self._pending: dict[int | str, asyncio.Future[dict[str, Any]]] = {}
        self._abandoned: set[int | str] = set()
        self._next_id = 1
        self._reader_task: asyncio.Task[None] | None = None
        self._reader_error: BaseException | None = None
        self._initialized = False
        self._session_id: str | None = None
        self._prompt_id: int | str | None = None
        self._prompt_cancel_event: asyncio.Event | None = None
        self._closed = False
        self.agent_info = ACPAgentInfo()
        self.agent_capabilities = ACPAgentCapabilities()

    async def initialize(self) -> ACPAgentInfo:
        """Negotiate ACP v1 while advertising no optional client capabilities."""
        self._ensure_open()
        if self._initialized:
            raise ACPProtocolError("ACP connection is already initialized")
        self._start_reader()
        result = await self._request(
            "initialize",
            {
                "protocolVersion": ACP_PROTOCOL_VERSION,
                "clientCapabilities": {},
                "clientInfo": {"name": "antness-sdk", "version": __version__},
            },
        )
        if _required_int(result, "protocolVersion") != ACP_PROTOCOL_VERSION:
            raise ACPProtocolError("ACP peer selected an unsupported protocol version")
        capabilities = result.get("agentCapabilities", {})
        if not isinstance(capabilities, dict):
            raise ACPProtocolError("ACP agentCapabilities must be an object")
        load_session = capabilities.get("loadSession", False)
        if not isinstance(load_session, bool):
            raise ACPProtocolError("ACP loadSession capability must be a boolean")
        info = result.get("agentInfo") or {}
        if not isinstance(info, dict):
            raise ACPProtocolError("ACP agentInfo must be an object")
        self.agent_info = ACPAgentInfo(
            name=_optional_string(info, "name"),
            version=_optional_string(info, "version"),
        )
        self.agent_capabilities = ACPAgentCapabilities(load_session=load_session)
        self._initialized = True
        return self.agent_info

    async def new_session(self, cwd: str) -> str:
        """Create a session without granting filesystem or MCP capabilities."""
        self._require_initialized()
        if self._session_id is not None:
            raise ACPProtocolError("only one ACP session is supported per connection")
        if not isinstance(cwd, str) or not cwd.startswith("/") or "\x00" in cwd:
            raise ValueError("ACP session cwd must be an absolute POSIX path")
        result = await self._request("session/new", {"cwd": cwd, "mcpServers": []})
        session_id = result.get("sessionId")
        if not isinstance(session_id, str) or not session_id.strip():
            raise ACPProtocolError("ACP session/new response has no valid sessionId")
        self._session_id = session_id
        return session_id

    async def prompt(self, text: str) -> dict[str, Any]:
        """Send one text prompt and return the peer's terminal response."""
        self._require_session()
        if not isinstance(text, str) or not text.strip():
            raise ValueError("ACP prompt text must not be empty")
        if self._prompt_id is not None:
            raise ACPProtocolError("an ACP prompt is already in progress")
        request_id = self._allocate_id()
        self._prompt_id = request_id
        self._prompt_cancel_event = asyncio.Event()
        try:
            result = await self._request(
                "session/prompt",
                {
                    "sessionId": self._session_id,
                    "prompt": [{"type": "text", "text": text}],
                },
                request_id=request_id,
            )
            stop_reason = result.get("stopReason")
            if stop_reason not in {
                "end_turn",
                "max_tokens",
                "max_turn_requests",
                "refusal",
                "cancelled",
            }:
                raise ACPProtocolError("ACP prompt response has an unsupported stopReason")
            return result
        except asyncio.CancelledError:
            if self._prompt_cancel_event is not None:
                self._prompt_cancel_event.set()
            await self._notify("session/cancel", {"sessionId": self._session_id})
            raise
        finally:
            if self._prompt_id == request_id:
                self._prompt_id = None
                self._prompt_cancel_event = None

    async def cancel(self) -> None:
        """Cancel the active prompt turn using ACP's session/cancel notification."""
        self._require_session()
        if self._prompt_id is None:
            raise ACPProtocolError("there is no active ACP prompt to cancel")
        if self._prompt_cancel_event is not None:
            self._prompt_cancel_event.set()
        await self._notify("session/cancel", {"sessionId": self._session_id})

    async def close(self) -> None:
        """Stop local protocol handling and fail pending requests."""
        if self._closed:
            return
        self._closed = True
        error = ACPProtocolError("ACP connection was closed")
        self._fail_pending(error)
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass

    def _start_reader(self) -> None:
        if self._reader_task is None:
            self._reader_task = asyncio.create_task(self._read_loop())

    async def _request(
        self,
        method: str,
        params: dict[str, Any],
        *,
        request_id: int | None = None,
    ) -> dict[str, Any]:
        self._ensure_open()
        self._start_reader()
        current_id = self._allocate_id() if request_id is None else request_id
        if current_id in self._pending:
            raise ACPProtocolError("ACP request ID is already pending")
        future = asyncio.get_running_loop().create_future()
        self._pending[current_id] = future
        try:
            await self._write(
                {"jsonrpc": "2.0", "id": current_id, "method": method, "params": params}
            )
            response = await asyncio.shield(future)
        except asyncio.CancelledError:
            if self._pending.pop(current_id, None) is future:
                if current_id == self._prompt_id:
                    self._abandoned.add(current_id)
                future.cancel()
            raise
        finally:
            if self._pending.get(current_id) is future and future.done():
                self._pending.pop(current_id, None)
        if "error" in response:
            error = response["error"]
            raise ACPRemoteError(error["code"], error["message"], error.get("data"))
        result = response.get("result")
        if not isinstance(result, dict):
            raise ACPProtocolError("ACP method response result must be an object")
        return result

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        await self._write({"jsonrpc": "2.0", "method": method, "params": params})

    async def _write(self, message: dict[str, Any]) -> None:
        encoded = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) + 1 > _MAX_MESSAGE_BYTES:
            raise ACPProtocolError("outgoing ACP message exceeds the size limit")
        async with self._write_lock:
            self._ensure_open()
            self._writer.write(encoded + b"\n")
            await self._writer.drain()

    async def _read_loop(self) -> None:
        try:
            while not self._closed:
                raw = await self._reader.readline()
                if not raw:
                    raise ACPProtocolError("ACP stdio stream closed")
                if len(raw) > _MAX_MESSAGE_BYTES or not raw.endswith(b"\n"):
                    raise ACPProtocolError(
                        "ACP stdio message is oversized or not newline-delimited"
                    )
                try:
                    message = json.loads(
                        raw[:-1].decode("utf-8"),
                        object_pairs_hook=_unique_object,
                        parse_constant=_reject_constant,
                    )
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                    raise ACPProtocolError("ACP stdio message is not valid UTF-8 JSON") from error
                await self._dispatch_message(message)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - fail all pending RPCs on reader failure
            self._reader_error = error
            self._closed = True
            self._fail_pending(error)

    async def _dispatch_message(self, message: Any) -> None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise ACPProtocolError("ACP message must be a JSON-RPC 2.0 object")
        if "method" in message:
            method = message["method"]
            if not isinstance(method, str):
                raise ACPProtocolError("ACP method must be a string")
            if "id" in message:
                request_id = _valid_id(message["id"])
                if method != "session/request_permission":
                    raise ACPProtocolError(f"unsupported ACP peer request: {method}")
                await self._handle_permission(request_id, message.get("params"))
            else:
                if method != "session/update":
                    raise ACPProtocolError(f"unsupported ACP peer notification: {method}")
                await self._handle_update(message.get("params"))
            return

        if "id" not in message or ("result" in message) == ("error" in message):
            raise ACPProtocolError(
                "ACP response must contain an id and exactly one result or error"
            )
        request_id = _valid_id(message["id"])
        if request_id in self._abandoned:
            self._abandoned.discard(request_id)
            return
        future = self._pending.pop(request_id, None)
        if future is None:
            raise ACPProtocolError("ACP response references an unknown request ID")
        if "error" in message:
            error = message["error"]
            if not isinstance(error, dict) or type(error.get("code")) is not int:
                raise ACPProtocolError("ACP JSON-RPC error object is malformed")
            if not isinstance(error.get("message"), str):
                raise ACPProtocolError("ACP JSON-RPC error message is malformed")
        elif not isinstance(message["result"], dict):
            raise ACPProtocolError("ACP result must be an object")
        if not future.done():
            future.set_result(message)

    async def _handle_update(self, params: Any) -> None:
        if not isinstance(params, dict) or params.get("sessionId") != self._session_id:
            raise ACPProtocolError("ACP session/update has an unknown sessionId")
        update = params.get("update")
        if not isinstance(update, dict) or update.get("sessionUpdate") not in _SUPPORTED_UPDATES:
            raise ACPProtocolError("ACP session/update has an unsupported update variant")
        if self._update_handler is not None:
            result = self._update_handler(update)
            if inspect.isawaitable(result):
                await result

    async def _handle_permission(self, request_id: int | str, params: Any) -> None:
        if not isinstance(params, dict) or params.get("sessionId") != self._session_id:
            raise ACPProtocolError("ACP permission request has an unknown sessionId")
        tool_call = params.get("toolCall")
        options = params.get("options")
        if (
            not isinstance(tool_call, dict)
            or not isinstance(tool_call.get("toolCallId"), str)
            or not tool_call["toolCallId"]
        ):
            raise ACPProtocolError("ACP permission request has no valid toolCallId")
        if not isinstance(options, list) or not options:
            raise ACPProtocolError("ACP permission request has no options")
        parsed_options: list[dict[str, str]] = []
        option_ids: set[str] = set()
        for option in options:
            if not isinstance(option, dict):
                raise ACPProtocolError("ACP permission option must be an object")
            option_id, name, kind = (option.get("optionId"), option.get("name"), option.get("kind"))
            if (
                not isinstance(option_id, str)
                or not option_id
                or not isinstance(name, str)
                or kind not in _PERMISSION_KINDS
            ):
                raise ACPProtocolError("ACP permission option is malformed")
            if option_id in option_ids:
                raise ACPProtocolError("ACP permission option IDs must be unique")
            option_ids.add(option_id)
            parsed_options.append({"optionId": option_id, "name": name, "kind": kind})

        selected: str | None = None
        cancel_event = self._prompt_cancel_event
        cancelled = cancel_event is not None and cancel_event.is_set()
        if (
            self._permission_handler is not None
            and self._prompt_id is not None
            and cancel_event is not None
            and not cancelled
        ):
            request = ACPPermissionRequest(
                session_id=self._session_id or "",
                tool_call_id=tool_call["toolCallId"],
                tool_call=tool_call,
                options=tuple(parsed_options),
            )
            try:
                decision = self._permission_handler(request)
            except Exception:  # noqa: BLE001 - authorization callback failures must deny
                decision = None
            if inspect.isawaitable(decision):
                decision_task = asyncio.ensure_future(decision)
                cancel_task = asyncio.create_task(cancel_event.wait())
                done, _ = await asyncio.wait(
                    {decision_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
                )
                if cancel_task in done and cancel_event.is_set():
                    decision_task.cancel()
                    try:
                        await decision_task
                    except asyncio.CancelledError:
                        pass
                    cancelled = True
                    selected = None
                else:
                    cancel_task.cancel()
                    try:
                        selected = decision_task.result()
                    except asyncio.CancelledError:
                        selected = None
                    except Exception:  # noqa: BLE001 - authorization callback failures must deny
                        selected = None
            else:
                selected = decision
        allowed_options = {
            option["optionId"]
            for option in parsed_options
            if option["kind"] in {"allow_once", "reject_once"}
        }
        if cancelled:
            selected = None
        elif selected not in allowed_options:
            selected = next(
                (
                    option["optionId"]
                    for option in parsed_options
                    if option["kind"] == "reject_once"
                ),
                None,
            )
        outcome = (
            {"outcome": "selected", "optionId": selected} if selected else {"outcome": "cancelled"}
        )
        await self._write({"jsonrpc": "2.0", "id": request_id, "result": {"outcome": outcome}})

    def _allocate_id(self) -> int:
        request_id = self._next_id
        self._next_id += 1
        if self._next_id > 2**53:
            raise ACPProtocolError("ACP request ID space is exhausted")
        return request_id

    def _ensure_open(self) -> None:
        if self._closed:
            if self._reader_error is not None:
                raise ACPProtocolError("ACP connection failed") from self._reader_error
            raise ACPProtocolError("ACP connection is closed")

    def _require_initialized(self) -> None:
        self._ensure_open()
        if not self._initialized:
            raise ACPProtocolError("ACP initialize must complete before session methods")

    def _require_session(self) -> None:
        self._require_initialized()
        if self._session_id is None:
            raise ACPProtocolError("ACP session/new must complete before prompt methods")

    def _fail_pending(self, error: BaseException) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(error)
        self._pending.clear()


def _valid_id(value: Any) -> int | str:
    if isinstance(value, str) and value:
        return value
    if type(value) is int and value >= 0:
        return value
    raise ACPProtocolError("ACP request IDs must be non-negative integers or non-empty strings")


def _required_int(value: dict[str, Any], key: str) -> int:
    result = value.get(key)
    if type(result) is not int:
        raise ACPProtocolError(f"ACP {key} must be an integer")
    return result


def _optional_string(value: dict[str, Any], key: str) -> str | None:
    result = value.get(key)
    if result is not None and not isinstance(result, str):
        raise ACPProtocolError(f"ACP {key} must be a string when present")
    return result


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")
