---
name: git-setup
description: Set up a Git repository's branching model and the hooks that enforce it. Use when creating a repository, or when choosing or changing its branching model.
---

# Git setup

1.  Ask the user to choose a branching model: trunk-based development,
    GitHub Flow, or git flow.
2.  Name the model in `CONTRIBUTING.md`.
3.  If the model forbids commits on base branches, propose enforcing that
    with the `no-commit-to-branch` hook from pre-commit-hooks and, on GitHub,
    the `github-branch-protection` skill. Ask the user before installing
    either.
4.  If the user wants git flow commands, set them up with the
    `git-flow-next` skill.
