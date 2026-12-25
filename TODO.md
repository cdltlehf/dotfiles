# TODO

## 1. Media MCP & Shorts pipeline (priority 1)

*   [ ] **Consider job `progress` reporting** in
        `homelab/mcp-server/src/mcp_server/media.py`.
*   [ ] **Consider raising `POLL_WAIT_SECONDS` beyond `50s`** only alongside
        higher client timeouts (currently capped under the 60-second MCP SDK
        default) so `llama-server` does not wake up and compete for RAM
        mid-render while `sd-server` generates an image (`~125-150s` at
        `576x1024`).
*   [ ] **Isolate non-OpenAI image parameters (`homelab/mcp-server/src/mcp_server/image/`):**
        `image/sd_cpp.py` injects `<sd_cpp_extra_args>` XML tags
        (`negative_prompt`, `strength`, `seed`) and `<lora:...>` tags into
        OpenAI image payloads and falls back to `/sdapi/v1/txt2img` for hires
        fix. Keep standard `/v1/images/generations` and `/v1/images/edits`
        payloads clean, and isolate backend-specific extensions behind a
        dedicated adapter or custom endpoint.
*   [ ] **Split voice cloning into register + synthesize (`homelab/mcp-server/src/mcp_server/speech.py`):**
        `start_voice_cloning` currently fetches `reference_audio` and sends
        base64 `speaker_ref_b64` (plus `lang` and `speaker_ref_text`) in
        `extra_body` on every `/v1/audio/speech` call, and preset voices also
        re-encode from disk each call. Move to a two-step flow: register a
        voice once (`POST /voices` returning `voice_id`), then synthesize via
        standard `POST /v1/audio/speech` with `voice_id`. (Compatible with
        stateless MCP because `voice_id` is stored persistently like
        `media_id`.)
*   [ ] **Decide on `whisper.cpp` translate routing (`audio.py`, `Caddyfile`):**
        `Caddyfile` intentionally rewrites `/v1/audio/transcriptions` to
        `whisper-server`'s `/inference`, and `audio.py` sends
        `extra_body={"translate": "true"}`. Optionally expose
        `/v1/audio/translations` at the gateway to keep `audio.py` on the
        standard SDK path.
*   [ ] **Add a `motion` option** (`none`, `zoom_in`, `zoom_out`, `pan_up`,
        `pan_down`, `pan_left`, `pan_right`) to `start_image_to_video` using
        `ffmpeg` `zoompan` for Ken Burns motion without extra GPU/model usage.
*   [ ] **Add word-timestamp output** to `start_audio_transcription`
        (`srt` and `vtt` are already supported in `audio.py`).
*   [ ] **Add `start_burn_subtitles`** to `mcp-server` to burn 9:16-safe
        captions (bold font, outline, safe bottom `MarginV` margin) onto Shorts
        videos via `ffmpeg`.
*   [ ] **Add `start_mix_audio`** (narration + BGM with low default gain,
        sidechain ducking, and fade-out) for richer Shorts audio.
*   [ ] **Address Podman VM memory pressure during Shorts runs** (~17.3 GB peak
        on a 15.26 GB VM): raise VM RAM to `18-19 GB` (`podman machine set
        --memory 18432`) and/or reduce idle residency TTLs
        (`llama-speech-server --sleep-idle-seconds`, `sd-server
        --weight-residency-ttl`).
*   [ ] **Rebuild/restart `mcp-server`** after finishing flattened parameter
        edits for `start_image_generation`, `start_image_edit`, and
        `start_image_to_video` (`homelab/mcp-server/`).

## 2. Memory & RAG deep dive (deferred)

*   [ ] **Consolidate memory schema and track embedding version
        (`rag.py`, `memory/schema.sql`, `settings.py`):**
        Store explicit embedding `dimension` (or model version) alongside
        `model` in `chunks` so replacing weights or dimensions under the same
        model name cannot silently mix vector spaces. Remove duplication between
        `memory/schema.sql` and `rag.py:_SCHEMA_SQL`, and fix
        `settings.py:memory_database_path` (currently only `.parent` is used
        because `rag.py` hardcodes `index.db`).
*   [ ] Build an MCP memory usage skill defining when to `recall` prior
        decisions, what cross-project preferences to `remember` vs keep in
        repo `TODO.md`/`AGENTS.md`, and when to `forget` stale entries.

## 3. Security hardening (deferred)

*   [ ] **Close DNS-rebinding TOCTOU window in `fetch_web` (`homelab/mcp-server/src/mcp_server/net.py`):**
        `validate_public_url` resolves DNS separately before
        `http_client.stream`, leaving a DNS-rebinding (TOCTOU) window between
        validation and connection. Pin the resolved IP (or connect through a
        validated resolver/transport) while preserving TLS SNI/Host validation.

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

## Known issues

*   [ ] `biome` version drifts between `xdg-config-home/mise/config.toml`
        (`2.6.11`), `biome.json` / `xdg-templates-dir/biome.json` `$schema`
        (`2.6.10`), and `prek.toml` / `xdg-templates-dir/prek.toml`
        `additional_dependencies` (`@biomejs/biome@2.6.10`), because
        `prek update` only bumps `rev` and `scripts/snapshots` does not cover
        JSON files. Consider syncing those 4 files from `mise`'s `biome`
        version in `scripts/upgrade` (or `biome migrate --write`).
