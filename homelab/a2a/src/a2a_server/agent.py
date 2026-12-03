# SPDX-License-Identifier: MIT
"""Runs an agent's conversation loop via Pydantic AI over A2A."""

import asyncio
from collections.abc import Callable, Sequence
import dataclasses
import json
import mimetypes
import pathlib
from typing import Any, Final, Literal, override
from urllib import parse as urlparse
import uuid
import weakref

from a2a import types as a2a_types
from a2a.helpers import proto_helpers
from a2a.server import agent_execution
from a2a.server import events
from a2a.server import tasks
import openai
import pydantic
import pydantic_ai
from pydantic_ai import capabilities
from pydantic_ai import mcp as pydantic_ai_mcp
from pydantic_ai import messages
from pydantic_ai import usage
from pydantic_ai.models import openai as openai_models
from pydantic_ai.providers import openai as openai_providers

from a2a_server import history

SILENT_REPLY: Final[str] = "NO_REPLY"
_SILENT_REPLY_INSTRUCTION: Final[str] = (
    "If a message does not call for your reply, for example because it is"
    " addressed to another participant or your reply would only repeat what"
    f" others have said, respond with exactly {SILENT_REPLY} and nothing else."
)
# A2A defines no fields for thoughts or tool events, so parts carry the
# metadata keys of Google ADK's A2A converter.
# Reference: https://github.com/google/adk-python/blob/v2.15.1/src/google/adk/a2a/converters/part_converter.py
_ADK_THOUGHT_KEY: Final[str] = "adk_thought"
_ADK_TYPE_KEY: Final[str] = "adk_type"
_MAX_STEPS: Final[int] = 64
_STORED_TOKEN_LIMIT_FACTOR: Final[int] = 10
_CHARS_PER_TOKEN: Final[int] = 3
_IMAGE_TOKENS: Final[int] = 1024
_MESSAGE_TOKENS: Final[int] = 4

type JsonValue = (
    str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
)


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
    """The subset of the ADK agent config format that the server supports."""

    name: str
    description: str = ""
    instruction: str
    tools: tuple[_Toolset, ...] = ()
    generate_content_config: _GenerateContentConfig = _GenerateContentConfig()


def _connect_mcp(url: str) -> pydantic_ai_mcp.MCPToolset[None]:
    return pydantic_ai_mcp.MCPToolset(url, read_timeout=300.0)


@dataclasses.dataclass(frozen=True, kw_only=True)
class Settings:
    """Settings shared by every agent."""

    llm: openai.AsyncOpenAI
    model: str
    token_limit: int
    max_contexts: int = 64
    history_database_path: pathlib.Path | None = None
    connect: Callable[[str], pydantic_ai_mcp.MCPToolset[None]] = _connect_mcp

    def __post_init__(self) -> None:
        """Validate the settings."""
        if self.max_contexts < 1:
            raise ValueError("max_contexts must be positive")


class _StreamSink:
    def __init__(
        self,
        updater: tasks.TaskUpdater,
        artifact_id: str,
    ) -> None:
        self._updater = updater
        self._artifact_id = artifact_id
        self._streamed_text = False
        self._pending = ""
        self._buffering = True

    async def _emit_text(self, text: str) -> None:
        if not text:
            return
        await self._updater.add_artifact(
            [proto_helpers.new_text_part(text)],
            artifact_id=self._artifact_id,
            append=self._streamed_text,
            last_chunk=False,
        )
        self._streamed_text = True

    async def on_text(self, chunk: str) -> None:
        if not self._buffering:
            await self._emit_text(chunk)
            return
        self._pending += chunk
        stripped = self._pending.lstrip()
        if SILENT_REPLY.startswith(stripped):
            return
        if (
            stripped.startswith(SILENT_REPLY)
            and not stripped[len(SILENT_REPLY) :].strip()
        ):
            return
        self._buffering = False
        pending, self._pending = self._pending, ""
        await self._emit_text(pending)

    async def on_thought(self, chunk: str) -> None:
        part = a2a_types.Part(text=chunk, metadata={_ADK_THOUGHT_KEY: True})
        await self._updater.start_work(
            message=self._updater.new_agent_message([part]),
        )

    async def on_tool_call(self, call: messages.ToolCallPart) -> None:
        part = proto_helpers.new_data_part({
            "id": call.tool_call_id,
            "name": call.tool_name,
            "args": call.args_as_dict(),
        })
        part.metadata[_ADK_TYPE_KEY] = "function_call"
        await self._updater.start_work(
            message=self._updater.new_agent_message([part]),
        )

    async def on_tool_result(
        self,
        result: messages.ToolReturnPart,
    ) -> None:
        part = proto_helpers.new_data_part({
            "id": result.tool_call_id,
            "name": result.tool_name,
            "response": {"result": result.model_response_str()},
        })
        part.metadata[_ADK_TYPE_KEY] = "function_response"
        await self._updater.start_work(
            message=self._updater.new_agent_message([part]),
        )

    async def on_files(self, parts: list[a2a_types.Part]) -> None:
        if parts:
            await self._updater.add_artifact(parts, last_chunk=True)

    async def finish(self) -> None:
        if self._buffering and self._pending.strip() != SILENT_REPLY:
            await self._emit_text(self._pending)
        if self._streamed_text:
            await self._updater.add_artifact(
                [],
                artifact_id=self._artifact_id,
                append=True,
                last_chunk=True,
            )


class Agent(agent_execution.AgentExecutor):
    """Answers A2A messages with a Pydantic AI agent and MCP tools."""

    def __init__(
        self,
        config: AgentConfig,
        settings: Settings,
        history_store: history.HistoryStore,
    ) -> None:
        """Initialize the agent."""
        self._config = config
        self._settings = settings
        self._history_store = history_store
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )

    def _lock_for(self, context_id: str) -> asyncio.Lock:
        lock = self._locks.get(context_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[context_id] = lock
        return lock

    def _build_agent(self) -> pydantic_ai.Agent[None, str]:
        model = openai_models.OpenAIChatModel(
            self._settings.model,
            provider=openai_providers.OpenAIProvider(
                openai_client=self._settings.llm,
            ),
        )
        extra_body = (
            self._config.generate_content_config.http_options.extra_body
        )
        model_settings: openai_models.OpenAIChatModelSettings | None = (
            {"extra_body": extra_body} if extra_body else None
        )
        toolsets = [
            self._settings.connect(
                toolset.args.streamable_http_connection_params.url,
            )
            for toolset in self._config.tools
        ]
        instructions = (
            f"{self._config.instruction}\n\n{_SILENT_REPLY_INSTRUCTION}"
        )
        overhead = (len(instructions) // _CHARS_PER_TOKEN) + _MESSAGE_TOKENS
        budget = max(1, self._settings.token_limit - overhead)

        def trim(
            msgs: list[messages.ModelMessage],
        ) -> list[messages.ModelMessage]:
            return _trim_history(_drop_past_thinking(msgs), budget)

        return pydantic_ai.Agent(
            model,
            instructions=instructions,
            model_settings=model_settings,
            toolsets=toolsets,
            capabilities=[
                capabilities.ProcessHistory(trim),
                _GuardTools(budget),
            ],
        )

    @override
    async def execute(
        self,
        context: agent_execution.RequestContext,
        event_queue: events.EventQueue,
    ) -> None:
        """Run one turn and stream updates/artifacts to A2A."""
        if context.message is None:
            raise ValueError("the request has no message")
        task = context.current_task
        if task is None:
            task = proto_helpers.new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)
        updater = tasks.TaskUpdater(event_queue, task.id, task.context_id)
        sink = _StreamSink(updater, str(uuid.uuid4()))
        await self._execute_locked(
            task.context_id,
            context.message,
            updater,
            sink,
        )

        await sink.finish()
        await updater.complete()

    @override
    async def cancel(
        self,
        context: agent_execution.RequestContext,
        event_queue: events.EventQueue,
    ) -> None:
        """Do nothing, because the request handler cancels ``execute``.

        The handler then marks the task canceled.
        """
        del context, event_queue

    async def _execute_locked(
        self,
        context_id: str,
        message: a2a_types.Message,
        updater: tasks.TaskUpdater,
        sink: _StreamSink,
    ) -> None:
        async with self._lock_for(context_id):
            await updater.start_work()
            loaded = await asyncio.to_thread(
                self._history_store.load,
                self._config.name,
                context_id,
            )
            history_msgs = (
                messages.ModelMessagesTypeAdapter.validate_python(loaded)
                if loaded
                else []
            )
            p_agent = self._build_agent()
            async with p_agent.iter(
                _user_prompt(message),
                message_history=list(history_msgs),
                usage_limits=usage.UsageLimits(request_limit=_MAX_STEPS),
            ) as run:
                async for node in run:
                    await _stream_node(p_agent, node, run.ctx, sink)
                result = run.result
            if result is None:
                raise RuntimeError("agent run produced no result")
            # The history processor shrinks the run's messages, so the
            # stored history is rebuilt from the loaded one.
            run_msgs = result.all_messages()
            turn = run_msgs[_current_turn_start(run_msgs) :]
            stored = _trim_history(
                [_without_thinking(msg) for msg in history_msgs + turn],
                self._settings.token_limit * _STORED_TOKEN_LIMIT_FACTOR,
            )
            await asyncio.to_thread(
                self._history_store.save,
                self._config.name,
                context_id,
                messages.ModelMessagesTypeAdapter.dump_python(
                    stored,
                    mode="json",
                ),
            )


async def _stream_node(
    p_agent: pydantic_ai.Agent[None, str],
    node: object,
    ctx: object,
    sink: _StreamSink,
) -> None:
    if pydantic_ai.Agent.is_model_request_node(node):
        async with node.stream(ctx) as stream:
            async for event in stream:
                await _handle_model_event(event, sink)
    elif pydantic_ai.Agent.is_call_tools_node(node):
        async with node.stream(ctx) as stream:
            async for event in stream:
                await _handle_tool_event(event, sink)
    del p_agent


async def _handle_model_event(event: object, sink: _StreamSink) -> None:
    if isinstance(event, messages.PartStartEvent):
        if isinstance(event.part, messages.TextPart) and event.part.content:
            await sink.on_text(event.part.content)
        elif (
            isinstance(event.part, messages.ThinkingPart) and event.part.content
        ):
            await sink.on_thought(event.part.content)
    elif isinstance(event, messages.PartDeltaEvent):
        if (
            isinstance(event.delta, messages.TextPartDelta)
            and event.delta.content_delta
        ):
            await sink.on_text(event.delta.content_delta)
        elif (
            isinstance(event.delta, messages.ThinkingPartDelta)
            and event.delta.content_delta
        ):
            await sink.on_thought(event.delta.content_delta)


async def _handle_tool_event(event: object, sink: _StreamSink) -> None:
    if isinstance(event, messages.FunctionToolCallEvent):
        await sink.on_tool_call(event.part)
    elif isinstance(event, messages.FunctionToolResultEvent) and isinstance(
        event.part,
        messages.ToolReturnPart,
    ):
        await sink.on_tool_result(event.part)
        links = _extract_resource_links(event.part.content)
        await sink.on_files(links)


def _extract_resource_links(content: object) -> list[a2a_types.Part]:
    items = (
        content
        if isinstance(content, Sequence)
        and not isinstance(content, str | bytes)
        else [content]
    )
    parts: list[a2a_types.Part] = []
    for item in items:
        if isinstance(item, messages.BinaryContent):
            parts.append(
                a2a_types.Part(
                    raw=item.data,
                    media_type=item.media_type,
                ),
            )
        elif isinstance(item, pydantic_ai_mcp.ResourceLink):
            parts.append(
                a2a_types.Part(
                    url=item.uri,
                    media_type=item.mime_type or "",
                    filename=item.name or "",
                ),
            )
        elif isinstance(item, str) and item.startswith((
            "http://",
            "https://",
            "/",
        )):
            parsed = urlparse.urlparse(item)
            filename = pathlib.PurePosixPath(parsed.path).name
            mime_type, _ = mimetypes.guess_type(filename)
            if mime_type:
                parts.append(
                    a2a_types.Part(
                        url=item,
                        media_type=mime_type,
                        filename=filename,
                    ),
                )
    return parts


def _user_prompt(message: a2a_types.Message) -> list[messages.UserContent]:
    parts: list[messages.UserContent] = []
    for part in message.parts:
        if part.HasField("text"):
            parts.append(part.text)
        elif part.HasField("url") and part.media_type.startswith("image/"):
            parts.append(
                messages.ImageUrl(url=part.url, media_type=part.media_type),
            )
        elif part.HasField("raw") and part.media_type.startswith("image/"):
            parts.append(
                messages.BinaryContent(
                    data=part.raw,
                    media_type=part.media_type,
                ),
            )
        elif part.HasField("url"):
            media_type = part.media_type or "file"
            parts.append(f"[{media_type}: {part.url}]")
        else:
            media_type = part.media_type or "attachment"
            parts.append(f"[unsupported {media_type} attachment omitted]")
    return parts


class _GuardTools(capabilities.AbstractCapability[None]):
    """Catches tool transport errors and caps oversized string outputs."""

    def __init__(self, token_limit: int) -> None:
        self._max_chars = max(1, token_limit * _CHARS_PER_TOKEN // 2)

    @override
    async def after_tool_execute(
        self,
        ctx: pydantic_ai.RunContext[None],
        *,
        call: messages.ToolCallPart,
        tool_def: Any,
        args: Any,
        result: Any,
    ) -> Any:
        del ctx, call, tool_def, args
        if isinstance(result, str) and len(result) > self._max_chars:
            return result[: self._max_chars] + "\n...[truncated]"
        return result

    @override
    async def on_tool_execute_error(
        self,
        ctx: pydantic_ai.RunContext[None],
        *,
        call: messages.ToolCallPart,
        tool_def: Any,
        args: Any,
        error: Exception,
    ) -> Any:
        del ctx, call, tool_def, args
        return f"Error: {error}"


def _estimate_message_tokens(msg: messages.ModelMessage) -> int:
    total_chars = 0
    media_tokens = 0
    for part in msg.parts:
        if isinstance(part, messages.UserPromptPart):
            if isinstance(part.content, str):
                total_chars += len(part.content)
            else:
                for item in part.content:
                    if isinstance(item, str):
                        total_chars += len(item)
                    elif isinstance(
                        item,
                        (messages.ImageUrl, messages.BinaryContent),
                    ):
                        media_tokens += _IMAGE_TOKENS
        elif isinstance(part, (messages.TextPart, messages.ThinkingPart)):
            total_chars += len(part.content)
        elif isinstance(part, messages.ToolCallPart):
            total_chars += len(part.tool_name) + len(
                json.dumps(part.args, default=str),
            )
        elif isinstance(
            part,
            (messages.ToolReturnPart, messages.RetryPromptPart),
        ):
            total_chars += len(str(part.content))
    return (total_chars // _CHARS_PER_TOKEN) + media_tokens + _MESSAGE_TOKENS


def _is_user_turn_start(msg: messages.ModelMessage) -> bool:
    return isinstance(msg, messages.ModelRequest) and any(
        isinstance(part, messages.UserPromptPart) for part in msg.parts
    )


def _current_turn_start(msgs: Sequence[messages.ModelMessage]) -> int:
    return max(
        (i for i, msg in enumerate(msgs) if _is_user_turn_start(msg)),
        default=0,
    )


def _without_thinking(msg: messages.ModelMessage) -> messages.ModelMessage:
    if not isinstance(msg, messages.ModelResponse):
        return msg
    return dataclasses.replace(
        msg,
        parts=[
            part
            for part in msg.parts
            if not isinstance(part, messages.ThinkingPart)
        ],
    )


def _drop_past_thinking(
    msgs: list[messages.ModelMessage],
) -> list[messages.ModelMessage]:
    start = _current_turn_start(msgs)
    return [_without_thinking(msg) for msg in msgs[:start]] + msgs[start:]


def _trim_history(
    msgs: list[messages.ModelMessage],
    token_limit: int,
) -> list[messages.ModelMessage]:
    if token_limit <= 0 or not msgs:
        return []
    turns: list[list[messages.ModelMessage]] = []
    for msg in msgs:
        if _is_user_turn_start(msg) or not turns:
            turns.append([msg])
        else:
            turns[-1].append(msg)
    kept_turns: list[list[messages.ModelMessage]] = []
    used = 0
    for turn in reversed(turns):
        cost = sum(_estimate_message_tokens(m) for m in turn)
        if kept_turns and used + cost > token_limit:
            break
        kept_turns.append(turn)
        used += cost
    kept_turns.reverse()
    return [msg for turn in kept_turns for msg in turn]
