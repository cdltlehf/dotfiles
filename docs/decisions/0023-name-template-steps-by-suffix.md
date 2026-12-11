---
status: accepted
date: 2026-12-11
---

# Name template steps by suffix

## Context and Problem Statement

Neovim creates new files from the templates in `xdg-templates-dir/` through vim-projectionist, which fills placeholders such as `{basename}` from the file path.
Values that a person types, such as a project description, had no place to go, so templates held sample text like `Your Name`, which reads as both a hint and a default.
Neovim expands LSP snippets with tabstops, where an empty tabstop such as `$1` is a value to type and `${1:text}` holds a default.
The snippet parser of Neovim 0.12 rejects a text that contains a `$` outside the snippet syntax, such as `$@` in a Makefile.
How do templates mark which steps process them?

## Decision Drivers

* A template that no step processes as a snippet needs no escaping.
* A file name shows which steps process it, in which order.
* Neither LSP snippets nor vim-projectionist defines a file suffix.
  vim-projectionist takes templates as arrays of lines, and the LSP specification defines only the snippet syntax inside completion items.

## Considered Options

* Expand every template as a snippet.
* Replace the placeholders of vim-projectionist with snippet variables, such as `${TM_FILENAME_BASE}`.
* Give each step a suffix, which runs from the outermost suffix inward.

## Decision Outcome

Chosen option: "Give each step a suffix, which runs from the outermost suffix inward," because only the templates that use tabstops then need escaping, and the name shows the order of the steps.

* `<name>.template` goes through the placeholders of vim-projectionist.
* `<name>.snippet.template` then expands as an LSP snippet.
  An empty tabstop marks a value to type, `${n:text}` marks a real default, and `$0` marks where to start writing.
  A literal `$` is written as `\$`.
* Suffixes are full words, because these files are rarely typed, and a full word avoids the Go `text/template` reading of `.tmpl`.
* Code reads the suffixes from `TEMPLATE_SUFFIX` and `SNIPPET_SUFFIX` in `xdg-config-home/nvim/lua/pack/projectionist/templates.lua`, because they are this repository's naming, not a shared convention.

### Consequences

* Good, because templates that need no tabstops stay as they were.
* Good, because the required values of a template are tabstops instead of sample text.
* Bad, because Vim does not expand snippets, so a snippet template opened in Vim keeps its tabstops as text.
* Bad, because a snippet template mixes two placeholder syntaxes: `{name}` for values from the path, and `$n` for values that a person types.

## More Information

Snippet variables cannot replace the placeholders of vim-projectionist in Neovim 0.12.
Neovim parses snippet transforms such as `${VAR/(.*)/${1:/upcase}/}` without applying them, and it has no variable for the project name.

The rejected suffixes are `.tmpl`, which Go `text/template` and chezmoi use; `.in`, which configure steps use with `@VAR@` and which non-template files such as `requirements.in` also carry; `.snip`, which neosnippet uses for snippet collections; and `.lsp`, which Neovim detects as Lisp.
SnipMate uses `.snippet` for a file that holds a single snippet, which matches its use here.

### Revisit Criteria

* Revisit when Neovim applies snippet transforms or gains a variable for the project name, which would let snippet variables replace the placeholders of vim-projectionist.
* Revisit if the repository replaces vim-projectionist.
