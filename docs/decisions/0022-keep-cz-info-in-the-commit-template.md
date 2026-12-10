---
status: accepted
date: 2026-12-10
---

# Keep cz info in the commit template

## Context and Problem Statement

Setup writes the Git commit template from the output of `cz schema` and `cz info`, so the template shows the format that the commitizen `commit-msg` hook checks.
In commitizen 4.20.1, `cz info` recommends an `improvement` type, which an early draft of Conventional Commits suggested.
The hook pattern of the same commitizen accepts only `build`, `bump`, `chore`, `ci`, `docs`, `feat`, `fix`, `perf`, `refactor`, `revert`, `style`, and `test`, so a commit typed `improvement` fails the hook.
Should the template keep the output of `cz info`?

## Decision Drivers

* The template comes from commitizen unmodified, so it follows commitizen upgrades.
* Avoid code that only works around a fault in another project.

## Considered Options

* Filter the `improvement` paragraph out of `cz info`.
* Drop `cz info`, and keep only `cz schema`.
* Keep `cz info` unchanged, and record the conflict as a known issue.

## Decision Outcome

Chosen option: "Keep `cz info` unchanged, and record the conflict as a known issue," because a filter breaks silently when the text changes, and the explanation in `cz info` stays useful apart from this paragraph.

### Consequences

* Good, because the template still matches what commitizen prints.
* Bad, because the template recommends a type that the hook rejects.

## More Information

### Revisit Criteria

* Revisit when commitizen removes `improvement` from `cz info` or adds it to the hook pattern.
* Revisit if the repository replaces commitizen.
