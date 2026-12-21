---
name: general-review
description: Evaluate non-trivial code, docs, or configs against six quality criteria (Correctness, Completeness, Clarity, Conciseness, Robustness, Consistency) using parallel independent subagents when available and a fixed-point fix loop. Use before finalizing non-trivial work.
---

# General review

Evaluate non-trivial work before finalizing it.

## Criteria

Assess all applicable criteria:

*   **Correctness:** accurate, valid, and conforming to stated intent.
*   **Completeness:** covers all required cases.
*   **Clarity:** unambiguous and easy to understand.
*   **Conciseness:** brief and free of unnecessary content.
*   **Robustness:** handles edge cases, unexpected inputs, and failures.
*   **Consistency:** free of internal contradictions and aligned with existing
    conventions.

## Procedure

1.  **Scope:** identify the changed files, interfaces, and stated requirements.
2.  **Evaluate:** run parallel independent subagents when available (grouping
    related files or criteria), or review sequentially when subagents are
    unavailable. Require concrete findings (path, location, criterion, impact,
    and fix) and ignore nitpicks. Use `contextless-review` when prior context
    could bias judgment.
3.  **Verify:** check each finding against the workspace before acting on
    it; drop findings that the code, scripts, or docs already refute.
4.  **Fix and re-evaluate:** fix material findings, preferring to remove or
    simplify over adding text or code, since each addition is new surface
    for findings. Re-evaluate the changed parts, the parts that depend on
    them, and the criteria they affect, until a pass finds no material
    issues. If material issues remain after the third evaluation, stop and
    ask the user how to proceed.
