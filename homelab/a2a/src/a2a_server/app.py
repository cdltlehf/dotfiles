# SPDX-License-Identifier: MIT
"""Serves every agent in a directory over A2A JSON-RPC."""

import argparse
import collections
from collections.abc import Sequence
import logging
import os
import pathlib
from typing import override

from a2a import types as a2a_types
from a2a.server import context as server_context
from a2a.server import request_handlers
from a2a.server import routes
from a2a.server import tasks
from google.protobuf import json_format
import openai
from starlette import applications
import uvicorn
import yaml

from a2a_server import agent
from a2a_server import history

_PUBLIC_URL_PLACEHOLDER = "${PUBLIC_URL}"
_DEFAULT_MAX_TASKS = 256
_TERMINAL_TASK_STATES = frozenset({
    a2a_types.TaskState.TASK_STATE_COMPLETED,
    a2a_types.TaskState.TASK_STATE_FAILED,
    a2a_types.TaskState.TASK_STATE_CANCELED,
    a2a_types.TaskState.TASK_STATE_REJECTED,
})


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
                    if state in _TERMINAL_TASK_STATES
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


def create_app(
    agents_dir: pathlib.Path,
    settings: agent.Settings,
    public_url: str,
) -> applications.Starlette:
    """Create the app that serves each agent under ``/a2a/<name>``.

    Each agent directory holds a ``root_agent.yaml`` config and an
    ``agent.json`` card, where ``${PUBLIC_URL}`` stands for ``public_url``.
    """
    history_store: history.HistoryStore = (
        history.SqliteHistoryStore(
            settings.history_database_path,
            settings.max_contexts,
        )
        if settings.history_database_path is not None
        else history.InMemoryHistoryStore(settings.max_contexts)
    )
    app_routes = []
    for config_path in sorted(agents_dir.glob("*/root_agent.yaml")):
        agent_dir = config_path.parent
        config = agent.AgentConfig.model_validate(
            yaml.safe_load(config_path.read_text()),
        )
        card = json_format.Parse(
            (agent_dir / "agent.json")
            .read_text()
            .replace(_PUBLIC_URL_PLACEHOLDER, public_url.rstrip("/")),
            a2a_types.AgentCard(),
        )
        handler = request_handlers.DefaultRequestHandler(
            agent_executor=agent.Agent(config, settings, history_store),
            task_store=BoundedTaskStore(),
            agent_card=card,
        )
        path = f"/a2a/{agent_dir.name}"
        app_routes += routes.create_agent_card_routes(
            card,
            card_url=f"{path}/.well-known/agent-card.json",
        )
        app_routes += routes.create_jsonrpc_routes(handler, rpc_url=path)
    if not app_routes:
        raise ValueError(f"no agents in {agents_dir}")
    return applications.Starlette(routes=app_routes)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the A2A server."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="a2a-server")
    parser.add_argument("agents_dir", type=pathlib.Path)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    history_db = os.environ.get("A2A_HISTORY_DATABASE_PATH", "")
    settings = agent.Settings(
        llm=openai.AsyncOpenAI(
            api_key=os.environ["A2A_LLM_API_KEY"],
            base_url=os.environ["A2A_LLM_BASE_URL"],
        ),
        model=os.environ["A2A_LLM_MODEL"],
        token_limit=int(os.environ["A2A_HISTORY_TOKEN_LIMIT"]),
        history_database_path=pathlib.Path(history_db) if history_db else None,
    )
    app = create_app(args.agents_dir, settings, os.environ["A2A_PUBLIC_URL"])
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
