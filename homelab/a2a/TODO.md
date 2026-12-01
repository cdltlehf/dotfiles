# TODO

Open operational items for the custom loop in `src/a2a_server/` (ADR 0016).

*   [ ] **Reuse MCP connections.** Each turn of a tool-using agent such as
    `kairos` connects to every MCP server and lists its tools before the first
    LLM call. That adds latency, and an unreachable MCP server fails turns that
    need no tool.
*   [ ] **Consider a looser `NO_REPLY` match.** Only the exact token, ignoring
    surrounding whitespace, counts as silence. A small model may write
    `NO_REPLY.` or quote it, and that text then reaches the chat.
