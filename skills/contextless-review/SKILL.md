---
name: contextless-review
description: Obtain an unbiased, contextless evaluation of a design, code change, or comparative evaluation using a fresh subagent. Use when evaluating architectures or solutions, comparing options, recovering after three failed attempts or recurring errors, or whenever prior conversation context may bias judgment.
---

# Contextless review

Use a contextless subagent to eliminate confirmation and position bias.

1.  **Sanitize:** agents MUST strip prior conversation, rationalizations,
    leading phrasing, and hints about which option is current or preferred.
    State the problem, constraints, and evaluation criteria explicitly. When
    workspace access could leak context or preference, agents MUST inline
    anonymized snippets and instruct the subagent to evaluate only the supplied
    input without reading workspace files or git history.
2.  **Delegate:** invoke one fresh subagent for a single evaluation; restrict
    it to read-only tools when the harness supports it, and instruct it to
    evaluate read-only without editing files or running commands with side
    effects. For comparisons, agents SHOULD run parallel subagents with
    alternating order, such as `A then B` and `B then A` (for 3 or more
    options, use forward/reverse or cyclic shifts rather than all
    permutations). If a comparison run fails, retry or report the missing order
    and its bias risk. Without subagents, output the sanitized prompt or
    alternating prompts for fresh sessions.
3.  **Report:** compare findings against workspace evidence, surface ties or
    order disagreements, and report objections without softening them.
