# TODO

## 5. User-adaptive tool-profile skill

*   [ ] Design `$PATH` command discovery without hardcoding OS/package-manager
        paths, avoiding lock-in to `/opt/homebrew/bin` or `~/.local/bin`, while
        ignoring ephemeral project-local entries such as `.venv/bin`,
        `node_modules/.bin`, and `$PWD` subpaths.
*   [ ] Store the reviewed `$PATH` command snapshot and hash in
        `$XDG_STATE_HOME` so re-evaluation only runs on `$PATH` changes.
*   [ ] Curate the user's preferred and active tool list interactively in
        `$XDG_CONFIG_HOME`, separate from the machine-local `$XDG_STATE_HOME`
        snapshot, and prompt only on diffs when the hash changes.
*   [ ] Consider whether domain skills, such as `git-setup` or `git-flow-next`
        recommending `git flow init --preset=github --shared` when
        `git-flow-next` is present, should read the curated tool profile.

## 7. Homelab TTS alignment & image rebuild

*   [ ] Reconcile original TTS script text with Whisper timestamps (forced
        alignment) if exact intra-sentence SRT timing is needed.
*   [ ] Rebuild `sd-server` cleanly when convenient so the running container
        picks up the updated `entrypoint` (`SCHEDULER` support).
