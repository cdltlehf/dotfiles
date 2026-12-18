# SPDX-License-Identifier: Beerware
"""Conversation compaction for A2A agents."""

from collections.abc import AsyncGenerator, Sequence
import contextlib
from typing import Any, Final, override

import pydantic_ai
from pydantic_ai import capabilities
from pydantic_ai import exceptions
from pydantic_ai import messages
from pydantic_ai import models
from pydantic_ai import settings as model_settings_mod
from pydantic_ai.models import wrapper

CHARS_PER_TOKEN: Final[int] = 3
_IMAGE_TOKENS: Final[int] = 1024
_MESSAGE_TOKENS: Final[int] = 4
_LLAMA_OVERFLOW_ERROR: Final[str] = "exceed_context_size_error"
_COMPACTION_HANDLER: Final[str] = "summarizing"
_SUMMARY_INSTRUCTIONS: Final[str] = (
    "Summarize the conversation history so the assistant can continue"
    " accurately. Preserve goals, decisions, constraints, facts, file paths,"
    " identifiers, and open items. If an earlier summary is included, update"
    " and merge it with the new turns. Be concise and factual."
)


def _part_size(
    part: messages.ModelRequestPart | messages.ModelResponsePart,
) -> tuple[int, int]:
    """Return the characters and the media tokens of a message part."""
    match part:
        case messages.UserPromptPart():
            items = (
                [part.content]
                if isinstance(part.content, str)
                else part.content
            )
            chars = sum(len(item) for item in items if isinstance(item, str))
            images = sum(
                isinstance(item, (messages.ImageUrl, messages.BinaryContent))
                for item in items
            )
            result = (chars, _IMAGE_TOKENS * images)
        case messages.TextPart() | messages.ThinkingPart():
            result = (len(part.content), 0)
        case messages.CompactionPart():
            result = (len(part.content or ""), 0)
        case messages.ToolCallPart():
            result = (len(part.tool_name) + len(part.args_as_json_str()), 0)
        case messages.ToolReturnPart():
            result = (
                len(part.model_response_str()),
                _IMAGE_TOKENS * len(part.files),
            )
        case messages.RetryFeedbackPart():
            result = (len(part.model_response()), 0)
        case _:
            result = (0, 0)
    return result


def estimate_message_tokens(msg: messages.ModelMessage) -> int:
    """Estimate the token count of one message."""
    sizes = [_part_size(part) for part in msg.parts]
    total_chars = sum(chars for chars, _ in sizes)
    media_tokens = sum(media for _, media in sizes)
    return (total_chars // CHARS_PER_TOKEN) + media_tokens + _MESSAGE_TOKENS


def is_user_turn_start(msg: messages.ModelMessage) -> bool:
    """Return whether ``msg`` starts a new user turn."""
    return isinstance(msg, messages.ModelRequest) and any(
        isinstance(part, messages.UserPromptPart) for part in msg.parts
    )


def _group_turns(
    msgs: Sequence[messages.ModelMessage],
) -> list[list[messages.ModelMessage]]:
    turns: list[list[messages.ModelMessage]] = []
    for msg in msgs:
        if is_user_turn_start(msg) or not turns:
            turns.append([msg])
        else:
            turns[-1].append(msg)
    return turns


def _is_llama_context_overflow(error: exceptions.ModelAPIError) -> bool:
    """Detect llama-server's nonstandard context overflow error payload."""
    body = error.body
    if not isinstance(body, dict):
        return False
    nested = body.get("error")
    return body.get("type") == _LLAMA_OVERFLOW_ERROR or (
        isinstance(nested, dict) and nested.get("type") == _LLAMA_OVERFLOW_ERROR
    )


def _render_part(
    part: messages.ModelRequestPart | messages.ModelResponsePart,
) -> str:
    match part:
        case messages.CompactionPart():
            rendered = (
                f"Previous summary:\n{part.content}" if part.content else ""
            )
        case messages.UserPromptPart():
            if isinstance(part.content, str):
                rendered = f"User: {part.content}"
            else:
                pieces = [
                    item if isinstance(item, str) else "[attachment]"
                    for item in part.content
                ]
                rendered = f"User: {' '.join(pieces)}"
        case messages.TextPart():
            rendered = f"Assistant: {part.content}"
        case messages.ToolCallPart():
            rendered = f"Tool call {part.tool_name}({part.args_as_json_str()})"
        case messages.ToolReturnPart():
            rendered = (
                f"Tool result ({part.tool_name}): {part.model_response_str()}"
            )
        case _:
            rendered = ""
    return rendered


def _render_transcript(msgs: Sequence[messages.ModelMessage]) -> str:
    lines = [
        rendered
        for msg in msgs
        for part in msg.parts
        if (rendered := _render_part(part))
    ]
    return "\n".join(lines)


def _extract_leading_system_parts(
    msgs: Sequence[messages.ModelMessage],
) -> tuple[list[messages.SystemPromptPart], list[messages.ModelMessage]]:
    if not msgs or not isinstance(msgs[0], messages.ModelRequest):
        return [], list(msgs)
    first = msgs[0]
    system_parts: list[messages.SystemPromptPart] = []
    rest_parts: list[messages.ModelRequestPart] = []
    leading = True
    for part in first.parts:
        if leading and isinstance(part, messages.SystemPromptPart):
            system_parts.append(part)
        else:
            leading = False
            rest_parts.append(part)
    if not system_parts:
        return [], list(msgs)
    remaining = list(msgs[1:])
    if rest_parts:
        remaining.insert(0, messages.ModelRequest(parts=rest_parts))
    return system_parts, remaining


def _split_turns(
    turns: list[list[messages.ModelMessage]],
    keep_budget: int,
) -> tuple[list[messages.ModelMessage], list[messages.ModelMessage]]:
    """Split turns into older messages to summarize and recent turns to keep.

    Always keeps the final turn and never splits mid-turn.
    """
    if len(turns) <= 1:
        return [], [msg for turn in turns for msg in turn]
    kept: list[list[messages.ModelMessage]] = [turns[-1]]
    used = sum(estimate_message_tokens(msg) for msg in turns[-1])
    split_index = len(turns) - 1
    for idx in range(len(turns) - 2, -1, -1):
        cost = sum(estimate_message_tokens(msg) for msg in turns[idx])
        if used + cost > keep_budget:
            break
        kept.append(turns[idx])
        used += cost
        split_index = idx
    if split_index == 0:
        return [], [msg for turn in turns for msg in turn]
    kept.reverse()
    older = [msg for turn in turns[:split_index] for msg in turn]
    recent = [msg for turn in kept for msg in turn]
    return older, recent


def _map_llama_overflow(error: exceptions.ModelAPIError) -> None:
    if not isinstance(
        error,
        exceptions.ModelContextWindowExceededError,
    ) and _is_llama_context_overflow(error):
        # llama-server reports context overflow with the nonstandard
        # exceed_context_size_error type, which Pydantic AI classifies as
        # a plain ModelRequestRejectedError.
        raise exceptions.ModelContextWindowExceededError(
            model_name=error.model_name,
            message=error.message,
            body=error.body,
            provider_error_code=error.provider_error_code,
            provider_error_type=error.provider_error_type,
            retry_after=error.retry_after,
            in_stream=error.in_stream,
        ) from error


class _LlamaOverflowModel(wrapper.WrapperModel):
    """Maps llama-server's overflow error inside the model attempt."""

    @override
    async def request(
        self,
        messages: list[messages.ModelMessage],
        model_settings: model_settings_mod.ModelSettings | None,
        model_request_parameters: models.ModelRequestParameters,
    ) -> messages.ModelResponse:
        try:
            return await self.wrapped.request(
                messages,
                model_settings,
                model_request_parameters,
            )
        except exceptions.ModelAPIError as error:
            _map_llama_overflow(error)
            raise

    @override
    @contextlib.asynccontextmanager
    async def request_stream(
        self,
        messages: list[messages.ModelMessage],
        model_settings: model_settings_mod.ModelSettings | None,
        model_request_parameters: models.ModelRequestParameters,
        run_context: pydantic_ai.RunContext[Any] | None = None,
    ) -> AsyncGenerator[models.StreamedResponse]:
        try:
            async with self.wrapped.request_stream(
                messages,
                model_settings,
                model_request_parameters,
                run_context,
            ) as response_stream:
                yield response_stream
        except exceptions.ModelAPIError as error:
            _map_llama_overflow(error)
            raise


class CompactHistory(capabilities.AbstractCapability[None]):
    """Summarizes older turns when history exceeds budget or overflows."""

    def __init__(self, token_limit: int) -> None:
        """Initialize compaction for an approximate ``token_limit`` budget."""
        self._token_limit = token_limit

    @override
    def get_wrapper_model(self, model: models.Model) -> models.Model:
        return _LlamaOverflowModel(model)

    @override
    async def before_model_request(
        self,
        ctx: pydantic_ai.RunContext[None],
        request_context: capabilities.ModelRequestContext,
    ) -> capabilities.ModelRequestContext:
        if self._token_limit <= 0:
            return request_context
        total = sum(
            estimate_message_tokens(msg) for msg in request_context.messages
        )
        if (
            total > self._token_limit
            and len(_group_turns(request_context.messages)) > 1
        ):
            ctx.request_compaction(reason="threshold")
        return request_context

    @override
    async def compact_history(
        self,
        ctx: pydantic_ai.RunContext[None],
        request: capabilities.CompactionRequest,
    ) -> capabilities.CompactionResult | None:
        del ctx
        system_parts, body_msgs = _extract_leading_system_parts(
            request.messages,
        )
        turns = _group_turns(body_msgs)
        keep_budget = (
            self._token_limit // 4
            if request.reason == "context_overflow"
            else self._token_limit // 2
        )
        older, recent = _split_turns(turns, keep_budget)
        if (
            not older
            and request.reason == "context_overflow"
            and len(turns) > 1
        ):
            older = [msg for turn in turns[:-1] for msg in turn]
            recent = list(turns[-1])
        if not older:
            return None

        transcript = _render_transcript(older)
        if not transcript:
            return None

        prompt = f"Conversation history to summarize:\n\n{transcript}"
        if request.focus:
            prompt = f"Focus: {request.focus}\n\n{prompt}"

        response = await request.conversation_request.model.request(
            [
                messages.ModelRequest(
                    parts=[messages.UserPromptPart(content=prompt)],
                    instructions=_SUMMARY_INSTRUCTIONS,
                ),
            ],
            None,
            models.ModelRequestParameters(),
        )
        summary = (response.text or "").strip()
        if not summary:
            return None

        part = messages.CompactionPart(content=summary)
        summary_msg = messages.ModelRequest(parts=[*system_parts, part])
        return capabilities.CompactionResult(
            messages=[summary_msg, *recent],
            part=part,
            handler=_COMPACTION_HANDLER,
            usage=response.usage,
            kept_from=1,
        )
