---
name: quality-attributes
description: Evaluate code, systems, designs, and configs against the arc42 Quality Model (Q42). Use when reviewing changes, auditing existing work, or checking quality before finalizing.
---

# Quality attributes

Evaluate work read-only against the [arc42 Quality Model (Q42)][arc42-q42].
Agents MUST NOT edit files or run commands with side effects during
evaluation unless asked.

## Dimensions

Apply every dimension relevant to the target (mark inapplicable ones `N/A`
with a brief reason):

*   **`#suitable`:** functional correctness, completeness, and fit for stated
    requirements without expanding scope.
*   **`#efficient`:** time behavior, throughput, resource, and energy usage
    relative to stated limits.
*   **`#reliable`:** availability, fault tolerance, robustness, and accuracy
    under expected and failure conditions.
*   **`#operable`:** observability, deployability, recoverability, and
    administrative ease.
*   **`#secure`:** confidentiality, integrity, access control, accountability,
    and resistance to misuse or attack.
*   **`#safe`:** operational constraints, hazard avoidance, and fail-safe
    behavior.
*   **`#maintainable`:** modularity, analysability, modifiability, and
    testability.
*   **`#flexible`:** adaptability, extensibility, configurability, and ease of
    evolution across environments.
*   **`#usable`:** learnability, accessibility, error tolerance, and human
    interaction quality.

## Procedure

1.  **Scope:** identify the target items, interfaces, audience, and stated
    requirements.
2.  **Evaluate:**
    *   When auditing multiple units and subagents are available, run parallel
        independent subagents scoped to one unit or closely related group
        instead of batching many items into one pass; otherwise evaluate each
        unit sequentially.
    *   Require concrete findings (location, dimension, severity, impact, and
        fix) and ignore nitpicks (pure preference or rules already enforced by
        tools).
    *   When prior context could bias judgment, strip prior conclusions and
        conversation context, passing only the target and stated
        requirements, instead of nesting subagents (see `contextless-review`).
    *   **`major`:** defects in correctness, requirements, behavior,
        security, safety, or reliability; or, for documents/prompts/specs,
        ambiguity, contradiction, or omission likely to mislead or cause wrong
        action.
    *   **`minor`:** local clarity, redundancy, or maintainability improvements
        that do not change correctness, behavior, or comprehension.
3.  **Verify:** check each finding against the workspace or stated requirements
    before reporting it; drop refuted findings and label unverifiable ones.
4.  **Report:** for each applicable dimension, list concrete findings or a
    brief reason why the target satisfies it; do not report bare `PASS`.

[arc42-q42]: https://quality.arc42.org/
