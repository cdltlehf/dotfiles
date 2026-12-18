---
name: upgrade-dotfiles
description: Upgrade packages, tools, lockfiles, and host links in this dotfiles repository, then verify configuration drift before committing. Use when asked to upgrade, update, or refresh the repository and local environment.
---

# Upgrade dotfiles

Run a full system and repository upgrade, then verify drift before staging.

1.  Run `make upgrade install` to upgrade managed tools, hooks, plugins,
    skills, and snapshots, install the recorded versions, and refresh links.
2.  Run `make diff`, `make installcheck`, and `biome check biome.json`.
    *   Sync both the root config and `xdg-templates-dir/` when a tool upgrade
        introduces a schema or template mismatch.
    *   Report drift and orphans from `brew-diff`, `mise-diff`, `links-diff`,
        `skills-diff`, and inactive `pi` package directories under
        `${PI_CODING_AGENT_DIR:-$XDG_CONFIG_HOME/pi/agent}/npm`.
    *   Agents MUST ask the user before running destructive cleanup such as
        `mise prune` or removing orphan package directories.
3.  Review `git status` and `git diff --stat`. Separate dependency or lockfile
    updates from configuration fixes, and ask the user before committing or
    pushing.
