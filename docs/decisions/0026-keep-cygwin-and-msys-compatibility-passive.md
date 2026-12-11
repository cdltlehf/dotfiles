---
status: accepted
date: 2026-12-11
---

# Keep Cygwin and MSYS compatibility passive

## Context and Problem Statement

Setup and `xdg-config-home/sh/dot_profile` set `CYGWIN` and `MSYS` to `winsymlinks:nativestrict`, so that symbolic links become native Windows links, and setup links a mintty configuration.
`platforms/` holds hooks only for macOS and Linux, and `uname -s` on Windows names the build, such as `CYGWIN_NT-10.0-19045`, so a Windows platform directory would need code that normalizes it.
How far does the repository support Cygwin and MSYS?

## Considered Options

* Drop the Cygwin and MSYS settings.
* Add `platforms/cygwin` and `platforms/msys`, and normalize the name that `uname -s` reports.
* Keep the existing settings without platform hooks.

## Decision Outcome

Chosen option: "Keep the existing settings without platform hooks," because the settings cost nothing elsewhere and keep the repository usable on Windows, while platform hooks would add normalization code for a platform that is not in regular use.

* The `CYGWIN` and `MSYS` exports and the mintty configuration stay.
* No platform hook, test, or check covers Cygwin or MSYS.

### Consequences

* Good, because setup stays usable on Cygwin and MSYS without extra code.
* Bad, because nothing tests that use, so it can break unnoticed.

## More Information

### Revisit Criteria

* Revisit when the repository is used on Windows regularly, which would justify platform hooks and checks.
