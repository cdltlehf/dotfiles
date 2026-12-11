---
status: accepted
date: 2026-12-11
---

# Keep homelab and skills at dotfiles root

## Context and Problem Statement

This repository holds host dotfiles under `xdg-config-home/`, `xdg-templates-dir/`, `platforms/`, and `scripts/`, a self-hosted AI stack under `homelab/`, and reusable agent skills under `skills/`.
When considering custom `pi` packages and multi-tool reuse, should `homelab/` and `skills/` move under a `packages/` monorepo layout, split into separate repositories now, or stay at the repository root?

## Decision Drivers

* Keep maintenance low for a single maintainer.
* Preserve standard tool discovery paths without breaking external consumers.
* Avoid restructuring before an actual distribution boundary requires it.

## Considered Options

* Keep `homelab/` and `skills/` at the repository root, and place any future personal `pi` extensions under `xdg-config-home/agents/pi/extensions/`.
* Restructure `dotfiles` into a `packages/` monorepo with a root `package.json` `pi` manifest.
* Split `homelab/` and reusable `pi` packages into separate repositories immediately.

## Decision Outcome

Chosen option: "Keep `homelab/` and `skills/` at the repository root, and place any future personal `pi` extensions under `xdg-config-home/agents/pi/extensions/`," because moving `skills/` breaks `npx skills add <owner>/<repo>` root discovery, `homelab/` is a deployable stack rather than a package, and there are no custom `pi` packages to distribute yet.

### Consequences

* Good, because `npx skills add` and `pi` root skill discovery keep working without a root `package.json`.
* Good, because one repository keeps linters, templates, and edits synchronized with minimal overhead.
* Bad, because `homelab/` shares a repository with personal workstation dotfiles despite having a distinct runtime lifecycle.
* Bad, because `pi install git:...` can't install personal extensions from `xdg-config-home/` remotely.

## More Information

Revisit this decision when one of these holds:

* `homelab/` needs independent deployment on headless servers or external adoption without workstation dotfiles, at which point extract `homelab/` into its own repository.
* We author reusable `pi` extensions for remote `pi install git:...` distribution, at which point create a dedicated `pi`-package repository with a root manifest.
