---
name: general-review
description: Review changed code, docs, or configs before committing, opening a PR, or finishing multi-file edits. Use when asked to review changes, check quality, or verify work before finalizing.
---

# General review

Evaluate changes before finalizing them. Do not edit files unless asked.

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
3.  **Verify:** check each finding against the workspace before reporting it;
    drop findings that the code, scripts, or docs already refute.
