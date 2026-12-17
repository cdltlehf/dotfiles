# Agent instructions

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT",
"SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and
"OPTIONAL" in this document are to be interpreted as described in
[BCP 14][bcp-14] [RFC2119] [RFC8174] when, and only when, they appear in
all capitals, as shown here.

Existing project conventions, configured tools, and more specific instruction
files take precedence over this document.

## Documentation conventions

*   Documentation decisions that no tool configured in the project enforces
    SHOULD adhere to the [Google Developer Documentation Style
    Guide][google-doc-style].
*   Markdown documents MAY use [GitHub Flavored Markdown][gfm] extensions.

## Coding conventions

*   New code SHOULD use idioms available in the language version that the
    project declares, and MUST NOT use deprecated syntax. If the project
    declares no language version, agents SHOULD ask the user once and record
    the answer in the project's manifest.
*   Coding decisions that no tool configured in the project enforces SHOULD
    adhere to the relevant [Google Style Guides][google-style-guides].
    *   In particular, Python code SHOULD import only packages and modules, not
        individual classes, functions, or other names, except from `typing`,
        `collections.abc`, and `typing_extensions`, as section 2.2 of the
        [Google Python Style Guide][google-python-style] requires.
*   Services SHOULD adhere to [The Twelve-Factor App][twelve-factor].
*   HTTP Model Context Protocol (MCP) servers SHOULD use stateless transport
    unless per-session state or server-to-client requests are required.
*   Makefiles:
    *   When a [GNU standard target][gnu-targets] clearly matches a target's
        purpose, the target SHOULD use that name.
    *   A target that uses a GNU standard target name MUST serve that standard
        purpose.
    *   Recipes SHOULD invoke programs through the [predefined variables of
        GNU make][gnu-make], such as `$(RM)` and `$(CC)`, instead of literal
        commands.
    *   Makefiles SHOULD set `SHELL := /bin/bash` for recipe execution, unless
        the target environment lacks Bash.
*   Shell scripts SHOULD target Bash, unless the target environment lacks
    Bash, such as minimal containers or initramfs.
*   Graphical and web user interfaces:
    *   Agents MAY consult [Ten Principles for Good Design][good-design] for
        visual design and structure.
    *   Agents MAY consult [10 Usability Heuristics for User Interface
        Design][usability-heuristics] for interactive behavior and usability.
    *   Markup SHOULD use semantic elements and avoid generic containers, such
        as `<div>` and `<span>`, when a semantic element exists.
    *   Accessible markup and dynamic states SHOULD adhere to [W3C Web
        Accessibility Initiative Accessible Rich Internet Applications
        (WAI-ARIA)][wai-aria] when native semantic elements are insufficient.
    *   Interfaces MUST conform to [W3C Web Content Accessibility Guidelines
        (WCAG) 2.2][wcag-2.2] Level AA and MAY meet Level AAA criteria where
        feasible.
    *   When agents derive or mix colors, they SHOULD use `oklch` for palette
        derivation and interpolation, and `srgb` for optical alpha blending.

## File conventions

*   Programs SHOULD read and write user configuration, data, state, and cache
    files at the locations of the [X Desktop Group (XDG) Base Directory
    Specification][xdg-basedir], and environment variables SHOULD override
    file-based configuration. macOS GUI applications SHOULD instead follow
    [macOS Library Directory Details][macos-library].

## Workflow

*   Newly created files SHOULD start from the templates in `XDG_TEMPLATES_DIR`
    ([xdg-user-dirs][xdg-user-dirs]) when it is set and contains a template
    with the same filename or extension.
*   Agents SHOULD branch, commit, and merge by the project's branching model,
    such as [trunk-based development][trunk], [GitHub Flow][github-flow], or
    [Git Flow][git-flow], and name branches after the project's existing
    pattern.
*   Commit messages SHOULD adhere to [Conventional
    Commits][conventional-commits].
*   Commit message subjects SHOULD be at most 50 characters, as
    [`git commit`][git-commit] advises, and bodies SHOULD wrap at 72
    characters.
*   The project's own version SHOULD follow [Semantic Versioning][semver], and
    dependency constraints SHOULD allow only updates that Semantic Versioning
    defines as compatible.
*   Agents SHOULD store reusable tools, open work, and decisions in the
    repository, following its existing locations, rather than in harness-only
    directories.
*   `TODO.md` files MUST list only open work; agents MUST remove completed
    items and delete `TODO.md` files with no remaining list items.
*   Projects MAY record architecturally significant decisions in
    `docs/decisions/` with [Markdown Architectural Decision Records
    (MADR)][madr], keeping only the sections the decision needs.
*   Decision records whose rationale depends on a third-party tool's current
    behavior or availability SHOULD specify revisit criteria.

## Guardrails

*   Agents MUST ask the user before committing work that deviates from a
    SHOULD or SHOULD NOT in this document or from a configured lint rule. This
    applies only to lines the agent changes.
*   Each approved deviation MUST record its reason in a comment at the
    deviation, or in a decision record when the file can't hold comments.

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
[trunk]: https://trunkbaseddevelopment.com/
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
*   Repository tooling and linter configurations, such as `prek.toml`,
    `.markdownlint.yaml`, and `biome.json`, SHOULD stay synchronized with
    `xdg-templates-dir/` for the languages used in the project.
*   This repository follows [trunk-based development][trunk]: small changes
    MAY commit directly to `main`, and short-lived branches SHOULD be used for
    larger or review-gated work.

[deb822]: https://manpages.debian.org/trixie/dpkg-dev/deb822.5.en.html
[gitignore]: https://git-scm.com/docs/gitignore#_pattern_format
