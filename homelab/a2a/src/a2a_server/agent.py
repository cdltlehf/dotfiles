# SPDX-License-Identifier: MIT
"""Runs an agent's conversation loop over an OpenAI-compatible API."""

import asyncio
import base64
import collections
from collections.abc import Callable
import contextlib
import dataclasses
import json
from typing import Final, Literal, override

from a2a import types as a2a_types
from a2a.helpers import proto_helpers
from a2a.server import agent_execution
from a2a.server import events
from a2a.server import tasks
from google.protobuf import json_format
import mcp
import mcp_types
import openai
from openai.types import chat
import pydantic

SILENT_REPLY: Final[str] = "NO_REPLY"
_SILENT_REPLY_INSTRUCTION: Final[str] = (
    "If a message does not call for your reply, for example because it is"
    " addressed to another participant or your reply would only repeat what"
    f" others have said, respond with exactly {SILENT_REPLY} and nothing else."
)
_MAX_STEPS: Final[int] = 16
_CHARS_PER_TOKEN: Final[int] = 3
_IMAGE_TOKENS: Final[int] = 1024
_MESSAGE_TOKENS: Final[int] = 4

type JsonValue = (
    str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
)
type Message = chat.ChatCompletionMessageParam


class _Config(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)


class _ConnectionParams(_Config):
    url: str


class _ToolsetArgs(_Config):
    streamable_http_connection_params: _ConnectionParams


class _Toolset(_Config):
    name: Literal["McpToolset"]
    args: _ToolsetArgs


class _HttpOptions(_Config):
    extra_body: dict[str, JsonValue] = {}


class _GenerateContentConfig(_Config):
    http_options: _HttpOptions = _HttpOptions()


class AgentConfig(_Config):
    """The subset of the ADK agent config format that the server supports.

    Unsupported keys fail validation instead of being ignored.
    """

    name: str
    description: str = ""
    instruction: str
    tools: tuple[_Toolset, ...] = ()
    generate_content_config: _GenerateContentConfig = _GenerateContentConfig()


@dataclasses.dataclass(frozen=True, kw_only=True)
class Settings:
    """Settings shared by every agent.

    Attributes:
        llm: The client of the OpenAI-compatible API.
        model: The model name to request.
        token_limit: The estimated token budget for the conversation history.
        connect: Creates the MCP client for a server URL.
    """

    llm: openai.AsyncOpenAI
    model: str
    token_limit: int
    connect: Callable[[str], mcp.Client] = mcp.Client


class Agent(agent_execution.AgentExecutor):
    """Answers A2A messages with an LLM that can call MCP tools.

    Each A2A context keeps its own history. A turn joins the history only
    when it succeeds, so a failed turn leaves no unanswered user message.
    """

    def __init__(self, config: AgentConfig, settings: Settings) -> None:
        """Initialize the agent."""
        self._config = config
        self._settings = settings
        self._histories: collections.defaultdict[str, list[Message]] = (
            collections.defaultdict(list)
        )
        self._locks: collections.defaultdict[str, asyncio.Lock] = (
            collections.defaultdict(asyncio.Lock)
        )

    @override
    async def execute(
        self,
        context: agent_execution.RequestContext,
        event_queue: events.EventQueue,
    ) -> None:
        """Run one turn and publish the reply as the task's artifact."""
        if context.message is None:
            raise ValueError("the request has no message")
        task = context.current_task
        if task is None:
            task = proto_helpers.new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)
        updater = tasks.TaskUpdater(event_queue, task.id, task.context_id)

        async with self._locks[task.context_id]:
            await updater.start_work()
            history = self._histories[task.context_id]
            turn: list[Message] = [_user_message(context.message)]
            reply, files = await self._run_turn(history, turn)
            history[:] = _trim([*history, *turn], self._settings.token_limit)

        parts = list(files)
        if reply.strip() not in {"", SILENT_REPLY}:
            parts.insert(0, proto_helpers.new_text_part(reply))
        if parts:
            await updater.add_artifact(parts)
        await updater.complete()

    @override
    async def cancel(
        self,
        context: agent_execution.RequestContext,
        event_queue: events.EventQueue,
    ) -> None:
        """Do nothing; the framework stops the turn and marks it canceled."""
        del context, event_queue

    async def _run_turn(
        self,
        history: list[Message],
        turn: list[Message],
    ) -> tuple[str, list[a2a_types.Part]]:
        """Call the LLM and tools until it replies, appending to ``turn``."""
        system: Message = {
            "role": "system",
            "content": f"{self._config.instruction}\n\n{_SILENT_REPLY_INSTRUCTION}",
        }
        files: list[a2a_types.Part] = []
        async with contextlib.AsyncExitStack() as stack:
            clients = [
                await stack.enter_async_context(
                    self._settings.connect(
                        toolset.args.streamable_http_connection_params.url,
                    ),
                )
                for toolset in self._config.tools
            ]
            routes: dict[str, mcp.Client] = {}
            tools: list[chat.ChatCompletionToolUnionParam] = []
            for client in clients:
                for tool in (await client.list_tools()).tools:
                    routes[tool.name] = client
                    tools.append(_function_tool(tool))
            for _ in range(_MAX_STEPS):
                completion = await self._settings.llm.chat.completions.create(
                    model=self._settings.model,
                    messages=[
                        system,
                        *_trim([*history, *turn], self._settings.token_limit),
                    ],
                    tools=tools or openai.omit,
                    extra_body=(
                        self._config.generate_content_config.http_options.extra_body
                    ),
                )
                message = completion.choices[0].message
                calls = [
                    call
                    for call in message.tool_calls or ()
                    if call.type == "function"
                ]
                turn.append(_assistant_message(message.content, calls))
                if not calls:
                    return message.content or "", files
                for call in calls:
                    content, links = await _call_tool(routes, call)
                    files += links
                    turn.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": content,
                        },
                    )
        raise RuntimeError(f"no reply after {_MAX_STEPS} steps")


async def _call_tool(
    routes: dict[str, mcp.Client],
    call: chat.ChatCompletionMessageFunctionToolCall,
) -> tuple[str, list[a2a_types.Part]]:
    """Run a tool call and return its text for the LLM and its media."""
    client = routes.get(call.function.name)
    if client is None:
        return f"Error: unknown tool {call.function.name}", []
    try:
        arguments = json.loads(call.function.arguments or "{}")
        if not isinstance(arguments, dict):
            return "Error: arguments must be a JSON object", []
        result = await client.call_tool(call.function.name, arguments)
    except (json.JSONDecodeError, mcp.MCPError) as error:
        return f"Error: {error}", []
    return _tool_text(result), _resource_links(result)


def _user_message(message: a2a_types.Message) -> Message:
    """Convert an A2A message into an OpenAI user message."""
    content: list[chat.ChatCompletionContentPartParam] = []
    for part in message.parts:
        match part.WhichOneof("content"):
            case "text":
                content.append({"type": "text", "text": part.text})
            case "data":
                content.append(
                    {
                        "type": "text",
                        "text": json_format.MessageToJson(part.data),
                    },
                )
            case "url" if part.media_type.startswith("image/"):
                content.append(
                    {"type": "image_url", "image_url": {"url": part.url}},
                )
            case "raw" if part.media_type.startswith("image/"):
                data = base64.b64encode(part.raw).decode()
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{part.media_type};base64,{data}",
                        },
                    },
                )
            case kind:
                raise ValueError(
                    f"unsupported {kind} part of type {part.media_type!r}",
                )
    return {"role": "user", "content": content}


def _assistant_message(
    content: str | None,
    calls: list[chat.ChatCompletionMessageFunctionToolCall],
) -> Message:
    """Build the history entry for an assistant reply."""
    message: chat.ChatCompletionAssistantMessageParam = {
        "role": "assistant",
        "content": content if calls else content or "",
    }
    if calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            }
            for call in calls
        ]
    return message


def _function_tool(tool: mcp_types.Tool) -> chat.ChatCompletionToolUnionParam:
    """Describe an MCP tool as an OpenAI function tool."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.input_schema,
        },
    }


def _tool_text(result: mcp_types.CallToolResult) -> str:
    """Return the text content of a tool result for the LLM."""
    text = "\n".join(
        item.text
        for item in result.content
        if isinstance(item, mcp_types.TextContent)
    )
    return f"Error: {text}" if result.is_error else text


def _resource_links(result: mcp_types.CallToolResult) -> list[a2a_types.Part]:
    """Return the resource links of a tool result as A2A file parts."""
    return [
        proto_helpers.new_url_part(
            str(item.uri),
            media_type=item.mime_type,
            filename=item.name,
        )
        for item in result.content
        if isinstance(item, mcp_types.ResourceLink)
    ]


def _estimate_tokens(message: Message) -> int:
    """Estimate the tokens of a message from its length."""
    content = message.get("content")
    chars = len(json.dumps(message.get("tool_calls", [])))
    images = 0
    if isinstance(content, str):
        chars += len(content)
    else:
        for part in content or ():
            if part["type"] == "text":
                chars += len(part["text"])
            elif part["type"] == "image_url":
                images += 1
    return chars // _CHARS_PER_TOKEN + images * _IMAGE_TOKENS + _MESSAGE_TOKENS


def _trim(messages: list[Message], limit: int) -> list[Message]:
    """Drop the oldest turns until the messages fit the token budget.

    The cut always falls before a user message, and the latest turn is kept
    whole even when it alone exceeds the budget.
    """
    remaining = sum(_estimate_tokens(message) for message in messages)
    starts = [
        i for i, message in enumerate(messages) if message["role"] == "user"
    ]
    for start, end in zip(starts, [*starts[1:], len(messages)], strict=True):
        if remaining <= limit or end == len(messages):
            return messages[start:]
        remaining -= sum(
            _estimate_tokens(message) for message in messages[start:end]
        )
    return messages
