---
status: accepted
date: 2026-12-10
---

# Keep only C++20 templates

## Context and Problem Statement

`xdg-templates-dir/c/` held templates for C and C++ projects, built with `-std=c17` and `-std=c++17`.
The repository follows the Google style guides where no tool enforces a rule.
The Google C++ Style Guide targets C++20, and Google publishes no style guide for C.
No source in `REFERENCES` fixes a C standard, so a choice between C17 and C23 has nothing to rest on.
Which languages and standards do the templates support?

## Decision Drivers

* Each standard that a template sets rests on a source.
* Keep only what the repository maintains.

## Considered Options

* Keep C17 and C++17.
* Keep C, and move C to C23 and C++ to C++20.
* Drop C, and move C++ to C++20.

## Decision Outcome

Chosen option: "Drop C, and move C++ to C++20," because the Google C++ Style Guide gives C++ a source, and nothing gives C one.

* The C++ template builds with `-std=c++20`.
* The C main and source templates, the C build rule, and the `c` extension in the EditorConfig section for C and C++ files are removed.
* Editor support for C, such as `clangd`, stays, because it serves C files that other projects own.

### Consequences

* Good, because every standard in the templates follows a source.
* Bad, because a C project starts without a template.

## More Information

### Revisit Criteria

* Revisit the C++ standard when the Google C++ Style Guide targets a newer one.
* Revisit C if the repository adopts a style guide that covers C.
