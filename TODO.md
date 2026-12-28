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

## 6. Shorts pipeline & A2A orchestration

*   [ ] Chain the previous synthesized chunk's trailing audio and text as
        `speaker_ref` for the next chunk in `homelab/mcp-server` `speech.py`
        so chunk boundaries sound natural without resetting prosody.
*   [ ] Expose chunk size as an optional parameter for long text-to-speech
        synthesis. Tune the default below the backend single-call cap, for
        example Qwen3-TTS `40.96s` or `240-260` chars to halve seams versus
        `180` chars.
*   [ ] Consider deriving exact sentence-level SubRip subtitle timestamps
        directly from per-chunk Waveform Audio File Format durations via
        `ffprobe` instead of relying on Whisper reverse transcription when
        chunking is already active.
*   [ ] Apply the `contextless-review` cleanup to `mythos` and `poietes`
        `agent.toml`: Best Current Practice 14 keywords, remove duplicate ID/URL
        and defensive patch phrasing, narrow the topic safety list, align
        `srt`/`vtt`, define `transition_duration`, handle partial briefs, and
        allow `ID or URL`.
*   [ ] Integrate `llama.cpp` `/v1/systemone` as a vendor-neutral Decisions
        interface for the `chatroom` room-level orchestrator so workflow routing
        lives in the room `rule` rather than agent prompts.
*   [ ] After the room orchestrator lands, strip `@poietes` and `NO_REPLY`
        turn-gating from agent prompts and consider splitting visual
        generation into `mythos` for planning, `techne` with optional `krisis`
        for visuals, and `poietes` for audio, video, and caption assembly.

## 7. `number-roles` skill

*   [ ] Rewrite the table with mutually exclusive tests, ordered from
        necessary to arbitrary, and drop the first-matching-row rule. Split
        physical or defined constants (c, a published Λ) from chosen ones
        (a 0.7 threshold). Today a closed-form fit or an empirical Bayes
        estimate passes the Derived test, a penalty chosen on validation
        data passes the Parameter test, and a solver tolerance passes the
        Hyperparameter test.
