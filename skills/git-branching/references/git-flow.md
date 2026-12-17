# Git flow

Source: [A successful Git branching model](https://nvie.com/posts/a-successful-git-branching-model/).
Commands follow git-flow-next; `git flow version` shows the implementation.
Read branch names and merge settings from
`git config --get-regexp '^gitflow\.'` rather than assuming the defaults.

## Rules

*   Agents MUST NOT commit directly on `main` or `develop`. `main` changes
    only through release and hotfix finishes: "each time when changes are
    merged back into master, this is a new production release by definition."
*   Agents MUST NOT merge into `main` or `develop` with plain `git merge`.
    `finish` merges with `--no-ff`, which "avoids losing information about
    the historical existence of a feature branch."
*   Agents SHOULD run the project's checks on a branch before finishing it.

## Feature

```sh
git flow feature start <name>     # from develop
git flow feature finish <name>    # merge into develop, delete the branch
```

Start a feature on top of another unfinished feature only when it needs that
work, and say so; finishing the later one brings both into `develop`.

## Release and hotfix

A release ships the state of `develop` as one version on `main`, and "that
commit on master must be tagged." Release and hotfix branches are named by
version. Take the version from the repository's release tooling, or ask the
user; the tag format follows `gitflow.branch.<type>.tagprefix`.

```sh
git flow release start <version>  # from develop
# fix only release blockers
git flow release finish <version> # merge into main and develop, tag it

git flow hotfix start <version>   # from main
git flow hotfix finish <version>  # merge into main and develop, tag it
```

`finish` may push depending on `gitflow.*.finish.push`. Check that setting
first, and pass `--nopush` or ask the user before running `finish` if it pushes.
