---
name: makefiles
description: Conventions for GNU Makefiles. Use when writing, editing, or reviewing Makefiles or GNU make recipes.
---

# Makefiles

Project instructions take precedence over these conventions. Key words
(`MUST`, `SHOULD`) follow [BCP 14][bcp-14]. These rules target GNU make.

*   When a [GNU standard target][gnu-targets] clearly matches a target's
    purpose, the target SHOULD use that name.
*   A target that uses a GNU standard target name MUST serve that standard
    purpose.
*   Recipes SHOULD invoke programs through the [predefined variables of
    GNU make][gnu-make], such as `$(RM)` (which defaults to `rm -f`; avoid it
    when missing-file errors matter) and `$(CC)`, instead of literal commands.
*   Makefiles SHOULD set `SHELL := /bin/bash` for recipe execution, unless the
    target environment lacks `/bin/bash`, as on NixOS. Recipes that may run
    under macOS's default Bash 3.2 SHOULD avoid Bash 4 features.

[bcp-14]: https://www.rfc-editor.org/info/bcp14
[gnu-make]: https://www.gnu.org/software/make/manual/html_node/Implicit-Variables.html
[gnu-targets]: https://www.gnu.org/prep/standards/html_node/Standard-Targets.html
