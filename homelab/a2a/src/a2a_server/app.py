# SPDX-License-Identifier: MIT
"""Serves every agent in a directory over A2A JSON-RPC."""

import argparse
from collections.abc import Sequence
import logging
import os
import pathlib

from a2a import types as a2a_types
from a2a.server import request_handlers
from a2a.server import routes
from a2a.server import tasks
from google.protobuf import json_format
import openai
from starlette import applications
import uvicorn
import yaml

from a2a_server import agent

_PUBLIC_URL_PLACEHOLDER = "${PUBLIC_URL}"


def create_app(
    agents_dir: pathlib.Path,
    settings: agent.Settings,
    public_url: str,
) -> applications.Starlette:
    """Create the app that serves each agent under ``/a2a/<name>``.

    Each agent directory holds a ``root_agent.yaml`` config and an
    ``agent.json`` card, where ``${PUBLIC_URL}`` stands for ``public_url``.
    """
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
            agent_executor=agent.Agent(config, settings),
            task_store=tasks.InMemoryTaskStore(),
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
    """Run the A2A server.

    The OpenAI client reads ``OPENAI_API_KEY`` and ``OPENAI_BASE_URL``.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="a2a-server")
    parser.add_argument("agents_dir", type=pathlib.Path)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    history_db = os.environ.get("HISTORY_DATABASE_PATH", "")
    settings = agent.Settings(
        llm=openai.AsyncOpenAI(),
        model=os.environ["LLM_MODEL"],
        token_limit=int(os.environ["HISTORY_TOKEN_LIMIT"]),
        history_database_path=pathlib.Path(history_db) if history_db else None,
    )
    app = create_app(args.agents_dir, settings, os.environ["PUBLIC_URL"])
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
