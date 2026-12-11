---
status: accepted
date: 2026-12-11
---

# Keep pi extensionless with tmux harness notes

## Context and Problem Statement

`pi` ships only four core tools: `read`, `bash`, `edit`, and `write`, with no built-in background bash runner or subagent tool.
Third-party npm packages such as `pi-subagents` and `pi-schedule-prompt` run single-maintainer code with full user permissions and add external dependencies.
How should `pi` handle long-running processes and fresh-context delegation while keeping maintenance minimal?

## Decision Drivers

* Avoid third-party npm packages running with full user permissions.
* Keep tool schemas minimal so small local models such as Gemma 4 stay reliable.
* Maintain zero custom TypeScript extension code until a recurring workflow requires it.

## Considered Options

* Stay extensionless and guide `pi` through `APPEND_SYSTEM.md` using `tmux` and `pi --print`.
* Install the upstream creator's zero-dependency `badlogic/pi-subagent` extension.
* Author a custom local extension for background jobs and completion notifications.

## Decision Outcome

Chosen option: "Stay extensionless and guide `pi` through `APPEND_SYSTEM.md` using `tmux` and `pi --print`," because it requires zero maintained extension code, adds no tool schemas, and passes end-to-end tests on the local Gemma 4 model.

* Long-running servers and watchers run in detached `pi-<name>` `tmux` sessions inspected with `tmux capture-pane`.
* Blocking commands that eventually finish run directly in foreground `bash`, which has no default timeout.
* Fresh-context delegation invokes `pi --print --no-session --provider "$PI_PROVIDER" --model "$PI_MODEL"`.

### Consequences

* Good, because there is no extension code or third-party package to maintain across `pi` upgrades.
* Good, because the model keeps only four built-in tool schemas, which works reliably on small local models.
* Good, because users can attach to any `pi-<name>` `tmux` session directly.
* Bad, because finished background `tmux` jobs don't automatically wake an idle `pi` turn.
* Bad, because `pi --print` subagents run synchronously and block the parent until they exit.

## More Information

Revisit this decision when one of these holds:

* Workflows need async background subagents or a live subagent status widget often enough to justify adopting `badlogic/pi-subagent`.
* Automatic completion wakeup via `pi.sendMessage` with `triggerTurn: true` becomes a recurring need, justifying a small local extension under `xdg-config-home/agents/pi/extensions/`.
