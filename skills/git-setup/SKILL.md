---
name: git-setup
description: Set up a Git repository's branching model and the hooks that enforce it. Use when creating a repository or initializing its branching model.
---

# Git setup

1.  Ask the user to choose a branching model: trunk-based development,
    GitHub Flow, or git flow (briefly summarize trade-offs if undecided).
2.  Record the model in `CONTRIBUTING.md`.
3.  If the model or user policy forbids direct commits on specific base
    branches (such as `main` or `develop`), list those branches and propose
    enforcing them with `no-commit-to-branch` (from `pre-commit-hooks`, or the
    equivalent in the repository's hook tool) and server-side branch
    protection meeting [OpenSSF Scorecard Branch-Protection][scorecard] Tier 1
    (personal) or Tier 2 (shared; rejects local merges into base branches).
    Agents MUST ask the user before installing hooks or changing protection
    rules.
4.  If the user wants git flow commands, set them up with the
    `git-flow-next` skill after confirming with the user.

[scorecard]: https://github.com/ossf/scorecard/blob/main/docs/checks.md#branch-protection
