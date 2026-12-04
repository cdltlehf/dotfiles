---
name: git-archaeology
description: Trace introducing commits with git log and git blame before fixing defects or removing features. Use when investigating regressions, recurring bugs, or unexpected behavior, or when removing features, dead code, or configuration cleanly.
---

# Git archaeology

Trace the introducing commits before changing or deleting unfamiliar code.

1.  **Trace:** run `git log` or `git blame` on the affected lines or symbols to
    find the commit that introduced the behavior or feature.
2.  **Inspect scope:** review that commit's full diff to see why the change was
    made and which code, UI, tests, and configuration files were added or
    modified together.
3.  **Act cleanly:**
    *   **For defects or regressions:** agents SHOULD fix the root cause shown by
        the introducing commit and strengthen existing tests rather than patching
        symptoms.
    *   **For removals:** agents SHOULD remove all related code, UI, tests, and
        configuration from the traced scope cleanly.
