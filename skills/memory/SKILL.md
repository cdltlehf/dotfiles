---
name: memory
description: Manage durable cross-project user preferences, facts, and decisions with the MCP memory tools (`remember`, `recall`, `forget`). Use when recalling prior context, capturing stable preferences or environment facts as they emerge, or pruning outdated memory entries. Skip for one-off task state, secrets, or information that belongs in repository files (`AGENTS.md`, `TODO.md`, `docs/decisions/`).
---

# MCP Memory Usage

Use the MCP memory tools (`remember`, `recall`, `forget`) to maintain durable,
cross-project context about the user across conversations.

## Where information belongs

Store each kind of information in its canonical location:

| Location | What belongs there |
| --- | --- |
| MCP `remember` | Cross-project user preferences, communication habits, recurring workflow choices, and stable environment facts |
| `AGENTS.md` | Mandatory project- or global-level agent rules |
| `TODO.md` | Open project work (remove items once completed) |
| `docs/decisions/` | Project architecture decisions (MADR) |
| Never store | Secrets, API keys, tokens, credentials, one-off debugging logs, or fast-changing runtime state (PIDs, temporary branch names, container uptime) |

Agents MUST NOT call `remember` for secrets, credentials, or facts that are
already tracked in repository files.

## When to call each tool

### `recall`

*   **Check topics first:** Call `recall()` with no arguments before storing
    new memories or reorganizing entries, and reuse existing H1 topic paths to
    avoid duplicate hierarchies.
*   **Semantic lookup:** Call `recall(query="...")` when prior user preferences
    or cross-project context might change how you approach the current task.
*   **Direct read:** Call `recall(headings=[...])` when you already know the
    exact heading path.
*   Never pass both `query` and `headings` in the same call.

### `remember`

*   Agents SHOULD quietly capture durable, cross-project preferences, tool
    choices, and stable environment facts as they emerge in conversation,
    without interrupting the user to ask permission first.
*   Before saving, check `recall()` (or `recall(query=...)`) to reuse the
    existing heading path and avoid duplicates or contradictions.
*   Use concise, self-contained facts in `content` and a 1–6 level heading path
    (for example, `["Preferences", "Communication"]` or `["Environment", "macOS"]`).
*   Do not include Markdown headings (`#`) inside `content`.
*   Agents SHOULD NOT save speculative guesses, transient states, or facts the
    user only mentions for a single one-off task.

### `forget`

*   Delete an entry with `forget(headings=[...])` when the user explicitly asks
    to forget it, or when a stored preference or fact is clearly superseded by
    newer evidence from the user.
*   If an entry looks stale but might still apply in another context, confirm
    with the user before deleting it.

## Handling conflicts

*   When a recalled memory conflicts with current repository files, tool output,
    or what the user just stated, agents MUST trust the current observed
    evidence over the stored memory.
*   Update or delete the stale entry with `remember` or `forget` once the newer
    fact is clear.
