# SPDX-License-Identifier: Beerware
"""Serves every agent in a directory over A2A JSON-RPC."""

import argparse
import collections
from collections.abc import Sequence
import logging
import pathlib
import tomllib
from typing import override

from a2a import types as a2a_types
from a2a.server import context as server_context
from a2a.server import request_handlers
from a2a.server import routes
from a2a.server import tasks
from a2a.utils import constants
from google.protobuf import json_format
import openai
import pydantic
import pydantic_settings
from starlette import applications
import uvicorn

from a2a_server import agent
from a2a_server import history

_PUBLIC_URL_PLACEHOLDER = "${PUBLIC_URL}"
_DEFAULT_MAX_TASKS = 256


class BoundedTaskStore(tasks.InMemoryTaskStore):
    """In-memory task store that evicts oldest terminal tasks past a cap."""

    def __init__(self, max_tasks: int = _DEFAULT_MAX_TASKS) -> None:
        """Initialize the task store capped at ``max_tasks``."""
        super().__init__()
        self._max_tasks = max_tasks
        self._states: collections.OrderedDict[str, a2a_types.TaskState] = (
            collections.OrderedDict()
        )

    @override
    async def save(
        self,
        task: a2a_types.Task,
        context: server_context.ServerCallContext,
    ) -> None:
        await super().save(task, context)
        self._states[task.id] = task.status.state
        self._states.move_to_end(task.id)
        while len(self._states) > self._max_tasks:
            evict_id = next(
                (
                    tid
                    for tid, state in self._states.items()
                    if state in constants.TERMINAL_TASK_STATES
                ),
                None,
            )
            if evict_id is None:
                break
            del self._states[evict_id]
            await super().delete(evict_id, context)

    @override
    async def delete(
        self,
        task_id: str,
        context: server_context.ServerCallContext,
    ) -> None:
        self._states.pop(task_id, None)
        await super().delete(task_id, context)


class ServerSettings(pydantic_settings.BaseSettings):
    """Reads ``A2A_*`` variables; empty values count as unset."""

    model_config = pydantic_settings.SettingsConfigDict(
        env_prefix="A2A_",
        env_ignore_empty=True,
        frozen=True,
    )

    public_url: str = pydantic.Field(
        description="Origin that agent cards advertise.",
    )
    llm_base_url: str = pydantic.Field(
        description="OpenAI-compatible base URL of the LLM.",
    )
    llm_api_key: pydantic.SecretStr = pydantic.Field(
        description="API key of the LLM.",
    )
    llm_model: str = pydantic.Field(description="Model that agents call.")
    history_token_limit: int = pydantic.Field(
        gt=0,
        description="Tokens of conversation history sent to the LLM.",
    )
    history_database_path: pathlib.Path = pydantic.Field(
        description="SQLite database of conversation history.",
    )


def create_app(
    agents_dirs: pathlib.Path | Sequence[pathlib.Path],
    settings: agent.Settings,
    public_url: str,
) -> applications.Starlette:
    """Create the app that serves each agent under ``/a2a/<name>``.

    Each agent directory holds an ``agent.toml`` config and an
    ``agent.json`` card, where ``${PUBLIC_URL}`` stands for ``public_url``.
    When multiple directories are given, later entries override earlier ones
    with the same agent name.
    """
    dirs = (
        (agents_dirs,) if isinstance(agents_dirs, pathlib.Path) else agents_dirs
    )
    config_paths: dict[str, pathlib.Path] = {}
    for agents_dir in dirs:
        for config_path in sorted(agents_dir.glob("*/agent.toml")):
            config_paths[config_path.parent.name] = config_path
    if not config_paths:
        raise ValueError(f"no agents in {dirs}")
    history_store = history.HistoryStore(
        settings.history_database_path,
        settings.max_contexts,
    )
    app_routes = []
    for agent_name, config_path in sorted(config_paths.items()):
        agent_dir = config_path.parent
        config = agent.AgentConfig.model_validate(
            tomllib.loads(config_path.read_text()),
        )
        card = json_format.Parse(
            (agent_dir / "agent.json")
            .read_text()
            .replace(_PUBLIC_URL_PLACEHOLDER, public_url.rstrip("/")),
            a2a_types.AgentCard(),
        )
        handler = request_handlers.DefaultRequestHandler(
            agent_executor=agent.Agent(
                agent_name,
                config,
                settings,
                history_store,
            ),
            task_store=BoundedTaskStore(),
            agent_card=card,
        )
        path = f"/a2a/{agent_name}"
        app_routes += routes.create_agent_card_routes(
            card,
            card_url=f"{path}/.well-known/agent-card.json",
        )
        app_routes += routes.create_jsonrpc_routes(handler, rpc_url=path)
    return applications.Starlette(routes=app_routes)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the A2A server."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="a2a-server")
    parser.add_argument("agents_dirs", nargs="+", type=pathlib.Path)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    server_settings = ServerSettings()
    settings = agent.Settings(
        llm=openai.AsyncOpenAI(
            api_key=server_settings.llm_api_key.get_secret_value(),
            base_url=server_settings.llm_base_url,
        ),
        model=server_settings.llm_model,
        token_limit=server_settings.history_token_limit,
        history_database_path=server_settings.history_database_path,
    )
    app = create_app(args.agents_dirs, settings, server_settings.public_url)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
