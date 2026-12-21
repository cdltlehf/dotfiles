---
name: git-branch-cleanup
description: Find and delete merged or stale Git branches. Use when cleaning up, pruning, or deleting local or remote branches.
---

# Git branch cleanup

1.  Prune stale remote-tracking refs with `git fetch --prune`.
2.  Identify cleanup candidates, excluding base branches (such as `main` and
    `develop`) and the current branch:
    *   Merged local branches: `git branch --merged <base>`
    *   Local branches whose upstream is gone: `git branch -vv` (`: gone]`,
        which also catches squash-merged branches deleted on the remote)
3.  Agents MUST list the candidate branches and ask the user before deleting
    any local or remote branch (use `git branch -d` for merged branches, and
    only use `git branch -D` or `git push <remote> --delete` when explicitly
    confirmed).
