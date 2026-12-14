# Agent instructions

The key words in this document are to be interpreted as described in [BCP
14][bcp-14] (RFC 2119 and RFC 8174).

## Documentation conventions

*   Documentation decisions that no tool enforces SHOULD adhere to the [Google
    Developer Documentation Style Guide][google-doc-style].
*   Markdown documents MAY use [GitHub Flavored Markdown][gfm] extensions.

## Coding conventions

*   Code SHOULD use the newest features available in the language version that
    the project declares, and MUST use current, supported syntax. If the project
    declares no language version, agents SHOULD ask the user to declare one.
*   Coding decisions that no tool enforces SHOULD adhere to the relevant [Google
    Style Guides][google-style-guides].
    *   In particular, Python code SHOULD import only packages and modules, not
        individual classes, functions, or other names, except from `typing`,
        `collections.abc`, and `typing_extensions`, as section 2.2 of the
        [Google Python Style Guide][google-python-style] requires.
*   Services SHOULD adhere to [The Twelve-Factor App][twelve-factor].
*   HTTP Model Context Protocol (MCP) servers SHOULD default to stateless
    transport mode unless per-session state or server-to-client requests are
    required.
*   Makefiles:
    *   When a [GNU standard target][gnu-targets] clearly matches a target's
        purpose, the target SHOULD use that name.
    *   A target that uses a GNU standard target name MUST serve that standard
        purpose.
    *   Makefiles SHOULD use the predefined variables of [GNU make][gnu-make].
    *   Makefiles SHOULD set `SHELL := /bin/bash` for recipe execution.
*   Shell scripts SHOULD target Bash, unless they may run where Bash is missing.
*   User interfaces:
    *   Visual design and structure SHOULD adhere to [Ten Principles for Good
        Design][good-design].
    *   Interactive behavior and usability SHOULD adhere to [10 Usability
        Heuristics for User Interface Design][usability-heuristics].
    *   Markup SHOULD use semantic elements and avoid generic containers, such
        as `<div>` and `<span>`, when a semantic element exists.
    *   Accessible markup and dynamic states SHOULD adhere to [W3C Web
        Accessibility Initiative Accessible Rich Internet Applications
        (WAI-ARIA)][wai-aria] when native semantic elements are insufficient.
    *   Interfaces MUST conform to [W3C Web Content Accessibility Guidelines
        (WCAG) 2.2][wcag-2.2] Level AA and SHOULD conform to Level AAA.
    *   Colors SHOULD be represented and manipulated in a perceptually uniform
        color space, such as Oklab or Oklch.
*   Version numbers and dependency constraints SHOULD adhere to [Semantic
    Versioning][semver].

## File conventions

*   Projects SHOULD place configuration, data, state, and cache files according
    to the [X Desktop Group (XDG) Base Directory Specification][xdg-basedir].
    macOS GUI applications SHOULD instead follow [macOS Library Directory
    Details][macos-library].

## Workflow

*   Newly created files SHOULD start from the templates in `XDG_TEMPLATES_DIR`
    ([xdg-user-dirs][xdg-user-dirs]) when a matching template exists.
*   Branches SHOULD follow a branching model such as [Git Flow][git-flow] or
    [GitHub Flow][github-flow].
*   Commit messages SHOULD adhere to [Conventional
    Commits][conventional-commits].
*   Commit message subjects SHOULD be at most 50 characters, as
    [`git commit`][git-commit] advises, and bodies SHOULD wrap at 72
    characters.
*   Projects MAY record architecturally significant decisions in
    `docs/decisions/` with [Markdown Architectural Decision Records
    (MADR)][madr], keeping only the sections the decision needs.
*   Decision records depending on external tools SHOULD specify revisit
    criteria.

## Guardrails

*   The user MUST approve deviations from a SHOULD, a SHOULD NOT, or a lint rule
    in committed work.
*   Each deviated rule MUST state its reason in a decision record or in a comment
    at the deviation. One decision record MAY state the reasons for several
    deviations.

[bcp-14]: https://www.rfc-editor.org/info/bcp14
[conventional-commits]: https://www.conventionalcommits.org/en/v1.0.0/
[gfm]: https://github.github.com/gfm/
[git-commit]: https://git-scm.com/docs/git-commit#_discussion
[git-flow]: https://nvie.com/posts/a-successful-git-branching-model/
[github-flow]: https://docs.github.com/en/get-started/using-github/github-flow.md
[gnu-make]: https://www.gnu.org/software/make/manual/html_node/Implicit-Variables.html
[gnu-targets]: https://www.gnu.org/prep/standards/html_node/Standard-Targets.html
[good-design]: https://www.vitsoe.com/us/about/good-design
[google-doc-style]: https://developers.google.com/style
[google-python-style]: https://google.github.io/styleguide/pyguide.md
[google-style-guides]: https://google.github.io/styleguide/README.md
[madr]: https://adr.github.io/madr/
[macos-library]: https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/FileSystemProgrammingGuide/MacOSXDirectories/MacOSXDirectories.html
[semver]: https://semver.org/spec/v2.0.0.md
[twelve-factor]: https://12factor.net/
[usability-heuristics]: https://www.nngroup.com/articles/ten-usability-heuristics/
[wai-aria]: https://www.w3.org/TR/wai-aria/
[wcag-2.2]: https://www.w3.org/TR/WCAG22/
[xdg-basedir]: https://specifications.freedesktop.org/basedir-spec/latest/
[xdg-user-dirs]: https://gitlab.freedesktop.org/xdg/xdg-user-dirs

## This repository

This section adds to the preceding conventions, and overrides them where it
names a rule. Everything before this section MUST stay identical to
`xdg-templates-dir/AGENTS.md`.

*   `REFERENCES` MUST list the sources of templates, which carry no `Reference:`
    comments, and of files that can't carry them, in [deb822][deb822] paragraph
    syntax. Its `Files` patterns MUST follow [gitignore][gitignore] pattern
    syntax, and `REFERENCES` MUST omit copyright metadata.
*   Agents MUST ask the user before they add, change, or remove a `Reference:`
    comment or a `REFERENCES` entry, unless the user explicitly requested it.
*   Links in `AGENTS.md` files SHOULD point to the public Markdown version of a
    document when one exists.
*   Every `SELFHOST_*` environment variable read by `homelab/Makefile`,
    `homelab/**/compose.yaml`, or `homelab/scripts/` MUST be listed in
    `profile.local.example` with its default value.
*   `TODO.md` files MUST list only open work; agents MUST remove completed
    items and delete empty `TODO.md` files.
*   Repository tooling and linter configurations, such as `prek.toml`,
    `.markdownlint.yaml`, and `biome.json`, SHOULD stay synchronized with
    `xdg-templates-dir/` for the languages used in the project.

[deb822]: https://manpages.debian.org/trixie/dpkg-dev/deb822.5.en.html
[gitignore]: https://git-scm.com/docs/gitignore#_pattern_format
