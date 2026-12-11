---
status: accepted
date: 2026-12-01
---

# Serve agents with an own A2A loop

## Context and Problem Statement

ADR 0015 bridged the gaps between Google Agent Development Kit (ADK) and the homelab's A2A needs with plugins.
Every plugin worked around the same cause. ADK owns the message history, so trimming it, attaching Model Context Protocol (MCP) media to the reply, and replying with silence each needed a callback that rewrites ADK's events.
A silent turn also left two user messages in a row, because ADK drops an empty event from the history, and chat templates that require alternating roles reject such a history.
ADK's own history compaction needs an `App` object, which `adk web` doesn't build for YAML agents.

The agents use only an instruction, MCP tools, and extra request fields.
Does serving them still need ADK?

## Decision Drivers

* Own the message history, so that trimming, media, and silence are plain code instead of callbacks.
* Depend only on the A2A, MCP, and OpenAI-compatible API standards.
* Keep the agent definitions unchanged.

## Considered Options

* Keep the ADK plugins from ADR 0015.
* Build an ADK `App` and A2A executor in a custom server.
* Run an own loop on the A2A, MCP, and OpenAI SDKs.

## Decision Outcome

Chosen option: "Run an own loop," because each plugin and the role alternation problem reduce to a few lines once the server holds the history, while a custom ADK server would still need the plugins.

The `a2a-server` package in `homelab/a2a` reads each agent's `agent.toml` (`instruction`, optional `mcp_servers`, optional `extra_body`) alongside its A2A `agent.json` card, rejecting unknown keys.
A turn joins the history only when it succeeds, and a silent reply stays in the history as `NO_REPLY`.

### Consequences

* Good, because the executor and request handler are now configurable, so features that ADR 0015 left unsupported, such as the `rejected` task state, need no workaround.
* Good, because the gateway no longer forwards unauthenticated paths to the ADK development UI.
* Bad, because the ADK development UI goes away. The A2A Inspector covers chatting with an agent and inspecting its messages.
* Bad, because the tool loop, the history, and request validation are now code to maintain.

## More Information

This decision supersedes ADR 0015.

Since 2026-12-03 the loop runs on [Pydantic AI](https://ai.pydantic.dev/): Pydantic AI drives the tool calls, and the server still keeps the history in its own database.

### Revisit Criteria

* Reconsider ADK when the agents need multi-agent orchestration, evaluation, or persistent sessions that the loop would have to reimplement.
* Replace the loop's history trimming when the A2A or MCP SDKs provide context management.
