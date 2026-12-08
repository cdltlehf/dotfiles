---
status: accepted
date: 2026-12-07
---

# Organize models by capability bundles

## Context and Problem Statement

[ADR 0014](0014-name-selfhost-capabilities-by-openai-endpoint.md) named self-hosted capabilities after OpenAI endpoints (`responses`, `embeddings`, `speech`, `transcriptions`, `image-generations`) and placed model files directly under `${XDG_DATA_HOME:-$HOME/.local/share}/models/<capability>/`.
Three problems emerged as split-file diffusion models and speculative draft models were added:

* Auxiliary directories (`loras/`, `upscalers/`) and shared components (text encoders, VAEs, draft models) sat alongside runnable models, forcing per-capability glob rules in `homelab/Makefile`.
* Single-file checkpoints and multi-file DiT pipelines required different environment variables and upstream repository paths (such as `split_files/`).
* Naming capabilities after OpenAI endpoint paths coupled host storage and Compose profiles to one API vendor's URL structure.

How should model directories, Compose profiles, and `SELFHOST_<CAPABILITY>_*` variables be structured so that single-file and multi-file models work uniformly?

## Decision Drivers

* Keep host model storage and Compose profiles vendor-neutral and independent of specific model families or upstream repository layouts.
* Support both single-file and split-file models with one uniform discovery rule across all capabilities.
* Keep every container read-only bind mount self-contained so relative symlinks never escape a mount boundary.

## Considered Options

* Keep flat OpenAI-endpoint directories and add per-component environment variables (`_LLM`, `_VAE`).
* Split directories strictly by component role (`checkpoints/`, `diffusion-models/`, `text-encoders/`, `vae/`) and wire pairs via environment variables.
* Name capabilities by role (`chat`, `embeddings`, `tts`, `stt`, `image`) and separate runnable `bundles/<id>/` from shared `components/<role>/`.

## Decision Outcome

Chosen option: "Name capabilities by role (`chat`, `embeddings`, `tts`, `stt`, `image`) and separate runnable `bundles/<id>/` from shared `components/<role>/`," because it eliminates per-capability glob exceptions, supports single-file and split-file models with one `SELFHOST_<CAPABILITY>_MODEL` variable, and keeps symlinks closed inside each container mount.

* Capabilities use role-based kebab-case names (`chat`, `embeddings`, `tts`, `stt`, `image`) for directories under `$XDG_DATA_HOME/models/`, Compose profiles, and `SELFHOST_<CAPABILITY>_MODEL` variables.
* Every runnable model lives in `<capability>/bundles/<id>/`; shared building blocks live in `<capability>/components/<role>/` and are linked into bundles via two-level relative symlinks (`../../components/<role>/<file>`) using role names (`draft.gguf`, `text-encoder.*`, `vae.*`).
* `llama-server` (`chat`) generates `/tmp/models.ini` from `/models/bundles/*/` at startup and launches with `--models-preset`, wiring `mmproj`, `model-draft`, and an optional per-bundle `llama.ini` without hardcoding model-specific flags.
* `sd-server` (`image`) inspects `/models/bundles/${MODEL}` at startup, sources an optional per-bundle `sd.env`, and selects `--diffusion-model` + `--llm` + `--vae` when role links exist, or `--model` otherwise.
* `homelab/Makefile` discovers every capability with one rule: `$(SELFHOST_MODELS_DIR)/$(1)/bundles/*`.

### Consequences

* Good, because `homelab/Makefile`, `scripts/setup`, and `homelab/scripts/models-download` share one uniform bundle convention across all five capabilities.
* Good, because real weight files keep upstream filenames under `bundles/` or `components/`, while containers see vendor-neutral role links inside `:ro` mounts.
* Bad, because existing host model directories and local profile variables (`SELFHOST_RESPONSES_MODEL`, `SELFHOST_SPEECH_MODEL`, `SELFHOST_TRANSCRIPTIONS_MODEL`, `SELFHOST_IMAGE_GENERATIONS_MODEL`) must be migrated once.

## More Information

This decision supersedes [ADR 0014](0014-name-selfhost-capabilities-by-openai-endpoint.md) and extends [ADR 0009](0009-name-selfhost-environment-variables-by-direction.md).
