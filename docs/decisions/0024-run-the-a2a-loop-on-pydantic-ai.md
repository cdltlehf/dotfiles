---
status: accepted
date: 2026-12-23
---

# Run the A2A loop on Pydantic AI

## Context and Problem Statement

The `a2a` server first ran Google Agent Development Kit (ADK), with a plugins module for token-budget trimming and Model Context Protocol (MCP) media parts.
That was dropped because ADK owns the history, so every fix rewrote its events, and a silent turn broke role alternation.
The server then ran an own loop on the A2A, MCP, and OpenAI SDKs, so that it holds the message history.
That loop reimplemented what agent frameworks already provide: calling tools until the model answers, retrying invalid tool arguments, and turning model streams into events.
Does the server keep its own loop, or run the loop on a framework that leaves the history to the server?

## Decision Drivers

* Keep the history in the server.
* Maintain no code that a well-tested library already provides.
* Depend on standards rather than one model provider.

## Considered Options

* Keep the own loop.
* Run the loop on Pydantic AI.

## Decision Outcome

Chosen option: "Run the loop on Pydantic AI," because the own loop reinvented a wheel that Pydantic AI already builds and tests, while Pydantic AI takes the message history as an argument and leaves its storage to the server.

* Pydantic AI runs the tool loop, retries invalid tool arguments, and streams model and tool events, which the server forwards as A2A updates.
* `pydantic-ai-slim[openai]` talks to any OpenAI-compatible endpoint, and its model abstraction keeps the loop independent of one provider.
* `pydantic-ai-slim[mcp]` connects the agents' MCP servers as toolsets, so the server writes no MCP client code.
* The server still stores the history, summarizes older turns when it exceeds the token budget, and keeps a silent reply as `NO_REPLY`.
* Each agent's `agent.toml` sets `instruction`, optional `mcp_servers`, and optional `extra_body` beside its A2A `agent.json` card, and the server rejects unknown keys.
* The server loads agents from `homelab/a2a/agents/` (moved from root `agents/` to keep the stack cohesive and avoid colliding with `xdg-config-home/agents/`) and from a machine-local directory that `SELFHOST_A2A_AGENTS_DIR` sets.

### Consequences

* Good, because the server code covers only what is specific to the homelab: the A2A bridge, the history, and the agent definitions.
* Bad, because Pydantic AI releases often and deprecates APIs, such as `RetryPromptPart` in favor of `RetryFeedbackPart`, so upgrades need attention.

## More Information

The switch happened on 2026-12-03 in `fc31e11`, two days after the own loop.

### Revisit Criteria

* Revisit if Pydantic AI stops accepting an external message history, or if its OpenAI or MCP support falls behind those specifications.
