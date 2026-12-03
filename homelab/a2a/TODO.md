# TODO

Open operational items for the custom loop in `src/a2a_server/` (ADR 0016).

*   [ ] **Reuse MCP connections.** Each turn of a tool-using agent such as
    `kairos` connects to every MCP server and lists its tools before the first
    LLM call. That adds latency, and an unreachable MCP server fails turns that
    need no tool.
*   [ ] **Consider a looser `NO_REPLY` match.** Only the exact token, ignoring
    surrounding whitespace, counts as silence. A small model may write
    `NO_REPLY.` or quote it, and that text then reaches the chat.
*   [ ] **Compact history on context overflow.** `ProcessHistory` trims the
    history by an estimated token count before each request. A
    `compact_history` capability could summarize old turns instead, and
    Pydantic AI calls it with reason `context_overflow` when the model rejects
    a request as too long. Pydantic AI recognizes an overflow only by the
    `context_length_exceeded` code or by known message wording, so it reports
    llama-server's `exceed_context_size_error` as a plain
    `ModelRequestRejectedError`. Map that error type to
    `ModelContextWindowExceededError`, with a comment that marks it as
    llama-server's nonstandard error.
