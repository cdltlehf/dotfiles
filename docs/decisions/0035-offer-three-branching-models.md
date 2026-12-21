---
status: accepted
date: 2026-12-17
---

# Offer three branching models

## Context and Problem Statement

[ADR 0003](0003-branch-with-git-flow.md) made the templates follow git flow, while this repository moved to GitHub Flow in [ADR 0013](0013-branch-with-github-flow.md).
Most projects from the templates are services delivered continuously with one version running, for which git flow's author advises "a much simpler workflow (like GitHub flow)" ([Note of reflection](https://nvie.com/posts/a-successful-git-branching-model/)).
Which branching model do the shared skills and templates assume?

## Considered Options

* Keep git flow for every project.
* Make trunk-based development the default.
* Offer trunk-based development, GitHub Flow, and git flow, and let each repository pick one.

## Decision Outcome

Chosen option: "Offer three models," because the fitting model depends on how a project ships, and the sources of the three models differ in what an agent does.

| Model | Commits on `main` | Landing a branch | `no-commit-to-branch` |
| --- | --- | --- | --- |
| [Trunk-based development](https://trunkbaseddevelopment.com/) | Allowed: "Very small teams may commit direct to the trunk." | Left to the team | None |
| [GitHub Flow](https://docs.github.com/en/get-started/using-github/github-flow) | Not allowed: "Make a separate branch for each set of unrelated changes." | Pull request or local merge | `main` |
| [git flow](https://nvie.com/posts/a-successful-git-branching-model/) | Only release and hotfix merges | `--no-ff` merge | `main` and `develop` |

* The `git-setup` skill asks the user to choose a branching model, records it in `CONTRIBUTING.md`, and proposes hooks and server-side branch protection when direct commits on base branches are forbidden.
* Tool-specific branch commands live in `git-flow-next` and cleanup lives in `git-branch-cleanup` (see [ADR 0039](0039-place-agent-guidance-by-form.md)).
* Where a source leaves a step open, the skill asks the user instead of picking one.
* The skills cover branches only; version numbers and tags belong to the repository's release tooling.
* The templates stay neutral on the branching model and omit `no-commit-to-branch` hooks or `.gitflow` files; a new project enables branch protection or runs `git flow init` when it adopts GitHub Flow or git flow.

### Consequences

* Good, because each repository follows the model that fits how it ships without stripping pre-configured hooks.
* Bad, because projects that choose GitHub Flow or git flow must add `no-commit-to-branch` or run `git flow init` themselves.

## More Information

This decision supersedes ADR 0003 for the templates.
Revisit it if the templates adopt a generator that can ask for the branching model at project creation time.
