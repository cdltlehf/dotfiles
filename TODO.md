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

## 7. Homelab image rebuild

*   [ ] Rebuild `sd-server` cleanly when convenient so the running container
        picks up the updated `entrypoint` (`SCHEDULER` support).

## 8. APG keyboard behavior for the web template

*   [ ] Design vanilla JavaScript, written from the APG pattern pages rather
        than copied from APG example code, for the roles that `aria.css`
        styles but that need scripted keyboard interaction: non-native
        `role="button"`, `tablist`/`tab`, and `toolbar`.
*   [ ] Decide the file layout under `xdg-templates-dir/web/` (one module or
        one per widget), how it relates to the `js/app.js` that the
        downloaded `index.html` references, and how behavior attaches to
        markup (automatic by role or explicit initialization).
*   [ ] Keep the scripts separate from `aria.css`, which stays CSS only.

## 9. Declarative `WORKFLOW.md` layer

*   [ ] Design the multi-agent `WORKFLOW.md` declaration (YAML front-matter +
        Markdown body, Symphony-compatible via ignored unknown keys) for roles,
        topology, context-visibility boundaries, and gates—leaving tool
        permissions to A2A/MCP.
*   [ ] Revise `docs/decisions/0039-place-agent-guidance-by-form.md` (or add a
        new MADR) to capture the separation between `AGENTS.md`, `SKILL.md`,
        `agent.toml`, and `WORKFLOW.md`, plus public vs private/untracked
        settings.
*   [ ] Reference handoffs:
        `/var/folders/lv/r15_lr3x66ldxh03422xgxjc0000gn/T/handoff-dotfiles-workflow-md-and-ts-20270102.md`
        and
        `/var/folders/lv/r15_lr3x66ldxh03422xgxjc0000gn/T/handoff-chatroom-workflow-md-20270102.md`.
