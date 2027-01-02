# SPDX-License-Identifier: Beerware
"""Tests for the A2A server through its HTTP API."""

import asyncio
import base64
from collections.abc import Callable, Coroutine, Iterator
import dataclasses
import json
import pathlib
import threading
from typing import Any, Final, NoReturn
import uuid

from a2a import types as a2a_types
from a2a.helpers import proto_helpers
from a2a.server import context as server_context
from google.protobuf import json_format
import httpx2
from mcp.server import mcpserver
import mcp_types
import openai
import pydantic
import pydantic_ai
from pydantic_ai import mcp as pydantic_ai_mcp
import pytest
from starlette import testclient

from a2a_server import agent
from a2a_server import app

_PUBLIC_URL: Final = "https://agents.example.test"
_IMAGE_URL: Final = "https://media.example.test/images/cat.png"

type JsonObject = dict[str, object]


@dataclasses.dataclass
class FakeLlm:
    """An OpenAI-compatible endpoint that returns scripted messages."""

    replies: list[JsonObject | httpx2.Response] = dataclasses.field(
        default_factory=list,
    )
    roles: list[list[str]] = dataclasses.field(default_factory=list)
    requests: list[list[JsonObject]] = dataclasses.field(default_factory=list)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        """Record the message roles of a request and return the next reply."""
        payload = json.loads(request.content)
        messages = payload["messages"]
        self.roles.append([message["role"] for message in messages])
        self.requests.append(messages)
        if not self.replies:
            return httpx2.Response(500, json={"error": {"message": "down"}})
        reply = self.replies.pop(0)
        if isinstance(reply, httpx2.Response):
            return reply
        if payload.get("stream"):
            return _sse_response(reply)
        return httpx2.Response(
            200,
            json={
                "id": "completion",
                "object": "chat.completion",
                "created": 0,
                "model": "fake",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", **reply},
                    },
                ],
            },
        )


def _sse_response(reply: JsonObject) -> httpx2.Response:
    chunks: list[dict[str, object]] = []
    reasoning = reply.get("reasoning_content")
    if isinstance(reasoning, str):
        chunks.extend(
            {"reasoning_content": reasoning[offset : offset + 3]}
            for offset in range(0, len(reasoning), 3)
        )
    content = reply.get("content")
    if isinstance(content, str):
        chunks.extend(
            {"content": content[offset : offset + 3]}
            for offset in range(0, len(content), 3)
        )
    tool_calls = reply.get("tool_calls")
    if isinstance(tool_calls, list):
        for index, call in enumerate(tool_calls):
            chunks.append({"tool_calls": [{"index": index, **call}]})
    if not chunks:
        chunks.append({})
    lines = []
    for delta in chunks:
        event = {
            "id": "completion",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "fake",
            "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
        }
        lines.append(f"data: {json.dumps(event)}\n\n")
    lines.append("data: [DONE]\n\n")
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content="".join(lines).encode(),
    )


def _tool_call(name: str, arguments: str = "{}") -> JsonObject:
    return {
        "content": None,
        "tool_calls": [
            {
                "id": "call",
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            },
        ],
    }


def _fake_mcp_server() -> mcpserver.MCPServer:
    server = mcpserver.MCPServer("fake")

    @server.tool()
    def draw() -> mcp_types.CallToolResult:
        """Draw a cat."""
        return mcp_types.CallToolResult(
            content=[
                mcp_types.TextContent(type="text", text="drawn"),
                mcp_types.ResourceLink(
                    type="resource_link",
                    name="cat.png",
                    uri=_IMAGE_URL,
                    mime_type="image/png",
                ),
            ],
        )

    @server.tool()
    def peek() -> mcp_types.CallToolResult:
        """Return inline image bytes."""
        return mcp_types.CallToolResult(
            content=[
                mcp_types.ImageContent(
                    type="image",
                    data=base64.b64encode(b"imgbytes").decode(),
                    mime_type="image/jpeg",
                ),
            ],
        )

    @server.tool()
    def photo() -> mcp_types.CallToolResult:
        """Return a large inline image."""
        return mcp_types.CallToolResult(
            content=[
                mcp_types.ImageContent(
                    type="image",
                    data=base64.b64encode(bytes(30000)).decode(),
                    mime_type="image/png",
                ),
            ],
        )

    @server.tool()
    def verbose() -> str:
        """Return a huge payload."""
        return "z" * 5000

    @server.tool()
    def verbose_json() -> list[dict[str, str]]:
        """Return a huge structured payload."""
        return [{"text": "z" * 100}] * 50

    @server.tool()
    def verbose_dict() -> dict[str, str]:
        """Return a huge dict payload."""
        return {"text": "z" * 5000}

    del draw, peek, photo, verbose, verbose_json, verbose_dict
    return server


_TOOLED_CONFIG: Final = (
    'instruction = "Use tools."\nmcp_servers = ["http://mcp.invalid/mcp"]\n'
)


def _write_agent(agents_dir: pathlib.Path, name: str, config: str) -> None:
    agent_dir = agents_dir / name
    agent_dir.mkdir()
    (agent_dir / "agent.toml").write_text(config)
    (agent_dir / "agent.json").write_text(
        json.dumps(
            {
                "name": name,
                "description": name,
                "version": "0.1.0",
                "supportedInterfaces": [
                    {
                        "url": f"${{PUBLIC_URL}}/a2a/{name}",
                        "protocolBinding": "JSONRPC",
                        "protocolVersion": "1.0",
                    },
                ],
                "capabilities": {"streaming": True},
                "defaultInputModes": ["text/plain"],
                "defaultOutputModes": ["text/plain", "image/png"],
                "skills": [],
            },
        ),
    )


def _openai_client(
    handler: Callable[[httpx2.Request], httpx2.Response]
    | Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]],
) -> openai.AsyncOpenAI:
    return openai.AsyncOpenAI(
        api_key="test",
        base_url="http://llm.invalid/v1",
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(
            transport=httpx2.MockTransport(handler),
        ),
    )


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
def client(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> Iterator[testclient.TestClient]:
    _write_agent(tmp_path, "plain", 'instruction = "Be brief."\n')
    _write_agent(
        tmp_path,
        "tooled",
        _TOOLED_CONFIG,
    )
    mcp_server = _fake_mcp_server()
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
        max_contexts=2,
        connect=lambda _url: pydantic_ai_mcp.MCPToolset(mcp_server),
    )
    with testclient.TestClient(
        app.create_app(tmp_path, settings, _PUBLIC_URL),
    ) as test_client:
        yield test_client


def _request(
    client: testclient.TestClient,
    agent_name: str,
    text: str,
    context_id: str = "context",
) -> dict[str, object]:
    response = client.post(
        f"/a2a/{agent_name}",
        headers={"A2A-Version": "1.0"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "contextId": context_id,
                    "role": "ROLE_USER",
                    "parts": [{"text": text}],
                },
            },
        },
    )
    response.raise_for_status()
    body = response.json()
    assert isinstance(body, dict)
    return body


def _send(
    client: testclient.TestClient,
    agent_name: str,
    text: str,
    context_id: str = "context",
) -> a2a_types.Task:
    body = _request(client, agent_name, text, context_id)
    assert "error" not in body, body
    return json_format.ParseDict(
        body["result"],
        a2a_types.SendMessageResponse(),
    ).task


def _parts(task: a2a_types.Task) -> list[a2a_types.Part]:
    return [part for artifact in task.artifacts for part in artifact.parts]


def _text(task: a2a_types.Task) -> str:
    return "".join(
        part.text
        for part in _parts(task)
        if part.WhichOneof("content") == "text"
    )


def _files(task: a2a_types.Task) -> list[a2a_types.Part]:
    return [
        part for part in _parts(task) if part.WhichOneof("content") != "text"
    ]


_IMAGE_PART: Final = proto_helpers.new_url_part(
    _IMAGE_URL,
    media_type="image/png",
    filename="cat.png",
)


def test_serves_card_with_public_url(client: testclient.TestClient) -> None:
    response = client.get("/a2a/plain/.well-known/agent-card.json")

    response.raise_for_status()
    interface = response.json()["supportedInterfaces"][0]
    assert interface["url"] == f"{_PUBLIC_URL}/a2a/plain"


def test_replies_with_text(client: testclient.TestClient, llm: FakeLlm) -> None:
    llm.replies.append({"content": "Hello."})

    task = _send(client, "plain", "Hi")

    assert task.status.state == a2a_types.TaskState.TASK_STATE_COMPLETED
    assert _text(task) == "Hello."


def test_silent_reply_completes_without_artifact(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies.append({"content": " NO_REPLY\n"})

    task = _send(client, "plain", "Bob, your turn.")

    assert task.status.state == a2a_types.TaskState.TASK_STATE_COMPLETED
    assert _parts(task) == []


def test_attaches_resource_links_to_reply(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [_tool_call("draw"), {"content": "Here it is."}]

    task = _send(client, "tooled", "Draw a cat.")

    assert _text(task) == "Here it is."
    assert _files(task) == [_IMAGE_PART]
    assert llm.roles[1] == ["system", "user", "assistant", "tool"]


def test_attaches_resource_links_to_silent_reply(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [_tool_call("draw"), {"content": "NO_REPLY"}]

    task = _send(client, "tooled", "Draw a cat.")

    assert _parts(task) == [
        _IMAGE_PART,
    ]


def test_attaches_inline_image_content_to_reply(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [_tool_call("peek"), {"content": "Here is the preview."}]

    task = _send(client, "tooled", "Preview it.")

    assert _text(task) == "Here is the preview."
    assert _files(task) == [
        a2a_types.Part(raw=b"imgbytes", media_type="image/jpeg"),
    ]


def test_keeps_roles_alternating_after_silent_reply(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [{"content": "NO_REPLY"}, {"content": "Sure."}]

    _send(client, "plain", "Bob, your turn.")
    task = _send(client, "plain", "Alice, any thoughts?")

    assert _text(task) == "Sure."
    assert llm.roles[1] == ["system", "user", "assistant", "user"]


def test_failed_turn_leaves_no_history(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    failed = _request(client, "plain", "Hi")
    llm.replies.append({"content": "Hello."})
    _send(client, "plain", "Hi again")

    assert "error" in failed
    assert llm.roles[1] == ["system", "user"]


def test_compacts_history_when_over_budget(tmp_path: pathlib.Path) -> None:
    _write_agent(tmp_path, "plain", 'instruction = "Be brief."\n')
    llm = FakeLlm()
    llm.replies += [
        {"content": "a" * 3000},
        {"content": "Summary of turn 1."},
        {"content": "Short."},
        {"content": "Again."},
    ]

    def serve(token_limit: int) -> testclient.TestClient:
        settings = agent.Settings(
            llm=_openai_client(llm.handle),
            model="fake",
            token_limit=token_limit,
            history_database_path=tmp_path / "history.db",
        )
        return testclient.TestClient(
            app.create_app(tmp_path, settings, _PUBLIC_URL),
        )

    with serve(1000) as small_client:
        _send(small_client, "plain", "Write a lot.")
        turn2 = _send(small_client, "plain", "Now briefly.")
    with serve(10000) as large_client:
        turn3 = _send(large_client, "plain", "And again.")

    assert _text(turn2) == "Short."
    assert _text(turn3) == "Again."
    assert len(llm.requests) == 4
    assert "Summary of turn 1." in str(llm.requests[2])
    assert "a" * 3000 not in str(llm.requests[2])
    assert "Summary of turn 1." in str(llm.requests[3])


def test_compacts_history_on_llama_context_overflow(
    tmp_path: pathlib.Path,
) -> None:
    _write_agent(tmp_path, "plain", 'instruction = "Be brief."\n')
    llm = FakeLlm()
    llm.replies += [
        {"content": "Reply 1."},
        httpx2.Response(
            400,
            json={
                "error": {
                    "type": "exceed_context_size_error",
                    "message": "request exceeds the available context size",
                },
            },
        ),
        {"content": "Summary after overflow."},
        {"content": "Recovered."},
    ]
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=10000,
        history_database_path=tmp_path / "history.db",
    )

    with testclient.TestClient(
        app.create_app(tmp_path, settings, _PUBLIC_URL),
    ) as client:
        _send(client, "plain", "First.")
        task = _send(client, "plain", "Second.")

    assert _text(task) == "Recovered."
    assert len(llm.requests) == 4
    assert "Summary after overflow." in str(llm.requests[3])


def test_compacts_history_iteratively(tmp_path: pathlib.Path) -> None:
    _write_agent(tmp_path, "plain", 'instruction = "Be brief."\n')
    llm = FakeLlm()
    llm.replies += [
        {"content": "a" * 3000},
        {"content": "Summary 1."},
        {"content": "b" * 3000},
        {"content": "Summary 1+2."},
        {"content": "Final."},
    ]
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
    )

    with testclient.TestClient(
        app.create_app(tmp_path, settings, _PUBLIC_URL),
    ) as client:
        _send(client, "plain", "Turn 1.")
        _send(client, "plain", "Turn 2.")
        turn3 = _send(client, "plain", "Turn 3.")

    assert _text(turn3) == "Final."
    assert len(llm.requests) == 5
    # Second compaction prompt carries the previous summary forward.
    assert "Previous summary:\nSummary 1." in str(llm.requests[3][1]["content"])
    assert "Summary 1+2." in str(llm.requests[4])
    assert "b" * 3000 not in str(llm.requests[4])


def test_sends_thinking_of_the_current_turn_only(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [
        {
            "reasoning_content": "Plan the drawing.",
            "tool_calls": _tool_call("draw")["tool_calls"],
        },
        {"reasoning_content": "Done drawing.", "content": "Drawn."},
        {"content": "Hello."},
    ]

    _send(client, "tooled", "Draw a cat.")
    _send(client, "tooled", "Hi")

    assert llm.requests[1][2]["reasoning_content"] == "Plan the drawing."
    assert all(
        "reasoning_content" not in message for message in llm.requests[2]
    )


def test_keeps_contexts_apart(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [{"content": "One."}, {"content": "Two."}]

    _send(client, "plain", "First", context_id="first")
    _send(client, "plain", "Second", context_id="second")

    assert llm.roles[1] == ["system", "user"]


def test_returns_bad_tool_arguments_to_model(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [_tool_call("draw", "{oops"), {"content": "Sorry."}]

    task = _send(client, "tooled", "Draw a cat.")

    assert _text(task) == "Sorry."
    assert llm.roles[1] == ["system", "user", "assistant", "tool"]


def test_evicts_least_recently_used_context_per_agent(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [
        {"content": "A1"},
        {"content": "B1"},
        {"content": "T1"},
        {"content": "A2"},
        {"content": "C1"},
        {"content": "A3"},
        {"content": "B2"},
    ]

    _send(client, "plain", "hi", context_id="ctx-a")
    _send(client, "plain", "hi", context_id="ctx-b")
    _send(client, "tooled", "hi", context_id="ctx-t")
    _send(client, "plain", "again", context_id="ctx-a")
    _send(client, "plain", "hi", context_id="ctx-c")

    _send(client, "plain", "still here?", context_id="ctx-a")
    _send(client, "plain", "still here?", context_id="ctx-b")

    assert len(llm.roles[3]) > 2
    assert len(llm.roles[5]) > 2
    assert llm.roles[6] == ["system", "user"]


def _stream_events(
    client: testclient.TestClient,
    agent_name: str,
    text: str,
    context_id: str = "stream-ctx",
) -> list[dict[str, Any]]:
    with client.stream(
        "POST",
        f"/a2a/{agent_name}",
        headers={"A2A-Version": "1.0"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "SendStreamingMessage",
            "params": {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "contextId": context_id,
                    "role": "ROLE_USER",
                    "parts": [{"text": text}],
                },
            },
        },
    ) as response:
        response.raise_for_status()
        return [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]


def _artifact_texts(events: list[dict[str, Any]]) -> list[str]:
    return [
        event["result"]["artifactUpdate"]["artifact"]["parts"][0]["text"]
        for event in events
        if "artifactUpdate" in event.get("result", {})
        and event["result"]["artifactUpdate"]["artifact"].get("parts")
    ]


def _status_parts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        part
        for event in events
        if "statusUpdate" in event.get("result", {})
        for part in event["result"]["statusUpdate"]["status"]
        .get("message", {})
        .get("parts", [])
    ]


def test_counts_system_prompt_in_token_budget(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    _write_agent(
        agents_dir,
        "wordy",
        f'instruction = "{"x" * 2400}"\n',
    )
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
    )
    llm.replies += [
        {"content": "a" * 800},
        {"content": "Turn 1 summary."},
        {"content": "Short."},
    ]

    with testclient.TestClient(
        app.create_app(agents_dir, settings, _PUBLIC_URL),
    ) as wordy_client:
        _send(wordy_client, "wordy", "First")
        _send(wordy_client, "wordy", "Second")

    assert len(llm.requests) == 3
    assert "Turn 1 summary." in str(llm.requests[2])
    assert "a" * 800 not in str(llm.requests[2])


def test_counts_tool_image_as_one_image_in_token_budget(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    _write_agent(tmp_path, "tooled", _TOOLED_CONFIG)
    mcp_server = _fake_mcp_server()
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=3000,
        history_database_path=tmp_path / "history.db",
        connect=lambda _url: pydantic_ai_mcp.MCPToolset(mcp_server),
    )
    llm.replies += [
        _tool_call("photo"),
        {"content": "Took it."},
        {"content": "Sure."},
    ]

    with testclient.TestClient(
        app.create_app(tmp_path, settings, _PUBLIC_URL),
    ) as tooled_client:
        _send(tooled_client, "tooled", "Take a photo.")
        _send(tooled_client, "tooled", "Thanks.")

    assert "tool" in llm.roles[2]


@pytest.mark.parametrize(
    "tool_name",
    ["verbose", "verbose_json", "verbose_dict"],
)
def test_truncates_oversized_tool_output(
    client: testclient.TestClient,
    llm: FakeLlm,
    tool_name: str,
) -> None:
    llm.replies += [_tool_call(tool_name), {"content": "Done."}]

    task = _send(client, "tooled", "Run verbose.")

    assert _text(task) == "Done."
    tool_message = llm.requests[1][-1]
    assert tool_message["role"] == "tool"
    content = str(tool_message["content"])
    assert content.endswith("...[truncated]")
    assert len(content) < 5000


def test_streams_text_chunks_and_suppresses_silent_prefix(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [
        {"content": "Hello world!"},
        {"content": "NO_REPLY"},
        {"content": "NO_IDEA"},
    ]

    events = _stream_events(client, "plain", "Hi")
    chunks = _artifact_texts(events)
    assert len(chunks) > 1
    assert "".join(chunks) == "Hello world!"

    silent_events = _stream_events(client, "plain", "Stay quiet")
    assert not any(
        "artifactUpdate" in event.get("result", {}) for event in silent_events
    )

    diverged_events = _stream_events(client, "plain", "Any idea?")
    diverged = _artifact_texts(diverged_events)
    assert "".join(diverged) == "NO_IDEA"


def test_streams_thinking_as_working_status(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [
        {"reasoning_content": "Let me think.", "content": "Answer."},
    ]

    events = _stream_events(client, "plain", "Think first")
    thoughts = [
        part["text"]
        for part in _status_parts(events)
        if part.get("metadata", {}).get("adk_thought") is True
    ]
    answers = _artifact_texts(events)
    assert "".join(thoughts) == "Let me think."
    assert "".join(answers) == "Answer."


def test_streams_each_tool_call_once_with_complete_arguments(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [
        _tool_call("draw", '{"subject": "cat"}'),
        {"content": "Here it is."},
    ]

    events = _stream_events(client, "tooled", "Draw a cat.")
    calls = [
        part["data"]
        for part in _status_parts(events)
        if part.get("metadata", {}).get("adk_type") == "function_call"
    ]
    assert calls == [{"id": "call", "name": "draw", "args": {"subject": "cat"}}]


def test_rejects_duplicate_tool_names(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    _write_agent(
        agents_dir,
        "dup",
        'instruction = "Use tools."\n'
        'mcp_servers = ["http://mcp-a.invalid/mcp", "http://mcp-b.invalid/mcp"]\n',
    )
    mcp_server = _fake_mcp_server()
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
        connect=lambda _url: pydantic_ai_mcp.MCPToolset(mcp_server),
    )

    with testclient.TestClient(
        app.create_app(agents_dir, settings, _PUBLIC_URL),
    ) as dup_client:
        body = _request(dup_client, "dup", "Hi")

    assert "error" in body


def test_returns_tool_transport_error_to_model(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    async def broken_call(
        ctx: pydantic_ai.RunContext[Any],
        call_tool: pydantic_ai_mcp.CallToolFunc,
        name: str,
        tool_args: dict[str, Any],
    ) -> NoReturn:
        del ctx, call_tool, name, tool_args
        await asyncio.sleep(0)
        raise OSError("connection reset")

    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    _write_agent(
        agents_dir,
        "tooled",
        _TOOLED_CONFIG,
    )
    mcp_server = _fake_mcp_server()
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
        connect=lambda _url: pydantic_ai_mcp.MCPToolset(
            mcp_server,
            process_tool_call=broken_call,
        ),
    )
    llm.replies += [_tool_call("draw"), {"content": "Tool failed."}]

    with testclient.TestClient(
        app.create_app(agents_dir, settings, _PUBLIC_URL),
    ) as broken_client:
        task = _send(broken_client, "tooled", "Draw a cat.")

    assert _text(task) == "Tool failed."


def test_cancel_task_stops_the_turn(tmp_path: pathlib.Path) -> None:
    started = threading.Event()
    cancelled = threading.Event()

    async def slow_handle(request: httpx2.Request) -> httpx2.Response:
        del request
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return httpx2.Response(500)

    _write_agent(tmp_path, "plain", 'instruction = "Be brief."\n')
    settings = agent.Settings(
        llm=_openai_client(slow_handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
    )
    with testclient.TestClient(
        app.create_app(tmp_path, settings, _PUBLIC_URL),
    ) as test_client:

        def call(method: str, params: dict[str, object]) -> dict[str, object]:
            response = test_client.post(
                "/a2a/plain",
                headers={"A2A-Version": "1.0"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": method,
                    "params": params,
                },
            )
            response.raise_for_status()
            body = response.json()
            assert "error" not in body, body
            return body["result"]

        sent = call(
            "SendMessage",
            {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "role": "ROLE_USER",
                    "parts": [{"text": "Hi"}],
                },
                "configuration": {"returnImmediately": True},
            },
        )
        task_id = json_format.ParseDict(
            sent,
            a2a_types.SendMessageResponse(),
        ).task.id
        assert started.wait(5)
        call("CancelTask", {"id": task_id})
        task = json_format.ParseDict(
            call("GetTask", {"id": task_id}),
            a2a_types.Task(),
        )

    assert cancelled.wait(5)
    assert task.status.state == a2a_types.TaskState.TASK_STATE_CANCELED


def test_bounded_task_store_evicts_oldest_terminal_tasks() -> None:
    store = app.BoundedTaskStore(max_tasks=2)
    ctx = server_context.ServerCallContext()

    async def run() -> tuple[object, object, object]:
        for tid, state in (
            ("t1", a2a_types.TaskState.TASK_STATE_COMPLETED),
            ("t2", a2a_types.TaskState.TASK_STATE_WORKING),
            ("t3", a2a_types.TaskState.TASK_STATE_COMPLETED),
        ):
            await store.save(
                a2a_types.Task(
                    id=tid,
                    context_id="c",
                    status=a2a_types.TaskStatus(state=state),
                ),
                ctx,
            )
        return (
            await store.get("t1", ctx),
            await store.get("t2", ctx),
            await store.get("t3", ctx),
        )

    t1, t2, t3 = asyncio.run(run())
    assert t1 is None
    assert t2 is not None
    assert t3 is not None


def test_converts_unsupported_media_parts_to_text_fallback(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies = [{"content": "Received."}]
    response = client.post(
        "/a2a/plain",
        headers={"A2A-Version": "1.0"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "contextId": "media-fallback",
                    "role": "ROLE_USER",
                    "parts": [
                        {"text": "Check these"},
                        {
                            "url": "http://mcp.invalid/media/audio/a.wav",
                            "mediaType": "audio/wav",
                        },
                        {
                            "raw": base64.b64encode(b"mp4bytes").decode(),
                            "mediaType": "video/mp4",
                        },
                    ],
                },
            },
        },
    )
    response.raise_for_status()
    task = response.json()["result"]["task"]
    assert task["status"]["state"] == "TASK_STATE_COMPLETED"
    user_content = llm.requests[0][-1]["content"]
    assert user_content == [
        {"type": "text", "text": "Check these"},
        {
            "type": "text",
            "text": "[audio/wav: http://mcp.invalid/media/audio/a.wav]",
        },
        {
            "type": "text",
            "text": "[unsupported video/mp4 attachment omitted]",
        },
    ]


def test_server_settings_reject_an_empty_model(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    for name, value in {
        "A2A_PUBLIC_URL": _PUBLIC_URL,
        "A2A_LLM_BASE_URL": "http://llm.invalid/v1",
        "A2A_LLM_API_KEY": "test",
        "A2A_LLM_MODEL": "",
        "A2A_HISTORY_TOKEN_LIMIT": "16384",
        "A2A_HISTORY_DATABASE_PATH": str(tmp_path / "history.db"),
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(pydantic.ValidationError, match="llm_model"):
        app.ServerSettings()


def test_create_app_merges_and_overrides_multiple_agent_dirs(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    shared_dir = tmp_path / "shared"
    local_dir = tmp_path / "local"
    empty_dir = tmp_path / "empty"
    shared_dir.mkdir()
    local_dir.mkdir()
    empty_dir.mkdir()

    _write_agent(shared_dir, "alpha", 'instruction = "Shared alpha."\n')
    _write_agent(shared_dir, "beta", 'instruction = "Shared beta."\n')
    _write_agent(local_dir, "beta", 'instruction = "Local beta."\n')
    _write_agent(local_dir, "gamma", 'instruction = "Local gamma."\n')

    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=1000,
        history_database_path=tmp_path / "history.db",
    )
    llm.replies += [{"content": "a"}, {"content": "b"}, {"content": "g"}]

    with testclient.TestClient(
        app.create_app(
            [shared_dir, empty_dir, local_dir],
            settings,
            _PUBLIC_URL,
        ),
    ) as multi_client:
        assert _text(_send(multi_client, "alpha", "hi")) == "a"
        assert _text(_send(multi_client, "beta", "hi")) == "b"
        assert _text(_send(multi_client, "gamma", "hi")) == "g"

    assert [req[0]["content"].splitlines()[0] for req in llm.requests] == [
        "Shared alpha.",
        "Local beta.",
        "Local gamma.",
    ]


def test_preload_skills_inlines_skill_body_without_frontmatter(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    agents_dir = tmp_path / "agents"
    skills_root = agents_dir / "demo" / "skills"
    alpha_dir = skills_root / "alpha"
    beta_dir = skills_root / "beta"
    alpha_dir.mkdir(parents=True)
    beta_dir.mkdir(parents=True)
    (alpha_dir / "SKILL.md").write_text(
        "---\r\nname: alpha\r\ndescription: Alpha skill.\r\n---\r\n\r\n"
        "Always do X.\r\n",
        encoding="utf-8",
    )
    (beta_dir / "SKILL.md").write_text(
        "---\n---\n\nAlways do Y.\n",
        encoding="utf-8",
    )
    (agents_dir / "demo" / "agent.json").write_text(
        json.dumps({"name": "demo", "description": "Demo agent."}),
        encoding="utf-8",
    )
    (agents_dir / "demo" / "agent.toml").write_text(
        f'instruction = "You are Demo."\n'
        f'skill_dirs = ["{skills_root}"]\n'
        f"preload_skills = true\n",
        encoding="utf-8",
    )

    llm.replies.append({"content": "done"})
    settings = agent.Settings(
        llm=_openai_client(llm.handle),
        model="fake",
        token_limit=2000,
        history_database_path=tmp_path / "history.db",
    )

    with testclient.TestClient(
        app.create_app([agents_dir], settings, _PUBLIC_URL),
    ) as client:
        assert _text(_send(client, "demo", "hello")) == "done"

    system_prompt = llm.requests[0][0]["content"]
    assert "## Skill: alpha" in system_prompt
    assert "Always do X." in system_prompt
    assert "## Skill: beta" in system_prompt
    assert "Always do Y." in system_prompt
    assert "description: Alpha skill." not in system_prompt
