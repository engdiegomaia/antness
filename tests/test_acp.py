from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from antness.agents.acp import ACPProtocolError, ACPStdioClient


class MemoryReader:
    def __init__(self) -> None:
        self.messages: asyncio.Queue[bytes] = asyncio.Queue()

    async def readline(self) -> bytes:
        return await self.messages.get()

    async def send(self, value: dict[str, Any] | bytes) -> None:
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        await self.messages.put(raw + (b"" if raw.endswith(b"\n") else b"\n"))


class MemoryWriter:
    def __init__(self) -> None:
        self.messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    def write(self, data: bytes) -> None:
        self._next = json.loads(data)

    async def drain(self) -> None:
        await self.messages.put(self._next)


async def initialize_client(
    client: ACPStdioClient,
    reader: MemoryReader,
    writer: MemoryWriter,
    *,
    version: int = 1,
) -> None:
    task = asyncio.create_task(client.initialize())
    request = await writer.messages.get()
    assert request["method"] == "initialize"
    assert request["params"]["protocolVersion"] == 1
    assert request["params"]["clientCapabilities"] == {}
    await reader.send(
        {
            "jsonrpc": "2.0",
            "id": request["id"],
            "result": {
                "protocolVersion": version,
                "agentCapabilities": {"loadSession": False},
                "agentInfo": {"name": "fixture", "version": "1"},
            },
        }
    )
    if version == 1:
        await task
    else:
        with pytest.raises(ACPProtocolError, match="unsupported protocol version"):
            await task


async def create_session(client: ACPStdioClient, reader: MemoryReader, writer: MemoryWriter) -> str:
    task = asyncio.create_task(client.new_session("/workspace/project"))
    request = await writer.messages.get()
    assert request["method"] == "session/new"
    assert request["params"] == {"cwd": "/workspace/project", "mcpServers": []}
    await reader.send({"jsonrpc": "2.0", "id": request["id"], "result": {"sessionId": "session-1"}})
    return await task


def test_acp_v1_session_prompt_update_and_permission_default_to_reject() -> None:
    async def scenario() -> None:
        reader, writer = MemoryReader(), MemoryWriter()
        updates: list[dict[str, Any]] = []
        client = ACPStdioClient(reader, writer, update_handler=updates.append)
        await initialize_client(client, reader, writer)
        assert await create_session(client, reader, writer) == "session-1"

        prompt = asyncio.create_task(client.prompt("inspect this project"))
        request = await writer.messages.get()
        assert request["method"] == "session/prompt"
        assert request["params"]["prompt"] == [{"type": "text", "text": "inspect this project"}]

        await reader.send(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": "session-1",
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "hello"},
                    },
                },
            }
        )
        await reader.send(
            {
                "jsonrpc": "2.0",
                "id": "permission-1",
                "method": "session/request_permission",
                "params": {
                    "sessionId": "session-1",
                    "toolCall": {"toolCallId": "tool-1"},
                    "options": [
                        {"optionId": "allow", "name": "Allow once", "kind": "allow_once"},
                        {"optionId": "reject", "name": "Reject once", "kind": "reject_once"},
                        {"optionId": "remember", "name": "Always allow", "kind": "allow_always"},
                    ],
                },
            }
        )
        permission = await writer.messages.get()
        assert permission["id"] == "permission-1"
        assert permission["result"]["outcome"] == {"outcome": "selected", "optionId": "reject"}
        assert updates == [
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "hello"}}
        ]

        await reader.send(
            {"jsonrpc": "2.0", "id": request["id"], "result": {"stopReason": "end_turn"}}
        )
        assert (await prompt)["stopReason"] == "end_turn"
        await client.close()

    asyncio.run(scenario())


def test_acp_permission_callback_can_select_only_a_one_shot_option() -> None:
    async def scenario() -> None:
        reader, writer = MemoryReader(), MemoryWriter()
        observed: list[Any] = []

        def authorize(request: Any) -> str:
            observed.append(request)
            assert request.tool_call["kind"] == "execute"
            return "allow-once"

        client = ACPStdioClient(reader, writer, permission_handler=authorize)
        await initialize_client(client, reader, writer)
        await create_session(client, reader, writer)
        prompt = asyncio.create_task(client.prompt("inspect"))
        request = await writer.messages.get()
        await reader.send(
            {
                "jsonrpc": "2.0",
                "id": 17,
                "method": "session/request_permission",
                "params": {
                    "sessionId": "session-1",
                    "toolCall": {"toolCallId": "tool-2", "kind": "execute"},
                    "options": [
                        {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                        {"optionId": "allow-always", "name": "Always", "kind": "allow_always"},
                        {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"},
                    ],
                },
            }
        )
        response = await writer.messages.get()
        assert response["result"]["outcome"] == {
            "outcome": "selected",
            "optionId": "allow-once",
        }
        assert observed[0].tool_call_id == "tool-2"
        await reader.send(
            {"jsonrpc": "2.0", "id": request["id"], "result": {"stopReason": "end_turn"}}
        )
        await prompt
        await client.close()

    asyncio.run(scenario())


def test_acp_cancellation_cancels_pending_permission_callback() -> None:
    async def scenario() -> None:
        reader, writer = MemoryReader(), MemoryWriter()
        callback_started = asyncio.Event()

        async def authorize(_request: Any) -> str:
            callback_started.set()
            await asyncio.Event().wait()
            return "allow"

        client = ACPStdioClient(reader, writer, permission_handler=authorize)
        await initialize_client(client, reader, writer)
        await create_session(client, reader, writer)
        prompt = asyncio.create_task(client.prompt("run a tool"))
        request = await writer.messages.get()
        await reader.send(
            {
                "jsonrpc": "2.0",
                "id": 91,
                "method": "session/request_permission",
                "params": {
                    "sessionId": "session-1",
                    "toolCall": {"toolCallId": "tool-1"},
                    "options": [
                        {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "reject", "name": "Reject", "kind": "reject_once"},
                    ],
                },
            }
        )
        await callback_started.wait()
        await client.cancel()
        cancel_notification = await writer.messages.get()
        assert cancel_notification["method"] == "session/cancel"
        permission_response = await writer.messages.get()
        assert permission_response["id"] == 91
        assert permission_response["result"]["outcome"] == {"outcome": "cancelled"}
        await reader.send(
            {"jsonrpc": "2.0", "id": request["id"], "result": {"stopReason": "cancelled"}}
        )
        assert (await prompt)["stopReason"] == "cancelled"
        await client.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        (b"[]\n", "JSON-RPC 2.0 object"),
        (b'{"jsonrpc":"2.0","id":1,"method":"unknown"}\n', "unsupported ACP peer request"),
        (
            b'{"jsonrpc":"2.0","method":"session/unknown","params":{}}\n',
            "unsupported ACP peer notification",
        ),
        (b'{"jsonrpc":"2.0","jsonrpc":"1.0"}\n', "valid UTF-8 JSON"),
        (b'{"jsonrpc":"2.0","method":"session/update","params":{}}\n', "unknown sessionId"),
        (
            b'{"jsonrpc":"2.0","id":3,"method":"session/request_permission","params":{"sessionId":"session-1","toolCall":{"toolCallId":"tool"},"options":[{"optionId":"same","name":"Allow","kind":"allow_once"},{"optionId":"same","name":"Reject","kind":"reject_once"}]}}\n',
            "option IDs must be unique",
        ),
    ],
)
def test_acp_malformed_or_unsupported_peer_message_fails_closed(raw: bytes, match: str) -> None:
    async def scenario() -> None:
        reader, writer = MemoryReader(), MemoryWriter()
        client = ACPStdioClient(reader, writer)
        await initialize_client(client, reader, writer)
        await create_session(client, reader, writer)

        task = asyncio.create_task(client.prompt("hello"))
        await writer.messages.get()
        await reader.send(raw)
        with pytest.raises(ACPProtocolError, match=match):
            await task
        await client.close()

    asyncio.run(scenario())


def test_acp_requires_initialization_and_absolute_session_path() -> None:
    async def scenario() -> None:
        reader, writer = MemoryReader(), MemoryWriter()
        client = ACPStdioClient(reader, writer)
        with pytest.raises(ACPProtocolError, match="initialize"):
            await client.new_session("/workspace")
        await initialize_client(client, reader, writer)
        with pytest.raises(ValueError, match="absolute POSIX path"):
            await client.new_session("relative")
        await client.close()

    asyncio.run(scenario())


def test_acp_prompt_cancellation_sends_session_cancel() -> None:
    async def scenario() -> None:
        reader, writer = MemoryReader(), MemoryWriter()
        client = ACPStdioClient(reader, writer)
        await initialize_client(client, reader, writer)
        await create_session(client, reader, writer)
        prompt = asyncio.create_task(client.prompt("wait"))
        await writer.messages.get()
        prompt.cancel()
        with pytest.raises(asyncio.CancelledError):
            await prompt
        cancel = await writer.messages.get()
        assert cancel == {
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": "session-1"},
        }
        await client.close()

    asyncio.run(scenario())
