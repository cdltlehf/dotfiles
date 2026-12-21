---
name: git-flow-next
description: Run git-flow-next commands. Use when a repository has git flow configured (a `.gitflow` file or `gitflow.*` Git configuration), or when setting up git flow.
---

# git-flow-next

*   Read branch names and settings from `gitflow.*` configuration, not
    defaults.
*   To set it up, ask the user before running
    `git flow init --preset=github --shared` or
    `git flow init --preset=classic --shared`.
*   Start and finish branches through git flow, so flow hooks run. For a pull
    request, push the branch instead of running `finish`.
