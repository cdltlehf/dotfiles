---
status: accepted
date: 2027-01-02
---

# Split update from upgrade and snapshot downloads

## Context and Problem Statement

Setup downloads files that other projects publish, such as the Markdown Architectural Decision Record (MADR) templates and terminal diagnostics scripts, instead of committing copies, so the repository tracks only its own work.
Previously, setup recorded each download in a log that upgrade replayed, and the repository committed any file it adapted.
Two needs break that.
The web template should follow HTML5 Boilerplate instead of a copy that this repository maintains, and the test pages need this repository's style sheets.
Some downloads follow a branch, so one commit installs different files over time, and update and upgrade have no clear boundary.
What do `make update` and `make upgrade` each do, and how does the repository pin and adapt downloads?

## Decision Outcome

* A download writes to a temporary file first, so a failed download keeps the previous file.
  A failed download to stdout stops setup, because an installer must not run on nothing.
* `.gitignore` lists every download that lands inside the repository.
* `make update` makes the machine match this repository and never edits tracked files.
  The same commit installs the same versions, except Homebrew, which installs only current versions.
* `make upgrade` fetches newer upstream versions and records them in tracked files where a record exists.
  Homebrew, mise itself, Vale styles, and skills have no record, so upgrade refreshes them without one.
* `scripts/downloads` lists every file that setup downloads.
  Setup runs it, and update and upgrade run it again with `__DOTFILES_REFRESH=1`, so a changed URL takes effect.
* A setup download that follows a moving reference pins it in a variable with a `# snapshot:<protocol>:<input>` comment on the preceding line.
  Upgrade splits the comment at its first two colons, passes the input to the executable `scripts/snapshots.d/<protocol>`, and replaces the whole quoted value on the next line with its output.
  A resolver that can't resolve its input exits nonzero or prints nothing, and upgrade then stops with the file and the comment.
  The `github` protocol takes `<owner>/<repo>@<ref>` and resolves the ref to a commit with `git ls-remote`:

  ```sh
  # snapshot:github:ThomasDickey/xterm-snapshots@master
  readonly XTERM_COMMIT="<commit>"
  ```

  A value without the comment stays as written. Tags, such as version `4.0.0`, move by hand.
  Installers that run once from stdout, such as Homebrew's, aren't pinned.
* A download that this repository adapts passes through a filter in `scripts/filters/`, which rewrites stdin to stdout and does nothing else.
  The repository commits no adapted copy, because it shouldn't maintain a well-defined upstream template.
* The `container` protocol takes `<registry>/<repository>:<tag>` and pins `<registry>/<repository>:<tag>@<digest>` using the multi-platform index digest from the registry's anonymous HTTP token API.
  Containerfiles pin base images in an `ARG` before the first `FROM`, and Compose files quote `image`:

  ```dockerfile
  # snapshot:container:docker.io/library/python:3.14-alpine
  ARG PYTHON="docker.io/library/python:3.14-alpine@sha256:<digest>"
  FROM ${PYTHON} AS builder
  ```

* `scripts/snapshots` upgrades every tracked file outside `docs/` that has a `# snapshot` comment, including indented comments, and accepts paths to limit the search.
* Distribution packages from `dnf` or `apk`, npm tools, and templates stay unpinned.
* In `homelab/`, `make update` builds and restarts services from the pinned state, and `make upgrade` refreshes lock files and homelab snapshots before running `make update`.

### Consequences

* Good, because update is reproducible apart from Homebrew, and every upgrade leaves a diff.
* Good, because `scripts/downloads` lists every setup download, and every adaptation is a filter in `scripts/filters/`.
* Bad, because upgrade needs a resolver for each snapshot protocol.
* Bad, because update downloads every listed file again.
* Bad, because a filter can break when its upstream changes. It then fails instead of writing a wrong file.
* Bad, because distribution packages and npm tools still move over time, registries without anonymous tokens fail resolution, and `homelab/` `make upgrade` restarts services.

## More Information

Revisit when the homelab needs another snapshot protocol, or if a registry used here stops issuing anonymous tokens or changes its HTTP API.
