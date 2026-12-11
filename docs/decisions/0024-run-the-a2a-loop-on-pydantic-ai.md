---
status: accepted
date: 2026-12-11
---

# Run the A2A loop on Pydantic AI

## Context and Problem Statement

ADR 0016 replaced Google Agent Development Kit (ADK) with an own loop on the A2A, MCP, and OpenAI SDKs, so that the server holds the message history.
The loop then reimplemented what agent frameworks already provide: calling tools until the model answers, retrying invalid tool arguments, and turning model streams into events.
Does the server keep its own loop, or run the loop on a framework that leaves the history to the server?

## Decision Drivers

* Keep the history in the server, as ADR 0016 decided.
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
* The server still stores the history, trims it to the token budget, and keeps a silent reply as `NO_REPLY`.

### Consequences

* Good, because the server code covers only what is specific to the homelab: the A2A bridge, the history, and the agent definitions.
* Bad, because Pydantic AI releases often and deprecates APIs, such as `RetryPromptPart` in favor of `RetryFeedbackPart`, so upgrades need attention.

## More Information

The switch happened on 2026-12-03 in `fc31e11`, two days after ADR 0016.
This decision refines ADR 0016: the server still owns the history, and only the loop moved to Pydantic AI.

### Revisit Criteria

* Revisit if Pydantic AI stops accepting an external message history, or if its OpenAI or MCP support falls behind those specifications.
