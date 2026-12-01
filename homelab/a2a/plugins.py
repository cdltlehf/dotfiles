# SPDX-License-Identifier: MIT
# ruff: file-ignore[implicit-namespace-package]
"""ADK plugins for the A2A agent server."""

import collections
import json
import os
from typing import Final, override

from google.adk.agents import callback_context as adk_callback_context
from google.adk.agents import invocation_context as adk_invocation_context
from google.adk.events import event as adk_event
from google.adk.models import llm_request as adk_llm_request
from google.adk.models import llm_response as adk_llm_response
from google.adk.plugins import base_plugin
from google.adk.plugins import context_filter_plugin
from google.adk.tools import base_tool
from google.adk.tools import tool_context as adk_tool_context
from google.genai import types

_DEFAULT_TOKEN_LIMIT: Final[int] = 16384
_MEDIA_TOKEN_ESTIMATE: Final[int] = 1024
_CHARS_PER_TOKEN: Final[int] = 3

type JsonValue = (
    str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
)


def _estimate_content_tokens(content: types.Content) -> int:
    """Estimate token count for a single Content message."""
    total_chars = 0
    media_tokens = 0
    for part in content.parts or ():
        if part.text:
            total_chars += len(part.text)
        if part.function_call:
            total_chars += len(
                json.dumps(part.function_call.model_dump(exclude_none=True)),
            )
        if part.function_response:
            total_chars += len(
                json.dumps(
                    part.function_response.model_dump(exclude_none=True),
                ),
            )
        if part.inline_data or part.file_data:
            media_tokens += _MEDIA_TOKEN_ESTIMATE
    return (total_chars // _CHARS_PER_TOKEN) + media_tokens + 4


def _is_user_prompt(content: types.Content) -> bool:
    return content.role == "user" and not any(
        part.function_response is not None for part in (content.parts or ())
    )


def trim_context_by_tokens(
    contents: list[types.Content],
) -> list[types.Content]:
    """Keep the most recent conversation turns within the token budget."""
    limit = int(
        os.environ.get("ADK_HISTORY_TOKEN_LIMIT", str(_DEFAULT_TOKEN_LIMIT)),
    )
    if not contents or limit <= 0:
        return contents

    kept: list[types.Content] = []
    used_tokens = 0
    for item in reversed(contents):
        cost = _estimate_content_tokens(item)
        if kept and used_tokens + cost > limit:
            break
        kept.append(item)
        used_tokens += cost

    kept.reverse()
    while len(kept) > 1 and not _is_user_prompt(kept[0]):
        kept.pop(0)
    return kept


context_filter = context_filter_plugin.ContextFilterPlugin(
    custom_filter=trim_context_by_tokens,
)


def _resource_links(result: JsonValue) -> list[tuple[str, str]]:
    """Return the ``(uri, mime_type)`` of each MCP resource link in a result."""
    if not isinstance(result, dict):
        return []
    content = result.get("content")
    if not isinstance(content, list):
        return []
    links: list[tuple[str, str]] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "resource_link":
            continue
        uri = item.get("uri")
        mime_type = item.get("mimeType")
        if isinstance(uri, str) and isinstance(mime_type, str):
            links.append((uri, mime_type))
    return links


class ResourceLinkPlugin(base_plugin.BasePlugin):
    """Attach MCP resource links as A2A file parts on final responses."""

    def __init__(self, name: str = "resource_links") -> None:
        """Initialize the resource link plugin state."""
        super().__init__(name=name)
        self._pending: dict[str, list[tuple[str, str]]] = (
            collections.defaultdict(list)
        )

    @override
    async def after_tool_callback(
        self,
        *,
        tool: base_tool.BaseTool,
        tool_args: dict[str, JsonValue],
        tool_context: adk_tool_context.ToolContext,
        result: dict[str, JsonValue],
    ) -> dict[str, JsonValue] | None:
        """Record resource links from MCP tool results."""
        del tool, tool_args
        entries = self._pending[tool_context.invocation_id]
        for entry in _resource_links(result):
            if entry not in entries:
                entries.append(entry)
        return None

    @override
    async def on_event_callback(
        self,
        *,
        invocation_context: adk_invocation_context.InvocationContext,
        event: adk_event.Event,
    ) -> adk_event.Event | None:
        """Append pending resource links to the agent's final response event."""
        if (
            event.partial
            or not event.is_final_response()
            or event.content is None
        ):
            return None
        entries = self._pending.pop(invocation_context.invocation_id, None)
        if not entries:
            return None
        parts = list(event.content.parts or ())
        existing_uris = {
            part.file_data.file_uri
            for part in parts
            if part.file_data and part.file_data.file_uri
        }
        for url, mime_type in entries:
            if url not in existing_uris:
                parts.append(
                    types.Part.from_uri(file_uri=url, mime_type=mime_type),
                )
        event.content.parts = parts
        return event

    @override
    async def after_run_callback(
        self,
        *,
        invocation_context: adk_invocation_context.InvocationContext,
    ) -> None:
        """Clear pending resource links if an invocation exits early."""
        self._pending.pop(invocation_context.invocation_id, None)


_SILENT_REPLY: Final[str] = "NO_REPLY"

_SILENT_REPLY_INSTRUCTION: Final[str] = (
    "If a message does not call for your reply, for example because it is"
    " addressed to another participant or your reply would only repeat what"
    f" others have said, respond with exactly {_SILENT_REPLY} and nothing"
    " else."
)


def _is_silent_reply(content: types.Content | None) -> bool:
    """Return whether a model reply consists of the silent-reply token only."""
    parts = (content.parts if content else None) or ()
    if any(part.function_call for part in parts):
        return False
    text = "".join(part.text or "" for part in parts if not part.thought)
    return text.strip() == _SILENT_REPLY


class SilentPlugin(base_plugin.BasePlugin):
    """Let agents skip a turn by replying with ``NO_REPLY``.

    A silent reply becomes an event without content, which ADK's A2A executor
    turns into a completed task without artifacts.
    """

    def __init__(self, name: str = "silent") -> None:
        """Initialize the silent-reply plugin."""
        super().__init__(name=name)

    @override
    async def before_model_callback(
        self,
        *,
        callback_context: adk_callback_context.CallbackContext,
        llm_request: adk_llm_request.LlmRequest,
    ) -> adk_llm_response.LlmResponse | None:
        """Tell the model when and how to reply silently."""
        del callback_context
        llm_request.append_instructions([_SILENT_REPLY_INSTRUCTION])
        return None

    @override
    async def after_model_callback(
        self,
        *,
        callback_context: adk_callback_context.CallbackContext,
        llm_response: adk_llm_response.LlmResponse,
    ) -> adk_llm_response.LlmResponse | None:
        """Replace an exact silent-reply token with an empty response."""
        del callback_context
        if not _is_silent_reply(llm_response.content):
            return None
        return llm_response.model_copy(
            update={"content": types.Content(role="model", parts=[])},
        )
