# SPDX-License-Identifier: MIT
"""Runs an agent's conversation loop via Pydantic AI over A2A."""

import asyncio
from collections.abc import AsyncIterable, Callable, Iterator, Sequence
import dataclasses
import functools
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
_JSON: Final = pydantic.TypeAdapter(object)
_CHARS_PER_TOKEN: Final[int] = 3
_IMAGE_TOKENS: Final[int] = 1024
_MESSAGE_TOKENS: Final[int] = 4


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
    extra_body: dict[str, pydantic.JsonValue] = {}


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
    history_database_path: pathlib.Path
    max_contexts: int = 64
    connect: Callable[[str], pydantic_ai_mcp.MCPToolset[None]] = _connect_mcp

    def __post_init__(self) -> None:
        """Validate the settings."""
        if self.max_contexts < 1:
            raise ValueError("max_contexts must be positive")


def _collect_urls(value: object) -> Iterator[str]:
    if isinstance(value, str):
        if value.startswith(("http://", "https://", "/")):
            yield value
    elif isinstance(value, list):
        for item in value:
            yield from _collect_urls(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _collect_urls(item)


class _StreamSink:
    def __init__(self, updater: tasks.TaskUpdater) -> None:
        self._updater = updater
        self._artifact_id = str(uuid.uuid4())
        self._streamed_text = False
        self._pending: str | None = ""
        self._pending_files: list[a2a_types.Part] = []
        self._consumed_urls: set[str] = set()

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
        if self._pending is None:
            await self._emit_text(chunk)
            return
        self._pending += chunk
        stripped = self._pending.lstrip()
        if (
            SILENT_REPLY.startswith(stripped)
            or stripped.rstrip() == SILENT_REPLY
        ):
            return
        pending, self._pending = self._pending, None
        await self._emit_text(pending)

    async def _send_status(self, part: a2a_types.Part) -> None:
        await self._updater.start_work(
            message=self._updater.new_agent_message([part]),
        )

    async def on_thought(self, chunk: str) -> None:
        part = a2a_types.Part(text=chunk, metadata={_ADK_THOUGHT_KEY: True})
        await self._send_status(part)

    async def _send_adk_data(
        self,
        adk_type: str,
        payload: dict[str, Any],
    ) -> None:
        part = proto_helpers.new_data_part(payload)
        part.metadata[_ADK_TYPE_KEY] = adk_type
        await self._send_status(part)

    async def finish(self) -> None:
        if self._pending is not None and self._pending.strip() != SILENT_REPLY:
            await self._emit_text(self._pending)
        if self._streamed_text:
            await self._updater.add_artifact(
                [],
                artifact_id=self._artifact_id,
                append=True,
                last_chunk=True,
            )
        final_files = [
            part
            for part in self._pending_files
            if not (part.HasField("url") and part.url in self._consumed_urls)
        ]
        if final_files:
            await self._updater.add_artifact(final_files, last_chunk=True)

    async def handle_stream(
        self,
        ctx: pydantic_ai.RunContext[None],
        stream: AsyncIterable[messages.AgentStreamEvent],
    ) -> None:
        del ctx
        async for event in stream:
            await self._handle_event(event)

    async def _handle_part(self, part: messages.ModelResponsePart) -> None:
        if isinstance(part, messages.TextPart) and part.content:
            await self.on_text(part.content)
        elif isinstance(part, messages.ThinkingPart) and part.content:
            await self.on_thought(part.content)
        elif isinstance(part, messages.ToolCallPart):
            await self._send_adk_data(
                "function_call",
                {
                    "id": part.tool_call_id,
                    "name": part.tool_name,
                    "args": part.args,
                },
            )

    async def _handle_delta(
        self,
        delta: messages.ModelResponsePartDelta,
    ) -> None:
        if isinstance(delta, messages.TextPartDelta) and delta.content_delta:
            await self.on_text(delta.content_delta)
        elif (
            isinstance(delta, messages.ThinkingPartDelta)
            and delta.content_delta
        ):
            await self.on_thought(delta.content_delta)
        elif isinstance(delta, messages.ToolCallPartDelta):
            await self._send_adk_data(
                "function_call",
                {
                    "id": delta.tool_call_id,
                    "name": delta.tool_name_delta,
                    "args": delta.args_delta,
                },
            )

    async def _handle_event(self, event: messages.AgentStreamEvent) -> None:
        if isinstance(event, messages.PartStartEvent):
            await self._handle_part(event.part)
        elif isinstance(event, messages.PartDeltaEvent):
            await self._handle_delta(event.delta)
        elif isinstance(event, messages.FunctionToolCallEvent):
            args = event.part.args_as_dict()
            self._consumed_urls.update(_collect_urls(args))
            await self._send_adk_data(
                "function_call",
                {
                    "id": event.part.tool_call_id,
                    "name": event.part.tool_name,
                    "args": args,
                },
            )
        elif isinstance(event, messages.FunctionToolResultEvent) and isinstance(
            event.part,
            messages.ToolReturnPart,
        ):
            await self._send_adk_data(
                "function_response",
                {
                    "id": event.part.tool_call_id,
                    "name": event.part.tool_name,
                    "response": {"result": event.part.model_response_str()},
                },
            )
            self._pending_files.extend(
                _extract_resource_links(event.part.content),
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

        return pydantic_ai.Agent(
            model,
            instructions=instructions,
            model_settings=model_settings,
            toolsets=toolsets,
            capabilities=[
                capabilities.ProcessHistory(
                    functools.partial(_trim_history, token_limit=budget),
                ),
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
        sink = _StreamSink(updater)
        async with self._lock_for(task.context_id):
            await updater.start_work()
            loaded = await asyncio.to_thread(
                self._history_store.load,
                self._config.name,
                task.context_id,
            )
            history_msgs = (
                messages.ModelMessagesTypeAdapter.validate_json(loaded)
                if loaded is not None
                else []
            )
            result = await self._build_agent().run(
                _user_prompt(context.message),
                message_history=history_msgs,
                usage_limits=usage.UsageLimits(request_limit=_MAX_STEPS),
                event_stream_handler=sink.handle_stream,
            )
            # The history processor shrinks the run's messages, so the
            # stored history is rebuilt from the loaded one.
            run_msgs = result.all_messages()
            turn = run_msgs[_current_turn_start(run_msgs) :]
            stored = history_msgs + [_without_thinking(msg) for msg in turn]
            await asyncio.to_thread(
                self._history_store.save,
                self._config.name,
                task.context_id,
                messages.ModelMessagesTypeAdapter.dump_json(stored).decode(),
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


_MEDIA_PARTS: Final = (
    messages.BinaryContent,
    messages.ImageUrl,
    messages.AudioUrl,
    messages.DocumentUrl,
    messages.VideoUrl,
)


def _has_media(value: object) -> bool:
    if isinstance(value, _MEDIA_PARTS):
        return True
    if isinstance(value, list):
        return any(_has_media(item) for item in value)
    if isinstance(value, dict):
        return any(_has_media(item) for item in value.values())
    return False


class _GuardTools(capabilities.AbstractCapability[None]):
    """Catches tool transport errors and caps oversized outputs."""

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
        text = (
            _JSON.dump_json(result, fallback=str).decode()
            if isinstance(result, dict | list) and not _has_media(result)
            else result
        )
        if isinstance(text, str) and len(text) > self._max_chars:
            return text[: self._max_chars] + "\n...[truncated]"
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
            total_chars += len(part.tool_name) + len(part.args_as_json_str())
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
