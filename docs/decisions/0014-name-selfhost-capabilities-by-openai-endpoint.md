---
status: superseded by ADR-0019
date: 2026-11-29
---

# Name self-hosted capabilities by OpenAI endpoint

## Context and Problem Statement

`homelab/Makefile`, `homelab/*/compose.yaml`, `homelab/scripts/models-download`, `profile.local.example`, and `scripts/setup` group models by capability using directory names, Compose profiles, and `SELFHOST_<CAPABILITY>_MODEL` variables.
Text and audio synthesis already follow their OpenAI endpoint leaf names (`responses`, `embeddings`, and `speech`), while transcription uses the broader modality name `audio` (`/v1/audio/transcriptions`) and image generation uses `images` (`/v1/images/generations`).
Adding a dedicated image editing endpoint (`/v1/images/edits`) would repeat the same ambiguity between the broad `images` modality and the specific `generations` and `edits` operations.
How should self-hosted model directories, Compose profiles, and `SELFHOST_*` capability variables be named?

## Decision Drivers

* Each capability name unambiguously identifies the OpenAI endpoint it serves.
* Model directories, Compose profiles, and `SELFHOST_<CAPABILITY>_*` variable names share one predictable mapping.
* Splitting endpoints under the same modality (such as `/v1/audio/speech` vs `/v1/audio/transcriptions`, or `/v1/images/generations` vs `/v1/images/edits`) requires no ad-hoc exceptions.

## Considered Options

* Keep the mixed modality/endpoint names (`audio`, `speech`, `images`) and add `image-edits`.
* Name every capability by role (`chat`, `tts`, `stt`, `image-gen`, `image-edit`).
* Name every capability after its OpenAI endpoint (`responses`, `embeddings`, `speech`, `transcriptions`, `image-generations`, `image-edits`).

## Decision Outcome

Chosen option: "Name every capability after its OpenAI endpoint," because `responses`, `embeddings`, and `speech` already follow this pattern and it scales cleanly when multiple endpoints share a modality.

* Capabilities use the OpenAI endpoint leaf name when unambiguous (`responses`, `embeddings`, `speech`, `transcriptions`), and singular `<modality>-<leaf>` when the leaf alone is generic (`image-generations`, `image-edits`, and future `video-*`).
* Each capability uses the same kebab-case identifier for its Compose profile and its flat directory under `${XDG_DATA_HOME:-$HOME/.local/share}/models/<capability>/`.
* Environment variables that configure a capability's model convert that identifier to `UPPER_SNAKE_CASE`: `SELFHOST_<CAPABILITY>_MODEL` (for example, `SELFHOST_TRANSCRIPTIONS_MODEL`, `SELFHOST_IMAGE_GENERATIONS_MODEL`, and `SELFHOST_IMAGE_EDITS_MODEL`), extending [ADR 0009](0009-name-selfhost-environment-variables-by-direction.md).
  `llama-server`-backed capabilities (`responses`, `speech`) hold model IDs without `.gguf`, single-file backends (`transcriptions`, `image-generations`) hold filenames with extensions, and multi-file capabilities (`image-edits`) hold a subdirectory name under `models/<capability>/<model>/` whose companion weights are resolved inside that directory.
* An optional shared `SELFHOST_MODELS_DIR` overrides the models root directory across all capabilities (defaulting to `${XDG_DATA_HOME:-$HOME/.local/share}/models`).
* App variables and service names keep their own names (`MCP_IMAGE_MODEL`, `MCP_TRANSCRIBE_MODEL`, `MCP_SPEECH_MODEL`, `whisper-server`, `sd-server`).
  mcp-server enables a model-backed capability when its model variable is set, so it needs no feature flag for it.

### Consequences

* Good, because `speech` and `transcriptions` sit symmetrically under `/v1/audio/*`, and `image-generations` and `image-edits` sit symmetrically under `/v1/images/*`.
* Good, because `homelab/Makefile` profile detection, `homelab/scripts/models-download`, and `scripts/setup` follow a single mechanical rule.
* Bad, because existing host model directories (`models/audio`, `models/images`) and variables (`SELFHOST_AUDIO_MODEL`, `SELFHOST_IMAGE_MODEL`) must be renamed during migration.

### Confirmation

`homelab/Makefile`, `homelab/*/compose.yaml`, `homelab/scripts/models-download`, `profile.local.example`, and `scripts/setup` contain no `models/audio`, `models/images`, `SELFHOST_AUDIO_MODEL`, or `SELFHOST_IMAGE_MODEL` references.

## More Information

This decision extends [ADR 0009](0009-name-selfhost-environment-variables-by-direction.md) and complements [ADR 0011](0011-defer-rerank-video-and-realtime-endpoints.md).
Revisit this naming if the homelab adopts a non-OpenAI primary API surface where endpoint names no longer match OpenAI routes.
