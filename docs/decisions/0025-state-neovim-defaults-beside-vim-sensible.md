---
status: accepted
date: 2026-12-11
---

# State Neovim defaults beside vim-sensible

## Context and Problem Statement

Vim loads vim-sensible, and `xdg-config-home/vim/vimrc.d/neovim.vim` sets the defaults that Neovim lists in `:help vim-diff`.
About twenty settings appear in both, such as `autoread`, `backspace`, `incsearch`, `laststatus`, and the `<C-L>`, `<C-U>`, and `<C-W>` mappings.
Does the Vim configuration keep both, or drop the duplicates from one of them?

## Decision Drivers

* Vim behaves like Neovim, so both editors share habits.
* Vim keeps a sensible baseline of its own, because Vim stays installed where Neovim is missing.

## Considered Options

* Drop vim-sensible, and let `neovim.vim` set every default.
* Keep vim-sensible, and drop its settings from `neovim.vim`.
* Keep both, and duplicate the shared settings on purpose.

## Decision Outcome

Chosen option: "Keep both, and duplicate the shared settings on purpose," because each file then states its compatibility target in full: `neovim.vim` the defaults of Neovim, and vim-sensible the defaults that Vim users expect.
A change to either source does not silently change the other's settings.

### Consequences

* Good, because `neovim.vim` can be read against `:help vim-diff` line by line.
* Bad, because a shared setting is written twice, and an audit can mistake the duplicate for dead code.

## More Information

### Revisit Criteria

* Revisit if the Vim configuration drops vim-sensible, or if Neovim changes the defaults that `neovim.vim` mirrors.
