---
name: git-branching
description: Branch, commit, and merge by the repository's branching model, which is trunk-based development, GitHub Flow, or git flow. Use when committing, starting or finishing work on a branch, merging into main or develop, or starting a release or hotfix branch.
---

# Git branching

## Find the model

Check once per repository, in this order, and stop at the first answer:

1.  **git flow configuration.** Read the base branches:

    ```sh
    git config --get-regexp '^gitflow\.branch\..*\.type$'
    ```

    *   `main` and `develop` are `base`: read
        [references/git-flow.md](references/git-flow.md).
    *   Only `main` is `base`, as the git-flow-next `github` preset sets:
        read [references/github-flow.md](references/github-flow.md).
    *   Other base branches: ask the user.
2.  **`AGENTS.md`.** Follow the model that the repository's `AGENTS.md`
    names.
3.  **Evidence.** Infer the model from evidence such as a `develop` branch, a
    `no-commit-to-branch` hook, or merge commits on `main`. Agents MUST show
    the inference and its evidence to the user and wait for confirmation
    before acting on it. If no evidence exists, or with no model confirmed,
    agents MUST ask the user and MUST NOT commit on `main` or merge into it.

Then read only the reference for that model:
[trunk-based development](references/trunk.md),
[GitHub Flow](references/github-flow.md), or
[git flow](references/git-flow.md).

## Rules for every model

*   Agents MUST ask the user before merging a branch into a configured base
    branch (such as `main` or `develop`), and SHOULD show the commits to land:
    `git log --oneline <base>..<branch>`.
*   Agents MUST ask the user before pushing.
*   Agents MUST NOT rewrite pushed history.
*   This skill does not pick version numbers or tag formats. Follow the
    repository's release tooling, or ask the user.

## Clean up branches

1.  Prune stale remote-tracking refs with `git fetch --prune`.
2.  Identify cleanup candidates without deleting configured base branches
    (`main`, `develop`, or `HEAD`):
    *   Merged local branches: `git branch --merged <base>`
    *   Local branches whose upstream is gone: `git branch -vv` (`: gone]`,
        which also catches squash-merged branches deleted on the remote)
3.  Agents MUST list the candidate branches and ask the user before deleting
    any local or remote branch (use `git branch -d` for merged branches, and
    only use `git branch -D` or `git push <remote> --delete` when explicitly
    confirmed).

## Set up git flow

If the user chooses GitHub Flow or git flow and `git flow version` reports
git-flow-next, agents SHOULD ask the user before running one of:

```sh
git flow init --preset=github --shared    # GitHub Flow: main, feature/
git flow init --preset=classic --shared   # git flow: main, develop, feature/,
                                          # release/, hotfix/
```

`--shared` writes a committable `.gitflow` file, so other clones get the same
configuration with `git flow config sync`.
