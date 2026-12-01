---
status: superseded by ADR-0016
date: 2026-12-01
---

# Bridge ADK gaps with plugins

## Context and Problem Statement

The `a2a` container serves agents with Google Agent Development Kit (ADK) through `adk web --a2a`.
ADK doesn't cover everything the homelab needs from an A2A server, such as standard A2A parts for Model Context Protocol (MCP) media URLs, token-budget history trimming, or a turn without a reply.
`adk web` exposes only plugins as an extension point and builds the A2A executor and request handler with default settings.

Where should glue for these gaps live?

## Decision Drivers

* Keep `mcp-server` and the agent definitions free of A2A- or ADK-specific workarounds.
* Emit only what the A2A specification defines, so clients need no ADK-specific handling.
* Keep the custom surface small and removable once upstream catches up.

## Considered Options

* Wait for upstream ADK support.
* Replace `adk web` with a custom server that configures the A2A executor and request handler.
* Bridge each gap with an ADK plugin in `homelab/a2a/plugins.py`, installed into the image's `site-packages`.

## Decision Outcome

Chosen option: "Bridge each gap with an ADK plugin," because plugin callbacks reach model requests, model responses, tool results, and events, which covers the gaps so far without forking the server.

Gaps that plugin callbacks can't reach stay outside `plugins.py`:

* Authentication belongs to the gateway.
* A2A features that need executor or request-handler configuration, such as push notifications, the extended agent card, the `rejected` task state, and event filtering, stay unsupported, and agent cards MUST NOT advertise them.

### Consequences

* Good, because each gap is one plugin listed in `homelab/a2a/compose.yaml`, so removing one leaves the others intact.
* Bad, because `plugins.py` depends on ADK's `BasePlugin` callbacks and ADK's A2A conversion, which may change between releases.

## More Information

This decision supersedes ADR 0012.

### Revisit Criteria

* Remove a plugin when ADK provides the behavior natively.
* Reconsider the custom-server option when `adk web` exposes executor or request-handler configuration, or when a needed gap is beyond plugin callbacks.
* Extract `plugins.py` into a package when it grows beyond glue.
