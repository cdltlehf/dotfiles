---
status: accepted
date: 2026-12-23
---

# Branch with trunk-based development

## Context and Problem Statement

This repository first followed git flow, with `main` and `develop` and the `no-commit-to-branch` hook blocking direct commits to both.
It dropped `develop` because the repository never tagged a release, so `main` went stale.
It then followed GitHub Flow, merging `feature/*` branches into `main` with a hook blocking direct commits.
In practice, a separate branch and merge for every dotfile edit is overhead for a single maintainer.
Which branching model does this repository follow?

## Considered Options

* Keep [GitHub Flow](https://docs.github.com/en/get-started/using-github/github-flow)
* [Trunk-based development](https://trunkbaseddevelopment.com/)

## Decision Outcome

Chosen option: "Trunk-based development," because it is the lightest model for a single-maintainer repository and permits committing small changes directly on `main`.

* Small changes commit directly on `main`.
* Short-lived `feature/*` branches are used when isolating larger changes or requesting review, and are removed promptly after landing.
* `.gitflow` uses `git flow init --preset=github --shared` for branch commands only (no `develop` branch or `no-commit-to-branch` hook).
* `CONTRIBUTING.md` records trunk-based development as this repository's branching model.

### Consequences

* Good, because routine dotfile and configuration updates land on `main` without branch and merge ceremony.
* Bad, because `main` is not protected by a local `no-commit-to-branch` hook, relying on self-discipline and `prek` checks before committing.

## More Information

Revisit it if multiple maintainers join the repository or if pull-request review gates are needed on `main`.
