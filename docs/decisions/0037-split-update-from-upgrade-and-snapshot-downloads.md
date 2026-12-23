---
status: accepted
date: 2026-12-23
---

# Split update from upgrade and snapshot downloads

## Context and Problem Statement

Setup downloads files that other projects publish, such as the MADR templates and terminal diagnostics scripts, instead of committing copies, so the repository tracks only its own work.
Previously, setup recorded each download in a log that upgrade replayed, and the repository committed any file it adapted.
Two needs break that.
The web template should follow HTML5 Boilerplate instead of a copy that this repository maintains, and the test pages need this repository's style sheets.
Some downloads follow a branch, so one commit installs different files over time, and update and upgrade have no clear boundary.
What do `make update` and `make upgrade` each do, and how does the repository pin and adapt downloads?

## Decision Outcome

* A download writes to a temporary file first, so a failed download keeps the previous file.
  A failed download to stdout stops setup, because an installer must not run on nothing.
* A download that lands inside the repository is listed in `.gitignore`.
* `make update` makes the machine match this repository and never edits tracked files.
  The same commit installs the same versions, except Homebrew, which installs only current versions.
* `make upgrade` fetches newer upstream versions and records them in tracked files where a record exists.
  Homebrew, mise itself, Vale styles, and skills have no record, so upgrade refreshes them without one.
* `scripts/downloads` lists every file that setup downloads.
  Setup runs it, and update and upgrade run it again with `__DOTFILES_REFRESH=1`, so a changed URL takes effect.
* A setup download that follows a moving reference pins it in a variable with a `# snapshot:<protocol>:<input>` comment on the line above.
  Upgrade splits the comment at its first two colons, passes the input to the executable `scripts/snapshots.d/<protocol>`, and replaces the whole quoted value on the next line with its output.
  A resolver that cannot resolve its input exits nonzero or prints nothing, and upgrade then stops with the file and the comment.
  The `github` protocol takes `<owner>/<repo>@<ref>` and resolves the ref to a commit with `git ls-remote`:

  ```sh
  # snapshot:github:ThomasDickey/xterm-snapshots@master
  readonly XTERM_COMMIT="<commit>"
  ```

  A value without the comment stays as written; tags, such as MADR `4.0.0`, move by hand.
  Installers that run once from stdout, such as Homebrew's, are not pinned.
* A download that this repository adapts passes through a filter in `scripts/filters/`, which rewrites stdin to stdout and does nothing else.
  The repository commits no adapted copy, because it should not maintain a well-defined upstream template.

### Consequences

* Good, because update is reproducible apart from Homebrew, and every upgrade leaves a diff.
* Good, because every setup download is listed in `scripts/downloads`, and every adaptation is a filter in `scripts/filters/`.
* Bad, because upgrade needs a resolver for each snapshot protocol.
* Bad, because update downloads every listed file again.
* Bad, because a filter can break when its upstream changes; it then fails instead of writing a wrong file.

## More Information

Revisit when the homelab needs another snapshot protocol, such as Ubuntu snapshots.
[ADR 0038](0038-snapshot-container-images.md) adds the `container` protocol.
