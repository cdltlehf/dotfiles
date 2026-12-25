# TODO

## 1. Media MCP & Shorts pipeline (priority 1)

*   [ ] **Split voice cloning into register + synthesize (`homelab/mcp-server/src/mcp_server/speech.py`):**
        `start_voice_cloning` currently fetches `reference_audio` and sends
        base64 `speaker_ref_b64` (plus `lang` and `speaker_ref_text`) in
        `extra_body` on every `/v1/audio/speech` call, and preset voices also
        re-encode from disk each call. Move to a two-step flow: register a
        voice once (`POST /voices` returning `voice_id`), then synthesize via
        standard `POST /v1/audio/speech` with `voice_id`. (Compatible with
        stateless MCP because `voice_id` is stored persistently like
        `media_id`.)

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
