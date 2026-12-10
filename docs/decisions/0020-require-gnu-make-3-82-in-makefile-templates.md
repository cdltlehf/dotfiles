---
status: accepted
date: 2026-12-10
---

# Require GNU make 3.82 in Makefile templates

## Context and Problem Statement

The Makefile templates in `xdg-templates-dir/` set `.SHELLFLAGS`, `.DEFAULT_GOAL`, `.DELETE_ON_ERROR`, and `MAKEFLAGS` options, and use `:=`, pattern rules, `$(wildcard)`, and `$(MAKEFILE_LIST)`.
These are GNU make features.
POSIX.1-2024 `make` defines none of them; it has `::=` instead of `:=`, and leaves targets with `%` to the implementation.
GNU make 3.81, which macOS still installs as `/usr/bin/make`, ignores `.SHELLFLAGS` without a warning, so recipes run without `-eu -o pipefail`.
A project created from a template can run on any machine, not only on one that this repository set up.
Which `make` do the templates target?

## Decision Drivers

* A template behaves the same on every machine, or stops with an error.
* The `help` target keeps the code that it adapts from kubebuilder, as `REFERENCES` records.
* One template per purpose, with no copy to keep in step.

## Considered Options

* Rewrite the templates for POSIX `make`.
* Keep a POSIX template next to each GNU template.
* Keep GNU make, and stop on a GNU make older than 3.82.

## Decision Outcome

Chosen option: "Keep GNU make, and stop on a GNU make older than 3.82," because POSIX `make` cannot express the `help` target or the separate build directory without changing adapted code, and a second template doubles the upkeep.

* Each Makefile template starts with a check that stops `make` unless `.FEATURES` lists `oneshell`, which GNU make 3.82 added together with `.SHELLFLAGS`.
* A `make` other than GNU make stops at the `ifeq` line with a syntax error.
* The README names GNU make as a requirement, because the root `Makefile` also uses GNU make syntax.

### Consequences

* Good, because GNU make 3.81 stops instead of running recipes without strict shell options.
* Good, because the `help` target stays as adapted.
* Bad, because a project from a template needs GNU make 3.82 or later, so macOS needs a newer GNU make, such as the Homebrew `make` formula.

## More Information

### Revisit Criteria

* Revisit when a template uses a GNU make feature newer than 3.82.
* Revisit when POSIX `make` or the targeted implementations gain `$(MAKEFILE_LIST)` and pattern rules.
