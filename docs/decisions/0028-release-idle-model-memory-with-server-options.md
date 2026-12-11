---
status: accepted
date: 2026-12-11
---

# Release idle model memory with server options

## Context and Problem Statement

[ADR 0027](0027-group-model-servers-instead-of-adopting-llama-swap.md) keeps one compose service per model server instead of a proxy that starts and stops them.
Each server then holds its model in memory until it exits, unless the server itself releases it.
`whisper-server` also ran twice, once per default task, so a second copy of the same model served `/v1/audio/translations`.
How do the model servers release idle memory, and does translation keep its own server?

## Decision Drivers

* Build no process supervision or request coordination beside the servers.
* Load each model once.
* Follow what upstream servers and the OpenAI API support, and adopt new server options when they appear.

## Considered Options

* Release memory only with each server's own options, and close the translations endpoint.
* Stop and start containers from outside when they go idle, and keep a translation server.

## Decision Outcome

Chosen option: "Release memory only with each server's own options, and close the translations endpoint," because the servers already offer the options that matter, and the endpoint served only a deprecated contract at the cost of a second model copy.

* The `llama-server` services sleep after 300 idle seconds with `--sleep-idle-seconds`.
* `sd-server` releases its weights after 300 idle seconds with `--weight-residency-ttl`.
* `whisper-server` has no idle release, so its model stays loaded.
* `whisper-server` reads a `translate` field on each request, so clients send `translate=true` to `/v1/audio/transcriptions` instead of calling `/v1/audio/translations`.

### Consequences

* Good, because the STT model loads once instead of twice.
* Good, because no code beside the servers decides when models load.
* Bad, because the `whisper-server` model holds memory while idle.
* Bad, because transcriptions and translations wait for each other in one `whisper-server`.
* Bad, because OpenAI clients that call `/v1/audio/translations` get no translation service.
  OpenAI deprecated that endpoint and `whisper-1` and shuts both down on 2027-02-26, and llama-swap doesn't route the endpoint either.
* Bad, because Whisper turbo models aren't trained to translate and return the source language when asked to.
  Translation needs a multilingual model such as `medium` or `large`.

## More Information

Revisit this decision when one of these holds:

* whisper.cpp adds an idle release or a choice of model per request.
* Transcription with a turbo model and translation are both needed at once.
