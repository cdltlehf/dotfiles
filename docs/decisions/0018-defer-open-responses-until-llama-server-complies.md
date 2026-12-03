---
status: accepted
date: 2026-12-03
---

# Defer Open Responses until llama-server complies

## Context and Problem Statement

The `a2a-server` package from [ADR 0016](0016-serve-agents-with-an-own-a2a-loop.md) calls `llama-server` through the OpenAI Chat Completions API.
Chat Completions has no standard field for reasoning, so `llama-server` returns it in the nonstandard `reasoning_content` field, and the API has no history compaction.
[Open Responses](https://www.openresponses.org/) is an open specification of the OpenAI Responses API under the Linux Foundation's Agentic AI Foundation.
It defines reasoning output items and a `/responses/compact` endpoint.

`llama-server` serves `/v1/responses` by converting each request to Chat Completions.
Its build 9496 passed 1 of the 17 Open Responses compliance tests.
A smoke test with Pydantic AI's `OpenAIResponsesModel` against that build found these gaps:

* A streamed reasoning delta has no `content_index`, so Pydantic AI raises `TypeError`.
* An input assistant message without `type`, which the specification allows, gets HTTP 400.
* A streamed `function_call` item has no `id`, so Pydantic AI drops the arguments and the tool call fails.
* `llama-server` ignores `reasoning.effort`, and only `chat_template_kwargs.enable_thinking` turns reasoning off.
* `/responses/compact` and WebSocket mode return 404 or fail to connect.

Should the agents move to Open Responses now?

## Decision Drivers

* Depend on open API standards instead of fields that one server invents.
* Keep thought streaming, multi-turn history, and tool calls working.
* Avoid code that only works around one server's deviations.

## Considered Options

* Migrate now and patch requests and streamed events inside `a2a-server`.
* Migrate now and run `llama-server` built from an unmerged compliance branch.
* Keep Chat Completions until `llama-server` complies.

## Decision Outcome

Chosen option: "Keep Chat Completions until `llama-server` complies," because each gap breaks a core feature, and both other options add a workaround to maintain until `llama-server` fixes the gaps upstream.

### Consequences

* Good, because the agents keep working with no workaround code.
* Bad, because reasoning still arrives in the nonstandard `reasoning_content` field.
* Bad, because history compaction must stay on the client, as recorded in `homelab/a2a/TODO.md`.

## More Information

### Revisit Criteria

* Revisit when [ggml-org/llama.cpp#19720](https://github.com/ggml-org/llama.cpp/pull/19720) or an equivalent change merges, or when `llama-server` passes the Open Responses compliance tests for basic, streaming, multi-turn, and tool-calling responses.
* Repeat the smoke test with streamed reasoning, a second turn, and a tool call before migrating.
* Revisit the Pydantic AI model class if Pydantic AI stops supporting `OpenAIChatModel` or if the homelab replaces `llama-server`.
