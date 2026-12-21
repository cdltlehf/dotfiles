---
name: git-branch-cleanup
description: Find and delete merged or stale Git branches. Use when cleaning up, pruning, or deleting local or remote branches.
---

# Git branch cleanup

1.  Prune stale remote-tracking refs with `git fetch --prune <remote>`.
2.  Identify cleanup candidates, excluding base branches (such as `main` and
    `develop`), `<remote>/HEAD`, and the current branch:
    *   Merged local branches: `git branch --merged <remote>/<base>`
    *   Local branches whose upstream is gone: `LC_ALL=C git branch -vv`
        (`: gone]`, which catches squash-merged branches deleted on the remote
        but MAY also include unmerged local commits)
    *   Merged remote branches (when cleaning remotes):
        `git branch -r --list '<remote>/*' --merged <remote>/<base>`
3.  Agents MUST list each candidate with its delete method (`-d` for merged,
    `-D` for force-delete with explicit warning if unmerged or unpushed commits
    remain, or `git push <remote> --delete <branch>` with the `<remote>/`
    prefix stripped) and ask the user before deleting any branch.
