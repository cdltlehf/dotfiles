---
name: git-flow-next
description: Run git-flow-next commands. Use when a repository has git flow configured (a `.gitflow` file or `gitflow.*` Git configuration), or when setting up git flow.
---

# git-flow-next

*   Read branch names and settings from `.gitflow` or `gitflow.*`
    configuration, not defaults.
*   To set up git flow, agents MUST ask the user before running
    `git flow init` (defaulting to `--preset=github --shared` or
    `--preset=classic --shared`).
*   Start and finish branches through git flow, so flow hooks run. For a pull
    request, push the branch instead of running `finish`.
