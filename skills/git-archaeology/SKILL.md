---
name: git-archaeology
description: Trace introducing commits with git log and git blame before fixing defects or removing features. Use when investigating regressions, recurring bugs, or unexpected behavior, or when removing features, dead code, or configuration cleanly.
---

# Git archaeology

Trace the introducing commits before changing or deleting unfamiliar code.

1.  **Trace:** find the commit that introduced the behavior and any later
    commit that changed it, using the commands below. If the history gives no
    reason, report the intent as unknown. Don't guess.
2.  **Inspect scope:** read each commit's message and full diff, and follow a
    linked pull request or issue. Note which code, UI, tests, and
    configuration changed together.
3.  **Act cleanly:**
    *   **For defects or regressions:** agents SHOULD fix the root cause shown
        by the introducing commit and strengthen existing tests rather than
        patching symptoms.
    *   **For removals:** agents SHOULD remove all related code, UI, tests, and
        configuration from the traced scope cleanly.
4.  **Report:** list each commit that you relied on with its hash and subject.

```shell
# Last change per line. This often hides the real change behind a rename.
git blame -w -C -C -M -L 10,20 -- <file>
# Every commit that changed the lines.
git log -L 10,20:<file>
# When a string appeared or vanished, including deleted code.
git log -S'<string>' --all -- <file>
# History across renames.
git log --follow -- <file>
# A file before its deletion commit.
git show <deletion-sha>^:<path>
```
