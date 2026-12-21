---
name: git-archaeology
description: Trace introducing commits with git log and git blame before fixing defects or removing features. Use when investigating regressions, recurring bugs, or unexpected behavior, or when removing features, dead code, or configuration cleanly.
---

# Git archaeology

Trace the introducing commits before changing or deleting unfamiliar code.

1.  **Trace:** if `git rev-parse --is-shallow-repository` prints `true`, fetch
    the full history with `git fetch --unshallow`. Then find the commit that
    introduced the behavior and any later commit that changed it, using the
    commands below. If history stays truncated or gives no reason, agents MUST
    report the intent as unknown rather than attributing a graft commit as the
    origin.
2.  **Inspect scope:** read each commit's message and relevant diff paths
    (summarizing oversized commits), and follow a linked pull request or issue
    when available. Note which code, UI, tests, and configuration changed
    together.
3.  **Act cleanly:**
    *   **For defects or regressions:** agents SHOULD fix the root cause shown
        by the introducing commit and strengthen existing tests rather than
        patching symptoms.
    *   **For removals:** verify no remaining callers, dependents, or active
        features rely on the traced scope, then remove all related code, UI,
        tests, and configuration cleanly.
4.  **Report:** list each commit that you relied on with its hash and subject.

```shell
# Last change per line. This often hides the real change behind a rename.
git blame -w -C -C -M -L 10,20 -- <file>
# Every commit that changed the lines.
git log -L 10,20:<file>
# When a string appeared or vanished (add --all to search unmerged/deleted refs).
git log -S'<string>' --follow -- <file>
# History across renames.
git log --follow -- <file>
# A file before its deletion commit.
git show <deletion-sha>^:<path>
```
