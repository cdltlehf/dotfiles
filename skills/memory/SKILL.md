---
name: memory
description: Manage durable cross-project user preferences, facts, and decisions with the Model Context Protocol memory tools. Use when recalling prior context, capturing stable preferences or environment facts as they emerge, or pruning outdated memory entries. Skip for one-off task state, secrets, or information that belongs in repository files.
---

# Model Context Protocol memory usage

Use the `remember`, `recall`, and `forget` tools to maintain durable,
cross-project context about the user across conversations.

## Memory model and storage boundaries

Following the [CoALA][coala] agent memory taxonomy, keep each tier in its
canonical location:

| Tier | Question | Canonical location |
| --- | --- | --- |
| Working | What's active now? | Current conversation context window |
| Semantic | What's true across projects? | **`remember` and `recall`** for profile, preferences, environment facts, and reusable knowledge |
| Episodic | What happened? | Git log, transcripts, and `docs/decisions/`; cross-project summaries only in memory |
| Procedural | How should agents act? | `AGENTS.md` and `skills/*/SKILL.md` |

| Never store in memory | Why |
| --- | --- |
| Secrets, API keys, tokens, credentials | Security boundary |
| One-off debugging logs or transient runtime state | Noise that quickly goes stale, such as PIDs, temporary branches, or uptime |
| Project-only rules, open work, or ADRs | Already owned by `AGENTS.md`, `TODO.md`, and `docs/decisions/` |

Agents MUST NOT call `remember` for secrets, credentials, or facts that are
already tracked in repository files.

## Top-level heading taxonomy

Prefer reusing these top-level H1 topics, with one to six heading levels
total, so memories stay searchable and avoid duplicate hierarchies:

*   **`Profile`**—Role, background, languages, and durable user context.
*   **`Preferences`**—Communication style, tool choices, conventions, and
    repeated feedback corrections.
*   **`Environment`**—OS, hardware, homelab setup, and stable machine and tool
    facts.
*   **`Knowledge`**—Cross-project domain knowledge and verified library or API
    quirks.
*   **`Episodes`**—Optional dated summaries of cross-project decisions or
    hard-won lessons that don't belong in a single repository's
    `docs/decisions/`.

## When to call each tool

### `recall`

*   **Check topics first:** call `recall()` with no arguments before storing
    new memories or reorganizing entries, and reuse existing H1 topic paths to
    avoid duplicate hierarchies.
*   **Semantic lookup:** call `recall(query="...")` when prior user preferences
    or cross-project context might change how you approach the current task.
*   **Direct read:** call `recall(headings=[...])` when you already know the
    exact heading path.
*   Never pass both `query` and `headings` in the same call.

### `remember`

*   Agents SHOULD quietly capture durable, cross-project preferences, tool
    choices, verified reusable knowledge, and stable environment facts as they
    emerge in conversation, without interrupting the user to ask permission
    first.
*   Before saving, check `recall()` or `recall(query="...")` to reuse the
    existing heading path and avoid duplicates or contradictions.
*   Use concise, self-contained facts in `content` and a one-to-six-level
    heading path under the H1 taxonomy, for example
    `["Preferences", "Communication"]` or `["Knowledge", "Whisper"]`.
*   Don't include Markdown headings inside `content`.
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

[coala]: https://arxiv.org/abs/2309.02427
