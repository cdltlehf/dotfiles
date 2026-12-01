# TODO

ADR 0016 replaced ADK and its plugins with an own loop in `src/a2a_server/`.
The items below are what that change left open. Unit tests cover the loop with
a fake LLM and MCP server (`uv run pytest`), but nothing has run against real
services yet.

## Verify before relying on it

*   [ ] **Chat through a running llama-server.** The container builds, loads all
    seven agents, and serves their cards. Only the fake LLM has answered so far.
*   [ ] **Check that Chatroom shows replies.** The server sends a reply only as
    a task artifact. ADK also copied it into the final status message, so a
    client that reads only the status message shows nothing. If that happens,
    fix the client or also pass the parts to `TaskUpdater.complete()`. To roll
    back, run `git revert -m 1` on the merge commit of `feature/a2a-own-loop`.
*   [ ] **Set `SELFHOST_MCP_PUBLIC_URL`.** Without it, media links in replies
    point to `http://mcp-server:8000/...`, which clients outside the container
    network can't open. Use the public address of the gateway's `:8001`, which
    serves `/images` and `/audio`.

## A2A features

ADK's `adk web` built the executor and request handler with defaults, so these
features stayed unsupported, and ADR 0015 forbade advertising them. a2a-sdk now
exposes each one in a few lines. Add a feature only when a client needs it, and
advertise it in `agents/*/agent.json` at the same time.

*   [ ] **Stream replies token by token.** The agent cards already advertise
    `streaming`. The loop sends the whole reply as one artifact at the end,
    which the specification allows, but a chat shows nothing until the reply is
    done. Stream the completion and send chunks with
    `TaskUpdater.add_artifact(append=True, last_chunk=...)`. This is the most
    useful item in this section.
*   [ ] **Push notifications.** Pass `push_config_store` and `push_sender` to
    `DefaultRequestHandler` in `app.py`. Needed only for tasks that outlive the
    client's connection. Replies finish in seconds.
*   [ ] **Extended agent card.** Pass `extended_agent_card`. Needed only to show
    more to authenticated clients. The gateway's Bearer token already gates all
    of `/a2a*`.
*   [ ] **`rejected` task state.** `TaskUpdater.reject()` means "decided not to
    perform the task." Silence is different: it completes the task without an
    artifact, as decided with `NO_REPLY`.
*   [ ] **`input-required` task state.** `TaskUpdater.requires_input()` lets an
    agent ask the user a question and resume the same task. No agent asks
    questions this way yet.

## Operations

The subagent review of the loop raised these. Each was left out to keep the
first version simple. ADK's in-memory setup had the same limits.

*   [ ] **Cap `InMemoryTaskStore` in memory.** `Agent._histories` now evicts
    least recently used contexts via `max_contexts` and `_locks` uses a
    `WeakValueDictionary`, while `InMemoryTaskStore` still grows without
    bound. Evict idle or oldest tasks there too.
*   [ ] **Persist the history.** A restart forgets every conversation. a2a-sdk
    has a database task store, but the loop keeps its own history, so that alone
    isn't enough.
*   [ ] **Reuse MCP connections.** Each turn of a tool-using agent such as
    `kairos` connects to every MCP server and lists its tools before the first
    LLM call. That adds latency, and an unreachable MCP server fails turns that
    need no tool. The per-turn connection matches the stateless `mcp-server`.
*   [ ] **Reject duplicate tool names.** With two MCP toolsets that share a tool
    name, the later one wins silently. Only `kairos` has a toolset today.
*   [x] **Count the system prompt and tool schemas in the token budget.**
    `HISTORY_TOKEN_LIMIT` now subtracts estimated `system` and `tools` tokens
    before trimming, and caps oversized tool text outputs.
*   [ ] **Consider a looser `NO_REPLY` match.** Only the exact token, ignoring
    surrounding whitespace, counts as silence. A small model may write
    `NO_REPLY.` or quote it, and that text then reaches the chat.
