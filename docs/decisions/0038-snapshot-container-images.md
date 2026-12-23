---
status: accepted
date: 2026-12-23
---

# Snapshot container images

## Context and Problem Statement

[ADR 0037](0037-split-update-from-upgrade-and-snapshot-downloads.md) pins downloads under `# snapshot` comments and leaves other protocols for later.
The Containerfiles and Compose files name base images by moving tags, such as `python:3.14-alpine` and `searxng:latest`, so one commit builds different images over time.
How does the repository pin container images, and what do update and upgrade do for the homelab?

## Decision Outcome

* The `container` protocol takes `<registry>/<repository>:<tag>` and pins `<registry>/<repository>:<tag>@<digest>`.
  The digest names the multi-platform index, so the pin works on every architecture.
  `scripts/snapshots.d/container` reads it from the registry's HTTP API with an anonymous token, so no container tool is required.
* A Containerfile pins a base image in an `ARG` before the first `FROM`, and a Compose file quotes its `image`:

  ```dockerfile
  # snapshot:container:docker.io/library/python:3.14-alpine
  ARG PYTHON="docker.io/library/python:3.14-alpine@sha256:<digest>"
  FROM ${PYTHON} AS builder
  ```

* `scripts/snapshots` upgrades every tracked file outside `docs/` that has a `# snapshot` comment, and takes paths to limit the search.
  The comment may be indented, as in Compose files.
* Builds fetch Git sources by a `github` snapshot of the commit and copy tools, such as uv, from pinned images.
  Distribution packages from `dnf` or `apk`, and tools that npm installs, stay unpinned.
* Templates do not pin images, so a new project starts from current tags.
* In `homelab/`, `make update` builds and restarts the services from the pinned state, and `make upgrade` upgrades the lock files and the homelab snapshots, then runs `make update`.

### Consequences

* Good, because a commit builds on the same base images on every machine, and each upgrade shows the image changes in a diff.
* Bad, because distribution packages and npm tools in a build still change over time.
* Good, because one resolver covers Docker Hub, GitHub Container Registry, Quay, and the Fedora registry.
* Bad, because a registry that does not issue anonymous tokens cannot be resolved.
* Bad, because `make upgrade` in `homelab/` now restarts the services.

## More Information

Revisit the resolver if a registry used here stops issuing anonymous tokens or changes its HTTP API.
