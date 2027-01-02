---
status: accepted
date: 2027-01-02
---

# Group model servers instead of adopting llama-swap

## Context and Problem Statement

[llama-swap](https://github.com/mostlygeek/llama-swap) is a reverse proxy that starts and stops model servers such as `llama-server`, `whisper-server`, and `sd-server` on demand, routes each request by its `model` field, and coordinates which models stay loaded across server types.
The homelab runs each model server as its own compose service behind the Caddy `gateway`, and the `llama-server` services already swap and unload their own models in router mode with `--models-max 1` and `--sleep-idle-seconds 300`.
How should the homelab cover the role that llama-swap plays?

## Decision Drivers

* Keep the stack proportional to the workloads it serves, without extra features that need disabling and watching.
* Prefer components with a stable release history and a published image for the platform that the homelab images target: arm64 containers with Vulkan in a krunkit VM.
* Keep one compose service per model server so that profiles, restarts, and logs stay per capability.

## Considered Options

* Adopt llama-swap in front of the model servers.
* Keep the model servers as compose services and group them in one compose file.

## Decision Outcome

Chosen option: "Keep the model servers as compose services and group them in one compose file," because the only capability that llama-swap adds and the homelab can't cheaply match is coordinating memory across server types, and that need hasn't occurred.

* `homelab/inference/compose.yaml` includes the model server services: `llama-server`, `llama-embedding-server`, `llama-speech-server`, `whisper-server`, and `sd-server`.
* Each server directory under `homelab/inference/` holds its `Containerfile`, `compose.yaml`, and, where needed, the `entrypoint` that its image copies.
* `gateway` stays outside the group because it also routes `mcp-server`, `a2a`, and `searxng`.
* Servers release idle memory only with their own flags: `llama-server` uses `--sleep-idle-seconds` set to 300 seconds, `sd-server` uses `--weight-residency-ttl` set to 300 seconds, and `whisper-server` has no idle release.
* `/v1/audio/translations` isn't served as a second `whisper-server`. Clients send `translate=true` to `/v1/audio/transcriptions` instead, since OpenAI deprecated `/v1/audio/translations` and `whisper-1` for shutdown on 2027-02-26.

### Consequences

* Good, because the stack gains no extra proxy hop, no image to build for an unsupported platform, and no release cadence to follow.
* Good, because the bundle discovery of [decision record 0019](0019-organize-models-by-capability-bundles.md) stays in the server entrypoints.
* Bad, because `whisper-server` keeps its model loaded, and nothing coordinates memory across model servers.
* Bad, because OpenAI clients calling `/v1/audio/translations` get no translation service, and Whisper turbo models aren't trained to translate.
* Bad, because `/v1/models` lists only chat models, and one API key grants every model.

### Confirmation

`podman compose --profile '*' config` renders the same services before and after the move, differing only in build contexts and entrypoint paths.

## Pros and Cons of the Options

### Adopt llama-swap in front of the model servers

* Good, because it loads and unloads every server type on demand, queues requests during a swap, and selects among declared sets of concurrent models.
* Good, because its `/v1/models` lists every model, and its `authFile` grants models per API key.
* Bad, because it measures no memory: its capacity router relies on declared numbers.
* Bad, because it publishes no arm64 Vulkan image, so the homelab would build its own.
* Bad, because it would merge the model servers into one container and replace the bundle discovery with generated llama-swap configuration.
* Bad, because most of its features, such as peers, the help agent, and its Model Context Protocol endpoint, serve no homelab workload, and its API keys are off by default.
* Bad, because it released five versions during 2026-11-26 to 2026-12-07, v276 to v280.

## More Information

Revisit this decision when one of these holds:

* Model servers of different types run out of memory together, as in [decision record 0017](0017-route-image-edits-to-sd-server.md).
* A client needs API keys restricted to specific models.
* Upstream llama-swap publishes an arm64 image with Vulkan.
* Upstream whisper.cpp adds idle release or per-request model selection, or turbo transcription and translation are both needed at once.
