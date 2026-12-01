# TODO

Open operational items for the custom loop in `src/a2a_server/` (ADR 0016).

*   [ ] **Cap `InMemoryTaskStore` in memory.** `Agent._histories` evicts
    least recently used contexts via `max_contexts` and `_locks` uses a
    `WeakValueDictionary`, while `InMemoryTaskStore` still grows without
    bound. Evict idle or oldest tasks there too.
*   [ ] **Persist the history.** A restart forgets every conversation. a2a-sdk
    has a database task store, but the loop keeps its own history, so that alone
    isn't enough.
*   [ ] **Reuse MCP connections.** Each turn of a tool-using agent such as
    `kairos` connects to every MCP server and lists its tools before the first
    LLM call. That adds latency, and an unreachable MCP server fails turns that
    need no tool.
*   [ ] **Consider a looser `NO_REPLY` match.** Only the exact token, ignoring
    surrounding whitespace, counts as silence. A small model may write
    `NO_REPLY.` or quote it, and that text then reaches the chat.
