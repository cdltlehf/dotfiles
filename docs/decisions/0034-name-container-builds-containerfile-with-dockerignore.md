---
status: accepted
date: 2026-12-17
---

# Name container builds `Containerfile` and keep `.dockerignore`

## Context and Problem Statement

Projects build OCI images with Podman or Docker, whichever is installed.
Agent instructions prefer platform-agnostic options and open protocols unless they add complexity.
The build file and its ignore file each have a Docker name and a neutral name, and the two builders read different sets of names.
Which names should projects use?

* Podman reads `Containerfile` or `Dockerfile` by default, and `.containerignore` or `.dockerignore`; when both ignore files exist it uses only `.containerignore`, and `--ignorefile` names another one ([podman-build(1)](https://docs.podman.io/en/latest/markdown/podman-build.1.html)).
* Docker reads `Dockerfile` by default and takes any other name with `-f`.
  It reads `.dockerignore` at the context root, or `<build file>.dockerignore` beside the build file, which takes precedence; its documentation does not mention `.containerignore`, and `docker build` has no option to name an ignore file ([Build context](https://docs.docker.com/build/concepts/context/)).

## Considered Options

* `Dockerfile` and `.dockerignore`.
* `Containerfile` and `.containerignore`, passing `--ignorefile` to Podman.
* `Containerfile` and `.dockerignore`, passing `-f Containerfile` to every builder.

## Decision Outcome

Chosen option: "`Containerfile` and `.dockerignore`, passing `-f Containerfile` to every builder," because it is the only pair both builders honor without builder-specific flags beyond `-f`.

* Name the build file `Containerfile`.
  Build targets pass `-f Containerfile`, so Docker finds it too.
* Keep the ignore file as `.dockerignore`.
  `.containerignore` would leave Docker builds with no ignore file at all.
* Write the ignore file as an allowlist: exclude `*`, then re-include only what the build copies.
* List only the files the image needs in `COPY`; the ignore file is a second guard, not the only one.

### Consequences

* Good, because the filename does not tie the project to one vendor.
* Good, because one ignore file works with Podman and Docker alike.
* Good, because local secrets and data, such as `.env` and `data/`, never reach a remote daemon or remote builder that receives the whole context.
* Bad, because the ignore file still carries Docker's name.
* Bad, because a bare `docker build .` without `-f` fails to find the build file.
* Revisit when Docker documents reading `.containerignore`, or Podman documents reading `<build file>.dockerignore`.
