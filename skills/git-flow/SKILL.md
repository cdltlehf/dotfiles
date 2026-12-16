---
name: git-flow
description: Use git flow commands for branches in repositories initialized with git flow. Use when starting or finishing work on a branch, merging into develop or main, releasing, hotfixing, or tagging a version in a repository whose git config has gitflow.initialized.
---

# git flow

The key words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are to be
interpreted as described in BCP 14 (RFC 2119 and RFC 8174).

## When this applies

Check once per repository:

```sh
git config --get gitflow.initialized
```

If it prints `true`, branch work in that repository MUST go through `git flow`
commands. Read the branch names and merge settings from
`git config --get-regexp '^gitflow\.'` rather than assuming the defaults.
`git flow version` shows the implementation; this guide follows git-flow-next.

If `git flow` is installed but the repository is not initialized, and it has a
`develop` branch or the user asks for git flow, agents SHOULD ask the user
before running:

```sh
git flow init --preset=classic --defaults   # main, develop, feature/, release/, hotfix/
```

`init` writes only to `.git/config` unless told otherwise, so other clones
need it too. `--shared` also writes a committable `.gitflow` file.

## Rules

*   Agents MUST NOT merge into `main` or `develop` with plain `git merge`,
    fast-forward or not. `main` changes only through `release` or `hotfix`
    finishes, which merge with a merge commit and tag the version.
*   Agents MUST NOT commit directly on `main` or `develop`.
*   Agents MUST ask the user before finishing a release or hotfix and before
    pushing, and SHOULD show the commits that will land.
*   Agents MUST NOT rewrite pushed history to fix a merge that skipped the
    flow. Tag the pushed commit, or fix it in the next release.

## Feature

```sh
git flow feature start <name>     # from develop
# commit work
git flow feature finish <name>    # merge into develop, delete the branch
```

Start a feature on top of another unfinished feature only when it needs that
work, and say so; finishing the later one brings both into `develop`.

## Release

A release ships the state of `develop` as one version on `main`.

```sh
git flow release start <version>  # from develop
# bump the version in the project manifest; fix only release blockers
git flow release finish <version> # merge into main with a merge commit,
                                  # tag it, merge back into develop,
                                  # delete the branch
git push origin main develop --tags
```

The version MUST follow Semantic Versioning. Before 1.0.0, a breaking change
bumps the minor version, such as 0.1.0 to 0.2.0; after it, the major version.
Look for `BREAKING CHANGE` or `!` in the commits since the last tag:

```sh
git log --oneline "$(git describe --tags --abbrev=0 2>/dev/null || git rev-list --max-parents=0 HEAD)"..develop
```

## Hotfix

```sh
git flow hotfix start <version>   # from main
# fix and bump the patch version
git flow hotfix finish <version>  # merge into main and develop, tag it
git push origin main develop --tags
```

## Checks

*   Run the project's checks on the branch before finishing it.
*   `finish` may push or fetch, depending on the configuration; read its
    output, and tell the user what reached the remote.
