# TODO

*   Consider adding [OpenSSF Scorecard](https://github.com/ossf/scorecard)
    (`aqua:ossf/scorecard`) to the mise configuration, to check the
    Branch-Protection tiers that the `github-branch-protection` skill
    proposes.
*   Set up this repository with the `git-setup` skill: restore `.gitflow`
    with the `github` preset for branch commands only, remove the stale
    `gitflow.*` entries for deleted branches, move the trunk-based statement
    from `AGENTS.md` to `CONTRIBUTING.md`, and supersede ADR 0036, which says
    `.gitflow` is removed, and ADR 0035, which describes the removed
    `git-branching` skill.
*   Decide whether the template `AGENTS.md` still needs its line on following
    the project's branching model.
*   Remove rules that restate defaults from the `git-archaeology`,
    `pydantic`, and `fastapi` skills.
*   Decide whether the global code smell check covers whole changes rather
    than changed lines.

## User-adaptive tool-profile skill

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

## API / MCP tool design & naming skills

*   [ ] Build an API / MCP tool consistency review skill (side-by-side surface
        comparison of tool names, parameter names, `outputSchema`, and sibling
        symmetry; group optional parameters into `*Options` models to keep
        signatures within lint limits without `# noqa` exemptions).
*   [ ] Build a naming conventions skill (distinguishing `Options` vs `Args` vs
        `Params`, and enforcing consistent domain parameter names across tools).
*   [ ] Build a code smell checker skill or script (guided check against the
        Refactoring Guru code smells catalog before committing).

## Container & compose templates

*   [ ] Add `Containerfile` (multi-stage `uv` + `# snapshot:container:` pins),
        `compose.yaml`, and compose `Makefile` (`up`, `down`, `build`,
        `rebuild`, `ps`, `logs`, `upgrade`) templates to `xdg-templates-dir/`.

## MCP memory workflow skill

*   [ ] Build an MCP memory usage skill defining when to `recall` prior
        decisions, what cross-project preferences to `remember` vs keep in
        repo `TODO.md`/`AGENTS.md`, and when to `forget` stale entries.

## Known issues

*   [ ] `biome` version drifts between `xdg-config-home/mise/config.toml`
        (`2.6.11`), `biome.json` / `xdg-templates-dir/biome.json` `$schema`
        (`2.6.10`), and `prek.toml` / `xdg-templates-dir/prek.toml`
        `additional_dependencies` (`@biomejs/biome@2.6.10`), because
        `prek update` only bumps `rev` and `scripts/snapshots` does not cover
        JSON files. Consider syncing those 4 files from `mise`'s `biome`
        version in `scripts/upgrade` (or `biome migrate --write`).
