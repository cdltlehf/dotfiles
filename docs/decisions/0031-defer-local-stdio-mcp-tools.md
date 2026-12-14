---
status: accepted
date: 2026-12-14
---

# Defer local stdio MCP tools

## Context and Problem Statement

`scripts/setup.d/30-agents.sh` registered mcp-server as `local-tools` over stdio in claude, agy, and pi, next to `remote-tools` over HTTP.
Over stdio, the video and media tools return URLs under `/media/`, which only the HTTP transport serves, so the script disabled them with `MCP_ENABLE_VIDEO=0` and `MCP_ENABLE_MEDIA=0`.
What remained, `get_current_time` and `fetch_web`, duplicates `remote-tools`.
Does mcp-server keep a stdio transport and a local registration?

## Considered Options

* Keep the registration and its feature flags.
* Keep the registration, and let mcp-server skip the video and media tools over stdio.
* Remove the registration and the stdio transport until a need appears.

## Decision Outcome

Chosen option: "Remove the registration and the stdio transport until a need appears," because no machine is known to need agent tools without `remote-tools`, and the other options keep code for that unknown case.

### Consequences

* Good, because mcp-server serves one transport and reads no `MCP_ENABLE_*` flags.
* Good, because setup no longer runs `uvx` against the repository for every agent.
* Bad, because a machine without `AGENT_MCP_URL` gets no clock or web fetch tools from this repository.
* Bad, because machines set up earlier keep a broken `local-tools` registration until it is removed by hand.

## More Information

Revisit this decision when one of these holds:

* A machine needs agent tools but can't reach `remote-tools`.
* An agent needs to fetch resources that only the host network reaches, such as the host's `localhost` or an intranet.

The removed setup and transport code is in the history of `scripts/setup.d/30-agents.sh` and `homelab/mcp-server/src/mcp_server/app.py`.
