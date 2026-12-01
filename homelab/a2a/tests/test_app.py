# SPDX-License-Identifier: MIT
"""Tests for the A2A server through its HTTP API."""

from collections.abc import Iterator
import dataclasses
import json
import pathlib
from typing import Final
import uuid

from a2a import types as a2a_types
from a2a.helpers import proto_helpers
from google.protobuf import json_format
import httpx2
import mcp
from mcp.server import mcpserver
import mcp_types
import openai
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

    replies: list[JsonObject] = dataclasses.field(default_factory=list)
    roles: list[list[str]] = dataclasses.field(default_factory=list)
    requests: list[list[JsonObject]] = dataclasses.field(default_factory=list)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        """Record the message roles of a request and return the next reply."""
        messages = json.loads(request.content)["messages"]
        self.roles.append([message["role"] for message in messages])
        self.requests.append(messages)
        if not self.replies:
            return httpx2.Response(500, json={"error": {"message": "down"}})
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
                        "message": {"role": "assistant", **self.replies.pop(0)},
                    },
                ],
            },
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
    def verbose() -> str:
        """Return a huge payload."""
        return "z" * 5000

    del draw, verbose
    return server


def _write_agent(agents_dir: pathlib.Path, name: str, config: str) -> None:
    agent_dir = agents_dir / name
    agent_dir.mkdir()
    (agent_dir / "root_agent.yaml").write_text(config)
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
                "capabilities": {},
                "defaultInputModes": ["text/plain"],
                "defaultOutputModes": ["text/plain", "image/png"],
                "skills": [],
            },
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
    _write_agent(tmp_path, "plain", "name: plain\ninstruction: Be brief.\n")
    _write_agent(
        tmp_path,
        "tooled",
        "name: tooled\n"
        "instruction: Use tools.\n"
        "tools:\n"
        "  - name: McpToolset\n"
        "    args:\n"
        "      streamable_http_connection_params:\n"
        "        url: http://mcp.invalid/mcp\n",
    )
    mcp_server = _fake_mcp_server()
    settings = agent.Settings(
        llm=openai.AsyncOpenAI(
            api_key="test",
            base_url="http://llm.invalid/v1",
            max_retries=0,
            http_client=openai.DefaultAsyncHttpxClient(
                transport=httpx2.MockTransport(llm.handle),
            ),
        ),
        model="fake",
        token_limit=1000,
        max_contexts=2,
        connect=lambda _url: mcp.Client(mcp_server),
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
    assert _parts(task) == [proto_helpers.new_text_part("Hello.")]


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

    assert _parts(task) == [
        proto_helpers.new_text_part("Here it is."),
        _IMAGE_PART,
    ]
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


def test_keeps_roles_alternating_after_silent_reply(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [{"content": "NO_REPLY"}, {"content": "Sure."}]

    _send(client, "plain", "Bob, your turn.")
    task = _send(client, "plain", "Alice, any thoughts?")

    assert _parts(task) == [proto_helpers.new_text_part("Sure.")]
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


def test_drops_oldest_turns_over_token_limit(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [{"content": "a" * 3000}, {"content": "Short."}]

    _send(client, "plain", "Write a lot.")
    _send(client, "plain", "Now briefly.")

    assert llm.roles[1] == ["system", "user"]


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

    assert _parts(task) == [proto_helpers.new_text_part("Sorry.")]
    assert llm.roles[1] == ["system", "user", "assistant", "tool"]


def test_evicts_least_recently_used_context(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [
        {"content": "A1"},
        {"content": "B1"},
        {"content": "A2"},
        {"content": "C1"},
        {"content": "A3"},
        {"content": "B2"},
    ]

    _send(client, "plain", "hi", context_id="ctx-a")
    _send(client, "plain", "hi", context_id="ctx-b")
    _send(client, "plain", "again", context_id="ctx-a")
    _send(client, "plain", "hi", context_id="ctx-c")

    _send(client, "plain", "still here?", context_id="ctx-a")
    _send(client, "plain", "still here?", context_id="ctx-b")

    assert len(llm.roles[4]) > 2
    assert llm.roles[5] == ["system", "user"]


def test_counts_system_prompt_in_token_budget(
    tmp_path: pathlib.Path,
    llm: FakeLlm,
) -> None:
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    _write_agent(
        agents_dir,
        "wordy",
        f"name: wordy\ninstruction: {'x' * 2400}\n",
    )
    settings = agent.Settings(
        llm=openai.AsyncOpenAI(
            api_key="test",
            base_url="http://llm.invalid/v1",
            max_retries=0,
            http_client=openai.DefaultAsyncHttpxClient(
                transport=httpx2.MockTransport(llm.handle),
            ),
        ),
        model="fake",
        token_limit=1000,
    )
    llm.replies += [{"content": "a" * 800}, {"content": "Short."}]

    with testclient.TestClient(
        app.create_app(agents_dir, settings, _PUBLIC_URL),
    ) as wordy_client:
        _send(wordy_client, "wordy", "First")
        _send(wordy_client, "wordy", "Second")

    assert llm.roles[1] == ["system", "user"]


def test_truncates_oversized_tool_output(
    client: testclient.TestClient,
    llm: FakeLlm,
) -> None:
    llm.replies += [_tool_call("verbose"), {"content": "Done."}]

    task = _send(client, "tooled", "Run verbose.")

    assert _parts(task) == [proto_helpers.new_text_part("Done.")]
    tool_message = llm.requests[1][-1]
    assert tool_message["role"] == "tool"
    content = str(tool_message["content"])
    assert content.endswith("...[truncated]")
    assert len(content) < 5000
