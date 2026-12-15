---
status: accepted
date: 2026-12-15
---

# Split WAI-ARIA and custom component styles from `style.css`

## Context and Problem Statement

[ADR 0032](0032-follow-web-defaults-then-latex-in-web-style-sheet.md) defines `xdg-templates-dir/web/style.css` around HTML defaults and LaTeX conventions.
Interactive pages also rely on WAI-ARIA states and roles (`aria-busy`, `aria-invalid`, `aria-current`, `aria-pressed`, `role="alert"`, `role="status"`, `role="switch"`, `role="group"`, `role="toolbar"`, `role="tablist"`) and custom attribute conventions (`button[data-destructive]`).
Should those rules live inside `style.css`, or in separate style sheets?

## Considered Options

* Keep all ARIA and custom attribute selectors inside `style.css`.
* Split WAI-ARIA selectors into `xdg-templates-dir/web/aria.css` and custom `data-*` component conventions into `xdg-templates-dir/web/components.css`, keeping `style.css` scoped to HTML elements.

## Decision Outcome

Chosen option: "Split WAI-ARIA selectors into `xdg-templates-dir/web/aria.css` and custom `data-*` component conventions into `xdg-templates-dir/web/components.css`."

* `style.css` owns design tokens (`@layer tokens`), standard HTML elements (including `<dialog>`), and `.visually-hidden`.
* `aria.css` owns `[aria-*]` and `[role=*]` rules inside `@layer system`, referencing W3C WAI-ARIA / APG for semantics and Pico CSS (`v2-html-classless`) for classless interactive coverage.
* `components.css` owns custom `data-*` conventions (`button[data-destructive]`) inside `@layer system`.
* Static documents link only `style.css`; interactive pages link `style.css`, `aria.css`, and `components.css` as needed.

### Consequences

* Good, because `style.css` stays scoped to pure HTML elements with zero `[aria-*]`, `[role=*]`, or `[data-*]` hooks.
* Good, because WAI-ARIA standards and custom `data-*` conventions do not mix in one file.
* Bad, because interactive pages must link multiple style sheets in order (`style.css`, `aria.css`, `components.css`).
* Revisit if `aria.css` or `components.css` grows large enough to require per-widget files or if Pico/WAI-ARIA conventions diverge.
