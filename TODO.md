# TODO

## 4. Repository & tooling backlog

*   [ ] Consider adding [OpenSSF Scorecard](https://github.com/ossf/scorecard)
        (`aqua:ossf/scorecard`) to the mise configuration, to check the
        Branch-Protection tiers that the `git-setup` skill proposes.
*   [ ] Decide whether the template `AGENTS.md` still needs its line on
        following the project's branching model.
*   [ ] Decide whether the global code smell check covers whole changes rather
        than changed lines.
*   [ ] Build a code smell checker skill or script (guided check against the
        Refactoring Guru code smells catalog before committing).
*   [ ] Add `Containerfile` (multi-stage `uv` + `# snapshot:container:` pins),
        `compose.yaml`, and compose `Makefile` (`up`, `down`, `build`,
        `rebuild`, `ps`, `logs`, `upgrade`) templates to `xdg-templates-dir/`.

## 5. User-adaptive tool-profile skill

*   [ ] Design `$PATH` command discovery without hardcoding OS/package-manager
        paths (avoid locking to `/opt/homebrew/bin`, `~/.local/bin`, etc.) while
        still ignoring ephemeral project-local entries (`.venv/bin`,
        `node_modules/.bin`, `$PWD` subpaths).
*   [ ] Store the reviewed `$PATH` command snapshot and hash in
        `$XDG_STATE_HOME` so re-evaluation only runs on `$PATH` changes.
*   [ ] Curate the user's preferred/active tool list interactively in
        `$XDG_CONFIG_HOME` (separate from the machine-local `$XDG_STATE_HOME`
        snapshot), and prompt only on diffs when the hash changes.
*   [ ] Consider whether domain skills (such as `git-setup` / `git-flow-next`
        recommending `git flow init --preset=github --shared` when
        `git-flow-next` is present) should read the curated tool profile.
