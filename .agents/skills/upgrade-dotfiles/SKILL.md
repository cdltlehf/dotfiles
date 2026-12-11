---
name: upgrade-dotfiles
description: Upgrade packages, tools, lockfiles, and host links in this dotfiles repository, then verify configuration drift before committing. Use when asked to upgrade, update, or refresh the repository and local environment.
---

# Upgrade dotfiles

Run a full system and repository upgrade, then verify drift before staging.

1.  Run `make upgrade install` to update package indexes, upgrade managed
    tools, hooks, plugins, and skills, and refresh links.
2.  Run `make diff`, `make installcheck`, and `biome check biome.json`. If a
    tool upgrade introduces a schema or template mismatch, sync both the root
    config and `xdg-templates-dir/`.
3.  Review `git status` and `git diff --stat`. Separate dependency or lockfile
    updates from configuration fixes, and ask the user before committing or
    pushing.
